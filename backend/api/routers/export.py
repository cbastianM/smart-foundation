"""Exportación de resultados a Excel y de la planta a DXF."""
from fastapi import APIRouter, Response

from backend.api.schemas import ExportCalculation
from backend.api.services.export import export_project_dxf, export_project_excel
from backend.api.services.revit import export_revit_json

router = APIRouter(prefix="/export")


@router.post("/xlsx")
def post_export_xlsx(payload: ExportCalculation) -> Response:
    return Response(
        content=export_project_excel(payload),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="FoundationAPP_Results.xlsx"'},
    )


@router.post("/dxf")
def post_export_dxf() -> Response:
    return Response(
        content=export_project_dxf(),
        media_type="application/dxf",
        headers={"Content-Disposition": 'attachment; filename="FoundationAPP_Plan.dxf"'},
    )


@router.post("/revit")
def post_export_revit() -> Response:
    return Response(
        content=export_revit_json(),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="FoundationAPP_Revit.json"'},
    )
