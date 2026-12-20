"""偏好抑制规则（M7 / T11）：确定性关键词解析，不调模型，解析失败默认不抑制。

支持的固定规则（kind 仅限「作息」「提醒偏好」，content 必须含
「别提醒 / 不要提醒 / 免打扰」等禁止词）：

1. 时段：`<时间A> 到/至/~/～/-/—/– <时间B> 别提醒我`
   例：`晚上 10 点到早上 7 点别提醒我`、`23:00-07:00 不要提醒我` → 跨天窗口。
2. 之后：`<时间> 后/以后/之后 别提醒我`
   例：`晚上 11 点后别提醒我` → 23:00–24:00。
3. 之前：`<时间> 前/之前/以前 别提醒我`
   例：`晚上 11 点前别提醒我` → 00:00–23:00。

时间写法：24 小时制 `HH:MM` / `HH点` / `HH点半` / `HH点MM分`，可带时段词
（凌晨/早上/上午/中午/下午/晚上/夜里/夜间）；时段词按 12 小时制换算。
窗口左闭右开 `[start, end)`，end 为 1440 表示 24:00；跨天窗口 start > end 时按
`m >= start or m < end` 判断。没有命中任何窗口 / 解析失败 / kind 为「其他」→ 不抑制。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import datetime

from app.core.timeutil import TZ_SHANGHAI

SUPPRESSION_KINDS = frozenset({"作息", "提醒偏好"})
NO_REMIND_WORDS = (
    "别提醒",
    "不要提醒",
    "不提醒",
    "别再提醒",
    "不用提醒",
    "别弹",
    "不要弹",
    "别打扰",
    "不要打扰",
    "免打扰",
)
_PERIOD = r"(?:凌晨|早上|上午|中午|下午|晚上|夜里|夜间)"
_RANGE_RE = re.compile(
    rf"(?P<p1>{_PERIOD}?)\s*(?P<h1>\d{{1,2}})\s*"
    r"(?:(?:[:：]\s*(?P<m1>\d{2}))|(?:点(?:\s*(?P<x1>半|\d{1,2})\s*分?)?))?"
    r"\s*(?:到|至|~|～|-|—|–)\s*"
    rf"(?P<p2>{_PERIOD}?)\s*(?P<h2>\d{{1,2}})\s*"
    r"(?:(?:[:：]\s*(?P<m2>\d{2}))|(?:点(?:\s*(?P<x2>半|\d{1,2})\s*分?)?))?"
)
_SINGLE_RE = re.compile(
    rf"(?P<p>{_PERIOD}?)\s*(?P<h>\d{{1,2}})\s*"
    r"(?:(?:[:：]\s*(?P<m>\d{2}))|(?:点(?:\s*(?P<x>半|\d{1,2})\s*分?)?))?"
    r"\s*(?P<rel>以后|之后|后|以前|之前|前)"
)
_FULLWIDTH = str.maketrans("０１２３４５６７８９：，－～", "0123456789:,-~")


def _normalize(content: str) -> str:
    return content.translate(_FULLWIDTH).strip()


def _has_prohibition(text: str) -> bool:
    return any(word in text for word in NO_REMIND_WORDS)


def _to_minutes(
    period: str | None,
    hour_text: str | None,
    minute_text: str | None,
    extra: str | None,
    *,
    allow_24: bool = False,
) -> int | None:
    if hour_text is None:
        return None
    hour = int(hour_text)
    if minute_text is not None:
        minute = int(minute_text)
    elif extra == "半":
        minute = 30
    elif extra:
        minute = int(extra)
    else:
        minute = 0
    if not (0 <= minute <= 59):
        return None
    if allow_24 and hour == 24 and minute == 0 and not period:
        return 1440
    if not (0 <= hour <= 23):
        return None
    if period in ("晚上", "夜里", "夜间"):
        if 1 <= hour <= 11:
            hour += 12
        elif hour == 12:
            hour = 0
    elif period == "下午":
        if 1 <= hour <= 11:
            hour += 12
    elif period == "中午":
        if 1 <= hour <= 5:
            hour += 12
    elif period == "凌晨" and hour == 12:
        hour = 0
    return hour * 60 + minute


def parse_suppression_window(content: str) -> tuple[int, int] | None:
    """把一条偏好解析成 [start, end) 分钟窗口；无法确定性解析时返回 None。"""
    text = _normalize(content)
    if not text or not _has_prohibition(text):
        return None

    range_match = _RANGE_RE.search(text)
    if range_match:
        p1 = range_match.group("p1") or None
        p2 = range_match.group("p2") or None
        h2 = range_match.group("h2")
        # 「下午 2 点到 4 点」「晚上 8 点到 11 点」省略后一个时段词时继承前一个
        if p2 is None and p1 in ("下午", "中午") and h2 is not None and 1 <= int(h2) <= 11:
            p2 = p1
        if p2 is None and p1 in ("晚上", "夜里", "夜间") and h2 is not None and 7 <= int(h2) <= 11:
            p2 = p1
        start = _to_minutes(
            p1,
            range_match.group("h1"),
            range_match.group("m1"),
            range_match.group("x1"),
        )
        end = _to_minutes(
            p2,
            h2,
            range_match.group("m2"),
            range_match.group("x2"),
            allow_24=True,
        )
        if start is None or end is None or start == end:
            return None
        if end == 0 and start > 0:
            end = 1440
        return start, end

    single = _SINGLE_RE.search(text)
    if single:
        moment = _to_minutes(
            single.group("p") or None,
            single.group("h"),
            single.group("m"),
            single.group("x"),
        )
        if moment is None:
            return None
        rel = single.group("rel")
        if rel in ("后", "以后", "之后"):
            if moment >= 1440:
                return None
            return moment, 1440
        if moment <= 0:
            return None
        return 0, moment
    return None


def _window_hit(window: tuple[int, int], minute_of_day: int) -> bool:
    start, end = window
    if start < end:
        return start <= minute_of_day < end
    # 跨天窗口：如 [23:00, 07:00)
    return minute_of_day >= start or minute_of_day < end


def is_suppressed(preferences: Iterable[tuple[str, str]], moment: datetime) -> bool:
    """在给定时刻是否命中任一作息/提醒偏好抑制窗口。"""
    local = moment if moment.tzinfo is not None else moment.replace(tzinfo=TZ_SHANGHAI)
    local = local.astimezone(TZ_SHANGHAI)
    minute_of_day = local.hour * 60 + local.minute
    for kind, content in preferences:
        if kind not in SUPPRESSION_KINDS:
            continue
        window = parse_suppression_window(content)
        if window is not None and _window_hit(window, minute_of_day):
            return True
    return False


__all__: Sequence[str] = (
    "NO_REMIND_WORDS",
    "SUPPRESSION_KINDS",
    "is_suppressed",
    "parse_suppression_window",
)
