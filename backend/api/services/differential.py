"""Asentamiento diferencial según límites NSR-10."""
from __future__ import annotations

from backend.api.errors import api_error, need_two_footings
from backend.api.schemas import DifferentialCalculation
from backend.calculations.geotecnia import differential_settlements, NSR10_LIMITS
from backend.domain.state import state


def calculate_differential(payload: DifferentialCalculation) -> dict:
    if len(state.sizing_results) < 2:
        raise need_two_footings("The differential settlement", len(state.sizing_results))
    beta_adm = (
        1.0 / payload.inverse
        if payload.preset == "custom"
        else NSR10_LIMITS[payload.preset][2]
    )
    if payload.mode == "simple":
        if not state.settlement_results or not state.consolidation_results:
            missing = [
                name for name, results in (("Elastic", state.settlement_results), ("Consolidation", state.consolidation_results))
                if not results
            ]
            raise api_error(
                409,
                "Individual settlements are missing",
                "The individual differential adds the elastic and consolidation settlements of each footing. "
                f"Not calculated yet: {' and '.join(missing)}.",
                f"Open Settlement, select {' and then '.join(missing)}, press Calculate settlement, and come back. "
                "Without clay or silt layers consolidation cannot be calculated, so this differential is not available.",
            )
        se_map = {
            item["footing"].node_id: item["res"]["Se_total_mm"]
            for item in state.settlement_results
        }
        sc_map = {
            item["footing"].node_id: item["res"]["Sc_total_mm"]
            for item in state.consolidation_results
        }
        total_by_node = {
            ft.node_id: se_map[ft.node_id] + sc_map[ft.node_id]
            for ft in state.sizing_results
            if ft.node_id in se_map and ft.node_id in sc_map
        }
        if len(total_by_node) != len(state.sizing_results):
            without = [ft.name for ft in state.sizing_results if ft.node_id not in total_by_node]
            raise api_error(
                409,
                "Some footings have no settlement",
                f"No elastic or consolidation result for: {', '.join(without)}. The footings changed after the settlements were calculated.",
                "Calculate Settlement → Elastic and → Consolidation again, then the differential.",
            )
        source = "simple (Se + Sc individual)"
    else:
        group_results = state.group_consolidation_web_results or state.group_results
        if not group_results:
            raise api_error(
                409,
                "Group consolidation is missing",
                "The group differential uses the consolidation settlement of the footing group, which has not been calculated.",
                "Open Group, select Consolidation and press Calculate group (it needs a clay or silt layer), then come back.",
            )
        group_map = {}
        for item in group_results:
            node = item.get("node_id")
            if node is None:
                footing = item.get("footing")
                node = footing.get("node_id") if isinstance(footing, dict) else getattr(footing, "node_id", None)
            consolidation = item.get("consol", {})
            settlement = item.get("Sc_grupo_mm")
            if settlement is None:
                settlement = consolidation.get("Sc_grupo_mm")
            if node is not None and settlement is not None:
                group_map[node] = settlement
        total_by_node = {ft.node_id: group_map[ft.node_id] for ft in state.sizing_results if ft.node_id in group_map}
        if len(total_by_node) != len(state.sizing_results):
            without = [ft.name for ft in state.sizing_results if ft.node_id not in total_by_node]
            raise api_error(
                409,
                "Some footings have no group result",
                f"No group consolidation result for: {', '.join(without)}. The footings changed after it was calculated.",
                "Open Group → Consolidation, calculate again, then the differential.",
            )
        source = "group (Sc with Boussinesq superposition)"

    settlements = [total_by_node[ft.node_id] for ft in state.sizing_results]
    result = differential_settlements(
        footings=state.sizing_results,
        S_totales=settlements,
        beta_adm=beta_adm,
        fuente=source,
    )
    result["footings"] = [
        {"node_id": ft.node_id, "x": ft.x, "y": ft.y, "B": ft.B, "L": ft.L,
         "settlement_mm": total_by_node[ft.node_id]}
        for ft in state.sizing_results
    ]
    result["mode"] = payload.mode
    if payload.mode == "simple":
        state.differential_simple = result
    else:
        state.differential_grupo = result
    return result
