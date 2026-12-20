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
from app.db.models import Goal, ReminderRecord, ReminderSnooze, Task
from app.services.settings import get_settings
from app.services.tasks import parse_datetime_text, task_to_out

CANCELLED = "已取消"
OPEN_STATUSES = ("未开始", "在做")
ALARM_ACTIVE_STATUSES = ("未开始", "在做")
SINGLE_LANE_TITLE = "单件任务"


def current_time() -> datetime:
    """当前时间入口；测试通过 monkeypatch 替换为固定时刻。"""
    return datetime.now(TZ_SHANGHAI)


def _iso(moment: datetime) -> str:
    return moment.astimezone(TZ_SHANGHAI).isoformat(timespec="seconds")


def _parse_moment(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=TZ_SHANGHAI)
    return moment


def _task_leads(task: Task, default_leads: list[int]) -> list[int]:
    if task.remind_leads is None:
        return list(default_leads)
    try:
        raw = json.loads(task.remind_leads)
    except ValueError, TypeError:
        return list(default_leads)
    if not isinstance(raw, list):
        return list(default_leads)
    leads = [
        int(item)
        for item in raw
        if isinstance(item, int) and not isinstance(item, bool) and 1 <= item <= 43200
    ]
    return leads or list(default_leads)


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


def get_alarm_view(session: Session, now: datetime | None = None) -> dict[str, Any]:
    """闹铃视图 = 未来会发出的所有提醒清单 + 可补设提醒的无截止任务。

    upcoming：按触发时间升序，逐条列出未来会响的提醒（截止提前各档 / 一次性闹铃 / 延后）。
    without_reminder：无截止、未设闹铃、未完成的任务，可在此补设一次性闹铃。
    """
    now_dt = now or current_time()
    default_leads = list(get_settings(session)["remind_lead_minutes"])

    fired_deadline: set[tuple[int, int]] = set()
    fired_alarm: set[int] = set()
    for record in session.scalars(select(ReminderRecord)):
        if record.kind == "截止提前" and record.lead_minutes is not None:
            fired_deadline.add((record.task_id, record.lead_minutes))
        elif record.kind == "闹铃":
            fired_alarm.add(record.task_id)

    tasks = list(
        session.scalars(
            select(Task).where(Task.status.in_(ALARM_ACTIVE_STATUSES)).order_by(Task.id)
        )
    )

    upcoming: list[dict[str, Any]] = []
    for task in tasks:
        if task.due_at is not None:
            due_dt = _parse_moment(task.due_at)
            if due_dt is None:
                continue
            for lead in _task_leads(task, default_leads):
                planned = due_dt - timedelta(minutes=lead)
                if planned <= now_dt or (task.id, lead) in fired_deadline:
                    continue
                upcoming.append(
                    {
                        "task_id": task.id,
                        "task_title": task.title,
                        "kind": "截止提前",
                        "lead_minutes": lead,
                        "trigger_at": _iso(planned),
                        "status": task.status,
                    }
                )
        elif task.remind_at is not None:
            remind_dt = _parse_moment(task.remind_at)
            if remind_dt is not None and remind_dt > now_dt and task.id not in fired_alarm:
                upcoming.append(
                    {
                        "task_id": task.id,
                        "task_title": task.title,
                        "kind": "闹铃",
                        "lead_minutes": None,
                        "trigger_at": _iso(remind_dt),
                        "status": task.status,
                    }
                )

    for snooze in session.scalars(
        select(ReminderSnooze)
        .where(ReminderSnooze.status == "待提醒")
        .order_by(ReminderSnooze.snooze_until, ReminderSnooze.id)
    ):
        snooze_dt = _parse_moment(snooze.snooze_until)
        if snooze_dt is None or snooze_dt <= now_dt:
            continue
        snooze_task = session.get(Task, snooze.task_id)
        if snooze_task is None or snooze_task.status not in ALARM_ACTIVE_STATUSES:
            continue
        upcoming.append(
            {
                "task_id": snooze.task_id,
                "task_title": snooze_task.title,
                "kind": "延后",
                "lead_minutes": snooze.lead_minutes,
                "trigger_at": _iso(snooze_dt),
                "status": snooze_task.status,
            }
        )

    upcoming.sort(key=lambda item: (item["trigger_at"], item["task_id"]))

    without_reminder = sorted(
        (task for task in tasks if task.due_at is None and task.remind_at is None),
        key=lambda task: task.id,
        reverse=True,
    )
    return {
        "upcoming": upcoming,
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
