"""视图与时间轨接口（M2 / M10）：只读查询。"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.services import views as views_service

router = APIRouter(tags=["views"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("/api/views/today")
def get_today_view(session: SessionDep) -> dict[str, Any]:
    return views_service.get_today_view(session)


@router.get("/api/views/week")
def get_week_view(session: SessionDep) -> dict[str, Any]:
    return views_service.get_week_view(session)


@router.get("/api/views/overdue")
def get_overdue_view(session: SessionDep) -> dict[str, Any]:
    return views_service.get_overdue_view(session)


@router.get("/api/views/alarm")
def get_alarm_view(session: SessionDep) -> dict[str, Any]:
    return views_service.get_alarm_view(session)


@router.get("/api/timeline")
def get_timeline(
    session: SessionDep,
    from_: Annotated[str | None, Query(alias="from")] = None,
    to: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    return views_service.get_timeline(session, from_, to)
