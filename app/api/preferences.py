"""长期偏好接口（M7 / F13）。"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_gateway, get_session
from app.core.model_gateway import ModelGateway
from app.schemas.settings import PreferenceCreateRequest, PreferenceExtractRequest
from app.services import preferences as preference_service

router = APIRouter(prefix="/api/preferences", tags=["preferences"])
SessionDep = Annotated[Session, Depends(get_session)]
GatewayDep = Annotated[ModelGateway, Depends(get_gateway)]


@router.get("")
def list_preferences(session: SessionDep) -> dict[str, Any]:
    return preference_service.list_preferences(session)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_preference(payload: PreferenceCreateRequest, session: SessionDep) -> dict[str, Any]:
    return preference_service.create_preference(session, payload)


@router.post("/extract")
async def extract_preference(
    payload: PreferenceExtractRequest, gateway: GatewayDep
) -> dict[str, Any]:
    return await preference_service.extract_preference(payload, gateway)


@router.delete("/{preference_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_preference(preference_id: int, session: SessionDep) -> Response:
    preference_service.delete_preference(session, preference_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
