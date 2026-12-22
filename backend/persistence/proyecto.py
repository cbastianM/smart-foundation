"""
proyecto.py — Guardar y cargar proyectos de CimentApp (.ciment)
Formato: JSON con extensión .ciment
Serializa: grilla, cargas, perfil de suelo (Nf, Df, estratos),
           resultados de grupo (group_results).
"""
from __future__ import annotations
import json
import os
from datetime import datetime
from typing import Any

FORMATO_VERSION = "1.8"
EXTENSION       = ".ciment"
FILETYPES       = [("CimentApp Project", "*.ciment"), ("Todos", "*.*")]

# ─── SERIALIZACIÓN ────────────────────────────────────────────────────────────


def _serialize_grid(grid) -> dict | None:
    """Convierte un objeto Grid a dict serializable."""
    if grid is None:
        return None
    nodes_data = []
    for n in grid.nodes:                # solo nodos de la grilla rectangular
        nodes_data.append({
            "id":       n.id,
            "name":     n.name,
            "x":        n.x,
            "y":        n.y,
            "active":   n.active,
            "Pu":       n.Pu,
            "disabled": getattr(n, "disabled", False),   # S44
        })
    # S40 — nodos libres
    extra_data = []
    for n in grid.extra_nodes:
        extra_data.append({
            "id":          n.id,
            "name":        n.name,
            "x":           n.x,
            "y":           n.y,
            "active":      n.active,
            "Pu":          n.Pu,
            "disabled":    getattr(n, "disabled", False),   # S44
            "ref_node_id": grid._extra_refs.get(n.id, ""),
        })
    return {
        "nx":          grid.nx,
        "ny":          grid.ny,
        "dx":          list(grid.dx),
        "dy":          list(grid.dy),
        "x0":          getattr(grid, "origin_x", 0.0),
        "y0":          getattr(grid, "origin_y", 0.0),
        "mode":         getattr(grid, "mode", "group"),
        "nodes":       nodes_data,
        "extra_nodes": extra_data,      # S40
    }


def _serialize_layers(layers: list) -> list:
    """Convierte lista de SoilLayer a lista de dicts."""
    result = []
    for layer in layers:
        result.append({
            "name":       layer.name,
            "soil_type":  layer.soil_type,
            "uscs_code":  getattr(layer, "uscs_code", ""),   # S31
            "z_top":      layer.z_top,
            "z_bot":      layer.z_bot,
            "gamma":      layer.gamma,
            "gamma_sat":  layer.gamma_sat,
            "phi":        layer.phi,
            "c":          layer.c,
            "E":          layer.E,
            "nu":         layer.nu,
            "Cc":         layer.Cc,
            "Cs":         layer.Cs,
            "e0":         layer.e0,
            "OCR_val":    layer.OCR_val,
            "cv":         getattr(layer, "cv",    None),     # None si no ingresado
            "phi_u":      getattr(layer, "phi_u", None),
            "cu":         getattr(layer, "cu",    None),
        })
    return result


def _serialize_footing(ft) -> dict:
    """Serializa un objeto Footing a dict (todos los campos del dataclass)."""
    # Df es un atributo añadido por el cálculo: sin guardarlo, al abrir se perdería.
    depth = getattr(ft, "Df", None)
    return {
        **({"Df": depth} if depth is not None else {}),
        "node_id": ft.node_id,
        "name":    getattr(ft, "name", ft.node_id),
        "x":       ft.x,
        "y":       ft.y,
        "B":       ft.B,
        "L":       ft.L,
        "Pu":      getattr(ft, "Pu",    0.0),
        "q_adm":   getattr(ft, "q_adm", 0.0),
        "q_act":   getattr(ft, "q_act", 0.0),
        "ratio":   getattr(ft, "ratio", 0.0),
        "status":  getattr(ft, "status", "ok"),
    }


def _serialize_sizing_results(footings: list) -> list:
    """Serializa la lista de Footing de state.sizing_results."""
    return [_serialize_footing(ft) for ft in footings]


def _serialize_sizing_detail(detail: list) -> list:
    """
    Serializa state.sizing_detail.
    Cada entrada: {"footing": Footing, "_terz": dict, "_meye": dict}
    """
    out = []
    for entry in detail:
        ft = entry.get("footing")
        out.append({
            "footing": _serialize_footing(ft) if ft else {},
            "_terz":   entry.get("_terz", {}),
            "_meye":   entry.get("_meye", {}),
        })
    return out


