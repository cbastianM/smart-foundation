"""Rutas HTTP de la API web, agrupadas por módulo funcional."""
from fastapi import APIRouter

from backend.api.routers import (
    bulbs,
    capacity,
    differential,
    export,
    grid,
    group,
    project,
    settlement,
    system,
    workspace,
)

api_router = APIRouter(prefix="/api")
for module in (system, workspace, project, grid, capacity, bulbs, settlement, group, differential, export):
    api_router.include_router(module.router)
