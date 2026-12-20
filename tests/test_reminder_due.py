"""T10 截止提前提醒调度与系统通知：AC-65–69、71 与 P4 反向审查。"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import make_engine, make_session_factory
from app.services import scheduler
from app.services.notifier import NotificationResult
from app.services.scheduler import ReminderScheduler, run_once

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 18, 10, 0, 0, tzinfo=TZ)


class FakeNotifier:
    def __init__(
        self,
        *,
        result: NotificationResult | None = None,
        exc: Exception | None = None,
        fail_first: bool = False,
    ) -> None:
        self.calls: list[dict[str, str]] = []
        self.result = result or NotificationResult(status="已发送")
        self.exc = exc
        self.fail_first = fail_first

    def send(
        self, *, title: str, message: str, sound: str = "默认", context: object | None = None
    ) -> NotificationResult:
        self.calls.append({"title": title, "message": message, "sound": sound})
        if self.exc is not None:
            raise self.exc
        if self.fail_first and len(self.calls) == 1:
            return NotificationResult(status="失败", error="通知失败")
        return self.result


@pytest.fixture
def env(
    api: tuple[TestClient, Path],
) -> Iterator[tuple[TestClient, Path, sessionmaker[Session]]]:
    client, db_file = api
    engine = make_engine(db_file)
    factory = make_session_factory(engine)
    try:
        yield client, db_file, factory
    finally:
        engine.dispose()


def _create(client: TestClient, title: str, **extra: Any) -> dict[str, Any]:
    resp = client.post("/api/tasks", json={"title": title, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _records(db_file: Path) -> list[dict[str, Any]]:
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT task_id, kind, lead_minutes, planned_at, fired_at, status "
            "FROM reminder_record ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def test_deadline_fires_at_leads_and_records__AC_65_67_71(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "高数作业", due_at="2026-12-19T10:00:00+08:00")
    notifier = FakeNotifier()

    assert run_once(factory, notifier, NOW - timedelta(minutes=1)) == []
    assert notifier.calls == []

    outcomes = run_once(factory, notifier, NOW)
    assert len(outcomes) == 1
    assert len(notifier.calls) == 1
    call = notifier.calls[0]
    assert "高数作业" in call["message"]
    assert "12月19日 10:00" in call["message"]
    assert call["sound"] == "默认"
    record = _records(db_file)[0]
    assert record == {
        "task_id": task["id"],
        "kind": "截止提前",
        "lead_minutes": 1440,
        "planned_at": "2026-12-18T10:00:00+08:00",
        "fired_at": "2026-12-18T10:00:00+08:00",
        "status": "已发送",
    }
    assert run_once(factory, notifier, NOW) == []
    assert len(notifier.calls) == 1

    second_time = datetime(2026, 12, 19, 9, 0, 0, tzinfo=TZ)
    outcomes = run_once(factory, notifier, second_time)
    assert [item["lead_minutes"] for item in outcomes] == [60]
    assert len(notifier.calls) == 2
    records = _records(db_file)
    assert [row["lead_minutes"] for row in records] == [1440, 60]
    assert records[1]["planned_at"] == "2026-12-19T09:00:00+08:00"
    assert records[1]["fired_at"] == "2026-12-19T09:00:00+08:00"
    assert run_once(factory, notifier, second_time) == []
    assert len(notifier.calls) == 2


@pytest.mark.parametrize("status", ["已提交", "已完成", "已取消"])
def test_deadline_skips_inactive_statuses__AC_66(
    env: tuple[TestClient, Path, sessionmaker[Session]], status: str
) -> None:
    client, db_file, factory = env
    task = _create(
        client,
        f"状态{status}",
        due_at="2026-12-18T10:30:00+08:00",
        remind_leads=[60],
    )
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": status}).status_code == 200
    notifier = FakeNotifier()
    assert run_once(factory, notifier, NOW) == []
    assert notifier.calls == []
    assert _records(db_file) == []


def test_deadline_completed_reopened_fires__C_D6(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "完成后重开", due_at="2026-12-18T10:30:00+08:00", remind_leads=[60])
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "已完成"}).status_code == 200
    notifier = FakeNotifier()
    assert run_once(factory, notifier, NOW) == []
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "在做"}).status_code == 200
    outcomes = run_once(factory, notifier, NOW)
    assert len(outcomes) == 1
    assert outcomes[0]["task_id"] == task["id"]
    assert len(notifier.calls) == 1
    assert len(_records(db_file)) == 1


def test_deadline_no_due_no_reminder__AC_69(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    _create(client, "没截止没闹铃")
    _create(client, "只有未来闹铃", remind_at="2026-12-18T12:00:00+08:00")
    notifier = FakeNotifier()
    assert run_once(factory, notifier, NOW) == []
    assert notifier.calls == []
    assert _records(db_file) == []


def test_deadline_task_level_leads_override__C_D1(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "只提前30分钟", due_at="2026-12-18T11:00:00+08:00", remind_leads=[30])
    notifier = FakeNotifier()
    assert run_once(factory, notifier, datetime(2026, 12, 18, 10, 29, 0, tzinfo=TZ)) == []
    assert notifier.calls == []
    outcomes = run_once(factory, notifier, datetime(2026, 12, 18, 10, 30, 0, tzinfo=TZ))
    assert [(o["task_id"], o["lead_minutes"]) for o in outcomes] == [(task["id"], 30)]
    assert [row["lead_minutes"] for row in _records(db_file)] == [30]


def test_settings_change_recomputes_default_leads__AC_68(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "三小时后截止", due_at="2026-12-18T13:00:00+08:00")
    resp = client.put(
        "/api/settings",
        json={"remind_lead_minutes": [120], "remind_sound_default": "默认"},
    )
    assert resp.status_code == 200
    notifier = FakeNotifier()

    # 已按新默认 [120] 计算：10:00 时 11:00 的 2h 档还没到；旧的 24h/1h 档不会触发
    assert run_once(factory, notifier, NOW) == []
    assert notifier.calls == []
    outcomes = run_once(factory, notifier, datetime(2026, 12, 18, 11, 0, 0, tzinfo=TZ))
    assert [(o["task_id"], o["lead_minutes"]) for o in outcomes] == [(task["id"], 120)]
    assert [row["lead_minutes"] for row in _records(db_file)] == [120]


def test_startup_catch_up_fires_once__C_D2(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "启动时已过点", due_at="2026-12-18T09:30:00+08:00", remind_leads=[60])
    notifier = FakeNotifier()
    outcomes = run_once(factory, notifier, NOW)
    assert [(o["task_id"], o["lead_minutes"]) for o in outcomes] == [(task["id"], 60)]
    assert len(notifier.calls) == 1
    record = _records(db_file)[0]
    assert record["planned_at"] == "2026-12-18T08:30:00+08:00"
    assert record["fired_at"] == "2026-12-18T10:00:00+08:00"

    # 相当于“重启后再扫”：记录已存在，不重复补弹
    assert run_once(factory, notifier, NOW) == []
    assert len(notifier.calls) == 1
    assert len(_records(db_file)) == 1


def test_deadline_utc_due_compared_absolute__C_D3(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "UTC 写法", due_at="2026-12-19T02:00:00Z", remind_leads=[60])
    notifier = FakeNotifier()
    assert run_once(factory, notifier, datetime(2026, 12, 19, 8, 59, 0, tzinfo=TZ)) == []
    outcomes = run_once(factory, notifier, datetime(2026, 12, 19, 9, 0, 0, tzinfo=TZ))
    assert [(o["task_id"], o["lead_minutes"]) for o in outcomes] == [(task["id"], 60)]
    record = _records(db_file)[0]
    assert record["planned_at"] == "2026-12-19T09:00:00+08:00"
    assert record["fired_at"] == "2026-12-19T09:00:00+08:00"


def test_notification_failure_does_not_stop_scan__AC_70(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    first = _create(client, "第一件", due_at="2026-12-18T10:30:00+08:00", remind_leads=[60])
    second = _create(client, "第二件", due_at="2026-12-18T10:30:00+08:00", remind_leads=[60])
    notifier = FakeNotifier(fail_first=True)
    outcomes = run_once(factory, notifier, NOW)
    assert {o["task_id"] for o in outcomes} == {first["id"], second["id"]}
    records = _records(db_file)
    assert [row["status"] for row in records] == ["失败", "已发送"]
    assert len(notifier.calls) == 2


def test_scheduler_start_tick_and_stop__C_D5(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "启动即扫", due_at="2026-12-18T10:30:00+08:00", remind_leads=[60])
    notifier = FakeNotifier()

    async def scenario() -> None:
        engine_scheduler = ReminderScheduler(
            factory,
            notifier,
            interval_seconds=60,
            clock=lambda: NOW,
        )
        engine_scheduler.start()
        try:
            for _ in range(100):
                if notifier.calls:
                    break
                await asyncio.sleep(0.01)
        finally:
            await engine_scheduler.stop()
        assert not engine_scheduler.running

    asyncio.run(scenario())
    assert len(notifier.calls) == 1
    assert [row["task_id"] for row in _records(db_file)] == [task["id"]]


def test_scheduler_tick_skips_when_locked__C_D7(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, _, factory = env
    _create(client, "并发重入", due_at="2026-12-18T10:30:00+08:00", remind_leads=[60])
    notifier = FakeNotifier()

    async def scenario() -> None:
        engine_scheduler = ReminderScheduler(
            factory, notifier, interval_seconds=60, clock=lambda: NOW
        )
        # 模拟上一轮扫描仍在执行：锁被占用时 tick 直接跳过，不并发再扫
        async with engine_scheduler._lock:
            assert await engine_scheduler.tick() == []
        assert notifier.calls == []
        outcomes = await engine_scheduler.tick()
        assert len(outcomes) == 1

    asyncio.run(scenario())
    assert len(notifier.calls) == 1


def test_deadline_multiple_leads_past_only_fires_nearest__C_D8(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    """创建任务时多个提前量都已过点：只弹最接近现在的一档，其余记「已跳过」（用户反馈：一次弹多个）。"""
    client, db_file, factory = env
    _create(client, "截止很近", due_at="2026-12-18T10:30:00+08:00")
    notifier = FakeNotifier()
    outcomes = run_once(factory, notifier, NOW)
    assert [(o["lead_minutes"], o["status"]) for o in outcomes] == [
        (60, "已发送"),
        (1440, "已跳过"),
    ]
    assert len(notifier.calls) == 1
    records = _records(db_file)
    assert [(row["lead_minutes"], row["status"]) for row in records] == [
        (60, "已发送"),
        (1440, "已跳过"),
    ]
    assert run_once(factory, notifier, NOW) == []
    assert len(notifier.calls) == 1


def test_deadline_edit_due_refires__C_D9(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    """编辑截止时间后作废旧提醒记录，按新时间重新响（用户反馈：编辑时间后不弹是 bug）。"""
    client, db_file, factory = env
    task = _create(client, "改截止", due_at="2026-12-18T10:30:00+08:00", remind_leads=[60])
    notifier = FakeNotifier()
    assert run_once(factory, notifier, NOW)
    assert len(notifier.calls) == 1
    assert len(_records(db_file)) == 1

    resp = client.patch(f"/api/tasks/{task['id']}", json={"due_at": "2026-12-18T10:45:00+08:00"})
    assert resp.status_code == 200
    outcomes = run_once(factory, notifier, NOW)
    assert [(o["lead_minutes"], o["planned_at"]) for o in outcomes] == [
        (60, "2026-12-18T09:45:00+08:00")
    ]
    assert len(notifier.calls) == 2
    records = _records(db_file)
    assert len(records) == 1
    assert records[0]["planned_at"] == "2026-12-18T09:45:00+08:00"


def test_scheduler_uses_clock_and_env_defaults(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    _client, _, factory = env
    captured: list[datetime] = []

    def fake_clock() -> datetime:
        captured.append(NOW)
        return NOW

    engine_scheduler = ReminderScheduler(factory, FakeNotifier(), clock=fake_clock)
    assert engine_scheduler.tick is not None
    outcomes = scheduler.run_once(factory, FakeNotifier(), fake_clock())
    assert outcomes == []
    assert len(captured) == 1
