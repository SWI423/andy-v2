"""交互提醒动作（M3 / 闭环体验）：弹窗点「确认」或「延后」时实时更新提醒策略。

这里刻意只用标准库 sqlite3（不导入 SQLAlchemy/模型），让独立弹窗进程启动和点击响应都足够快。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.services.scheduler_constants import ACTIVE_STATUSES

TZ = timezone(timedelta(hours=8))
SNOOZE_MIN_MINUTES = 1
SNOOZE_MAX_MINUTES = 1440


def _now() -> datetime:
    return datetime.now(TZ)


def _iso(moment: datetime) -> str:
    return moment.astimezone(TZ).isoformat(timespec="seconds")


def _duration_label(minutes: int) -> str:
    if minutes % 60 == 0:
        return f"{minutes // 60} 小时"
    return f"{minutes} 分钟"


def _cancel_pending_snoozes(
    conn: sqlite3.Connection,
    *,
    task_id: int,
    kind: str,
    lead_minutes: int | None,
    now_iso: str,
) -> None:
    sql = (
        "UPDATE reminder_snooze SET status = '已提醒', updated_at = ? "
        "WHERE task_id = ? AND kind = ? AND status = '待提醒'"
    )
    params: list[Any] = [now_iso, task_id, kind]
    if lead_minutes is None:
        sql += " AND lead_minutes IS NULL"
    else:
        sql += " AND lead_minutes = ?"
        params.append(lead_minutes)
    conn.execute(sql, params)


def apply_reminder_action(
    db_path: str | Path,
    *,
    task_id: int,
    kind: str,
    lead_minutes: int | None,
    action: str,
    snooze_minutes: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """执行弹窗动作并返回给弹窗展示的回复。

    - 确认：结束本轮提醒，并取消同一任务同一档位尚未到点的延后策略。
    - 延后：写入一条持久化 `reminder_snooze`（同一档位只保留最新一条），到点由调度器再次弹窗。
    """
    if kind not in ("截止提前", "闹铃"):
        return {"ok": False, "message": "未知的提醒类型", "next_remind_at": None}
    if kind == "截止提前" and lead_minutes is None:
        return {"ok": False, "message": "缺少提前量档位", "next_remind_at": None}
    if kind == "闹铃" and lead_minutes is not None:
        return {"ok": False, "message": "闹铃不应带提前量", "next_remind_at": None}
    if action not in ("确认", "延后"):
        return {"ok": False, "message": "未知的操作", "next_remind_at": None}
    if action == "延后":
        if snooze_minutes is None or not (
            SNOOZE_MIN_MINUTES <= snooze_minutes <= SNOOZE_MAX_MINUTES
        ):
            return {"ok": False, "message": "延后时长需在 1–1440 分钟之间", "next_remind_at": None}

    now_dt = now or _now()
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=TZ)
    stamp = _iso(now_dt)

    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        task = conn.execute(
            "SELECT id, status, due_at, remind_at FROM task WHERE id = ?", (task_id,)
        ).fetchone()
        if action == "确认":
            with conn:
                _cancel_pending_snoozes(
                    conn,
                    task_id=task_id,
                    kind=kind,
                    lead_minutes=lead_minutes,
                    now_iso=stamp,
                )
            return {
                "ok": True,
                "message": "已确认，本轮提醒结束。",
                "next_remind_at": None,
            }

        assert snooze_minutes is not None
        task_ended = task is None or task["status"] not in ACTIVE_STATUSES
        if not task_ended and kind == "截止提前" and task["due_at"] is None:
            task_ended = True
        if not task_ended and kind == "闹铃" and task["remind_at"] is None:
            task_ended = True
        if task_ended:
            with conn:
                _cancel_pending_snoozes(
                    conn,
                    task_id=task_id,
                    kind=kind,
                    lead_minutes=lead_minutes,
                    now_iso=stamp,
                )
            return {
                "ok": True,
                "message": "任务已完成或已取消，不再提醒。",
                "next_remind_at": None,
            }

        next_dt = now_dt + timedelta(minutes=snooze_minutes)
        next_iso = _iso(next_dt)
        with conn:
            _cancel_pending_snoozes(
                conn,
                task_id=task_id,
                kind=kind,
                lead_minutes=lead_minutes,
                now_iso=stamp,
            )
            conn.execute(
                "INSERT INTO reminder_snooze "
                "(task_id, kind, lead_minutes, snooze_until, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, '待提醒', ?, ?)",
                (task_id, kind, lead_minutes, next_iso, stamp, stamp),
            )
        label = _duration_label(snooze_minutes)
        display = next_dt.astimezone(TZ).strftime("%m月%d日 %H:%M")
        return {
            "ok": True,
            "message": (
                f"好的，已改为 {label}后再提醒你（{display}）。"
                "到点我会再弹一次，直到你点「确认知道了」。"
            ),
            "next_remind_at": next_iso,
        }
    finally:
        conn.close()
