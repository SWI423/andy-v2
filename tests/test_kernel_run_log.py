"""T03 内核测试：AC-76–79 与 NFR-14（CR-P3-04）。全部用假 runner，不联网。"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest

from app.core.kernel import Kernel, SkillSpec
from app.core.model_gateway import (
    ModelCallResult,
    ModelGateway,
    ModelUnavailable,
    TokenBudgetExceeded,
)
from app.db.session import init_db

PRIMARY = "primary-model"
FALLBACK = "fallback-model"
SKILL = SkillSpec(name="task_extract", run_type="抽取", instructions="你是任务抽取器。")


class FakeRunner:
    def __init__(self, outcomes: dict[str, ModelCallResult | Exception]) -> None:
        self._outcomes = outcomes
        self.calls: list[str] = []

    async def __call__(self, *, model: str, instructions: str, input_text: str) -> ModelCallResult:
        self.calls.append(model)
        outcome = self._outcomes[model]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _ok(tokens_in: int = 120, tokens_out: int = 80, model: str = PRIMARY) -> ModelCallResult:
    return ModelCallResult(
        text="抽取结果",
        model=model,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        tokens_total=tokens_in + tokens_out,
    )


def _make_kernel(db_path: Path, runner: FakeRunner) -> Kernel:
    init_db(db_path)
    gateway = ModelGateway(runner=runner, primary_model=PRIMARY, fallback_model=FALLBACK)
    return Kernel(gateway=gateway, db_path=db_path)


def _logs(db_path: Path) -> list[dict[str, object]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT * FROM run_log ORDER BY id").fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def test_run_skill__AC_76(db_path: Path) -> None:
    runner = FakeRunner({PRIMARY: _ok()})
    kernel = _make_kernel(db_path, runner)
    result = asyncio.run(kernel.run_skill(SKILL, "高数作业明天 23:59 前提交"))
    logs = _logs(db_path)
    assert len(logs) == 1
    log = logs[0]
    assert log["created_at"] and str(log["created_at"]).endswith("+08:00")
    assert log["run_type"] == "抽取"
    assert log["input_summary"]
    assert log["tokens_in"] == 120
    assert log["tokens_out"] == 80
    assert log["tokens_total"] == 200
    assert int(log["duration_ms"]) >= 0  # type: ignore[arg-type]
    assert log["model"] == PRIMARY
    assert log["is_fallback"] == 0
    assert log["result"] == "成功"
    assert log["error_summary"] is None
    assert result.text == "抽取结果"
    assert result.run_id == log["id"]
    assert result.is_fallback is False


def test_run_skill__AC_77(db_path: Path) -> None:
    runner = FakeRunner({PRIMARY: RuntimeError("主模型超时"), FALLBACK: RuntimeError("备用也挂了")})
    kernel = _make_kernel(db_path, runner)
    with pytest.raises(ModelUnavailable):
        asyncio.run(kernel.run_skill(SKILL, "高数作业明天交"))
    logs = _logs(db_path)
    assert len(logs) == 1
    log = logs[0]
    assert log["result"] == "失败"
    assert log["error_summary"]
    assert "RuntimeError" in str(log["error_summary"])
    assert log["tokens_total"] == 0
    assert runner.calls == [PRIMARY, FALLBACK]


def test_run_skill__AC_78(db_path: Path) -> None:
    runner = FakeRunner({PRIMARY: RuntimeError("主模型 503"), FALLBACK: _ok(model=FALLBACK)})
    kernel = _make_kernel(db_path, runner)
    result = asyncio.run(kernel.run_skill(SKILL, "高数作业明天交"))
    logs = _logs(db_path)
    assert len(logs) == 1
    log = logs[0]
    assert log["is_fallback"] == 1
    assert log["model"] == FALLBACK
    assert log["result"] == "失败后有降级"
    assert result.is_fallback is True
    assert result.model == FALLBACK
    assert runner.calls == [PRIMARY, FALLBACK]


def test_run_skill__AC_79(db_path: Path) -> None:
    runner = FakeRunner({PRIMARY: _ok()})
    kernel = _make_kernel(db_path, runner)
    secret_input = "明天交高数作业，我的 key 是 sk-abcdef0123456789 别告诉别人"
    asyncio.run(kernel.run_skill(SKILL, secret_input))
    logs = _logs(db_path)
    assert len(logs) == 1
    row_text = json.dumps(logs[0], ensure_ascii=False)
    assert "sk-" not in row_text
    assert "[REDACTED]" in str(logs[0]["input_summary"])


def test_input_summary_truncated__C_01(db_path: Path) -> None:
    runner = FakeRunner({PRIMARY: _ok()})
    kernel = _make_kernel(db_path, runner)
    long_text = "学" * 5000
    asyncio.run(kernel.run_skill(SKILL, long_text))
    summary = str(_logs(db_path)[0]["input_summary"])
    assert len(summary) <= 201  # 200 字 + 省略号
    assert summary != long_text


def test_model_gateway__NFR_14(db_path: Path) -> None:
    over = ModelCallResult(
        text="不该被采用", model=PRIMARY, tokens_in=5000, tokens_out=3001, tokens_total=8001
    )
    runner = FakeRunner({PRIMARY: over})
    kernel = _make_kernel(db_path, runner)
    with pytest.raises(TokenBudgetExceeded):
        asyncio.run(kernel.run_skill(SKILL, "超长输入"))
    logs = _logs(db_path)
    assert len(logs) == 1
    log = logs[0]
    assert log["result"] == "失败"
    assert log["tokens_total"] == 8001
    assert "Token" in str(log["error_summary"])
    assert runner.calls == [PRIMARY]  # 预算超限不降级、不再试备用


def test_model_gateway__boundary_8000(db_path: Path) -> None:
    at_limit = ModelCallResult(
        text="刚好 8000", model=PRIMARY, tokens_in=5000, tokens_out=3000, tokens_total=8000
    )
    runner = FakeRunner({PRIMARY: at_limit})
    kernel = _make_kernel(db_path, runner)
    result = asyncio.run(kernel.run_skill(SKILL, "刚好到上限"))
    assert result.text == "刚好 8000"
    assert _logs(db_path)[0]["result"] == "成功"


def test_run_skill_no_tool_calls__C_03(db_path: Path) -> None:
    runner = FakeRunner({PRIMARY: _ok()})
    kernel = _make_kernel(db_path, runner)
    asyncio.run(kernel.run_skill(SKILL, "没有工具调用"))
    log = _logs(db_path)[0]
    assert log["tool_calls"] is None
    assert log["result"] == "成功"
