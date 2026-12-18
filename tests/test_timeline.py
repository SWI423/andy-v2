"""T07 时间轨接口：TL-01–TL-04、过滤边界与契约异常。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

STAMP = "2026-12-01T00:00:00+08:00"


def _connect(db_file: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_file)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_goal(db_file: Path, title: str, milestones: str = "[]") -> int:
    conn = _connect(db_file)
    try:
        cur = conn.execute(
            "INSERT INTO goal (title, background, deadline, milestones, status, created_at, "
            "updated_at) VALUES (?, '背景', '2026-12-31T23:59:00+08:00', ?, '进行中', ?, ?)",
            (title, milestones, STAMP, STAMP),
        )
        conn.commit()
        assert cur.lastrowid is not None
        return int(cur.lastrowid)
    finally:
        conn.close()


def _insert_task(
    db_file: Path,
    *,
    title: str = "任务",
    due_at: str | None = None,
    status: str = "未开始",
    goal_id: int | None = None,
    category: str = "学习",
    priority: str = "中",
    remind_at: str | None = None,
) -> int:
    conn = _connect(db_file)
    try:
        cur = conn.execute(
            "INSERT INTO task (title, due_at, source, category, priority, tags, status, "
            "progress_note, goal_id, remind_at, remind_sound, created_at, updated_at) "
            "VALUES (?, ?, '手动', ?, ?, '[]', ?, NULL, ?, ?, '默认', ?, ?)",
            (title, due_at, category, priority, status, goal_id, remind_at, STAMP, STAMP),
        )
        conn.commit()
        assert cur.lastrowid is not None
        return int(cur.lastrowid)
    finally:
        conn.close()


def _lane_ids(lane: dict[str, Any]) -> list[int]:
    return [task["id"] for task in lane["tasks"]]


def _assert_error(resp: Any, status_code: int, code: str, field: str | None = None) -> None:
    assert resp.status_code == status_code
    body = resp.json()
    assert body["code"] == code
    if field is not None:
        assert body["field"] == field


def test_timeline_goal_lane__TL_01(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    goal1 = _insert_goal(db_file, "备战蓝桥杯")
    goal2 = _insert_goal(db_file, "考研复习")
    g1_late = _insert_task(
        db_file, title="刷题 2", due_at="2026-12-20T10:00:00+08:00", goal_id=goal1
    )
    g1_early = _insert_task(
        db_file, title="刷题 1", due_at="2026-12-18T09:00:00+08:00", goal_id=goal1
    )
    g2_task = _insert_task(
        db_file, title="背单词", due_at="2026-12-22T08:00:00+08:00", goal_id=goal2
    )

    resp = client.get("/api/timeline")
    body = resp.json()
    assert resp.status_code == 200
    lanes = body["lanes"]
    assert lanes[0]["kind"] == "goal"
    assert lanes[0]["goal_id"] == goal1
    assert lanes[0]["title"] == "备战蓝桥杯"
    assert _lane_ids(lanes[0]) == [g1_early, g1_late]
    assert lanes[1]["goal_id"] == goal2
    assert _lane_ids(lanes[1]) == [g2_task]
    assert lanes[-1]["kind"] == "single"
    for task in lanes[0]["tasks"]:
        assert set(task) == {"id", "title", "due_at", "status", "category", "priority"}


def test_timeline_single_lane__TL_02(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    goal = _insert_goal(db_file, "期末复习")
    goal_task = _insert_task(db_file, due_at="2026-12-20T10:00:00+08:00", goal_id=goal)
    single_late = _insert_task(db_file, due_at="2026-12-21T10:00:00+08:00")
    single_early = _insert_task(db_file, due_at="2026-12-19T10:00:00+08:00")

    body = client.get("/api/timeline").json()
    assert _lane_ids(body["lanes"][0]) == [goal_task]
    last = body["lanes"][-1]
    assert last["kind"] == "single"
    assert last["goal_id"] is None
    assert last["title"] == "单件任务"
    assert _lane_ids(last) == [single_early, single_late]


def test_timeline_excludes_cancelled__TL_03(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    goal = _insert_goal(db_file, "实验")
    cancelled_goal = _insert_task(
        db_file, due_at="2026-12-20T10:00:00+08:00", status="已取消", goal_id=goal
    )
    cancelled_single = _insert_task(db_file, due_at="2026-12-20T11:00:00+08:00", status="已取消")
    done = _insert_task(db_file, due_at="2026-12-20T12:00:00+08:00", status="已完成", goal_id=goal)
    submitted = _insert_task(db_file, due_at="2026-12-20T13:00:00+08:00", status="已提交")

    lanes = client.get("/api/timeline").json()["lanes"]
    all_ids = {task_id for lane in lanes for task_id in _lane_ids(lane)}
    assert {cancelled_goal, cancelled_single}.isdisjoint(all_ids)
    assert {done, submitted} <= all_ids
    assert _lane_ids(lanes[0]) == [done]
    assert _lane_ids(lanes[-1]) == [submitted]


def test_timeline_excludes_no_due__TL_04(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    no_due = _insert_task(db_file, due_at=None, remind_at="2026-12-19T09:00:00+08:00")
    with_due = _insert_task(db_file, due_at="2026-12-19T10:00:00+08:00")

    lanes = client.get("/api/timeline").json()["lanes"]
    all_ids = {task_id for lane in lanes for task_id in _lane_ids(lane)}
    assert no_due not in all_ids
    assert with_due in all_ids


def test_timeline_includes_overdue__C_L1(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    overdue = _insert_task(db_file, due_at="2026-12-17T10:00:00+08:00", status="在做")
    lanes = client.get("/api/timeline").json()["lanes"]
    assert _lane_ids(lanes[-1]) == [overdue]
    assert lanes[-1]["tasks"][0]["due_at"] == "2026-12-17T10:00:00+08:00"


def test_timeline_from_to_closed_interval__C_L2(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    times = [
        "2026-12-01T00:00:00+08:00",
        "2026-12-10T00:00:00+08:00",
        "2026-12-15T12:00:00+08:00",
        "2026-12-20T23:59:59+08:00",
        "2026-12-21T00:00:00+08:00",
    ]
    ids = [_insert_task(db_file, title=f"T{i}", due_at=value) for i, value in enumerate(times)]

    resp = client.get(
        "/api/timeline",
        params={
            "from": "2026-12-10T00:00:00+08:00",
            "to": "2026-12-20T23:59:59+08:00",
        },
    )
    body = resp.json()
    assert resp.status_code == 200
    assert body["from"] == "2026-12-10T00:00:00+08:00"
    assert body["to"] == "2026-12-20T23:59:59+08:00"
    assert _lane_ids(body["lanes"][-1]) == [ids[1], ids[2], ids[3]]

    date_only = client.get("/api/timeline", params={"from": "2026-12-10"})
    assert date_only.status_code == 200
    assert date_only.json()["from"] == "2026-12-10T00:00:00+08:00"
    assert date_only.json()["to"] is None
    assert _lane_ids(date_only.json()["lanes"][-1]) == ids[1:]

    full = client.get("/api/timeline")
    assert full.json()["from"] is None and full.json()["to"] is None
    assert _lane_ids(full.json()["lanes"][-1]) == ids


def test_timeline_goal_lane_milestones__C_L5(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    milestones = (
        '[{"title": "阶段一 · 基础", "start_at": "2026-12-15T00:00:00+08:00", '
        '"due_at": "2026-12-21T23:59:00+08:00", "acceptance": "完成基础题"}, '
        '{"title": "阶段二 · 冲刺", "start_at": "2026-12-22T00:00:00+08:00", '
        '"due_at": "2026-12-31T23:59:00+08:00"}]'
    )
    goal = _insert_goal(db_file, "备战蓝桥杯", milestones=milestones)
    task = _insert_task(db_file, due_at="2026-12-20T10:00:00+08:00", goal_id=goal)

    body = client.get("/api/timeline").json()
    lane = body["lanes"][0]
    assert lane["goal_id"] == goal
    assert lane["deadline"] == "2026-12-31T23:59:00+08:00"
    assert lane["milestones"] == [
        {
            "title": "阶段一 · 基础",
            "start_at": "2026-12-15T00:00:00+08:00",
            "due_at": "2026-12-21T23:59:00+08:00",
        },
        {
            "title": "阶段二 · 冲刺",
            "start_at": "2026-12-22T00:00:00+08:00",
            "due_at": "2026-12-31T23:59:00+08:00",
        },
    ]
    assert _lane_ids(lane) == [task]
    assert "deadline" not in body["lanes"][-1]
    assert "milestones" not in body["lanes"][-1]


def test_timeline_goal_milestone_legacy__C_L6(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    goal = _insert_goal(db_file, "旧目标", milestones='[{"title": "阶段一"}]')

    body = client.get("/api/timeline").json()
    lane = body["lanes"][0]
    assert lane["goal_id"] == goal
    assert lane["milestones"] == [{"title": "阶段一", "start_at": None, "due_at": None}]


def test_timeline_goal_without_milestones__C_L7(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    goal = _insert_goal(db_file, "空阶段目标", milestones="[]")
    task = _insert_task(db_file, due_at="2026-12-20T10:00:00+08:00", goal_id=goal)

    body = client.get("/api/timeline").json()
    lane = body["lanes"][0]
    assert lane["milestones"] == []
    assert lane["deadline"] == "2026-12-31T23:59:00+08:00"
    assert _lane_ids(lane) == [task]


def test_timeline_empty_lanes__C_L3(api: tuple[TestClient, Path]) -> None:
    client, db_file = api
    goal = _insert_goal(db_file, "空目标")
    task = _insert_task(db_file, due_at="2026-12-19T10:00:00+08:00")

    body = client.get("/api/timeline").json()
    assert len(body["lanes"]) == 2
    assert body["lanes"][0]["kind"] == "goal"
    assert body["lanes"][0]["goal_id"] == goal
    assert body["lanes"][0]["tasks"] == []
    assert body["lanes"][1]["kind"] == "single"
    assert _lane_ids(body["lanes"][1]) == [task]

    conn = _connect(db_file)
    try:
        conn.execute("DELETE FROM task WHERE id=?", (task,))
        conn.execute("DELETE FROM goal WHERE id=?", (goal,))
        conn.commit()
    finally:
        conn.close()

    empty_body = client.get("/api/timeline").json()
    assert empty_body["lanes"] == [
        {"kind": "single", "goal_id": None, "title": "单件任务", "tasks": []}
    ]


def test_timeline_invalid_query__C_L4(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    _assert_error(
        client.get("/api/timeline", params={"from": "2026-13-45"}),
        400,
        "INVALID_DATETIME",
        "from",
    )
    _assert_error(
        client.get("/api/timeline", params={"to": "not-a-date"}),
        400,
        "INVALID_DATETIME",
        "to",
    )
    _assert_error(
        client.get(
            "/api/timeline",
            params={
                "from": "2026-12-20T00:00:00+08:00",
                "to": "2026-12-10T00:00:00+08:00",
            },
        ),
        400,
        "VALIDATION_ERROR",
        "to",
    )
