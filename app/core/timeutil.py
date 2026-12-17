"""时间工具：统一输出带 +08:00 的 ISO 8601 字符串（P3-D2）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

TZ_SHANGHAI = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(TZ_SHANGHAI).isoformat(timespec="seconds")
