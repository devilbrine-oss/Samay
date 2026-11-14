"""Advisory-model routes (batch E6-Q): model status for the dashboard."""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas.platform import ModelInfo
from app.services.ml_advisory import available_models

router = APIRouter(prefix="/api/science", tags=["science"])


@router.get("/models", response_model=list[ModelInfo])
def list_models() -> list[ModelInfo]:
    """Every carded model in ``data/models`` (empty list when there is none)."""
    return available_models()
