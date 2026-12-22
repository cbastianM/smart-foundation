"""Espacio de trabajo: modelo de suelo y estado general del proyecto."""
from fastapi import APIRouter

from backend.api.schemas import SoilProfileUpdate, WorkspaceModelUpdate
from backend.api.services.workspace import update_soil_profile, update_workspace_model, workspace_payload

router = APIRouter()


@router.get("/workspace")
def get_workspace() -> dict:
    return workspace_payload()


@router.put("/workspace/model")
def put_workspace_model(payload: WorkspaceModelUpdate) -> dict:
    return update_workspace_model(payload)


@router.put("/soil/profile")
def put_soil_profile(payload: SoilProfileUpdate) -> dict:
    return update_soil_profile(payload)
