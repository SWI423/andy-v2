"""T11 通知降级与偏好抑制：AC-70、73、75 与确定性规则白名单。"""

from __future__ import annotations

import sqlite3
import sys
import types
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import make_engine, make_session_factory
from app.services.notifier import GUIDANCE_TEXT, NotificationResult, WinotifyNotifier
from app.services.preference_rules import is_suppressed, parse_suppression_window
from app.services.scheduler import run_once

TZ = timezone(timedelta(hours=8))


class FakeNotifier:
    def __init__(self, *, exc: Exception | None = None) -> None:
        self.calls: list[dict[str, str]] = []
        self.exc = exc

    def send(
        self, *, title: str, message: str, sound: str = "默认", context: object | None = None
    ) -> NotificationResult:
        self.calls.append({"title": title, "message": message, "sound": sound})
        if self.exc is not None:
            raise self.exc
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


def _add_pref(client: TestClient, kind: str, content: str) -> dict[str, Any]:
    resp = client.post("/api/preferences", json={"kind": kind, "content": content})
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


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("晚上 11 点后别提醒我", (1380, 1440)),
        ("晚上 11 点半后别提醒我", (1410, 1440)),
        ("23：30 后免打扰", (1410, 1440)),
        ("23:00-07:00 不要提醒我", (1380, 420)),
        ("23:00 至 07:00 别提醒", (1380, 420)),
        ("晚上 10 点到早上 7 点别提醒我", (1320, 420)),
        ("下午 2 点到 4 点别提醒我", (840, 960)),
        ("晚上 8 点到 11 点别打扰", (1200, 1380)),
        ("晚上 11 点前别提醒我", (0, 1380)),
        ("中午 1 点到下午 3 点别打扰", (780, 900)),
        ("别提醒我", None),
        ("晚上 11 点后记得提醒我", None),
        ("晚上 25 点后别提醒我", None),
        ("25:00 后别提醒我", None),
        ("晚上 11 点后别提醒我 25 点", (1380, 1440)),
    ],
)
def test_parse_suppression_whitelist__C_S3(content: str, expected: tuple[int, int] | None) -> None:
    assert parse_suppression_window(content) == expected


def _at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 18, hour, minute, second, tzinfo=TZ)


def test_is_suppressed_boundaries_and_kinds__AC_73() -> None:
    after_23 = [("作息", "晚上 11 点后别提醒我")]
    assert is_suppressed(after_23, _at(23, 0)) is True
    assert is_suppressed(after_23, _at(23, 30)) is True
    assert is_suppressed(after_23, _at(23, 59, 59)) is True
    assert is_suppressed(after_23, _at(22, 59)) is False
    assert is_suppressed(after_23, _at(0, 0)) is False

    cross_day = [("提醒偏好", "23:00-07:00 不要提醒我")]
    for moment, expected in [
        (_at(22, 59), False),
        (_at(23, 0), True),
        (_at(23, 30), True),
        (_at(0, 0), True),
        (_at(6, 59), True),
        (_at(7, 0), False),
        (_at(12, 0), False),
    ]:
        assert is_suppressed(cross_day, moment) is expected

    # 只有作息/提醒偏好参与；其他 kind 或解析失败默认不抑制
    assert is_suppressed([("其他", "晚上 11 点后别提醒我")], _at(23, 30)) is False
    assert is_suppressed([("提醒偏好", "随便写写")], _at(23, 30)) is False
    assert is_suppressed([("作息", "晚上 25 点后别提醒我")], _at(23, 30)) is False
    assert is_suppressed([("作息", "晚上 11 点后别提醒我"), ("其他", "x")], _at(23, 30)) is True


def test_is_suppressed_converts_timezone__C_S4() -> None:
    # 2026-12-18 15:30 UTC = 2026-12-18 23:30 +08:00
    suppressed_at = datetime(2026, 12, 18, 15, 30, tzinfo=UTC)
    not_suppressed_at = datetime(2026, 12, 18, 14, 59, tzinfo=UTC)
    assert is_suppressed([("作息", "晚上 11 点后别提醒我")], suppressed_at)
    assert not is_suppressed([("作息", "晚上 11 点后别提醒我")], not_suppressed_at)


