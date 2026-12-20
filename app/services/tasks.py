"""任务中心（M2）业务逻辑：手动录入、详情、编辑、删除。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.core.timeutil import next_iso_after, now_iso
from app.db.models import Goal, ReminderRecord, ReminderSnooze, Task, TaskDependency
from app.schemas.task import TaskCreateRequest, TaskUpdateRequest
from app.services.settings import get_settings

TZ_SHANGHAI = timezone(timedelta(hours=8))
TITLE_MAX = 100
PROGRESS_NOTE_MAX = 160
LEAD_MIN = 1
LEAD_MAX = 43200
LEAD_COUNT_MAX = 20


def parse_datetime_text(value: str | None, field: str) -> str | None:
    """解析 ISO 8601 日期/日期时间并归一为 +08:00 秒级字符串；非法则抛 INVALID_DATETIME。"""
    if value is None:
        return None
    text = value.strip()
    try:
        dt = datetime.fromisoformat(text)
    except (ValueError, TypeError) as exc:
        raise ApiError("INVALID_DATETIME", "日期时间不合法", 400, field) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ_SHANGHAI)
    else:
        dt = dt.astimezone(TZ_SHANGHAI)
    return dt.isoformat(timespec="seconds")


def normalize_title(value: str | None) -> str:
    if value is None:
        raise ApiError("TASK_TITLE_REQUIRED", "任务名不能为空", 400, "title")
    title = value.strip()
    if not title:
        raise ApiError("TASK_TITLE_REQUIRED", "任务名不能为空", 400, "title")
    if len(title) > TITLE_MAX:
        raise ApiError("TASK_TITLE_TOO_LONG", "任务名不超过 100 字", 400, "title")
    return title


def normalize_progress_note(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if len(value) > PROGRESS_NOTE_MAX:
        raise ApiError("PROGRESS_NOTE_TOO_LONG", "进度备注不超过 160 字", 400, "progress_note")
    return value


def validate_remind_leads(value: list[int] | None) -> list[int] | None:
    if value is None:
        return None
    if not (1 <= len(value) <= LEAD_COUNT_MAX):
        raise ApiError(
            "REMIND_LEADS_INVALID", "提前量需为 1–20 个 1–43200 的整数", 400, "remind_leads"
        )
    if any(isinstance(v, bool) or not (LEAD_MIN <= v <= LEAD_MAX) for v in value):
        raise ApiError(
            "REMIND_LEADS_INVALID", "提前量需为 1–20 个 1–43200 的整数", 400, "remind_leads"
        )
    if len(set(value)) != len(value):
        raise ApiError("REMIND_LEADS_INVALID", "提前量不能重复", 400, "remind_leads")
    return value


def _ensure_goal_exists(session: Session, goal_id: int | None) -> None:
    if goal_id is not None and session.get(Goal, goal_id) is None:
        raise ApiError("GOAL_NOT_FOUND", "目标不存在", 404, "goal_id")


def _ensure_goal_has_due(goal_id: int | None, due_at: str | None) -> None:
    if goal_id is not None and due_at is None:
        raise ApiError("VALIDATION_ERROR", "属于目标的任务必须填写截止时间", 400, "due_at")


def _json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    parsed: Any = json.loads(raw)
    return parsed if isinstance(parsed, list) else []


def task_to_out(session: Session, task: Task) -> dict[str, Any]:
    goal_ref: dict[str, Any] | None = None
    if task.goal_id is not None:
        goal = session.get(Goal, task.goal_id)
        if goal is not None:
            goal_ref = {"id": goal.id, "title": goal.title}
    depends_on = list(
        session.scalars(
            select(TaskDependency.depends_on_task_id)
            .where(TaskDependency.task_id == task.id)
            .order_by(TaskDependency.depends_on_task_id)
        )
    )
    remind_leads = _json_list(task.remind_leads) if task.remind_leads is not None else None
    return {
        "id": task.id,
        "title": task.title,
        "due_at": task.due_at,
        "source": task.source,
        "source_text": task.source_text,
        "submit_method": task.submit_method,
        "category": task.category,
        "priority": task.priority,
        "tags": _json_list(task.tags),
        "status": task.status,
        "progress_note": task.progress_note,
        "goal_id": task.goal_id,
        "goal": goal_ref,
        "depends_on": depends_on,
        "remind_at": task.remind_at,
        "remind_leads": remind_leads,
        "remind_sound": task.remind_sound,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
    }


def _get_task_or_404(session: Session, task_id: int) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise ApiError("TASK_NOT_FOUND", "任务不存在", 404)
    return task


def create_task(session: Session, payload: TaskCreateRequest) -> dict[str, Any]:
    title = normalize_title(payload.title)
    due_at = parse_datetime_text(payload.due_at, "due_at")
    remind_at = parse_datetime_text(payload.remind_at, "remind_at")
    progress_note = normalize_progress_note(payload.progress_note)
    remind_leads = validate_remind_leads(payload.remind_leads)
    _ensure_goal_exists(session, payload.goal_id)
    _ensure_goal_has_due(payload.goal_id, due_at)
    if due_at is not None:
        remind_at = None
    remind_sound: str
    if "remind_sound" in payload.model_fields_set:
        remind_sound = payload.remind_sound
    else:
        remind_sound = str(get_settings(session)["remind_sound_default"])

    stamp = now_iso()
    task = Task(
        title=title,
        due_at=due_at,
        source=payload.source,
        source_text=payload.source_text,
        submit_method=payload.submit_method,
        category=payload.category,
        priority=payload.priority,
        tags=json.dumps(payload.tags, ensure_ascii=False),
        status="未开始",
        progress_note=progress_note,
        goal_id=payload.goal_id,
        remind_at=remind_at,
        remind_leads=json.dumps(remind_leads) if remind_leads is not None else None,
        remind_sound=remind_sound,
        created_at=stamp,
        updated_at=stamp,
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    return task_to_out(session, task)


def get_task(session: Session, task_id: int) -> dict[str, Any]:
    return task_to_out(session, _get_task_or_404(session, task_id))


def _require_not_none(value: Any, field: str) -> Any:
    if value is None:
        raise ApiError("VALIDATION_ERROR", "该字段不能为空", 400, field)
    return value


def update_task(session: Session, task_id: int, payload: TaskUpdateRequest) -> dict[str, Any]:
    task = _get_task_or_404(session, task_id)
    provided = payload.model_fields_set
    if not provided:
        return task_to_out(session, task)

    data = payload.model_dump()
    changes: dict[str, Any] = {}
    if "title" in provided:
        changes["title"] = normalize_title(data["title"])
    if "due_at" in provided:
        changes["due_at"] = parse_datetime_text(data["due_at"], "due_at")
    if "remind_at" in provided:
        changes["remind_at"] = parse_datetime_text(data["remind_at"], "remind_at")
    if "progress_note" in provided:
        changes["progress_note"] = normalize_progress_note(data["progress_note"])
    if "remind_leads" in provided:
        leads = validate_remind_leads(data["remind_leads"])
        changes["remind_leads"] = json.dumps(leads) if leads is not None else None
    if "tags" in provided:
        changes["tags"] = json.dumps(_require_not_none(data["tags"], "tags"), ensure_ascii=False)
    for field in ("source", "category", "priority", "status", "remind_sound"):
        if field in provided:
            changes[field] = _require_not_none(data[field], field)
    if "goal_id" in provided:
        changes["goal_id"] = data["goal_id"]
    for field in ("source_text", "submit_method"):
        if field in provided:
            changes[field] = data[field]

    effective_goal = changes["goal_id"] if "goal_id" in changes else task.goal_id
    effective_due = changes["due_at"] if "due_at" in changes else task.due_at
    _ensure_goal_exists(session, effective_goal)
    _ensure_goal_has_due(effective_goal, effective_due)
    if effective_due is not None:
        changes["remind_at"] = None

    # 改期/改提醒档位后，旧提醒记录作废，按新时间重新弹一次（用户反馈：编辑时间后不再弹是 bug）。
    deadline_changed = "due_at" in provided and changes.get("due_at") != task.due_at
    leads_changed = "remind_leads" in provided and changes.get("remind_leads") != task.remind_leads
    alarm_changed = "remind_at" in provided and changes.get("remind_at") != task.remind_at
    if deadline_changed or leads_changed:
        session.execute(
            delete(ReminderRecord).where(
                ReminderRecord.task_id == task_id, ReminderRecord.kind == "截止提前"
            )
        )
        session.execute(
            delete(ReminderSnooze).where(
                ReminderSnooze.task_id == task_id, ReminderSnooze.kind == "截止提前"
            )
        )
    if alarm_changed:
        session.execute(
            delete(ReminderRecord).where(
                ReminderRecord.task_id == task_id, ReminderRecord.kind == "闹铃"
            )
        )
        session.execute(
            delete(ReminderSnooze).where(
                ReminderSnooze.task_id == task_id, ReminderSnooze.kind == "闹铃"
            )
        )

    for key, value in changes.items():
        setattr(task, key, value)
    task.updated_at = next_iso_after(task.updated_at)
    session.commit()
    session.refresh(task)
    return task_to_out(session, task)


def delete_task(session: Session, task_id: int) -> None:
    task = _get_task_or_404(session, task_id)
    session.delete(task)
    session.commit()
