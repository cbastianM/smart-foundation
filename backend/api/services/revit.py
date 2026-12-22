"""Datos para el plugin de Revit: familias, tipos, instancias, geotecnia y auditoría en un JSON.

Revit organiza los elementos en familias (una plantilla de cimentación), tipos (dimensiones
de la familia, como ancho, largo y espesor) e instancias (cada zapata colocada en planta, con
su nivel y sus parámetros de instancia). El plugin crea los tipos a partir de `families` y
coloca cada elemento de `instances` según su `placement`.

Unidades: m, kN, kPa, mm. Ver docs/revit-export.md para el esquema completo.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone

from backend.api.errors import missing_capacity, missing_soil
from backend.api.services.common import display_name
from backend.api.services.group import _serialize_group_results
from backend.api.services.settlement import _settlement_status
from backend.calculations.geotecnia import gamma_promedio_relleno
from backend.domain.models import SoilProfile, _axis_letter
from backend.domain.state import get_ft_df, get_limits, state

SCHEMA_NAME = "foundationapp.revit"
SCHEMA_VERSION = "2.0"

FAMILY_KEY = "isolated_footing"
FAMILY_CATEGORY = "Structural Foundations"
FAMILY_HINT = "Isolated Foundation (rectangular)"
GROUND_LEVEL = "Ground"

# Peso del hormigón con que el cálculo de capacidad suma el peso propio de la zapata
# (backend/api/services/capacity.py: 24.0 * área * hz).
CONCRETE_UNIT_WEIGHT = 24.0

# Campos de state que definen los datos de entrada; su huella (hash) permite a Revit
# detectar si el modelo cambió desde la última exportación.
INPUT_FIELDS = (
    "Nf", "Df", "gamma_water", "q_mode", "found_type", "hz", "FS", "bearing_method",
    "analysis_mode", "bearing_undrained_q_mode",
    "influence_criterio", "influence_alpha", "influence_nB", "influence_m",
    "elastic_overburden_mode", "consolidation_max_sublayer_h", "group_nB_mode",
    "bedrock_on", "bedrock_depth", "se_warn", "sd_warn",
)


def _r(value, digits: int = 3):
    return None if value is None else round(float(value), digits)


def _input_fingerprint() -> str:
    nodes = state.grid.get_nodes() if state.grid else []
    data = {
        "nodes": [{"id": n.id, "x": n.x, "y": n.y, "Pu": n.Pu, "disabled": n.disabled} for n in nodes],
        "soil": [layer.to_dict() for layer in state.soil_layers],
        "settings": {name: getattr(state, name) for name in INPUT_FIELDS},
        "overrides": state.bc4_overrides,
        "footing_groups": state.footing_groups,
    }
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), default=float)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _layer_entry(index: int, layer) -> dict:
    phi_used, c_used = layer.get_params(state.analysis_mode)
    has_total = layer.phi_u is not None and layer.cu is not None
    return {
        "index": index,
        "name": layer.name,
        "soil_type": layer.soil_type,
        "uscs_code": layer.uscs_code or None,
        "z_top_m": _r(layer.z_top),
        "z_bot_m": _r(layer.z_bot),
        "thickness_m": _r(layer.thickness),
        "gamma_kN_m3": _r(layer.gamma),
        "gamma_sat_kN_m3": _r(layer.gamma_sat),
        "effective": {"phi_deg": _r(layer.phi, 2), "c_kPa": _r(layer.c, 2)},
        "total": {"phi_u_deg": _r(layer.phi_u, 2), "cu_kPa": _r(layer.cu, 2)} if has_total else None,
        "used_in_analysis": {"mode": state.analysis_mode, "phi_deg": _r(phi_used, 2), "c_kPa": _r(c_used, 2)},
        "elastic": {"E_kPa": _r(layer.E, 1), "nu": _r(layer.nu)},
        "consolidation": {
            "Cc": _r(layer.Cc),
            "Cs": _r(layer.Cs),
            "e0": _r(layer.e0),
            "OCR": _r(layer.OCR_val),
            "cv_m2_per_year": _r(layer.cv),
            "is_consolidable": layer.is_consolidable,
            "note": layer.consolidation_note or None,
        },
    }


def _base_layer_summary(index: int, layer) -> dict:
    """Capa donde apoya la zapata. El detalle completo está en soil.layers[index]."""
    phi_used, c_used = layer.get_params(state.analysis_mode)
    return {
        "layer_index": index,
        "name": layer.name,
        "soil_type": layer.soil_type,
        "gamma_kN_m3": _r(layer.gamma),
        "phi_used_deg": _r(phi_used, 2),
        "c_used_kPa": _r(c_used, 2),
    }


def _settlement_block(elastic: dict | None, consolidation: dict | None, group: dict | None) -> dict | None:
    if elastic is None and consolidation is None and group is None:
        return None
    elastic_mm = _r(elastic["Se_mm"], 2) if elastic else None
    consolidation_mm = _r(consolidation["Sc_mm"], 2) if consolidation else None
    parts = [value for value in (elastic_mm, consolidation_mm) if value is not None]
    total = round(sum(parts), 2) if parts else None
    z_inf_source = elastic or consolidation
    return {
        "elastic_mm": elastic_mm,
        "elastic_status": elastic.get("status") if elastic else None,
        "consolidation_mm": consolidation_mm,
        "consolidation_status": consolidation.get("status") if consolidation else None,
        "total_mm": total,
        "total_status": _settlement_status(total) if total is not None else None,
        "z_inf_m": _r(z_inf_source["res"].get("z_inf")) if z_inf_source else None,
        "group": group,
    }


def _group_block(elastic: dict | None, consolidation: dict | None) -> dict | None:
    if elastic is None and consolidation is None:
        return None
    e_total = _r(elastic["total_mm"], 2) if elastic else None
    c_total = _r(consolidation["total_mm"], 2) if consolidation else None
    parts = [value for value in (e_total, c_total) if value is not None]
    return {
        "elastic_total_mm": e_total,
        "consolidation_total_mm": c_total,
        "total_mm": round(sum(parts), 2) if parts else None,
        "elastic_status": elastic.get("status") if elastic else None,
        "consolidation_status": consolidation.get("status") if consolidation else None,
    }


def _footing_entry(footing, profile: SoilProfile, ctx: dict, type_name: str) -> dict:
    node_id = footing.node_id
    members = node_id.split("+")
    is_combined = len(members) > 1
    B, L, Pu = footing.B, footing.L, footing.Pu
    hz = state.hz
    Df = get_ft_df(node_id)
    area = B * L
    override = state.bc4_overrides.get(node_id, {})

    # Carga total con la que se calculó q_act (misma fórmula que el cálculo de capacidad).
    if state.q_mode == "bruto":
        self_weight = None
        soil_over_footing = None
        total_load = Pu
    else:
        self_weight = CONCRETE_UNIT_WEIGHT * area * hz
        gamma_fill = gamma_promedio_relleno(profile, hz, Df)
        soil_over_footing = max(0.0, gamma_fill * area * (Df - hz))
        total_load = Pu + self_weight + soil_over_footing

    layer = profile.get_layer_at(Df)
    sigma_v = profile.sigma_v(Df)
    sigma_v_eff = profile.sigma_v_eff(Df)

    detailed = ctx["bearing_by_id"].get(node_id, footing)
    terzaghi = getattr(footing, "_terz", None) or getattr(detailed, "_terz", None)
    meyerhof = getattr(footing, "_meye", None) or getattr(detailed, "_meye", None)

    elastic = ctx["elastic"].get(node_id)
    consolidation = ctx["consolidation"].get(node_id)
    group = _group_block(ctx["group_elastic"].get(node_id), ctx["group_consolidation"].get(node_id))
    settlement = _settlement_block(elastic, consolidation, group)

    issues = []
    node = ctx["nodes"].get(node_id)
    if node is not None and not is_combined and abs(node.Pu - Pu) > 1e-6:
        issues.append(("warning", "load_changed", "The load on this support changed after the bearing capacity calculation. Calculate again."))
    if Df - hz < -1e-9:
        issues.append(("warning", "top_above_ground", "The footing top is above ground (Df is smaller than the footing thickness)."))
    if layer is None:
        issues.append(("error", "no_layer_at_base", "No soil layer covers the footing base depth."))
    if footing.status == "fail":
        issues.append(("error", "bearing_fail", f"Bearing utilization {footing.ratio:.2f} exceeds 1.00."))
    elif footing.status == "warn":
        issues.append(("warning", "bearing_warn", f"Bearing utilization {footing.ratio:.2f} is above 0.85."))
    if settlement and settlement["total_status"] == "fail":
        issues.append(("warning", "settlement_above_warn_limit", f"Total settlement {settlement['total_mm']} mm is above the SE_WARN limit."))
    elif settlement and settlement["total_status"] == "warn":
        issues.append(("info", "settlement_above_ok_limit", f"Total settlement {settlement['total_mm']} mm is above the SE_OK limit (25 mm)."))

    return {
        "id": node_id,
        "name": display_name(node_id),
        "family": FAMILY_KEY,
        "type": type_name,
        "is_combined": is_combined,
        "support_ids": members,
        "placement": {
            "x_m": _r(footing.x),
            "y_m": _r(footing.y),
            "rotation_deg": 0.0,
            "level": GROUND_LEVEL,
            "offset_m": _r(-Df),
            "base_elevation_m": _r(-Df),
            "top_elevation_m": _r(-(Df - hz)),
        },
        "instance_parameters": {
            "Df_m": _r(Df),
            "Df_source": "manual" if override.get("df_manual", False) else "global",
            "P_service_kN": _r(Pu, 2),
            "self_weight_kN": _r(self_weight, 2),
            "soil_over_footing_kN": _r(soil_over_footing, 2),
            "total_load_kN": _r(total_load, 2),
        },
        "analysis": {
            "bearing": {
                "method": state.bearing_method,
                "analysis_mode": state.analysis_mode,
                "FS": _r(state.FS, 2),
                "qa_kPa": _r(footing.q_adm, 2),
                "q_applied_kPa": _r(footing.q_act, 2),
                "utilization": _r(footing.ratio, 4),
                "status": footing.status,
                "terzaghi": terzaghi or None,
                "meyerhof": meyerhof or None,
            },
            "settlement": settlement,
        },
        "geotechnical": {
            "soil_at_base": _base_layer_summary(profile.layers.index(layer), layer) if layer is not None else None,
            "stress_at_base": {
                "sigma_v_total_kPa": _r(sigma_v, 2),
                "sigma_v_effective_kPa": _r(sigma_v_eff, 2),
            },
        },
        "audit": {
            "issues": [{"severity": s, "code": c, "message": m} for s, c, m in issues],
            "status": "errors" if any(s == "error" for s, _, _ in issues)
            else "warnings" if any(s == "warning" for s, _, _ in issues) else "ok",
        },
    }


def _type_names(type_infos: list[tuple]) -> list[str]:
    """Nombre de tipo para cada zapata. Usa la etiqueta (ZT-1) o las dimensiones; si una
    misma etiqueta corresponde a dimensiones distintas, añade las dimensiones al nombre."""
    def dims(B, L, t):
        return f"{B * 1000:.0f}x{L * 1000:.0f}x{t * 1000:.0f} mm"

    base = {info: (info[0] or dims(info[1], info[2], info[3])) for info in type_infos}
    counts = Counter(base.values())
    names = {
        info: base[info] if counts[base[info]] == 1 else f"{base[info]} ({dims(info[1], info[2], info[3])})"
        for info in base
    }
    return [names[info] for info in type_infos]


def _families(instances: list[dict], type_infos: list[tuple], names: list[str]) -> list[dict]:
    types: dict[str, dict] = {}
    for instance, info, name in zip(instances, type_infos, names):
        if name not in types:
            label, B, L, t = info
            types[name] = {
                "name": name,
                "type_label": label,
                "parameters": {
                    "width_B_m": B,
                    "length_L_m": L,
                    "thickness_m": t,
                    "shape": "square" if abs(B - L) < 1e-6 else "rectangular",
                },
                "instance_ids": [],
            }
        types[name]["instance_ids"].append(instance["id"])
    return [{
        "key": FAMILY_KEY,
        "revit_category": FAMILY_CATEGORY,
        "family_name_hint": FAMILY_HINT,
        "types": list(types.values()),
    }]


def _supports_block(nodes: list, covered: set[str]) -> list[dict]:
    result = []
    for node in nodes:
        if node.disabled:
            status = "disabled"
        elif node.id in covered:
            status = "footing"
        elif node.Pu > 0:
            status = "no_footing"
        else:
            status = "no_load"
        result.append({
            "id": node.id,
            "name": display_name(node.id),
            "x_m": _r(node.x),
            "y_m": _r(node.y),
            "Pu_kN": _r(node.Pu, 2),
            "status": status,
        })
    return result


def _grid_block() -> dict | None:
    grid = state.grid
    if grid is None:
        return None
    xs = [getattr(grid, "origin_x", 0.0)]
    for spacing in grid.dx:
        xs.append(xs[-1] + spacing)
    ys = [getattr(grid, "origin_y", 0.0)]
    for spacing in grid.dy:
        ys.append(ys[-1] + spacing)
    return {
        "x_axes": [{"label": str(i + 1), "position_m": _r(x)} for i, x in enumerate(xs)],
        "y_axes": [{"label": _axis_letter(j), "position_m": _r(y)} for j, y in enumerate(ys)],
    }


def _issues_summary(instances: list[dict], extra: list[tuple[str, str, str]]) -> dict:
    issues = [
        {**issue, "instance": instance["name"]}
        for instance in instances
        for issue in instance["audit"]["issues"]
    ]
    for code, severity, message in extra:
        issues.append({"severity": severity, "code": code, "instance": None, "message": message})
    counts = {"error": 0, "warning": 0, "info": 0}
    for issue in issues:
        counts[issue["severity"]] += 1
    status = "errors" if counts["error"] else "warnings" if counts["warning"] else "ok"
    return {"status": status, "counts": counts, "issues": issues}


def build_revit_payload() -> dict:
    if not state.sizing_results:
        raise missing_capacity("The Revit export")
    if not state.soil_layers:
        raise missing_soil()

    profile = SoilProfile(state.soil_layers, Nf=state.Nf, Df=state.Df, gamma_water=state.gamma_water)
    nodes = state.grid.get_nodes() if state.grid else []
    nodes_by_id = {node.id: node for node in nodes}

    group_elastic = {item["node_id"]: item for item in (_serialize_group_results(state.group_elastic_results, "elastic") or {}).get("results", [])}
    group_consolidation = {
        item["node_id"]: item
        for item in (_serialize_group_results(state.group_consolidation_web_results or state.group_results, "consolidation") or {}).get("results", [])
    }
    ctx = {
        "nodes": nodes_by_id,
        "elastic": {item["footing"].node_id: item for item in state.settlement_results},
        "consolidation": {item["footing"].node_id: item for item in state.consolidation_results},
        "bearing_by_id": {item.node_id: item for item in state.bearing_results},
        "group_elastic": group_elastic,
        "group_consolidation": group_consolidation,
    }

    # Tipo de cada zapata: etiqueta o dimensiones, con el espesor de la zapata.
    type_infos = [
        (state.tipo_labels.get(footing.node_id), _r(footing.B), _r(footing.L), _r(state.hz))
        for footing in state.sizing_results
    ]
    names = _type_names(type_infos)
    instances = [
        _footing_entry(footing, profile, ctx, names[index])
        for index, footing in enumerate(state.sizing_results)
    ]
    families = _families(instances, type_infos, names)
    covered = {member for instance in instances for member in instance["support_ids"]}

    extra = []
    unsized = [node.id for node in (state.grid.get_active_nodes() if state.grid else []) if node.id not in covered]
    if unsized:
        extra.append(("unsized_supports", "error", f"Supports with a load and no footing: {', '.join(unsized)}. Calculate bearing capacity again."))
    for key, label in (("differential_simple", "individual"), ("differential_grupo", "group")):
        for pair in (getattr(state, key) or {}).get("pares", []):
            if pair.get("status") == "fail":
                extra.append((
                    "differential_above_limit", "warning",
                    f"Differential ({label}) between {display_name(pair['id_i'])} and {display_name(pair['id_j'])} is above the limit.",
                ))

    se_ok, se_warn, sd_ok, sd_warn = get_limits()
    fingerprint = _input_fingerprint()
    audit = _issues_summary(instances, extra)
    audit["instances"] = len(instances)
    audit["types"] = sum(len(family["types"]) for family in families)
    audit["bearing"] = {
        status: sum(1 for i in instances if i["analysis"]["bearing"]["status"] == status) for status in ("ok", "warn", "fail")
    }

    return {
        "schema": {"name": SCHEMA_NAME, "version": SCHEMA_VERSION},
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project": {
            "name": state.project_name or "Untitled project",
            "user": state.user_name or None,
            "input_fingerprint": fingerprint,
        },
        "units": {
            "length": "m",
            "force": "kN",
            "stress": "kPa",
            "unit_weight": "kN/m3",
            "settlement": "mm",
            "angle": "deg",
            "modulus": "kPa",
        },
        "coordinates": {
            "plan": "X to the right, Y up. Each instance is centred on placement.x_m, placement.y_m. Origin = grid origin.",
            "type_dimensions": "width_B_m is measured along X and length_L_m along Y.",
            "elevation": "Z up. Z = 0 is the ground surface; a level at depth d is at elevation -d. placement.offset_m is measured from the Ground level.",
            "note": "Shift the project base point in Revit if the plan origin must match a survey point.",
        },
        "analysis": {
            "analysis_mode": state.analysis_mode,
            "load_convention": "P_service_kN is the unfactored service load entered in Supports",
            "bearing_method": state.bearing_method,
            "FS": _r(state.FS, 2),
            "footing_thickness_m": _r(state.hz),
            "footing_type": state.found_type,
            "q_mode": state.q_mode,
            "concrete_unit_weight_kN_m3": CONCRETE_UNIT_WEIGHT,
            "gamma_water_kN_m3": _r(state.gamma_water, 2),
            "default_Df_m": _r(state.Df),
            "bearing_undrained_q_mode": state.bearing_undrained_q_mode,
            "elastic_overburden_mode": state.elastic_overburden_mode,
            "influence_zone": {
                "criterion": state.influence_criterio,
                "alpha": _r(state.influence_alpha),
                "n": _r(state.influence_nB, 2),
                "m": _r(state.influence_m, 2),
            },
            "consolidation_max_sublayer_m": _r(state.consolidation_max_sublayer_h, 2),
            "group_nB_mode": state.group_nB_mode,
            "limits_mm": {"SE_OK": se_ok, "SE_WARN": _r(se_warn, 2), "SD_OK": sd_ok, "SD_WARN": _r(sd_warn, 2)},
        },
        "levels": [{"name": GROUND_LEVEL, "elevation_m": 0.0}],
        "soil": {
            "water_table_depth_m": _r(state.Nf) if state.Nf < 9000 else None,
            "bedrock_depth_m": _r(state.bedrock_depth) if state.bedrock_on else None,
            "layers": [_layer_entry(index, layer) for index, layer in enumerate(profile.layers)],
        },
        "grid": _grid_block(),
        "supports": _supports_block(nodes, covered),
        "families": families,
        "instances": instances,
        "differential": {
            "individual": state.differential_simple or None,
            "group": state.differential_grupo or None,
        },
        "audit": audit,
    }


def export_revit_json() -> bytes:
    payload = build_revit_payload()
    return json.dumps(payload, ensure_ascii=False, indent=2, default=float).encode("utf-8")