def test_preference_suppresses_deadline_and_records__AC_73(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    _add_pref(client, "提醒偏好", "晚上 11 点后别提醒我")
    late_task = _create(client, "夜里截止", due_at="2026-12-18T23:31:00+08:00", remind_leads=[1])
    day_task = _create(client, "白天截止", due_at="2026-12-18T23:00:00+08:00", remind_leads=[1])
    notifier = FakeNotifier()

    # 22:59 不命中抑制窗口（此刻 23:00 截止任务提前 1 分钟到点）
    outcomes = run_once(factory, notifier, _at(22, 59))
    assert [(o["task_id"], o["lead_minutes"]) for o in outcomes] == [(day_task["id"], 1)]
    assert len(notifier.calls) == 1

    # 23:30 命中 23:00–24:00 窗口：不弹通知，记「被偏好抑制」
    outcomes = run_once(factory, notifier, _at(23, 30))
    assert [(o["task_id"], o["lead_minutes"]) for o in outcomes] == [(late_task["id"], 1)]
    assert outcomes[0]["status"] == "被偏好抑制"
    assert len(notifier.calls) == 1
    records = _records(db_file)
    suppressed = records[-1]
    assert suppressed["task_id"] == late_task["id"]
    assert suppressed["kind"] == "截止提前"
    assert suppressed["lead_minutes"] == 1
    assert suppressed["planned_at"] == "2026-12-18T23:30:00+08:00"
    assert suppressed["fired_at"] == "2026-12-18T23:30:00+08:00"
    assert suppressed["status"] == "被偏好抑制"


def test_preference_deleted_restores_reminders__AC_75(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    pref = _add_pref(client, "提醒偏好", "晚上 11 点后别提醒我")
    first = _create(client, "抑制一次", due_at="2026-12-18T23:31:00+08:00", remind_leads=[1])
    notifier = FakeNotifier()
    outcomes = run_once(factory, notifier, _at(23, 30))
    assert outcomes[0]["status"] == "被偏好抑制"
    assert notifier.calls == []

    assert client.delete(f"/api/preferences/{pref['id']}").status_code == 204
    second = _create(client, "删除后恢复", due_at="2026-12-18T23:31:00+08:00", remind_leads=[1])
    outcomes = run_once(factory, notifier, _at(23, 30))
    assert [(o["task_id"], o["status"]) for o in outcomes] == [(second["id"], "已发送")]
    assert len(notifier.calls) == 1
    assert len(_records(db_file)) == 2
    assert {row["task_id"] for row in _records(db_file)} == {first["id"], second["id"]}


def test_preference_other_kind_not_suppress__C_S1(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    _add_pref(client, "其他", "晚上 11 点后别提醒我")
    task = _create(client, "其他类型不抑制", due_at="2026-12-18T23:31:00+08:00", remind_leads=[1])
    notifier = FakeNotifier()
    outcomes = run_once(factory, notifier, _at(23, 30))
    assert [(o["task_id"], o["status"]) for o in outcomes] == [(task["id"], "已发送")]
    assert len(notifier.calls) == 1


def test_alarm_respects_preference_and_restores__C_S2(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    pref = _add_pref(client, "作息", "晚上 11 点后别提醒我")
    first = _create(client, "闹铃被抑制", remind_at="2026-12-18T23:30:00+08:00")
    notifier = FakeNotifier()
    outcomes = run_once(factory, notifier, _at(23, 30))
    assert outcomes[0]["kind"] == "闹铃"
    assert outcomes[0]["status"] == "被偏好抑制"
    assert notifier.calls == []
    records = _records(db_file)
    assert [row["kind"] for row in records] == ["闹铃"]
    assert records[0]["status"] == "被偏好抑制"

    assert client.delete(f"/api/preferences/{pref['id']}").status_code == 204
    second = _create(client, "删除偏好后闹铃", remind_at="2026-12-18T23:30:00+08:00")
    outcomes = run_once(factory, notifier, _at(23, 30))
    assert [(o["task_id"], o["status"]) for o in outcomes] == [(second["id"], "已发送")]
    assert len(notifier.calls) == 1
    assert first["id"] != second["id"]


def test_notification_exception_recorded_without_breaking_api__AC_70(
    env: tuple[TestClient, Path, sessionmaker[Session]],
) -> None:
    client, db_file, factory = env
    task = _create(client, "通知报错", due_at="2026-12-18T10:30:00+08:00", remind_leads=[60])
    notifier = FakeNotifier(exc=RuntimeError("notification permission denied"))
    outcomes = run_once(factory, notifier, datetime(2026, 12, 18, 10, 0, tzinfo=TZ))
    assert [(o["task_id"], o["status"]) for o in outcomes] == [(task["id"], "失败")]
    assert len(notifier.calls) == 1
    assert _records(db_file)[0]["status"] == "失败"

    # 主流程仍可用
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/views/alarm").status_code == 200
    assert client.get(f"/api/tasks/{task['id']}").status_code == 200


def test_winotify_notifier_sound_and_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class FakeNotification:
        def __init__(self, *, app_id: str, title: str, msg: str, duration: str) -> None:
            seen["init"] = {"app_id": app_id, "title": title, "msg": msg, "duration": duration}
            seen["audio"] = None

        def set_audio(self, sound: object, loop: bool) -> None:
            seen["audio"] = (sound, loop)

        def show(self) -> None:
            seen["shown"] = True

    fake = types.ModuleType("winotify")
    fake.Notification = FakeNotification  # type: ignore[attr-defined]
    fake.audio = types.SimpleNamespace(Default="default-sound")  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "winotify", fake)

    notifier = WinotifyNotifier()
    result = notifier.send(title="Andy · 闹铃", message="闹铃：写作业", sound="默认")
    assert result.status == "已发送"
    assert seen["shown"] is True
    assert seen["audio"] == ("default-sound", False)
    assert seen["init"]["msg"] == "闹铃：写作业"

    seen["audio"] = None
    result = notifier.send(title="Andy · 闹铃", message="闹铃：写作业", sound="静音")
    assert result.status == "已发送"
    assert seen["audio"] is None

    class BrokenNotification(FakeNotification):
        def show(self) -> None:
            raise RuntimeError("系统拒绝了通知")

    fake.Notification = BrokenNotification  # type: ignore[attr-defined]
    failed = notifier.send(title="标题", message="正文", sound="默认")
    assert failed.status == "失败"
    assert "系统拒绝了通知" in (failed.error or "")
    assert failed.guidance
    assert "通知" in failed.guidance
    assert GUIDANCE_TEXT


def test_winotify_notifier_missing_dependency_returns_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "winotify", None)
    result = WinotifyNotifier().send(title="标题", message="正文")
    assert result.status == "失败"
    assert result.error
    assert result.guidance
