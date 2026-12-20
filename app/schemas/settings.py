"""设置与偏好相关请求模型（字段语义见 docs/P3_接口与数据契约.md §2.8）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, StrictInt

RemindSound = Literal["默认", "静音"]


class SettingsUpdate(BaseModel):
    remind_lead_minutes: list[StrictInt]
    remind_sound_default: RemindSound


class PreferenceCreateRequest(BaseModel):
    kind: str
    content: str


class PreferenceExtractRequest(BaseModel):
    text: str
