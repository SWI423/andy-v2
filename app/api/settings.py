"""设置接口（M7 / F16）。"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.schemas.settings import SettingsUpdate
from app.services import settings as settings_service

router = APIRouter(prefix="/api/settings", tags=["settings"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("")
def get_settings(session: SessionDep) -> dict[str, Any]:
    return settings_service.get_settings(session)


@router.put("")
def put_settings(payload: SettingsUpdate, session: SessionDep) -> dict[str, Any]:
    return settings_service.update_settings(session, payload)
