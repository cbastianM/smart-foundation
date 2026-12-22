"""Capacidad de carga y dimensionamiento de zapatas."""
from fastapi import APIRouter

from backend.api.schemas import CapacityCalculation, CapacityFootingUpdate, FootingDfUpdate, FootingSelection
from backend.api.services.capacity import (
    calculate_capacity,
    combine_footings,
    separate_footings,
    set_footing_df,
    update_capacity_footing,
)

router = APIRouter()


@router.post("/capacity/calculate")
def post_capacity_calculation(payload: CapacityCalculation) -> dict:
    return calculate_capacity(payload)


@router.put("/capacity/footing-df/{node_id}")
def put_footing_df(node_id: str, payload: FootingDfUpdate) -> dict:
    return set_footing_df(node_id, payload)


@router.post("/capacity/combine")
def post_capacity_combine(payload: FootingSelection) -> dict:
    return combine_footings(payload.node_ids)


@router.post("/capacity/separate")
def post_capacity_separate(payload: FootingSelection) -> dict:
    return separate_footings(payload.node_ids)


@router.patch("/capacity/footings/{node_id}")
def patch_capacity_footing(node_id: str, payload: CapacityFootingUpdate) -> dict:
    return update_capacity_footing(node_id, payload)
