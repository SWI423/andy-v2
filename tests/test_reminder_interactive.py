"""G5–G7 体验修正：交互提醒（确认/延后/再次弹窗策略）测试。"""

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
from app.services import notifier as notifier_module
from app.services.notifier import NotificationResult, PopupNotifier, ReminderContext
from app.services.reminder_actions import apply_reminder_action
from app.services.scheduler import DEFAULT_INTERVAL_SECONDS, _interval_seconds, run_once

TZ = timezone(timedelta(hours=8))


class ContextFakeNotifier:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def send(
        self,
        *,
        title: str,
        message: str,
        sound: str = "默认",
        context: ReminderContext | None = None,
    ) -> NotificationResult:
        self.calls.append({"title": title, "message": message, "sound": sound, "context": context})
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


def _snoozes(db_file: Path) -> list[dict[str, Any]]:
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, task_id, kind, lead_minutes, snooze_until, status "
            "FROM reminder_snooze ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def test_snooze_action_persists_policy_and_replaces_previous(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, _ = env
    task = _create(client, "写周报", due_at="2026-12-20T12:00:00+08:00")

    first = apply_reminder_action(
        db_file,
        task_id=task["id"],
        kind="截止提前",
        lead_minutes=60,
        action="延后",
        snooze_minutes=10,
        now=datetime(2026, 12, 20, 10, 0, tzinfo=TZ),
    )
    assert first["ok"] is True
    assert first["next_remind_at"] == "2026-12-20T10:10:00+08:00"
    assert "10 分钟" in first["message"]
    assert "10:10" in first["message"]
    assert "再弹一次" in first["message"]
    rows = _snoozes(db_file)
    assert len(rows) == 1
    assert rows[0]["status"] == "待提醒"
    assert rows[0]["lead_minutes"] == 60

    second = apply_reminder_action(
        db_file,
        task_id=task["id"],
        kind="截止提前",
        lead_minutes=60,
        action="延后",
        snooze_minutes=60,
        now=datetime(2026, 12, 20, 10, 5, tzinfo=TZ),
    )
    assert second["ok"] is True
    assert second["next_remind_at"] == "2026-12-20T11:05:00+08:00"
    assert "1 小时" in second["message"]
    rows = _snoozes(db_file)
    assert [row["status"] for row in rows] == ["已提醒", "待提醒"]
    assert rows[1]["snooze_until"] == "2026-12-20T11:05:00+08:00"


