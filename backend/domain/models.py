"""
models.py — Clases de datos del proyecto
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional


# ─── GRILLA ──────────────────────────────────────────────────────────────────

def _axis_letter(j: int) -> str:
    """0 → A, 1 → B, … 25 → Z, 26 → AA, …"""
    result = ""
    j += 1
    while j > 0:
        j, r = divmod(j - 1, 26)
        result = chr(65 + r) + result
    return result


@dataclass
class Node:
    id: str          # e.g. "A1"
    name: str        # nombre libre
    x: float
    y: float
    active: bool = False
    Pu: float = 0.0
    disabled: bool = False  # True = inhabilitado manualmente; excluido de cálculos

    def __post_init__(self):
        if self.Pu > 0:
            self.active = True


class Grid:
    def __init__(self, nx: int, ny: int, dx: list[float], dy: list[float]):
        self.nx = nx
        self.ny = ny
        self.dx = list(dx)           # n_dx = nx-1 separaciones en X
        self.dy = list(dy)           # n_dy = ny-1 separaciones en Y
        self.origin_x = 0.0
        self.origin_y = 0.0
        self.mode = "group"
        self.nodes: list[Node] = []
        self.extra_nodes: list[Node] = []       # S40 — nodos libres fuera de la grilla
        self._extra_refs: dict[str, str] = {}   # S40 — node_id → ref_node_id
        self._build()

    def _build(self):
        xs = [self.origin_x]
        for d in self.dx:
            xs.append(xs[-1] + d)
        ys = [self.origin_y]
        for d in self.dy:
            ys.append(ys[-1] + d)
        self.nodes = []
        for j, y in enumerate(ys):
            for i, x in enumerate(xs):
                nid = f"{_axis_letter(j)}{i+1}"
                self.nodes.append(Node(id=nid, name=nid, x=x, y=y))

    def get_active_nodes(self) -> list[Node]:
        return [n for n in self.get_nodes()
                if n.active and n.Pu > 0 and not n.disabled]

    def get_nodes(self) -> list[Node]:
        return self.nodes + self.extra_nodes

    def set_load(self, node_id: str, Pu: float):
        for n in self.get_nodes():
            if n.id == node_id:
                n.Pu = Pu
                n.active = Pu > 0
                return

    # ── Nodos libres (S40) ────────────────────────────────────────────────────

    def _next_extra_id(self) -> str:
        """Genera el siguiente ID secuencial: L1, L2, L3…"""
        existing = {n.id for n in self.extra_nodes}
        i = 1
        while f"L{i}" in existing:
            i += 1
        return f"L{i}"

    def add_extra_node(self, ref_node_id: str,
                       dx: float, dy: float) -> "Node | None":
        """
        Agrega un nodo libre en posición (ref.x + dx, ref.y + dy).
        Retorna el Node creado, o None si ref_node_id no existe.
        dx positivo → derecha; dy positivo → arriba.
        """
        ref = next((n for n in self.get_nodes() if n.id == ref_node_id), None)
        if ref is None:
            return None
        nid  = self._next_extra_id()
        node = Node(id=nid, name=nid,
                    x=round(ref.x + dx, 6),
                    y=round(ref.y + dy, 6))
        self.extra_nodes.append(node)
        self._extra_refs[nid] = ref_node_id
        return node

    def _add_extra_node_with_id(self, node_id: str, ref_node_id: str,
                                 x: float, y: float) -> "Node":
        """Para deserialización: agrega un nodo libre con ID específico."""
        node = Node(id=node_id, name=node_id, x=x, y=y)
        self.extra_nodes.append(node)
        self._extra_refs[node_id] = ref_node_id
        return node

    def remove_extra_node(self, node_id: str):
        """Elimina un nodo libre por ID."""
        self.extra_nodes = [n for n in self.extra_nodes if n.id != node_id]
        self._extra_refs.pop(node_id, None)

    def get_ref_node_id(self, extra_node_id: str) -> "str | None":
        """Retorna el ID del nodo de referencia de un nodo libre."""
        return self._extra_refs.get(extra_node_id)


# ─── PERFIL DE SUELO ─────────────────────────────────────────────────────────

@dataclass
class SoilLayer:
    name: str
    soil_type: str       # Familia USCS: "Arena", "Arcilla", "Limo", "Grava", "Roca", "otro"
    z_top: float
    z_bot: float
    gamma: float         # kN/m³ natural
    gamma_sat: float     # kN/m³ saturado
    phi: float           # ° fricción
    c: float             # kPa cohesión
    E: float = 20000.0   # kPa módulo elástico drenado  (E')
    nu: float = 0.3      # coeficiente de Poisson drenado (nu')
    Cc: float = 0.1
    Cs: float = 0.02
    e0: float = 0.7
    OCR_val: float = 1.0
    # Coeficiente de consolidación — para cálculo de tiempo (S29)
    # None = no ingresado → se usa valor típico por tipo de suelo en M06
    cv: float | None = None      # m²/año  coeficiente de consolidación vertical

    # Código USCS completo — e.g. "GW", "SP-SM", "CL", "MH", etc.
    # "" = no especificado (retrocompatible). Se usa para determinar consolidabilidad.
    uscs_code: str = ""

    # Parámetros en condición total (no drenada) — opcionales
    # None = no ingresado por el usuario
    phi_u: float | None = None   # ° fricción total (UU/CU)
    cu:    float | None = None   # kPa cohesión total (su)

    @property
    def is_consolidable(self) -> bool:
        """
        True si el suelo experimenta consolidación primaria significativa.
        El tipo USCS es el único condicionante (S31):
          - Consolidable: Arcilla (CL, CH, CI, CE, MH, OH, Pt y variantes mixtas
            con sufijo C/M que implican plasticidad o compresibilidad).
          - Consolidable: Limo de alta compresibilidad (MH, ML con plasticidad apreciable).
          - NO consolidable: Arena (SW, SP, SM, SC), Grava (GW, GP, GM, GC), Roca.
        Regla simplificada: familia soil_type en {"Arcilla", "Limo"} → consolidable;
        los demás no. Si uscs_code está presente se aplica la regla USCS detallada.
        """
        # Regla USCS detallada (prevalece si hay código)
        if self.uscs_code:
            code = self.uscs_code.upper().strip()
            # Siempre consolidables
            if code in {"CH", "CL", "CI", "CE", "MH", "OL", "OH", "PT",
                        "CL-ML", "CH-MH"}:
                return True
            # ML: limo de baja plasticidad — consolidable (moderado)
            if code == "ML":
                return True
            # Mixtos SM-SC, SP-SC etc. con componente cohesivo/limo → consolidable
            if any(x in code for x in ("-C", "-M", "SC", "SM")) and \
               any(x in code for x in ("C", "M")):
                # Solo si la parte dominante es C o M
                pass  # se decide por familia abajo
            # Arena y Grava: no consolidables por defecto.
            # Excepción: sufijo C (GC, SC, GW-GC, GP-GC, SW-SC, SP-SC)
            # → contienen finos arcillosos → consolidan (caso frontera).
            if code[0] in ("G", "S"):
                if len(code) >= 2 and code[-1] == "C":
                    return True   # caso frontera: granular con arcilla
                return False
            # Si empieza con C o M → consolidable
            if code[0] in ("C", "M", "O"):
                return True
        # Fallback: familia
        return self.soil_type in {"Arcilla", "Limo"}

    @property
    def consolidation_note(self) -> str:
        """
        Retorna una nota de advertencia cuando el suelo es un caso frontera
        consolidable: suelo granular (Arena/Grava) con finos arcillosos
        (GC, SC, GW-GC, GP-GC, SW-SC, SP-SC).
        Retorna cadena vacía si no aplica.
        """
        if self.uscs_code:
            code = self.uscs_code.upper().strip()
            if code[0] in ("G", "S") and len(code) >= 2 and code[-1] == "C":
                familia = "Arena" if code[0] == "S" else "Grava"
                return (
                    f"Caso frontera: {familia} con finos arcillosos ({code}). "
                    f"Consolida, pero con menor magnitud que arcillas puras. "
                    f"Se recomienda verificar con ensayo de consolidación (ASTM D2435)."
                )
        return ""

    @property
    def thickness(self) -> float:
        return self.z_bot - self.z_top

    @property
    def analysis_mode(self) -> str:
        """
        Indica qué análisis están disponibles para este estrato:
          "drained"   — solo parámetros efectivos (phi, c)
          "total"     — solo parámetros totales (phi_u, cu)
          "both"      — ambos conjuntos disponibles
        """
        has_eff   = True   # phi y c siempre existen (pueden ser 0)
        has_total = (self.phi_u is not None) and (self.cu is not None)
        if has_eff and has_total:
            return "both"
        if has_total:
            return "total"
        return "drained"

    def get_params(self, mode: str = "drained") -> tuple[float, float]:
        """
        Retorna (phi, c) para el modo solicitado.
        mode: "drained" | "total"
        Si el modo solicitado no está disponible, usa el disponible.
        """
        if mode == "total" and self.phi_u is not None and self.cu is not None:
            return self.phi_u, self.cu
        return self.phi, self.c

    def to_dict(self) -> dict:
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, d: dict) -> "SoilLayer":
        return cls(**{k: v for k, v in d.items()
                      if k in cls.__dataclass_fields__})


class SoilProfile:
    GAMMA_W = 9.81   # fallback histórico — usar gamma_water de instancia (S49)

    def __init__(self, layers: list[SoilLayer], Nf: float = 9999.0, Df: float = 1.5,
                 gamma_water: float | None = None):
        self.layers = sorted(layers, key=lambda l: l.z_top)
        self.Nf = Nf
        self.Df = Df
        # gamma_water configurable por instancia (S49) — si no se pasa,
        # cae al atributo de clase GAMMA_W (9.81, comportamiento histórico).
        # tab_capacidad.py construye SoilProfile pasando state.gamma_water.
        self.gamma_water = gamma_water if gamma_water is not None else self.GAMMA_W

    def get_layer_at(self, z: float) -> Optional[SoilLayer]:
        """
        Estrato que queda inmediatamente BAJO la profundidad z. En la frontera
        entre dos estratos devuelve el inferior (el que soporta una zapata
        desplantada en esa cota). En el fondo del perfil, o más abajo,
        devuelve el último estrato.
        """
        for layer in self.layers:
            if layer.z_top - 1e-9 <= z < layer.z_bot - 1e-9:
                return layer
        if self.layers and z >= self.layers[-1].z_bot - 1e-9:
            return self.layers[-1]
        return None

    def sigma_v(self, z: float) -> float:
        sv = 0.0
        for layer in self.layers:
            if layer.z_top >= z:
                break
            z_bot = min(layer.z_bot, z)
            sv += layer.gamma * (z_bot - layer.z_top)
        return round(sv, 3)

    def sigma_v_eff(self, z: float) -> float:
        sv = 0.0
        for layer in self.layers:
            if layer.z_top >= z:
                break
            z_bot = min(layer.z_bot, z)
            dz = z_bot - layer.z_top
            z_mid = (layer.z_top + z_bot) / 2
            if self.Nf < 9000 and z_mid > self.Nf:
                g_eff = layer.gamma_sat - self.gamma_water
            else:
                g_eff = layer.gamma
            sv += g_eff * dz
        return round(sv, 3)

    def OCR(self, z: float) -> float:
        layer = self.get_layer_at(z)
        return layer.OCR_val if layer else 1.0


# ─── ZAPATA ──────────────────────────────────────────────────────────────────

@dataclass
class Footing:
    node_id: str
    name: str
    x: float
    y: float
    B: float
    L: float
    Pu: float
    q_adm: float
    q_act: float
    ratio: float
    status: str   # "ok" | "warn" | "fail"
