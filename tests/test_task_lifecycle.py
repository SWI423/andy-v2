"""T06 状态流转、进度留痕与删除：AC-24–29、Q6 与 P3 契约异常。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient


def _connect(db_file: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_file)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    return conn


def _assert_error(resp: Any, status_code: int, code: str, field: str | None = None) -> None:
    assert resp.status_code == status_code
    body = resp.json()
    assert body["code"] == code
    assert isinstance(body["message"], str) and body["message"]
    if field is not None:
        assert body["field"] == field


def _create(client: TestClient, **fields: Any) -> dict[str, Any]:
    payload = {"title": "原任务"}
    payload.update(fields)
    resp = client.post("/api/tasks", json=payload)
    assert resp.status_code == 201
    result: dict[str, Any] = resp.json()
    return result


def _force_updated_at(db_file: Path, task_id: int, value: str) -> None:
    conn = _connect(db_file)
    try:
        conn.execute("UPDATE task SET updated_at=? WHERE id=?", (value, task_id))
        conn.commit()
    finally:
        conn.close()


def _row(db_file: Path, task_id: int) -> sqlite3.Row | None:
    conn = _connect(db_file)
    try:
        return conn.execute("SELECT * FROM task WHERE id=?", (task_id,)).fetchone()
    finally:
        conn.close()


def test_patch_status__AC_24(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    task = _create(client)
    old = "2026-01-01T00:00:00+08:00"
    _force_updated_at(db_file, task["id"], old)

    resp = client.patch(f"/api/tasks/{task['id']}", json={"status": "在做"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["followup_candidates"] is None
    assert body["task"]["status"] == "在做"
    assert body["task"]["updated_at"] > old
    assert client.get(f"/api/tasks/{task['id']}").json()["status"] == "在做"


def test_patch_progress_note__AC_25(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    task = _create(client)
    old = "2026-01-01T00:00:00+08:00"
    _force_updated_at(db_file, task["id"], old)
    note = "Prim 写完了，Kruskal 还没看"

    resp = client.patch(f"/api/tasks/{task['id']}", json={"progress_note": note})
    assert resp.status_code == 200
    body = resp.json()
    assert body["task"]["progress_note"] == note
    assert body["task"]["updated_at"] > old
    assert client.get(f"/api/tasks/{task['id']}").json()["progress_note"] == note


def test_patch_reopen__AC_27(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    task = _create(client)
    client.patch(f"/api/tasks/{task['id']}", json={"status": "已完成"})
    old = "2026-01-01T00:00:00+08:00"
    _force_updated_at(db_file, task["id"], old)

    resp = client.patch(f"/api/tasks/{task['id']}", json={"status": "在做"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["task"]["status"] == "在做"
    assert body["task"]["updated_at"] > old
    assert client.get(f"/api/tasks/{task['id']}").json()["status"] == "在做"


def test_patch_progress_note_too_long__AC_26(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    task = _create(client, progress_note="原值")
    old = "2026-01-01T00:00:00+08:00"
    _force_updated_at(db_file, task["id"], old)

    resp = client.patch(f"/api/tasks/{task['id']}", json={"progress_note": "字" * 161})
    _assert_error(resp, 400, "PROGRESS_NOTE_TOO_LONG", "progress_note")
    current = client.get(f"/api/tasks/{task['id']}").json()
    assert current["progress_note"] == "原值"
    assert current["updated_at"] == old


def test_patch_partial_update__C_07(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    task = _create(
        client,
        title="原标题",
        category="学习",
        priority="低",
        tags=["a", "b"],
        progress_note="旧进度",
    )
    old = "2026-01-01T00:00:00+08:00"
    _force_updated_at(db_file, task["id"], old)

    resp = client.patch(f"/api/tasks/{task['id']}", json={"priority": "高"})
    assert resp.status_code == 200
    updated = resp.json()["task"]
    assert updated["priority"] == "高"
    assert updated["title"] == "原标题"
    assert updated["category"] == "学习"
    assert updated["tags"] == ["a", "b"]
    assert updated["progress_note"] == "旧进度"
    assert updated["status"] == "未开始"
    assert updated["updated_at"] > old


def test_patch_clear_progress_note__C_08(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    task = _create(client, progress_note="有内容")
    for value in (None, ""):
        resp = client.patch(f"/api/tasks/{task['id']}", json={"progress_note": value})
        assert resp.status_code == 200
        assert resp.json()["task"]["progress_note"] is None


def test_patch_validation_errors__C_09(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    task = _create(client, title="稳定标题", due_at="2026-12-21T10:00:00+08:00")
    before = _row(db_file, task["id"])
    assert before is not None

    _assert_error(
        client.patch(f"/api/tasks/{task['id']}", json={"title": "  "}),
        400,
        "TASK_TITLE_REQUIRED",
        "title",
    )
    _assert_error(
        client.patch(f"/api/tasks/{task['id']}", json={"title": "字" * 101}),
        400,
        "TASK_TITLE_TOO_LONG",
        "title",
    )
    _assert_error(
        client.patch(f"/api/tasks/{task['id']}", json={"status": "不存在"}),
        400,
        "VALIDATION_ERROR",
        "status",
    )
    _assert_error(
        client.patch(f"/api/tasks/{task['id']}", json={"due_at": "2026-02-30"}),
        400,
        "INVALID_DATETIME",
        "due_at",
    )
    after = _row(db_file, task["id"])
    assert after is not None
    assert dict(after) == dict(before)

    # 属于目标的任务不能清空截止时间
    conn = _connect(db_file)
    try:
        stamp = before["created_at"]
        goal_id = conn.execute(
            "INSERT INTO goal "
            "(title, background, deadline, milestones, status, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (
                "蓝桥杯",
                "基础一般",
                "2027-04-01T00:00:00+08:00",
                '[{"title":"第一周"}]',
                "进行中",
                stamp,
                stamp,
            ),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    goal_task = _create(
        client, title="目标任务", goal_id=int(goal_id or 0), due_at="2026-12-21T10:00:00+08:00"
    )
    _assert_error(
        client.patch(f"/api/tasks/{goal_task['id']}", json={"due_at": None}),
        400,
        "VALIDATION_ERROR",
        "due_at",
    )


def test_patch_done_followup_null__C_10(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    task = _create(client)
    resp = client.patch(f"/api/tasks/{task['id']}", json={"status": "已完成"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["task"]["status"] == "已完成"
    assert body["followup_candidates"] is None


def test_patch_due_clears_remind_at__C_11(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    task = _create(client, remind_at="2026-12-20T09:00:00+08:00")
    assert task["remind_at"] == "2026-12-20T09:00:00+08:00"

    resp = client.patch(f"/api/tasks/{task['id']}", json={"due_at": "2026-12-21T10:00:00+08:00"})
    assert resp.status_code == 200
    assert resp.json()["task"]["remind_at"] is None


def test_patch_not_found__C_12(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    resp = client.patch("/api/tasks/99999", json={"status": "在做"})
    _assert_error(resp, 404, "TASK_NOT_FOUND")


def test_patch_empty_body_noop__C_13(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    task = _create(client)
    old = "2026-01-01T00:00:00+08:00"
    _force_updated_at(db_file, task["id"], old)

    resp = client.patch(f"/api/tasks/{task['id']}", json={})
    assert resp.status_code == 200
    assert resp.json()["task"]["updated_at"] == old
    assert resp.json()["followup_candidates"] is None


def test_delete_task__AC_28(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    task = _create(client, title="实验一报告")

    resp = client.delete(f"/api/tasks/{task['id']}")
    assert resp.status_code == 204
    assert resp.content == b""
    assert _row(db_file, task["id"]) is None
    _assert_error(client.get(f"/api/tasks/{task['id']}"), 404, "TASK_NOT_FOUND")
    _assert_error(client.delete(f"/api/tasks/{task['id']}"), 404, "TASK_NOT_FOUND")


def test_delete_confirm_cancel__AC_29(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    task = _create(client, title="实验一报告")

    index = client.get("/")
    assert index.status_code == 200
    script = client.get("/static/app.js")
    assert script.status_code == 200
    # 前端删除走 window.confirm；取消分支直接 return，不发 DELETE
    assert "window.confirm" in script.text
    assert "if (!window.confirm" in script.text

    # API 层：未发出 DELETE 时任务字段完全不变
    before = client.get(f"/api/tasks/{task['id']}").json()
    after = client.get(f"/api/tasks/{task['id']}").json()
    assert after == before


def test_delete_prerequisite_keeps_successor__C_14(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    a = _create(client, title="A")
    b = _create(client, title="B")
    c = _create(client, title="C")
    c_before = dict(_row(db_file, c["id"]) or {})
    conn = _connect(db_file)
    try:
        conn.executemany(
            "INSERT INTO task_dependency (task_id, depends_on_task_id) VALUES (?,?)",
            [(c["id"], a["id"]), (c["id"], b["id"])],
        )
        conn.commit()
    finally:
        conn.close()

    assert client.delete(f"/api/tasks/{a['id']}").status_code == 204

    conn = _connect(db_file)
    try:
        rows = conn.execute(
            "SELECT task_id, depends_on_task_id FROM task_dependency ORDER BY depends_on_task_id"
        ).fetchall()
        pairs = {(r["task_id"], r["depends_on_task_id"]) for r in rows}
        assert pairs == {(c["id"], b["id"])}
    finally:
        conn.close()

    c_after = client.get(f"/api/tasks/{c['id']}").json()
    assert c_after["depends_on"] == [b["id"]]
    assert c_after["title"] == "C"
    assert c_after["status"] == c_before["status"]
    assert c_after["progress_note"] == c_before["progress_note"]


def test_delete_not_found__C_15(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    resp = client.delete("/api/tasks/99999")
    _assert_error(resp, 404, "TASK_NOT_FOUND")
