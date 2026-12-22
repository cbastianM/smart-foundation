"""Asentamientos individuales: elástico y por consolidación."""
from fastapi import APIRouter

from backend.api.schemas import SettlementCalculation
from backend.api.services.settlement import calculate_consolidation, calculate_elastic_settlement

router = APIRouter(prefix="/settlement")


@router.post("/elastic")
def post_elastic_settlement(payload: SettlementCalculation) -> dict:
    return calculate_elastic_settlement(payload)


@router.post("/consolidation")
def post_consolidation(payload: SettlementCalculation) -> dict:
    return calculate_consolidation(payload)
