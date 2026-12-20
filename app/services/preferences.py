"""长期偏好（M7 / F13）：增删查、一句话抽取候选（不写偏好库）。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.core.kernel import Kernel, SkillSpec
from app.core.model_gateway import ModelGateway, ModelUnavailable, TokenBudgetExceeded
from app.core.timeutil import now_iso
from app.db.models import Preference
from app.db.session import get_db_path
from app.schemas.settings import PreferenceCreateRequest, PreferenceExtractRequest

PREF_KINDS = ("作息", "提醒偏好", "其他")
CONTENT_MAX = 200
TEXT_MAX = 500

_PROMPT = """你是 Andy 的长期偏好抽取器。判断用户这句话里是否包含值得长期记住的个人偏好
（作息、提醒偏好、其他）。

只输出一个 JSON 对象，不要输出解释、不要使用 Markdown 代码块：
{"is_preference": true, "kind": "作息|提醒偏好|其他", "content": "不超过 200 字的一句话偏好"}
若没有明确、可长期复用的偏好，只输出：
{"is_preference": false}

判断规则：
- 一次性安排（如“明天下午提醒我开会”）不是长期偏好；
- 明确表达以后通常怎样的习惯、禁忌或喜好才是长期偏好；
- kind 含义：作息 = 睡眠/起床/吃饭等日常作息；提醒偏好 = 提醒时间、方式、频率相关；
  其他 = 其他长期偏好；
- content 改写成简洁完整的一句话，不超过 200 字；
- 无法判断时宁可不抽取，不要编造。"""

SKILL = SkillSpec(name="preference_extract", run_type="抽取", instructions=_PROMPT)


def _preference_out(row: Preference) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "content": row.content,
        "created_at": row.created_at,
    }


def list_preferences(session: Session) -> dict[str, Any]:
    rows = list(session.scalars(select(Preference).order_by(Preference.id.desc())).all())
    return {"items": [_preference_out(row) for row in rows]}


def _validate_kind(value: str) -> str:
    if value not in PREF_KINDS:
        raise ApiError(
            "PREFERENCE_INVALID",
            "偏好类型只能是 作息 / 提醒偏好 / 其他",
            400,
            "kind",
        )
    return value


def _normalize_content(value: str) -> str:
    content = value.strip()
    if not content:
        raise ApiError("PREFERENCE_INVALID", "偏好内容不能为空", 400, "content")
    if len(content) > CONTENT_MAX:
        raise ApiError("PREFERENCE_INVALID", "偏好内容不超过 200 字", 400, "content")
    return content


def create_preference(session: Session, payload: PreferenceCreateRequest) -> dict[str, Any]:
    kind = _validate_kind(payload.kind)
    content = _normalize_content(payload.content)
    row = Preference(kind=kind, content=content, created_at=now_iso())
    session.add(row)
    session.commit()
    session.refresh(row)
    return _preference_out(row)


def delete_preference(session: Session, preference_id: int) -> None:
    row = session.get(Preference, preference_id)
    if row is None:
        raise ApiError("PREFERENCE_NOT_FOUND", "偏好不存在", 404)
    session.delete(row)
    session.commit()


def normalize_extract_text(value: str) -> str:
    text = value.strip()
    if not text:
        raise ApiError("TEXT_EMPTY", "请输入文本", 400, "text")
    if len(text) > TEXT_MAX:
        raise ApiError("TEXT_TOO_LONG", "文本过长，请控制在 500 字以内", 400, "text")
    return text


def parse_extract_output(raw: str) -> dict[str, str] | None:
    """从模型输出中容错解析候选；不是合法偏好一律返回 None。"""
    text = raw.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed: Any = json.loads(text[start : end + 1])
    except ValueError, TypeError:
        return None
    if not isinstance(parsed, dict):
        return None
    if "is_preference" in parsed and parsed["is_preference"] is not True:
        return None
    kind = parsed.get("kind")
    content = parsed.get("content")
    if not isinstance(kind, str) or kind not in PREF_KINDS:
        return None
    if not isinstance(content, str):
        return None
    cleaned = content.strip()
    if not (1 <= len(cleaned) <= CONTENT_MAX):
        return None
    return {"kind": kind, "content": cleaned}


async def extract_preference(
    payload: PreferenceExtractRequest, gateway: ModelGateway
) -> dict[str, Any]:
    """一句话 → 候选（不写 preference 表）；模型失败/熔断按 P3 错误码返回。"""
    text = normalize_extract_text(payload.text)
    kernel = Kernel(gateway=gateway, db_path=get_db_path())
    try:
        result = await kernel.run_skill(SKILL, text)
    except TokenBudgetExceeded as exc:
        raise ApiError(
            "TOKEN_BUDGET_EXCEEDED",
            f"本次内容超出单次 Token 上限（{exc.budget_tokens}），已中断，请精简后重试",
            400,
            "text",
        ) from exc
    except ModelUnavailable as exc:
        raise ApiError("MODEL_UNAVAILABLE", "模型暂时不可用，请稍后重试", 503) from exc

    candidate = parse_extract_output(result.text)
    if candidate is None:
        return {"candidate": None, "message": "没有识别到偏好"}
    return {"candidate": candidate, "message": "已识别偏好候选，请确认后添加"}
