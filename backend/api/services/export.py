"""Exportación de resultados a Excel y de la planta a DXF."""
from __future__ import annotations

import tempfile
from pathlib import Path
from backend.api.errors import api_error, missing_capacity
from backend.api.schemas import ExportCalculation
from backend.domain.state import get_ft_df, state
from backend.api.services.common import display_name
from backend.api.services.group import _serialize_group_results
from backend.api.services.settlement import _settlement_status


def export_project_excel(payload: ExportCalculation) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    workbook.remove(workbook.active)

    def add_sheet(title: str, headers: list[str], rows: list[list]) -> None:
        sheet = workbook.create_sheet(title[:31])
        sheet.append(["FoundationAPP · " + title])
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
        sheet["A1"].font = Font(bold=True, size=13, color="FFFFFFFF")
        sheet["A1"].fill = PatternFill("solid", fgColor="173E61")
        sheet["A1"].alignment = Alignment(vertical="center")
        sheet.append(headers)
        for cell in sheet[2]:
            cell.font = Font(bold=True, color="FFFFFFFF")
            cell.fill = PatternFill("solid", fgColor="2C678F")
            cell.alignment = Alignment(horizontal="center", wrap_text=True)
        for row in rows:
            sheet.append(row)
        sheet.freeze_panes = "A3"
        if rows:
            sheet.auto_filter.ref = sheet.dimensions
        for col_index in range(1, len(headers) + 1):
            values = [str(sheet.cell(row=r, column=col_index).value or "") for r in range(1, sheet.max_row + 1)]
            sheet.column_dimensions[get_column_letter(col_index)].width = min(max(max(map(len, values), default=10) + 2, 12), 34)

    if payload.include_capacity:
        rows = []
        bearing_by_id = {item.node_id: item for item in state.bearing_results}
        for footing in state.sizing_results:
            detailed = bearing_by_id.get(footing.node_id, footing)
            terz = getattr(footing, "_terz", {}) or {}
            mey = getattr(footing, "_meye", {}) or {}
            if not terz:
                terz = getattr(detailed, "_terz", {}) or {}
            if not mey:
                mey = getattr(detailed, "_meye", {}) or {}
            rows.append([
                footing.name, footing.B, footing.L, get_ft_df(footing.node_id), footing.Pu,
                footing.q_act, terz.get("qu"), terz.get("qa"), mey.get("qu"), mey.get("qa"),
                footing.q_adm, footing.ratio, footing.status,
            ])
        add_sheet("Bearing capacity", ["Support", "B (m)", "L (m)", "Df (m)", "Service P (kN)", "q act (kPa)", "qu Terzaghi", "qa Terzaghi", "qu Meyerhof", "qa Meyerhof", "qa used", "Utilization", "Status"], rows)

    if payload.include_elastic:
        rows = []
        for item in state.settlement_results:
            footing, result = item["footing"], item["res"]
            rows.append([footing.name, footing.B, footing.L, result.get("q0"), result.get("Se_sum_mm"), result.get("FR"), result.get("If"), result.get("Se_total_mm"), item.get("status")])
        add_sheet("Elastic settlement", ["Support", "B (m)", "L (m)", "q₀ (kPa)", "ΣΔSe (mm)", "FR", "If", "Se (mm)", "Status"], rows)

    if payload.include_consolidation:
        rows = []
        for item in state.consolidation_results:
            footing, result = item["footing"], item["res"]
            rows.append([footing.name, footing.B, footing.L, result.get("q0"), result.get("z_inf"), result.get("n_layers"), result.get("Sc_total_mm"), item.get("status")])
        add_sheet("Consolidation", ["Support", "B (m)", "L (m)", "q₀ (kPa)", "z inf (m)", "Sublayers", "Sc (mm)", "Status"], rows)

    if payload.include_total:
        elastic_by_id = {item["footing"].node_id: item for item in state.settlement_results}
        consolidation_by_id = {item["footing"].node_id: item for item in state.consolidation_results}
        rows = []
        for footing in state.sizing_results:
            elastic = elastic_by_id.get(footing.node_id)
            consolidation = consolidation_by_id.get(footing.node_id)
            se = elastic.get("Se_mm", 0.0) if elastic else 0.0
            sc = consolidation.get("Sc_mm", 0.0) if consolidation else 0.0
            total = se + sc
            rows.append([footing.name, footing.B, footing.L,
                         se if elastic else None, sc if consolidation else None,
                         total, _settlement_status(total)])
        add_sheet("Total settlement", ["Support", "B (m)", "L (m)", "Se (mm)", "Sc (mm)", "Se + Sc (mm)", "Status"], rows)

    if payload.include_group:
        for title, data in (("Group elastic", _serialize_group_results(state.group_elastic_results, "elastic")), ("Group consolidation", _serialize_group_results(state.group_consolidation_web_results or state.group_results, "consolidation"))):
            rows = [[display_name(item["node_id"]), item["B"], item["L"], item["own_mm"], item["neighbor_mm"], item["total_mm"], item["increase_pct"], item["status"]] for item in (data or {}).get("results", [])]
            add_sheet(title, ["Support", "B (m)", "L (m)", "Own (mm)", "Neighbors (mm)", "Total (mm)", "Increase (%)", "Status"], rows)
        elastic = {item["node_id"]: item for item in (_serialize_group_results(state.group_elastic_results, "elastic") or {}).get("results", [])}
        consolidation = {item["node_id"]: item for item in (_serialize_group_results(state.group_consolidation_web_results or state.group_results, "consolidation") or {}).get("results", [])}
        rows = []
        for node_id in sorted(set(elastic) | set(consolidation)):
            se = elastic.get(node_id)
            sc = consolidation.get(node_id)
            total = (se["total_mm"] if se else 0.0) + (sc["total_mm"] if sc else 0.0)
            source = se or sc
            rows.append([display_name(node_id), source["B"], source["L"],
                         se["total_mm"] if se else None,
                         sc["total_mm"] if sc else None,
                         total, _settlement_status(total)])
        add_sheet("Group total", ["Support", "B (m)", "L (m)", "Group Se (mm)", "Group Sc (mm)", "Group St (mm)", "Status"], rows)

    if payload.include_differential:
        for title, data in (("Differential individual", state.differential_simple), ("Differential group", state.differential_grupo)):
            rows = [[display_name(item["id_i"]), display_name(item["id_j"]), item["dist_m"], item["S_i_mm"], item["S_j_mm"], item["delta_mm"], item["beta"], item["beta_inv"], item["status"]] for item in (data or {}).get("pares", [])]
            add_sheet(title, ["Support i", "Support j", "d (m)", "Sᵢ (mm)", "Sⱼ (mm)", "δ (mm)", "β", "1/β", "Status"], rows)

    if not workbook.sheetnames:
        add_sheet("Project", ["Field", "Value"], [["Project", state.project_name or "Untitled project"]])
    with tempfile.TemporaryDirectory(prefix="foundationapp-xlsx-") as temp_dir:
        path = Path(temp_dir) / "results.xlsx"
        workbook.save(path)
        return path.read_bytes()


