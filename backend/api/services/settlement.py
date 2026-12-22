"""Asentamiento elástico y por consolidación de zapatas individuales."""
from __future__ import annotations

from backend.api.errors import missing_capacity, missing_soil, no_consolidating_soil
from backend.api.schemas import SettlementCalculation
from backend.calculations.geotecnia import (
    consolidation_settlement_layers,
    elastic_settlement_layers,
    gamma_promedio_relleno,
    q_overburden_by_mode,
    _sigma_v0_eff,
)
from backend.domain.models import Footing, SoilProfile
from backend.domain.state import SE_OK, SE_WARN, get_ft_df, state
from backend.api.services.common import _clear_differential_results


def _service_pressure(footing: Footing, profile: SoilProfile, df: float) -> float:
    hz = getattr(state, "hz", 0.50)
    # In the web workspace, the legacy field Pu stores the user-entered,
    # unfactored service load P. The desktop application has a separate legacy
    # load-factor setting; applying it here would reduce a service load twice.
    p_service = footing.Pu
    if state.q_mode == "calc":
        gamma_fill = gamma_promedio_relleno(profile, hz, df)
        q_applied = (
            p_service / (footing.B * footing.L)
            + 24.0 * hz
            + gamma_fill * max(0.0, df - hz)
        )
    else:
        q_applied = p_service / (footing.B * footing.L)
    return max(q_applied, 1.0)


def _settlement_load(
    footing: Footing, profile: SoilProfile, consolidation: bool = False
) -> tuple[float, float]:
    """Carga de servicio y q0 con las convenciones usadas por el escritorio."""
    df = get_ft_df(footing.node_id)
    q_applied = _service_pressure(footing, profile, df)
    if state.q_mode == "bruto":
        q0 = q_applied
    else:
        q_overburden = (
            _sigma_v0_eff(state.soil_layers, df, state.Nf, state.gamma_water)
            if consolidation
            else q_overburden_by_mode(
                profile, df, getattr(state, "elastic_overburden_mode", "efectivo")
            )
        )
        q0 = max(q_applied - q_overburden, 1.0)
    return df, q0


def _settlement_status(value: float) -> str:
    warn = getattr(state, "se_warn", SE_WARN)
    return "ok" if value <= SE_OK else ("warn" if value <= warn else "fail")


def _settlement_summary(item: dict, result_key: str) -> dict:
    footing = item["footing"]
    result = item["res"]
    value = item[result_key]
    layer_keys = (
        ("name", "soil_type", "z_top", "z_bot", "H_i", "Es", "mu_s", "Se_mm_capa", "Se_mm", "Se_acum_mm")
        if result_key == "Se_mm"
        else ("name", "soil_type", "z_top", "z_bot", "H_layer", "e0", "Cc", "Cs", "OCR", "sv0", "sigma_c", "ds_prom", "caso", "Sc_mm", "Sc_acum_mm")
    )
    layers = [
        {key: layer[key] for key in layer_keys if key in layer}
        for layer in result["layers"]
    ]
    return {
        "node_id": footing.node_id,
        "name": footing.name,
        "B": footing.B,
        "L": footing.L,
        "Df": get_ft_df(footing.node_id),
        "Pu": footing.Pu,
        "q0": result["q0"],
        "settlement_mm": value,
        "z_inf": result["z_inf"],
        "n_layers": result["n_layers"],
        "status": item["status"],
        "layers": layers,
        "details": {
            key: result[key]
            for key in ("Se_sum_mm", "FR", "If", "criterio", "threshold", "nB", "max_H")
            if key in result
        },
    }


def _serialize_cached_settlement(items: list[dict], result_key: str) -> dict | None:
    if not items:
        return None
    results = [_settlement_summary(item, result_key) for item in items]
    return {
        "results": results,
        "summary": {
            "count": len(results),
            "ok": sum(item["status"] == "ok" for item in results),
            "warn": sum(item["status"] == "warn" for item in results),
            "fail": sum(item["status"] == "fail" for item in results),
        },
    }


