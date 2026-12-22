"""Bulbos de presión Boussinesq."""
from fastapi import APIRouter

from backend.api.schemas import BulbCalculation
from backend.api.services.bulbs import calculate_bulb

router = APIRouter()


@router.post("/bulbs/calculate")
def post_bulb_calculation(payload: BulbCalculation) -> dict:
    return calculate_bulb(payload)
