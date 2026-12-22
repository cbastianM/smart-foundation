"""Esquemas JSON de la API web."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class GridCreate(BaseModel):
    nx: int = Field(3, ge=2, le=20)
    ny: int = Field(3, ge=2, le=20)
    dx: list[float]
    dy: list[float]


class GridCoordinatePoint(BaseModel):
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)
    Pu: float = Field(0.0, ge=0.0)
    disabled: bool = False
    # Df propio del apoyo; None = usa el Df global. Si no se envía, se conserva el anterior.
    own_Df: float | None = Field(None, gt=0.0)
    # Nombre propio del apoyo y de su zapata; None = el automático (A1, A2…).
    # Si no se envía, se conserva el anterior.
    name: str | None = None
    # Id que tenía el apoyo antes de este cambio (None si es nuevo), para conservar las
    # zapatas combinadas aunque se mueva. Si no se envía, se reconoce por su posición.
    previous_id: str | None = None


class NodeName(BaseModel):
    name: str | None = None


class GridFromCoordinates(BaseModel):
    points: list[GridCoordinatePoint] = Field(min_length=1, max_length=400)
    mode: Literal["group", "single"] = "group"


class NodeUpdate(BaseModel):
    Pu: float = Field(0.0, ge=0.0)
    disabled: bool | None = None


class SoilLayerInput(BaseModel):
    name: str = "Estrato"
    soil_type: str = "Arena"
    uscs_code: str = ""
    z_top: float = Field(0.0, ge=0.0)
    z_bot: float = Field(gt=0.0)
    gamma: float = Field(gt=0.0)
    gamma_sat: float = Field(gt=0.0)
    phi: float = Field(ge=0.0)
    c: float = Field(0.0, ge=0.0)
    E: float = Field(20000.0, gt=0.0)
    nu: float = Field(0.3, ge=0.0, lt=0.5)
    Cc: float = Field(0.1, ge=0.0)
    Cs: float = Field(0.02, ge=0.0)
    e0: float = Field(0.7, ge=0.0)
    OCR_val: float = Field(1.0, gt=0.0)
    cv: float | None = Field(None, gt=0.0)
    phi_u: float | None = Field(None, ge=0.0)
    cu: float | None = Field(None, ge=0.0)


class SoilProfileUpdate(BaseModel):
    layers: list[SoilLayerInput]
    Nf: float = Field(9999.0, ge=0.0)
    Df: float = Field(1.5, gt=0.0)
    gamma_water: float = Field(9.81, gt=0.0)
    q_mode: Literal["calc", "bruto"] = "calc"


class WorkspaceModelUpdate(BaseModel):
    points: list[GridCoordinatePoint] = Field(default_factory=list, max_length=400)
    mode: Literal["group", "single"] = "group"
    soil: SoilProfileUpdate


class CapacityCalculation(BaseModel):
    found_type: Literal[
        "Zapata aislada cuadrada",
        "Zapata aislada rectangular",
    ] = "Zapata aislada cuadrada"
    LB_ratio: float = Field(1.0, gt=0.0, le=5.0)
    FS: float = Field(3.0, gt=0.0, le=20.0)
    hz: float = Field(0.5, ge=0.0, le=5.0)
    bearing_method: Literal["Terzaghi", "Meyerhof"] = "Meyerhof"
    analysis_mode: Literal["drained", "total"] = "drained"
    redimensionar: bool = False


class CapacityFootingUpdate(BaseModel):
    B: float = Field(gt=0.0, le=20.0)
    L: float = Field(gt=0.0, le=50.0)
    Df: float | None = Field(None, gt=0.0)
    # True: Df propio (individual). False: Df global. None: individual solo si Df difiere del global.
    manual: bool | None = None


class FootingDfUpdate(BaseModel):
    Df: float | None = Field(None, gt=0.0)
    manual: bool


class FootingSelection(BaseModel):
    node_ids: list[str] = Field(min_length=1, max_length=400)


class BulbCalculation(BaseModel):
    node_id: str
    combined: bool = False
    section_node_ids: list[str] = Field(default_factory=list, max_length=2)
    section_direction: Literal["auto", "x", "y"] = "auto"
    section_coordinate: float | None = Field(None, ge=-100000.0, le=100000.0)
    z_max: float = Field(8.0, gt=0.1, le=40.0)
    threshold: float = Field(0.1, gt=0.0, le=1.0)
    nx_mesh: int = Field(160, ge=20, le=200)
    nz_mesh: int = Field(160, ge=20, le=200)
    nx_zap: int = Field(40, ge=5, le=80)
    ny_zap: int = Field(40, ge=5, le=80)


class SettlementCalculation(BaseModel):
    location: Literal["centro", "esquina"] = "centro"
    elastic_overburden_mode: Literal["total", "efectivo"] = "efectivo"
    threshold: float = Field(0.10, gt=0.0, le=0.5)
    criterio: Literal["clasico", "geoestatico", "nB"] = "clasico"
    nB: float = Field(5.0, ge=0.5, le=20.0)
    max_H: float = Field(3.0, ge=0.01, le=10.0)


class GroupCalculation(SettlementCalculation):
    pass


class DifferentialCalculation(BaseModel):
    mode: Literal["simple", "grupo"] = "simple"
    preset: Literal["marcos", "muros", "sensibles", "custom"] = "marcos"
    inverse: int = Field(500, ge=50, le=5000)


class ProjectLoad(BaseModel):
    data: dict


class ExportCalculation(BaseModel):
    include_capacity: bool = True
    include_elastic: bool = True
    include_consolidation: bool = True
    include_total: bool = True
    include_group: bool = True
    include_differential: bool = True
