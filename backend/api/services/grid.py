"""Geometría y cargas de la grilla de apoyos."""
from __future__ import annotations

from backend.api.errors import api_error, check_positions
from backend.api.schemas import GridFromCoordinates, GridCreate, NodeName, NodeUpdate
from backend.domain.models import Grid, Node, _axis_letter
from backend.domain.state import state
from backend.api.services.common import (
    _clear_differential_results,
    _clear_grid_dependent_results,
    apply_node_names,
    custom_name,
    serialize_grid,
)

MAX_NAME = 20


def _clean_name(raw: str | None) -> str | None:
    """Nombre propio válido, o None para usar el automático."""
    name = (raw or "").strip()
    if not name:
        return None
    if len(name) > MAX_NAME or "+" in name or name.startswith("="):
        raise api_error(
            422,
            f"The name \"{name}\" cannot be used",
            f"A footing name can have up to {MAX_NAME} characters. The sign + is reserved for combined "
            "footings (for example A1+A2), and a name cannot start with =.",
            "Type a shorter name without those signs, or leave it empty to use the automatic one.",
        )
    return name


def _assign_names(nodes: list[Node], custom: dict[str, str]) -> None:
    """Pone a cada nodo su nombre propio, o el automático (su id). Los nombres no se repiten."""
    used: dict[str, str] = {}
    for node in nodes:
        name = custom.get(node.id)
        if name is None:
            continue
        if name.casefold() in used:
            raise api_error(
                422,
                f"The name \"{name}\" is repeated",
                "Two supports have the same name, so their results could not be told apart.",
                "Give each support a different name in the Supports table.",
            )
        used[name.casefold()] = node.id
        node.name = name
    for node in nodes:
        if node.id in custom:
            continue
        # El automático puede coincidir con un nombre propio de otro apoyo: se le añade un número.
        name, number = node.id, 2
        while name.casefold() in used:
            name, number = f"{node.id}-{number}", number + 1
        used[name.casefold()] = node.id
        node.name = name



def create_grid(payload: GridCreate) -> dict:
    for axis, count, spacings in (("X", payload.nx, payload.dx), ("Y", payload.ny, payload.dy)):
        if len(spacings) != count - 1:
            raise api_error(
                422,
                f"Wrong number of {axis} spacings",
                f"{count} axes in {axis} need {count - 1} spacing values, but {len(spacings)} were received.",
                f"Enter exactly {count - 1} spacings for {axis}.",
            )
    if any(value <= 0 for value in payload.dx + payload.dy):
        raise api_error(
            422,
            "Axis spacings must be positive",
            "At least one spacing is zero or negative, which would place two axes on top of each other.",
            "Enter spacings greater than 0 m.",
        )

    state.grid = Grid(payload.nx, payload.ny, payload.dx, payload.dy)
    _clear_grid_dependent_results()
    return serialize_grid(state.grid)


def _keep_groups(grid: Grid, sent: dict) -> list[list[str]]:
    """Las zapatas combinadas con los ids de la nueva grilla.

    Cada apoyo se reconoce por el id que tenía (o por su posición). Una combinada
    sigue mientras conserve al menos dos de sus apoyos.
    """
    if state.grid is None or not state.footing_groups:
        return []
    old_ids = {(round(node.x, 6), round(node.y, 6)): node.id for node in state.grid.get_nodes()}
    new_ids: dict[str, str] = {}
    for node in grid.nodes:
        key = (node.x, node.y)
        point = sent[key]
        fields_sent = getattr(point, "model_fields_set", getattr(point, "__fields_set__", set()))
        before = point.previous_id if "previous_id" in fields_sent else old_ids.get(key)
        if before is not None:
            new_ids.setdefault(before, node.id)
    order = [node.id for node in grid.nodes]
    groups = [
        sorted((new_ids[member] for member in group if member in new_ids), key=order.index)
        for group in state.footing_groups
    ]
    return [group for group in groups if len(group) >= 2]


