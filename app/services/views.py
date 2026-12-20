"""视图与时间轨（M2 / M10）查询：今日、本周、逾期三视图与时间轨数据。"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.core.timeutil import TZ_SHANGHAI
from app.db.models import Goal, Task
from app.services.tasks import parse_datetime_text, task_to_out

CANCELLED = "已取消"
OPEN_STATUSES = ("未开始", "在做")
ALARM_HIDDEN_STATUSES = ("已完成", "已取消")
SINGLE_LANE_TITLE = "单件任务"


def current_time() -> datetime:
    """当前时间入口；测试通过 monkeypatch 替换为固定时刻。"""
    return datetime.now(TZ_SHANGHAI)


def _iso(moment: datetime) -> str:
    return moment.astimezone(TZ_SHANGHAI).isoformat(timespec="seconds")


def day_bounds(moment: datetime) -> tuple[datetime, datetime]:
    """返回今日 [00:00, 次日 00:00) 的左闭右开边界（+08:00）。"""
    local = moment.astimezone(TZ_SHANGHAI)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def week_bounds(moment: datetime) -> tuple[datetime, datetime]:
    """返回自然周 [本周一 00:00, 下周一 00:00) 的左闭右开边界（+08:00）。"""
    day_start, _ = day_bounds(moment)
    start = day_start - timedelta(days=day_start.weekday())
    return start, start + timedelta(days=7)


def _ordered_tasks(session: Session, conditions: list[Any]) -> list[Task]:
    stmt = select(Task).where(*conditions).order_by(Task.due_at.asc(), Task.id.asc())
    return list(session.scalars(stmt))


def get_today_view(session: Session, now: datetime | None = None) -> dict[str, Any]:
    moment = now or current_time()
    start, end = day_bounds(moment)
    rows = _ordered_tasks(
        session,
        [
            Task.due_at.is_not(None),
            Task.due_at >= _iso(start),
            Task.due_at < _iso(end),
            Task.status != CANCELLED,
        ],
    )
    return {
        "date": start.date().isoformat(),
        "items": [task_to_out(session, task) for task in rows],
    }


def get_week_view(session: Session, now: datetime | None = None) -> dict[str, Any]:
    moment = now or current_time()
    start, end = week_bounds(moment)
    rows = _ordered_tasks(
        session,
        [
            Task.due_at.is_not(None),
            Task.due_at >= _iso(start),
            Task.due_at < _iso(end),
            Task.status != CANCELLED,
        ],
    )
    return {
        "week_start": _iso(start),
        "week_end": _iso(end),
        "items": [task_to_out(session, task) for task in rows],
    }


def get_overdue_view(session: Session, now: datetime | None = None) -> dict[str, Any]:
    moment = now or current_time()
    rows = _ordered_tasks(
        session,
        [
            Task.due_at.is_not(None),
            Task.due_at < _iso(moment),
            Task.status.in_(OPEN_STATUSES),
        ],
    )
    return {"items": [task_to_out(session, task) for task in rows]}


def get_alarm_view(session: Session) -> dict[str, Any]:
    """闹铃视图：有截止的进「截止提醒」组，无截止的按是否已设 remind_at 分两组。"""
    deadline_rows = list(
        session.scalars(
            select(Task)
            .where(
                Task.due_at.is_not(None),
                Task.status.notin_(ALARM_HIDDEN_STATUSES),
            )
            .order_by(Task.due_at.asc(), Task.id.asc())
        )
    )
    rows = list(
        session.scalars(
            select(Task).where(
                Task.due_at.is_(None),
                Task.status.notin_(ALARM_HIDDEN_STATUSES),
            )
        )
    )
    with_reminder = sorted(
        (task for task in rows if task.remind_at is not None),
        key=lambda task: (task.remind_at or "", task.id),
    )
    without_reminder = sorted(
        (task for task in rows if task.remind_at is None),
        key=lambda task: task.id,
        reverse=True,
    )
    return {
        "deadline_reminder": [task_to_out(session, task) for task in deadline_rows],
        "with_reminder": [task_to_out(session, task) for task in with_reminder],
        "without_reminder": [task_to_out(session, task) for task in without_reminder],
    }


def _timeline_task(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "due_at": task.due_at,
        "status": task.status,
        "category": task.category,
        "priority": task.priority,
    }


def _optional_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _goal_milestones(goal: Goal) -> list[dict[str, Any]]:
    """把 goal.milestones JSON 转成时间轨用的阶段列表；旧数据/坏数据容错为 []。"""
    try:
        raw = json.loads(goal.milestones) if goal.milestones else []
    except TypeError, ValueError:
        return []
    if not isinstance(raw, list):
        return []
    phases: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        phases.append(
            {
                "title": str(item.get("title", "")),
                "start_at": _optional_text(item.get("start_at")),
                "due_at": _optional_text(item.get("due_at")),
            }
        )
    return phases


def get_timeline(
    session: Session, from_text: str | None = None, to_text: str | None = None
) -> dict[str, Any]:
    from_iso = parse_datetime_text(from_text, "from")
    to_iso = parse_datetime_text(to_text, "to")
    if from_iso is not None and to_iso is not None and from_iso > to_iso:
        raise ApiError("VALIDATION_ERROR", "开始时间不能晚于结束时间", 400, "to")

    conditions: list[Any] = [Task.due_at.is_not(None), Task.status != CANCELLED]
    if from_iso is not None:
        conditions.append(Task.due_at >= from_iso)
    if to_iso is not None:
        conditions.append(Task.due_at <= to_iso)
    rows = _ordered_tasks(session, conditions)

    goals = list(session.scalars(select(Goal).order_by(Goal.id.asc())))
    by_goal: dict[int, list[Task]] = defaultdict(list)
    single: list[Task] = []
    goal_ids = {goal.id for goal in goals}
    for task in rows:
        if task.goal_id is not None and task.goal_id in goal_ids:
            by_goal[task.goal_id].append(task)
        else:
            single.append(task)

    lanes: list[dict[str, Any]] = [
        {
            "kind": "goal",
            "goal_id": goal.id,
            "title": goal.title,
            "deadline": goal.deadline,
            "milestones": _goal_milestones(goal),
            "tasks": [_timeline_task(task) for task in by_goal[goal.id]],
        }
        for goal in goals
    ]
    lanes.append(
        {
            "kind": "single",
            "goal_id": None,
            "title": SINGLE_LANE_TITLE,
            "tasks": [_timeline_task(task) for task in single],
        }
    )
    return {"from": from_iso, "to": to_iso, "lanes": lanes}
