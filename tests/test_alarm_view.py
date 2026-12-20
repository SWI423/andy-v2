"""T09 闹铃视图与任务提醒设置：AC-82、85、86 与契约口径（v3：未来提醒清单）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db.models import ReminderSnooze
from app.db.session import make_engine, make_session_factory
from app.services import views as views_module
from app.services.views import get_alarm_view

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 20, 10, 0, 0, tzinfo=TZ)


@pytest.fixture
def fixed_now(monkeypatch: pytest.MonkeyPatch) -> datetime:
    monkeypatch.setattr(views_module, "current_time", lambda: NOW)
    return NOW


def _create(client: TestClient, title: str, **extra: object) -> dict[str, object]:
    resp = client.post("/api/tasks", json={"title": title, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _ids(items: list[dict[str, object]]) -> list[int]:
    return [int(item["id"]) for item in items]  # type: ignore[arg-type]


def _upcoming_ids(items: list[dict[str, object]]) -> list[int]:
    return [int(item["task_id"]) for item in items]  # type: ignore[arg-type]


def test_alarm_view_groups__AC_82_85(api: tuple[TestClient, Path], fixed_now: datetime) -> None:
    client, _ = api
    no_due_no_remind = _create(client, "随时可做")
    no_due_future_alarm = _create(client, "未来闹铃", remind_at="2026-12-20T12:00:00+08:00")
    with_due = _create(client, "有截止", due_at="2026-12-20T14:00:00+08:00")
    done = _create(client, "已完成", remind_at="2026-12-20T12:00:00+08:00")
    cancelled = _create(client, "已取消", remind_at="2026-12-20T12:00:00+08:00")
    assert client.patch(f"/api/tasks/{done['id']}", json={"status": "已完成"}).status_code == 200
    assert (
        client.patch(f"/api/tasks/{cancelled['id']}", json={"status": "已取消"}).status_code == 200
    )

    body = client.get("/api/views/alarm").json()
    assert set(body) == {"upcoming", "without_reminder"}
    assert _ids(body["without_reminder"]) == [no_due_no_remind["id"]]

    upcoming_by_task = {int(item["task_id"]): item for item in body["upcoming"]}  # type: ignore[arg-type]
    assert set(upcoming_by_task) == {no_due_future_alarm["id"], with_due["id"]}
    assert upcoming_by_task[no_due_future_alarm["id"]]["kind"] == "闹铃"
    assert upcoming_by_task[with_due["id"]]["kind"] == "截止提前"
    # 默认提前量 [1440, 60]：1440 档已过点（不列），只有 60 档是未来
    assert upcoming_by_task[with_due["id"]]["lead_minutes"] == 60
    assert done["id"] not in _upcoming_ids(body["upcoming"])
    assert cancelled["id"] not in _upcoming_ids(body["upcoming"])


def test_alarm_view_status_boundaries__AC_85(
    api: tuple[TestClient, Path], fixed_now: datetime
) -> None:
    client, _ = api
    task = _create(client, "改状态测试", remind_at="2026-12-20T12:00:00+08:00")

    def in_upcoming() -> bool:
        return task["id"] in _upcoming_ids(client.get("/api/views/alarm").json()["upcoming"])

    assert in_upcoming()
    for status in ("已完成", "已提交", "已取消"):
        assert client.patch(f"/api/tasks/{task['id']}", json={"status": status}).status_code == 200
        assert not in_upcoming(), status
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "在做"}).status_code == 200
    assert in_upcoming()


def test_alarm_remind_at_set_and_clear__AC_86(
    api: tuple[TestClient, Path], fixed_now: datetime
) -> None:
    client, _ = api
    task = _create(client, "补设提醒任务")
    body = client.get("/api/views/alarm").json()
    assert _ids(body["without_reminder"]) == [task["id"]]
    assert _upcoming_ids(body["upcoming"]) == []

    resp = client.patch(f"/api/tasks/{task['id']}", json={"remind_at": "2026-12-20T12:00:00+08:00"})
    assert resp.status_code == 200
    body = client.get("/api/views/alarm").json()
    assert body["without_reminder"] == []
    assert [i for i in body["upcoming"] if i["task_id"] == task["id"]][0]["kind"] == "闹铃"

    resp = client.patch(f"/api/tasks/{task['id']}", json={"remind_at": None})
    assert resp.status_code == 200
    body = client.get("/api/views/alarm").json()
    assert _ids(body["without_reminder"]) == [task["id"]]
    assert task["id"] not in _upcoming_ids(body["upcoming"])


def test_alarm_due_task_clears_remind_at__C_A2(
    api: tuple[TestClient, Path], fixed_now: datetime
) -> None:
    client, _ = api
    task = _create(
        client,
        "同时给截止和闹铃",
        due_at="2026-12-20T14:00:00+08:00",
        remind_at="2026-12-20T12:00:00+08:00",
    )
    assert task["remind_at"] is None
    body = client.get("/api/views/alarm").json()
    kinds = [i["kind"] for i in body["upcoming"] if i["task_id"] == task["id"]]
    assert kinds == ["截止提前"]
    assert body["without_reminder"] == []


def test_alarm_upcoming_ordering__C_A3(api: tuple[TestClient, Path], fixed_now: datetime) -> None:
    client, _ = api
    later_alarm = _create(client, "晚闹铃", remind_at="2026-12-20T12:00:00+08:00")
    due_13 = _create(client, "截止13点", due_at="2026-12-20T14:00:00+08:00")  # 60 档 = 13:00
    sooner_alarm = _create(client, "早闹铃", remind_at="2026-12-20T11:00:00+08:00")

    body = client.get("/api/views/alarm").json()
    ordered = [(i["task_id"], i["trigger_at"]) for i in body["upcoming"]]
    assert [task_id for task_id, _ in ordered] == [
        sooner_alarm["id"],
        later_alarm["id"],
        due_13["id"],
    ]


def test_alarm_upcoming_includes_snooze__C_A6(
    api: tuple[TestClient, Path], fixed_now: datetime
) -> None:
    client, db_file = api
    task = _create(client, "延后测试", due_at="2026-12-20T14:00:00+08:00", remind_leads=[60])
    engine = make_engine(db_file)
    factory = make_session_factory(engine)
    try:
        with factory() as session:
            session.add(
                ReminderSnooze(
                    task_id=int(task["id"]),  # type: ignore[arg-type]
                    kind="截止提前",
                    lead_minutes=60,
                    snooze_until="2026-12-20T12:30:00+08:00",
                    status="待提醒",
                    created_at="2026-12-20T10:00:00+08:00",
                    updated_at="2026-12-20T10:00:00+08:00",
                )
            )
            session.commit()
        with factory() as session:
            body = get_alarm_view(session, NOW)
        snoozed = [i for i in body["upcoming"] if i["kind"] == "延后"]
        assert [i["task_id"] for i in snoozed] == [task["id"]]
        assert snoozed[0]["trigger_at"] == "2026-12-20T12:30:00+08:00"
    finally:
        engine.dispose()


def test_task_remind_sound_uses_setting_default__C_A5(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    resp = client.put(
        "/api/settings",
        json={"remind_lead_minutes": [120], "remind_sound_default": "静音"},
    )
    assert resp.status_code == 200

    default_task = _create(client, "跟随默认提示音")
    explicit_task = _create(client, "显式提示音", remind_sound="默认")
    assert default_task["remind_sound"] == "静音"
    assert explicit_task["remind_sound"] == "默认"

    # 任务级提前量不受全局默认影响；未显式设置仍为 NULL（调度时读全局）
    assert default_task["remind_leads"] is None


def test_alarm_frontend_assets__C_A4(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    html = client.get("/").text
    for snippet in (
        'data-tab="alarm"',
        'id="tab-alarm"',
        'id="alarm-editor"',
        'id="alarm-remind-at"',
        'id="remind_at"',
        "/static/alarm.js",
        "未设提醒",
        "即将到来的提醒",
        "alarm-upcoming-list",
    ):
        assert snippet in html, snippet
    alarm_js = client.get("/static/alarm.js")
    assert alarm_js.status_code == 200
    for snippet in (
        "/api/views/alarm",
        "/api/tasks/",
        "PATCH",
        "upcoming",
        "without_reminder",
        "设置提醒",
        "去编辑",
        "trigger_at",
        "提醒",
        "textContent",
    ):
        assert snippet in alarm_js.text, snippet
    assert "innerHTML" not in alarm_js.text

    styles = client.get("/static/styles.css").text
    for snippet in (
        ".alarm-grid",
        ".alarm-item",
        ".alarm-guide",
        ".alarm-editor",
        ".alarm-item-kind",
    ):
        assert snippet in styles
