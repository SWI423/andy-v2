"""G5–G7 体验修正：任务编辑入口 + 视图卡片归属（抽屉关闭）测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def _create(client: TestClient, title: str, **extra: object) -> dict:
    resp = client.post("/api/tasks", json={"title": title, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_task_edit_ui_assets(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    html = client.get("/").text
    for snippet in (
        'id="edit-task-btn"',
        'id="edit-form"',
        'id="edit-title"',
        'id="edit-due_at"',
        'id="edit-remind_at"',
        'id="edit-category"',
        'id="edit-priority"',
        'id="edit-tags"',
        'id="edit-remind-leads"',
        'id="edit-remind-sound"',
        'id="edit-note"',
        'id="edit-save-btn"',
        'id="edit-cancel-btn"',
        'id="detail-status"',
    ):
        assert snippet in html, snippet
    assert 'id="create-note" rows="2" maxlength="160"' in html
    assert 'id="note-input" rows="2" maxlength="160"' in html

    app_js = client.get("/static/app.js").text
    for snippet in (
        "openEdit",
        "closeEdit",
        "edit-form",
        "api.patch",
        "remind_leads",
        "save-note-btn",
        "window.andyOpenTask",
    ):
        assert snippet in app_js, snippet


def test_tab_switch_closes_timeline_drawer_assets(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    timeline_js = client.get("/static/timeline.js").text
    marker = 'window.addEventListener("andy:tab-shown"'
    assert marker in timeline_js
    block = timeline_js[timeline_js.index(marker) :]
    assert "closeDrawer();" in block
    assert "在任务页编辑" in timeline_js
    assert "window.andyOpenTask" in timeline_js
    styles = client.get("/static/styles.css").text
    assert ".edit-form" in styles
    assert ".d-actions" in styles


def test_task_patch_covers_full_edit_surface(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    task = _create(
        client,
        "旧标题",
        due_at="2026-12-21T09:00:00+08:00",
        category="学习",
        priority="中",
    )
    task_id = task["id"]
    resp = client.patch(
        f"/api/tasks/{task_id}",
        json={
            "title": "新标题",
            "due_at": "2026-12-22T10:30:00+08:00",
            "category": "工作",
            "priority": "高",
            "tags": ["周报", "重要"],
            "remind_leads": [120, 30],
            "remind_sound": "静音",
            "progress_note": "已经写完一半",
        },
    )
    assert resp.status_code == 200, resp.text
    edited = resp.json()["task"]
    assert edited["title"] == "新标题"
    assert edited["due_at"].startswith("2026-12-22T10:30:00")
    assert edited["category"] == "工作"
    assert edited["priority"] == "高"
    assert edited["tags"] == ["周报", "重要"]
    assert edited["remind_leads"] == [120, 30]
    assert edited["remind_sound"] == "静音"
    assert edited["progress_note"] == "已经写完一半"

    # 清空截止时间并单独设置一次性闹铃（前端编辑表单同路径）
    resp = client.patch(
        f"/api/tasks/{task_id}",
        json={"due_at": None, "remind_at": "2026-12-22T20:00:00+08:00"},
    )
    assert resp.status_code == 200, resp.text
    alarm_task = resp.json()["task"]
    assert alarm_task["due_at"] is None
    assert alarm_task["remind_at"].startswith("2026-12-22T20:00:00")

    # 重新设置截止时间后后端自动清空一次性闹铃
    resp = client.patch(
        f"/api/tasks/{task_id}",
        json={"due_at": "2026-12-23T08:00:00+08:00", "remind_at": None},
    )
    assert resp.status_code == 200, resp.text
    final = resp.json()["task"]
    assert final["due_at"].startswith("2026-12-23T08:00:00")
    assert final["remind_at"] is None

    fetched = client.get(f"/api/tasks/{task_id}").json()
    assert fetched["title"] == "新标题"
    assert fetched["tags"] == ["周报", "重要"]