def test_scheduler_repeats_deadline_popup_and_carries_context(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(
        client,
        "交作业",
        due_at="2026-12-20T12:00:00+08:00",
        remind_leads=[60],
    )
    notifier = ContextFakeNotifier()

    at_11 = datetime(2026, 12, 20, 11, 0, tzinfo=TZ)
    outcomes = run_once(factory, notifier, at_11)
    assert len(outcomes) == 1
    assert outcomes[0]["kind"] == "截止提前"
    assert notifier.calls[0]["context"] == ReminderContext(
        task_id=task["id"], task_title="交作业", kind="截止提前", lead_minutes=60
    )

    action = apply_reminder_action(
        db_file,
        task_id=task["id"],
        kind="截止提前",
        lead_minutes=60,
        action="延后",
        snooze_minutes=10,
        now=at_11,
    )
    assert action["ok"] is True

    # 未到新时间不弹
    assert run_once(factory, notifier, datetime(2026, 12, 20, 11, 5, tzinfo=TZ)) == []
    assert len(notifier.calls) == 1

    at_1110 = datetime(2026, 12, 20, 11, 10, tzinfo=TZ)
    outcomes = run_once(factory, notifier, at_1110)
    assert len(outcomes) == 1
    assert outcomes[0]["kind"] == "截止提前"
    assert outcomes[0]["status"] == "已发送"
    assert "延后提醒" in notifier.calls[1]["message"]
    assert "交作业" in notifier.calls[1]["message"]
    assert notifier.calls[1]["context"] == ReminderContext(
        task_id=task["id"], task_title="交作业", kind="截止提前", lead_minutes=60
    )
    # 只写了一条提醒记录（原提醒），延后再次弹窗不重复写提醒记录
    conn = sqlite3.connect(db_file)
    try:
        count = conn.execute("SELECT COUNT(*) FROM reminder_record").fetchone()[0]
    finally:
        conn.close()
    assert count == 1
    rows = _snoozes(db_file)
    assert rows[0]["status"] == "已提醒"

    # 再扫一轮不重复弹
    assert run_once(factory, notifier, at_1110) == []
    assert len(notifier.calls) == 2


def test_scheduler_repeats_alarm_popup_without_lead(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "吃药", remind_at="2026-12-20T20:00:00+08:00")
    notifier = ContextFakeNotifier()

    at_20 = datetime(2026, 12, 20, 20, 0, tzinfo=TZ)
    outcomes = run_once(factory, notifier, at_20)
    assert outcomes[0]["kind"] == "闹铃"
    assert notifier.calls[0]["context"] == ReminderContext(
        task_id=task["id"], task_title="吃药", kind="闹铃", lead_minutes=None
    )

    action = apply_reminder_action(
        db_file,
        task_id=task["id"],
        kind="闹铃",
        lead_minutes=None,
        action="延后",
        snooze_minutes=10,
        now=at_20,
    )
    assert action["ok"] is True
    at_2010 = datetime(2026, 12, 20, 20, 10, tzinfo=TZ)
    outcomes = run_once(factory, notifier, at_2010)
    assert len(outcomes) == 1
    assert outcomes[0]["kind"] == "闹铃"
    assert "闹铃：吃药（延后提醒）" == notifier.calls[1]["message"]
    assert notifier.calls[1]["context"] == ReminderContext(
        task_id=task["id"], task_title="吃药", kind="闹铃", lead_minutes=None
    )
    assert run_once(factory, notifier, at_2010) == []


def test_confirm_cancels_pending_snooze(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "复习", due_at="2026-12-20T12:00:00+08:00", remind_leads=[60])
    now = datetime(2026, 12, 20, 10, 0, tzinfo=TZ)
    assert apply_reminder_action(
        db_file,
        task_id=task["id"],
        kind="截止提前",
        lead_minutes=60,
        action="延后",
        snooze_minutes=10,
        now=now,
    )["ok"]
    result = apply_reminder_action(
        db_file,
        task_id=task["id"],
        kind="截止提前",
        lead_minutes=60,
        action="确认",
        now=now,
    )
    assert result["ok"] is True
    assert "已确认" in result["message"]
    rows = _snoozes(db_file)
    assert rows[0]["status"] == "已提醒"
    notifier = ContextFakeNotifier()
    assert run_once(factory, notifier, datetime(2026, 12, 20, 10, 10, tzinfo=TZ)) == []
    assert notifier.calls == []


def test_snooze_for_finished_task_replies_and_creates_no_policy(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, _ = env
    task = _create(client, "已结束任务", remind_at="2026-12-20T20:00:00+08:00")
    resp = client.patch(f"/api/tasks/{task['id']}", json={"status": "已完成"})
    assert resp.status_code == 200, resp.text
    result = apply_reminder_action(
        db_file,
        task_id=task["id"],
        kind="闹铃",
        lead_minutes=None,
        action="延后",
        snooze_minutes=10,
        now=datetime(2026, 12, 20, 20, 0, tzinfo=TZ),
    )
    assert result["ok"] is True
    assert "不再提醒" in result["message"]
    assert result["next_remind_at"] is None
    assert _snoozes(db_file) == []


def test_snoozed_reminder_respects_preference_suppression(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    resp = client.post(
        "/api/preferences", json={"kind": "作息", "content": "23:00-07:00 不要提醒我"}
    )
    assert resp.status_code == 201, resp.text
    task = _create(
        client,
        "夜间任务",
        due_at="2026-12-20T23:50:00+08:00",
        remind_leads=[60],
    )
    notifier = ContextFakeNotifier()
    # 22:50 原提醒正常弹
    run_once(factory, notifier, datetime(2026, 12, 20, 22, 50, tzinfo=TZ))
    assert len(notifier.calls) == 1
    apply_reminder_action(
        db_file,
        task_id=task["id"],
        kind="截止提前",
        lead_minutes=60,
        action="延后",
        snooze_minutes=10,
        now=datetime(2026, 12, 20, 23, 0, tzinfo=TZ),
    )
    outcomes = run_once(factory, notifier, datetime(2026, 12, 20, 23, 10, tzinfo=TZ))
    assert outcomes[0]["status"] == "被偏好抑制"
    assert len(notifier.calls) == 1
    assert _snoozes(db_file)[0]["status"] == "已提醒"


def test_popup_notifier_spawns_detached_window_process(
    env: tuple[TestClient, Path, sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, db_file, _ = env
    captured: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: Any) -> object:
        captured.append(command)
        assert kwargs["cwd"]
        return object()

    monkeypatch.setattr(notifier_module.subprocess, "Popen", fake_popen)
    notifier = PopupNotifier(db_path=db_file, python_executable="C:/fake/python.exe")
    result = notifier.send(
        title="Andy · 截止提醒",
        message="任务「写周报」将在 12月20日 12:00 截止",
        sound="默认",
        context=ReminderContext(task_id=7, task_title="写周报", kind="截止提前", lead_minutes=60),
    )
    assert result.status == "已发送"
    command = captured[0]
    assert command[:3] == ["C:/fake/python.exe", "-m", "app.services.reminder_popup"]
    assert command[command.index("--db-path") + 1] == str(db_file)
    assert command[command.index("--task-id") + 1] == "7"
    assert command[command.index("--kind") + 1] == "截止提前"
    assert command[command.index("--lead-minutes") + 1] == "60"
    assert command[command.index("--sound") + 1] == "默认"

    def broken_popen(command: list[str], **kwargs: Any) -> object:
        raise OSError("进程被拦截")

    monkeypatch.setattr(notifier_module.subprocess, "Popen", broken_popen)
    failed = notifier.send(
        title="标题",
        message="正文",
        context=ReminderContext(task_id=7, task_title="写周报", kind="截止提前", lead_minutes=60),
    )
    assert failed.status == "失败"
    assert "进程被拦截" in (failed.error or "")
    assert failed.guidance


def test_popup_notifier_rejects_missing_database(tmp_path: Path) -> None:
    notifier = PopupNotifier(db_path=tmp_path / "missing.db")
    result = notifier.send(
        title="标题",
        message="正文",
        context=ReminderContext(task_id=1, task_title="任务", kind="闹铃", lead_minutes=None),
    )
    assert result.status == "失败"
    assert "数据库文件不存在" in (result.error or "")


def test_default_scheduler_interval_is_one_second(monkeypatch: pytest.MonkeyPatch) -> None:
    assert DEFAULT_INTERVAL_SECONDS == 1.0
    monkeypatch.delenv("ANDY_SCHEDULER_INTERVAL_SECONDS", raising=False)
    assert _interval_seconds() == 1.0


def test_popup_module_cli_rejects_missing_db(tmp_path: Path) -> None:
    from app.services import reminder_popup

    code = reminder_popup.main(
        [
            "--db-path",
            str(tmp_path / "missing.db"),
            "--task-id",
            "1",
            "--task-title",
            "任务",
            "--kind",
            "闹铃",
            "--lead-minutes",
            "",
            "--title",
            "Andy · 闹铃",
            "--message",
            "闹铃：任务",
        ]
    )
    assert code == 2
