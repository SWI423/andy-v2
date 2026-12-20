"""提醒调度（M3 / T10–T12）：进程内周期扫描、提前量/一次性闹铃、去重与偏好抑制。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import suppress
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.timeutil import TZ_SHANGHAI
from app.db.models import Preference, ReminderRecord, ReminderSnooze, Task
from app.services.notifier import (
    GUIDANCE_TEXT,
    NotificationResult,
    Notifier,
    PopupNotifier,
    ReminderContext,
)
from app.services.preference_rules import is_suppressed
from app.services.scheduler_constants import (
    ACTIVE_STATUSES,
    ALARM_TITLE,
    DEADLINE_TITLE,
    DEFAULT_INTERVAL_SECONDS,
)
from app.services.settings import DEFAULT_LEADS, get_settings

logger = logging.getLogger(__name__)


def current_now() -> datetime:
    """当前时间入口；测试可 monkeypatch 或直接给 run_once 传 now。"""
    return datetime.now(TZ_SHANGHAI)


def _iso(moment: datetime) -> str:
    return moment.astimezone(TZ_SHANGHAI).isoformat(timespec="seconds")


def _parse_dt(value: str | None) -> datetime | None:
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
    except TypeError, ValueError:
        return list(default_leads)
    if not isinstance(raw, list):
        return list(default_leads)
    leads = [
        int(item)
        for item in raw
        if isinstance(item, int) and not isinstance(item, bool) and 1 <= item <= 43200
    ]
    return leads or list(default_leads)


def _load_preferences(session: Session) -> list[tuple[str, str]]:
    rows = session.scalars(
        select(Preference).where(Preference.kind.in_(("作息", "提醒偏好"))).order_by(Preference.id)
    )
    return [(row.kind, row.content) for row in rows]


def _notify_safely(
    notifier: Notifier,
    *,
    title: str,
    message: str,
    sound: str,
    context: ReminderContext,
) -> NotificationResult:
    try:
        result = notifier.send(title=title, message=message, sound=sound, context=context)
    except Exception as exc:  # 通道异常绝不冒泡到调度循环/主流程
        logger.warning("reminder notification failed: %s", exc)
        return NotificationResult(status="失败", error=str(exc)[:300], guidance=GUIDANCE_TEXT)
    if result.status not in ("已发送", "失败"):
        return NotificationResult(
            status="失败", error="通知通道返回未知状态", guidance=GUIDANCE_TEXT
        )
    return result


def _insert_record(
    session: Session,
    *,
    task_id: int,
    kind: str,
    lead_minutes: int | None,
    planned_at: str,
    fired_at: str,
    status: str,
) -> bool:
    record = ReminderRecord(
        task_id=task_id,
        kind=kind,
        lead_minutes=lead_minutes,
        planned_at=planned_at,
        fired_at=fired_at,
        status=status,
    )
    session.add(record)
    try:
        session.commit()
    except IntegrityError:
        # 数据库部分唯一索引是最终去重兜底（并发/重入时记录已存在）
        session.rollback()
        return False
    return True


def _existing_leads(session: Session, task_id: int) -> set[int]:
    rows = session.scalars(
        select(ReminderRecord.lead_minutes).where(
            ReminderRecord.task_id == task_id,
            ReminderRecord.kind == "截止提前",
            ReminderRecord.lead_minutes.is_not(None),
        )
    )
    return {int(item) for item in rows if item is not None}


def _alarm_recorded(session: Session, task_id: int) -> bool:
    record_id = session.scalar(
        select(ReminderRecord.id)
        .where(ReminderRecord.task_id == task_id, ReminderRecord.kind == "闹铃")
        .limit(1)
    )
    return record_id is not None


def _format_due(moment: datetime) -> str:
    return moment.astimezone(TZ_SHANGHAI).strftime("%m月%d日 %H:%M")


def _process_deadline_reminders(
    session: Session,
    *,
    notifier: Notifier,
    now_dt: datetime,
    default_leads: list[int],
    preferences: list[tuple[str, str]],
    outcomes: list[dict[str, Any]],
) -> None:
    stamp = _iso(now_dt)
    tasks = list(
        session.scalars(
            select(Task)
            .where(Task.due_at.is_not(None), Task.status.in_(ACTIVE_STATUSES))
            .order_by(Task.id)
        )
    )
    for task in tasks:
        due_dt = _parse_dt(task.due_at)
        if due_dt is None:
            continue
        recorded = _existing_leads(session, task.id)
        # 同一任务可能多个提前量都已过点（例如刚创建、截止很近，或进程停过很久）。
        # 只弹最接近现在的一档（lead 最小，planned_at 最晚），其余历史档位记「已跳过」，
        # 避免一次弹多个窗口。
        pending = [
            lead
            for lead in sorted(_task_leads(task, default_leads))
            if lead not in recorded and due_dt - timedelta(minutes=lead) <= now_dt
        ]
        if not pending:
            continue
        fire_lead = min(pending)
        planned_iso = _iso(due_dt - timedelta(minutes=fire_lead))
        if is_suppressed(preferences, now_dt):
            status = "被偏好抑制"
        else:
            result = _notify_safely(
                notifier,
                title=DEADLINE_TITLE,
                message=f"任务「{task.title}」将在 {_format_due(due_dt)} 截止",
                sound=task.remind_sound,
                context=ReminderContext(
                    task_id=task.id,
                    task_title=task.title,
                    kind="截止提前",
                    lead_minutes=fire_lead,
                ),
            )
            status = result.status
            if result.status == "失败":
                logger.warning("deadline reminder failed task_id=%s: %s", task.id, result.error)
        if _insert_record(
            session,
            task_id=task.id,
            kind="截止提前",
            lead_minutes=fire_lead,
            planned_at=planned_iso,
            fired_at=stamp,
            status=status,
        ):
            outcomes.append(
                {
                    "task_id": task.id,
                    "kind": "截止提前",
                    "lead_minutes": fire_lead,
                    "planned_at": planned_iso,
                    "status": status,
                }
            )
        for skip_lead in pending:
            if skip_lead == fire_lead:
                continue
            skip_iso = _iso(due_dt - timedelta(minutes=skip_lead))
            if _insert_record(
                session,
                task_id=task.id,
                kind="截止提前",
                lead_minutes=skip_lead,
                planned_at=skip_iso,
                fired_at=stamp,
                status="已跳过",
            ):
                outcomes.append(
                    {
                        "task_id": task.id,
                        "kind": "截止提前",
                        "lead_minutes": skip_lead,
                        "planned_at": skip_iso,
                        "status": "已跳过",
                    }
                )


def _process_alarm_reminders(
    session: Session,
    *,
    notifier: Notifier,
    now_dt: datetime,
    preferences: list[tuple[str, str]],
    outcomes: list[dict[str, Any]],
) -> None:
    stamp = _iso(now_dt)
    tasks = list(
        session.scalars(
            select(Task)
            .where(
                Task.due_at.is_(None),
                Task.remind_at.is_not(None),
                Task.status.in_(ACTIVE_STATUSES),
            )
            .order_by(Task.id)
        )
    )
    for task in tasks:
        remind_dt = _parse_dt(task.remind_at)
        if remind_dt is None or remind_dt > now_dt or _alarm_recorded(session, task.id):
            continue
        planned_iso = _iso(remind_dt)
        if is_suppressed(preferences, now_dt):
            status = "被偏好抑制"
        else:
            result = _notify_safely(
                notifier,
                title=ALARM_TITLE,
                message=f"闹铃：{task.title}",
                sound=task.remind_sound,
                context=ReminderContext(
                    task_id=task.id,
                    task_title=task.title,
                    kind="闹铃",
                    lead_minutes=None,
                ),
            )
            status = result.status
            if result.status == "失败":
                logger.warning("alarm reminder failed task_id=%s: %s", task.id, result.error)
        if _insert_record(
            session,
            task_id=task.id,
            kind="闹铃",
            lead_minutes=None,
            planned_at=planned_iso,
            fired_at=stamp,
            status=status,
        ):
            outcomes.append(
                {
                    "task_id": task.id,
                    "kind": "闹铃",
                    "lead_minutes": None,
                    "planned_at": planned_iso,
                    "status": status,
                }
            )


def _process_snoozes(
    session: Session,
    *,
    notifier: Notifier,
    now_dt: datetime,
    preferences: list[tuple[str, str]],
    outcomes: list[dict[str, Any]],
) -> None:
    """扫描到点的「延后提醒」：再次弹交互窗；任务结束/受偏好抑制则静默收口。"""
    stamp = _iso(now_dt)
    rows = list(
        session.scalars(
            select(ReminderSnooze)
            .where(ReminderSnooze.status == "待提醒")
            .order_by(ReminderSnooze.snooze_until, ReminderSnooze.id)
        )
    )
    for snooze in rows:
        due_at = _parse_dt(snooze.snooze_until)
        if due_at is None or due_at > now_dt:
            continue
        task = session.get(Task, snooze.task_id)
        eligible = task is not None and task.status in ACTIVE_STATUSES
        if eligible and snooze.kind == "截止提前" and task is not None and task.due_at is None:
            eligible = False
        if eligible and snooze.kind == "闹铃" and task is not None and task.remind_at is None:
            eligible = False
        if not eligible or task is None:
            snooze.status = "已提醒"
            snooze.updated_at = stamp
            session.commit()
            outcomes.append(
                {
                    "task_id": snooze.task_id,
                    "kind": snooze.kind,
                    "lead_minutes": snooze.lead_minutes,
                    "planned_at": snooze.snooze_until,
                    "status": "已取消",
                    "snooze_id": snooze.id,
                }
            )
            continue
        if is_suppressed(preferences, now_dt):
            snooze.status = "已提醒"
            snooze.updated_at = stamp
            session.commit()
            outcomes.append(
                {
                    "task_id": snooze.task_id,
                    "kind": snooze.kind,
                    "lead_minutes": snooze.lead_minutes,
                    "planned_at": snooze.snooze_until,
                    "status": "被偏好抑制",
                    "snooze_id": snooze.id,
                }
            )
            continue

        if snooze.kind == "截止提前":
            due_dt = _parse_dt(task.due_at)
            title = DEADLINE_TITLE
            message = (
                f"任务「{task.title}」将在 {_format_due(due_dt)} 截止（延后提醒）"
                if due_dt is not None
                else f"任务「{task.title}」截止提醒（延后提醒）"
            )
        else:
            title = ALARM_TITLE
            message = f"闹铃：{task.title}（延后提醒）"
        result = _notify_safely(
            notifier,
            title=title,
            message=message,
            sound=task.remind_sound,
            context=ReminderContext(
                task_id=task.id,
                task_title=task.title,
                kind=snooze.kind,
                lead_minutes=snooze.lead_minutes,
            ),
        )
        if result.status == "失败":
            logger.warning("snooze reminder failed task_id=%s: %s", task.id, result.error)
        snooze.status = "已提醒"
        snooze.updated_at = stamp
        session.commit()
        outcomes.append(
            {
                "task_id": task.id,
                "kind": snooze.kind,
                "lead_minutes": snooze.lead_minutes,
                "planned_at": snooze.snooze_until,
                "status": result.status,
                "snooze_id": snooze.id,
            }
        )


def run_once(
    session_factory: sessionmaker[Session],
    notifier: Notifier,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """扫描一轮：补弹已过点未记录的提醒；返回本轮新写入的提醒记录摘要。"""
    now_dt = now or current_now()
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=TZ_SHANGHAI)
    outcomes: list[dict[str, Any]] = []
    with session_factory() as session:
        settings = get_settings(session)
        raw_leads = settings.get("remind_lead_minutes")
        default_leads = (
            [int(item) for item in raw_leads]
            if isinstance(raw_leads, list) and raw_leads
            else list(DEFAULT_LEADS)
        )
        preferences = _load_preferences(session)
        _process_deadline_reminders(
            session,
            notifier=notifier,
            now_dt=now_dt,
            default_leads=default_leads,
            preferences=preferences,
            outcomes=outcomes,
        )
        _process_alarm_reminders(
            session,
            notifier=notifier,
            now_dt=now_dt,
            preferences=preferences,
            outcomes=outcomes,
        )
        _process_snoozes(
            session,
            notifier=notifier,
            now_dt=now_dt,
            preferences=preferences,
            outcomes=outcomes,
        )
    return outcomes


def scheduler_enabled() -> bool:
    raw = os.environ.get("ANDY_SCHEDULER_ENABLED", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _interval_seconds() -> float:
    raw = os.environ.get("ANDY_SCHEDULER_INTERVAL_SECONDS", str(DEFAULT_INTERVAL_SECONDS))
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_INTERVAL_SECONDS
    return max(0.5, value)


class ReminderScheduler:
    """FastAPI 进程内调度器：启动立即扫一轮（补弹），之后周期扫描；同进程不重入。"""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        notifier: Notifier | None = None,
        *,
        interval_seconds: float | None = None,
        clock: Any = None,
    ) -> None:
        self._session_factory = session_factory
        self._notifier: Notifier = notifier or PopupNotifier()
        self._interval = interval_seconds if interval_seconds is not None else _interval_seconds()
        self._clock = clock or current_now
        self._lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def tick(self) -> list[dict[str, Any]]:
        if self._lock.locked():
            return []
        async with self._lock:
            return await asyncio.to_thread(self._run_once_sync)

    def _run_once_sync(self) -> list[dict[str, Any]]:
        return run_once(self._session_factory, self._notifier, self._clock())

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("提醒扫描失败")
            if self._stop.is_set():
                break
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except TimeoutError:
                continue

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._loop(), name="andy-reminder-scheduler")

    async def stop(self) -> None:
        self._stop.set()
        task = self._task
        self._task = None
        if task is not None:
            with suppress(asyncio.CancelledError):
                await task
