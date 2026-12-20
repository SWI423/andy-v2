"""设置（M7 / F16）：单行表 id=1 的读取与全量更新。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.core.timeutil import next_iso_after, now_iso
from app.db.models import Setting
from app.schemas.settings import SettingsUpdate

DEFAULT_LEADS: list[int] = [1440, 60]
DEFAULT_SOUND = "默认"
LEAD_MIN = 1
LEAD_MAX = 43200
LEAD_COUNT_MAX = 20


def validate_lead_minutes(value: list[int]) -> list[int]:
    """默认提前量：1–20 个互不相同的 1–43200 整数；失败抛 REMIND_LEADS_INVALID。"""
    if not (1 <= len(value) <= LEAD_COUNT_MAX):
        raise ApiError(
            "REMIND_LEADS_INVALID",
            "提前量需为 1–20 个 1–43200 的整数",
            400,
            "remind_lead_minutes",
        )
    if any(isinstance(v, bool) or not (LEAD_MIN <= v <= LEAD_MAX) for v in value):
        raise ApiError(
            "REMIND_LEADS_INVALID",
            "提前量需为 1–20 个 1–43200 的整数",
            400,
            "remind_lead_minutes",
        )
    if len(set(value)) != len(value):
        raise ApiError("REMIND_LEADS_INVALID", "提前量不能重复", 400, "remind_lead_minutes")
    return value


def _parse_leads(raw: str | None) -> list[int]:
    """读取时容错：库里值坏了就退回默认值，不让设置页打不开。"""
    if not raw:
        return list(DEFAULT_LEADS)
    try:
        parsed: Any = json.loads(raw)
    except ValueError, TypeError:
        return list(DEFAULT_LEADS)
    if not isinstance(parsed, list):
        return list(DEFAULT_LEADS)
    try:
        validate_lead_minutes(parsed)
    except ApiError:
        return list(DEFAULT_LEADS)
    return list(parsed)


def _settings_out(row: Setting) -> dict[str, Any]:
    sound = (
        row.remind_sound_default if row.remind_sound_default in ("默认", "静音") else DEFAULT_SOUND
    )
    return {
        "remind_lead_minutes": _parse_leads(row.remind_lead_minutes),
        "remind_sound_default": sound,
    }


def _get_or_create_row(session: Session) -> Setting:
    row = session.get(Setting, 1)
    if row is None:
        row = Setting(
            id=1,
            remind_lead_minutes=json.dumps(DEFAULT_LEADS),
            remind_sound_default=DEFAULT_SOUND,
            updated_at=now_iso(),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
    return row


def get_settings(session: Session) -> dict[str, Any]:
    row = _get_or_create_row(session)
    return _settings_out(row)


def update_settings(session: Session, payload: SettingsUpdate) -> dict[str, Any]:
    """全量更新两个字段：全部校验通过后一次提交，只更新 id=1，不新增行。"""
    leads = validate_lead_minutes(payload.remind_lead_minutes)
    row = session.get(Setting, 1)
    if row is None:
        row = Setting(
            id=1,
            remind_lead_minutes=json.dumps(leads),
            remind_sound_default=payload.remind_sound_default,
            updated_at=now_iso(),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
    else:
        stamp = next_iso_after(row.updated_at)
        # 显式整行 UPDATE 两个字段：不依赖 ORM「只更新脏字段」，
        # 避免并发时 A 的提前量 + B 的提示音拼成混合值（P4 T08 反向审查③）。
        session.execute(
            update(Setting)
            .where(Setting.id == 1)
            .values(
                remind_lead_minutes=json.dumps(leads),
                remind_sound_default=payload.remind_sound_default,
                updated_at=stamp,
            )
        )
        session.commit()
        session.refresh(row)
    return _settings_out(row)
