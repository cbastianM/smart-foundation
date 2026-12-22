"""Dimensionamiento y capacidad de carga de zapatas."""
from __future__ import annotations

from backend.api.errors import api_error, missing_capacity, missing_soil, profile_summary
from backend.api.schemas import CapacityCalculation, CapacityFootingUpdate, FootingDfUpdate
from backend.calculations.geotecnia import (
    gamma_promedio_relleno,
    meyerhof_bearing_capacity,
    suggest_B,
    terzaghi_bearing_capacity,
)
from backend.domain.models import Footing, SoilProfile
from backend.domain.state import get_ft_df, state
from backend.api.services.common import _clear_differential_results, display_name, serialize_capacity


SHAPE_MAP = {
    "Zapata aislada cuadrada": "cuadrada",
    "Zapata aislada rectangular": "rectangular",
}


def _no_layer_at(name: str, Df: float):
    return api_error(
        422,
        f"No soil under footing {name}",
        f"The foundation depth Df = {Df:.2f} m is not covered by any soil layer. Current profile: {profile_summary()}.",
        "In Soil layers, adjust Top and Bot so that one layer covers that depth (without gaps), or change Df.",
    )


def _no_undrained_parameters(layer_name: str):
    return api_error(
        422,
        "Undrained parameters are missing",
        f"The Undrained condition needs φu and cu, and layer {layer_name} (under the footing) does not define them.",
        "Set Condition to Drained. φu and cu cannot be edited in the web interface yet; "
        "they are only available if the opened project already includes them.",
    )


def _footing_not_found(node_id: str):
    return api_error(
        404,
        f"Footing {display_name(node_id)} is not in the last calculation",
        "The model changed or the capacity was recalculated after this table was shown.",
        "Press Calculate capacity and repeat the action on the new table.",
    )


def _make_capacity_footing(
    original: Footing,
    B: float,
    L: float,
    Df: float,
    profile: SoilProfile,
) -> Footing:
    layer = profile.get_layer_at(Df)
    if layer is None:
        raise _no_layer_at(original.name, Df)
    if state.analysis_mode == "total" and not (
        layer.phi_u is not None and layer.cu is not None
    ):
        raise _no_undrained_parameters(layer.name)

    phi, cohesion = layer.get_params(state.analysis_mode)
    area = B * L
    if state.q_mode == "bruto":
        total_load = original.Pu
    else:
        gamma_fill = gamma_promedio_relleno(profile, state.hz, Df)
        total_load = (
            original.Pu
            + 24.0 * area * state.hz
            + max(0.0, gamma_fill * area * (Df - state.hz))
        )
    applied_pressure = round(total_load / area, 2) if area > 0 else 9999.0

    terzaghi = terzaghi_bearing_capacity(
        c=cohesion,
        phi=phi,
        gamma=layer.gamma,
        gamma_sat=layer.gamma_sat,
        B=B,
        L=L,
        Df=Df,
        # Una zapata no cuadrada (p. ej. combinada) usa factores rectangulares.
        shape="rectangular" if abs(B - L) > 1e-6 else SHAPE_MAP[state.found_type],
        FS=state.FS,
        Nf=state.Nf,
        profile=profile,
        q_mode_undrained=state.bearing_undrained_q_mode,
        gamma_water=state.gamma_water,
    )
    meyerhof = meyerhof_bearing_capacity(
        c=cohesion,
        phi=phi,
        gamma=layer.gamma,
        gamma_sat=layer.gamma_sat,
        B=B,
        L=L,
        Df=Df,
        load_inclination=0.0,
        FS=state.FS,
        Nf=state.Nf,
        profile=profile,
        q_mode_undrained=state.bearing_undrained_q_mode,
        gamma_water=state.gamma_water,
    )
    selected = terzaghi if state.bearing_method == "Terzaghi" else meyerhof
    qa = selected["qa"]
    ratio = round(applied_pressure / qa, 4) if qa > 0 else 999.0
    status = "ok" if ratio <= 0.85 else ("warn" if ratio <= 1.0 else "fail")

    result = Footing(
        node_id=original.node_id,
        name=original.name,
        x=original.x,
        y=original.y,
        B=B,
        L=L,
        Pu=original.Pu,
        q_adm=qa,
        q_act=applied_pressure,
        ratio=ratio,
        status=status,
    )
    result.Df = Df
    result._terz = terzaghi
    result._meye = meyerhof
    return result


