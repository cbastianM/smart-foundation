"""Estado del espacio de trabajo: serialización, proyecto y modelo de suelo."""
from __future__ import annotations

import copy
import json
import tempfile
from dataclasses import fields
from pathlib import Path
from backend.api.errors import api_error, check_positions
from backend.api.schemas import GridFromCoordinates, ProjectLoad, SoilProfileUpdate, WorkspaceModelUpdate
from backend.domain.models import SoilLayer
from backend.domain.state import AppState, state
from backend.api.services.common import (
    _clear_differential_results,
    _clear_grid_dependent_results,
    serialize_capacity,
    serialize_grid,
)
from backend.api.services.grid import create_grid_from_coordinates
from backend.api.services.group import _serialize_group_results
from backend.api.services.settlement import _serialize_cached_settlement


def workspace_payload() -> dict:
    grid = serialize_grid(state.grid)
    layers = [layer.to_dict() for layer in state.soil_layers]
    capacity = serialize_capacity(state.sizing_results)
    return {
        "project": {
            "name": getattr(state, "project_name", "") or "Untitled project",
            "user": getattr(state, "user_name", "") or "",
        },
        "load_convention": {
            "input_symbol": "P",
            "legacy_storage_key": "Pu",
            "meaning": "unfactored service column load",
            "unit": "kN",
        },
        "grid": grid,
        "soil": {
            "layers": layers,
            "Nf": state.Nf,
            "Df": state.Df,
            "gamma_water": state.gamma_water,
            "q_mode": state.q_mode,
        },
        "capacity": capacity,
        "capacity_settings": {
            "found_type": state.found_type,
            "LB_ratio": state.LB_ratio,
            "FS": state.FS,
            "hz": state.hz,
            "bearing_method": state.bearing_method,
            "analysis_mode": state.analysis_mode,
        },
        "settlements": {
            "elastic": _serialize_cached_settlement(state.settlement_results, "Se_mm"),
            "consolidation": _serialize_cached_settlement(
                state.consolidation_results, "Sc_mm"
            ),
        },
        "settlement_settings": {
            "criterio": state.influence_criterio,
            "threshold": state.influence_alpha,
            "nB": state.influence_nB,
            "max_H": state.consolidation_max_sublayer_h,
            "elastic_overburden_mode": state.elastic_overburden_mode,
        },
        "group_analysis": {
            "elastic": _serialize_group_results(state.group_elastic_results, "elastic"),
            "consolidation": _serialize_group_results(
                state.group_consolidation_web_results or state.group_results,
                "consolidation",
            ),
        },
        "differential": {
            "simple": state.differential_simple or None,
            "grupo": state.differential_grupo or None,
        },
        "summary": {
            "nodes": len(grid["nodes"]) if grid else 0,
            "loaded_nodes": sum(
                1 for node in grid["nodes"] if node["active"] and not node["disabled"]
            ) if grid else 0,
            "soil_layers": len(layers),
        },
    }


def create_new_project() -> dict:
    """Reinicia el singleton completo con los valores predeterminados del proyecto."""
    defaults = AppState()
    for item in fields(AppState):
        setattr(state, item.name, copy.deepcopy(getattr(defaults, item.name)))
    return workspace_payload()


def update_workspace_model(payload: WorkspaceModelUpdate) -> dict:
    points = payload.points
    if payload.mode == "single" and points and len(points) != 1:
        raise api_error(
            422,
            "Single footing mode accepts one support",
            f"{len(points)} supports were received in single footing mode.",
            "Keep only one support, or use group mode.",
        )
    check_positions(points)
    update_soil_profile(payload.soil)
    if points:
        create_grid_from_coordinates(GridFromCoordinates(points=points, mode=payload.mode))
    else:
        state.grid = None
        _clear_grid_dependent_results()
    return workspace_payload()


def update_soil_profile(payload: SoilProfileUpdate) -> dict:
    if not payload.layers:
        raise api_error(
            422,
            "The soil profile is empty",
            "At least one soil layer is needed to calculate.",
            "Open Soil layers and press + Soil layer.",
        )
    ordered = sorted(payload.layers, key=lambda layer: layer.z_top)
    previous_bottom = -1.0
    previous_name = ""
    converted = []

    for index, layer in enumerate(ordered, start=1):
        if layer.z_bot <= layer.z_top:
            raise api_error(
                422,
                f"Layer {layer.name} has no thickness",
                f"Its bottom ({layer.z_bot:.2f} m) must be deeper than its top ({layer.z_top:.2f} m). "
                "Depths are measured downwards from the ground surface.",
                f"In Soil layers, enter a Bot value greater than {layer.z_top:.2f} m for layer {layer.name}.",
            )
        if layer.z_top < previous_bottom - 1e-9:
            raise api_error(
                422,
                f"Layers {previous_name} and {layer.name} overlap",
                f"Layer {layer.name} starts at {layer.z_top:.2f} m, but layer {previous_name} reaches {previous_bottom:.2f} m.",
                f"In Soil layers, set the Top of layer {layer.name} to {previous_bottom:.2f} m "
                f"(or reduce the Bot of layer {previous_name}).",
            )
        previous_bottom = layer.z_bot
        previous_name = layer.name
        data = (
            layer.model_dump()
            if hasattr(layer, "model_dump")
            else layer.dict()
        )
        if not data["name"].strip():
            data["name"] = f"Layer {index}"
        converted.append(SoilLayer(**data))

    state.soil_layers = converted
    state.Nf = payload.Nf
    state.Df = payload.Df
    state.gamma_water = payload.gamma_water
    state.q_mode = payload.q_mode
    state.sizing_results = []
    state.sizing_detail = []
    state.bearing_results = []
    state.bulb_results = None
    state.settlement_results = []
    state.consolidation_results = []
    state.group_results = []
    state.group_consolidation_web_results = []
    state.group_distribution_results = []
    state.group_elastic_results = []
    state.group_total_results = []
    _clear_differential_results()
    return workspace_payload()["soil"]


def download_project() -> bytes:
    from backend.persistence.proyecto import save_project

    with tempfile.TemporaryDirectory(prefix="foundationapp-project-") as temp_dir:
        path = Path(temp_dir) / "FoundationAPP.ciment"
        save_project(state, str(path))
        return path.read_bytes()


def load_project_data(payload: ProjectLoad) -> dict:
    from backend.persistence.proyecto import apply_to_state, load_project

    try:
        with tempfile.TemporaryDirectory(prefix="cimentapp-project-") as temp_dir:
            path = Path(temp_dir) / "uploaded.ciment"
            path.write_text(json.dumps(payload.data, ensure_ascii=False), encoding="utf-8")
            loaded = load_project(str(path))
            apply_to_state(loaded, state)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise api_error(
            422,
            "The project file could not be opened",
            "Its content is not a valid .ciment project: it is incomplete, was edited by hand, "
            "or was saved with an incompatible version of the app.",
            "Choose a .ciment file saved with this app. If it was edited by hand or is incomplete, use an earlier copy.",
        ) from exc
    return workspace_payload()
