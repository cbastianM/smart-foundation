"""Interacción de asentamientos en grupo de zapatas."""
from fastapi import APIRouter

from backend.api.schemas import GroupCalculation
from backend.api.services.group import calculate_group_consolidation, calculate_group_elastic

router = APIRouter(prefix="/group")


@router.post("/elastic")
def post_group_elastic(payload: GroupCalculation) -> dict:
    return calculate_group_elastic(payload)


@router.post("/consolidation")
def post_group_consolidation(payload: GroupCalculation) -> dict:
    return calculate_group_consolidation(payload)
