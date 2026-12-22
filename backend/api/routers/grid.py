"""Grilla de apoyos: coordenadas, nodos y cargas de servicio."""
from fastapi import APIRouter

from backend.api.schemas import GridCreate, GridFromCoordinates, NodeName, NodeUpdate
from backend.api.services.grid import (
    clear_grid,
    create_grid,
    create_grid_from_coordinates,
    rename_node,
    update_node,
)

router = APIRouter()


@router.post("/grid")
def post_grid(payload: GridCreate) -> dict:
    return create_grid(payload)


@router.post("/grid/coordinates")
def post_grid_coordinates(payload: GridFromCoordinates) -> dict:
    return create_grid_from_coordinates(payload)


@router.patch("/grid/nodes/{node_id}")
def patch_grid_node(node_id: str, payload: NodeUpdate) -> dict:
    return update_node(node_id, payload)


@router.put("/grid/nodes/{node_id}/name")
def put_grid_node_name(node_id: str, payload: NodeName) -> dict:
    return rename_node(node_id, payload)


@router.delete("/grid")
def delete_grid() -> dict[str, bool]:
    clear_grid()
    return {"ok": True}
