"""提醒调度共用常量（避免 scheduler 与 reminder_actions 互相导入）。"""

from __future__ import annotations

ACTIVE_STATUSES = ("未开始", "在做")
DEFAULT_INTERVAL_SECONDS = 1.0
DEADLINE_TITLE = "Andy · 截止提醒"
ALARM_TITLE = "Andy · 闹铃"
