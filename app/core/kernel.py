"""Harness 内核（M4）：所有技能都经 run_skill 执行，并统一写 run_log（AC-76–79）。"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from app.core.model_gateway import ModelGateway, TokenBudgetExceeded
from app.core.timeutil import now_iso
from app.db.models import RunLog
from app.db.session import make_engine, make_session_factory, session_scope

# AC-79 / NFR-05：任何形如 sk-xxxx 的字符串都不得进入 run_log
_SECRET_PATTERN = re.compile(r"sk-[A-Za-z0-9_\-]{4,}")
_SUMMARY_LIMIT = 200
_ERROR_LIMIT = 300


def redact_secrets(text: str) -> str:
    return _SECRET_PATTERN.sub("[REDACTED]", text)


def make_input_summary(text: str, limit: int = _SUMMARY_LIMIT) -> str:
    """输入摘要：先脱敏、压缩空白，再截断（不存超长原文，AC-79 / P3 §2.6）。"""
    cleaned = " ".join(redact_secrets(text).split())
    if len(cleaned) > limit:
        cleaned = cleaned[:limit] + "…"
    return cleaned


def make_error_summary(exc: Exception, limit: int = _ERROR_LIMIT) -> str:
    raw = f"{type(exc).__name__}: {exc}"
    cleaned = redact_secrets(raw)
    if len(cleaned) > limit:
        cleaned = cleaned[:limit] + "…"
    return cleaned


@dataclass(frozen=True)
class SkillSpec:
    """一个技能给内核的最小声明。"""

    name: str
    run_type: str  # 必须属于 schema.sql run_log.run_type 的枚举
    instructions: str  # 系统提示词


@dataclass(frozen=True)
class SkillRunResult:
    text: str
    model: str
    is_fallback: bool
    tokens_in: int
    tokens_out: int
    tokens_total: int
    duration_ms: int
    run_id: int


class Kernel:
    def __init__(self, gateway: ModelGateway, db_path: str | Path | None = None) -> None:
        self._gateway = gateway
        self._session_factory: sessionmaker[Session] = make_session_factory(make_engine(db_path))

    async def run_skill(
        self,
        skill: SkillSpec,
        input_text: str,
        *,
        tool_calls: list[dict[str, object]] | None = None,
    ) -> SkillRunResult:
        """执行一个技能并写 1 条 run_log（成功、降级成功、失败都记；异常不吞）。"""
        started = time.perf_counter()
        summary = make_input_summary(input_text)
        tool_calls_json = (
            json.dumps(tool_calls, ensure_ascii=False) if tool_calls is not None else None
        )

        try:
            result = await self._gateway.call(
                instructions=skill.instructions, input_text=input_text
            )
        except Exception as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            tokens_total = exc.tokens_total if isinstance(exc, TokenBudgetExceeded) else 0
            self._write_log(
                run_type=skill.run_type,
                input_summary=summary,
                tool_calls=tool_calls_json,
                tokens_in=0,
                tokens_out=0,
                tokens_total=tokens_total,
                duration_ms=duration_ms,
                model=self._gateway.primary_model,
                is_fallback=0,
                result="失败",
                error_summary=make_error_summary(exc),
            )
            raise

        result_label = "失败后有降级" if result.is_fallback else "成功"
        run_id = self._write_log(
            run_type=skill.run_type,
            input_summary=summary,
            tool_calls=tool_calls_json,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            tokens_total=result.tokens_total,
            duration_ms=result.duration_ms,
            model=result.model,
            is_fallback=1 if result.is_fallback else 0,
            result=result_label,
            error_summary=None,
        )
        return SkillRunResult(
            text=result.text,
            model=result.model,
            is_fallback=result.is_fallback,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            tokens_total=result.tokens_total,
            duration_ms=result.duration_ms,
            run_id=run_id,
        )

    def _write_log(
        self,
        *,
        run_type: str,
        input_summary: str,
        tool_calls: str | None,
        tokens_in: int,
        tokens_out: int,
        tokens_total: int,
        duration_ms: int,
        model: str,
        is_fallback: int,
        result: str,
        error_summary: str | None,
    ) -> int:
        with session_scope(self._session_factory) as session:
            row = RunLog(
                created_at=now_iso(),
                run_type=run_type,
                input_summary=input_summary,
                tool_calls=tool_calls,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                tokens_total=tokens_total,
                duration_ms=duration_ms,
                model=model,
                is_fallback=is_fallback,
                result=result,
                error_summary=error_summary,
            )
            session.add(row)
            session.flush()
            return int(row.id)
