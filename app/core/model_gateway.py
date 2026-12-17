"""模型网关（M4）：主模型 → 备用模型降级、Token 预算熔断（NFR-14 / CR-P3-04）。

实现说明（P2 ADR-004）：
- 真实调用走 openai-agents 0.27.0 的 Agent + Runner.run，模型用 OpenAIChatCompletionsModel
  指向阿里云百炼的 OpenAI 兼容端点（通用域名 …/compatible-mode/v1，不要用 ws- 专属域名）。
- 网关本身不绑定具体模型实现：调用方注入 ModelRunner（测试注入假 runner，不联网）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

from agents import Agent, OpenAIChatCompletionsModel, RunConfig, Runner
from openai import AsyncOpenAI

from app.core.config import Settings, get_settings

# 单次模型调用 Token 上限（NFR-14：超 8k 中断并提示）
DEFAULT_TOKEN_BUDGET = 8000


@dataclass(frozen=True)
class ModelCallResult:
    """一次模型调用的原始结果（由 runner 返回）。"""

    text: str
    model: str
    tokens_in: int
    tokens_out: int
    tokens_total: int


@dataclass(frozen=True)
class GatewayResult:
    """网关调用结果：含是否降级与耗时。"""

    text: str
    model: str
    is_fallback: bool
    tokens_in: int
    tokens_out: int
    tokens_total: int
    duration_ms: int


class ModelRunner(Protocol):
    async def __call__(
        self, *, model: str, instructions: str, input_text: str
    ) -> ModelCallResult: ...


class ModelUnavailable(Exception):
    """主模型失败且降级后仍失败（对应 P3 错误码 MODEL_UNAVAILABLE）。"""


class TokenBudgetExceeded(Exception):
    """单次模型调用 Token 超过上限（NFR-14 / CR-P3-04 TOKEN_BUDGET_EXCEEDED）。"""

    def __init__(self, tokens_total: int, budget_tokens: int) -> None:
        self.tokens_total = tokens_total
        self.budget_tokens = budget_tokens
        super().__init__(
            f"本次内容超出单次 Token 上限（{budget_tokens}），已中断，实际 {tokens_total}"
        )


class AgentsModelRunner:
    """真实模型 runner：openai-agents Runner.run + 百炼 OpenAI 兼容端点。"""

    def __init__(self, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self._client = AsyncOpenAI(
            api_key=cfg.dashscope_api_key,
            base_url=cfg.dashscope_base_url,
            timeout=cfg.model_timeout_seconds,
        )
        self._models: dict[str, OpenAIChatCompletionsModel] = {}

    def _model_for(self, model_name: str) -> OpenAIChatCompletionsModel:
        model = self._models.get(model_name)
        if model is None:
            model = OpenAIChatCompletionsModel(model=model_name, openai_client=self._client)
            self._models[model_name] = model
        return model

    async def __call__(self, *, model: str, instructions: str, input_text: str) -> ModelCallResult:
        agent = Agent(name="andy-skill", instructions=instructions, model=self._model_for(model))
        result = await Runner.run(agent, input_text, run_config=RunConfig(tracing_disabled=True))
        usage = result.context_wrapper.usage
        tokens_in = int(usage.input_tokens)
        tokens_out = int(usage.output_tokens)
        tokens_total = int(usage.total_tokens) or (tokens_in + tokens_out)
        return ModelCallResult(
            text=str(result.final_output),
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            tokens_total=tokens_total,
        )


class ModelGateway:
    """主备降级 + Token 预算熔断。"""

    def __init__(
        self,
        *,
        runner: ModelRunner,
        primary_model: str,
        fallback_model: str,
        budget_tokens: int = DEFAULT_TOKEN_BUDGET,
    ) -> None:
        self._runner = runner
        self.primary_model = primary_model
        self.fallback_model = fallback_model
        self.budget_tokens = budget_tokens

    async def call(self, *, instructions: str, input_text: str) -> GatewayResult:
        started = time.perf_counter()
        is_fallback = False
        try:
            raw = await self._runner(
                model=self.primary_model, instructions=instructions, input_text=input_text
            )
        except Exception as primary_exc:
            try:
                raw = await self._runner(
                    model=self.fallback_model, instructions=instructions, input_text=input_text
                )
            except Exception as fallback_exc:
                raise ModelUnavailable(
                    f"主模型与备用模型均失败：{type(primary_exc).__name__}: {primary_exc}; "
                    f"fallback: {type(fallback_exc).__name__}: {fallback_exc}"
                ) from fallback_exc
            is_fallback = True

        duration_ms = int((time.perf_counter() - started) * 1000)

        # NFR-14：严格「超过 8000」才拦截；恰好 8000 放行
        if raw.tokens_total > self.budget_tokens:
            raise TokenBudgetExceeded(raw.tokens_total, self.budget_tokens)

        return GatewayResult(
            text=raw.text,
            model=raw.model,
            is_fallback=is_fallback,
            tokens_in=raw.tokens_in,
            tokens_out=raw.tokens_out,
            tokens_total=raw.tokens_total,
            duration_ms=duration_ms,
        )


def build_default_gateway(settings: Settings | None = None) -> ModelGateway:
    """按 .env 构造默认网关（主 LLM_MODEL → 备 LLM_MODEL_CHEAP）。"""
    cfg = settings or get_settings()
    return ModelGateway(
        runner=AgentsModelRunner(cfg),
        primary_model=cfg.llm_model,
        fallback_model=cfg.llm_model_cheap,
    )