def calculate_capacity(payload: CapacityCalculation) -> dict:
    if state.grid is None:
        raise api_error(
            409,
            "There are no supports to design",
            "The server has no support layout, so there are no loads to calculate.",
            "In Supports, add at least one support with its load P and calculate again.",
        )
    if not state.soil_layers:
        raise missing_soil()
    active_nodes = state.grid.get_active_nodes()
    if not active_nodes:
        raise api_error(
            409,
            "No support has a load",
            f"Every support (total: {len(state.grid.get_nodes())}) has P = 0 kN or is excluded, so there is nothing to design.",
            "In Supports, enter a load P (kN) greater than 0 for at least one support.",
        )

    state.found_type = payload.found_type
    state.LB_ratio = payload.LB_ratio
    state.FS = payload.FS
    state.hz = payload.hz
    state.bearing_method = payload.bearing_method
    state.analysis_mode = payload.analysis_mode
    profile = SoilProfile(
        state.soil_layers,
        Nf=state.Nf,
        Df=state.Df,
        gamma_water=state.gamma_water,
    )
    shape = SHAPE_MAP[state.found_type]
    results = []

    for node in active_nodes:
        override = state.bc4_overrides.get(node.id, {})
        Df = get_ft_df(node.id)
        layer = profile.get_layer_at(Df)
        if layer is None:
            raise _no_layer_at(node.name, Df)
        if payload.analysis_mode == "total" and not (
            layer.phi_u is not None and layer.cu is not None
        ):
            raise _no_undrained_parameters(layer.name)
        phi, cohesion = layer.get_params(payload.analysis_mode)
        B = None if payload.redimensionar else override.get("B")
        if B is None:
            B = suggest_B(
                Pu=node.Pu,
                c=cohesion,
                phi=phi,
                gamma=layer.gamma,
                gamma_sat=layer.gamma_sat,
                Nf=state.Nf,
                Df=Df,
                shape=shape,
                LB=payload.LB_ratio,
                FS=payload.FS,
                incl=0.0,
                sw=(state.q_mode == "calc"),
                hz=payload.hz,
                profile=profile,
                gamma_water=state.gamma_water,
            )
        if B is None:
            # Antes se asignaba B = 1.20 m sin avisar: el cálculo se detiene y se informa.
            raise api_error(
                422,
                f"No footing size works for support {node.name}",
                f"Even a 20 m wide footing exceeds the bearing capacity. Data used: P = {node.Pu:.0f} kN, "
                f"Df = {Df:.2f} m, FS = {payload.FS:g}, layer {layer.name} under the base with "
                f"φ = {phi:g}° and c = {cohesion:g} kPa.",
                "Check the units of the load (kN) and cohesion (kPa). If they are correct, increase Df, "
                "place the footing on a stronger layer or reduce the load.",
            )
        L = (
            round(B * payload.LB_ratio, 3)
            if payload.redimensionar
            else override.get("L", round(B * payload.LB_ratio, 3))
        )
        base = Footing(
            node_id=node.id,
            name=node.name,
            x=node.x,
            y=node.y,
            B=B,
            L=L,
            Pu=node.Pu,
            q_adm=0.0,
            q_act=0.0,
            ratio=0.0,
            status="ok",
        )
        result = _make_capacity_footing(base, B, L, Df, profile)
        results.append(result)

        if override.get("df_manual", False):
            state.bc4_overrides[node.id] = {**override, "B": B, "L": L}
        else:
            state.bc4_overrides[node.id] = {
                key: value
                for key, value in {**override, "B": B, "L": L}.items()
                if key not in ("Df", "df_manual")
            }

    state.capacity_members = {footing.node_id: footing for footing in results}
    state.footing_groups = _valid_groups(state.footing_groups)
    absorbed = _absorb_covered()
    results = _assemble(results, state.footing_groups, profile)
    state.sizing_results = results
    state.bearing_results = results
    state.sizing_detail = []
    state.bulb_results = None
    state.settlement_results = []
    state.consolidation_results = []
    state.group_results = []
    state.group_consolidation_web_results = []
    state.group_distribution_results = []
    state.group_elastic_results = []
    state.group_total_results = []
    _clear_differential_results()
    # included: zapatas que entraron solas en una combinada, para avisarlo en pantalla.
    return {**serialize_capacity(results), "included": [display_name(nid) for nid in absorbed]}


# ── Zapatas combinadas ───────────────────────────────────────────────────────
# Una zapata combinada une varias zapatas individuales en una sola zapata
# rectangular centrada en la resultante de sus cargas (sin excentricidad, así la
# presión es uniforme) y lo bastante grande para cubrirlas a todas. Lleva la suma
# de las cargas. Su node_id es la unión de los ids, por ejemplo "A1+C1". Los grupos
# se guardan en state.footing_groups y se reaplican en cada cálculo de capacidad.

def _group_id(members: list[str]) -> str:
    return "+".join(members)


