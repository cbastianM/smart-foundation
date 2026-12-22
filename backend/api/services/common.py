"""Helpers compartidos: serialización y limpieza de resultados dependientes."""
from __future__ import annotations

from backend.domain.models import Footing, Grid, Node
from backend.domain.state import state


def _clear_differential_results() -> None:
    state.differential_simple = {}
    state.differential_grupo = {}


def _clear_grid_dependent_results() -> None:
    state.bc4_overrides = {}
    state.sizing_results = []
    state.sizing_detail = []
    state.footing_groups = []
    state.capacity_members = {}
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


def custom_name(node: Node) -> str | None:
    """Nombre propio del apoyo, o None si lleva el automático (A1, o A1-2 si A1 está ocupado)."""
    suffix = node.name[len(node.id) + 1:]
    automatic = node.name == node.id or (node.name.startswith(f"{node.id}-") and suffix.isdigit())
    return None if automatic else node.name


def display_name(node_id: str) -> str:
    """Nombre visible de un apoyo o zapata. En una combinada ("A1+A2") une los de sus miembros."""
    names = {node.id: node.name for node in state.grid.get_nodes()} if state.grid else {}
    return "+".join(names.get(member, member) for member in str(node_id).split("+"))


def apply_node_names() -> None:
    """Copia los nombres de los apoyos a todas las zapatas ya calculadas."""
    footings = list(state.capacity_members.values()) + list(state.sizing_results) + list(state.bearing_results)
    for results in (
        state.sizing_detail, state.settlement_results, state.consolidation_results,
        state.group_results, state.group_consolidation_web_results,
        state.group_distribution_results, state.group_elastic_results, state.group_total_results,
    ):
        for item in results:
            if not isinstance(item, dict):
                continue
            footing = item.get("footing")
            if isinstance(footing, Footing):
                footings.append(footing)
            elif isinstance(footing, dict) and footing.get("node_id"):
                footing["name"] = display_name(footing["node_id"])
            if "name" in item and item.get("node_id"):
                item["name"] = display_name(item["node_id"])
    for footing in footings:
        footing.name = display_name(footing.node_id)


def serialize_footing(footing: Footing) -> dict:
    terzaghi = getattr(footing, "_terz", {})
    meyerhof = getattr(footing, "_meye", {})
    return {
        "node_id": footing.node_id,
        "name": footing.name,
        "x": footing.x,
        "y": footing.y,
        "B": footing.B,
        "L": footing.L,
        "Df": getattr(footing, "Df", state.Df),
        "df_manual": bool(state.bc4_overrides.get(footing.node_id, {}).get("df_manual", False)),
        "Pu": footing.Pu,
        "q_act": footing.q_act,
        "q_adm": footing.q_adm,
        "ratio": footing.ratio,
        "status": footing.status,
        "terzaghi": terzaghi,
        "meyerhof": meyerhof,
    }


def serialize_capacity(footings: list[Footing]) -> dict:
    items = [serialize_footing(footing) for footing in footings]
    return {
        "footings": items,
        "summary": {
            "count": len(items),
            "ok": sum(item["status"] == "ok" for item in items),
            "warn": sum(item["status"] == "warn" for item in items),
            "fail": sum(item["status"] == "fail" for item in items),
            "method": state.bearing_method,
        },
    }


def serialize_grid(grid: Grid | None) -> dict | None:
    if grid is None:
        return None
    return {
        "nx": grid.nx,
        "ny": grid.ny,
        "dx": list(grid.dx),
        "dy": list(grid.dy),
        "x0": getattr(grid, "origin_x", 0.0),
        "y0": getattr(grid, "origin_y", 0.0),
        "mode": getattr(grid, "mode", "group"),
        "nodes": [
            {
                "id": node.id,
                "name": node.name,
                "custom_name": custom_name(node),
                "x": node.x,
                "y": node.y,
                "active": node.active,
                "Pu": node.Pu,
                "disabled": node.disabled,
                "extra": node in grid.extra_nodes,
                "own_Df": (
                    state.bc4_overrides.get(node.id, {}).get("Df")
                    if state.bc4_overrides.get(node.id, {}).get("df_manual", False)
                    else None
                ),
            }
            for node in grid.get_nodes()
        ],
    }
