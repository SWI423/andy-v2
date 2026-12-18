"""任务接口（M1）：手动录入、详情、编辑、删除。"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.schemas.task import TaskCreateRequest, TaskUpdateRequest
from app.services import tasks as task_service

router = APIRouter(prefix="/api/tasks", tags=["tasks"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreateRequest, session: SessionDep) -> dict[str, Any]:
    return task_service.create_task(session, payload)


@router.get("/{task_id}")
def get_task(task_id: int, session: SessionDep) -> dict[str, Any]:
    return task_service.get_task(session, task_id)


@router.patch("/{task_id}")
def patch_task(task_id: int, payload: TaskUpdateRequest, session: SessionDep) -> dict[str, Any]:
    task = task_service.update_task(session, task_id, payload)
    # G2 尚未接入 F6 后续候选模型（T17 / G12），按 P3「无输出或失败 → null」先返回 null
    return {"task": task, "followup_candidates": None}


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: int, session: SessionDep) -> Response:
    task_service.delete_task(session, task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
