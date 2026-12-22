"""Asentamiento diferencial según límites NSR-10."""
from fastapi import APIRouter

from backend.api.schemas import DifferentialCalculation
from backend.api.services.differential import calculate_differential

router = APIRouter()


@router.post("/differential/calculate")
def post_differential_calculation(payload: DifferentialCalculation) -> dict:
    return calculate_differential(payload)
