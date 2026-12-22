"""Interacción de asentamientos entre zapatas de un grupo."""
from __future__ import annotations

import copy
from backend.api.errors import need_two_footings, no_consolidating_soil
from backend.api.schemas import GroupCalculation
from backend.calculations.geotecnia import group_consolidation_settlements, group_settlements
from backend.domain.models import Footing, SoilProfile
from backend.domain.state import get_ft_df, state
from backend.api.services.settlement import _service_pressure, _settlement_status, _validate_settlement_prerequisites


def _validate_group_prerequisites() -> None:
    _validate_settlement_prerequisites()
    if len(state.sizing_results) < 2:
        raise need_two_footings("The group analysis", len(state.sizing_results))


def _group_input(payload: GroupCalculation) -> tuple[list[Footing], list[float]]:
    state.influence_criterio = payload.criterio
    state.influence_alpha = payload.threshold
    state.influence_nB = payload.nB
    state.consolidation_max_sublayer_h = payload.max_H
    state.elastic_overburden_mode = payload.elastic_overburden_mode
    state.differential_grupo = {}
    profile = SoilProfile(
        state.soil_layers, Nf=state.Nf, Df=state.Df, gamma_water=state.gamma_water
    )
    dfs = [get_ft_df(ft.node_id) for ft in state.sizing_results]
    footings = []
    for original, df in zip(state.sizing_results, dfs):
        footing = copy.copy(original)
        footing.q_act = _service_pressure(original, profile, df)
        footings.append(footing)
    return footings, dfs


def _serialize_group_results(results: list[dict], mode: str) -> dict | None:
    if not results:
        return None
    footings_by_id = {ft.node_id: ft for ft in state.sizing_results}
    items = []
    for result in results:
        nested_footing = result.get("footing")
        node_id = result.get("node_id")
        if node_id is None and nested_footing is not None:
            node_id = (
                nested_footing.get("node_id")
                if isinstance(nested_footing, dict)
                else getattr(nested_footing, "node_id", None)
            )
        footing = footings_by_id.get(node_id)
        if footing is None:
            continue
        source = result.get("consol", {}) if mode == "consolidation" else result.get("asen", {})
        if not source:
            source = result
        if mode == "elastic":
            own = source.get("Se_propio_mm", 0.0)
            neighbor = source.get("Se_vecinos_mm", 0.0)
            total = source.get("Se_grupo_mm", own + neighbor)
            z_inf = source.get("z_inf", 0.0)
            contributors = source.get("contribuciones", [])
        else:
            total = source.get("Sc_grupo_mm", source.get("Sc_grupo", result.get("Sc_grupo_mm", 0.0)))
            own = source.get("Sc_propio_mm", total)
            neighbor = source.get("Sc_vecinos_mm", max(total - own, 0.0))
            z_inf = source.get("z_inf", 0.0)
            contributors = source.get("contribuciones", [])
        items.append({
            "node_id": footing.node_id,
            "name": footing.name,
            "B": footing.B,
            "L": footing.L,
            "Df": get_ft_df(footing.node_id),
            "own_mm": own,
            "neighbor_mm": neighbor,
            "total_mm": total,
            "z_inf": z_inf,
            "increase_pct": source.get("incremento_pct", result.get("incremento_pct", 0.0)),
            "contributors": contributors,
            "status": _settlement_status(total),
        })
    if not items:
        return None
    return {
        "results": items,
        "summary": {
            "count": len(items),
            "ok": sum(item["status"] == "ok" for item in items),
            "warn": sum(item["status"] == "warn" for item in items),
            "fail": sum(item["status"] == "fail" for item in items),
            "max_mm": max(item["total_mm"] for item in items),
        },
    }


def calculate_group_elastic(payload: GroupCalculation) -> dict:
    _validate_group_prerequisites()
    footings, dfs = _group_input(payload)
    results = group_settlements(
        footings,
        state.soil_layers,
        state.Df,
        state.Nf,
        location=payload.location,
        threshold=payload.threshold,
        criterio=payload.criterio,
        if_method="fox",
        Df_list=dfs,
        net_overburden=(state.q_mode != "bruto"),
        nB=payload.nB,
        overburden_mode=state.elastic_overburden_mode,
    )
    state.group_elastic_results = results
    return _serialize_group_results(results, "elastic") or {"results": [], "summary": {}}


def calculate_group_consolidation(payload: GroupCalculation) -> dict:
    _validate_group_prerequisites()
    min_df = min(get_ft_df(ft.node_id) for ft in state.sizing_results)
    consolidable = any(
        layer.Cc > 1e-6
        and layer.soil_type in {"Arcilla", "Limo"}
        and layer.z_bot > min_df
        for layer in state.soil_layers
    )
    if not consolidable:
        raise no_consolidating_soil(min_df)
    footings, dfs = _group_input(payload)
    results = group_consolidation_settlements(
        footings,
        state.soil_layers,
        state.Df,
        state.Nf,
        threshold=payload.threshold,
        criterio=payload.criterio,
        Df_list=dfs,
        max_H=payload.max_H,
        gamma_water=state.gamma_water,
        net_overburden=(state.q_mode != "bruto"),
        nB=payload.nB,
    )
    state.group_consolidation_web_results = results
    # Mantener group_results reservado para el formato histórico de escritorio.
    state.group_results = []
    state.differential_grupo = {}
    return _serialize_group_results(results, "consolidation") or {"results": [], "summary": {}}
