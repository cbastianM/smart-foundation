"""Bulbos de presión Boussinesq (individual, par y grupo)."""
from __future__ import annotations

import math
import numpy as np
from backend.api.errors import api_error, missing_capacity, need_two_footings
from backend.api.schemas import BulbCalculation
from backend.api.services.common import display_name
from backend.calculations.geotecnia import boussinesq_mesh, boussinesq_profile, find_influence_depth
from backend.domain.models import Footing
from backend.domain.state import state


def _combined_boussinesq_sources(footings: list[Footing], pressures: list[float],
                                x_origin: float, y_section: float,
                                nx: int, ny: int, angle: float = 0.0
                                ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    source_x, source_y, source_load = [], [], []
    cosine, sine = math.cos(angle), math.sin(angle)
    for footing, pressure in zip(footings, pressures):
        x_coords = np.linspace(footing.x - footing.L / 2, footing.x + footing.L / 2, nx)
        y_coords = np.linspace(footing.y - footing.B / 2, footing.y + footing.B / 2, ny)
        global_x, global_y = np.meshgrid(x_coords, y_coords)
        dx, dy = global_x - x_origin, global_y - y_section
        grid_x = dx * cosine + dy * sine
        grid_y = -dx * sine + dy * cosine
        point_count = nx * ny
        source_x.append(grid_x.ravel())
        source_y.append(grid_y.ravel())
        source_load.append(np.full(point_count, pressure * footing.L * footing.B / point_count))
    return np.concatenate(source_x), np.concatenate(source_y), np.concatenate(source_load)


def _boussinesq_sources_mesh(mesh_x: np.ndarray, mesh_z: np.ndarray,
                             source_x: np.ndarray, source_y: np.ndarray,
                             source_load: np.ndarray) -> np.ndarray:
    observation_x = mesh_x.ravel()
    observation_z = mesh_z.ravel()
    sigma = np.zeros_like(observation_x, dtype=float)
    z_cubed = observation_z ** 3
    for start in range(0, len(source_x), 128):
        end = start + 128
        horizontal = observation_x[:, None] - source_x[None, start:end]
        distance_squared = horizontal ** 2 + source_y[None, start:end] ** 2 + observation_z[:, None] ** 2
        sigma += (3.0 * z_cubed / (2.0 * math.pi)) * np.sum(
            source_load[None, start:end] / distance_squared ** 2.5, axis=1
        )
    return sigma.reshape(mesh_x.shape)


def calculate_bulb(payload: BulbCalculation) -> dict:
    between = bool(payload.section_node_ids)
    if between and (len(payload.section_node_ids) != 2 or len(set(payload.section_node_ids)) != 2):
        raise api_error(
            422,
            "A section needs two different footings",
            "The pressure section between footings is drawn along the line that joins two of them.",
            "Choose two different footings.",
        )
    if between:
        selected_ids = set(payload.section_node_ids)
        footings = [item for item in state.sizing_results if item.node_id in selected_ids]
        if len(footings) != 2:
            raise missing_capacity("The pressure bulb of the selected footings")
        footings.sort(key=lambda item: payload.section_node_ids.index(item.node_id))
    elif payload.combined:
        footings = list(state.sizing_results)
        if len(footings) < 2:
            raise need_two_footings("The combined pressure bulb", len(footings))
    else:
        footing = next((item for item in state.sizing_results if item.node_id == payload.node_id), None)
        if footing is None:
            raise missing_capacity(f"The pressure bulb of footing {display_name(payload.node_id)}")
        footings = [footing]

    q_values = [item.q_act if item.q_act > 0 else 100.0 for item in footings]
    areas = [item.B * item.L for item in footings]
    loads = [pressure * area for pressure, area in zip(q_values, areas)]
    total_load = sum(loads)
    q_reference = total_load / max(sum(areas), 1e-12)
    angle = 0.0
    if between:
        first, second = footings
        x_origin = (first.x + second.x) / 2
        y_section = (first.y + second.y) / 2
        angle = math.atan2(second.y - first.y, second.x - first.x)
    elif payload.combined:
        x_origin = sum(item.x * load for item, load in zip(footings, loads)) / max(total_load, 1e-12)
        y_order = sorted(zip((item.y for item in footings), loads), key=lambda entry: entry[0])
        cumulative, y_section = 0.0, y_order[-1][0]
        for y_value, load in y_order:
            cumulative += load
            if cumulative >= total_load / 2:
                y_section = y_value
                break
    else:
        footing = footings[0]
        x_origin, y_section = footing.x, footing.y

    # Auto keeps the existing cut: along L for one footing and the combined
    # X section, or through the selected pair. Explicit X/Y cuts let the user
    # inspect the transverse direction and move the plane across the plan.
    if payload.section_direction == "x":
        angle = 0.0
    elif payload.section_direction == "y":
        angle = math.pi / 2

    if payload.section_coordinate is not None:
        if abs(math.cos(angle)) >= abs(math.sin(angle)):
            y_section = payload.section_coordinate
        else:
            x_origin = payload.section_coordinate

    cosine, sine = math.cos(angle), math.sin(angle)
    x_centers = [
        (item.x - x_origin) * cosine + (item.y - y_section) * sine
        for item in footings
    ]
    projected = [
        abs(cosine) * item.L / 2 + abs(sine) * item.B / 2
        for item in footings
    ]
    margin = 2.5 * max(max(item.B, item.L) for item in footings)
    x_min = min(center - half for center, half in zip(x_centers, projected)) - margin
    x_max = max(center + half for center, half in zip(x_centers, projected)) + margin
    x_values = np.linspace(x_min, x_max, payload.nx_mesh)
    if not (payload.combined or between):
        # Keep a symmetric view around an isolated footing while retaining
        # the selected orientation and section offset.
        half_x = max(footings[0].B, footings[0].L) * 2.5
        x_values = np.linspace(-half_x, half_x, payload.nx_mesh)
    z_values = np.linspace(0.1, payload.z_max, payload.nz_mesh)
    mesh_x, mesh_z = np.meshgrid(x_values, z_values)
    if payload.combined or between or payload.section_direction == "y" or payload.section_coordinate is not None:
        profile_z = np.linspace(0.05, payload.z_max, 200)
        profile_x = np.zeros((len(profile_z), 1), dtype=float)
        profile_mesh_z = profile_z[:, None]
        sources_x, sources_y, source_loads = _combined_boussinesq_sources(
            footings, q_values, x_origin, y_section, payload.nx_zap, payload.ny_zap,
            angle=angle,
        )
        sigma = _boussinesq_sources_mesh(mesh_x, mesh_z, sources_x, sources_y, source_loads)
        profile_sigma = _boussinesq_sources_mesh(
            profile_x, profile_mesh_z, sources_x, sources_y, source_loads
        )[:, 0]
        crossings = np.flatnonzero(profile_sigma <= q_reference * payload.threshold)
        z_influence = float(profile_z[crossings[0]]) if len(crossings) else payload.z_max
    else:
        footing = footings[0]
        q_reference = q_values[0]
        sigma = boussinesq_mesh(mesh_x, mesh_z, footing.B, footing.L, q_reference, cx=0.0, cy=0.0, nx=payload.nx_zap, ny=payload.ny_zap)
        profile_z, profile_sigma = boussinesq_profile(footing.B, footing.L, q_reference, z_max=payload.z_max, nz=200, nx=payload.nx_zap, ny=payload.ny_zap)
        z_influence = find_influence_depth(footing, q_reference, threshold=payload.threshold, z_max=payload.z_max, nx=payload.nx_zap, ny=payload.ny_zap)

    cosine, sine = math.cos(angle), math.sin(angle)
    footing_markers = [
        {"node_id": item.node_id, "name": item.name,
         "center_x": (item.x - x_origin) * cosine + (item.y - y_section) * sine,
         "center_y": -(item.x - x_origin) * sine + (item.y - y_section) * cosine,
         "B": item.B, "L": item.L,
         "section_length": abs(cosine) * item.L + abs(sine) * item.B,
         "q_applied": pressure,
         "on_section": abs(-(item.x - x_origin) * sine + (item.y - y_section) * cosine)
             <= abs(sine) * item.L / 2 + abs(cosine) * item.B / 2}
        for item, pressure in zip(footings, q_values)
    ]

    result = {
        "node_id": "combined" if payload.combined else footings[0].node_id,
        "combined": payload.combined,
        "between": between,
        "section_node_ids": list(payload.section_node_ids),
        "section_angle": angle,
        "section_direction": payload.section_direction,
        "section_coordinate": (
            float(y_section) if abs(math.cos(angle)) >= abs(math.sin(angle))
            else float(x_origin)
        ),
        "footing_count": len(footings),
        "footings": footing_markers,
        "x_origin": x_origin,
        "section_y": y_section,
        "B": footings[0].B,
        "L": footings[0].L,
        "q_applied": q_reference,
        "total_service_load_kN": sum(float(item.Pu) for item in footings),
        "z_max": payload.z_max,
        "threshold": payload.threshold,
        "z_influence": z_influence,
        "x": x_values.tolist(),
        "z": z_values.tolist(),
        "sigma": sigma.tolist(),
        "profile_z": profile_z.tolist(),
        "profile_sigma": profile_sigma.tolist(),
        "max_sigma": float(np.max(sigma)),
    }
    state.bulb_results = {
        "node_id": result["node_id"],
        "z_influence": z_influence,
        "max_sigma": result["max_sigma"],
        "combined": payload.combined,
        "between": between,
        "section_node_ids": list(payload.section_node_ids),
    }
    return result
