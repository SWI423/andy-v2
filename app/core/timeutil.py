"""时间工具：统一输出带 +08:00 的 ISO 8601 字符串（P3-D2）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

TZ_SHANGHAI = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(TZ_SHANGHAI).isoformat(timespec="seconds")


def next_iso_after(previous: str | None = None) -> str:
    """返回严格晚于 previous 的当前时间戳（秒级），保证 updated_at 刷新可见。"""
    now = datetime.now(TZ_SHANGHAI)
    if previous:
        try:
            prev_dt = datetime.fromisoformat(previous)
        except ValueError:
            prev_dt = None
        if prev_dt is not None:
            if prev_dt.tzinfo is None:
                prev_dt = prev_dt.replace(tzinfo=TZ_SHANGHAI)
            if now <= prev_dt:
                now = prev_dt + timedelta(seconds=1)
    return now.isoformat(timespec="seconds")
