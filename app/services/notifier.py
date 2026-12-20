"""桌面通知通道（M3 / T10–T11）：Windows 通知优先，失败只返回状态不抛异常。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

GUIDANCE_TEXT = (
    "请检查 Windows「设置 → 系统 → 通知」是否允许 Python / Andy V2 发送通知；"
    "通知失败不会影响任务、视图与提醒记录。"
)


@dataclass(frozen=True)
class NotificationResult:
    status: str  # 已发送 | 失败
    error: str | None = None
    guidance: str | None = None


class Notifier(Protocol):
    def send(self, *, title: str, message: str, sound: str = "默认") -> NotificationResult: ...


def _safe_text(value: str) -> str:
    """避免任务标题里的控制字符/XML CDATA 结束符破坏通知脚本。"""
    cleaned = "".join(ch for ch in value if ch >= " " or ch in "\n\t")
    return cleaned.replace("]]>", "]] >")[:300]


class WinotifyNotifier:
    """通过 winotify 调 Windows 系统通知；任何依赖/系统异常都转换为「失败」结果。"""

    def __init__(self, app_id: str = "Andy V2") -> None:
        self.app_id = app_id

    def send(self, *, title: str, message: str, sound: str = "默认") -> NotificationResult:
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
                guidance=GUIDANCE_TEXT,
            )
