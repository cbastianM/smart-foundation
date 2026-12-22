"""Archivos de proyecto `.ciment`: crear, descargar y cargar."""
from fastapi import APIRouter, Response

from backend.api.schemas import ProjectLoad
from backend.api.services.workspace import create_new_project, download_project, load_project_data

router = APIRouter()


@router.post("/project/new")
def post_new_project() -> dict:
    return create_new_project()


@router.get("/project/download")
def get_project_file() -> Response:
    return Response(
        content=download_project(),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="FoundationAPP.ciment"'},
    )


@router.put("/project/load")
def put_project_file(payload: ProjectLoad) -> dict:
    return load_project_data(payload)
