"""FastAPI 依赖：从应用状态取数据库会话工厂与模型网关。"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

from app.core.model_gateway import ModelGateway, build_default_gateway


def get_session(request: Request) -> Iterator[Session]:
    factory: sessionmaker[Session] = request.app.state.session_factory
    session = factory()
    try:
        yield session
    finally:
        session.close()


def get_gateway(request: Request) -> ModelGateway:
    """优先取应用状态里注入的网关；没有则懒创建默认网关（测试用 dependency_overrides）。"""
    gateway: ModelGateway | None = getattr(request.app.state, "gateway", None)
    if gateway is None:
        gateway = build_default_gateway()
        request.app.state.gateway = gateway
    return gateway