def create_grid_from_coordinates(payload: GridFromCoordinates) -> dict:
    if payload.mode == "single" and len(payload.points) != 1:
        raise api_error(
            422,
            "Single footing mode accepts one support",
            f"{len(payload.points)} supports were received in single footing mode.",
            "Keep only one support, or use group mode.",
        )
    check_positions(payload.points)

    points = [
        {"x": round(point.x, 6), "y": round(point.y, 6), "Pu": float(point.Pu), "disabled": point.disabled}
        for point in payload.points
    ]
    x_values = sorted({point["x"] for point in points})
    y_values = sorted({point["y"] for point in points})

    dx = [round(x_values[index] - x_values[index - 1], 6) for index in range(1, len(x_values))]
    dy = [round(y_values[index] - y_values[index - 1], 6) for index in range(1, len(y_values))]
    grid = Grid(len(x_values), len(y_values), dx, dy)
    grid.origin_x = x_values[0]
    grid.origin_y = y_values[0]
    grid.mode = payload.mode
    grid.nodes = []
    x_index = {value: index for index, value in enumerate(x_values)}
    y_index = {value: index for index, value in enumerate(y_values)}
    for point in sorted(points, key=lambda item: (item["y"], item["x"])):
        row, column = y_index[point["y"]], x_index[point["x"]]
        node_id = f"{_axis_letter(row)}{column + 1}"
        grid.nodes.append(Node(
            id=node_id,
            name=node_id,
            x=point["x"],
            y=point["y"],
            active=point["Pu"] > 0,
            Pu=point["Pu"],
            disabled=point["disabled"],
        ))

    # Los Df propios pertenecen a los apoyos: se recuerdan antes de limpiar la grilla anterior.
    previous_df = {}
    if state.grid is not None:
        for node in state.grid.get_nodes():
            override = state.bc4_overrides.get(node.id, {})
            if override.get("df_manual", False):
                previous_df[(round(node.x, 6), round(node.y, 6))] = override.get("Df")
    sent = {(round(point.x, 6), round(point.y, 6)): point for point in payload.points}

    # Igual los nombres propios: viajan con el apoyo aunque cambie su id.
    previous_names = {}
    if state.grid is not None:
        for node in state.grid.get_nodes():
            if custom_name(node):
                previous_names[(round(node.x, 6), round(node.y, 6))] = node.name
    custom = {}
    for node in grid.nodes:
        key = (node.x, node.y)
        point = sent[key]
        fields_sent = getattr(point, "model_fields_set", getattr(point, "__fields_set__", set()))
        name = _clean_name(point.name if "name" in fields_sent else previous_names.get(key))
        if name:
            custom[node.id] = name
    _assign_names(grid.nodes, custom)

    groups = _keep_groups(grid, sent)

    state.grid = grid
    _clear_grid_dependent_results()
    state.footing_groups = groups
    for node in grid.nodes:
        key = (node.x, node.y)
        point = sent[key]
        fields_sent = getattr(point, "model_fields_set", getattr(point, "__fields_set__", set()))
        own_df = point.own_Df if "own_Df" in fields_sent else previous_df.get(key)
        if own_df is not None:
            state.bc4_overrides[node.id] = {"Df": own_df, "df_manual": True}
    return serialize_grid(grid)


def update_node(node_id: str, payload: NodeUpdate) -> dict:
    if state.grid is None:
        raise api_error(
            409,
            "There are no supports yet",
            "The server has no support layout.",
            "Add the supports and calculate the bearing capacity first.",
        )
    node = next(
        (item for item in state.grid.get_nodes() if item.id == node_id),
        None,
    )
    if node is None:
        raise api_error(
            404,
            f"Support {node_id} does not exist",
            "The support layout changed after this screen was shown.",
            "Reload the page and try again.",
        )
    node.Pu = payload.Pu
    node.active = payload.Pu > 0
    if payload.disabled is not None:
        node.disabled = payload.disabled
    state.sizing_results = []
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
    return serialize_grid(state.grid)


def rename_node(node_id: str, payload: NodeName) -> dict:
    """Cambia el nombre de un apoyo y de su zapata. No borra ningún resultado."""
    nodes = state.grid.get_nodes() if state.grid else []
    node = next((item for item in nodes if item.id == node_id), None)
    if node is None:
        raise api_error(
            404,
            f"Support {node_id} does not exist",
            "The support layout changed after this screen was shown.",
            "Reload the page and try again.",
        )
    custom = {item.id: custom_name(item) for item in nodes if custom_name(item)}
    custom.pop(node_id, None)
    name = _clean_name(payload.name)
    if name and name != node_id:
        custom[node_id] = name
    _assign_names(nodes, custom)
    apply_node_names()
    return serialize_grid(state.grid)


def clear_grid() -> None:
    state.grid = None
    state.bc4_overrides = {}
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
