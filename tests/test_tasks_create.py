"""T04 任务录入与详情：AC-10–16、AC-22 与 P3 契约异常。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.timeutil import now_iso


def _connect(db_file: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_file)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    return conn


def _task_count(db_file: Path) -> int:
    conn = _connect(db_file)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM task").fetchone()[0])
    finally:
        conn.close()


def _insert_goal(db_file: Path, title: str = "蓝桥杯") -> int:
    conn = _connect(db_file)
    try:
        stamp = now_iso()
        cur = conn.execute(
            "INSERT INTO goal "
            "(title, background, deadline, milestones, status, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (
                title,
                "基础一般",
                "2027-04-01T00:00:00+08:00",
                '[{"title":"第一周"}]',
                "进行中",
                stamp,
                stamp,
            ),
        )
        conn.commit()
        return int(cur.lastrowid or 0)
    finally:
        conn.close()


def _assert_error(resp: Any, status_code: int, code: str, field: str | None = None) -> None:
    assert resp.status_code == status_code
    body = resp.json()
    assert body["code"] == code
    assert isinstance(body["message"], str) and body["message"]
    if field is not None:
        assert body["field"] == field


def test_create_task_full__AC_10(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    payload = {
        "title": "高数作业",
        "due_at": "2026-12-20T23:59:00+08:00",
        "category": "学习",
        "priority": "高",
    }
    resp = client.post("/api/tasks", json=payload)
    assert resp.status_code == 201
    task = resp.json()
    assert isinstance(task["id"], int) and task["id"] > 0
    assert task["title"] == "高数作业"
    assert task["due_at"] == "2026-12-20T23:59:00+08:00"
    assert task["source"] == "手动"
    assert task["status"] == "未开始"
    assert task["category"] == "学习"
    assert task["priority"] == "高"
    assert task["tags"] == []
    assert task["depends_on"] == []
    assert task["goal"] is None
    assert task["created_at"].endswith("+08:00")
    assert task["updated_at"].endswith("+08:00")
    conn = _connect(db_file)
    try:
        row = conn.execute("SELECT * FROM task WHERE id=?", (task["id"],)).fetchone()
        assert row is not None
        assert row["title"] == "高数作业"
        assert row["source"] == "手动"
        assert row["status"] == "未开始"
    finally:
        conn.close()


def test_create_task_title_only__AC_11(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    resp = client.post("/api/tasks", json={"title": "买牛奶"})
    assert resp.status_code == 201
    task = resp.json()
    assert task["due_at"] is None
    assert task["category"] == "其他"
    assert task["priority"] == "中"
    assert task["source"] == "手动"
    assert task["status"] == "未开始"
    assert task["tags"] == []
    assert task["depends_on"] == []
    assert task["progress_note"] is None
    assert task["remind_sound"] == "默认"
    assert task["remind_at"] is None
    assert task["remind_leads"] is None
    assert task["created_at"].endswith("+08:00")
    assert task["updated_at"].endswith("+08:00")


def test_create_task_title_blank__AC_12(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    for title in ("   ", ""):
        resp = client.post("/api/tasks", json={"title": title})
        _assert_error(resp, 400, "TASK_TITLE_REQUIRED", "title")
    assert _task_count(db_file) == 0


def test_create_task_title_too_long__AC_13(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    resp = client.post("/api/tasks", json={"title": "字" * 101})
    _assert_error(resp, 400, "TASK_TITLE_TOO_LONG", "title")
    assert _task_count(db_file) == 0

    ok = client.post("/api/tasks", json={"title": "字" * 100})
    assert ok.status_code == 201


def test_create_task_invalid_datetime__AC_14(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    resp = client.post("/api/tasks", json={"title": "实验报告", "due_at": "2026-13-45"})
    _assert_error(resp, 400, "INVALID_DATETIME", "due_at")
    assert _task_count(db_file) == 0


def test_create_task_yesterday_due__AC_15(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    resp = client.post(
        "/api/tasks", json={"title": "补交作业", "due_at": "2026-12-17T23:59:00+08:00"}
    )
    assert resp.status_code == 201
    assert resp.json()["due_at"] == "2026-12-17T23:59:00+08:00"


def test_create_task_defaults_category_priority__AC_16(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    resp = client.post("/api/tasks", json={"title": "倒垃圾"})
    assert resp.status_code == 201
    task = resp.json()
    assert task["category"] == "其他"
    assert task["priority"] == "中"


def test_create_task_goal_requires_due__C_01(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    goal_id = _insert_goal(db_file)
    resp = client.post("/api/tasks", json={"title": "写周报", "goal_id": goal_id})
    _assert_error(resp, 400, "VALIDATION_ERROR", "due_at")
    assert _task_count(db_file) == 0

    ok = client.post(
        "/api/tasks",
        json={"title": "写周报", "goal_id": goal_id, "due_at": "2026-12-20T10:00:00+08:00"},
    )
    assert ok.status_code == 201
    task = ok.json()
    assert task["goal"] == {"id": goal_id, "title": "蓝桥杯"}
    assert task["goal_id"] == goal_id


def test_create_task_goal_not_found__C_02(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    resp = client.post(
        "/api/tasks",
        json={"title": "x", "due_at": "2026-12-20T10:00:00+08:00", "goal_id": 99999},
    )
    _assert_error(resp, 404, "GOAL_NOT_FOUND", "goal_id")
    assert _task_count(db_file) == 0


def test_create_task_remind_leads_invalid__C_03(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    bad_values: list[list[int] | None] = [[], [0], [43201], [60, 60], [60] * 21]
    for leads in bad_values:
        resp = client.post("/api/tasks", json={"title": "x", "remind_leads": leads})
        _assert_error(resp, 400, "REMIND_LEADS_INVALID", "remind_leads")
    assert _task_count(db_file) == 0

    ok = client.post("/api/tasks", json={"title": "x", "remind_leads": [120]})
    assert ok.status_code == 201
    assert ok.json()["remind_leads"] == [120]


def test_create_task_due_clears_remind_at__C_04(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    resp = client.post(
        "/api/tasks",
        json={
            "title": "x",
            "due_at": "2026-12-20T10:00:00+08:00",
            "remind_at": "2026-12-20T09:00:00+08:00",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["remind_at"] is None
    conn = _connect(db_file)
    try:
        row = conn.execute("SELECT remind_at FROM task").fetchone()
        assert row["remind_at"] is None
    finally:
        conn.close()


def test_create_task_accepts_date_and_naive__C_05(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    r1 = client.post("/api/tasks", json={"title": "a", "due_at": "2026-12-20"})
    assert r1.status_code == 201
    assert r1.json()["due_at"] == "2026-12-20T00:00:00+08:00"

    r2 = client.post("/api/tasks", json={"title": "b", "due_at": "2026-12-20T23:59"})
    assert r2.status_code == 201
    assert r2.json()["due_at"] == "2026-12-20T23:59:00+08:00"


def test_get_task_detail__AC_22(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    goal_id = _insert_goal(db_file)
    a = client.post(
        "/api/tasks",
        json={
            "title": "任务 A",
            "progress_note": "Prim 写完了",
            "goal_id": goal_id,
            "due_at": "2026-12-21T10:00:00+08:00",
        },
    ).json()
    b = client.post("/api/tasks", json={"title": "任务 B"}).json()
    conn = _connect(db_file)
    try:
        conn.execute(
            "INSERT INTO task_dependency (task_id, depends_on_task_id) VALUES (?,?)",
            (b["id"], a["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    resp = client.get(f"/api/tasks/{b['id']}")
    assert resp.status_code == 200
    task = resp.json()
    assert task["title"] == "任务 B"
    assert task["depends_on"] == [a["id"]]
    assert task["progress_note"] is None

    detail_a = client.get(f"/api/tasks/{a['id']}").json()
    assert detail_a["progress_note"] == "Prim 写完了"
    assert detail_a["goal"] == {"id": goal_id, "title": "蓝桥杯"}
    assert detail_a["due_at"] == "2026-12-21T10:00:00+08:00"


def test_get_task_progress_note_empty__AC_22(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    created = client.post("/api/tasks", json={"title": "只有标题"}).json()
    resp = client.get(f"/api/tasks/{created['id']}")
    assert resp.status_code == 200
    task = resp.json()
    assert task["progress_note"] is None
    assert task["category"] == "其他"
    assert task["priority"] == "中"
    assert task["status"] == "未开始"


def test_get_task_not_found__C_06(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    resp = client.get("/api/tasks/99999")
    _assert_error(resp, 404, "TASK_NOT_FOUND")