def _validate_settlement_prerequisites() -> None:
    if not state.sizing_results:
        raise missing_capacity("The settlement analysis")
    if not state.soil_layers:
        raise missing_soil()


def calculate_elastic_settlement(payload: SettlementCalculation) -> dict:
    _validate_settlement_prerequisites()
    state.influence_criterio = payload.criterio
    state.influence_alpha = payload.threshold
    state.influence_nB = payload.nB
    state.elastic_overburden_mode = payload.elastic_overburden_mode
    profile = SoilProfile(
        state.soil_layers, Nf=state.Nf, Df=state.Df, gamma_water=state.gamma_water
    )
    results = []
    for footing in state.sizing_results:
        df, q0 = _settlement_load(footing, profile)
        result = elastic_settlement_layers(
            B=footing.B,
            L=footing.L,
            Df=df,
            q0=q0,
            layers=state.soil_layers,
            location=payload.location,
            if_method="fox",
            threshold=payload.threshold,
            criterio=payload.criterio,
            Nf=state.Nf,
            nB=payload.nB,
        )
        value = result["Se_total_mm"]
        results.append({
            "footing": footing,
            "Se_mm": value,
            "res": result,
            "status": _settlement_status(value),
        })
    state.settlement_results = results
    state.group_results = []
    state.group_consolidation_web_results = []
    state.group_distribution_results = []
    state.group_elastic_results = []
    state.group_total_results = []
    _clear_differential_results()
    return {
        "results": [_settlement_summary(item, "Se_mm") for item in results],
        "summary": {
            "count": len(results),
            "ok": sum(item["status"] == "ok" for item in results),
            "warn": sum(item["status"] == "warn" for item in results),
            "fail": sum(item["status"] == "fail" for item in results),
        },
        "location": payload.location,
    }


def calculate_consolidation(payload: SettlementCalculation) -> dict:
    _validate_settlement_prerequisites()
    min_df = min(get_ft_df(ft.node_id) for ft in state.sizing_results)
    consolidable = [
        layer for layer in state.soil_layers
        if layer.Cc > 1e-6
        and layer.soil_type in {"Arcilla", "Limo"}
        and layer.z_bot > min_df
    ]
    if not consolidable:
        raise no_consolidating_soil(min_df)
    state.influence_criterio = payload.criterio
    state.influence_alpha = payload.threshold
    state.influence_nB = payload.nB
    state.consolidation_max_sublayer_h = payload.max_H
    state.elastic_overburden_mode = payload.elastic_overburden_mode
    profile = SoilProfile(
        state.soil_layers, Nf=state.Nf, Df=state.Df, gamma_water=state.gamma_water
    )
    results = []
    for footing in state.sizing_results:
        df, q0 = _settlement_load(footing, profile, consolidation=True)
        result = consolidation_settlement_layers(
            B=footing.B,
            L=footing.L,
            Df=df,
            q0=q0,
            layers=state.soil_layers,
            Nf=state.Nf,
            threshold=payload.threshold,
            criterio=payload.criterio,
            nB=payload.nB,
            max_H=payload.max_H,
            gamma_water=state.gamma_water,
        )
        value = result["Sc_total_mm"]
        results.append({
            "footing": footing,
            "Sc_mm": value,
            "res": result,
            "status": _settlement_status(value),
            "q_act": footing.q_act,
            "q_sob": _sigma_v0_eff(state.soil_layers, df, state.Nf, state.gamma_water),
        })
    state.consolidation_results = results
    state.group_results = []
    state.group_consolidation_web_results = []
    state.group_distribution_results = []
    state.group_elastic_results = []
    state.group_total_results = []
    _clear_differential_results()
    return {
        "results": [_settlement_summary(item, "Sc_mm") for item in results],
        "summary": {
            "count": len(results),
            "ok": sum(item["status"] == "ok" for item in results),
            "warn": sum(item["status"] == "warn" for item in results),
            "fail": sum(item["status"] == "fail" for item in results),
        },
        "max_H": payload.max_H,
    }