def _valid_groups(groups: list[list[str]]) -> list[list[str]]:
    """Deja en cada grupo las zapatas del cálculo actual (un apoyo sin carga no tiene).

    El grupo sigue mientras le queden al menos dos.
    """
    present = [[nid for nid in state.capacity_members if nid in group] for group in groups]
    return [group for group in present if len(group) >= 2]


def _profile() -> SoilProfile:
    return SoilProfile(
        state.soil_layers,
        Nf=state.Nf,
        Df=state.Df,
        gamma_water=state.gamma_water,
    )


def _footprint(members) -> tuple[float, float, float, float]:
    """Rectángulo (x0, x1, y0, y1) de la zapata que une las indicadas.

    Su centro es la resultante de las cargas de columna. Cada semilado llega hasta el
    borde más alejado de las zapatas individuales, para cubrirlas a todas.
    """
    parts = [state.capacity_members[nid] for nid in members]
    total = sum(f.Pu for f in parts)
    cx = sum(f.Pu * f.x for f in parts) / total
    cy = sum(f.Pu * f.y for f in parts) / total
    half_x = max(max(cx - (f.x - f.B / 2), (f.x + f.B / 2) - cx) for f in parts)
    half_y = max(max(cy - (f.y - f.L / 2), (f.y + f.L / 2) - cy) for f in parts)
    return cx - half_x, cx + half_x, cy - half_y, cy + half_y


def _with_intermediates(members: set[str]) -> set[str]:
    """Añade las zapatas que la combinada pisaría, por ejemplo las intermedias de una fila.

    Al sumarlas la combinada puede crecer, así que se repite hasta que no pise ninguna más.
    Una combinada ya existente entra completa.
    """
    grouped = {nid for group in state.footing_groups for nid in group}
    units = [list(group) for group in state.footing_groups]
    units += [[nid] for nid in state.capacity_members if nid not in grouped]
    members = set(members)
    added = True
    while added:
        added = False
        x0, x1, y0, y1 = _footprint(members)
        for unit in units:
            if set(unit) <= members:
                continue
            u0, u1, v0, v1 = _footprint(unit)
            if u0 < x1 - 1e-9 and u1 > x0 + 1e-9 and v0 < y1 - 1e-9 and v1 > y0 + 1e-9:
                members.update(unit)
                added = True
    return members


def _absorb_covered() -> list[str]:
    """Tras recalcular, cada combinada suma las zapatas que ahora pisa (y se une a otra si la alcanza).

    Pasa al mover apoyos, cambiar cargas o el suelo. Devuelve las zapatas que estaban sueltas
    y entraron en una combinada.
    """
    grouped_before = {nid for group in state.footing_groups for nid in group}
    changed = True
    while changed:
        changed = False
        for group in state.footing_groups:
            members = _with_intermediates(set(group))
            if members != set(group):
                others = [g for g in state.footing_groups if not set(g) & members]
                others.append([nid for nid in state.capacity_members if nid in members])
                state.footing_groups = others
                changed = True
                break
    grouped = {nid for group in state.footing_groups for nid in group}
    return [nid for nid in state.capacity_members if nid in grouped - grouped_before]


def _combined_footing(members: list[str], profile: SoilProfile) -> Footing:
    parts = [state.capacity_members[nid] for nid in members]
    x0, x1, y0, y1 = _footprint(members)
    B, L = x1 - x0, y1 - y0
    gid = _group_id(members)
    base = Footing(
        node_id=gid,
        name=display_name(gid),
        x=(x0 + x1) / 2,
        y=(y0 + y1) / 2,
        B=B,
        L=L,
        Pu=sum(f.Pu for f in parts),
        q_adm=0.0,
        q_act=0.0,
        ratio=0.0,
        status="ok",
    )
    Df = min(get_ft_df(nid) for nid in members)
    return _make_capacity_footing(base, B, L, Df, profile)


def _assemble(
    individual: list[Footing],
    groups: list[list[str]],
    profile: SoilProfile,
) -> list[Footing]:
    """Reemplaza cada grupo por su zapata combinada, en el orden de la grilla."""
    member_of = {nid: group for group in groups for nid in group}
    assembled: list[Footing] = []
    emitted: set[str] = set()
    for footing in individual:
        group = member_of.get(footing.node_id)
        if group is None:
            assembled.append(footing)
        elif _group_id(group) not in emitted:
            emitted.add(_group_id(group))
            assembled.append(_combined_footing(group, profile))
    return assembled


def _reset_downstream() -> None:
    state.bulb_results = None
    state.settlement_results = []
    state.consolidation_results = []
    state.group_results = []
    state.group_consolidation_web_results = []
    state.group_distribution_results = []
    state.group_elastic_results = []
    state.group_total_results = []
    _clear_differential_results()