def export_project_dxf() -> bytes:
    if not state.sizing_results:
        raise missing_capacity("The DXF plan")
    try:
        import ezdxf
    except ImportError as exc:
        raise api_error(
            503,
            "DXF export is not installed",
            "The Python library ezdxf, which writes DXF files, is missing in this installation.",
            "Close the server and run Iniciar_CimentApp.bat again so it installs the requirements.",
        ) from exc

    from ezdxf.enums import TextEntityAlignment
    document = ezdxf.new(dxfversion="R2010")
    document.header["$INSUNITS"] = 6
    document.header["$MEASUREMENT"] = 1
    for name, color in (("AXES", 8), ("FOOTINGS", 5), ("LABELS", 2)):
        if name not in document.layers:
            document.layers.new(name=name, dxfattribs={"color": color})
    modelspace = document.modelspace()
    if state.grid:
        xs, ys = [0.0], [0.0]
        for spacing in state.grid.dx:
            xs.append(xs[-1] + spacing)
        for spacing in state.grid.dy:
            ys.append(ys[-1] + spacing)
        for x in xs:
            modelspace.add_line((x, min(ys) - 1.0), (x, max(ys) + 1.0), dxfattribs={"layer": "AXES"})
        for y in ys:
            modelspace.add_line((min(xs) - 1.0, y), (max(xs) + 1.0, y), dxfattribs={"layer": "AXES"})
    for footing in state.sizing_results:
        x0, y0 = footing.x - footing.B / 2, footing.y - footing.L / 2
        modelspace.add_lwpolyline([(x0, y0), (x0 + footing.B, y0), (x0 + footing.B, y0 + footing.L), (x0, y0 + footing.L)], close=True, dxfattribs={"layer": "FOOTINGS"})
        text_height = max(min(footing.B, footing.L) * 0.12, 0.12)
        label = modelspace.add_text(footing.name, dxfattribs={"height": text_height, "layer": "LABELS"})
        label.set_placement((footing.x, footing.y), align=TextEntityAlignment.MIDDLE_CENTER)
        dimension = modelspace.add_text(f"{footing.B:.2f} x {footing.L:.2f} m", dxfattribs={"height": text_height * 0.7, "layer": "LABELS"})
        dimension.set_placement((footing.x, y0 - text_height), align=TextEntityAlignment.MIDDLE_CENTER)
    with tempfile.TemporaryDirectory(prefix="foundationapp-dxf-") as temp_dir:
        path = Path(temp_dir) / "FoundationAPP_Plan.dxf"
        document.saveas(path)
        return path.read_bytes()
