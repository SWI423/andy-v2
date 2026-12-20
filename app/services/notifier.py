"""桌面通知通道（M3 / T10–T11）：默认交互弹窗；winotify 保留为退路，失败只返回状态不抛异常。"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.db.session import PROJECT_ROOT, get_db_path

GUIDANCE_TEXT = (
    "提醒窗口未弹出时，请检查系统是否拦截了 Python 窗口，或稍后重试；"
    "通知失败不会影响任务、视图与提醒记录。"
)
WINOTIFY_GUIDANCE_TEXT = (
    "请检查 Windows「设置 → 系统 → 通知」是否允许 Python / Andy V2 发送通知；"
    "通知失败不会影响任务、视图与提醒记录。"
)


@dataclass(frozen=True)
class NotificationResult:
    status: str  # 已发送 | 失败
    error: str | None = None
    guidance: str | None = None


@dataclass(frozen=True)
class ReminderContext:
    """交互弹窗回写策略所需的上下文（任务 + 提醒种类 + 档位）。"""

    task_id: int
    task_title: str
    kind: str  # 截止提前 | 闹铃
    lead_minutes: int | None


class Notifier(Protocol):
    def send(
        self,
        *,
        title: str,
        message: str,
        sound: str = "默认",
        context: ReminderContext | None = None,
    ) -> NotificationResult: ...


def _safe_text(value: str) -> str:
    """避免任务标题里的控制字符/XML CDATA 结束符破坏通知脚本。"""
    cleaned = "".join(ch for ch in value if ch >= " " or ch in "\n\t")
    return cleaned.replace("]]>", "]] >")[:300]


class WinotifyNotifier:
    """退路通知通道：通过 winotify 调 Windows 系统通知；异常全部转换为「失败」结果。"""

    def __init__(self, app_id: str = "Andy V2") -> None:
        self.app_id = app_id

    def send(
        self,
        *,
        title: str,
        message: str,
        sound: str = "默认",
        context: ReminderContext | None = None,
    ) -> NotificationResult:
        try:
            from winotify import Notification, audio

            toast = Notification(
                app_id=self.app_id,
                title=_safe_text(title),
                msg=_safe_text(message),
                duration="short",
            )
            if sound != "静音":
                toast.set_audio(audio.Default, loop=False)
            toast.show()
            return NotificationResult(status="已发送")
        except Exception as exc:  # 通知通道任何失败都不能中断主流程（AC-70）
            return NotificationResult(
                status="失败",
                error=str(exc)[:300],
                guidance=WINOTIFY_GUIDANCE_TEXT,
            )


class PopupNotifier:
    """默认交互提醒：拉起独立 Tkinter 常驻弹窗进程，点确认/延后由弹窗回写策略。"""

    def __init__(
        self,
        *,
        db_path: str | Path | None = None,
        python_executable: str | None = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else get_db_path()
        self.python_executable = python_executable or sys.executable

    def send(
        self,
        *,
        title: str,
        message: str,
        sound: str = "默认",
        context: ReminderContext | None = None,
    ) -> NotificationResult:
        if context is None:
            # 没有上下文时退回系统通知，保持旧调用可用
            return WinotifyNotifier().send(title=title, message=message, sound=sound)
        try:
            if not self.db_path.exists():
                return NotificationResult(
                    status="失败",
                    error="数据库文件不存在，无法弹出交互提醒",
                    guidance=GUIDANCE_TEXT,
                )
            command = [
                self.python_executable,
                "-m",
                "app.services.reminder_popup",
                "--db-path",
                str(self.db_path),
                "--task-id",
                str(context.task_id),
                "--task-title",
                _safe_text(context.task_title),
                "--kind",
                context.kind,
                "--lead-minutes",
                "" if context.lead_minutes is None else str(context.lead_minutes),
                "--title",
                _safe_text(title),
                "--message",
                _safe_text(message),
                "--sound",
                "静音" if sound == "静音" else "默认",
            ]
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            subprocess.Popen(
                command,
                cwd=str(PROJECT_ROOT),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            return NotificationResult(status="已发送")
        except Exception as exc:
            return NotificationResult(
                status="失败",
                error=str(exc)[:300],
                guidance=GUIDANCE_TEXT,
            )