def _serialize_bearing_results(results: list) -> list:
    """
    Serializa state.bearing_results.
    Cada entrada es un Footing enriquecido con atributos _terz y _meye.
    """
    out = []
    for ft in results:
        rec = _serialize_footing(ft)
        rec["_terz"] = getattr(ft, "_terz", {}) or {}
        rec["_meye"] = getattr(ft, "_meye", {}) or {}
        out.append(rec)
    return out


def _json_safe(value):
    """Convierte valores de cálculos a tipos compatibles con JSON."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "item"):
        try:
            return _json_safe(value.item())
        except (TypeError, ValueError):
            pass
    if hasattr(value, "tolist"):
        try:
            return _json_safe(value.tolist())
        except (TypeError, ValueError):
            pass
    raise TypeError(f"Valor no serializable en archivo .ciment: {type(value).__name__}")


def _serialize_web_settlements(results: list, value_key: str) -> list:
    out = []
    for item in results or []:
        footing = item.get("footing")
        if footing is None:
            continue
        record = {
            "footing": _serialize_footing(footing),
            value_key: _json_safe(item.get(value_key, 0.0)),
            "res": _json_safe(item.get("res", {})),
            "status": item.get("status", "ok"),
        }
        for key in ("q_act", "q_sob"):
            if key in item:
                record[key] = _json_safe(item[key])
        out.append(record)
    return out


def _serialize_group_results(results: list) -> list:
    """
    Serializa la lista de resultados del análisis en grupo.
    Cada elemento es el dict r producido por _show_grupo_results en tab_grupo.py.
    Solo se guardan los campos que son JSON-serializables y necesarios para
    reconstruir la vista (no las funciones ni objetos matplotlib).
    """
    if not results:
        return []

    out = []
    for r in results:
        ft  = r["footing"]
        rec = {
            "footing":    _serialize_footing(ft),
            "cap_ind":    r["cap_ind"],          # {"qa_T", "qa_M", "qa_min"}
            "cap_grupo":  _serialize_cap_grupo(r["cap_grupo"]),
            "qa_grupo":   r["qa_grupo"],
            "status_cap": r["status_cap"],
            "asen": {
                "node_id":        r["asen"]["node_id"],
                "Se_propio_mm":   r["asen"]["Se_propio_mm"],
                "Se_vecinos_mm":  r["asen"]["Se_vecinos_mm"],
                "Se_grupo_mm":    r["asen"]["Se_grupo_mm"],
                "incremento_pct": r["asen"]["incremento_pct"],
                "contribuciones": r["asen"]["contribuciones"],
            },
            "status_asen": r["status_asen"],
        }
        if "consol" in r:
            rec["consol"] = {
                "node_id":        r["consol"]["node_id"],
                "Sc_propio_mm":   r["consol"]["Sc_propio_mm"],
                "Sc_vecinos_mm":  r["consol"]["Sc_vecinos_mm"],
                "Sc_grupo_mm":    r["consol"]["Sc_grupo_mm"],
                "incremento_pct": r["consol"]["incremento_pct"],
                "contribuciones": r["consol"]["contribuciones"],
                "layers_grupo":   r["consol"].get("layers_grupo", []),
            }
            rec["status_consol"] = r.get("status_consol", "ok")
        out.append(rec)
    return out


def _serialize_cap_grupo(cg: dict) -> dict:
    """
    Serializa cap_grupo. Elimina el sub-dict cluster_block anidado
    (que tiene footings_ids como lista — ya serializable) y
    garantiza que vecinas_solap solo tenga tipos primitivos.
    """
    return {
        "node_id":       cg.get("node_id", ""),
        "qa_individual": cg.get("qa_individual", 0.0),
        "qa_bloque":     cg.get("qa_bloque", 0.0),
        "qa_grupo":      cg.get("qa_grupo", 0.0),
        "cluster_id":    cg.get("cluster_id", "C1"),
        "cluster_size":  cg.get("cluster_size", 1),
        "cluster_block": cg.get("cluster_block", {}),
        "gobierna":      cg.get("gobierna", "individual"),
        "S_min":         cg.get("S_min", 0.0),
        "S_crit":        cg.get("S_crit", 0.0),
        "solapamiento":  cg.get("solapamiento", False),
        "vecinas_solap": cg.get("vecinas_solap", []),
        "interaccion":   cg.get("interaccion", "ninguna"),
        "dsv_vecinos":   cg.get("dsv_vecinos", 0.0),
    }


def _serialize_differential(res: dict) -> dict:
    """
    Serializa el resultado de differential_settlements a un dict JSON-safe.
    Solo guarda campos primitivos (no objetos Footing).
    par_critico se convierte de tuple a lista para JSON.
    """
    if not res or "pares" not in res:
        return {}
    out = dict(res)
    if isinstance(out.get("par_critico"), tuple):
        out["par_critico"] = list(out["par_critico"])
    return out


def save_project(state, filepath: str):
    """
    Guarda el proyecto actual en un archivo .ciment (JSON).
    Guarda datos de entrada + resultados del análisis en grupo.
    """
    # Serializar sizing_results / sizing_detail
    sr_serial = []
    sd_serial = []
    try:
        if getattr(state, "sizing_results", None):
            sr_serial = _serialize_sizing_results(state.sizing_results)
        if getattr(state, "sizing_detail", None):
            sd_serial = _serialize_sizing_detail(state.sizing_detail)
    except Exception:
        sr_serial, sd_serial = [], []

    # Serializar bearing_results
    br_serial = []
    try:
        if getattr(state, "bearing_results", None):
            br_serial = _serialize_bearing_results(state.bearing_results)
    except Exception:
        br_serial = []

    # Zapatas combinadas (web): qué se unió y las zapatas individuales, para poder separar.
    members_serial = _serialize_bearing_results(
        list(getattr(state, "capacity_members", {}).values()))

    # Serializar group_results si existen
    gr_serial = []
    try:
        if getattr(state, "group_results", None):
            gr_serial = _serialize_group_results(state.group_results)
    except Exception:
        gr_serial = []   # no bloquear el guardado por resultados corruptos

    data = {
        "_version":   FORMATO_VERSION,
        "_app":       "CimentApp",
        "_saved":     datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        # ── Módulo 02: Suelo ──────────────────────────────────────────────
        "grid":       _serialize_grid(state.grid),
        # ── Módulo 02: Suelo ──────────────────────────────────────────────
        "Nf":         state.Nf,
        "Df":         state.Df,
        "q_mode":     getattr(state, "q_mode",        "calc"),
        "analysis_mode": getattr(state, "analysis_mode", "drained"),  # S31 — fijado en M02
        "soil_layers": _serialize_layers(state.soil_layers),
        # ── Módulo 03: Predimensionamiento ────────────────────────────────
        "found_type":     getattr(state, "found_type",  "Zapata aislada cuadrada"),
        "LB_ratio":       getattr(state, "LB_ratio",    1.0),
        "B_proposed":     getattr(state, "B_proposed",  1.2),
        "FS":             getattr(state, "FS",           3.0),
        "hz":             getattr(state, "hz",           0.50),
        "selfweight":     getattr(state, "selfweight",   True),
        "sizing_results": sr_serial,
        "sizing_detail":  sd_serial,
        # ── Módulo 04: Capacidad de carga ─────────────────────────────────
        "bearing_method":  getattr(state, "bearing_method",  "Meyerhof"),
        "bc4_overrides":   getattr(state, "bc4_overrides",   {}),
        "bearing_results": br_serial,
        "footing_groups":   getattr(state, "footing_groups", []),
        "capacity_members": members_serial,
        # ── Módulo 06: Configuración zona de afectación ───────────────────
        "influence_criterio": getattr(state, "influence_criterio", "clasico"),
        "influence_alpha":    getattr(state, "influence_alpha",    0.10),
        "influence_nB":       getattr(state, "influence_nB",       5.0),
        "influence_m":        getattr(state, "influence_m",        0.20),
        # ── Módulo 07: Resultados grupo ───────────────────────────────────
        "group_results":              gr_serial,
        "web_settlement_results": _serialize_web_settlements(
            getattr(state, "settlement_results", []), "Se_mm"),
        "web_consolidation_results": _serialize_web_settlements(
            getattr(state, "consolidation_results", []), "Sc_mm"),
        "web_group_elastic_results": _json_safe(
            getattr(state, "group_elastic_results", [])),
        "web_group_consolidation_results": _json_safe(
            getattr(state, "group_consolidation_web_results", [])),
        "group_distribution_results": getattr(state, "group_distribution_results", []),
        # ── Módulo 08: Asentamientos diferenciales — S34 ─────────────────
        "differential_simple": _serialize_differential(
            getattr(state, "differential_simple", {})),
        "differential_grupo":  _serialize_differential(
            getattr(state, "differential_grupo",  {})),
        # ── Factor de mayoración de cargas — S44 ─────────────────────────
        "load_factor":               getattr(state, "load_factor",               1.4),
        "use_ultimate_for_settlement": getattr(state, "use_ultimate_for_settlement", False),
        # ── Convención de esfuerzo geostático Elástico — S47 ─────────────
        "elastic_overburden_mode": getattr(state, "elastic_overburden_mode", "efectivo"),
        # ── Convención de esfuerzo geostático no drenado — Capacidad — S48 ──
        "bearing_undrained_q_mode": getattr(state, "bearing_undrained_q_mode", "efectivo"),
        # ── Peso unitario del agua — S49 ──────────────────────────────────
        "gamma_water": getattr(state, "gamma_water", 9.81),
        # ── Espesor máx. de sub-estrato — Consolidación — S50 ────────────
        "consolidation_max_sublayer_h": getattr(state, "consolidation_max_sublayer_h", 3.0),
        # ── Límite de estrato incompresible + política n·B en grupo — S54 ─
        "bedrock_on":    getattr(state, "bedrock_on",    False),
        "bedrock_depth": getattr(state, "bedrock_depth", 10.0),
        "group_nB_mode": getattr(state, "group_nB_mode", "individual"),
    }

    # ── Configuración del proyecto (personalización) ─────────────────────
    data["config"] = {
        "project_name": getattr(state, "project_name", ""),
        "user_name":    getattr(state, "user_name",    ""),
        "logo_path":    getattr(state, "logo_path",    ""),
        "active_theme": getattr(state, "active_theme", None),
    }

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

# ─── DESERIALIZACIÓN ─────────────────────────────────────────────────────────


def load_project(filepath: str) -> dict:
    """
    Lee un archivo .ciment y retorna un dict con los datos.
    No modifica state directamente — el llamador aplica los datos a la UI.
    Retorna: {"grid_data", "Nf", "Df", "soil_layers", "group_results"}
    Compatible con versión 1.0 (sin group_results).
    """
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)

    version = data.get("_version", "0")
    if version not in (FORMATO_VERSION, "1.7", "1.6", "1.5", "1.4", "1.3", "1.2", "1.1", "1.0"):
        raise ValueError(
            f"Versión de archivo incompatible: {version} "
            f"(esperada: {FORMATO_VERSION})")

    return {
        "grid_data":     data.get("grid", None),
        "Nf":            float(data.get("Nf",  9999.0)),
        "Df":            float(data.get("Df",  1.5)),
        "q_mode":        data.get("q_mode", "calc"),
        "analysis_mode": data.get("analysis_mode", "drained"),   # S31 — fijado en M02
        "soil_layers":   data.get("soil_layers", []),
        # Módulo 03
        "found_type":     data.get("found_type",  "Zapata aislada cuadrada"),
        "LB_ratio":       float(data.get("LB_ratio",   1.0)),
        "B_proposed":     float(data.get("B_proposed", 1.2)),
        "FS":             float(data.get("FS",          3.0)),
        "hz":             float(data.get("hz",          0.50)),
        "selfweight":     bool(data.get("selfweight",   True)),
        "sizing_results": data.get("sizing_results", []),
        "sizing_detail":  data.get("sizing_detail",  []),
        # Módulo 04
        "bearing_method":  data.get("bearing_method",  "Meyerhof"),
        "bc4_overrides":   data.get("bc4_overrides",   {}),
        "bearing_results": data.get("bearing_results", []),
        # None = archivo anterior a que se guardaran las combinaciones
        "footing_groups":   data.get("footing_groups"),
        "capacity_members": data.get("capacity_members", []),
        # Módulo 06 — zona de afectación
        "influence_criterio": data.get("influence_criterio", "clasico"),
        "influence_alpha":    float(data.get("influence_alpha", 0.10)),
        "influence_nB":       float(data.get("influence_nB",    5.0)),
        "influence_m":        float(data.get("influence_m",     0.20)),
        # Módulo 07
        "group_results":              data.get("group_results", []),
        "web_settlement_results": data.get("web_settlement_results", []),
        "web_consolidation_results": data.get("web_consolidation_results", []),
        "web_group_elastic_results": data.get("web_group_elastic_results", []),
        "web_group_consolidation_results": data.get("web_group_consolidation_results", []),
        "group_distribution_results": data.get("group_distribution_results", []),
        # Módulo 08 — Asentamientos diferenciales (S34)
        "differential_simple": data.get("differential_simple", {}),
        "differential_grupo":  data.get("differential_grupo",  {}),
        # Factor de mayoración — S44
        "load_factor":                 float(data.get("load_factor", 1.4)),
        "use_ultimate_for_settlement": bool(data.get("use_ultimate_for_settlement", False)),
        # Convención de esfuerzo geostático Elástico — S47
        # IMPORTANTE: default "total" aquí (no "efectivo") — archivos guardados
        # antes de S47 no tienen esta clave y deben reproducir exactamente los
        # resultados ya reportados. El default "efectivo" solo aplica a
        # proyectos nuevos (ver state.py, dataclass AppState).
        "elastic_overburden_mode": data.get("elastic_overburden_mode", "total"),
        # Convención de esfuerzo geostático no drenado — Capacidad — S48
        # IMPORTANTE: default "total" aquí (no "efectivo") — archivos guardados
        # antes de S48 no tienen esta clave y deben reproducir exactamente los
        # resultados ya reportados. El default "efectivo" solo aplica a
        # proyectos nuevos (ver state.py, dataclass AppState). Mismo patrón
        # de migración que elastic_overburden_mode (S47).
        "bearing_undrained_q_mode": data.get("bearing_undrained_q_mode", "total"),
        # Peso unitario del agua — S49
        # default 9.81 aquí — archivos guardados antes de S49 no tienen esta
        # clave y deben reproducir exactamente el comportamiento histórico
        # (γw=9.81 fijo). Mismo patrón de migración que las demás claves S47/S48.
        "gamma_water":   data.get("gamma_water", 9.81),
        # Espesor máx. de sub-estrato — Consolidación — S50.
        # default 3.0 aquí (mismo default de state.py para proyectos nuevos):
        # a diferencia de elastic_overburden_mode/bearing_undrained_q_mode
        # (S47/S48), 3.0 m ES el comportamiento histórico real de CimentApp
        # (no una convención nueva que se adopta por defecto), así que no
        # hace falta forzar un valor distinto para archivos pre-S50 — abrir
        # un .ciment viejo y uno nuevo sin tocar este campo da el mismo
        # resultado de fábrica.
        "consolidation_max_sublayer_h": float(data.get("consolidation_max_sublayer_h", 3.0)),
        # Límite de estrato incompresible + política n·B en grupo — S54.
        # default desactivado: archivos pre-S54 no tienen la clave y no deben
        # ver ningún truncamiento nuevo de z_inf.
        "bedrock_on":    bool(data.get("bedrock_on", False)),
        "bedrock_depth": float(data.get("bedrock_depth", 10.0)),
        "group_nB_mode": data.get("group_nB_mode", "individual"),
        "config":        data.get("config", {}),
    }


def _deserialize_footing(d: dict):
    """Reconstruye un Footing desde dict. Usa la clase real de models.py."""
    from backend.domain.models import Footing
    footing = Footing(
        node_id = d.get("node_id", "?"),
        name    = d.get("name",    ""),
        x       = float(d.get("x",     0)),
        y       = float(d.get("y",     0)),
        B       = float(d.get("B",     1.0)),
        L       = float(d.get("L",     1.0)),
        Pu      = float(d.get("Pu",    0.0)),
        q_adm   = float(d.get("q_adm", 0.0)),
        q_act   = float(d.get("q_act", 0.0)),
        ratio   = float(d.get("ratio", 0.0)),
        status  = d.get("status", "ok"),
    )
    if d.get("Df") is not None:
        footing.Df = float(d["Df"])
    return footing


def _deserialize_sizing_results(raw: list) -> list:
    """Reconstruye state.sizing_results desde JSON."""
    results = []
    for d in raw:
        try:
            results.append(_deserialize_footing(d))
        except Exception:
            pass
    return results


def _deserialize_sizing_detail(raw: list) -> list:
    """
    Reconstruye state.sizing_detail desde JSON.
    Cada entrada: {"footing": Footing, "_terz": dict, "_meye": dict}
    """
    detail = []
    for entry in raw:
        try:
            ft = _deserialize_footing(entry.get("footing", {}))
            detail.append({
                "footing": ft,
                "_terz":   entry.get("_terz", {}),
                "_meye":   entry.get("_meye", {}),
            })
        except Exception:
            pass
    return detail


def _deserialize_bearing_results(raw: list) -> list:
    """
    Reconstruye state.bearing_results desde JSON.
    Cada Footing lleva _terz y _meye como atributos dinámicos.
    """
    results = []
    for d in raw:
        try:
            ft = _deserialize_footing(d)
            ft._terz = d.get("_terz", {})
            ft._meye = d.get("_meye", {})
            results.append(ft)
        except Exception:
            pass
    return results


def _deserialize_group_results(raw: list) -> list:
    """
    Reconstruye la lista de resultados de grupo desde los dicts JSON.
    Devuelve objetos con atributos compatibles con tab_grupo._show_grupo_results.
    Los Footing se reconstruyen como SimpleNamespace para evitar dependencia
    circular con models.py en este módulo.
    """
    import types
    results = []
    for rec in raw:
        ft_d = rec.get("footing", {})
        ft = types.SimpleNamespace(
            node_id = ft_d.get("node_id", "?"),
            name    = ft_d.get("name", ""),
            x       = float(ft_d.get("x", 0)),
            y       = float(ft_d.get("y", 0)),
            B       = float(ft_d.get("B", 1.0)),
            L       = float(ft_d.get("L", 1.0)),
            q_act   = float(ft_d.get("q_act", 0)),
            Pu      = float(ft_d.get("Pu", 0)),
        )
        r = {
            "footing":    ft,
            "cap_ind":    rec.get("cap_ind",    {"qa_T": 0, "qa_M": 0, "qa_min": 0}),
            "cap_grupo":  rec.get("cap_grupo",  {}),
            "qa_grupo":   float(rec.get("qa_grupo", 0)),
            "status_cap": rec.get("status_cap", "ok"),
            "asen":       rec.get("asen",       {
                "node_id": ft.node_id, "Se_propio_mm": 0, "Se_vecinos_mm": 0,
                "Se_grupo_mm": 0, "incremento_pct": 0, "contribuciones": []}),
            "status_asen": rec.get("status_asen", "ok"),
        }
        if "consol" in rec:
            r["consol"]        = rec["consol"]
            r["status_consol"] = rec.get("status_consol", "ok")
        results.append(r)
    return results


def apply_to_state(loaded: dict, state):
    """
    Aplica los datos cargados al estado global.
    Reconstruye Grid, SoilLayer y group_results desde los dicts.
    """
    from backend.domain.models import Grid, SoilLayer, Node

    # ── Limpiar resultados anteriores ─────────────────────────────────────
    # (solo los que NO vengan en el archivo; se sobreescriben abajo)
    state.bulb_results       = None
    state.settlement_results = []
    state.consolidation_results = []
    state.group_results      = []
    state.group_consolidation_web_results = []
    state.group_elastic_results = []
    state.group_total_results = []
    state.group_distribution_results = []

    # ── Grilla ────────────────────────────────────────────────────────────
    gd = loaded["grid_data"]
    if gd is not None:
        grid = Grid(gd["nx"], gd["ny"], gd["dx"], gd["dy"])
        grid.origin_x = float(gd.get("x0", 0.0))
        grid.origin_y = float(gd.get("y0", 0.0))
        grid.mode = gd.get("mode", "group")
        grid._build()
        saved_node_ids = {nd["id"] for nd in gd["nodes"]}
        grid.nodes = [node for node in grid.nodes if node.id in saved_node_ids]
        for nd in gd["nodes"]:
            # .get() defensivo: archivos muy antiguos podrían no tener "active"
            if nd.get("active", False) and nd.get("Pu", 0) > 0:
                grid.set_load(nd["id"], nd["Pu"])
            # S44 — restaurar disabled (retrocompat.: False en archivos < 1.5)
            # Se busca el nodo DESPUÉS de set_load para no depender del orden
            if nd.get("disabled", False):
                _node = next((n for n in grid.nodes if n.id == nd["id"]), None)
                if _node is not None:
                    _node.disabled = True
        # S40 — restaurar nodos libres
        for nd in gd.get("extra_nodes", []):
            # try/except: si ref_node_id ya no existe en la grilla (proyecto
            # editado externamente o corrupción parcial) se omite el nodo
            # en lugar de abortar la carga completa del proyecto.
            try:
                node = grid._add_extra_node_with_id(
                    node_id     = nd["id"],
                    ref_node_id = nd.get("ref_node_id", ""),
                    x           = float(nd["x"]),
                    y           = float(nd["y"]),
                )
            except Exception:
                node = None

            if node is None:          # nodo no pudo reconstruirse → saltar
                continue

            # Restaurar carga — guard explícito por consistencia con nodos regulares
            if nd.get("active", False) and float(nd.get("Pu", 0)) > 0:
                grid.set_load(node.id, float(nd["Pu"]))

            # S44 — restaurar disabled en nodos libres
            # El 'continue' anterior garantiza node is not None aquí
            if nd.get("disabled", False):
                node.disabled = True
        # Nombres propios de los apoyos (A1, A2… si no se cambiaron).
        saved_names = {nd["id"]: nd.get("name") for nd in gd["nodes"] + gd.get("extra_nodes", [])}
        for node in grid.get_nodes():
            node.name = saved_names.get(node.id) or node.id
        state.grid = grid
    else:
        state.grid = None

    # ── Perfil de suelo ───────────────────────────────────────────────────
    state.Nf = loaded["Nf"]
    state.Df = loaded["Df"]
    state.q_mode   = loaded.get("q_mode",   "calc")
    # S31: analysis_mode vive en M02. Retrocompat.: archivos 1.2 lo guardaban en M04,
    # así que se busca en ambos sitios con fallback a "drained".
    state.analysis_mode = loaded.get("analysis_mode", "drained")

    layers = []
    for d in loaded["soil_layers"]:
        # phi_u y cu: None si no estaban en el archivo (retrocompat. S30 y anteriores)
        def _opt(key):
            v = d.get(key)
            return float(v) if v is not None else None

        layer = SoilLayer(
            name      = d["name"],
            soil_type = d["soil_type"],
            uscs_code = d.get("uscs_code", ""),         # S31 — "" en archivos anteriores
            z_top     = float(d["z_top"]),
            z_bot     = float(d["z_bot"]),
            gamma     = float(d["gamma"]),
            gamma_sat = float(d["gamma_sat"]),
            phi       = float(d["phi"]),
            c         = float(d["c"]),
            E         = float(d.get("E",       20000.0)),
            nu        = float(d.get("nu",      0.30)),
            Cc        = float(d.get("Cc",      0.10)),
            Cs        = float(d.get("Cs",      0.02)),
            e0        = float(d.get("e0",      0.70)),
            OCR_val   = float(d.get("OCR_val", 1.0)),
            cv        = _opt("cv"),
            phi_u     = _opt("phi_u"),
            cu        = _opt("cu"),
        )
        layers.append(layer)
    state.soil_layers = layers

    # ── Módulo 03: Predimensionamiento ────────────────────────────────────
    state.found_type  = loaded.get("found_type",  "Zapata aislada cuadrada")
    state.LB_ratio    = loaded.get("LB_ratio",    1.0)
    state.B_proposed  = loaded.get("B_proposed",  1.2)
    state.FS          = loaded.get("FS",          3.0)
    state.hz          = loaded.get("hz",          0.50)
    state.selfweight  = loaded.get("selfweight",  True)

    raw_sr = loaded.get("sizing_results", [])
    raw_sd = loaded.get("sizing_detail",  [])
    if raw_sr:
        try:
            state.sizing_results = _deserialize_sizing_results(raw_sr)
        except Exception:
            state.sizing_results = []
    else:
        state.sizing_results = []

    if raw_sd:
        try:
            state.sizing_detail = _deserialize_sizing_detail(raw_sd)
        except Exception:
            state.sizing_detail = []
    else:
        state.sizing_detail = []

    def restore_web_settlements(raw: list, value_key: str) -> list:
        restored = []
        for item in raw or []:
            try:
                footing = _deserialize_footing(item.get("footing", {}))
                restored.append({
                    "footing": footing,
                    value_key: float(item.get(value_key, 0.0)),
                    "res": item.get("res", {}),
                    "status": item.get("status", "ok"),
                    **({"q_act": item["q_act"]} if "q_act" in item else {}),
                    **({"q_sob": item["q_sob"]} if "q_sob" in item else {}),
                })
            except (TypeError, ValueError, KeyError):
                continue
        return restored

    state.settlement_results = restore_web_settlements(
        loaded.get("web_settlement_results", []), "Se_mm")
    state.consolidation_results = restore_web_settlements(
        loaded.get("web_consolidation_results", []), "Sc_mm")

    # ── Módulo 04: Capacidad de carga ─────────────────────────────────────
    state.bearing_method = loaded.get("bearing_method", "Meyerhof")
    # S45 — limpiar "H" de overrides de archivos antiguos (campo eliminado)
    raw_ovr = loaded.get("bc4_overrides", {})
    state.bc4_overrides = {
        nid: {k: v for k, v in ovr.items() if k != "H"}
        for nid, ovr in raw_ovr.items()
    }

    raw_br = loaded.get("bearing_results", [])
    if raw_br:
        try:
            state.bearing_results = _deserialize_bearing_results(raw_br)
        except Exception:
            state.bearing_results = []
    else:
        state.bearing_results = []
    bearing_by_id = {item.node_id: item for item in state.bearing_results}
    for footing in state.sizing_results:
        bearing = bearing_by_id.get(footing.node_id)
        if bearing is not None:
            footing._terz = getattr(bearing, "_terz", {})
            footing._meye = getattr(bearing, "_meye", {})

    # ── Zapatas combinadas ────────────────────────────────────────────────
    # Se reemplazan siempre: no deben quedar las del proyecto que estaba abierto.
    members = _deserialize_bearing_results(loaded.get("capacity_members") or [])
    groups = loaded.get("footing_groups")
    if groups is None:
        # Archivo sin este dato: las combinaciones se deducen de los ids ("A1+A2").
        groups = [ft.node_id.split("+") for ft in state.sizing_results if "+" in ft.node_id]
    if not members and not any("+" in ft.node_id for ft in state.sizing_results):
        members = list(state.sizing_results)
    state.footing_groups = [list(group) for group in groups]
    state.capacity_members = {ft.node_id: ft for ft in members}

    # ── Módulo 06: Zona de afectación ─────────────────────────────────────
    # S45 — criterio "estructural" eliminado; migrar a "clasico" al cargar
    raw_criterio = loaded.get("influence_criterio", "clasico")
    state.influence_criterio = raw_criterio if raw_criterio != "estructural" else "clasico"
    state.influence_alpha    = float(loaded.get("influence_alpha", 0.10))
    state.influence_nB       = float(loaded.get("influence_nB",    5.0))
    state.influence_m        = float(loaded.get("influence_m",     0.20))

    # ── Resultados del grupo ───────────────────────────────────────────────
    raw_gr = loaded.get("group_results", [])
    if raw_gr:
        try:
            state.group_results = _deserialize_group_results(raw_gr)
        except Exception:
            state.group_results = []
    else:
        state.group_results = []

    # Distribución de asentamiento en planta (sub-tab ④)
    state.group_distribution_results = loaded.get("group_distribution_results", [])
    state.group_elastic_results = loaded.get("web_group_elastic_results", [])
    state.group_consolidation_web_results = loaded.get("web_group_consolidation_results", [])

    # ── Módulo 08: Asentamientos diferenciales (S34) ──────────────────────
    def _restore_diff(raw: dict) -> dict:
        """Restaura par_critico de lista a tuple si aplica."""
        if not raw:
            return {}
        out = dict(raw)
        pc = out.get("par_critico")
        if isinstance(pc, list) and len(pc) == 2:
            out["par_critico"] = tuple(pc)
        return out

    state.differential_simple = _restore_diff(loaded.get("differential_simple", {}))
    state.differential_grupo  = _restore_diff(loaded.get("differential_grupo",  {}))

    # ── Factor de mayoración de cargas — S44 ──────────────────────────────
    state.load_factor               = float(loaded.get("load_factor", 1.4))
    state.use_ultimate_for_settlement = bool(loaded.get("use_ultimate_for_settlement", False))

    # ── Convención de esfuerzo geostático Elástico — S47 ──────────────────
    # default "total" — coherente con load_project(): archivos pre-S47 sin
    # esta clave deben restaurar el comportamiento histórico exacto.
    state.elastic_overburden_mode = loaded.get("elastic_overburden_mode", "total")

    # ── Convención de esfuerzo geostático no drenado — Capacidad — S48 ─────
    # default "total" — coherente con load_project(): archivos pre-S48 sin
    # esta clave deben restaurar el comportamiento histórico exacto.
    state.bearing_undrained_q_mode = loaded.get("bearing_undrained_q_mode", "total")

    # ── Peso unitario del agua — S49 ────────────────────────────────────────
    # default 9.81 — coherente con load_project(): archivos pre-S49 sin esta
    # clave deben restaurar el comportamiento histórico exacto (γw fijo).
    state.gamma_water = loaded.get("gamma_water", 9.81)

    # ── Espesor máx. de sub-estrato — Consolidación — S50 ───────────────────
    # default 3.0 — comportamiento histórico real de CimentApp; ver nota en
    # load_project().
    state.consolidation_max_sublayer_h = loaded.get("consolidation_max_sublayer_h", 3.0)

    # ── Límite de estrato incompresible + política n·B en grupo — S54 ──────
    # default desactivado — archivos pre-S54 mantienen z_inf sin truncar.
    state.bedrock_on    = bool(loaded.get("bedrock_on", False))
    state.bedrock_depth = float(loaded.get("bedrock_depth", 10.0))
    state.group_nB_mode = loaded.get("group_nB_mode", "individual")

    # ── Configuración del proyecto ─────────────────────────────────────────
    cfg = loaded.get("config", {})
    state.project_name = cfg.get("project_name", "")
    state.user_name    = cfg.get("user_name",    "")
    state.logo_path    = cfg.get("logo_path",    "")
    state.active_theme = cfg.get("active_theme", None)
