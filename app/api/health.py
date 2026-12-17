from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["系统"])


@router.get("/api/health", summary="健康检查")
def health() -> dict[str, str]:
    return {"status": "ok"}
