"""T09 闹铃视图与任务提醒设置：AC-82、85、86 与契约口径。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def _create(client: TestClient, title: str, **extra: object) -> dict[str, object]:
    resp = client.post("/api/tasks", json={"title": title, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _ids(items: list[dict[str, object]]) -> list[int]:
    return [int(item["id"]) for item in items]  # type: ignore[arg-type]


def test_alarm_view_groups__AC_82_85(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    no_due_no_remind = _create(client, "随时可做")
    no_due_with_remind = _create(client, "明天交材料", remind_at="2026-12-21T09:00:00+08:00")
    with_due = _create(client, "有截止", due_at="2026-12-22T18:00:00+08:00")
    done = _create(client, "已完成闹铃", remind_at="2026-12-21T10:00:00+08:00")
    cancelled = _create(client, "已取消闹铃", remind_at="2026-12-21T11:00:00+08:00")
    assert client.patch(f"/api/tasks/{done['id']}", json={"status": "已完成"}).status_code == 200
    assert (
        client.patch(f"/api/tasks/{cancelled['id']}", json={"status": "已取消"}).status_code == 200
    )

    resp = client.get("/api/views/alarm")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"deadline_reminder", "with_reminder", "without_reminder"}
    assert _ids(body["with_reminder"]) == [no_due_with_remind["id"]]
    assert _ids(body["without_reminder"]) == [no_due_no_remind["id"]]
    assert _ids(body["deadline_reminder"]) == [with_due["id"]]
    assert with_due["id"] not in _ids(body["with_reminder"]) + _ids(body["without_reminder"])
    assert done["id"] not in _ids(body["with_reminder"]) + _ids(body["without_reminder"]) + _ids(
        body["deadline_reminder"]
    )
    assert cancelled["id"] not in _ids(body["with_reminder"]) + _ids(
        body["without_reminder"]
    ) + _ids(body["deadline_reminder"])


def test_alarm_view_done_reopened_and_submitted__AC_85(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    task = _create(client, "改状态测试", remind_at="2026-12-21T09:00:00+08:00")

    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "已完成"}).status_code == 200
    body = client.get("/api/views/alarm").json()
    assert task["id"] not in _ids(body["with_reminder"]) + _ids(body["without_reminder"])

    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "在做"}).status_code == 200
    body = client.get("/api/views/alarm").json()
    assert _ids(body["with_reminder"]) == [task["id"]]
    assert body["with_reminder"][0]["remind_at"] == "2026-12-21T09:00:00+08:00"

    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "已提交"}).status_code == 200
    body = client.get("/api/views/alarm").json()
    assert _ids(body["with_reminder"]) == [task["id"]]

    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "已取消"}).status_code == 200
    body = client.get("/api/views/alarm").json()
    assert task["id"] not in _ids(body["with_reminder"]) + _ids(body["without_reminder"])


def test_alarm_remind_at_set_and_clear__AC_86(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    task = _create(client, "补设提醒任务")
    body = client.get("/api/views/alarm").json()
    assert _ids(body["without_reminder"]) == [task["id"]]
    assert body["without_reminder"][0]["remind_at"] is None

    resp = client.patch(f"/api/tasks/{task['id']}", json={"remind_at": "2026-12-21T08:30:00+08:00"})
    assert resp.status_code == 200
    body = client.get("/api/views/alarm").json()
    assert _ids(body["with_reminder"]) == [task["id"]]
    assert body["with_reminder"][0]["remind_at"] == "2026-12-21T08:30:00+08:00"
    assert body["without_reminder"] == []

    resp = client.patch(f"/api/tasks/{task['id']}", json={"remind_at": None})
    assert resp.status_code == 200
    body = client.get("/api/views/alarm").json()
    assert body["with_reminder"] == []
    assert _ids(body["without_reminder"]) == [task["id"]]


def test_alarm_due_task_clears_remind_at__C_A2(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    task = _create(
        client,
        "同时给截止和闹铃",
        due_at="2026-12-22T18:00:00+08:00",
        remind_at="2026-12-21T09:00:00+08:00",
    )
    assert task["due_at"] == "2026-12-22T18:00:00+08:00"
    assert task["remind_at"] is None
    body = client.get("/api/views/alarm").json()
    assert _ids(body["deadline_reminder"]) == [task["id"]]
    assert body["with_reminder"] == []
    assert body["without_reminder"] == []


def test_alarm_group_ordering__C_A3(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    later = _create(client, "晚一点", remind_at="2026-12-21T12:00:00+08:00")
    sooner = _create(client, "早一点", remind_at="2026-12-21T08:00:00+08:00")
    first = _create(client, "先建未设")
    second = _create(client, "后建未设")

    body = client.get("/api/views/alarm").json()
    assert _ids(body["with_reminder"]) == [sooner["id"], later["id"]]
    assert _ids(body["without_reminder"]) == [second["id"], first["id"]]
    assert body["deadline_reminder"] == []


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
        "已设提醒",
        "截止提醒",
        "alarm-deadline-list",
    ):
        assert snippet in html, snippet
    alarm_js = client.get("/static/alarm.js")
    assert alarm_js.status_code == 200
    for snippet in (
        "/api/views/alarm",
        "/api/tasks/",
        "PATCH",
        "deadline_reminder",
        "with_reminder",
        "without_reminder",
        "设置提醒",
        "修改提醒",
        "清除",
        "在任务页编辑",
        "提醒",
        "textContent",
    ):
        assert snippet in alarm_js.text, snippet
    assert "innerHTML" not in alarm_js.text

    styles = client.get("/static/styles.css").text
    for snippet in (".alarm-grid", ".alarm-item", ".alarm-guide", ".alarm-editor"):
        assert snippet in styles
