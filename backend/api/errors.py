"""Errores de la API con tres partes: qué pasó, por qué y cómo resolverlo."""
from __future__ import annotations

from fastapi import HTTPException

from backend.domain.state import state

# Nombres en pantalla de los tipos de suelo (el valor interno está en español).
SOIL_NAMES = {"Arena": "Sand", "Arcilla": "Clay", "Limo": "Silt", "Grava": "Gravel", "Roca": "Rock", "otro": "Other"}


def api_error(status: int, title: str, message: str, fix: str = "") -> HTTPException:
    """HTTPException cuyo detail la interfaz muestra como título, explicación y solución."""
    return HTTPException(status_code=status, detail={"title": title, "message": message, "fix": fix})


def profile_summary() -> str:
    """Capas del perfil en una línea, para explicar errores con los datos reales."""
    if not state.soil_layers:
        return "no layers"
    return "; ".join(
        f"{layer.name} ({SOIL_NAMES.get(layer.soil_type, layer.soil_type)}) {layer.z_top:.2f}–{layer.z_bot:.2f} m"
        for layer in sorted(state.soil_layers, key=lambda item: item.z_top)
    )


def missing_capacity(action: str) -> HTTPException:
    return api_error(
        409,
        "Bearing capacity has not been calculated",
        f"{action} needs the footing sizes and pressures from the bearing capacity analysis, and the server has none. "
        "Editing supports, loads or soil layers also clears the previous results.",
        "Open Capacity, press Calculate capacity, and then run this analysis again.",
    )


def missing_soil() -> HTTPException:
    return api_error(
        409,
        "The soil profile is empty",
        "There are no soil layers on the server, so no soil properties can be read.",
        "Open Soil layers, add at least one layer and calculate again.",
    )


def need_two_footings(action: str, count: int) -> HTTPException:
    return api_error(
        409,
        f"{action} needs at least two footings",
        f"The last bearing capacity calculation has {count} footing{'s' if count != 1 else ''}. "
        "A single footing (or one combined footing) has no neighbour to compare with.",
        "Add another support with a load in Supports, or separate a combined footing, and calculate capacity again.",
    )


def no_consolidating_soil(df: float) -> HTTPException:
    """Explica capa por capa por qué ninguna admite consolidación."""
    reasons = []
    for layer in sorted(state.soil_layers, key=lambda item: item.z_top):
        why = []
        if layer.z_bot <= df:
            why.append("ends above the footing base")
        if layer.soil_type not in {"Arcilla", "Limo"}:
            why.append(f"type is {SOIL_NAMES.get(layer.soil_type, layer.soil_type)}, not Clay or Silt")
        if layer.Cc <= 1e-6:
            why.append("Cc = 0")
        reasons.append(f"layer {layer.name} ({layer.z_top:.2f}–{layer.z_bot:.2f} m): {', '.join(why) or 'not usable'}")
    return api_error(
        409,
        "Consolidation does not apply to this soil profile",
        "Consolidation is calculated only for Clay or Silt layers with Cc > 0 located below the footing base "
        f"(Df = {df:.2f} m). In your profile: {'; '.join(reasons)}.",
        "If there is clay or silt under the footings, set that layer's Type to Clay or Silt and enter Cc, Cs and e₀ "
        "in Soil layers. If the soil is sand, gravel or rock, use Settlement → Elastic instead.",
    )


def duplicate_position(first: int, second: int, x: float, y: float) -> HTTPException:
    return api_error(
        422,
        "Two supports share the same position",
        f"Supports S{first} and S{second} are both at X = {x:.2f} m, Y = {y:.2f} m. "
        "Each footing needs its own location.",
        "In Supports, change X or Y of one of them, or delete it.",
    )


def check_positions(points) -> None:
    """Rechaza apoyos repetidos y más de 20 ejes por dirección."""
    seen: dict[tuple[float, float], int] = {}
    for number, point in enumerate(points, start=1):
        key = (round(point.x, 6), round(point.y, 6))
        if key in seen:
            raise duplicate_position(seen[key], number, *key)
        seen[key] = number
    for axis, index in (("X", 0), ("Y", 1)):
        count = len({key[index] for key in seen})
        if count > 20:
            raise api_error(
                422,
                f"Too many different {axis} coordinates",
                f"The supports use {count} different {axis} values; the plan supports up to 20 in each direction.",
                f"Align some supports so that they share the same {axis} coordinate.",
            )


# ── Datos fuera de rango (validación de la petición) ─────────────────────────
FIELD_NAMES = {
    "x": "X (m)", "y": "Y (m)", "Pu": "Load P (kN)", "own_Df": "Own Df (m)", "Df": "Foundation depth Df (m)",
    "Nf": "Water table depth (m)", "gamma_water": "Water unit weight", "z_top": "Top (m)", "z_bot": "Bot (m)",
    "gamma": "γ (kN/m³)", "gamma_sat": "γsat (kN/m³)", "phi": "φ′ (°)", "c": "c′ (kPa)", "E": "E (kPa)",
    "nu": "ν (Poisson ratio)", "Cc": "Cc", "Cs": "Cs", "e0": "e₀", "OCR_val": "OCR", "FS": "Factor of safety FS",
    "threshold": "Threshold", "nB": "n × B multiplier", "max_H": "Maximum sublayer thickness",
    "z_max": "Max depth (m)", "B": "B (m)", "L": "L (m)", "inverse": "Differential limit", "name": "Name",
    "node_ids": "Selected footings",
}


def field_label(location: tuple) -> str:
    """('body','layers',1,'gamma') → 'Soil layer 2 · γ (kN/m³)'."""
    parts = [part for part in location if part not in ("body", "query", "path", "soil")]
    prefix = ""
    for index, part in enumerate(parts[:-1]):
        if part == "layers" and isinstance(parts[index + 1], int):
            prefix = f"Soil layer {parts[index + 1] + 1} · "
        if part == "points" and isinstance(parts[index + 1], int):
            prefix = f"Support S{parts[index + 1] + 1} · "
    last = parts[-1] if parts else "Request"
    return prefix + str(FIELD_NAMES.get(last, last))


def describe_validation(errors: list[dict]) -> dict:
    """Detail legible para una petición con valores fuera de rango."""
    lines = []
    for error in errors[:4]:
        text = str(error.get("msg", "invalid value")).replace("Input should be", "must be")
        value = error.get("input")
        shown = f" (received {value})" if isinstance(value, (int, float, str)) and value != "" else ""
        lines.append(f"{field_label(tuple(error.get('loc', ())))} {text}{shown}")
    more = f" · and {len(errors) - 4} more" if len(errors) > 4 else ""
    return {
        "title": "Some values are not valid",
        "message": " · ".join(lines) + more + ".",
        "fix": "Correct those values in the tables (invalid cells are outlined in red) and calculate again.",
    }
