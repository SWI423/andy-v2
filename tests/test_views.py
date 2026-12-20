"""T05 今日 / 本周 / 逾期三视图：AC-15、17–21、23 与契约口径。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.services.views as views_service

TZ = timezone(timedelta(hours=8))
FIXED_NOW = datetime(2026, 12, 18, 10, 0, 0, tzinfo=TZ)  # 周五
STAMP = "2026-12-01T00:00:00+08:00"


def _freeze(monkeypatch: pytest.MonkeyPatch, now: datetime = FIXED_NOW) -> None:
    monkeypatch.setattr(views_service, "current_time", lambda: now)


def _connect(db_file: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_file)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_task(
    db_file: Path,
    *,
    title: str = "任务",
    due_at: str | None = None,
    status: str = "未开始",
    goal_id: int | None = None,
    progress_note: str | None = None,
    category: str = "学习",
    priority: str = "中",
) -> int:
    conn = _connect(db_file)
    try:
        cur = conn.execute(
            "INSERT INTO task (title, due_at, source, category, priority, tags, status, "
            "progress_note, goal_id, remind_at, remind_sound, created_at, updated_at) "
            "VALUES (?, ?, '手动', ?, ?, '[]', ?, ?, ?, NULL, '默认', ?, ?)",
            (title, due_at, category, priority, status, progress_note, goal_id, STAMP, STAMP),
        )
        conn.commit()
        assert cur.lastrowid is not None
        return int(cur.lastrowid)
    finally:
        conn.close()


def _ids(resp: Any) -> list[int]:
    assert resp.status_code == 200
    return [item["id"] for item in resp.json()["items"]]


def test_today_view_boundaries__AC_17(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    yesterday = _insert_task(db_file, due_at="2026-12-17T23:59:59+08:00")
    today_start = _insert_task(db_file, due_at="2026-12-18T00:00:00+08:00")
    today_end = _insert_task(db_file, due_at="2026-12-18T23:59:59+08:00")
    tomorrow = _insert_task(db_file, due_at="2026-12-19T00:00:00+08:00")
    no_due = _insert_task(db_file, due_at=None)

    resp = client.get("/api/views/today")
    body = resp.json()
    assert resp.status_code == 200
    assert body["date"] == "2026-12-18"
    assert [item["id"] for item in body["items"]] == [today_start, today_end]
    assert {yesterday, tomorrow, no_due}.isdisjoint(set(_ids(resp)))


def test_today_includes_done_and_submitted__C_16(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    ids = {
        status: _insert_task(db_file, due_at="2026-12-18T12:00:00+08:00", status=status)
        for status in ("未开始", "在做", "已提交", "已完成")
    }
    resp = client.get("/api/views/today")
    items = resp.json()["items"]
    assert resp.status_code == 200
    assert {item["id"] for item in items} == set(ids.values())
    assert {item["status"] for item in items} == {"未开始", "在做", "已提交", "已完成"}


def test_today_empty__AC_21(api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = api
    _freeze(monkeypatch)
    resp = client.get("/api/views/today")
    assert resp.status_code == 200
    assert resp.json() == {"date": "2026-12-18", "items": []}


def test_today_returns_progress_note__AC_20(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    note = "Prim 写完了，Kruskal 还没看"
    with_note = _insert_task(db_file, due_at="2026-12-18T12:00:00+08:00", progress_note=note)
    without_note = _insert_task(db_file, due_at="2026-12-18T13:00:00+08:00")

    resp = client.get("/api/views/today")
    by_id = {item["id"]: item for item in resp.json()["items"]}
    assert resp.status_code == 200
    assert by_id[with_note]["progress_note"] == note
    assert by_id[without_note]["progress_note"] is None


def test_week_view_boundaries__AC_18(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    prev_sunday = _insert_task(db_file, due_at="2026-12-13T23:59:59+08:00")
    monday = _insert_task(db_file, due_at="2026-12-14T00:00:00+08:00")
    sunday = _insert_task(db_file, due_at="2026-12-20T23:59:59+08:00")
    next_monday = _insert_task(db_file, due_at="2026-12-21T00:00:00+08:00")
    no_due = _insert_task(db_file, due_at=None)
    submitted = _insert_task(db_file, due_at="2026-12-16T09:00:00+08:00", status="已提交")
    done = _insert_task(db_file, due_at="2026-12-17T09:00:00+08:00", status="已完成")

    resp = client.get("/api/views/week")
    body = resp.json()
    assert resp.status_code == 200
    assert body["week_start"] == "2026-12-14T00:00:00+08:00"
    assert body["week_end"] == "2026-12-21T00:00:00+08:00"
    assert {item["id"] for item in body["items"]} == {monday, sunday, submitted, done}
    assert {prev_sunday, next_monday, no_due}.isdisjoint(set(_ids(resp)))


def test_week_view_cross_year__C_17(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch, datetime(2026, 12, 31, 10, 0, 0, tzinfo=TZ))
    outside_before = _insert_task(db_file, due_at="2026-12-27T23:59:59+08:00")
    start = _insert_task(db_file, due_at="2026-12-28T00:00:00+08:00")
    end = _insert_task(db_file, due_at="2027-01-03T23:59:59+08:00")
    outside_after = _insert_task(db_file, due_at="2027-01-04T00:00:00+08:00")

    resp = client.get("/api/views/week")
    body = resp.json()
    assert resp.status_code == 200
    assert body["week_start"] == "2026-12-28T00:00:00+08:00"
    assert body["week_end"] == "2027-01-04T00:00:00+08:00"
    assert [item["id"] for item in body["items"]] == [start, end]
    assert {outside_before, outside_after}.isdisjoint(set(_ids(resp)))


def test_overdue_view__AC_19(api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    overdue_todo = _insert_task(db_file, due_at="2026-12-17T09:00:00+08:00", status="未开始")
    overdue_doing = _insert_task(db_file, due_at="2026-12-17T10:00:00+08:00", status="在做")
    overdue_done = _insert_task(db_file, due_at="2026-12-17T11:00:00+08:00", status="已完成")
    overdue_submitted = _insert_task(db_file, due_at="2026-12-17T12:00:00+08:00", status="已提交")
    overdue_cancelled = _insert_task(db_file, due_at="2026-12-17T13:00:00+08:00", status="已取消")
    future = _insert_task(db_file, due_at="2026-12-19T10:00:00+08:00", status="未开始")
    no_due = _insert_task(db_file, due_at=None, status="未开始")

    resp = client.get("/api/views/overdue")
    assert resp.status_code == 200
    assert {item["id"] for item in resp.json()["items"]} == {overdue_todo, overdue_doing}
    assert {overdue_done, overdue_submitted, overdue_cancelled, future, no_due}.isdisjoint(
        set(_ids(resp))
    )


def test_overdue_includes_yesterday_due__AC_15(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    task = _insert_task(db_file, due_at="2026-12-17T23:59:00+08:00", status="未开始")
    assert _ids(client.get("/api/views/overdue")) == [task]


def test_overdue_includes_today_past_due__C_18(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    task = _insert_task(db_file, due_at="2026-12-18T09:00:00+08:00", status="在做")
    assert _ids(client.get("/api/views/overdue")) == [task]
    assert _ids(client.get("/api/views/today")) == [task]


def test_overdue_boundary_equals_now__C_19(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    _insert_task(db_file, due_at="2026-12-18T10:00:00+08:00", status="在做")
    before = _insert_task(db_file, due_at="2026-12-18T09:59:59+08:00", status="在做")
    assert _ids(client.get("/api/views/overdue")) == [before]


def test_cancelled_excluded_from_all_three_views__AC_23(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    cancelled_today = _insert_task(db_file, due_at="2026-12-18T12:00:00+08:00", status="已取消")
    cancelled_past = _insert_task(db_file, due_at="2026-12-17T12:00:00+08:00", status="已取消")
    cancelled_week = _insert_task(db_file, due_at="2026-12-19T12:00:00+08:00", status="已取消")
    control_today = _insert_task(db_file, due_at="2026-12-18T12:00:00+08:00")
    control_past = _insert_task(db_file, due_at="2026-12-17T12:00:00+08:00", status="在做")
    control_week = _insert_task(db_file, due_at="2026-12-19T12:00:00+08:00")

    cancelled = {cancelled_today, cancelled_past, cancelled_week}
    today_ids = set(_ids(client.get("/api/views/today")))
    week_ids = set(_ids(client.get("/api/views/week")))
    overdue_ids = set(_ids(client.get("/api/views/overdue")))
    assert cancelled.isdisjoint(today_ids | week_ids | overdue_ids)
    assert control_today in today_ids and control_today in week_ids
    assert control_week in week_ids
    assert control_past in overdue_ids


def test_views_order_due_then_id__C_20(
    api: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db_file = api
    _freeze(monkeypatch)
    late = _insert_task(db_file, due_at="2026-12-18T14:00:00+08:00")
    early = _insert_task(db_file, due_at="2026-12-18T11:00:00+08:00")
    same_first = _insert_task(db_file, due_at="2026-12-18T12:00:00+08:00")
    same_second = _insert_task(db_file, due_at="2026-12-18T12:00:00+08:00")
    assert _ids(client.get("/api/views/today")) == [early, same_first, same_second, late]

    past_late = _insert_task(db_file, due_at="2026-12-17T09:00:00+08:00", status="在做")
    past_early = _insert_task(db_file, due_at="2026-12-17T08:00:00+08:00", status="在做")
    assert _ids(client.get("/api/views/overdue")) == [past_early, past_late]


def test_views_route_assets__AC_20_21(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    index = client.get("/")
    assert index.status_code == 200
    html = index.text
    for label in (
        "任务",
        "今日",
        "本周",
        "逾期",
        "闹铃",
        "时间轨",
        "设置",
        "今天没有任务",
        "本月",
        "本年",
        "自定义",
    ):
        assert label in html
    views_js = client.get("/static/views.js")
    assert views_js.status_code == 200
    for snippet in ("andy:tab-shown", "today-stamp", "new-task-btn"):
        assert snippet in views_js.text
    timeline_js = client.get("/static/timeline.js")
    assert timeline_js.status_code == 200
    assert "/api/timeline" in timeline_js.text
    assert "暂无任务" in timeline_js.text


def test_g35_datetime_picker_assets__C_UI1(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    html = client.get("/").text
    assert 'type="datetime-local"' not in html
    assert "/static/datetime-picker.js" in html
    assert html.count("data-datetime-picker") >= 3

    picker_js = client.get("/static/datetime-picker.js")
    assert picker_js.status_code == 200
    for snippet in ("选择日期与时间", "clock-face", "YYYY-MM-DD", "24 小时制"):
        assert snippet in picker_js.text


def test_g35_timeline_assets__C_UI2(api: tuple[TestClient, Path]) -> None:
    client, _ = api
    timeline_js = client.get("/static/timeline.js")
    assert timeline_js.status_code == 200
    for snippet in (
        "/api/timeline",
        "暂无任务",
        "今天",
        "阶段",
        "timeline-label",
        "task-drawer",
        "本年",
    ):
        assert snippet in timeline_js.text

    views_js = client.get("/static/views.js")
    assert views_js.status_code == 200
    assert "andy:tab-shown" in views_js.text
    assert "slice(0, 40)" not in views_js.text

    styles = client.get("/static/styles.css")
    assert styles.status_code == 200
    for snippet in ("--paper: #ffffff", "--ink:", "--crimson:", ".drawer", ".node", ".lbl"):
        assert snippet in styles.text
