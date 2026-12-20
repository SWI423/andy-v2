"""T12 闹铃一次性提醒：AC-83、84 与 P4 反向审查。"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import make_engine, make_session_factory
from app.services.notifier import NotificationResult
from app.services.scheduler import run_once

TZ = timezone(timedelta(hours=8))
STAMP = "2026-12-01T00:00:00+08:00"


class FakeNotifier:
    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    def send(
        self, *, title: str, message: str, sound: str = "默认", context: object | None = None
    ) -> NotificationResult:
        self.calls.append({"title": title, "message": message, "sound": sound})
        return NotificationResult(status="已发送")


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


def _insert_task_raw(
    db_file: Path,
    *,
    title: str,
    due_at: str | None,
    remind_at: str | None,
    status: str = "未开始",
) -> int:
    conn = sqlite3.connect(db_file)
    try:
        cur = conn.execute(
            "INSERT INTO task (title, due_at, source, category, priority, tags, status, "
            "remind_at, remind_sound, created_at, updated_at) "
            "VALUES (?, ?, '手动', '学习', '中', '[]', ?, ?, '默认', ?, ?)",
            (title, due_at, status, remind_at, STAMP, STAMP),
        )
        conn.commit()
        assert cur.lastrowid is not None
        return int(cur.lastrowid)
    finally:
        conn.close()


def test_alarm_fires_once_with_task_name__AC_83_84(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "吃药", remind_at="2026-12-18T20:00:00+08:00")
    notifier = FakeNotifier()

    assert run_once(factory, notifier, datetime(2026, 12, 18, 19, 59, tzinfo=TZ)) == []
    assert notifier.calls == []

    now = datetime(2026, 12, 18, 20, 0, tzinfo=TZ)
    outcomes = run_once(factory, notifier, now)
    assert len(outcomes) == 1
    assert outcomes[0]["kind"] == "闹铃"
    assert outcomes[0]["lead_minutes"] is None
    assert outcomes[0]["status"] == "已发送"
    assert len(notifier.calls) == 1
    assert "吃药" in notifier.calls[0]["message"]
    assert notifier.calls[0]["title"] == "Andy · 闹铃"
    assert notifier.calls[0]["sound"] == "默认"

    record = _records(db_file)[0]
    assert record == {
        "task_id": task["id"],
        "kind": "闹铃",
        "lead_minutes": None,
        "planned_at": "2026-12-18T20:00:00+08:00",
        "fired_at": "2026-12-18T20:00:00+08:00",
        "status": "已发送",
    }

    # 同一时刻重复扫描 / 相当于重启后再扫：不重弹
    assert run_once(factory, notifier, now) == []
    assert run_once(factory, notifier, now + timedelta(minutes=5)) == []
    assert len(notifier.calls) == 1
    assert len(_records(db_file)) == 1


@pytest.mark.parametrize("status", ["已提交", "已完成", "已取消"])
def test_alarm_skips_non_active_statuses__AC_85(
    env: tuple[TestClient, Path, sessionmaker[Session]], status: str
) -> None:
    client, db_file, factory = env
    task = _create(client, f"闹铃{status}", remind_at="2026-12-18T20:00:00+08:00")
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": status}).status_code == 200
    notifier = FakeNotifier()
    assert run_once(factory, notifier, datetime(2026, 12, 18, 20, 0, tzinfo=TZ)) == []
    assert notifier.calls == []
    assert _records(db_file) == []


def test_alarm_running_task_fires__C_L0(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "在做任务闹铃", remind_at="2026-12-18T20:00:00+08:00")
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "在做"}).status_code == 200
    notifier = FakeNotifier()
    outcomes = run_once(factory, notifier, datetime(2026, 12, 18, 20, 0, 0, tzinfo=TZ))
    assert [o["task_id"] for o in outcomes] == [task["id"]]


def test_alarm_ignores_task_with_due_at__C_L1(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task_id = _insert_task_raw(
        db_file,
        title="同时有截止和闹铃",
        due_at="2027-01-01T10:00:00+08:00",
        remind_at="2026-12-18T20:00:00+08:00",
    )
    notifier = FakeNotifier()
    outcomes = run_once(factory, notifier, datetime(2026, 12, 18, 20, 0, tzinfo=TZ))
    assert outcomes == []
    assert notifier.calls == []
    assert _records(db_file) == []
    assert task_id > 0


def test_alarm_rescheduled_to_future_and_refires__C_L2(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "改期闹铃", remind_at="2026-12-18T20:00:00+08:00")
    resp = client.patch(f"/api/tasks/{task['id']}", json={"remind_at": "2026-12-18T22:00:00+08:00"})
    assert resp.status_code == 200
    assert resp.json()["task"]["remind_at"] == "2026-12-18T22:00:00+08:00"

    notifier = FakeNotifier()
    # 改到未来后，20:00 不响
    assert run_once(factory, notifier, datetime(2026, 12, 18, 20, 0, tzinfo=TZ)) == []
    assert notifier.calls == []

    # 到新时间响一次
    outcomes = run_once(factory, notifier, datetime(2026, 12, 18, 22, 0, tzinfo=TZ))
    assert len(outcomes) == 1
    assert outcomes[0]["planned_at"] == "2026-12-18T22:00:00+08:00"
    assert len(notifier.calls) == 1

    # 已有闹铃记录后，再改时间也要重新响（用户反馈：编辑时间后不弹是 bug）
    resp = client.patch(f"/api/tasks/{task['id']}", json={"remind_at": "2026-12-18T23:00:00+08:00"})
    assert resp.status_code == 200
    outcomes = run_once(factory, notifier, datetime(2026, 12, 18, 23, 0, tzinfo=TZ))
    assert len(outcomes) == 1
    assert outcomes[0]["planned_at"] == "2026-12-18T23:00:00+08:00"
    assert len(notifier.calls) == 2
    records = _records(db_file)
    assert len(records) == 1
    assert records[0]["planned_at"] == "2026-12-18T23:00:00+08:00"


def test_alarm_utc_time_normalized__C_L3(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "UTC 闹铃", remind_at="2026-12-18T12:00:00Z")
    notifier = FakeNotifier()
    assert run_once(factory, notifier, datetime(2026, 12, 18, 19, 59, tzinfo=TZ)) == []
    outcomes = run_once(factory, notifier, datetime(2026, 12, 18, 20, 0, tzinfo=TZ))
    assert [(o["task_id"], o["planned_at"]) for o in outcomes] == [
        (task["id"], "2026-12-18T20:00:00+08:00")
    ]
    assert _records(db_file)[0]["fired_at"] == "2026-12-18T20:00:00+08:00"


def test_alarm_unique_index_blocks_duplicate_record__C_L4(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, _ = env
    task = _create(client, "唯一索引", remind_at="2026-12-18T20:00:00+08:00")
    conn = sqlite3.connect(db_file)
    insert_sql = (
        "INSERT INTO reminder_record "
        "(task_id, kind, lead_minutes, planned_at, fired_at, status) "
        "VALUES (?, '闹铃', NULL, ?, ?, '已发送')"
    )
    stamp = "2026-12-18T20:00:00+08:00"
    try:
        conn.execute(insert_sql, (task["id"], stamp, stamp))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert_sql, (task["id"], stamp, stamp))
    finally:
        conn.close()