def _recompute_with_groups(groups: list[list[str]]) -> dict:
    state.footing_groups = _valid_groups(groups)
    results = _assemble(list(state.capacity_members.values()), state.footing_groups, _profile())
    state.sizing_results = results
    state.bearing_results = results
    _reset_downstream()
    return serialize_capacity(results)


def set_footing_df(node_id: str, payload: FootingDfUpdate) -> dict:
    """Fija o quita el Df propio de un nodo. No requiere cálculo previo: el Df queda para el próximo cálculo."""
    if payload.manual and payload.Df is None:
        raise api_error(
            422,
            f"The foundation depth of {display_name(node_id)} is missing",
            "An own Df was requested but no value was received. Df must be greater than 0 m.",
            "Type the depth in metres (for example 1.50) in the Own Df field of that support.",
        )
    override = dict(state.bc4_overrides.get(node_id, {}))
    if payload.manual:
        override.update({"Df": payload.Df, "df_manual": True})
    else:
        override.pop("Df", None)
        override.pop("df_manual", None)
    state.bc4_overrides[node_id] = override
    return {
        "node_id": node_id,
        "Df": payload.Df if payload.manual else state.Df,
        "df_manual": payload.manual,
    }


def combine_footings(node_ids: list[str]) -> dict:
    if not state.capacity_members:
        raise missing_capacity("Combining footings")
    members: set[str] = set()
    for nid in dict.fromkeys(node_ids):
        group = next((g for g in state.footing_groups if _group_id(g) == nid), None)
        if group is not None:
            members.update(group)
        elif nid in state.capacity_members:
            members.add(nid)
        else:
            raise _footing_not_found(nid)
    if len(members) < 2:
        raise api_error(
            422,
            "Select at least two footings to combine",
            f"Only {len(members)} footing was received, and a combined footing joins two or more.",
            "In the Capacity table, tick two or more footings and press Combine selected.",
        )
    members = _with_intermediates(members)
    ordered = [nid for nid in state.capacity_members if nid in members]
    groups = [g for g in state.footing_groups if not set(g) & members]
    groups.append(ordered)
    return _recompute_with_groups(groups)


def separate_footings(node_ids: list[str]) -> dict:
    if not state.capacity_members:
        raise missing_capacity("Separating footings")
    selected = set(node_ids)
    groups = [g for g in state.footing_groups if _group_id(g) not in selected]
    if len(groups) == len(state.footing_groups):
        raise api_error(
            422,
            "There is nothing to separate",
            f"None of the selected footings ({', '.join(map(display_name, node_ids))}) is a combined footing.",
            "Tick a combined footing (its name contains +, for example A1+A2) and press Separate.",
        )
    return _recompute_with_groups(groups)


def update_capacity_footing(
    node_id: str,
    payload: CapacityFootingUpdate,
) -> dict:
    if not state.soil_layers:
        raise missing_soil()
    index = next(
        (i for i, item in enumerate(state.sizing_results) if item.node_id == node_id),
        None,
    )
    if index is None:
        raise _footing_not_found(node_id)
    profile = SoilProfile(
        state.soil_layers,
        Nf=state.Nf,
        Df=state.Df,
        gamma_water=state.gamma_water,
    )
    original = state.sizing_results[index]
    df = payload.Df if payload.Df is not None else get_ft_df(node_id)
    if payload.manual is False:
        df = state.Df
    result = _make_capacity_footing(original, payload.B, payload.L, df, profile)
    state.sizing_results[index] = result
    # Mantener la zapata individual al día, para que una combinación posterior use este Df.
    if node_id in state.capacity_members:
        state.capacity_members[node_id] = result
    state.bearing_results = list(state.sizing_results)
    state.bulb_results = None
    state.settlement_results = []
    state.consolidation_results = []
    state.group_results = []
    state.group_consolidation_web_results = []
    state.group_distribution_results = []
    state.group_elastic_results = []
    state.group_total_results = []
    _clear_differential_results()

    override = state.bc4_overrides.get(node_id, {})
    manual = payload.manual if payload.manual is not None else abs(df - state.Df) > 1e-9
    if manual:
        state.bc4_overrides[node_id] = {
            **override,
            "B": payload.B,
            "L": payload.L,
            "Df": df,
            "df_manual": True,
        }
    else:
        state.bc4_overrides[node_id] = {
            key: value
            for key, value in {**override, "B": payload.B, "L": payload.L}.items()
            if key not in ("Df", "df_manual")
        }

    return serialize_capacity(state.sizing_results)
