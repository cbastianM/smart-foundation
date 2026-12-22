"""
geotecnia.py — Cálculos geotécnicos: Terzaghi, Meyerhof, NF, Boussinesq
"""
from __future__ import annotations
import math
import numpy as np
from scipy.optimize import brentq
from backend.domain.models import SoilProfile, SoilLayer, Footing


GAMMA_W = 9.81

def bedrock_limit() -> float | None:
    """
    Profundidad absoluta (m desde superficie) del estrato incompresible
    definido en Módulo 02, o None si no está activo (S54).

    Se lee de forma perezosa desde state para que un cambio en M02 aplique
    inmediatamente a todos los motores sin tener que propagar el valor por
    la firma de cada función.
    """
    try:
        from backend.domain.state import state as _st
    except Exception:
        return None
    if not getattr(_st, "bedrock_on", False):
        return None
    try:
        z = float(getattr(_st, "bedrock_depth", 0.0))
    except (TypeError, ValueError):
        return None
    return z if z > 0 else None


def clamp_z_inf_abs(z_inf_abs: float, Df: float) -> float:
    """
    Trunca una profundidad de influencia ABSOLUTA al límite incompresible.

    Si el criterio entrega z_inf_abs = 8 m y el límite está en 5 m, devuelve
    5 m. Nunca devuelve un valor por debajo de Df (una zapata desplantada más
    abajo del límite conserva un espesor nulo de suelo compresible, no
    negativo).
    """
    lim = bedrock_limit()
    if lim is None:
        return z_inf_abs
    return max(min(z_inf_abs, lim), Df)


def clamp_z_inf_abs_info(z_inf_abs: float, Df: float) -> tuple[float, dict]:
    """
    Igual que clamp_z_inf_abs(), pero devuelve además el diagnóstico del
    truncamiento para que la UI y las memorias puedan avisar (S54).

    Retorna
    -------
    (z_inf_abs_efectivo, info) donde info tiene:
        bedrock_on   : bool  — hay límite incompresible definido
        bedrock_z    : float | None — profundidad del límite (m abs.)
        z_inf_raw    : float — z_inf_abs que dio el criterio, SIN truncar
        z_inf_efect  : float — el que realmente se usó
        truncado     : bool  — True si el criterio superó el límite
    """
    lim = bedrock_limit()
    info = {"bedrock_on": lim is not None, "bedrock_z": lim,
            "z_inf_raw": round(z_inf_abs, 3),
            "z_inf_efect": round(z_inf_abs, 3), "truncado": False}
    if lim is None:
        return z_inf_abs, info
    z_ef = max(min(z_inf_abs, lim), Df)
    info["z_inf_efect"] = round(z_ef, 3)
    info["truncado"]    = z_inf_abs > lim + 1e-6
    return z_ef, info


def merge_bedrock_infos(infos: list) -> dict:
    """
    Resume una lista de diagnósticos clamp_z_inf_abs_info() (uno por zapata
    de un grupo) en un solo dict para el resultado del motor:

        bedrock_on, bedrock_z, truncado (alguna zapata),
        n_truncadas, z_inf_raw_max (el mayor z_inf sin truncar del grupo)
    """
    if not infos:
        return {"bedrock_on": False, "bedrock_z": None, "truncado": False,
                "n_truncadas": 0, "z_inf_raw_max": 0.0}
    trunc = [d for d in infos if d.get("truncado")]
    return {
        "bedrock_on":    bool(infos[0].get("bedrock_on")),
        "bedrock_z":     infos[0].get("bedrock_z"),
        "truncado":      bool(trunc),
        "n_truncadas":   len(trunc),
        "z_inf_raw_max": round(max(d.get("z_inf_raw", 0.0) for d in infos), 3),
    }


"""
Parámetros elásticos por capa — sin sustituciones silenciosas (S54)
══════════════════════════════════════════════════════════════════════════════
Hasta S53 el motor reemplazaba calladamente cualquier μs fuera de [0.05, 0.499]
por 0.30 y cualquier Es ≤ 0 por 20000 kPa: el número usado en el cálculo no era
el de la tabla del estrato y no había forma de notarlo.

Ahora:
  · μs = 0 es un valor VÁLIDO y se respeta tal cual. Es el que se usa para
    simular condición edométrica (deformación lateral impedida): con μs = 0 el
    factor (1−μs²) de la ecuación de Das vale 1.0 y el Es ingresado actúa como
    módulo confinado. El rango admisible es 0 ≤ μs < 0.5 (μs = 0.5 es la
    singularidad incompresible: 1−2μs = 0).
  · Si un valor sí es inadmisible (μs negativo o ≥ 0.5, Es ≤ 0) se sigue
    usando un valor de respaldo para no romper el cálculo, PERO queda
    registrado en la lista `avisos` que el motor devuelve en el resultado y
    que la UI muestra al usuario.
"""

MU_FALLBACK = 0.30
ES_FALLBACK = 20000.0


def layer_mu(layer, avisos: list | None = None) -> float:
    """μs de la capa, respetando 0 ≤ μs < 0.5. Registra aviso si se sustituye."""
    nu = getattr(layer, "nu", MU_FALLBACK)
    try:
        nu = float(nu)
    except (TypeError, ValueError):
        nu = None
    if nu is not None and 0.0 <= nu < 0.5:
        return nu
    if avisos is not None:
        avisos.append(
            f"{getattr(layer, 'name', '?')}: μs = {nu} fuera del rango "
            f"admisible 0 ≤ μs < 0.5 — se usó {MU_FALLBACK:.2f}")
    return MU_FALLBACK


def layer_Es(layer, avisos: list | None = None) -> float:
    """Es de la capa (kPa). Registra aviso si hay que sustituirlo."""
    E = getattr(layer, "E", 0.0)
    try:
        E = float(E)
    except (TypeError, ValueError):
        E = 0.0
    if E > 0:
        return E
    if avisos is not None:
        avisos.append(
            f"{getattr(layer, 'name', '?')}: Es = {E} no es positivo — "
            f"se usó {ES_FALLBACK:.0f} kPa")
    return ES_FALLBACK


def _dedup_avisos(avisos: list) -> list:
    """Quita repetidos conservando el orden (una capa se recorre varias veces)."""
    vistos, out = set(), []
    for a in avisos or []:
        if a not in vistos:
            vistos.add(a)
            out.append(a)
    return out


def _is_consolidable(layer) -> bool:
    """Verifica si una capa consolida. Usa is_consolidable si existe, sino fallback."""
    try:
        return layer.is_consolidable
    except AttributeError:
        return getattr(layer, "soil_type", "") in {"Arcilla", "Limo"}


# ─── FACTORES DE CAPACIDAD ───────────────────────────────────────────────────

def bearing_capacity_factors(phi: float) -> dict:
    phi_r = math.radians(phi)
    if phi == 0:
        # Meyerhof/Prandtl: Nc=5.14, Nq=1.0, Nγ=0
        # Terzaghi sobreescribe Nc=5.7 internamente en su función
        Nq = 1.0; Nc = 5.14; Ng = 0.0
    else:
        Nq = math.exp(math.pi * math.tan(phi_r)) * math.tan(math.radians(45 + phi / 2)) ** 2
        Nc = (Nq - 1) / math.tan(phi_r)
        Ng = 2 * (Nq + 1) * math.tan(phi_r)
    return {"Nq": Nq, "Nc": Nc, "Ng": Ng}


# ─── NIVEL FREÁTICO ───────────────────────────────────────────────────────────

def q_overburden(profile, Df: float, gamma_water: float = GAMMA_W) -> float:
    """
    Presión geostática vertical EFECTIVA en z=Df (análisis drenado).
    Integra capa por capa con NF real: usa γ' bajo el nivel freático.

    gamma_water: peso unitario del agua (kN/m³) usado en γ' = γsat − γw.
    Default GAMMA_W=9.81 (histórico); pasar state.gamma_water=10.0 para
    replicar la convención de GEO5 (ver state.py, S49).
    """
    if profile is None or not profile.layers:
        return 0.0

    Nf = profile.Nf
    q  = 0.0
    for layer in sorted(profile.layers, key=lambda l: l.z_top):
        if layer.z_top >= Df:
            break
        z0 = layer.z_top
        z1 = min(layer.z_bot, Df)
        dz = z1 - z0
        if dz <= 0:
            continue
        if Nf >= 9000 or Nf >= z1:
            q += layer.gamma * dz
        elif Nf <= z0:
            q += (layer.gamma_sat - gamma_water) * dz
        else:
            dz_seco = Nf - z0
            dz_sum  = z1 - Nf
            q += layer.gamma * dz_seco + (layer.gamma_sat - gamma_water) * dz_sum

    return round(q, 3)


def q_total_overburden(profile, Df: float) -> float:
    """
    Presión geostática vertical TOTAL en z=Df (análisis no drenado).
    Usa siempre pesos totales (γ natural o γsat según posición NF),
    sin restar presión de poros. El agua contribuye al confinamiento
    inicial en el análisis de esfuerzos totales.
    """
    if profile is None or not profile.layers:
        return 0.0

    Nf = profile.Nf  # b-03: extraer Nf una sola vez, fuera del bucle
    q = 0.0
    for layer in sorted(profile.layers, key=lambda l: l.z_top):
        if layer.z_top >= Df:
            break
        z0 = layer.z_top
        z1 = min(layer.z_bot, Df)
        dz = z1 - z0
        if dz <= 0:
            continue
        # Usar γsat si la zona está bajo el NF, γ natural si está sobre él
        if Nf >= 9000 or Nf >= z1:
            q += layer.gamma * dz
        elif Nf <= z0:
            q += layer.gamma_sat * dz   # peso total saturado (sin restar γw)
        else:
            q += layer.gamma * (Nf - z0) + layer.gamma_sat * (z1 - Nf)

    return round(q, 3)


def q_overburden_by_mode(profile, Df: float, mode: str = "total") -> float:
    """
    Selector único de convención de esfuerzo geostático para netting de q0
    del módulo Elástico (S47).
    mode: "total" → q_total_overburden()  |  "efectivo" → q_overburden()
    Único punto que debe llamarse desde tab_asentamientos.py (Elástico y
    Optimizar) para evitar que ambos subtabs diverjan por implementaciones
    copiadas a mano.
    """
    if mode == "efectivo":
        return q_overburden(profile, Df)
    return q_total_overburden(profile, Df)




def gamma_promedio_relleno(profile, hz: float, Df: float,
                           gamma_fallback: float = 18.0) -> float:
    """
    γ promedio ponderado del suelo de relleno al lado de la zapata,
    desde la superficie (z=0) hasta la cara superior de la zapata (z = Df - hz).

    hz = espesor total de la zapata (losa + pedestal).
    El relleno que contribuye al peso propio es el suelo que queda
    al costado de la zapata, no encima de ella.

    Usa γ natural sobre el NF y γ_sat bajo el NF. Si no hay NF
    (Nf >= 9000) usa siempre γ natural.

    Si profile es None o el intervalo es nulo,
    devuelve gamma_fallback (18.0 kN/m³ por omisión).
    """
    if profile is None or not profile.layers:
        return gamma_fallback

    z_top_zapata = Df - hz          # cara superior de la zapata
    dz_total     = z_top_zapata     # desde z=0 hasta z=Df-hz

    if dz_total <= 1e-6:
        return gamma_fallback

    Nf   = profile.Nf
    acum = 0.0
    for layer in sorted(profile.layers, key=lambda l: l.z_top):
        z0 = max(layer.z_top, 0.0)
        z1 = min(layer.z_bot, z_top_zapata)
        dz = z1 - z0
        if dz <= 0:
            continue
        if Nf >= 9000 or Nf >= z1:
            acum += layer.gamma * dz
        elif Nf <= z0:
            acum += layer.gamma_sat * dz
        else:
            dz_seco = Nf - z0
            dz_sat  = z1 - Nf
            acum += layer.gamma * dz_seco + layer.gamma_sat * dz_sat

    if acum <= 0:
        return gamma_fallback
    return round(acum / dz_total, 4)


def wt_case(Nf: float, Df: float, B: float) -> dict:
    """Determina el caso de nivel freático (Das, 3 casos)."""
    if Nf >= 9000:
        return {"case": 3, "desc": "Sin nivel freático — suelo seco", "d": 9999}
    if Nf <= Df:
        D1 = Nf; D2 = Df - Nf
        return {"case": 1, "desc": "NF sobre la base (Caso I)", "D1": D1, "D2": D2, "d": 0}
    d = Nf - Df
    if d <= B:
        return {"case": 2, "desc": f"NF bajo la base, d={d:.2f} m ≤ B (Caso II)", "d": d}
    return {"case": 3, "desc": f"NF profundo, d={d:.2f} m > B (Caso III)", "d": d}


def wt_corrections(Nf, Df, B, gamma, gamma_sat,
                   gamma_water=GAMMA_W, profile=None,
                   phi=None, q_mode_undrained="efectivo") -> dict:
    """
    Correcciones por nivel freático.
    - phi=0  (condición total/no drenada): convención configurable —
        q_mode_undrained="efectivo" (default, S48): qs = q_overburden(),
            replica la convención de GEO5 (esfuerzo geostático EFECTIVO
            también en el término de sobrecarga del análisis "sin drenar";
            ver GEO5 Manual, Standard Analysis §Undrained y verificación
            empírica en los cuatro casos de estudio Benítez & Gómez 2026).
        q_mode_undrained="total": qs = q_total_overburden() — comportamiento
            histórico de CimentApp anterior a S48, sin restar presión de poros.
    - phi>0  (condición drenada):          qs = pesos EFECTIVOS (q_overburden).
      Sin cambios — ya coincide con GEO5 en este caso.
    Si no se pasa profile, fallback legado con gamma*Df.
    """
    caso    = wt_case(Nf, Df, B)
    g_prime = gamma_sat - gamma_water
    cn      = caso["case"]

    # ── Sobrecarga q en la base de la zapata ─────────────────────────────
    if profile is not None:
        if phi == 0:
            # Condición no drenada — convención seleccionable (S48).
            if q_mode_undrained == "total":
                # Esfuerzo total: sin restar presión de poros (legado pre-S48)
                q = q_total_overburden(profile, Df)
            else:
                # Esfuerzo efectivo (default): replica la convención de GEO5
                q = q_overburden(profile, Df, gamma_water=gamma_water)
        else:
            # Condición drenada: usa pesos efectivos (sin cambios, ya coincide con GEO5)
            q = q_overburden(profile, Df, gamma_water=gamma_water)
    else:
        # Fallback legado
        if cn == 1:
            D1, D2 = caso["D1"], caso["D2"]
            q = D1 * gamma + D2 * g_prime
        else:
            q = gamma * Df

    # ── γ̄ bajo la zapata (para el término de peso propio del suelo) ──────
    if cn == 1:
        gamma_bar = g_prime
    elif cn == 2:
        d = caso["d"]
        gamma_bar = g_prime + (d / B) * (gamma - g_prime)
    else:
        gamma_bar = gamma

    return {"q": round(q, 3), "gamma_bar": round(gamma_bar, 3),
            "gamma_prime": round(g_prime, 3), "caso": caso}


# ─── FACTORES DE TERZAGHI (originales) ──────────────────────────────────────

# Tabla 3.1 Das/Kumbhojkar (1993) — Nc, Nq y Nγ exactos de Terzaghi para phi 0-50°
# Los tres factores se obtienen por interpolacion lineal de esta tabla.
_NC_TABLE = {
     0:   5.70,  1:   6.00,  2:   6.30,  3:   6.62,  4:   6.97,
     5:   7.34,  6:   7.73,  7:   8.15,  8:   8.60,  9:   9.09,
    10:   9.61, 11:  10.16, 12:  10.76, 13:  11.41, 14:  12.11,
    15:  12.86, 16:  13.68, 17:  14.60, 18:  15.12, 19:  16.56,
    20:  17.69, 21:  18.92, 22:  20.27, 23:  21.75, 24:  23.36,
    25:  25.13, 26:  27.09, 27:  29.24, 28:  31.61, 29:  34.24,
    30:  37.16, 31:  40.41, 32:  44.04, 33:  48.09, 34:  52.64,
    35:  57.75, 36:  63.53, 37:  70.01, 38:  77.50, 39:  85.97,
    40:  95.66, 41: 106.81, 42: 119.67, 43: 134.58, 44: 151.95,
    45: 172.28, 46: 196.22, 47: 224.55, 48: 258.28, 49: 298.71,
    50: 347.50,
}

_NQ_TABLE = {
     0:   1.00,  1:   1.10,  2:   1.22,  3:   1.35,  4:   1.49,
     5:   1.64,  6:   1.81,  7:   2.00,  8:   2.21,  9:   2.44,
    10:   2.69, 11:   2.98, 12:   3.29, 13:   3.63, 14:   4.02,
    15:   4.45, 16:   4.92, 17:   5.45, 18:   6.04, 19:   6.70,
    20:   7.44, 21:   8.26, 22:   9.19, 23:  10.23, 24:  11.40,
    25:  12.72, 26:  14.21, 27:  15.90, 28:  17.81, 29:  19.98,
    30:  22.46, 31:  25.28, 32:  28.52, 33:  32.23, 34:  36.50,
    35:  41.44, 36:  47.16, 37:  53.80, 38:  61.55, 39:  70.61,
    40:  81.27, 41:  93.85, 42: 108.75, 43: 126.50, 44: 147.74,
    45: 173.28, 46: 204.19, 47: 241.80, 48: 287.85, 49: 344.63,
    50: 415.14,
}

_NG_TABLE = {
     0:    0.00,  1:    0.01,  2:    0.04,  3:    0.06,  4:    0.10,
     5:    0.14,  6:    0.20,  7:    0.27,  8:    0.35,  9:    0.44,
    10:    0.56, 11:    0.69, 12:    0.85, 13:    1.04, 14:    1.26,
    15:    1.52, 16:    1.82, 17:    2.18, 18:    2.59, 19:    3.07,
    20:    3.64, 21:    4.31, 22:    5.09, 23:    6.00, 24:    7.08,
    25:    8.34, 26:    9.84, 27:   11.60, 28:   13.70, 29:   16.18,
    30:   19.13, 31:   22.65, 32:   26.87, 33:   31.94, 34:   38.04,
    35:   45.41, 36:   54.36, 37:   65.27, 38:   78.61, 39:   95.03,
    40:  115.31, 41:  140.51, 42:  171.99, 43:  211.56, 44:  261.60,
    45:  325.34, 46:  407.11, 47:  512.84, 48:  650.67, 49:  831.99,
    50: 1072.80,
}


def _interp_factor(table: dict, phi_deg: float) -> float:
    """
    Interpolacion lineal de un factor de capacidad de carga a partir de
    una tabla Das/Kumbhojkar (1993). phi_deg puede ser no entero.
    Rango valido: 0 a 50 grados.
    """
    phi_deg = max(0.0, min(50.0, phi_deg))
    lo = int(phi_deg)
    hi = lo + 1
    if hi > 50:
        return table[50]
    if phi_deg == lo:
        return table[lo]
    t = phi_deg - lo
    return table[lo] + t * (table[hi] - table[lo])


def _interp_ng(phi_deg: float) -> float:
    """Acceso directo a Ng — mantiene compatibilidad con llamadas existentes."""
    return _interp_factor(_NG_TABLE, phi_deg)


def _terzaghi_factors(phi: float) -> dict:
    """
    Factores de capacidad de carga de Terzaghi (Das, Tabla 3.1 / Kumbhojkar 1993).
    Los tres factores se obtienen por interpolacion lineal de tabla:

        Nc — Tabla 3.1 Das/Kumbhojkar (1993)
        Nq — Tabla 3.1 Das/Kumbhojkar (1993)
        Ng — Tabla 3.1 Das/Kumbhojkar (1993)

    Para phi=0: Nc=5.70, Nq=1.00, Ng=0.00  (Terzaghi, 1943)
    Rango valido: 0 a 50 grados.
    """
    Nc = _interp_factor(_NC_TABLE, phi)
    Nq = _interp_factor(_NQ_TABLE, phi)
    Ng = _interp_factor(_NG_TABLE, phi)
    return {"Nq": Nq, "Nc": Nc, "Ng": Ng}


# ─── TERZAGHI ────────────────────────────────────────────────────────────────

def terzaghi_bearing_capacity(c, phi, gamma, gamma_sat, B, Df,
                               shape="cuadrada", FS=3.0, Nf=9999.0,
                               profile=None, L=None,
                               q_mode_undrained="efectivo",
                               gamma_water=GAMMA_W) -> dict:
    """
    Capacidad de carga de Terzaghi con factores ORIGINALES (Das, Cap. 3):
        Nq = e^[2(3pi/4-phi/2)tanphi] / [2cos²(45+phi/2)]
        Nc = cot(phi)·(Nq-1)      [phi=0: Nc=5.7]
        Ng = 0.5·(Kpy/cos²phi-1)·tanphi   [interpolado de tabla Das 3.4]

    Factores de forma (Das Cap.3, Tabla 3.4):
        Cuadrada/circular : sc=1.3, sg=0.8/0.6  (Terzaghi originales)
        Rectangular       : sc=1+0.3*(B/L), sg=1-0.2*(B/L), sq=1.0
        Corrida           : sc=sq=sg=1.0
    L: lado mayor (requerido para shape='rectangular').

    q_mode_undrained: convención de esfuerzo para el término de sobrecarga q
    cuando phi=0 (condición no drenada). "efectivo" (default, S48) replica
    la convención de GEO5; "total" reproduce el comportamiento histórico de
    CimentApp anterior a S48. Sin efecto cuando phi>0 (drenada, sin cambios).

    gamma_water: peso unitario del agua (kN/m³) usado en γ' = γsat − γw en
    todo cálculo de esfuerzo efectivo (S49). Default GAMMA_W=9.81; pasar
    state.gamma_water (10.0 para replicar GEO5) desde la UI.
    Ver wt_corrections() para el detalle completo.
    """
    f  = _terzaghi_factors(phi)
    Nc, Nq, Ng = f["Nc"], f["Nq"], f["Ng"]

    # Normalizar L
    if L is None or L <= 0:
        L = B
    # B es siempre el lado corto: una zapata más larga en X que en Y se gira.
    if L < B:
        B, L = L, B

    sc = sq = sg = 1.0
    if shape == "cuadrada":
        sc = 1.3; sg = 0.8
    elif shape == "circular":
        sc = 1.3; sg = 0.6
    elif shape == "rectangular":
        # Das Cap.3, Ec. 3.32
        BL = B / L if L > 0 else 1.0
        sc = 1.0 + 0.3 * BL
        sg = 1.0 - 0.2 * BL
        sq = 1.0
    elif shape == "corrida":
        sc = sq = sg = 1.0

    wt = wt_corrections(Nf, Df, B, gamma, gamma_sat, gamma_water=gamma_water,
                         profile=profile, phi=phi,
                         q_mode_undrained=q_mode_undrained)
    q, gb = wt["q"], wt["gamma_bar"]

    qu   = sc*c*Nc + sq*q*Nq + sg*0.5*gb*B*Ng
    qnet = qu - q
    qa   = qu / FS

    return {"method": "Terzaghi", "qu": round(qu,2), "qnet": round(qnet,2), "qa": round(qa,2),
            "Nc": round(Nc,3), "Nq": round(Nq,3), "Ng": round(Ng,3),
            "sc": round(sc,3), "sq": round(sq,3), "sg": round(sg,3),
            "q_sobrecar": round(q,2), "gamma_bar": round(gb,2),
            "wt_case": wt["caso"]["case"], "wt_desc": wt["caso"]["desc"], "FS": FS, "B": B,
            "q_mode_undrained": q_mode_undrained if phi == 0 else None,
            "gamma_water": gamma_water}


# ─── MEYERHOF ────────────────────────────────────────────────────────────────

def meyerhof_bearing_capacity(c, phi, gamma, gamma_sat, B, L, Df,
                               load_inclination=0.0, FS=3.0, Nf=9999.0,
                               profile=None,
                               q_mode_undrained="efectivo",
                               gamma_water=GAMMA_W) -> dict:
    """
    q_mode_undrained: convención de esfuerzo para el término de sobrecarga q
    cuando phi=0 (condición no drenada). "efectivo" (default, S48) replica
    la convención de GEO5; "total" reproduce el comportamiento histórico de
    CimentApp anterior a S48. Sin efecto cuando phi>0 (drenada, sin cambios).

    gamma_water: peso unitario del agua (kN/m³) usado en γ' = γsat − γw en
    todo cálculo de esfuerzo efectivo (S49). Default GAMMA_W=9.81; pasar
    state.gamma_water (10.0 para replicar GEO5) desde la UI.
    Ver wt_corrections() para el detalle completo.
    """
    f = bearing_capacity_factors(phi)
    Nc, Nq, Ng = f["Nc"], f["Nq"], f["Ng"]
    phi_r = math.radians(phi)
    # B es siempre el lado corto (factores de forma, profundidad y término Nγ).
    if 0 < L < B:
        B, L = L, B
    BL = B / L if L > 0 else 1.0

    # Factores de forma — Fcs = 1 + (B/L)·(Nq/Nc) siempre (phi=0 y phi>0)
    Fcs = 1 + (B/L) * (Nq/Nc) if Nc > 0 else 1.0
    Fqs = 1 + BL*math.tan(phi_r) if phi > 0 else 1.0
    Fgs = max(1 - 0.4*BL, 0.0)

    # Factores de profundidad
    k = Df / B if B > 0 else 0.0
    if phi == 0:
        # Condición total (no drenada) — Meyerhof: Fcd = 1 + 0.4·(Df/B)
        Fcd = 1.0 + 0.4 * k
        Fqd = 1.0
        Fgd = 1.0
    else:
        # Condición drenada (φ>0) — Hansen
        if k <= 1:
            Fqd = 1 + 2 * math.tan(phi_r) * (1 - math.sin(phi_r))**2 * k
        else:
            Fqd = 1 + 2 * math.tan(phi_r) * (1 - math.sin(phi_r))**2 * math.atan(k)
        Fcd = Fqd - (1 - Fqd) / (Nc * math.tan(phi_r))
        Fgd = 1.0

    # Factores de inclinación
    beta = load_inclination if phi > 0 else 0.0   # inclinación no aplica en φ=0
    if phi == 0:
        Fci = Fqi = (1 - beta/90)**2 if beta < 90 else 0.0
        Fgi = 0.0
    else:
        Fci = Fqi = (1 - beta/90)**2
        Fgi = (1 - beta/phi)**2 if phi > 0 else 0.0

    wt = wt_corrections(Nf, Df, B, gamma, gamma_sat, gamma_water=gamma_water,
                         profile=profile, phi=phi,
                         q_mode_undrained=q_mode_undrained)
    q, gb = wt["q"], wt["gamma_bar"]

    qu   = c*Nc*Fcs*Fcd*Fci + q*Nq*Fqs*Fqd*Fqi + 0.5*gb*B*Ng*Fgs*Fgd*Fgi
    qnet = qu - q
    qa   = qu / FS

    return {"method": "Meyerhof", "qu": round(qu,2), "qnet": round(qnet,2), "qa": round(qa,2),
            "Nc": round(Nc,3), "Nq": round(Nq,3), "Ng": round(Ng,3),
            "Fcs": round(Fcs,4), "Fqs": round(Fqs,4), "Fgs": round(Fgs,4),
            "Fcd": round(Fcd,4), "Fqd": round(Fqd,4), "Fgd": round(Fgd,4),
            "Fci": round(Fci,4), "Fqi": round(Fqi,4), "Fgi": round(Fgi,4),
            "q_sobrecar": round(q,2), "gamma_bar": round(gb,2),
            "wt_case": wt["caso"]["case"], "wt_desc": wt["caso"]["desc"],
            "beta_deg": beta, "FS": FS, "B": B, "L": L,
            "q_mode_undrained": q_mode_undrained if phi == 0 else None,
            "gamma_water": gamma_water}


# ─── DIMENSIONADO DE ZAPATA ──────────────────────────────────────────────────

def size_footing(Pu, q_adm, LB_ratio=1.0, rounding=0.05,
                 gamma_conc=24.0, hz=0.50, include_selfweight=True, Df=1.5,
                 profile=None) -> dict:
    if q_adm <= 0 or Pu <= 0:
        return {"B": 0.0, "L": 0.0, "A": 0.0, "q_act": 0.0, "converged": False}

    # γ real del relleno entre hz y Df según estratigrafía (fallback 18.0)
    g_relleno = gamma_promedio_relleno(profile, hz, Df)

    def residual(B):
        L = B * LB_ratio
        A = B * L
        if include_selfweight:
            W = gamma_conc*A*hz + max(0.0, g_relleno*A*(Df-hz))
            Ptot = Pu + W
        else:
            Ptot = Pu
        return Ptot/A - q_adm

    try:
        r0 = residual(0.3)
        r1 = residual(20.0)
        if r0 <= 0:   B_calc = 0.3
        elif r1 >= 0: B_calc = 20.0
        else:         B_calc = brentq(residual, 0.3, 20.0, xtol=1e-6)
    except Exception:
        B_calc = math.sqrt(Pu / q_adm)

    if rounding > 0:
        B_adopt = math.ceil(B_calc / rounding) * rounding
        L_adopt = math.ceil((B_calc * LB_ratio) / rounding) * rounding
    else:
        B_adopt = round(B_calc, 3)
        L_adopt = round(B_calc * LB_ratio, 3)

    A_adopt = B_adopt * L_adopt
    if include_selfweight:
        W = gamma_conc*A_adopt*hz + max(0.0, g_relleno*A_adopt*(Df-hz))
        Ptot = Pu + W
    else:
        Ptot = Pu
    q_act = round(Ptot / A_adopt, 2)

    return {"B_calc": round(B_calc,4), "B": round(B_adopt,3), "L": round(L_adopt,3),
            "A": round(A_adopt,3), "q_act": q_act, "q_adm": round(q_adm,2),
            "ratio": round(q_act/q_adm,4) if q_adm>0 else 999, "converged": True}


def suggest_B(Pu, c, phi, gamma, gamma_sat, Nf, Df, shape, LB, FS, incl,
              sw=True, hz=0.5, rounding=0.05, profile=None,
              gamma_water=GAMMA_W) -> float | None:
    """Búsqueda binaria del B mínimo que cumple ambos métodos.

    gamma_water: peso unitario del agua (kN/m³), S49. Default GAMMA_W=9.81;
    pasar state.gamma_water desde la UI para mantener consistencia con el
    resto del cálculo de capacidad de carga.
    """
    g_relleno = gamma_promedio_relleno(profile, hz, Df)

    def _check(B):
        L = B * LB
        A = B * L
        Ptot = (Pu + 24.0*A*hz + max(0, g_relleno*A*(Df-hz))) if sw else Pu
        qap = Ptot / A if A > 0 else 9999
        t = terzaghi_bearing_capacity(c=c, phi=phi, gamma=gamma, gamma_sat=gamma_sat,
                                       B=B, L=L, Df=Df, shape=shape, FS=FS, Nf=Nf,
                                       profile=profile, gamma_water=gamma_water)
        m = meyerhof_bearing_capacity(c=c, phi=phi, gamma=gamma, gamma_sat=gamma_sat,
                                       B=B, L=L, Df=Df, load_inclination=incl, FS=FS,
                                       Nf=Nf, profile=profile, gamma_water=gamma_water)
        return qap <= min(t["qa"], m["qa"])

    lo, hi = 0.3, 20.0
    if _check(lo): return lo
    if not _check(hi): return None
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if _check(mid): hi = mid
        else: lo = mid
        if hi - lo < 0.001: break
    B_sug = math.ceil(hi / rounding) * rounding
    return round(B_sug, 3)


# ─── BOUSSINESQ ──────────────────────────────────────────────────────────────

def boussinesq_point(P: float, x: float, y: float, z: float) -> float:
    """Incremento de esfuerzo vertical por carga puntual P (Boussinesq)."""
    R = math.sqrt(x**2 + y**2 + z**2)
    if R < 1e-9: return 0.0
    return (3 * P * z**3) / (2 * math.pi * R**5)


def boussinesq_mesh(mesh_x: np.ndarray, mesh_z: np.ndarray,
                    B: float, L: float, q: float,
                    cx: float = 0.0, cy: float = 0.0,
                    nx: int = 40, ny: int = 40) -> np.ndarray:
    """
    Incremento de esfuerzo vertical Δσv en una malla (mesh_x, mesh_z)
    producido por una zapata rectangular B×L centrada en (cx, cy),
    con presión uniforme q.  Corte en el plano Y=0.

    Usa integración numérica (superposición de cargas puntuales).
    nx, ny: resolución de discretización de la zapata.
    """
    x_coords = np.linspace(cx - L/2, cx + L/2, nx)
    y_coords = np.linspace(cy - B/2, cy + B/2, ny)
    dA = (L / nx) * (B / ny)
    dP = q * dA

    sigma = np.zeros_like(mesh_x, dtype=float)

    for xf in x_coords:
        for yf in y_coords:
            dist_r = np.sqrt((mesh_x - xf)**2 + yf**2 + mesh_z**2)
            with np.errstate(divide='ignore', invalid='ignore'):
                inc = (3.0 * dP * mesh_z**3) / (2.0 * math.pi * dist_r**5)
            inc = np.nan_to_num(inc, nan=0.0, posinf=0.0, neginf=0.0)
            sigma += inc

    return sigma


def boussinesq_profile(B: float, L: float, q: float,
                       z_max: float = 8.0, nz: int = 200,
                       cx: float = 0.0, cy: float = 0.0,
                       nx: int = 40, ny: int = 40) -> tuple[np.ndarray, np.ndarray]:
    """
    Perfil vertical de Δσv bajo el centro de la zapata (x=cx, y=cy).
    Devuelve (z_array, sigma_array).
    """
    zs = np.linspace(0.05, z_max, nz)
    sigmas = np.zeros(nz)
    x_coords = np.linspace(cx - L/2, cx + L/2, nx)
    y_coords = np.linspace(cy - B/2, cy + B/2, ny)
    dA = (L / nx) * (B / ny)
    dP = q * dA

    for i, z in enumerate(zs):
        s = 0.0
        for xf in x_coords:
            for yf in y_coords:
                R = math.sqrt((cx - xf)**2 + yf**2 + z**2)
                if R > 1e-9:
                    s += (3.0 * dP * z**3) / (2.0 * math.pi * R**5)
        sigmas[i] = s

    return zs, sigmas


def find_influence_radius(
        footing,
        q_applied: float,
        layers: list,
        Nf: float = 9999.0,
        threshold: float = 0.10,
        criterio: str = "clasico",
        r_max: float = 30.0,
        dr: float = 0.1,
        gamma_water: float = GAMMA_W) -> float:
    """
    Radio de influencia en planta de una zapata: distancia horizontal r desde
    el centro hasta donde el Δσv a profundidad representativa decae al umbral.

    Corrección sobre el criterio anterior (z_inf vertical como radio):
    z_inf es una profundidad vertical. Este radio es una distancia horizontal,
    físicamente consistente para comparar con separaciones en planta.

    Profundidad representativa: z_rep = z_inf / 2  (centroide de la zona activa).
    Si no se puede calcular z_inf, se usa z_rep = B.

    Criterios:
        "clasico"     → Δσv(r, z_rep) = threshold · q_applied
        "geoestatico" → Δσv(r, z_rep) = threshold · σv0_eff(z_rep)

    El Δσv se evalúa a lo largo del eje X (DY=0) usando _dsv_offset_vec,
    que usa la solución analítica exacta Fadum. El barrido va de r=0 a r_max
    con paso dr (default 0.1 m).

    gamma_water : peso unitario del agua (S51) — ver _sigma_v0_eff. Solo
                  afecta el criterio "geoestatico".

    Retorna r en metros — distancia centro-a-centro al umbral.
    """
    import types as _tr
    B = footing.B; L = footing.L
    Df = getattr(footing, "Df", 0.0)

    # z_rep: centroide de la zona de influencia vertical
    try:
        _ns = _tr.SimpleNamespace(B=B, L=L, Df=Df)
        _zm = min(r_max, 10.0 * B)
        if criterio == "geoestatico" and layers:
            _zi, _ = find_influence_depth_geostatic(
                _ns, q_applied, layers=layers, Nf=Nf,
                alpha=threshold, z_max=_zm, gamma_water=gamma_water)
        else:
            _zi = find_influence_depth(_ns, q_applied,
                                       threshold=threshold, z_max=_zm)
        z_rep = max(_zi / 2.0, 0.1 * B)
    except Exception:
        z_rep = B

    # Umbral de esfuerzo según criterio
    if criterio == "geoestatico" and layers:
        sv0_rep = max(_sigma_v0_eff(layers, Df + z_rep, Nf, gamma_water), 1e-3)
        dsv_umbral = threshold * sv0_rep
    else:
        dsv_umbral = threshold * q_applied

    # Barrido horizontal: DX=r, DY=0 a z=z_rep
    r = 0.0
    while r <= r_max:
        dsv = float(_dsv_offset_vec(
            B, L, q_applied, z_rep,
            np.array([r]), np.array([0.0]))[0])
        if dsv <= dsv_umbral:
            return round(r, 2)
        r = round(r + dr, 6)

    return r_max


def find_influence_depth(footing, q_applied: float,
                         threshold: float = 0.10,
                         z_max: float = 20.0,
                         nx: int = 30, ny: int = 30) -> float:
    """
    Profundidad bajo el centro de la zapata donde Δσv / q_applied < threshold.

    Método primario (S26): solución analítica exacta Fadum/Boussinesq mediante
    _delta_sigma_centro_Ic — sin parámetros nx/ny, exacta para cualquier z.

    Fallback automático: integración numérica Boussinesq nx×ny si Fadum falla
    por cualquier razón. nx/ny se mantienen en la firma para compatibilidad.

    Paso de búsqueda: dz = 0.05 m (igual en ambos métodos).
    """
    dz = 0.05
    z  = dz
    B, L = footing.B, footing.L

    # ── Método primario: Fadum analítico exacto ───────────────────────────
    try:
        while z <= z_max:
            dsv, _ = _delta_sigma_centro_Ic(B, L, q_applied, z)
            if q_applied > 0 and dsv / q_applied < threshold:
                return round(z, 2)
            z += dz
        return z_max
    except Exception:
        pass   # continuar con fallback numérico

    # ── Fallback: integración numérica Boussinesq ─────────────────────────
    z = dz
    x_coords = np.linspace(-L/2, L/2, nx)
    y_coords = np.linspace(-B/2, B/2, ny)
    dA = (L / nx) * (B / ny)
    dP = q_applied * dA

    while z <= z_max:
        s = 0.0
        for xf in x_coords:
            for yf in y_coords:
                R = math.sqrt(xf**2 + yf**2 + z**2)
                if R > 1e-9:
                    s += (3.0 * dP * z**3) / (2.0 * math.pi * R**5)
        if q_applied > 0 and s / q_applied < threshold:
            return round(z, 2)
        z += dz
    return z_max


def find_influence_depth_nB(footing, n: float = 5.0) -> float:
    """
    Profundidad de influencia fija = n × B  (criterio empírico Mathcad / Das).

    Equivale al criterio H' = n·B usado habitualmente en problemas de cimentación
    (Das Cap. 5 usa n=5 para asentamiento elástico; Mathcad usa n=5 también).
    No requiere iteración ni perfil de suelo — es solo geometría.

    Parámetros
    ----------
    footing : objeto con atributo B (ancho de la zapata en m)
    n       : múltiplo (default 5.0)

    Retorna
    -------
    z_inf : float — profundidad de influencia relativa a Df (m)
    """
    # El ancho B es el lado corto de la zapata.
    return float(n) * float(min(footing.B, getattr(footing, "L", footing.B)))


def find_influence_depth_geostatic(
        footing,
        q0: float,
        layers: list,
        Nf: float = 9999.0,
        alpha: float = 0.10,
        z_max: float = 20.0,
        gamma_water: float = GAMMA_W,
) -> tuple[float, list[dict]]:
    """
    Profundidad de zona de afectación (z_a) por criterio geoestático:

        Δσv(z) = alpha · σ'v(z)

    A diferencia del criterio clásico (Δσv = alpha·q₀), el umbral aquí
    crece con la profundidad porque σ'v(z) crece. Esto produce z_a
    generalmente mayor y más realista, especialmente en suelos blandos
    o con nivel freático superficial.

    Método:
        1. Barrido dz=0.05 m para detectar el primer cambio de signo de
           f(z) = Δσv(z) − alpha·σ'v(z).
        2. Refinamiento con scipy.optimize.brentq en ese intervalo.

    Parámetros
    ----------
    footing : objeto con atributos .B, .L y opcionalmente .Df
    q0      : presión neta aplicada (kPa) medida desde la base de la zapata
    layers  : list[SoilLayer] — perfil completo de suelo desde z=0
    Nf      : profundidad del nivel freático (m desde superficie)
    alpha   : fracción de corte (default 0.10 → 10 %)
    z_max   : límite de búsqueda en metros BAJO la base de la zapata
    gamma_water : peso unitario del agua (S51) — ver _sigma_v0_eff.

    Retorna
    -------
    (z_a, curvas)
        z_a    : float — profundidad de influencia relativa a la base (m)
        curvas : list[dict] con keys {z_abs, z_rel, dsv, sv0_eff, umbral, ratio}
                 listo para graficar ambas curvas y visualizar el cruce.

    Nota: z_abs = Df + z_rel; la función obtiene Df de footing.Df (default 0).
    """
    B, L = footing.B, footing.L
    Df   = getattr(footing, 'Df', 0.0)
    dz   = 0.05
    curvas = []

    def _dsv(z_rel: float) -> float:
        val, _ = _delta_sigma_centro_Ic(B, L, q0, z_rel)
        return val

    def _sv0(z_rel: float) -> float:
        return max(_sigma_v0_eff(layers, Df + z_rel, Nf, gamma_water), 1e-3)

    def _f(z_rel: float) -> float:
        return _dsv(z_rel) - alpha * _sv0(z_rel)

    # ── 1. Barrido para detectar primer cambio de signo ───────────────
    z_rel    = dz
    f_prev   = _f(z_rel)
    z_cross_lo = None

    while z_rel <= z_max + 1e-9:
        dsv    = _dsv(z_rel)
        sv0    = _sv0(z_rel)
        umbral = alpha * sv0
        curvas.append({
            "z_abs":   round(Df + z_rel, 4),
            "z_rel":   round(z_rel,      4),
            "dsv":     round(dsv,        4),
            "sv0_eff": round(sv0,        4),
            "umbral":  round(umbral,     4),
            "ratio":   round(dsv / sv0,  4) if sv0 > 1e-9 else 0.0,
        })
        f_curr = dsv - umbral
        if f_prev > 0 and f_curr <= 0:
            z_cross_lo = z_rel - dz
            break
        f_prev = f_curr
        z_rel  = round(z_rel + dz, 6)

    # ── 2. Bisección en el intervalo detectado ────────────────────────
    if z_cross_lo is not None:
        z_lo = max(z_cross_lo, 1e-4)
        z_hi = z_cross_lo + dz
        try:
            z_a = brentq(_f, z_lo, z_hi, xtol=1e-4, maxiter=60)
            z_a = round(z_a, 3)
        except Exception:
            z_a = round(z_cross_lo + dz, 3)
    else:
        z_a = z_max   # sin cruce: devolver límite máximo

    return z_a, curvas


def find_influence_depth_structural(
        footing,
        q0: float,
        layers: list,
        Nf: float = 9999.0,
        m: float = 0.20,
        z_max: float = 20.0,
) -> tuple[float, list[dict]]:
    """
    Profundidad de zona de afectación por criterio de resistencia estructural
    (norma CSN 73 001, implementado en GEO5):

        Δσv(z) = m · σv0_total(z)

    donde σv0_total es el esfuerzo geoestático TOTAL (no efectivo), calculado
    con los pesos unitarios naturales de cada capa del perfil y considerando
    la posición del nivel freático (usa gamma_sat bajo NF).

    El parámetro m es el coeficiente de resistencia estructural del suelo:
        m = 0.10  Arcillas blandas, turba (muy compresibles)
        m = 0.20  Arcillas de plasticidad media, limos compresibles
        m = 0.30  Arenas de densidad media, arcillas firmes
        m = 0.40  Arenas densas, gravas
        m = 0.50  Rocas blandas, suelos muy rígidos

    Valores de referencia: CSN 73 001 Tabla 2 / GEO5 F1-Help.

    A diferencia del criterio geoestático (que usa σ'v0 efectivo), este
    criterio usa σv0 total, lo que produce una z_inf ligeramente mayor en
    presencia de nivel freático (el umbral total es mayor que el efectivo).

    Método: mismo algoritmo de barrido + bisección que find_influence_depth_geostatic.

    Parámetros
    ----------
    footing : objeto con atributos .B, .L, y opcionalmente .Df
    q0      : presión neta aplicada (kPa) desde la base de la zapata
    layers  : list[SoilLayer] — perfil de suelo desde z=0
    Nf      : nivel freático (m desde superficie)
    m       : coeficiente de resistencia estructural (default 0.20)
    z_max   : límite de búsqueda (m bajo la base de la zapata)

    Retorna
    -------
    (z_a, curvas)
        z_a    : profundidad de influencia relativa a la base (m)
        curvas : list[dict] con keys {z_abs, z_rel, dsv, sv0_total, umbral, ratio}
    """
    B, L = footing.B, footing.L
    Df   = getattr(footing, "Df", 0.0)
    dz   = 0.05
    curvas = []

    GAMMA_W = 9.81

    def _sv0_total(z_abs: float) -> float:
        """Esfuerzo vertical total en z_abs (desde superficie)."""
        sv = 0.0
        for layer in layers:
            if layer.z_top >= z_abs:
                break
            z_bot_ef = min(layer.z_bot, z_abs)
            dz_l     = z_bot_ef - layer.z_top
            z_mid    = (layer.z_top + z_bot_ef) / 2.0
            # Bajo NF usar gamma_sat, sobre NF usar gamma
            g = layer.gamma_sat if (Nf < 9000 and z_mid > Nf) else layer.gamma
            sv += g * dz_l
        return max(sv, 1e-3)

    def _dsv(z_rel: float) -> float:
        val, _ = _delta_sigma_centro_Ic(B, L, q0, z_rel)
        return val

    def _f(z_rel: float) -> float:
        return _dsv(z_rel) - m * _sv0_total(Df + z_rel)

    # ── Barrido para detectar primer cambio de signo ──────────────────────
    z_rel      = dz
    f_prev     = _f(z_rel)
    z_cross_lo = None

    while z_rel <= z_max + 1e-9:
        dsv      = _dsv(z_rel)
        sv0_tot  = _sv0_total(Df + z_rel)
        umbral   = m * sv0_tot
        curvas.append({
            "z_abs":     round(Df + z_rel, 4),
            "z_rel":     round(z_rel,      4),
            "dsv":       round(dsv,        4),
            "sv0_total": round(sv0_tot,    4),
            "umbral":    round(umbral,     4),
            "ratio":     round(dsv / sv0_tot, 4) if sv0_tot > 1e-9 else 0.0,
        })
        f_curr = dsv - umbral
        if f_prev > 0 and f_curr <= 0:
            z_cross_lo = z_rel - dz
            break
        f_prev = f_curr
        z_rel  = round(z_rel + dz, 6)

    # ── Bisección en el intervalo detectado ──────────────────────────────
    if z_cross_lo is not None:
        z_lo = max(z_cross_lo, 1e-4)
        z_hi = z_cross_lo + dz
        try:
            z_a = brentq(_f, z_lo, z_hi, xtol=1e-4, maxiter=60)
            z_a = round(z_a, 3)
        except Exception:
            z_a = round(z_cross_lo + dz, 3)
    else:
        z_a = z_max

    return z_a, curvas


def _sigma_v0_total(layers: list, z_abs: float, Nf: float = 9999.0) -> float:
    """Esfuerzo vertical geoestático TOTAL en z_abs (m desde superficie)."""
    sv = 0.0
    for layer in layers:
        if layer.z_top >= z_abs:
            break
        z_bot_ef = min(layer.z_bot, z_abs)
        dz_l     = z_bot_ef - layer.z_top
        z_mid    = (layer.z_top + z_bot_ef) / 2.0
        g = layer.gamma_sat if (Nf < 9000 and z_mid > Nf) else layer.gamma
        sv += g * dz_l
    return max(sv, 1e-3)


def find_influence_depth_group(
        idx: int,
        footings: list,
        q0s: list,
        Df_list: list,
        layers: list,
        Nf: float = 9999.0,
        criterio: str = "clasico",
        threshold: float = 0.10,
        m_estructural: float = 0.20,
        z_max: float = 20.0,
        gamma_water: float = GAMMA_W,
        nx: int = 30, ny: int = 30) -> float:
    """
    Profundidad de influencia de la zapata `idx` DENTRO DEL GRUPO (S54).

    A diferencia de las versiones individuales, el Δσv que se compara contra
    el umbral del criterio es el esfuerzo TOTAL bajo el eje de la zapata idx:

        Δσv_tot(z) = Δσv_propio(z)  +  Σ_{j ≠ idx} Δσv_j(z)

    es decir, el aporte de TODAS las demás zapatas del grupo por
    superposición de Boussinesq (Fadum con offset). Como el bulbo del grupo
    decae más lentamente que el de una zapata aislada, z_inf resulta mayor
    — que es justamente el efecto de grupo que se busca capturar.

    Umbral según criterio:
        "clasico"     → threshold · q0_idx            (constante)
        "geoestatico" → threshold · σ'v0(z)           (crece con z)
        "estructural" → m_estructural · σv0_total(z)  (crece con z)

    El criterio "nB" NO usa esta función: z_inf = n·B es puramente
    geométrico y el aporte de las vecinas no lo altera. Su política de
    grupo se resuelve con state.group_nB_mode ("individual" | "max").

    Retorna
    -------
    z_inf : float — profundidad de influencia RELATIVA a Df de la zapata idx.
    """
    ft_i = footings[idx]
    Df_i = Df_list[idx]
    q0_i = max(q0s[idx], 1e-6)
    dz   = 0.05

    # Vecinas con aporte no nulo, precalculadas
    vecinas = [(j, footings[j], q0s[j], Df_list[j])
               for j in range(len(footings))
               if j != idx and q0s[j] > 0]

    def _dsv_tot(z_rel: float) -> float:
        z_abs = Df_i + z_rel
        val, _ = _delta_sigma_centro_Ic(ft_i.B, ft_i.L, q0_i, z_rel)
        for j, ft_j, q0_j, Df_j in vecinas:
            z_rel_j = z_abs - Df_j
            if z_rel_j <= 1e-6:
                continue   # el punto está por encima de la base de la vecina
            val += float(_dsv_offset_vec(
                ft_j.B, ft_j.L, q0_j,
                np.array([z_rel_j]),
                np.array([ft_j.x - ft_i.x]),
                np.array([ft_j.y - ft_i.y]),
                nx, ny)[0])
        return val

    def _umbral(z_rel: float) -> float:
        z_abs = Df_i + z_rel
        if criterio == "geoestatico":
            return threshold * max(
                _sigma_v0_eff(layers, z_abs, Nf, gamma_water), 1e-3)
        if criterio == "estructural":
            return m_estructural * _sigma_v0_total(layers, z_abs, Nf)
        return threshold * q0_i      # clásico

    def _f(z_rel: float) -> float:
        return _dsv_tot(z_rel) - _umbral(z_rel)

    # ── Barrido hasta el primer cambio de signo ──────────────────────────
    z_rel      = dz
    f_prev     = _f(z_rel)
    z_cross_lo = None
    while z_rel <= z_max + 1e-9:
        f_curr = _f(z_rel)
        if f_prev > 0 and f_curr <= 0:
            z_cross_lo = z_rel - dz
            break
        f_prev = f_curr
        z_rel  = round(z_rel + dz, 6)

    if z_cross_lo is None:
        # S59-FIX-4 — hay dos razones distintas para no hallar cruce y no se
        # pueden resolver igual:
        #   a) f(0) <= 0: Δσ arranca YA por debajo del umbral. La carga es
        #      despreciable frente al esfuerzo geostático y no existe zona de
        #      influencia → z_inf = 0.
        #   b) f(0) > 0 y nunca baja: Δσ domina en todo el rango barrido y el
        #      techo de búsqueda sí es la respuesta correcta → z_max.
        # Devolver z_max en el caso (a) hacía que una zapata "apagada"
        # (q0 forzado al piso de 1,0 kPa) reportara z_inf = 10·B, y como
        # z_inf_max del grupo gobierna la integración del aporte vecino
        # (S53b), una sola zapata degenerada disparaba el asentamiento de
        # TODAS las receptoras del grupo.
        return 0.0 if _f(1e-4) <= 0.0 else z_max

    # ── Refinamiento por bisección ───────────────────────────────────────
    try:
        return round(brentq(_f, max(z_cross_lo, 1e-4), z_cross_lo + dz,
                            xtol=1e-4, maxiter=60), 3)
    except Exception:
        return round(z_cross_lo + dz, 3)


def group_z_inf_abs_list(
        footings: list,
        q0s: list,
        Df_i_list: list,
        layers: list,
        Nf: float = 9999.0,
        criterio: str = "clasico",
        threshold: float = 0.10,
        nB: float = 5.0,
        m_estructural: float = 0.20,
        gamma_water: float = GAMMA_W,
        nx: int = 30, ny: int = 30,
        info_out: list | None = None) -> list[float]:
    """
    Profundidades de influencia ABSOLUTAS (m desde superficie), una por
    zapata del grupo — fuente única para los cuatro motores de grupo (S54).

    info_out : list | None — si se pasa una lista, se llena con el
        diagnóstico de truncamiento por zapata (clamp_z_inf_abs_info), para
        que el motor pueda avisar al usuario cuando el criterio superó el
        límite de estrato incompresible.

    Criterios clásico / geoestático / estructural
        z_inf de cada zapata se calcula con el Δσv TOTAL bajo su eje: el
        propio MÁS el aporte de todas las demás zapatas del grupo
        (find_influence_depth_group). El resultado es individual por zapata
        pero acoplado al grupo entero.

    Criterio n·B
        Puramente geométrico; el aporte de las vecinas no lo altera. La
        política la fija state.group_nB_mode:
            "individual" → z_inf_i = n · B_i   (default)
            "max"        → z_inf_i = n · max(B) para todas

    En todos los casos el resultado se trunca al límite de estrato
    incompresible de M02 mediante clamp_z_inf_abs().
    """
    import types as _types

    n_ft = len(footings)
    out  = []

    if criterio == "nB":
        try:
            from backend.domain.state import state as _st
            modo = getattr(_st, "group_nB_mode", "individual")
        except Exception:
            modo = "individual"
        B_max = max((min(ft.B, ft.L) for ft in footings), default=0.0)
        for i, ft in enumerate(footings):
            B_ref  = B_max if modo == "max" else min(ft.B, ft.L)
            _ft_ns = _types.SimpleNamespace(B=B_ref, L=max(ft.B, ft.L, B_ref), Df=Df_i_list[i])
            z_ef, _info = clamp_z_inf_abs_info(
                Df_i_list[i] + find_influence_depth_nB(_ft_ns, n=nB),
                Df_i_list[i])
            out.append(z_ef)
            if info_out is not None:
                info_out.append(_info)
        return out

    for i, ft in enumerate(footings):
        Df_i = Df_i_list[i]
        z_max_search = max(
            (la.z_bot for la in layers if la.z_bot > Df_i),
            default=Df_i + 10.0 * min(ft.B, ft.L))
        z_max_search = min(z_max_search - Df_i, 10.0 * min(ft.B, ft.L))
        z_inf_i = find_influence_depth_group(
            i, footings, q0s, Df_i_list, layers, Nf=Nf,
            criterio=criterio, threshold=threshold,
            m_estructural=m_estructural, z_max=z_max_search,
            gamma_water=gamma_water, nx=nx, ny=ny)
        z_ef, _info = clamp_z_inf_abs_info(Df_i + z_inf_i, Df_i)
        out.append(z_ef)
        if info_out is not None:
            info_out.append(_info)
    return out


"""
══════════════════════════════════════════════════════════════════════════════
Asentamiento elástico — Teoría de la elasticidad (Das, Cap. 17)
Ecuación 17.2:  Se = q₀(αB') · (1-μs²)/Es · Is · If
"""

# ─── TABLA 17.5 — Factor de profundidad If (Fox, 1948) ───────────────────────
# _IF_TABLE[mu_s][Df/B index][B/L index]
_IF_MU  = [0.3,  0.4,  0.5]
_IF_DFB = [0.2,  0.4,  0.6,  1.0]
_IF_BL  = [0.2,  0.5,  1.0]

_IF_TABLE = {
    0.3: [[0.95, 0.93, 0.90],
          [0.90, 0.86, 0.81],
          [0.85, 0.80, 0.74],
          [0.78, 0.71, 0.65]],
    0.4: [[0.97, 0.96, 0.93],
          [0.93, 0.89, 0.85],
          [0.89, 0.84, 0.78],
          [0.82, 0.75, 0.69]],
    0.5: [[0.99, 0.98, 0.96],
          [0.95, 0.93, 0.89],
          [0.92, 0.87, 0.82],
          [0.85, 0.79, 0.72]],
}


def _lerp(x0, x1, y0, y1, x):
    if abs(x1 - x0) < 1e-12:
        return y0
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def _find_bracket(arr, val):
    """Devuelve (i0, i1, t) tal que arr[i0] <= val <= arr[i1], t fracción."""
    val = max(arr[0], min(arr[-1], val))
    for k in range(len(arr) - 1):
        if arr[k] <= val <= arr[k + 1]:
            t = (val - arr[k]) / (arr[k + 1] - arr[k]) if arr[k + 1] != arr[k] else 0.0
            return k, k + 1, t
    return len(arr) - 2, len(arr) - 1, 1.0


def _if_fox(mu_s: float, Df_over_B: float, B_over_L: float) -> float:
    """
    Factor de profundidad If (Fox, 1948) — Tabla 17.5 Das.
    Cuando Df = 0 → If = 1.0 (nota del libro).
    """
    if Df_over_B <= 0.0:
        return 1.0

    mu_s      = max(0.3, min(0.5, mu_s))
    Df_over_B = max(0.2, min(1.0, Df_over_B))
    B_over_L  = max(0.2, min(1.0, B_over_L))

    im0, im1, tm = _find_bracket(_IF_MU, mu_s)
    id0, id1, td = _find_bracket(_IF_DFB, Df_over_B)
    ib0, ib1, tb = _find_bracket(_IF_BL,  B_over_L)

    def get(mi, di, bi):
        return _IF_TABLE[_IF_MU[mi]][di][bi]

    def bilin(mi):
        v00 = get(mi, id0, ib0); v01 = get(mi, id0, ib1)
        v10 = get(mi, id1, ib0); v11 = get(mi, id1, ib1)
        r0 = v00 + tb * (v01 - v00)
        r1 = v10 + tb * (v11 - v10)
        return r0 + td * (r1 - r0)

    return bilin(im0) + tm * (bilin(im1) - bilin(im0))


def _if_fd1(Df: float, B: float, L: float, mu_s: float) -> float:
    """
    Factor de profundidad FD1 (formula racional adimensional).
    Todas las variables geometricas en metros como escalares adimensionales.

        FD1 = (1.001 + 1.194*(Df/B) + 0.842*(L/B) + 7.63*nu)
              / (1 + 3.738*(Df/B) + 0.839*(L/B) + 7.3*B)

    Nota: 7.3*B usa B en metros como escalar (convencion del metodo).
    Retorna 1.0 si Df=0.
    """
    if Df <= 0.0:
        return 1.0
    r  = Df / B
    lb = L  / B
    num = 1.001 + 1.194*r + 0.842*lb + 7.63*mu_s
    den = 1.0  + 3.738*r + 0.839*lb + 7.3*B
    return num / den if den > 1e-9 else 1.0


def _if_fd2(Df: float, B: float, L: float, mu_s: float) -> float:
    """
    Factor de profundidad FD2.

        FD2 = 1 - 1 / (3.5^(1.22*nu - 0.4) * (B/Df + 1.6))

    Retorna 1.0 si Df=0.
    """
    if Df <= 0.0:
        return 1.0
    base  = 3.5 ** (1.22 * mu_s - 0.4)
    inner = B / Df + 1.6
    denom = base * inner
    return 1.0 - 1.0 / denom if denom > 1e-9 else 1.0


def _if_mayne_poulos(Df: float, B: float, L: float, mu_s: float) -> float:
    """
    Factor de profundidad FD3 — Mayne & Poulos (1999) / Das Ec. 17.11.

        FD3 = 0.66 * (Df/B)^(-0.19) + 0.025 * (L/B + 12*nu - 4.6)

    Nota: usa L/B (relacion de aspecto con el lado mayor arriba).
    Retorna 1.0 si Df=0.
    """
    if Df <= 0.0:
        return 1.0
    return 0.66 * (Df/B)**(-0.19) + 0.025 * (L/B + 12.0*mu_s - 4.6)


def _if_select(Df: float, B: float, L: float, mu_s: float,
               method: str = "fox") -> dict:
    """
    Calcula If segun el metodo elegido y, cuando aplica la tabla Fox,
    compara todas las formulas y devuelve el MAYOR valor (conservador).

    method:
        'fox'   — Fox (1948) Tabla 17.5, + comparacion con FD1, FD2, FD3
        'mayne' — FD3 Mayne & Poulos (1999), + comparacion con FD1, FD2

    Condiciones de aplicabilidad de la tabla Fox (Das):
        mu_s  in [0.3, 0.5]
        Df/B  in [0.2, 1.0]
        B/L   in [0.2, 1.0]

    En todos los casos se calculan las 3 formulas analiticas.
    El If final es el MAYOR entre los metodos aplicables.

    Retorna dict con:
        'If'       : valor final a usar
        'If_fox'   : valor Fox tabla (None si fuera de rango)
        'If_fd1'   : FD1
        'If_fd2'   : FD2
        'If_fd3'   : FD3 (Mayne & Poulos)
        'fox_valid': bool — si la tabla Fox aplica
        'method_used': str descripcion del metodo ganador
    """
    L = max(L, B)   # asegurar L >= B
    B_over_L  = B / L
    Df_over_B = Df / B if B > 0 else 0.0

    # Calcular las 3 formulas analiticas siempre
    fd1 = _if_fd1(Df, B, L, mu_s)
    fd2 = _if_fd2(Df, B, L, mu_s)
    fd3 = _if_mayne_poulos(Df, B, L, mu_s)

    # Tabla Fox — solo si los parametros estan en su rango valido
    fox_valid = (0.3 <= mu_s <= 0.5 and
                 0.2 <= Df_over_B <= 1.0 and
                 0.2 <= B_over_L  <= 1.0)

    if fox_valid:
        if_fox_val = _if_fox(mu_s, Df_over_B, B_over_L)
    else:
        if_fox_val = None

    # Candidatos segun metodo base elegido
    candidates = {"FD1": fd1, "FD2": fd2, "FD3 (Mayne&Poulos)": fd3}
    if method == "fox" and fox_valid:
        candidates["Fox (Tabla 17.5)"] = if_fox_val

    # Elegir el mayor (mas conservador = mas asentamiento)
    best_name = max(candidates, key=lambda k: candidates[k])
    If_final  = candidates[best_name]

    return {
        "If":          round(If_final, 4),
        "If_fox":      round(if_fox_val, 4) if fox_valid else None,
        "If_fd1":      round(fd1, 4),
        "If_fd2":      round(fd2, 4),
        "If_fd3":      round(fd3, 4),
        "fox_valid":   fox_valid,
        "method_used": best_name,
        "all_methods": {k: round(v, 4) for k, v in candidates.items()},
    }


def _shape_factor_Is(m_prime: float, n_prime: float, mu_s: float) -> dict:
    """
    Factor de forma Is (Steinbrenner, 1934) — Ecs. 17.3–17.8 Das.
    m' = L/B,   n' = H/(B/2) [centro] o H/B [esquina]
    """
    m, n = m_prime, n_prime

    # A0 (Ec. 17.6)
    num_A0 = (1 + math.sqrt(m**2 + 1)) * math.sqrt(m**2 + n**2)
    den_A0 = m * (1 + math.sqrt(m**2 + n**2 + 1))
    A0 = m * math.log(num_A0 / den_A0) if den_A0 > 1e-12 and num_A0 > 1e-12 else 0.0

    # A1 (Ec. 17.7)
    num_A1 = (m + math.sqrt(m**2 + 1)) * math.sqrt(1 + n**2)
    den_A1 = m + math.sqrt(m**2 + n**2 + 1)
    A1 = math.log(num_A1 / den_A1) if den_A1 > 1e-12 and num_A1 > 1e-12 else 0.0

    # A2 (Ec. 17.8)
    den_A2 = n * math.sqrt(m**2 + n**2 + 1)
    A2 = m / den_A2 if abs(den_A2) > 1e-12 else 0.0

    # F1 (Ec. 17.4),  F2 (Ec. 17.5)
    F1 = (1.0 / math.pi) * (A0 + A1)
    F2 = (n / (2.0 * math.pi)) * math.atan(A2)

    # Is (Ec. 17.3)
    Is = F1 + ((1.0 - 2.0 * mu_s) / (1.0 - mu_s)) * F2

    return {"Is": round(Is, 6), "F1": round(F1, 6), "F2": round(F2, 6),
            "A0": round(A0, 6), "A1": round(A1, 6), "A2": round(A2, 6)}


def elastic_settlement(B: float, L: float, Df: float,
                       q0: float, Es: float, mu_s: float,
                       H: float | None = None,
                       location: str = "centro") -> dict:
    """
    Asentamiento elástico de UNA CAPA (Das, Ec. 5.33 / 17.2):
        S = q·(α·B')·[(1−μs²)/Es]·Is

    ⚠ IMPORTANTE: If (FD) y FR se aplican UNA SOLA VEZ al total
    en elastic_settlement_layers(), NO dentro de esta función.
    Esta función devuelve el asentamiento SIN If ni FR.

    Parámetros
    ----------
    B, L     : dimensiones de la zapata (m); L ≥ B
    Df       : profundidad de cimentación (m)  — usado solo para Df_over_B en If
    q0       : presión neta aplicada (kPa)
    Es       : módulo de elasticidad de esta capa (kPa)
    mu_s     : coeficiente de Poisson de esta capa
    H        : espesor compresible de esta capa (m); None → 5B
    location : "centro" | "esquina"
    """
    B, L = min(B, L), max(B, L)   # B = lado corto (Steinbrenner exige L ≥ B)
    H = H if (H and H > 0) else 5.0 * B

    if location == "centro":
        alpha   = 4
        B_prime = B / 2.0
        m_prime = L / B
        n_prime = H / (B / 2.0)
    else:
        alpha   = 1
        B_prime = B
        m_prime = L / B
        n_prime = H / B

    Is_dict = _shape_factor_Is(m_prime, n_prime, mu_s)
    Is = Is_dict["Is"]

    B_over_L  = B / L if L > 0 else 1.0
    Df_over_B = Df / B if B > 0 else 0.0

    # S sin If ni FR — estos se aplican al total en elastic_settlement_layers
    Se_m  = q0 * (alpha * B_prime) * ((1.0 - mu_s**2) / Es) * Is
    Se_mm = Se_m * 1000.0

    return {
        "Se_mm":     round(Se_mm, 3),   # sin If ni FR
        "Se_m":      round(Se_m, 6),
        "Is":        round(Is, 5),
        "If":        None,              # se calcula en elastic_settlement_layers
        "alpha":     alpha,
        "B_prime":   round(B_prime, 4),
        "F1":        Is_dict["F1"],
        "F2":        Is_dict["F2"],
        "A0":        Is_dict["A0"],
        "A1":        Is_dict["A1"],
        "A2":        Is_dict["A2"],
        "m_prime":   round(m_prime, 4),
        "n_prime":   round(n_prime, 4),
        "B": B, "L": L, "Df": Df,
        "q0":        round(q0, 3),
        "Es_kPa":    round(Es, 1),
        "mu_s":      mu_s,
        "H":         round(H, 3),
        "location":  location,
        "Df_over_B": round(Df_over_B, 4),
        "B_over_L":  round(B_over_L, 4),
    }


# Factor de rigidez FR (Braja Das) — cimentación rígida
FR = 0.93


def elastic_settlement_layers(B: float, L: float, Df: float,
                               q0: float, layers: list,
                               location: str = "centro",
                               threshold: float = 0.10,
                               if_method: str = "fox",
                               criterio: str = "clasico",
                               Nf: float = 9999.0,
                               nB: float = 5.0,
                               m_estructural: float = 0.20) -> dict:
    """
    Asentamiento elástico inmediato por superposición de estratos virtuales
    (Steinbrenner 1934, Barnes 1995 — Das Cap. 17):

        S_inmediato = FR × If × Σ ΔS_i

    Principio de superposición:
        ΔS_i = S(H_acum_bot, E_i) − S(H_acum_top, E_i)

    FR        = 0.93  (factor de rigidez Braja Das)
    If        = factor de profundidad, elegible por if_method:
                "fox"   → Fox (1948), Tabla 17.5 Das, interpolacion trilineal
                "mayne" → Mayne & Poulos (1999), Das Ec. 17.11:
                           If = 0.66*(Df/B)^-0.19 + 0.025*(B/L + 12*nu - 4.6)
    criterio  : "clasico"      → Δσv = threshold·q₀  (umbral constante, Das)
                "geoestatico"  → Δσv = threshold·σ'v(z) (umbral crece con z)
                "nB"           → z_inf = nB × B  (múltiplo fijo de B, empírico)
                "estructural"  → Δσv = m·σv0_total(z) (CSN 73 001 / GEO5)
    Límite: z_inf donde se cumple la condición del criterio seleccionado.
    Nf             : nivel freático (m) — usado por criterios geoestático y estructural.
    nB             : múltiplo n para criterio "nB" (default 5.0).
    m_estructural  : coeficiente de resistencia estructural para criterio "estructural"
                     (default 0.20; rango típico 0.10–0.50 según CSN 73 001).
    """
    _avisos: list[str] = []   # S54 — sustituciones de parámetros, si las hay
    B, L = min(B, L), max(B, L)   # B = lado corto, sin importar la orientación en planta

    # ── Profundidad de influencia ─────────────────────────────────────────
    class _FT:
        pass
    _ft = _FT(); _ft.B = B; _ft.L = L; _ft.Df = Df

    z_max_search = max(
        (la.z_bot for la in layers if la.z_bot > Df),
        default=Df + 5.0 * B
    )
    z_max_search = min(z_max_search - Df, 10.0 * B)

    if criterio == "nB":
        z_inf = find_influence_depth_nB(_ft, n=nB)
    elif criterio == "geoestatico":
        z_inf, _ = find_influence_depth_geostatic(
            _ft, q0, layers=layers, Nf=Nf,
            alpha=threshold, z_max=z_max_search,
        )
    elif criterio == "estructural":
        z_inf, _ = find_influence_depth_structural(
            _ft, q0, layers=layers, Nf=Nf,
            m=m_estructural, z_max=z_max_search,
        )
    else:
        z_inf = find_influence_depth(
            _ft, q0, threshold=threshold,
            z_max=z_max_search, nx=25, ny=25
        )
    z_inf_abs, _bed_info = clamp_z_inf_abs_info(Df + z_inf, Df)   # S54
    z_inf = z_inf_abs - Df

    # ── If (FD) — calculado una sola vez con la geometría global ─────────
    B_over_L  = B / max(L, B)
    Df_over_B = Df / B if B > 0 else 0.0

    # μs representativo: promedio ponderado de capas activas
    mu_vals = []; h_vals = []
    for layer in layers:
        if layer.z_bot <= Df or layer.z_top >= z_inf_abs:
            continue
        z0 = max(layer.z_top, Df)
        z1 = min(layer.z_bot, z_inf_abs)
        dz = z1 - z0
        if dz > 1e-4:
            mu_i = layer_mu(layer, _avisos)
            mu_vals.append(mu_i * dz)
            h_vals.append(dz)
    mu_rep = sum(mu_vals) / sum(h_vals) if h_vals else MU_FALLBACK
    # S54 — sin clamp a [0.3, 0.5]: el μs real se pasa tal cual. _if_select()
    # ya excluye la tabla Fox cuando μs queda fuera de su rango tabulado y
    # usa solo las fórmulas analíticas FD1/FD2/FD3, que son válidas en todo
    # el rango (incluido μs = 0, condición edométrica).

    # Calcular If con comparacion de todos los metodos
    _if_result = _if_select(Df, B, L, mu_rep, method=if_method)
    If         = _if_result["If"]

    # ── Superposición de estratos virtuales ───────────────────────────────
    # Para cada capa i:
    #   H_bot = z_bot_ef - Df  (espesor acumulado hasta el fondo de la capa)
    #   H_top = z_top_ef - Df  (espesor acumulado hasta la cima de la capa)
    #   S(H_bot) con E_i  →  S_bottom
    #   S(H_top) con E_i  →  S_top
    #   ΔS_i = S_bottom − S_top
    #
    # Nota: cuando H_top = 0 (primera capa arranca en Df), S_top = 0.
    layer_results = []
    Se_sum = 0.0

    for layer in layers:
        if layer.z_bot <= Df:
            continue
        if layer.z_top >= z_inf_abs:
            break

        z_top_ef = max(layer.z_top, Df)
        z_bot_ef = min(layer.z_bot, z_inf_abs)
        H_bot    = z_bot_ef - Df          # distancia acumulada al fondo
        H_top    = z_top_ef - Df          # distancia acumulada a la cima
        H_i      = z_bot_ef - z_top_ef    # espesor efectivo de esta capa

        if H_i < 1e-4:
            continue

        Es_i = layer_Es(layer, _avisos)
        mu_i = layer_mu(layer, _avisos)

        # S con estrato virtual hasta el FONDO de esta capa
        res_bot = elastic_settlement(
            B=B, L=L, Df=Df,
            q0=q0, Es=Es_i, mu_s=mu_i,
            H=H_bot, location=location
        )
        S_bot = res_bot["Se_mm"]

        # S con estrato virtual hasta la CIMA de esta capa
        if H_top > 1e-4:
            res_top = elastic_settlement(
                B=B, L=L, Df=Df,
                q0=q0, Es=Es_i, mu_s=mu_i,
                H=H_top, location=location
            )
            S_top = res_top["Se_mm"]
        else:
            # Primera capa comienza en Df: H_top = 0 → Is = 0 → S = 0
            S_top = 0.0
            res_top = res_bot   # referencia para los metadatos Is, etc.

        # Contribución real de esta capa por superposición
        Se_i   = max(S_bot - S_top, 0.0)
        Se_sum += Se_i

        layer_results.append({
            "name":       layer.name,
            "soil_type":  layer.soil_type,
            "z_top":      layer.z_top,
            "z_bot":      layer.z_bot,
            "z_top_ef":   round(z_top_ef, 4),
            "z_bot_ef":   round(z_bot_ef, 4),
            "H_i":        round(H_i, 4),
            "H_top":      round(H_top, 4),    # H acumulado a la cima
            "H_bot":      round(H_bot, 4),    # H acumulado al fondo
            "Es":         Es_i,
            "mu_s":       mu_i,
            # Is del estrato virtual inferior (el que define la contribución)
            "res":        res_bot,
            # Asentamientos virtuales para la memoria de cálculo
            "S_bot_mm":   round(S_bot, 4),    # S(H_acum_bot)  con E_i
            "S_top_mm":   round(S_top, 4),    # S(H_acum_top)  con E_i
            "Se_mm_capa": round(Se_i, 4),     # ΔS = S_bot − S_top  (sin FR·If)
            "Se_mm":      round(Se_i, 4),     # alias para compatibilidad UI
            "Se_acum_mm": 0.0,
            "truncada":   z_bot_ef < layer.z_bot,
        })

    # ── Aplicar If (FD) y FR al total ────────────────────────────────────
    Se_total_mm = FR * If * Se_sum

    # Acumulado con factores aplicados proporcionalmente
    acum = 0.0
    for lr in layer_results:
        lr["Se_mm"]      = round(lr["Se_mm_capa"] * FR * If, 4)
        acum += lr["Se_mm"]
        lr["Se_acum_mm"] = round(acum, 4)

    return {
        "Se_total_mm": round(Se_total_mm, 3),
        "Se_sum_mm":   round(Se_sum, 3),    # Σ ΔS_i antes de FR e If
        "FR":          FR,
        "If":          round(If, 4),
        "mu_rep":      round(mu_rep, 3),
        "layers":      layer_results,
        "n_layers":    len(layer_results),
        "z_inf":       round(z_inf, 3),
        "bedrock":     _bed_info,          # S54 — aviso de truncamiento
        "avisos":      _dedup_avisos(_avisos),   # S54 — parámetros sustituidos
        "z_inf_abs":   round(z_inf_abs, 3),
        "threshold":   threshold,
        "criterio":    criterio,
        "nB":          nB,
        "m_estructural": m_estructural,
        "B": B, "L": L, "Df": Df, "q0": q0, "location": location,
        "Df_over_B":   round(Df_over_B, 4),
        "B_over_L":    round(B_over_L, 4),
        "if_method":    if_method,
        "mu_rep":       round(mu_rep, 3),
        "If_fox":       _if_result["If_fox"],
        "If_fd1":       _if_result["If_fd1"],
        "If_fd2":       _if_result["If_fd2"],
        "If_fd3":       _if_result["If_fd3"],
        "fox_valid":    _if_result["fox_valid"],
        "if_method_used": _if_result["method_used"],
        "if_all":       _if_result["all_methods"],
    }

# ─── CONSOLIDACIÓN PRIMARIA ───────────────────────────────────────────────────

def _sigma_v0_eff(layers: list, z: float, Nf: float,
                   gamma_water: float = GAMMA_W) -> float:
    """
    Esfuerzo vertical efectivo a profundidad z integrando capas con NF.
    σ'v0(z) = Σ [ γ_i·dz_i ]  (arriba NF)
            + Σ [ γ'_i·dz_i ] (bajo NF)

    gamma_water (S51): peso unitario del agua usado en γ' = γsat − γw.
    Default GAMMA_W=9.81 (comportamiento histórico) para no alterar
    ninguna llamada existente que no lo pase explícitamente — mismo
    patrón defensivo que S47/S48/S49. Los llamadores de Módulo 06/07
    deben pasar state.gamma_water para que asentamientos/consolidación
    respeten la convención elegida por el usuario en Módulo 02 (S49
    dejó esto pendiente aquí explícitamente — ver README S49, "No
    modificado").
    """
    sv = 0.0
    for layer in sorted(layers, key=lambda l: l.z_top):
        if layer.z_top >= z:
            break
        z0 = layer.z_top
        z1 = min(layer.z_bot, z)
        dz = z1 - z0
        if dz <= 0:
            continue
        g_prime = layer.gamma_sat - gamma_water
        if Nf >= 9000 or Nf >= z1:
            sv += layer.gamma * dz
        elif Nf <= z0:
            sv += g_prime * dz
        else:
            sv += layer.gamma * (Nf - z0) + g_prime * (z1 - Nf)
    return round(sv, 4)


def _delta_sigma_boussinesq(B: float, L: float, q0: float,
                             z: float, nx: int = 30, ny: int = 30) -> float:
    """
    Incremento de esfuerzo vertical Δσ en el punto (0,0,z) bajo el centro
    de una zapata B×L con presión q0, usando integración numérica.
    """
    x_zap = np.linspace(-L/2, L/2, nx)
    y_zap = np.linspace(-B/2, B/2, ny)
    dA = (L/nx) * (B/ny)
    dP = q0 * dA
    s = 0.0
    if z < 1e-6:
        return float(q0)
    for xf in x_zap:
        for yf in y_zap:
            R = math.sqrt(xf**2 + yf**2 + z**2)
            if R > 1e-9:
                s += (3.0 * dP * z**3) / (2.0 * math.pi * R**5)
    return round(s, 4)


def _boussinesq_Ic(m_param: float, n_param: float) -> float:
    """
    Factor de influencia de Boussinesq Ic TOTAL bajo el CENTRO de una
    zapata rectangular (Das 2015, Cap. 5 / Fadum 1948).

    Parámetros:
        m = L / B           (relación de aspecto de la zapata; L≥B)
        n = z / (B/2)       (profundidad relativa al semiancho; z desde Df)

    Fórmula (imagen de referencia):
        Ic = (2/π) · [ mn/√(1+m²+n²) · (1+m²+2n²)/((1+n²)(m²+n²))
                      + arcsin( m / (√(m²+n²) · √(1+n²)) ) ]

    Rango: Ic ∈ [0, 1]
        n = 0  → Ic = 1.0   (a la base de la zapata, Δσ = q₀)
        n → ∞  → Ic → 0

    Uso:   Δσv = q₀ · Ic      (factor total, NO multiplicar por 4)
    """
    if n_param <= 0:
        return 1.0   # límite z→0: Ic=1 → Δσ=q₀

    m  = m_param
    n  = n_param
    m2 = m * m
    n2 = n * n

    raiz = math.sqrt(1.0 + m2 + n2)

    # Término 1
    num1 = m * n * (1.0 + m2 + 2.0 * n2)
    den1 = raiz * (1.0 + n2) * (m2 + n2)
    T1   = num1 / den1 if abs(den1) > 1e-12 else 0.0

    # Término 2 — arcsin, argumento acotado por seguridad numérica
    arg = m / (math.sqrt(m2 + n2) * math.sqrt(1.0 + n2))
    arg = max(-1.0, min(1.0, arg))
    T2  = math.asin(arg)

    return (2.0 / math.pi) * (T1 + T2)


def _delta_sigma_centro_Ic(B: float, L: float, q0: float,
                            z: float) -> tuple[float, float]:
    """
    Incremento de esfuerzo vertical Δσv bajo el CENTRO de una zapata B×L
    con presión q0, a profundidad z desde la base de la zapata (Df).

    Usa la fórmula analítica de Boussinesq/Fadum (Das 2015, Cap. 5):
        m = L / B           (relación de aspecto; L≥B)
        n = z / (B/2)       (profundidad relativa al semiancho)
        Δσv = q₀ · Ic(m, n)

    Retorna:
        (delta_sigma, Ic)
        delta_sigma : Δσv en kPa
        Ic          : factor de influencia total [0, 1]
    """
    if z < 1e-6:
        return float(q0), 1.0

    B, L = min(B, L), max(B, L)   # B = lado corto en m y en n
    m = L / B                     # L/B con L≥B siempre
    n = z / (B / 2.0)

    Ic  = _boussinesq_Ic(m, n)
    dsv = q0 * Ic
    return round(dsv, 4), round(Ic, 6)



def _consolidation_case(sigma_v0: float, delta_sigma: float,
                         sigma_c: float) -> int:
    """
    Determina el caso de consolidación:
      1 = NC  (σ'v0 ≈ σ'c, OCR=1)
      2 = SC  σ'v0 + Δσ ≤ σ'c  (solo Cr)
      3 = SC  σ'v0 + Δσ > σ'c  (Cr + Cc)
    """
    if sigma_c <= sigma_v0 * 1.01:  # NC
        return 1
    if sigma_v0 + delta_sigma <= sigma_c:
        return 2
    return 3


# Suelos que experimentan consolidacion primaria
_CONSOLIDABLE_TYPES = {"Arcilla", "Limo"}

# Espesor máximo de sub-estrato para consolidación (S24)
_MAX_SUBLAYER_H = 3.0   # metros

# Espesor máximo de la malla compartida con la que se calcula el aporte de las
# zapatas vecinas en grupo. Con 3,0 m el aporte salía distorsionado (una zapata
# de borde podía recibir más que una interior); con 0,5 m ya converge.
_GROUP_MESH_H = 0.5   # metros


def subdivide_profile(tramos, max_H: float = _MAX_SUBLAYER_H):
    """
    Subdivide la columna compresible en sub-estratos de espesor máximo max_H,
    con los fragmentos de cada estrato ORDENADOS DE MENOR A MAYOR hacia abajo
    (S57).

    Parámetros
    ----------
    tramos : lista de (layer, z_top_ef, z_bot_ef), ordenada por profundidad,
             con los tramos efectivos de las capas compresibles que participan
             del cálculo (ya truncados por Df y por z_inf_abs).
    max_H  : espesor máximo de cada sub-estrato (m).

    Criterio de subdivisión — evolución
    ────────────────────────────────────
    S54 media la rejilla desde el techo de cada estrato (remanente al fondo).
    S55 la cambió a medirse desde el fondo de TODA la columna compresible
    (remanente arriba), pero como esa rejilla global rara vez coincide con
    las fronteras reales entre estratos, y las fronteras cortan siempre,
    podía dejar un fragmento pequeño justo debajo de una partición de max_H:
    para estratos de 0,50 m, 0,40 m, 4,00 m y 6,00 m con columna a 7,15 m,
    S55 daba 0,50 | 0,40 | 0,25 | 3,00 | 0,75 | 2,25 — el 0,75 queda debajo
    del 3,00. S56 alineó la rejilla al fondo de cada estrato por separado,
    lo que evita la desalineación pero pierde el corte fino que la rejilla
    global sí alcanzaba a hacer dentro de un estrato grueso (el mismo
    ejemplo quedaba en 0,50 | 0,40 | 1,00 | 3,00 | 2,25 — un solo remanente
    de 1,00 m en vez de dos fragmentos más finos).

    S57 conserva TODOS los cortes que ya calculaba S55 (rejilla global desde
    el fondo de cada tramo compresible continuo, más las fronteras entre
    estratos) — es decir, el mismo conjunto de longitudes de fragmento —
    pero, dentro de cada estrato, los REORDENA de menor a mayor antes de
    colocarlos, en vez de dejarlos en la posición que les tocó por
    coincidencia con la rejilla global. El mismo ejemplo da ahora
    0,50 | 0,40 | 0,25 | 0,75 | 3,00 | 2,25: los mismos seis fragmentos de
    S55, con el 0,25 y el 0,75 (que sumados son el mismo remanente de 1,00 m
    de S56) puestos en orden ascendente antes del bloque completo de 3,00 m,
    de modo que dentro del estrato nunca hay una partición grande justo
    arriba de una más pequeña. El total y el máximo de max_H por fragmento
    se preservan exactamente — solo cambia el ORDEN dentro de cada estrato,
    nunca la lista de longitudes.

    Entre estratos distintos la transición puede seguir sin ser creciente
    (por ejemplo, el bloque de 3,00 m al fondo de un estrato grueso seguido
    de un estrato vecino más delgado que max_H). Eso no es un defecto: es
    una frontera real entre dos suelos distintos, no un fragmento que el
    algoritmo haya creado, y cae en la zona más profunda —de menor
    gradiente de Δσz—, donde no hace falta refinar.

    Retorna
    -------
    Lista de SimpleNamespace con los mismos atributos que SoilLayer más
    z_top_ef / z_bot_ef, en orden de profundidad creciente.
    """
    import types as _types
    import math as _math

    TOL = 1e-6
    max_H = max_H if max_H and max_H > 1e-3 else _MAX_SUBLAYER_H

    validos = [(la, zt, zb) for la, zt, zb in tramos if (zb - zt) >= 1e-4]
    validos.sort(key=lambda t: t[1])
    if not validos:
        return []

    # ── 1. Agrupar en tramos compresibles continuos ─────────────────────
    corridas = [[validos[0]]]
    for tr in validos[1:]:
        if abs(tr[1] - corridas[-1][-1][2]) <= 1e-4:
            corridas[-1].append(tr)
        else:
            corridas.append([tr])

    # ── 2. Cortes de cada corrida: rejilla global desde el fondo + fronteras ──
    # (misma lógica de S55) — se guarda la longitud de cada fragmento
    # agrupada por el estrato al que pertenece (por id de objeto).
    frag_por_capa: dict = {}
    for corrida in corridas:
        Z0 = corrida[0][1]
        Z1 = corrida[-1][2]
        cortes = {Z0, Z1}
        for _, zt, zb in corrida:
            cortes.add(zt); cortes.add(zb)
        n_full = int(_math.floor((Z1 - Z0) / max_H + TOL))
        for k in range(1, n_full + 1):
            z = Z1 - k * max_H
            if z > Z0 + 1e-4:
                cortes.add(z)

        orden = sorted(cortes)
        limpio = [orden[0]]
        for z in orden[1:]:
            if z - limpio[-1] > 1e-4:
                limpio.append(z)

        for zt, zb in zip(limpio[:-1], limpio[1:]):
            z_mid = (zt + zb) / 2.0
            dueno = next((la for la, a, b in corrida if a - TOL <= z_mid <= b + TOL), None)
            if dueno is None:
                continue
            frag_por_capa.setdefault(id(dueno), []).append(zb - zt)

    # ── 3. Por cada estrato: reordenar sus propios fragmentos ascendente ──
    # y recolocarlos desde su propio techo — mismas longitudes, otro orden.
    subs = []
    for la, zt, zb in validos:
        longs = sorted(frag_por_capa.get(id(la), [zb - zt]))
        n_tot = len(longs)
        cursor = zt
        for i, h in enumerate(longs):
            z0, z1 = cursor, cursor + h
            subs.append(_types.SimpleNamespace(
                name       = la.name if n_tot == 1 else f"{la.name} ({i + 1}/{n_tot})",
                soil_type  = la.soil_type,
                z_top      = la.z_top,
                z_bot      = la.z_bot,
                z_top_ef   = round(z0, 6),
                z_bot_ef   = round(z1, 6),
                Cc         = la.Cc,
                Cs         = la.Cs,
                e0         = la.e0,
                OCR_val    = la.OCR_val,
                gamma      = la.gamma,
                gamma_sat  = la.gamma_sat,
            ))
            cursor = z1
    return subs


def _subdivide_layer(layer, z_top_ef: float, z_bot_ef: float,
                     max_H: float = _MAX_SUBLAYER_H):
    """
    Subdivide el tramo efectivo [z_top_ef, z_bot_ef] de una capa compresible
    en fragmentos de máximo max_H metros.

    Retorna lista de SimpleNamespace con los mismos atributos que SoilLayer
    más los campos z_top_ef / z_bot_ef ya calculados para cada sub-estrato.

    Regla:
        n_sub = ceil(H / max_H)
        H_sub = H / n_sub          ← todos los sub-estratos iguales

    Si H ≤ max_H → devuelve 1 elemento (sin subdivisión real).
    El nombre incluye el índice "(i/n)" cuando n > 1 para que la UI
    y los PDFs sean legibles.
    """
    import types as _types
    import math as _math

    H = z_bot_ef - z_top_ef
    if H < 1e-4:
        return []

    n_sub = max(1, _math.ceil(H / max_H))
    H_sub = H / n_sub

    subs = []
    z_cursor = z_top_ef
    idx = 0
    while z_cursor < z_bot_ef - 1e-9:
        zt = z_cursor
        zb = min(z_cursor + max_H, z_bot_ef)
        # Evitar micro-fragmento final por flotante
        if (z_bot_ef - zb) < 1e-6:
            zb = z_bot_ef

        name = (layer.name if n_sub == 1
                else f"{layer.name} ({idx + 1}/{n_sub})")

        sub = _types.SimpleNamespace(
            name       = name,
            soil_type  = layer.soil_type,
            z_top      = layer.z_top,
            z_bot      = layer.z_bot,
            z_top_ef   = round(zt, 6),
            z_bot_ef   = round(zb, 6),
            Cc         = layer.Cc,
            Cs         = layer.Cs,
            e0         = layer.e0,
            OCR_val    = layer.OCR_val,
            gamma      = layer.gamma,
            gamma_sat  = layer.gamma_sat,
        )
        subs.append(sub)
        z_cursor = zb
        idx += 1

    return subs


def consolidation_settlement_layers(
        B: float, L: float, Df: float,
        q0: float, layers: list,
        Nf: float = 9999.0,
        threshold: float = 0.10,
        criterio: str = "clasico",
        nB: float = 5.0,
        max_H: float = _MAX_SUBLAYER_H,
        gamma_water: float = GAMMA_W) -> dict:
    """
    Asentamiento por consolidación primaria capa por capa.

    Solo se calculan capas de tipo Arcilla o Limo con Cc > 0 que estén
    dentro de la zona de influencia (Δσ >= threshold * q0).

    Subdivisión automática (S24, configurable desde S50): cada estrato
    compresible se divide en sub-estratos de máximo max_H metros para
    mejorar la precisión del promedio de Δσv, que varía con la profundidad.
    Default = _MAX_SUBLAYER_H (3.0 m, comportamiento histórico hasta S49).

    La fórmula logarítmica de consolidación no es lineal en Δσ, así que
    subdividir más fino cambia el resultado cuando Δσ varía mucho dentro
    de un mismo sub-estrato (típicamente cerca de Df, bajo zapatas chicas,
    o en suelo sobreconsolidado con los dos términos Cr+Cc). Ver informe
    de verificación cruzada CimentApp-GEO5 (casos CONSO_1/CONSO_2/sc_mixto,
    Benítez & Gómez 2026): refinar max_H de 3.0 a 0.05 m acercó el
    resultado a GEO5 de forma sustancial en casos con gradiente de Δσ
    pronunciado, y casi no tuvo efecto en otros — no es una corrección
    universal, es una opción para que el usuario ajuste la precisión.

    Para cada sub-estrato se aplica la regla de Simpson:
        Δσ_prom = (Δσ_top + 4·Δσ_mid + Δσ_bot) / 6
        σ'v0    = esfuerzo efectivo al CENTRO del sub-estrato
        σ'c     = OCR × σ'v0

    criterio  : "clasico"     → Δσv = threshold·q₀  (umbral constante, Das)
                "geoestatico" → Δσv = threshold·σ'v(z) (umbral crece con z)
                "nB"          → z_inf = nB × B  (múltiplo fijo de B, empírico)
    nB        : múltiplo n para criterio "nB" (default 5.0).
    max_H     : espesor máximo de sub-estrato en metros (default 3.0 m,
                S24). Valores menores aumentan la precisión y el costo de
                cómputo; ver nota arriba. Debe ser > 0.
    gamma_water : peso unitario del agua (S51), usado en γ' = γsat − γw
                para σ'v0. Default GAMMA_W=9.81 (histórico). Pasar
                state.gamma_water desde el llamador para respetar la
                convención elegida en Módulo 02 (S49 dejó esto pendiente
                aquí explícitamente).

    Casos:
      NC  (OCR=1): Sc = H/(1+e0)·Cc·log10((σ'v0+Δσ)/σ'v0)
      SC caso 2  : Sc = H/(1+e0)·Cs·log10((σ'v0+Δσ)/σ'v0)
      SC caso 3  : Sc = H/(1+e0)·[Cs·log10(σ'c/σ'v0)+Cc·log10((σ'v0+Δσ)/σ'c)]
    """
    max_H = max_H if max_H and max_H > 1e-3 else _MAX_SUBLAYER_H
    B, L = min(B, L), max(B, L)   # B = lado corto, sin importar la orientación en planta
    # Profundidad de influencia
    import types as _types
    _ft = _types.SimpleNamespace(B=B, L=L, Df=Df)
    if criterio == "nB":
        z_inf = find_influence_depth_nB(_ft, n=nB)
    elif criterio == "geoestatico":
        z_inf, _ = find_influence_depth_geostatic(
            _ft, q0, layers=layers, Nf=Nf,
            alpha=threshold, z_max=20.0, gamma_water=gamma_water,
        )
    else:
        z_inf = find_influence_depth(_ft, q0, threshold=threshold,
                                     nx=30, ny=30)
    z_inf_abs, _bed_info = clamp_z_inf_abs_info(Df + z_inf, Df)   # S54
    z_inf = z_inf_abs - Df

    layer_results = []
    Sc_total = 0.0
    skipped  = []   # capas ignoradas con razon

    # ── Tramos compresibles que participan del cálculo ───────────────────
    # S55 — la subdivisión ya no se resuelve capa por capa: primero se reúnen
    # todos los tramos efectivos y luego subdivide_profile() aplica una única
    # rejilla alineada al fondo de cada tramo compresible continuo, de modo
    # que el sub-estrato remanente quede arriba, junto a la zapata.
    tramos = []
    for layer in layers:
        if layer.z_bot <= Df:
            continue

        # Solo suelos cohesivos consolidables
        if not _is_consolidable(layer):
            skipped.append({"name": layer.name,
                            "reason": f"Tipo '{layer.soil_type}' no experimenta consolidacion primaria"})
            continue

        # Nota: z_inf_abs se usa solo para truncar z_bot_ef si la capa lo
        # sobrepasa, pero no para omitir capas completas (Das Cap. 5).

        if layer.Cc <= 1e-6:
            skipped.append({"name": layer.name,
                            "reason": "Cc=0 (no compresible)"})
            continue

        z_top_ef = max(layer.z_top, Df)
        z_bot_ef = min(layer.z_bot, z_inf_abs)   # truncar al limite de influencia
        if (z_bot_ef - z_top_ef) < 1e-4:
            continue
        tramos.append((layer, z_top_ef, z_bot_ef))

    for sub in subdivide_profile(tramos, max_H=max_H):
        # Parámetros de compresibilidad heredados del estrato padre
        e0  = sub.e0      if sub.e0  > 0        else 0.70
        Cc  = sub.Cc
        Cs  = sub.Cs      if sub.Cs  > 0        else Cc / 5.0
        OCR = sub.OCR_val if sub.OCR_val >= 1.0 else 1.0

        H_sub     = sub.z_bot_ef - sub.z_top_ef
        z_top_rel = sub.z_top_ef - Df
        z_mid_abs = (sub.z_top_ef + sub.z_bot_ef) / 2.0
        z_mid_rel = z_mid_abs - Df
        z_bot_rel = sub.z_bot_ef - Df

        # σ'v0 al centro del sub-estrato
        sv0 = _sigma_v0_eff(layers, z_mid_abs, Nf, gamma_water)
        if sv0 < 1e-3:
            sv0 = 1e-3

        sigma_c = OCR * sv0

        # Δσ en los tres puntos (fórmula analítica Boussinesq con Ic — S24)
        ds_top, Ic_top = _delta_sigma_centro_Ic(B, L, q0, z_top_rel)
        ds_mid, Ic_mid = _delta_sigma_centro_Ic(B, L, q0, z_mid_rel)
        ds_bot, Ic_bot = _delta_sigma_centro_Ic(B, L, q0, z_bot_rel)
        ds_prom = (ds_top + 4.0 * ds_mid + ds_bot) / 6.0

        caso = _consolidation_case(sv0, ds_prom, sigma_c)

        if caso == 1:
            arg = (sv0 + ds_prom) / sv0
            Sc = (H_sub / (1 + e0)) * Cc * math.log10(max(arg, 1.0001))
        elif caso == 2:
            arg = (sv0 + ds_prom) / sv0
            Sc = (H_sub / (1 + e0)) * Cs * math.log10(max(arg, 1.0001))
        else:
            arg_r = sigma_c / sv0
            arg_c = (sv0 + ds_prom) / sigma_c
            Sc = (H_sub / (1 + e0)) * (
                Cs * math.log10(max(arg_r, 1.0001)) +
                Cc * math.log10(max(arg_c, 1.0001))
            )

        Sc = max(Sc, 0.0)
        Sc_total += Sc

        layer_results.append({
            "name":      sub.name,
            "soil_type": sub.soil_type,
            "z_top":     sub.z_top,       # límites originales del estrato padre
            "z_bot":     sub.z_bot,
            "z_top_ef":  round(sub.z_top_ef, 4),
            "H_layer":   round(H_sub, 4),
            "e0":        e0,
            "Cc":        Cc,
            "Cs":        Cs,
            "OCR":       OCR,
            # Puntos de Simpson
            "z_top_abs": round(sub.z_top_ef, 4),
            "z_mid_abs": round(z_mid_abs, 4),
            "z_bot_abs": round(sub.z_bot_ef, 4),
            "sv0":       round(sv0, 3),
            "sigma_c":   round(sigma_c, 3),
            "ds_top":    round(ds_top, 3),
            "ds_mid":    round(ds_mid, 3),
            "ds_bot":    round(ds_bot, 3),
            "ds_prom":   round(ds_prom, 3),
            # Factores Ic Boussinesq por punto (un cuadrante; Δσ = q0·4·Ic)
            "Ic_top":    Ic_top,
            "Ic_mid":    Ic_mid,
            "Ic_bot":    Ic_bot,
            "caso":      caso,
            "Sc_mm":     round(Sc * 1000, 4),
            "Sc_acum_mm": 0.0,
        })

    # Acumulado
    acum = 0.0
    for lr in layer_results:
        acum += lr["Sc_mm"]
        lr["Sc_acum_mm"] = round(acum, 4)

    return {
        "Sc_total_mm": round(Sc_total * 1000, 3),
        "layers":      layer_results,
        "n_layers":    len(layer_results),
        "skipped":     skipped,
        "z_inf":       round(z_inf, 3),
        "bedrock":     _bed_info,          # S54 — aviso de truncamiento
        "z_inf_abs":   round(z_inf_abs, 3),
        "threshold":   threshold,
        "criterio":    criterio,
        "nB":          nB,
        "max_H":       max_H,   # S50 — espesor máx. de sub-estrato usado
        "gamma_water": gamma_water,   # S51 — γw usado en σ'v0 bajo NF
        "B": B, "L": L, "Df": Df, "q0": q0, "Nf": Nf,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# TIEMPO DE CONSOLIDACIÓN (S29)
# ═══════════════════════════════════════════════════════════════════════════════
#
# Teoría de Terzaghi — Das 2015, Cap. 9
#
#   Tv = Cv · t / Hdr²          (factor tiempo adimensional)
#
#   U = 0–60 %  →  Tv = π/4 · (U/100)²          (Ec. 9.42)
#   U > 60 %    →  Tv = 1.781 − 0.933·log(100−U%)  (Ec. 9.43)
#
# Hdr = H_drenaje:
#   Drenaje doble vía → Hdr = H_capa / 2
#   Drenaje una vía   → Hdr = H_capa
#
# Detección automática de tipo de drenaje:
#   Se examina qué hay ENCIMA y DEBAJO de cada capa compresible.
#   Suelos permeables: Arena, Grava  →  cara con drenaje libre
#   Superficie del terreno (z_top=0) → cara con drenaje libre
#   Suelos impermeables: Arcilla, Limo, Roca, otro → cara sin drenaje libre
#   Si ambas caras drenan → doble vía
#   Si solo una cara drena → una vía
#
# Cv predeterminados por tipo de suelo (m²/año) — Das Tabla 9.1
#   Arcilla blanda    ~ 0.5–2.0  → default 1.5
#   Limo              ~ 1.0–5.0  → default 3.0
#   Arcilla firme     ~ 0.05–0.5 → default 0.2
#   (Si el usuario ingresa Cv en M02, se usa ese valor)

_CV_DEFAULT: dict[str, float] = {
    "Arcilla": 1.5,    # m²/año
    "Limo":    3.0,
    "Grava":   50.0,
    "Arena":   30.0,
    "Roca":    0.1,
    "otro":    1.0,
}

# Suelos permeables = permiten drenaje en la cara adyacente
_PERMEABLE_TYPES = {"Arena", "Grava"}
# Suelos consolidables (los que calculamos tiempo)
_CONSOLIDABLE_TIEMPO = {"Arcilla", "Limo"}


def _tv_from_u(u_pct: float) -> float:
    """
    Factor tiempo Tv dado el grado de consolidación U (%).
    U en [0, 100].
    Usa las aproximaciones de Das (Ec. 9.42 y 9.43).
    """
    u = max(0.0, min(u_pct, 99.99))
    if u <= 60.0:
        return (math.pi / 4.0) * (u / 100.0) ** 2
    else:
        return 1.781 - 0.933 * math.log10(100.0 - u)


def _u_from_tv(tv: float) -> float:
    """
    Grado de consolidación U (%) dado el factor tiempo Tv.
    Invierte las Ec. 9.42 y 9.43.
    """
    if tv <= 0.0:
        return 0.0
    # Probar con Ec. 9.42 (U ≤ 60%)
    u_try = 100.0 * math.sqrt(4.0 * tv / math.pi)
    if u_try <= 60.0:
        return min(u_try, 100.0)
    # Ec. 9.43 (U > 60%): Tv = 1.781 − 0.933·log(100−U)
    # → log(100−U) = (1.781 − Tv) / 0.933
    # → 100 − U   = 10^((1.781−Tv)/0.933)
    arg = (1.781 - tv) / 0.933
    remainder = 10.0 ** arg
    u = 100.0 - remainder
    return max(0.0, min(u, 100.0))


def _detect_drainage(layer, all_layers: list, Df: float) -> str:
    """
    Detecta automáticamente el tipo de drenaje para una capa compresible.

    Reglas:
      - Cara SUPERIOR drena si: z_top <= Df (superficie libre) O el
        estrato inmediatamente superior es permeable (Arena/Grava).
      - Cara INFERIOR drena si: el estrato inmediatamente inferior
        es permeable (Arena/Grava).
      - Si ambas caras drenan → "doble"
      - Si solo una cara drena → "simple"

    Retorna: "doble" | "simple"
    """
    sorted_layers = sorted(all_layers, key=lambda l: l.z_top)

    # ── Cara superior ──────────────────────────────────────────────────
    drains_top = False
    if layer.z_top <= Df + 1e-4:
        # La zapata está en o sobre la capa → cara superior libre
        drains_top = True
    else:
        # Buscar el estrato que toca z_top por arriba
        for lyr in reversed(sorted_layers):
            if lyr is layer:
                continue
            if abs(lyr.z_bot - layer.z_top) < 1e-4:
                drains_top = lyr.soil_type in _PERMEABLE_TYPES
                break

    # ── Cara inferior ──────────────────────────────────────────────────
    drains_bot = False
    for lyr in sorted_layers:
        if lyr is layer:
            continue
        if abs(lyr.z_top - layer.z_bot) < 1e-4:
            drains_bot = lyr.soil_type in _PERMEABLE_TYPES
            break

    if drains_top and drains_bot:
        return "doble"
    return "simple"


def consolidation_time_layers(
        consolidation_res: dict,
        all_layers: list,
        Df: float,
        cv_overrides: dict | None = None,
        drainage_overrides: dict | None = None,
        t_max_years: float | None = None,
        n_points: int = 300,
) -> dict:
    """
    Calcula la evolución temporal U(t) para cada capa compresible
    y para el sistema global (capa más lenta controla).

    Parámetros
    ----------
    consolidation_res  : dict retornado por consolidation_settlement_layers()
    all_layers         : state.soil_layers (para detectar vecinos)
    Df                 : profundidad de empotramiento (m)
    cv_overrides       : {nombre_capa: cv_m2_año}  — override desde UI M06
    drainage_overrides : {nombre_capa: "doble"|"simple"} — override desde UI M06
    t_max_years        : si None, se calcula automáticamente para U≈99%
    n_points           : puntos de la curva

    Retorna
    -------
    dict con:
      "layers_time": lista de dicts por capa con:
            name, cv, Hdr, drainage, t_90, t_50, t_75, t_95,
            t_arr (array años), U_arr (array %)
      "t_arr_global"  : array de tiempos (años) del sistema
      "U_arr_global"  : array U(%) del sistema (mínimo entre capas = más lenta)
      "t_50_global"   : años para U=50% del sistema
      "t_90_global"   : años para U=90% del sistema
      "t_95_global"   : años para U=95% del sistema
      "t_max_years"   : t máximo del gráfico
      "controlling_layer" : nombre de la capa que controla (más lenta)
    """
    cv_overrides       = cv_overrides or {}
    drainage_overrides = drainage_overrides or {}

    layers_time = []

    for lr in consolidation_res.get("layers", []):
        name      = lr["name"]
        H_layer   = lr["H_layer"]   # metros (ya subdividido)

        # ── Cv: override M06 > campo M02 de la capa padre > default por tipo
        cv_val = cv_overrides.get(name)
        if cv_val is None:
            # Buscar en all_layers por nombre base (sin sufijo "(i/n)")
            import re as _re
            base_name = _re.sub(r'\s*\(\d+/\d+\)$', '', name)
            parent = next(
                (l for l in all_layers if l.name == base_name),
                None
            )
            if parent is not None and getattr(parent, "cv", None) is not None:
                cv_val = parent.cv
            else:
                soil_type = lr.get("soil_type", "Arcilla")
                cv_val = _CV_DEFAULT.get(soil_type, 1.5)

        # ── Tipo de drenaje: override M06 > detección automática
        drainage = drainage_overrides.get(name)
        if drainage is None:
            # Buscar la capa padre en all_layers
            import re as _re2
            base_name2 = _re2.sub(r'\s*\(\d+/\d+\)$', '', name)
            parent2 = next(
                (l for l in all_layers if l.name == base_name2),
                None
            )
            if parent2 is not None:
                drainage = _detect_drainage(parent2, all_layers, Df)
            else:
                drainage = "doble"

        Hdr = H_layer / 2.0 if drainage == "doble" else H_layer

        # ── Tiempos de referencia (hitos) en años
        def _t_for_u(u_pct: float) -> float:
            tv = _tv_from_u(u_pct)
            return tv * Hdr ** 2 / cv_val   # años

        t_50 = _t_for_u(50.0)
        t_75 = _t_for_u(75.0)
        t_90 = _t_for_u(90.0)
        t_95 = _t_for_u(95.0)

        layers_time.append({
            "name":     name,
            "cv":       cv_val,
            "Hdr":      Hdr,
            "H_layer":  H_layer,
            "drainage": drainage,
            "Sc_mm":    lr["Sc_mm"],
            "t_50":     t_50,
            "t_75":     t_75,
            "t_90":     t_90,
            "t_95":     t_95,
        })

    if not layers_time:
        return {
            "layers_time": [],
            "t_arr_global": np.array([0.0]),
            "U_arr_global": np.array([0.0]),
            "t_50_global": 0.0,
            "t_90_global": 0.0,
            "t_95_global": 0.0,
            "t_max_years": 1.0,
            "controlling_layer": "—",
        }

    # ── t_max: usar t_99% de la capa más lenta × 1.05
    t_max_auto = max(
        (_tv_from_u(99.0) * lt["Hdr"] ** 2 / lt["cv"])
        for lt in layers_time
    ) * 1.05
    t_max = t_max_years if t_max_years is not None else t_max_auto
    t_max = max(t_max, 0.1)

    # ── Curvas individuales
    t_arr = np.linspace(0.0, t_max, n_points)
    for lt in layers_time:
        cv_v  = lt["cv"]
        Hdr_v = lt["Hdr"]
        U_arr = np.array([
            _u_from_tv(t * cv_v / Hdr_v ** 2) for t in t_arr
        ])
        lt["t_arr"] = t_arr
        lt["U_arr"] = U_arr

    # ── Curva global: en cada instante t, U_global = min(U_capas)
    # (la capa más lenta limita el sistema)
    U_global = np.min(
        np.stack([lt["U_arr"] for lt in layers_time], axis=0),
        axis=0
    )

    # Identificar capa controlante (la de t_90 mayor)
    ctrl = max(layers_time, key=lambda lt: lt["t_90"])

    def _t_global_for_u(u_target: float) -> float:
        """Interpolación: primer t donde U_global >= u_target."""
        idx = np.searchsorted(U_global, u_target)
        if idx >= len(t_arr):
            return float(t_arr[-1])
        if idx == 0:
            return 0.0
        # Interpolación lineal
        t0, t1 = t_arr[idx-1], t_arr[idx]
        u0, u1 = U_global[idx-1], U_global[idx]
        if abs(u1 - u0) < 1e-9:
            return float(t0)
        return float(t0 + (u_target - u0) * (t1 - t0) / (u1 - u0))

    return {
        "layers_time":       layers_time,
        "t_arr_global":      t_arr,
        "U_arr_global":      U_global,
        "t_50_global":       _t_global_for_u(50.0),
        "t_75_global":       _t_global_for_u(75.0),
        "t_90_global":       _t_global_for_u(90.0),
        "t_95_global":       _t_global_for_u(95.0),
        "t_max_years":       t_max,
        "controlling_layer": ctrl["name"],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# ANÁLISIS DE GRUPO DE CIMENTACIONES
# ═══════════════════════════════════════════════════════════════════════════════
#
# Enfoque: superposición de esfuerzos (Das Cap. 17 + Boussinesq, 1885)
#
#   Δσv_total(i, z) = Δσv_propia(i, z)  +  Σ_{j≠i} Δσv(j→i, z)
#
# Asentamiento elástico en grupo:
#   Se_capa_k = (Δσv_total(z_mid_k) / Es_k) · H_k · (1 − μk²)
#   Se_grupo(i) = FR · If_grupo(i) · Σk Se_capa_k
#   If_grupo(i): recalculado con geometría de i y μs ponderado de sus capas
#
# Consolidación en grupo:
#   Δσ_prom_total = (Δσ_top_total + 4·Δσ_mid_total + Δσ_bot_total) / 6
#   Sc_grupo(i) = Σk Sc_capa(sv0, Δσ_prom_total, NC/SC)
#
# Eficiencia de capacidad portante:
#   η(i) = min(1.0, S_libre_min / (3·B_i))   [Das (2015) Cap. 3]
#   qa_grupo(i) = qa_individual(i) × η(i)
#
# ═══════════════════════════════════════════════════════════════════════════════


def _delta_sigma_boussinesq_offset(
        B: float, L: float, q0: float,
        z: float,
        dx: float, dy: float,
        nx: int = 30, ny: int = 30) -> float:
    """
    Incremento de esfuerzo vertical Δσv en el punto (0, 0, z) producido por
    una zapata B×L con presión q0 cuyo CENTRO está desplazado (dx, dy) respecto
    al punto de evaluación. Versión escalar — usa NumPy internamente.
    """
    if z < 1e-6:
        return float(q0) if (abs(dx) < B / 2 and abs(dy) < L / 2) else 0.0
    return float(_dsv_offset_vec(B, L, q0, z, np.array([dx]), np.array([dy]),
                                  nx, ny)[0])


def _Ic_corner_fadum(a: float, b: float, z: float) -> float:
    """
    Factor de influencia de Boussinesq/Fadum bajo la ESQUINA de un rectángulo
    de dimensiones a × b a profundidad z (Das 2015, Cap. 5 / Fadum 1948).

    Convención: m = a/z, n = b/z  (dimensiones del rectángulo / profundidad).
    Rango: [0, 0.25]  — 0.25 es el máximo (carga uniforme infinita).

    Nota: esta es la fórmula de ESQUINA, distinta a _boussinesq_Ic que usa
    la convención de CENTRO (m=L/B, n=z/(B/2)).
    """
    if z < 1e-9:
        return 0.25
    if a < 1e-9 or b < 1e-9:
        return 0.0
    m = a / z;  n = b / z
    m2 = m * m; n2 = n * n
    A  = math.sqrt(m2 + n2 + 1.0)

    # Término 1 (Das Ec. 5.20)
    num1 = 2.0 * m * n * A * (m2 + n2 + 2.0)
    den1 = (m2 + n2 + 1.0 + m2 * n2) * (m2 + n2 + 1.0)
    T1   = num1 / den1 if den1 > 1e-12 else 0.0

    # Término 2 — arctan con corrección de cuadrante para m²n² > m²+n²+1
    num2 = 2.0 * m * n * A
    den2 = m2 + n2 + 1.0 - m2 * n2
    if abs(den2) < 1e-12:
        T2 = math.pi / 2.0
    elif den2 > 0.0:
        T2 = math.atan(num2 / den2)
    else:
        T2 = math.atan(num2 / den2) + math.pi   # corrección de cuadrante

    return (1.0 / (4.0 * math.pi)) * (T1 + T2)


def _dsv_offset_vec(B: float, L: float, q0: float, z,
                    DX: np.ndarray, DY: np.ndarray,
                    nx: int = 15, ny: int = 15) -> np.ndarray:
    """
    Incremento de esfuerzo vertical Δσv en M puntos receptores producido por
    una zapata B×L (B en X, L en Y — misma convención que tab_capacidad.py:
    FancyBboxPatch((ft.x-ft.B/2, ft.y-ft.L/2), ft.B, ft.L)) con presión
    uniforme q0, evaluado a profundidad z desde la base de la zapata.

    DX, DY : arrays 1D (M,) — desplazamiento del CENTRO de la zapata fuente
             respecto a cada punto receptor (positivo = fuente al este/norte).
    z      : profundidad de evaluación — ESCALAR (misma z para todos los M
             puntos) o array 1D (M,) con una z distinta por punto (S52 —
             habilita superponer en un solo llamado múltiples receptores que
             no comparten la misma profundidad de evaluación, p. ej. porque
             cada uno trunca contra su propio z_inf. Con z escalar el
             resultado es bit-idéntico a la versión anterior).
    Retorna array 1D (M,) con Δσv en kPa.

    Implementación: solución analítica exacta de Boussinesq/Fadum (Das 2015,
    Cap. 5) por superposición de 4 rectángulos con esquina en el receptor.

        F(x, y) = sign(x)·sign(y)·Ic_corner(|x|, |y|, z)
        Ic_total = F(x2,y2) − F(x1,y2) − F(x2,y1) + F(x1,y1)
        Δσv = q0 · Ic_total

    donde x1 = dx−B/2, x2 = dx+B/2, y1 = dy−L/2, y2 = dy+L/2.

    Esta formulación es exacta para cualquier posición del receptor respecto
    a la zapata (dentro, fuera, en el borde) y resuelve el error ~4% que
    tenía la integración numérica para z < B/4 (bug conocido #5, S24).

    Los parámetros nx y ny se mantienen por compatibilidad de firma pero
    ya no se usan.
    """
    DX = np.asarray(DX, dtype=np.float64)
    DY = np.asarray(DY, dtype=np.float64)
    Z  = np.broadcast_to(np.asarray(z, dtype=np.float64), DX.shape)

    result = np.zeros(DX.shape, dtype=np.float64)

    # Puntos con z ~ 0: dentro/fuera de la huella de la zapata (borde superior)
    near0 = Z < 1e-6
    if np.any(near0):
        inside = (np.abs(DX) < B / 2.0) & (np.abs(DY) < L / 2.0)
        result[near0] = np.where(inside[near0], q0, 0.0)

    far = ~near0
    if not np.any(far):
        return result

    DXf = DX[far]; DYf = DY[far]; Zf = Z[far]

    # Coordenadas de las esquinas de la zapata respecto a cada receptor
    # (B a lo largo de X, L a lo largo de Y — S53b)
    X1 = DXf - B / 2.0
    X2 = DXf + B / 2.0
    Y1 = DYf - L / 2.0
    Y2 = DYf + L / 2.0

    def F_vec(Xv: np.ndarray, Yv: np.ndarray, Zv: np.ndarray) -> np.ndarray:
        """
        F vectorizada: sign(x)·sign(y)·Ic_corner(|x|, |y|, z) para arrays.
        Puntos con x≈0 o y≈0 contribuyen 0 (borde exacto del rectángulo).
        """
        out = np.zeros(len(Xv), dtype=np.float64)
        mask = (np.abs(Xv) > 1e-9) & (np.abs(Yv) > 1e-9)
        Xm = Xv[mask]; Ym = Yv[mask]; Zm = Zv[mask]
        ax = np.abs(Xm); ay = np.abs(Ym)
        sx = np.sign(Xm); sy = np.sign(Ym)

        m = ax / Zm;  n = ay / Zm
        m2 = m * m;  n2 = n * n
        A  = np.sqrt(m2 + n2 + 1.0)

        num1 = 2.0 * m * n * A * (m2 + n2 + 2.0)
        den1 = (m2 + n2 + 1.0 + m2 * n2) * (m2 + n2 + 1.0)
        T1   = np.where(den1 > 1e-12, num1 / den1, 0.0)

        num2 = 2.0 * m * n * A
        den2 = m2 + n2 + 1.0 - m2 * n2
        T2   = np.where(
            np.abs(den2) < 1e-12, math.pi / 2.0,
            np.where(den2 > 0.0,
                     np.arctan(num2 / np.where(np.abs(den2) < 1e-12, 1e-12, den2)),
                     np.arctan(num2 / np.where(np.abs(den2) < 1e-12, 1e-12, den2))
                     + math.pi))

        Ic = (1.0 / (4.0 * math.pi)) * (T1 + T2)
        out[mask] = sx * sy * Ic
        return out

    Ic_total = (F_vec(X2, Y2, Zf) - F_vec(X1, Y2, Zf)
                - F_vec(X2, Y1, Zf) + F_vec(X1, Y1, Zf))
    result[far] = q0 * np.maximum(Ic_total, 0.0)
    return result


def group_interaction_matrix(
        footings: list,
        z_eval: float,
        nx: int = 30, ny: int = 30) -> list[list[float]]:
    """
    Matriz de interacción de esfuerzos entre zapatas.

    matrix[i][j] = Δσv que la zapata j produce en el centro de i
                   a profundidad z_eval (relativa a Df).
    matrix[i][i] = Δσv propio de i en su propio centro.

    Parámetros
    ----------
    footings : list[Footing]  — con atributos x, y, B, L, q_act
    z_eval   : float          — profundidad relativa a Df (m)
    """
    n = len(footings)
    matrix = [[0.0] * n for _ in range(n)]

    for i, ft_i in enumerate(footings):
        for j, ft_j in enumerate(footings):
            q0_j = ft_j.q_act if ft_j.q_act > 0 else 0.0
            if q0_j <= 0:
                matrix[i][j] = 0.0
                continue

            if i == j:
                matrix[i][j] = _delta_sigma_boussinesq(
                    ft_j.B, ft_j.L, q0_j, z_eval, nx=nx, ny=ny)
            else:
                dx = ft_j.x - ft_i.x
                dy = ft_j.y - ft_i.y
                matrix[i][j] = _delta_sigma_boussinesq_offset(
                    ft_j.B, ft_j.L, q0_j,
                    z_eval, dx, dy, nx=nx, ny=ny)

    return matrix


def group_bearing_capacity(
        footings: list,
        Df: float,
        cap_ind: dict,
        threshold: float = 0.10,
        NX: int = 12, NY: int = 12) -> list[dict]:
    """
    Capacidad portante en grupo — Método de clusters y falla en bloque.

    Fundamento teórico (Das 2015 Cap. 3 + Terzaghi & Peck 1948):
    ──────────────────────────────────────────────────────────────
    1. Grafo de interacción: dos zapatas i,j interactúan si la separación
       libre entre sus bordes es menor que 3·min(Bi, Bj) [criterio Das].

    2. Clusters por componentes conexas (BFS): grupos de zapatas que se
       influencian mutuamente → cada cluster se analiza como bloque equivalente.

    3. Bloque equivalente por cluster: envolvente mínima del conjunto.
       qa_bloque = min(Terzaghi, Meyerhof) con B_bloque, L_bloque.

    4. Carga real del cluster:
       q_prom_real = P_total / A_bloque   (≠ carga uniforme)

    5. qa_grupo(i) = min(qa_individual(i), qa_bloque_del_cluster)
       Zapatas en cluster de 1 → qa_grupo = qa_individual.

    6. Verificación de estado:
       q_act ≤ 0.90·qa_grupo → OK
       q_act ≤ 1.00·qa_grupo → WARN
       q_act >  1.00·qa_grupo → FALLA

    Boussinesq (Δσv) sigue usándose en asentamientos/consolidación —
    no afecta qa_grupo.

    Parámetros
    ----------
    footings  : list[Footing]  — zapatas con atributos x, y, B, L, q_act, node_id
    Df        : float          — profundidad de cimentación (m)
    cap_ind   : dict           — {node_id: {"qa_T", "qa_M", "qa_min"}}
    threshold : float          — fracción para solapamiento de bulbos (informativo)
    NX, NY    : int            — no usados aquí; conservados por compatibilidad

    Retorna
    -------
    list[dict] — uno por zapata, en el mismo orden que footings:
        node_id          : str
        qa_individual    : float   — qa_min individual (kPa)
        qa_bloque        : float   — capacidad del bloque del cluster (kPa)
        qa_grupo         : float   — min(qa_individual, qa_bloque) (kPa)
        cluster_id       : str     — identificador del cluster ("C1", "C2", ...)
        cluster_size     : int     — número de zapatas en el cluster
        gobierna         : str     — "individual" | "bloque"
        S_min            : float   — separación libre mínima al vecino (m)
        S_crit           : float   — 3·min(Bi, Bvecina) umbral Das (m)
        solapamiento     : bool    — True si alguna vecina está dentro de S_crit
        vecinas_solap    : list    — [{node_id_j, S_libre, S_crit, solapa}]
        interaccion      : str     — "ninguna" | "moderada" | "severa"
        dsv_vecinos      : float   — 0.0 (conservado por compatibilidad UI)
    """
    n = len(footings)

    # ── Paso 1: Calcular S_libre y S_crit para todos los pares ──────────────
    # S_libre(i,j) = distancia centro a centro − half_i − half_j
    # S_crit(i,j)  = 3 · min(Bi, Bj)   [Das 2015, criterio conservador]

    def _s_libre(i, j):
        fi, fj = footings[i], footings[j]
        dist_cc = math.sqrt((fj.x - fi.x)**2 + (fj.y - fi.y)**2)
        # S_libre = dist centro-a-centro − B/2_i − B/2_j
        # Se usa B/2 (semiancho), NO la diagonal, según Das (2015) Cap. 3.
        half_i  = fi.B / 2
        half_j  = fj.B / 2
        return max(dist_cc - half_i - half_j, 0.0)

    def _s_crit(i, j):
        return 3.0 * min(footings[i].B, footings[j].B)

    def _interactuan(i, j):
        return _s_libre(i, j) < _s_crit(i, j)

    # ── Paso 2: BFS para encontrar componentes conexas (clusters) ───────────
    visited  = [False] * n
    clusters = []   # lista de listas de índices

    for start in range(n):
        if visited[start]:
            continue
        comp  = []
        queue = [start]
        visited[start] = True
        while queue:
            node = queue.pop(0)
            comp.append(node)
            for nbr in range(n):
                if not visited[nbr] and nbr != node and _interactuan(node, nbr):
                    visited[nbr] = True
                    queue.append(nbr)
        clusters.append(comp)

    # Asignar ID de cluster a cada zapata
    cluster_id_map = {}   # índice zapata → id string
    for c_idx, comp in enumerate(clusters):
        cid = f"C{c_idx + 1}"
        for ft_idx in comp:
            cluster_id_map[ft_idx] = cid

    # ── Paso 3: Bloque equivalente por cluster ───────────────────────────────
    # Para calcular qa_bloque necesitamos los parámetros del suelo.
    # Los obtenemos del state (mismo perfil usado en cap_ind).
    # Usamos los parámetros ya calculados en cap_ind como referencia:
    # recalculamos Terzaghi y Meyerhof con B_bloque, L_bloque.
    # Si no tenemos acceso al state, usamos qa_individual como fallback.

    try:
        from backend.domain.state import state as _state
        _c     = _state.soil_c
        _phi   = _state.soil_phi
        _g     = _state.soil_gamma
        _gs    = _state.soil_gamma_sat
        _Nf    = _state.Nf
        _FS    = _state.FS
        _incl  = getattr(_state, "inclination", 0.0)
        _profile = getattr(_state, "soil_profile", None)
        # S49 — peso unitario del agua configurable; getattr defensivo por
        # si este bloque llega a ejecutarse contra un state.py sin el campo.
        _gw    = getattr(_state, "gamma_water", 9.81)
        _has_soil = True
    except Exception:
        _has_soil = False

    cluster_block = {}   # cid → {"B_bloque", "L_bloque", "A_bloque",
                         #         "A_zapatas", "P_total", "q_prom_real",
                         #         "qa_bloque", "estado_bloque"}

    for c_idx, comp in enumerate(clusters):
        cid = f"C{c_idx + 1}"

        if len(comp) == 1:
            # Cluster de 1 zapata: no hay bloque
            ft_solo = footings[comp[0]]
            cluster_block[cid] = {
                "B_bloque":     ft_solo.B,
                "L_bloque":     ft_solo.L,
                "A_bloque":     ft_solo.B * ft_solo.L,
                "A_zapatas":    ft_solo.B * ft_solo.L,
                "P_total":      ft_solo.q_act * ft_solo.B * ft_solo.L,
                "q_prom_real":  ft_solo.q_act,
                "qa_bloque":    cap_ind[ft_solo.node_id]["qa_min"],
                "estado_bloque": "individual",
                "footings_ids": [ft_solo.node_id],
            }
            continue

        # Envolvente mínima del cluster
        x_min = min(footings[i].x - footings[i].L / 2 for i in comp)
        x_max = max(footings[i].x + footings[i].L / 2 for i in comp)
        y_min = min(footings[i].y - footings[i].B / 2 for i in comp)
        y_max = max(footings[i].y + footings[i].B / 2 for i in comp)

        L_bloque = max(x_max - x_min, 0.1)
        B_bloque = max(y_max - y_min, 0.1)
        A_bloque = B_bloque * L_bloque

        A_zapatas = sum(footings[i].B * footings[i].L for i in comp)
        P_total   = sum(footings[i].q_act * footings[i].B * footings[i].L
                        for i in comp)
        q_prom_real = P_total / A_bloque if A_bloque > 0 else 0.0

        # Capacidad admisible del bloque
        if _has_soil:
            # Determinar shape para Terzaghi:
            # "cuadrada"   → B/L ∈ [0.95, 1.05]
            # "rectangular"→ B/L ∈ [0.50, 0.95)  (usa factores 1+0.3·B/L)
            # "corrida"    → B/L < 0.50  (bloque muy alargado ≈ viga)
            ratio_bl = B_bloque / L_bloque if L_bloque > 0 else 1.0
            if ratio_bl >= 0.95:
                shape_t = "cuadrada"
            elif ratio_bl >= 0.50:
                shape_t = "rectangular"
            else:
                shape_t = "corrida"
            try:
                t_blk = terzaghi_bearing_capacity(
                    c=_c, phi=_phi, gamma=_g, gamma_sat=_gs,
                    B=B_bloque, Df=Df, shape=shape_t,
                    FS=_FS, Nf=_Nf, profile=_profile, L=L_bloque,
                    gamma_water=_gw)
                m_blk = meyerhof_bearing_capacity(
                    c=_c, phi=_phi, gamma=_g, gamma_sat=_gs,
                    B=B_bloque, L=L_bloque, Df=Df,
                    load_inclination=_incl,
                    FS=_FS, Nf=_Nf, profile=_profile,
                    gamma_water=_gw)
                qa_bloque = min(t_blk["qa"], m_blk["qa"])
            except Exception as _e_blk:
                # Fallback explícito — registrar causa para debug
                import warnings
                warnings.warn(
                    f"group_bearing_capacity: error calculando bloque {cid}: {_e_blk}. "
                    f"Usando min(qa_ind) como fallback.")
                qa_bloque = min(cap_ind[footings[i].node_id]["qa_min"]
                                for i in comp)
        else:
            qa_bloque = min(cap_ind[footings[i].node_id]["qa_min"]
                            for i in comp)

        # Verificación del bloque como entidad global
        if q_prom_real <= qa_bloque:
            estado_bloque = "ok"
        else:
            estado_bloque = "falla_bloque"

        cluster_block[cid] = {
            "B_bloque":      round(B_bloque, 3),
            "L_bloque":      round(L_bloque, 3),
            "A_bloque":      round(A_bloque, 3),
            "A_zapatas":     round(A_zapatas, 3),
            "P_total":       round(P_total, 2),
            "q_prom_real":   round(q_prom_real, 2),
            "qa_bloque":     round(qa_bloque, 2),
            "estado_bloque": estado_bloque,
            "footings_ids":  [footings[i].node_id for i in comp],
        }

    # ── Paso 4: Ensamblar resultado por zapata ───────────────────────────────
    results = []

    for i, ft_i in enumerate(footings):
        qa_ind  = cap_ind[ft_i.node_id]["qa_min"]
        cid     = cluster_id_map[i]
        blk     = cluster_block[cid]
        qa_blk  = blk["qa_bloque"]
        # Tamaño del cluster al que pertenece esta zapata
        c_size = len(next(comp for comp in clusters if i in comp))

        qa_grupo  = min(qa_ind, qa_blk)
        gobierna  = "individual" if qa_ind <= qa_blk else "bloque"

        # Información de vecinas para la UI (informativa)
        vecinas_solap = []
        S_min  = math.inf
        S_crit_min = 0.0

        for j, ft_j in enumerate(footings):
            if i == j:
                continue
            s_lib  = _s_libre(i, j)
            s_crit = _s_crit(i, j)
            if s_lib < S_min:
                S_min      = s_lib
                S_crit_min = s_crit
            solapa = s_lib < s_crit
            vecinas_solap.append({
                "node_id_j": ft_j.node_id,
                "S_libre":   round(s_lib, 3),
                "S_crit":    round(s_crit, 3),
                "solapa":    solapa,
            })

        if math.isinf(S_min):
            S_min      = 0.0
            S_crit_min = 0.0

        solapamiento = any(v["solapa"] for v in vecinas_solap)

        # Clasificación de interacción:
        # Si hay solapamiento (S_libre < S_crit) el cluster tiene >= 2 zapatas,
        # lo que implica reducción potencial. Usamos la reducción real de qa.
        reduccion_pct = (qa_ind - qa_grupo) / qa_ind * 100 if qa_ind > 0 else 0
        if not solapamiento:
            # Ninguna vecina entra en la zona de influencia → ninguna interacción
            interaccion = "ninguna"
        elif reduccion_pct < 5:
            # Solapamiento geométrico pero bloque no gobierna todavía
            interaccion = "moderada"
        elif reduccion_pct < 20:
            interaccion = "moderada"
        else:
            interaccion = "severa"

        vecinas_solap.sort(key=lambda v: v["S_libre"])

        results.append({
            "node_id":       ft_i.node_id,
            "qa_individual": round(qa_ind, 2),
            "qa_bloque":     round(qa_blk, 2),
            "qa_grupo":      round(qa_grupo, 2),
            "cluster_id":    cid,
            "cluster_size":  c_size,
            "cluster_block": blk,
            "gobierna":      gobierna,
            "S_min":         round(S_min, 3),
            "S_crit":        round(S_crit_min, 3),
            "solapamiento":  solapamiento,
            "vecinas_solap": vecinas_solap,
            "interaccion":   interaccion,
            # Compatibilidad con código anterior que acceda a dsv_vecinos
            "dsv_vecinos":   0.0,
        })

    return results


def _resolve_overburden_mode(mode: str | None) -> str:
    """
    S58-FIX-3 — convención de esfuerzo geostático para netear q0 en los
    módulos ELÁSTICOS de grupo.

    Los módulos de grupo tenían cableado q_total_overburden() (esfuerzo
    TOTAL), mientras que el módulo individual (M06) ya respetaba desde S47
    la opción configurable state.elastic_overburden_mode, cuyo valor por
    defecto es "efectivo". El resultado era que la misma zapata, con la
    misma carga y el mismo perfil, arrojaba q0 distinto en M06 y en M07
    cuando el nivel freático estaba por encima del plano de desplante.

    mode=None → se lee state.elastic_overburden_mode (fallback "total" si
    state no está disponible, p. ej. en pruebas sin UI).
    """
    if mode in ("total", "efectivo"):
        return mode
    try:
        from backend.domain.state import state as _st
        return getattr(_st, "elastic_overburden_mode", "total")
    except Exception:
        return "total"


def group_settlements(
        footings: list,
        layers: list,
        Df: float,
        Nf: float,
        location: str = "centro",
        threshold: float = 0.10,
        criterio: str = "clasico",
        if_method: str = "fox",
        progress_cb=None,
        Df_list: list | None = None,
        net_overburden: bool = True,
        nB: float = 5.0,
        overburden_mode: str | None = None) -> list[dict]:
    """
    Asentamiento elástico inmediato en grupo — motor Steinbrenner + superposición.

    Metodología (S29 — rediseño completo, consistente con M06 individual):
    ─────────────────────────────────────────────────────────────────────
    Para cada zapata receptora i:

        Se_grupo(i) = Se_propio(i)  +  Se_vecinos(i)

    Se_propio(i):
        Calculado con elastic_settlement_layers() — exactamente igual que M06
        individual. Motor Steinbrenner/Das (Das Cap. 17), superposición de
        estratos virtuales, factor If y FR aplicados una sola vez al total.
        La profundidad de influencia z_inf_abs[i] sigue el criterio elegido
        (clásico Das o geoestático Mayne-Kulhawy).

    Se_vecinos(i):
        Contribución de cada zapata fuente j ≠ i sobre el receptor i.
        Se calcula como el asentamiento adicional que produce la presión q0_j
        de j en la ubicación de i, usando superposición de Boussinesq con la
        misma formulación Steinbrenner pero con desplazamiento offset (dx, dy).

        Para cada capa elástica k activa bajo i:
            - Límite vertical: min(z_inf_abs[i], z_inf_abs[j])  ← FIX-4 S28
            - Δ_propio_k  = Se_capa_k(q0_i, Steinbrenner, E_k, μ_k)  [sin j]
            - Δ_total_k   = Se_capa_k(q0_i + q0_j_efectivo, ...)
            - Contribución_j_k = max(Δ_total_k − Δ_propio_k, 0)

        En la práctica se implementa con el enfoque incremental por capas
        usando Δσv en el punto medio de cada capa (igual que antes), pero
        acotado correctamente por z_inf_abs[i] para las capas propias.
        El componente propio se obtiene siempre de elastic_settlement_layers
        y el vecino es la diferencia Se_grupo − Se_propio.

    Parámetros
    ──────────
    criterio  : "clasico" | "geoestatico"  — determina z_inf por zapata
    if_method : "fox" | "mayne"            — factor de profundidad If

    progress_cb: callable(pct: int, msg: str) | None
    """
    import types as _types

    n   = len(footings)
    NX, NY = 30, 30

    # S53 — Df absoluto individual por zapata (desde superficie). Si Df_list
    # no se provee, todas usan el Df global (comportamiento previo a S53,
    # idéntico al de group_consolidation_settlements sin Df_list).
    Df_i_list = list(Df_list) if Df_list is not None else [Df] * n
    if len(Df_i_list) != n:
        raise ValueError(
            f"Df_list debe tener {n} elementos (uno por zapata); "
            f"se recibieron {len(Df_i_list)}.")
    Df_min = min(Df_i_list)   # referencia inferior para filtrar estratos

    def _prog(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    _avisos: list[str] = []   # S54 — sustituciones de parámetros, si las hay
    _ob_mode = _resolve_overburden_mode(overburden_mode)   # S58-FIX-3

    # ── 1. Presión neta de cada zapata (σv0 según convención elegida) ───
    # S28-FIX-1: elástico usa σv0 total (q_total_overburden), consistente
    # con M06 individual corregido en S27.
    # S28-FIX-2: fallback q0 < 1 → 1.0 (mínimo numérico, no ft.q_act).
    # S53 — la sobrecarga se descuenta con el Df propio de cada zapata,
    # salvo en modo "bruto" (P/A), donde no se resta (net_overburden=False).
    _prog(0, "Calculando presiones netas…")
    q0s = []
    for i, ft in enumerate(footings):
        if net_overburden:
            _prof_i = SoilProfile(layers, Nf=Nf, Df=Df_i_list[i])
            # S58-FIX-3 — misma convención que M06 individual (configurable),
            # antes cableado a q_total_overburden().
            q_sob_i = q_overburden_by_mode(_prof_i, Df_i_list[i], _ob_mode)
            q0 = max(ft.q_act - q_sob_i, 0.0)
        else:
            q0 = ft.q_act
        if q0 < 1.0:
            q0 = 1.0
        q0s.append(q0)

    # ── 2. Profundidades de influencia por zapata (según criterio elegido) ─
    # S29: se respeta el criterio clásico/geoestático igual que M06 individual.
    _prog(8, "Calculando profundidades de influencia…")
    # S54 — z_inf por zapata acoplado al grupo (clásico/geoestático:
    # incluye el Δσv de TODAS las vecinas; n·B: según group_nB_mode),
    # ya truncado al límite de estrato incompresible de M02.
    _bed_infos = []
    z_inf_abs = group_z_inf_abs_list(
        footings, q0s, Df_i_list, layers, Nf=Nf,
        criterio=criterio, threshold=threshold, nB=nB, info_out=_bed_infos,
        nx=NX, ny=NY)

    # S53b — profundidad de influencia del GRUPO = la mayor de todas.
    # El aporte de las vecinas se integra hasta aquí (no hasta el z_inf
    # propio del receptor ni hasta min(i,j)): el bulbo de una zapata vecina
    # más grande sigue esforzando el suelo por debajo del bulbo propio del
    # receptor, y esa capa SÍ se comprime y SÍ hace asentar al receptor.
    # Es además la misma política que ya usaba group_consolidation_settlements
    # (z_inf_max), de modo que ambos motores quedan consistentes.
    z_inf_max = max(z_inf_abs)

    # ── 3. Se_propio con motor Steinbrenner (= M06 individual exacto) ────
    # Este es EL cálculo propio. Se usa directamente como Se_propio en el
    # resultado final — no se recalcula con otro método.
    _prog(15, "Calculando Se_propio (Steinbrenner)…")
    Se_propios_res = []
    for i, ft in enumerate(footings):
        res = elastic_settlement_layers(
            B=ft.B, L=ft.L, Df=Df_i_list[i],      # S53 — Df propio del receptor
            q0=q0s[i], layers=layers,
            location=location,
            threshold=threshold,
            criterio=criterio,
            if_method=if_method,
            Nf=Nf,
            nB=nB,                # S54 — antes se perdía y usaba el default n=5
        )
        Se_propios_res.append(res)

    Se_propios_mm = [r["Se_total_mm"] for r in Se_propios_res]

    # ── 4. Capas elásticas activas bajo Df ───────────────────────────────
    # S53 — se consideran activas las capas bajo la zapata MENOS profunda del
    # grupo (Df_min); el receptor i solo integra las que quedan bajo su Df_i.
    active_layers = [la for la in layers if la.z_bot > Df_min and la.E > 0]
    if not active_layers:
        _prog(100, "Sin capas elásticas activas.")
        return [{
            "node_id":        ft.node_id,
            "Df_i":           Df_i_list[i],
            "Se_propio_mm":   round(Se_propios_mm[i], 3),
            "Se_vecinos_mm":  0.0,
            "Se_grupo_mm":    round(Se_propios_mm[i], 3),
            "contribuciones": [],
            "incremento_pct": 0.0,
        } for i, ft in enumerate(footings)]

    # Preparar arrays de propiedades por capa
    Es_arr = np.array([layer_Es(la, _avisos) for la in active_layers])
    mu_arr = np.array([layer_mu(la, _avisos) for la in active_layers])

    # ── 5. Superposición de esfuerzos vecinos — punto medio por capa ─────
    # Para cada receptor i, se acumula el esfuerzo de todas las zapatas j≠i
    # en el punto medio de cada capa activa, respetando min(z_inf_i, z_inf_j).
    # S29: el esfuerzo se evalúa en el punto medio de la capa TRUNCADA a
    # min(z_inf_i, z_inf_j), igual que en group_consolidation_settlements.
    #
    # S52 — vectorizado: para cada fuente j y capa k, se evalúan TODOS los
    # receptores i en un solo llamado a _dsv_offset_vec (arrays DX/DY/Z de
    # longitud n) en vez de un llamado escalar por cada (j, i, k). Reduce el
    # número de llamadas de O(n²·nk) a O(n·nk) — misma fórmula, mismo
    # truncamiento por receptor (z_limit depende de i), solo agrupado.
    _prog(25, "Superponiendo esfuerzos de vecinas…")

    # dsv_vecinos[i, k]: Δσv acumulado de TODAS las fuentes j≠i en capa k de i
    n_al = len(active_layers)
    dsv_vecinos = np.zeros((n, n_al), dtype=np.float64)

    z_inf_abs_arr = np.array(z_inf_abs, dtype=np.float64)
    fx = np.array([ft.x for ft in footings], dtype=np.float64)
    fy = np.array([ft.y for ft in footings], dtype=np.float64)
    Df_arr = np.array(Df_i_list, dtype=np.float64)   # S53 — Df por receptor i

    for j, ft_j in enumerate(footings):
        q0_j = q0s[j]
        if q0_j <= 0:
            continue
        dx_arr = ft_j.x - fx   # (n,) — dx para TODOS los receptores i
        dy_arr = ft_j.y - fy
        # S53b — antes: min(z_inf_i, z_inf_j), que truncaba el aporte de una
        # vecina grande al bulbo (más somero) del receptor. Ahora se integra
        # hasta z_inf_max del grupo, coherente con el H usado en el paso 6.
        z_limit_arr = np.full(n, z_inf_max, dtype=np.float64)

        for k, la in enumerate(active_layers):
            # S53 — el techo efectivo de la capa se mide desde el Df del
            # receptor i (array), no desde un Df global escalar.
            z_top_ef_arr = np.maximum(la.z_top, Df_arr)      # (n,)
            z_bot_ef_arr = np.minimum(la.z_bot, z_limit_arr)
            H_arr = z_bot_ef_arr - z_top_ef_arr
            valid = H_arr >= 1e-4
            if not np.any(valid):
                continue
            # profundidad relativa al Df del receptor i
            z_mid_rel_arr = (z_top_ef_arr + z_bot_ef_arr) / 2.0 - Df_arr
            dsv_k = _dsv_offset_vec(
                ft_j.B, ft_j.L, q0_j, z_mid_rel_arr,
                dx_arr, dy_arr, NX, NY)
            dsv_k = np.where(valid, dsv_k, 0.0)
            dsv_k[j] = 0.0   # excluir auto-contribución (i == j)
            dsv_vecinos[:, k] += dsv_k

    _prog(65, "Calculando Se_vecinos y Se_grupo…")

    # ── 6. Se_vecinos por zapata ─────────────────────────────────────────
    # Para cada receptor i: Se_vecinos = FR · If_i · Σk [Δσv_vecinos_k · H_k · (1-μk²)/Es_k]
    # If_i se obtiene de Se_propios_res (mismo If que usó elastic_settlement_layers).
    # Se guarda también la suma CRUDA (sin FR·If) para permitir activar/
    # desactivar las correcciones desde la UI sin recalcular el motor
    # (mismo patrón que _get_Se_correg en tab_asentamientos.py — S52).
    Se_vecinos_arr     = np.zeros(n, dtype=np.float64)
    Se_vecinos_sum_arr = np.zeros(n, dtype=np.float64)   # cruda, sin FR·If

    for i, ft in enumerate(footings):
        Df_i = Df_i_list[i]                       # S53 — Df propio del receptor
        If_i = Se_propios_res[i]["If"]
        Se_v = 0.0
        for k, la in enumerate(active_layers):
            z_top_ef = max(la.z_top, Df_i)
            # S53b — mismo límite que se usó para evaluar Δσv (z_inf_max),
            # antes era z_inf_abs[i] y no coincidía con el punto medio usado.
            z_bot_ef = min(la.z_bot, z_inf_max)
            H = z_bot_ef - z_top_ef
            if H < 1e-4:
                continue
            Es_k = Es_arr[k]
            mu_k = mu_arr[k]
            Se_v += dsv_vecinos[i, k] * H * (1.0 - mu_k**2) / Es_k
        Se_vecinos_sum_arr[i] = Se_v * 1000.0            # m → mm, sin FR·If
        Se_vecinos_arr[i]     = FR * If_i * Se_v * 1000.0  # m → mm

    # ── 7. Contribuciones individuales por zapata vecina (para UI) ───────
    # contribs_mat guarda el valor CRUDO (sin FR·If); se hornea FR·If_i al
    # ensamblar para mantener la misma relación que Se_vecinos_arr.
    # S52 — mismo patrón de vectorización que la sección 5: un llamado por
    # (j, k) cubre todos los receptores i a la vez.
    _prog(82, "Calculando contribuciones individuales…")
    contribs_mat = np.zeros((n, n), dtype=np.float64)

    for j, ft_j in enumerate(footings):
        q0_j = q0s[j]
        if q0_j <= 0:
            continue
        dx_arr = ft_j.x - fx
        dy_arr = ft_j.y - fy
        z_limit_arr = np.full(n, z_inf_max, dtype=np.float64)   # S53b
        Se_contrib_arr = np.zeros(n, dtype=np.float64)

        for k, la in enumerate(active_layers):
            z_top_ef_arr = np.maximum(la.z_top, Df_arr)     # S53 — por receptor
            z_bot_ef_arr = np.minimum(la.z_bot, z_limit_arr)
            H_arr = z_bot_ef_arr - z_top_ef_arr
            valid = H_arr >= 1e-4
            if not np.any(valid):
                continue
            z_mid_rel_arr = (z_top_ef_arr + z_bot_ef_arr) / 2.0 - Df_arr
            dsv_j_k = _dsv_offset_vec(
                ft_j.B, ft_j.L, q0_j, z_mid_rel_arr,
                dx_arr, dy_arr, NX, NY)
            Es_k = Es_arr[k]; mu_k = mu_arr[k]
            Se_contrib_arr += np.where(
                valid, dsv_j_k * H_arr * (1.0 - mu_k**2) / Es_k, 0.0)

        Se_contrib_arr[j] = 0.0   # excluir auto-contribución (i == j)
        contribs_mat[:, j] = Se_contrib_arr * 1000.0   # cruda, sin FR·If

    # ── 8. Ensamblar resultados ──────────────────────────────────────────
    _prog(95, "Ensamblando resultados…")
    results = []
    for i, ft in enumerate(footings):
        FR_i = FR
        If_i = Se_propios_res[i]["If"]
        Se_p_sum = float(Se_propios_res[i]["Se_sum_mm"])   # cruda, sin FR·If
        Se_v_sum = float(Se_vecinos_sum_arr[i])            # cruda, sin FR·If
        Se_p = float(Se_propios_mm[i])                     # horneada (FR·If)
        Se_v = float(Se_vecinos_arr[i])                     # horneada (FR·If)
        Se_g = Se_p + Se_v
        inc_pct = (Se_v / Se_p * 100.0) if Se_p > 1e-6 else 0.0

        # Contribuciones por zapata vecina (para UI) — valores crudos y
        # horneados, ambos escalados para sumar exactamente Se_v_sum / Se_v.
        contribs = [
            {"node_id_j":       footings[j].node_id,
             "delta_Se_sum_mm": round(float(contribs_mat[i, j]), 4)}
            for j in range(n)
            if j != i and contribs_mat[i, j] > 1e-6
        ]
        total_contrib = sum(c["delta_Se_sum_mm"] for c in contribs)
        if total_contrib > 1e-6 and Se_v_sum > 1e-6:
            scale = Se_v_sum / total_contrib
            for c in contribs:
                c["delta_Se_sum_mm"] = round(c["delta_Se_sum_mm"] * scale, 4)
        for c in contribs:
            c["delta_Se_mm"] = round(c["delta_Se_sum_mm"] * FR_i * If_i, 4)
        contribs.sort(key=lambda x: x["delta_Se_mm"], reverse=True)

        results.append({
            "node_id":            ft.node_id,
            "bedrock":       merge_bedrock_infos(_bed_infos),   # S54
            "z_inf_abs":     round(z_inf_abs[i], 3),   # S54 — z_inf propio
            "z_inf":         round(z_inf_abs[i] - Df_i_list[i], 3),
            "avisos":        _dedup_avisos(_avisos),            # S54
            "Df_i":               Df_i_list[i],
            "Se_propio_mm":       round(Se_p, 3),
            "Se_vecinos_mm":      round(max(Se_v, 0.0), 3),
            "Se_grupo_mm":        round(Se_g, 3),
            # ── Crudos (sin FR·If) + factores — para toggle en UI (S52) ──
            "Se_propio_sum_mm":   round(Se_p_sum, 3),
            "Se_vecinos_sum_mm":  round(max(Se_v_sum, 0.0), 3),
            "FR":                 FR_i,
            "If":                 If_i,
            "contribuciones":     contribs,
            "incremento_pct":     round(inc_pct, 1),
        })

    _prog(100, "Asentamientos en grupo listos.")
    return results


def group_consolidation_settlements(
        footings: list,
        layers: list,
        Df: float,
        Nf: float,
        threshold: float = 0.10,
        criterio: str = "clasico",
        progress_cb=None,
        Df_list: list | None = None,
        max_H: float = _MAX_SUBLAYER_H,
        gamma_water: float = GAMMA_W,
        net_overburden: bool = True,
        nB: float = 5.0) -> list[dict]:
    """
    Consolidación primaria en grupo — superposición de esfuerzos (S29/S42).

    Enfoque (Das Cap. 5 + Boussinesq):

        Δσv_total(i, z) = Δσv_propia(i, z)  +  Σ_{j≠i} Δσv(j→i, z)

    Para cada sub-estrato compresible k bajo la zapata i:

        Regla de Simpson correcta (S29):
            Los 3 puntos (top, mid, bot) se evalúan en coordenadas ABSOLUTAS
            de z. Para cada fuente j se convierte a z_rel_j = z_abs − Df_j
            antes de llamar _dsv_offset_vec. Zeroing selectivo: si el punto
            z_abs cae fuera de z_limit_ij o por encima del nivel de la fuente
            j (z_rel_j ≤ 0), el aporte de j es 0. Esto preserva la validez
            de la cuadratura incluso cuando las zapatas tienen Df distintos.

        Δσ_prom = (Δσ_top + 4·Δσ_mid + Δσ_bot) / 6
        Sc = función_consolidación_completa(sv0, Δσ_prom_total)

    Criterio de profundidad de influencia (S29):
        "clasico"     → find_influence_depth   (Δσv = threshold·q₀)
        "geoestatico" → find_influence_depth_geostatic (Δσv = threshold·σ'v)

    Subdivisión automática (S24): estratos compresibles → sub-estratos ≤ 3m.

    Sc_propio(i): Δσv_propia únicamente (= M06 individual).
    Sc_vecinos(i) = Sc_grupo − Sc_propio.

    Parámetros
    ----------
    Df       : Df global de referencia (fallback si Df_list es None).
    Df_list  : lista de Df ABSOLUTOS (desde superficie) uno por zapata en el
               mismo orden que `footings`. Si se provee, cada zapata usa su
               propio Df para: presión de sobrecarga q_sob, profundidad de
               influencia z_inf, y selección de estratos compresibles.
               Si es None, todos los footings usan `Df` (comportamiento S29).
    progress_cb: callable(pct: int, msg: str) | None
    max_H       : espesor máximo de sub-estrato en metros (S51 — antes fijo
                  en 3.0 m sin exponerse aquí, a diferencia de M06 individual
                  que ya lo tenía desde S50). Mismo criterio que
                  consolidation_settlement_layers: valores menores (p. ej.
                  0.05 m) acercan el resultado a GEO5 a costa de más
                  sub-estratos calculados y una memoria de cálculo más larga.
    gamma_water : peso unitario del agua (S51), usado en γ' = γsat − γw
                  para toda σ'v0 de este cálculo (presión de sobrecarga y
                  esfuerzo efectivo por capa). Pasar state.gamma_water desde
                  el llamador para respetar la convención elegida en Módulo
                  02 (S49 dejó esto pendiente aquí explícitamente — ver
                  README S49, "No modificado").
    """
    import types as _types
    _CONSOLIDABLE = {"Arcilla", "Limo"}
    NX, NY = 30, 30

    def _prog(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    n = len(footings)

    # ── 0. Df por zapata ────────────────────────────────────────────────────
    # Df_i_list[i] = Df absoluto desde superficie para cada zapata.
    # Si Df_list no se provee, todos usan el Df global (comportamiento S29).
    Df_i_list = list(Df_list) if Df_list is not None else [Df] * n
    if len(Df_i_list) != n:
        raise ValueError(
            f"Df_list debe tener {n} elementos (uno por zapata); "
            f"se recibieron {len(Df_i_list)}.")
    Df_min = min(Df_i_list)   # referencia inferior para filtrar estratos

    # ── 1. Presiones netas — consolidación usa σ'v0 EFECTIVA ────────────
    # S42: q_sob calculado con el Df INDIVIDUAL de cada zapata.
    # S28-FIX-2: fallback q0 < 1 → 1.0 (mínimo numérico).
    # S53 — en modo "bruto" (P/A) no se resta el esfuerzo geostático.
    _prog(0, "Calculando presiones netas…")
    q0s = []
    for ft, Df_i in zip(footings, Df_i_list):
        if net_overburden:
            q_sob_i = _sigma_v0_eff(layers, Df_i, Nf, gamma_water)
            q0 = max(ft.q_act - q_sob_i, 0.0)
        else:
            q0 = ft.q_act
        if q0 < 1.0:
            q0 = 1.0
        q0s.append(q0)

    compresibles_orig = [la for la in layers
                         if _is_consolidable(la)
                         and la.Cc > 1e-6
                         and la.z_bot > Df_min]

    if not compresibles_orig:
        _prog(100, "Sin capas compresibles.")
        Sc_refs = []
        for i, ft in enumerate(footings):
            res = consolidation_settlement_layers(
                B=ft.B, L=ft.L, Df=Df_i_list[i], q0=q0s[i],
                layers=layers, Nf=Nf, threshold=threshold,
                criterio=criterio, max_H=max_H, gamma_water=gamma_water)
            Sc_refs.append(res["Sc_total_mm"])
        return [{
            "node_id": ft.node_id,
            "Sc_propio_mm": round(Sc_refs[i], 3),
            "Sc_vecinos_mm": 0.0,
            "Sc_grupo_mm": round(Sc_refs[i], 3),
            "contribuciones": [], "incremento_pct": 0.0, "layers_grupo": [],
            "max_H": max_H, "gamma_water": gamma_water,
        } for i, ft in enumerate(footings)]

    # ── 2. Profundidades de influencia por zapata (según criterio) ───────
    # S42: cada zapata usa su propio Df_i como base de referencia.
    _prog(10, "Calculando profundidades de influencia…")
    # S54 — z_inf por zapata acoplado al grupo (clásico/geoestático:
    # incluye el Δσv de TODAS las vecinas; n·B: según group_nB_mode),
    # ya truncado al límite de estrato incompresible de M02.
    _bed_infos = []
    z_inf_abs = group_z_inf_abs_list(
        footings, q0s, Df_i_list, layers, Nf=Nf,
        criterio=criterio, threshold=threshold, nB=nB, info_out=_bed_infos, gamma_water=gamma_water,
        nx=NX, ny=NY)

    # ── 2b. Subdivisión — extender hasta z_inf_max ───────────────────────
    # Desde Df_min para cubrir las zapatas más someras.
    # S51: max_H expuesto en la firma (antes fijo en _MAX_SUBLAYER_H=3.0 m
    # sin posibilidad de refinar, a diferencia de M06 individual desde S50).
    z_inf_max = max(z_inf_abs)
    # S55 — rejilla alineada al fondo de cada tramo compresible continuo:
    # el remanente queda arriba, junto a la zapata. Ver subdivide_profile().
    compresibles = subdivide_profile(
        [(la, max(la.z_top, Df_min), min(la.z_bot, z_inf_max))
         for la in compresibles_orig],
        max_H=min(max_H, _GROUP_MESH_H))

    if not compresibles:
        _prog(100, "Sin capas compresibles tras subdivisión.")
        return [{
            "node_id": ft.node_id,
            "Sc_propio_mm": 0.0, "Sc_vecinos_mm": 0.0,
            "Sc_grupo_mm": 0.0,
            "contribuciones": [], "incremento_pct": 0.0, "layers_grupo": [],
            "max_H": max_H, "gamma_water": gamma_water,
        } for ft in footings]

    # ── 3. Función de consolidación ──────────────────────────────────────
    def _sc_capa(sv0, ds, H, e0, Cc, Cs, sigma_c):
        caso = _consolidation_case(sv0, ds, sigma_c)
        arg  = lambda num, den: max(num / max(den, 1e-9), 1.0001)
        if caso == 1:
            return (H / (1 + e0)) * Cc * math.log10(arg(sv0 + ds, sv0))
        elif caso == 2:
            return (H / (1 + e0)) * Cs * math.log10(arg(sv0 + ds, sv0))
        else:
            return (H / (1 + e0)) * (
                Cs * math.log10(arg(sigma_c, sv0)) +
                Cc * math.log10(arg(sv0 + ds, sigma_c)))

    # ── 4. Esfuerzo total en 3 puntos de Simpson ─────────────────────────
    # S42: z_pts en coordenadas ABSOLUTAS (no relativas a Df global).
    # Para cada fuente j: z_rel_j = z_abs − Df_j (profundidad bajo la base de j).
    # Zeroing doble:
    #   a) z_abs > z_limit_ij  → fuera de la zona de influencia.
    #   b) z_rel_j ≤ 0         → el punto está por encima de la base de la fuente j
    #                             (la fuente no aporta esfuerzo sobre su propio nivel).
    # El receptor i solo integra estratos con z_abs > Df_i (ver paso 5).
    _prog(20, "Superponiendo esfuerzos (Simpson — geometría fija)…")
    nk = len(compresibles)

    # ds_total[i, k, p]: Δσv acumulado de TODAS las fuentes en receptor i,
    #                    sub-estrato k, punto Simpson p ∈ {top=0, mid=1, bot=2}
    ds_total  = np.zeros((n, nk, 3), dtype=np.float64)
    # ds_propio[i, k, p]: solo aporte de la fuente propia i→i
    ds_propio = np.zeros((n, nk, 3), dtype=np.float64)

    # Pre-calcular los 3 puntos de Simpson en z ABSOLUTO
    z_pts = []
    for sub in compresibles:
        z_te = max(sub.z_top_ef, Df_min)
        z_be = min(sub.z_bot_ef, z_inf_max)
        z_top_abs = z_te
        z_mid_abs = (z_te + z_be) / 2.0
        z_bot_abs = z_be
        z_pts.append((z_top_abs, z_mid_abs, z_bot_abs))

    # S52 — vectorizado: para cada fuente j, sub-estrato k y punto de Simpson
    # p, se evalúan TODOS los receptores i en un solo llamado a
    # _dsv_offset_vec (arrays de longitud n) en vez de un llamado escalar
    # por cada (j, i, k, p). Reduce el número de llamadas de O(n²·nk·3) a
    # O(n·nk·3). Válido porque:
    #   - z_pts[k] (z_top_abs/z_mid_abs/z_bot_abs) no depende de i ni de j.
    #   - La condición (b) [z_rel_j ≤ 0] tampoco depende de i (solo de j,
    #     Df_j y z_abs) — si se cumple, aporta 0 a TODOS los receptores.
    #   - z_limit_ij = min(z_inf_abs[i], z_inf_abs[j]) — con i==j da
    #     trivialmente z_inf_abs[i], igual que la rama is_self original.
    z_inf_abs_arr = np.array(z_inf_abs, dtype=np.float64)
    fx = np.array([ft.x for ft in footings], dtype=np.float64)
    fy = np.array([ft.y for ft in footings], dtype=np.float64)

    for j, ft_j in enumerate(footings):
        Df_j  = Df_i_list[j]
        q0_j  = q0s[j]
        if q0_j <= 0:
            continue

        dx_arr = ft_j.x - fx   # (n,) — dx para TODOS los receptores i
        dy_arr = ft_j.y - fy
        # S53b — antes min(z_inf_i, z_inf_j): anulaba el esfuerzo de la vecina
        # por debajo del bulbo más somero, pese a que H_g ya se integraba
        # hasta z_inf_max. Ahora ambos usan el mismo límite del grupo.
        z_limit_arr = np.full(n, z_inf_max, dtype=np.float64)   # (n,)

        for k, sub in enumerate(compresibles):
            z_top_abs, z_mid_abs, z_bot_abs = z_pts[k]

            for p, z_abs in enumerate([z_top_abs, z_mid_abs, z_bot_abs]):
                # b) El punto está por encima de la base de la fuente j
                #    (no depende de i → si falla, aporta 0 a todo el grupo)
                z_rel_j = z_abs - Df_j
                if z_rel_j < -1e-9:
                    continue
                # S58-FIX-1 — el punto que cae EXACTAMENTE en la base de la
                # fuente j (z_rel_j = 0) recibe Δσ = q0_j, no 0. La guarda
                # original (<= 1e-9) lo anulaba, sesgando a la baja el primer
                # punto de la regla de Simpson de cada zapata sobre sí misma.
                # El error crecía con el espesor del primer sub-estrato: con
                # max_H = 3,0 m llegaba a −90 % del Δσ del tramo superior.
                # _dsv_offset_vec es estable en z → 0 (devuelve q0 bajo el
                # centro y 0 fuera del área cargada), así que basta con
                # desplazar el punto un epsilon por debajo de la base.
                z_rel_j = max(z_rel_j, 1e-6)
                # a) Fuera de la zona de influencia conjunta (por receptor)
                mask = z_abs <= z_limit_arr + 1e-6
                if not np.any(mask):
                    continue
                dsv_vals = _dsv_offset_vec(
                    ft_j.B, ft_j.L, q0_j, z_rel_j,
                    dx_arr, dy_arr, NX, NY)
                dsv_vals = np.where(mask, dsv_vals, 0.0)
                ds_total[:, k, p] += dsv_vals
                ds_propio[j, k, p] += dsv_vals[j]

    # ── 5. Sc_propio y Sc_grupo por zapata ──────────────────────────────
    _prog(65, "Calculando Sc_propio y Sc_grupo…")
    Sc_propios_calc = np.zeros(n)
    Sc_grupos       = np.zeros(n)
    layers_grupo    = [[] for _ in range(n)]

    for i, (ft_i, Df_i) in enumerate(zip(footings, Df_i_list)):
        for k, sub in enumerate(compresibles):
            z_top_abs, z_mid_abs, z_bot_abs = z_pts[k]
            # El receptor i solo integra estratos por debajo de su propio Df_i
            z_te_g = max(sub.z_top_ef, Df_i)
            z_be_g = min(sub.z_bot_ef, z_inf_max)
            H_g    = z_be_g - z_te_g
            if H_g < 1e-4:
                continue

            # H_propio: espesor dentro de z_inf_abs[i]
            z_be_p = min(sub.z_bot_ef, z_inf_abs[i])
            H_p    = max(z_be_p - z_te_g, 0.0)

            e0      = sub.e0      if sub.e0  > 0        else 0.70
            Cc      = sub.Cc
            Cs      = sub.Cs      if sub.Cs  > 0        else Cc / 5.0
            OCR     = sub.OCR_val if sub.OCR_val >= 1.0 else 1.0
            z_mid_abs_g = (z_te_g + z_be_g) / 2.0
            sv0     = max(_sigma_v0_eff(layers, z_mid_abs_g, Nf, gamma_water), 1e-3)
            sigma_c = OCR * sv0

            # Simpson propio
            ds_prom_p = 0.0
            Sc_p_capa = 0.0
            if H_p >= 1e-4:
                dp0, dp1, dp2 = ds_propio[i, k, 0], ds_propio[i, k, 1], ds_propio[i, k, 2]
                ds_prom_p = (dp0 + 4.0 * dp1 + dp2) / 6.0
                Sc_p_capa = _sc_capa(sv0, ds_prom_p, H_p, e0, Cc, Cs, sigma_c)
                Sc_propios_calc[i] += Sc_p_capa

            # Simpson total
            dt0, dt1, dt2 = ds_total[i, k, 0], ds_total[i, k, 1], ds_total[i, k, 2]
            ds_prom_t = (dt0 + 4.0 * dt1 + dt2) / 6.0
            Sc_t_capa = _sc_capa(sv0, ds_prom_t, H_g, e0, Cc, Cs, sigma_c)
            Sc_grupos[i] += Sc_t_capa

            ds_v = ds_prom_t - ds_prom_p
            caso = _consolidation_case(sv0, ds_prom_t, sigma_c)
            layers_grupo[i].append({
                "name":       sub.name,
                "soil_type":  sub.soil_type,
                "z_top":      round(z_te_g, 3),
                "z_bot":      round(z_be_g, 3),
                "H_layer":    round(H_g, 4),
                "sv0":        round(sv0, 3),
                "sigma_c":    round(sigma_c, 3),
                "OCR":        round(OCR, 2),
                "Cc":         round(Cc, 4),
                "Cs":         round(Cs, 4),
                "e0":         round(e0, 3),
                "ds_propio":  round(ds_prom_p, 3),
                "ds_vecinos": round(ds_v, 3),
                "ds_total":   round(ds_prom_t, 3),
                "caso":       caso,
                "Sc_mm":      round(Sc_t_capa * 1000.0, 4),
            })

    Sc_propios_mm = Sc_propios_calc * 1000.0
    Sc_grupos_mm  = Sc_grupos       * 1000.0
    # S58-FIX-2 — se conserva el Sc_propio calculado SOBRE LA MALLA COMPARTIDA
    # antes de que el paso 6b lo sustituya por el valor exacto de M06. Es el
    # término que hay que restar a Sc_grupo para aislar el efecto de grupo sin
    # arrastrar el sesgo de la malla (ver paso 7).
    Sc_propios_malla_mm = Sc_propios_calc.copy() * 1000.0

    # ── 6. Contribuciones por zapata vecina (para UI) ────────────────────
    # S42: z_pts en absoluto; conversión z_rel_j = z_abs − Df_j por fuente.
    _prog(88, "Calculando contribuciones por vecina…")
    contribs_mat = np.zeros((n, n), dtype=np.float64)

    # S52 — vectorizado: para cada fuente j y sub-estrato k se calcula el
    # aporte Δσv (promedio de Simpson) de j en TODOS los receptores i con un
    # solo llamado por punto de Simpson (en vez de 3 llamados escalares por
    # cada receptor). La matemática de consolidación (_sc_capa, con log10 y
    # ramas por caso) se deja igual que el original, receptor por receptor
    # — no era el cuello de botella, solo lo eran los llamados a
    # _dsv_offset_vec.
    for j, ft_j in enumerate(footings):
        Df_j  = Df_i_list[j]
        q0_j  = q0s[j]
        if q0_j <= 0:
            continue

        dx_arr = ft_j.x - fx
        dy_arr = ft_j.y - fy
        # S53b — antes min(z_inf_i, z_inf_j): anulaba el esfuerzo de la vecina
        # por debajo del bulbo más somero, pese a que H_g ya se integraba
        # hasta z_inf_max. Ahora ambos usan el mismo límite del grupo.
        z_limit_arr = np.full(n, z_inf_max, dtype=np.float64)   # (n,)

        for k, sub in enumerate(compresibles):
            z_top_abs, z_mid_abs, z_bot_abs = z_pts[k]

            # ds_j_prom_arr[i]: aporte (Simpson) de la fuente j en receptor i
            ds_j_prom_arr = np.zeros(n, dtype=np.float64)
            any_nonzero = False
            for p_idx, z_abs in enumerate([z_top_abs, z_mid_abs, z_bot_abs]):
                z_rel_j = z_abs - Df_j
                if z_rel_j < -1e-9:
                    continue
                # S58-FIX-1 — el punto que cae EXACTAMENTE en la base de la
                # fuente j (z_rel_j = 0) recibe Δσ = q0_j, no 0. La guarda
                # original (<= 1e-9) lo anulaba, sesgando a la baja el primer
                # punto de la regla de Simpson de cada zapata sobre sí misma.
                # El error crecía con el espesor del primer sub-estrato: con
                # max_H = 3,0 m llegaba a −90 % del Δσ del tramo superior.
                # _dsv_offset_vec es estable en z → 0 (devuelve q0 bajo el
                # centro y 0 fuera del área cargada), así que basta con
                # desplazar el punto un epsilon por debajo de la base.
                z_rel_j = max(z_rel_j, 1e-6)
                mask = z_abs <= z_limit_arr + 1e-6
                if not np.any(mask):
                    continue
                dsv_p_arr = _dsv_offset_vec(
                    ft_j.B, ft_j.L, q0_j, z_rel_j, dx_arr, dy_arr, NX, NY)
                dsv_p_arr = np.where(mask, dsv_p_arr, 0.0)
                w = 1.0 if p_idx in (0, 2) else 4.0
                ds_j_prom_arr += w * dsv_p_arr
                any_nonzero = True
            if not any_nonzero:
                continue
            ds_j_prom_arr = ds_j_prom_arr / 6.0

            for i, ft_i in enumerate(footings):
                if i == j:
                    continue
                ds_j_prom = ds_j_prom_arr[i]
                if ds_j_prom < 1e-9:
                    continue

                Df_i   = Df_i_list[i]
                z_te_g = max(sub.z_top_ef, Df_i)
                z_be_g = min(sub.z_bot_ef, z_inf_max)
                H_g    = z_be_g - z_te_g
                if H_g < 1e-4:
                    continue

                z_mid_abs_g = (z_te_g + z_be_g) / 2.0
                sv0     = max(_sigma_v0_eff(layers, z_mid_abs_g, Nf, gamma_water), 1e-3)
                e0      = sub.e0      if sub.e0  > 0        else 0.70
                Cc      = sub.Cc
                Cs      = sub.Cs      if sub.Cs  > 0        else Cc / 5.0
                OCR     = sub.OCR_val if sub.OCR_val >= 1.0 else 1.0
                sigma_c = OCR * sv0

                dp0, dp1, dp2 = ds_propio[i, k, 0], ds_propio[i, k, 1], ds_propio[i, k, 2]
                ds_p_prom = (dp0 + 4.0 * dp1 + dp2) / 6.0

                dSc = max(
                    _sc_capa(sv0, ds_p_prom + ds_j_prom, H_g, e0, Cc, Cs, sigma_c) -
                    _sc_capa(sv0, ds_p_prom,              H_g, e0, Cc, Cs, sigma_c),
                    0.0)
                contribs_mat[i, j] += dSc * 1000.0

    # ── 6b. Sc_propio EXACTO — recalculado con el mismo motor que M06
    # individual (consolidation_settlement_layers) ──────────────────────
    # El paso 5 obtiene Sc_propio de una cuadratura de Simpson que comparte
    # la malla de sub-estratos de TODO el grupo (necesaria para sumar
    # correctamente las contribuciones vecinas entre zapatas con distinto
    # z_inf). Cuando la zapata i tiene un z_inf propio MENOR que el de otra
    # zapata del grupo, esa malla compartida trunca el último punto de
    # Simpson a cero en vez de recortar el intervalo — el resultado ya no
    # coincide con el cálculo individual (M06), que sí recorta el intervalo
    # correctamente a su propio z_inf. Para garantizar Sc_propio == M06
    # individual (documentado como invariante desde el diseño original,
    # S29), se recalcula aquí directamente con la misma función que usa
    # M06, y Sc_vecinos se redefine como el remanente hasta Sc_grupo.
    _prog(92, "Verificando Sc_propio contra motor individual…")
    for i, ft in enumerate(footings):
        _res_i = consolidation_settlement_layers(
            B=ft.B, L=ft.L, Df=Df_i_list[i], q0=q0s[i], layers=layers,
            Nf=Nf, threshold=threshold, criterio=criterio, max_H=max_H,
            gamma_water=gamma_water)
        Sc_propios_mm[i] = _res_i["Sc_total_mm"]

    # ── 7. Ensamblar resultados ──────────────────────────────────────────
    _prog(98, "Ensamblando resultados consolidación…")
    results = []
    for i, ft in enumerate(footings):
        Sc_p    = float(Sc_propios_mm[i])
        # S58-FIX-2 — Sc_vecinos es el INCREMENTO medido sobre la malla
        # compartida: (Sc_grupo_malla − Sc_propio_malla). Ambos términos usan
        # la misma cuadratura, así que cualquier sesgo de malla se cancela en
        # la resta. La versión anterior comparaba Sc_grupo_malla contra el
        # Sc_propio EXACTO de M06 mediante max(): cuando el sesgo de malla
        # superaba al efecto de grupo — situación normal con la subdivisión de
        # fábrica max_H = 3,0 m — el aporte de las vecinas se anulaba por
        # completo y Sc_grupo quedaba idéntico a Sc_propio.
        Sc_v    = max(float(Sc_grupos_mm[i]) - float(Sc_propios_malla_mm[i]),
                      0.0)
        Sc_g    = Sc_p + Sc_v
        inc_pct = (Sc_v / Sc_p * 100.0) if Sc_p > 1e-6 else 0.0

        contribs = [
            {"node_id_j":   footings[j].node_id,
             "delta_Sc_mm": round(float(contribs_mat[i, j]), 4)}
            for j in range(n)
            if j != i and contribs_mat[i, j] > 1e-6
        ]
        total_c = sum(c["delta_Sc_mm"] for c in contribs)
        if total_c > 1e-6 and abs(Sc_v) > 1e-6:
            scale = Sc_v / total_c
            for c in contribs:
                c["delta_Sc_mm"] = round(c["delta_Sc_mm"] * scale, 4)
        contribs.sort(key=lambda x: x["delta_Sc_mm"], reverse=True)

        solapamiento_activo = Sc_v > 1e-4

        results.append({
            "node_id":             ft.node_id,
            "bedrock":       merge_bedrock_infos(_bed_infos),   # S54
            "z_inf_abs":     round(z_inf_abs[i], 3),   # S54 — z_inf propio
            "z_inf":         round(z_inf_abs[i] - Df_i_list[i], 3),
            "Sc_propio_mm":        round(Sc_p, 3),
            "Sc_vecinos_mm":       round(max(Sc_v, 0.0), 3),
            "Sc_grupo_mm":         round(Sc_g, 3),
            "contribuciones":      contribs,
            "incremento_pct":      round(inc_pct, 1),
            "layers_grupo":        layers_grupo[i],
            "solapamiento_activo": solapamiento_activo,
            "max_H":               max_H,        # S51 — trazabilidad
            "gamma_water":         gamma_water,   # S51 — trazabilidad
        })

    _prog(100, "Consolidación en grupo lista.")
    return results


# ═══════════════════════════════════════════════════════════════════════════════
# DISTRIBUCIÓN DE ASENTAMIENTO EN PLANTA (Sub-tab ④ Módulo 07)
# ═══════════════════════════════════════════════════════════════════════════════
#
# Evalúa el asentamiento por consolidación en 5 puntos de cada zapata:
#   Centro (C), Noreste (NE), Noroeste (NW), Sureste (SE), Suroeste (SW)
#
# El Δσv de cada zapata fuente j se evalúa en cada punto p de la receptora i,
# usando _dsv_offset_vec con los desplazamientos reales (dx, dy) de j respecto
# a cada punto p. Esto captura la asimetría del campo de esfuerzos cuando las
# vecinas no están centradas respecto a la zapata receptora.
#
# El asentamiento diferencial intra-zapata (Sc_max − Sc_min) indica la
# inclinación potencial de la zapata por efecto de las vecinas.
# ═══════════════════════════════════════════════════════════════════════════════

def group_settlement_distribution(
        footings: list,
        layers: list,
        Df: float,
        Nf: float,
        threshold: float = 0.10,
        criterio: str = "clasico",
        progress_cb=None,
        Df_list: list | None = None,
        max_H: float = _MAX_SUBLAYER_H,
        gamma_water: float = GAMMA_W,
        net_overburden: bool = True,
        nB: float = 5.0) -> list[dict]:
    """
    Distribución espacial del asentamiento de consolidación en 5 puntos
    de cada zapata (Centro + 4 esquinas), considerando la superposición
    de esfuerzos de todas las zapatas del grupo.

    S42: mismo fix de Df individual que group_consolidation_settlements.
    Df_list permite especificar la profundidad absoluta por zapata.
    Si Df_list es None, todos los footings usan Df (comportamiento S29).

    S29: mismo fix de Simpson (geometría fija + zeroing selectivo) que
    group_consolidation_settlements. Criterio clásico/geoestático propagado.

    Parámetros
    ----------
    footings    : list[Footing]
    layers      : list[SoilLayer]
    Df          : float — profundidad de cimentación global (m)
    Nf          : float — nivel freático (m); 9999 = sin NF
    threshold   : float — fracción para profundidad de influencia
    criterio    : "clasico" | "geoestatico"
    progress_cb : callable(pct: int, msg: str) | None
    Df_list     : list[float] | None — Df absoluto por zapata (S42)
    max_H       : espesor máximo de sub-estrato (S51) — mismo parámetro
                  que group_consolidation_settlements, para consistencia
                  entre los dos subtabs de Módulo 07.
    gamma_water : peso unitario del agua (S51) — ver
                  group_consolidation_settlements.

    Retorna
    -------
    list[dict] — uno por zapata:
        node_id, x, y, B, L
        puntos       : {"C","NE","NW","SE","SW"} → {"Sc_mm", "dx", "dy"}
        Sc_max_mm, Sc_min_mm, delta_mm
        inclinacion_x, inclinacion_y  [mm/m]
        status : "ok" | "warn" | "fail"
    """
    import types as _types
    _CONSOLIDABLE = {"Arcilla", "Limo"}
    NX, NY = 30, 30

    def _prog(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    n = len(footings)

    # ── 0. Df por zapata (S42) ───────────────────────────────────────────
    Df_i_list = list(Df_list) if Df_list is not None else [Df] * n
    if len(Df_i_list) != n:
        raise ValueError(f"Df_list debe tener {n} elementos; se recibieron {len(Df_i_list)}.")
    Df_min = min(Df_i_list)

    # ── 1. Presiones netas ───────────────────────────────────────────────
    # S53 — en modo "bruto" (P/A) no se resta el esfuerzo geostático.
    _prog(0, "Calculando presiones netas…")
    q0s = []
    for ft, Df_i in zip(footings, Df_i_list):
        if net_overburden:
            q_sob_i = _sigma_v0_eff(layers, Df_i, Nf, gamma_water)
            q0 = max(ft.q_act - q_sob_i, 0.0)
        else:
            q0 = ft.q_act
        if q0 < 1.0:
            q0 = 1.0
        q0s.append(q0)

    # ── 2. Capas compresibles ────────────────────────────────────────────
    compresibles_orig = [la for la in layers
                         if _is_consolidable(la)
                         and la.Cc > 1e-6
                         and la.z_bot > Df_min]

    if not compresibles_orig:
        _prog(100, "Sin capas compresibles.")
        return [{
            "node_id": ft.node_id,
            "x": ft.x, "y": ft.y, "B": ft.B, "L": ft.L,
            "puntos": {
                k: {"Sc_mm": 0.0, "dx": dx, "dy": dy}
                for k, dx, dy in [
                    ("C",  0.0,    0.0   ),
                    ("NE", ft.B/2, ft.L/2),
                    ("NW",-ft.B/2, ft.L/2),
                    ("SE", ft.B/2,-ft.L/2),
                    ("SW",-ft.B/2,-ft.L/2),
                ]
            },
            "Sc_max_mm": 0.0, "Sc_min_mm": 0.0, "delta_mm": 0.0,
            "inclinacion_x": 0.0, "inclinacion_y": 0.0, "status": "ok",
        } for ft in footings]

    # ── 3. Profundidades de influencia por zapata (según criterio) ───────
    _prog(8, "Calculando profundidades de influencia…")
    # S54 — z_inf por zapata acoplado al grupo (clásico/geoestático:
    # incluye el Δσv de TODAS las vecinas; n·B: según group_nB_mode),
    # ya truncado al límite de estrato incompresible de M02.
    _bed_infos = []
    z_inf_abs = group_z_inf_abs_list(
        footings, q0s, Df_i_list, layers, Nf=Nf,
        criterio=criterio, threshold=threshold, nB=nB, info_out=_bed_infos, gamma_water=gamma_water,
        nx=NX, ny=NY)

    z_inf_max = max(z_inf_abs)

    # ── 3b. Subdivisión de compresibles hasta z_inf_max ──────────────────
    # S51: max_H expuesto para consistencia con group_consolidation_settlements.
    # S55 — misma rejilla alineada al fondo que en el motor de consolidación
    # en grupo, para que ambos subdividan idéntico.
    compresibles = subdivide_profile(
        [(la, max(la.z_top, Df_min), min(la.z_bot, z_inf_max))
         for la in compresibles_orig],
        max_H=min(max_H, _GROUP_MESH_H))

    if not compresibles:
        _prog(100, "Sin capas tras subdivisión.")
        return [{
            "node_id": ft.node_id,
            "x": ft.x, "y": ft.y, "B": ft.B, "L": ft.L,
            "puntos": {k: {"Sc_mm": 0.0, "dx": dx, "dy": dy}
                       for k, dx, dy in [("C",0.,0.),("NE",ft.B/2,ft.L/2),
                                          ("NW",-ft.B/2,ft.L/2),
                                          ("SE",ft.B/2,-ft.L/2),
                                          ("SW",-ft.B/2,-ft.L/2)]},
            "Sc_max_mm": 0.0, "Sc_min_mm": 0.0, "delta_mm": 0.0,
            "inclinacion_x": 0.0, "inclinacion_y": 0.0, "status": "ok",
        } for ft in footings]

    # ── 4. Función de consolidación ──────────────────────────────────────
    def _sc_capa(sv0, ds, H, e0, Cc, Cs, sigma_c):
        caso = _consolidation_case(sv0, ds, sigma_c)
        arg  = lambda num, den: max(num / max(den, 1e-9), 1.0001)
        if caso == 1:
            return (H / (1 + e0)) * Cc * math.log10(arg(sv0 + ds, sv0))
        elif caso == 2:
            return (H / (1 + e0)) * Cs * math.log10(arg(sv0 + ds, sv0))
        else:
            return (H / (1 + e0)) * (
                Cs * math.log10(arg(sigma_c, sv0)) +
                Cc * math.log10(arg(sv0 + ds, sigma_c)))

    # ── 5. Puntos de evaluación por zapata ───────────────────────────────
    PUNTO_KEYS = ["C", "NE", "NW", "SE", "SW"]
    nP = 5

    def _offsets(ft):
        # S53 — convención B en X, L en Y (igual que _dsv_offset_vec y
        # tab_capacidad.py: FancyBboxPatch((x-B/2,y-L/2), B, L)).
        hB, hL = ft.B / 2.0, ft.L / 2.0
        return [(0.,0.), (hB,hL), (-hB,hL), (hB,-hL), (-hB,-hL)]

    # ── 6. Pre-calcular puntos de Simpson por sub-estrato en z ABSOLUTO ──
    nk = len(compresibles)
    z_pts = []   # (z_top_abs, z_mid_abs, z_bot_abs)
    for sub in compresibles:
        z_te = max(sub.z_top_ef, Df_min)
        z_be = min(sub.z_bot_ef, z_inf_max)
        z_pts.append((z_te,
                      (z_te + z_be) / 2.0,
                      z_be))

    # ── 7. Tensor de esfuerzos: ds_total[i, p, k, 3] ────────────────────
    # S42: z_pts en absoluto. Para fuente j: z_rel_j = z_abs − Df_j.
    # Zeroing: a) z_abs > z_limit_ij  b) z_rel_j ≤ 0.
    #
    # S52 — vectorizado: para cada fuente j, sub-estrato k y punto de
    # Simpson s, se evalúan TODOS los receptores i × sus 5 puntos (C+4
    # esquinas) en un solo llamado a _dsv_offset_vec (arrays de longitud
    # n·5) en vez de un llamado escalar por cada (j, i, p, k, s). Reduce el
    # número de llamadas de O(n²·5·nk·3) a O(n·nk·3) — la misma reducción
    # de orden aplicada en group_consolidation_settlements, extendida a los
    # 5 puntos por zapata. z_rel_j no depende de i ni de p (solo de j, k, s)
    # y z_limit_ij = min(z_inf_abs[i], z_inf_abs[j]) no depende de p — por
    # eso ambos se pueden calcular una vez por fuente/receptor y reusar en
    # los 5 puntos.
    _prog(15, "Superponiendo esfuerzos en 5 puntos…")
    ds_total = np.zeros((n, nP, nk, 3), dtype=np.float64)

    n_fuentes = sum(1 for q in q0s if q > 0)
    fuente_idx = 0

    offs_all = [_offsets(ft) for ft in footings]           # n listas de 5 (odx,ody)
    px_flat = np.array([ft.x + odx for ft, offs in zip(footings, offs_all)
                         for (odx, ody) in offs], dtype=np.float64)   # (n*nP,)
    py_flat = np.array([ft.y + ody for ft, offs in zip(footings, offs_all)
                         for (odx, ody) in offs], dtype=np.float64)
    recv_idx = np.repeat(np.arange(n), nP)                  # (n*nP,) — a qué receptor i pertenece cada punto
    z_inf_abs_arr = np.array(z_inf_abs, dtype=np.float64)

    for j, ft_j in enumerate(footings):
        Df_j  = Df_i_list[j]
        q0_j  = q0s[j]
        if q0_j <= 0:
            continue
        fuente_idx += 1
        _prog(15 + int(fuente_idx / max(n_fuentes, 1) * 65),
              f"Fuente {ft_j.node_id} ({fuente_idx}/{n_fuentes})…")

        dx_flat = ft_j.x - px_flat   # (n*nP,)
        dy_flat = ft_j.y - py_flat
        # min(z_inf_abs[i], z_inf_abs[j]) por punto, vía el receptor al que pertenece
        z_limit_flat = np.full(px_flat.shape, z_inf_max, dtype=np.float64)  # S53b

        for k in range(nk):
            z_top_abs, z_mid_abs, z_bot_abs = z_pts[k]
            for s_idx, z_abs in enumerate([z_top_abs, z_mid_abs, z_bot_abs]):
                # b) Punto por encima de la base de la fuente j (no depende de i/p)
                z_rel_j = z_abs - Df_j
                if z_rel_j < -1e-9:
                    continue
                # S58-FIX-1 — el punto que cae EXACTAMENTE en la base de la
                # fuente j (z_rel_j = 0) recibe Δσ = q0_j, no 0. La guarda
                # original (<= 1e-9) lo anulaba, sesgando a la baja el primer
                # punto de la regla de Simpson de cada zapata sobre sí misma.
                # El error crecía con el espesor del primer sub-estrato: con
                # max_H = 3,0 m llegaba a −90 % del Δσ del tramo superior.
                # _dsv_offset_vec es estable en z → 0 (devuelve q0 bajo el
                # centro y 0 fuera del área cargada), así que basta con
                # desplazar el punto un epsilon por debajo de la base.
                z_rel_j = max(z_rel_j, 1e-6)
                # a) Fuera de zona de influencia conjunta (por receptor)
                mask = z_abs <= z_limit_flat + 1e-6
                if not np.any(mask):
                    continue
                dsv_flat = _dsv_offset_vec(
                    ft_j.B, ft_j.L, q0_j, z_rel_j, dx_flat, dy_flat, NX, NY)
                dsv_flat = np.where(mask, dsv_flat, 0.0)
                ds_total[:, :, k, s_idx] += dsv_flat.reshape(n, nP)

    # ── 8. Calcular Sc en cada punto ─────────────────────────────────────
    _prog(82, "Calculando Sc en 5 puntos por zapata…")
    results = []

    for i, (ft_i, Df_i) in enumerate(zip(footings, Df_i_list)):
        offs   = _offsets(ft_i)
        Sc_pts = []

        for p_idx in range(nP):
            Sc_p = 0.0
            for k, sub in enumerate(compresibles):
                z_top_abs, z_mid_abs, z_bot_abs = z_pts[k]
                # El receptor i solo integra por debajo de su propio Df_i
                z_te = max(sub.z_top_ef, Df_i)
                z_be = min(sub.z_bot_ef, z_inf_max)
                H = z_be - z_te
                if H < 1e-4:
                    continue

                e0      = sub.e0      if sub.e0  > 0        else 0.70
                Cc      = sub.Cc
                Cs      = sub.Cs      if sub.Cs  > 0        else Cc / 5.0
                OCR     = sub.OCR_val if sub.OCR_val >= 1.0 else 1.0
                z_mid_abs = (z_te + z_be) / 2.0
                sv0     = max(_sigma_v0_eff(layers, z_mid_abs, Nf, gamma_water), 1e-3)
                sigma_c = OCR * sv0

                dt0 = ds_total[i, p_idx, k, 0]
                dt1 = ds_total[i, p_idx, k, 1]
                dt2 = ds_total[i, p_idx, k, 2]
                ds_prom = (dt0 + 4.0 * dt1 + dt2) / 6.0

                Sc_p += _sc_capa(sv0, ds_prom, H, e0, Cc, Cs, sigma_c)

            Sc_pts.append(Sc_p * 1000.0)

        # Construir dict de puntos
        puntos = {key: {"Sc_mm": round(Sc_v, 3), "dx": odx, "dy": ody}
                  for key, (odx, ody), Sc_v in zip(PUNTO_KEYS, offs, Sc_pts)}

        Sc_max = max(Sc_pts)
        Sc_min = min(Sc_pts)
        delta  = Sc_max - Sc_min

        Sc_E = (Sc_pts[1] + Sc_pts[3]) / 2.0   # NE + SE
        Sc_W = (Sc_pts[2] + Sc_pts[4]) / 2.0   # NW + SW
        Sc_N = (Sc_pts[1] + Sc_pts[2]) / 2.0   # NE + NW
        Sc_S = (Sc_pts[3] + Sc_pts[4]) / 2.0   # SE + SW
        inc_x = (Sc_E - Sc_W) / ft_i.B if ft_i.B > 0 else 0.0
        inc_y = (Sc_N - Sc_S) / ft_i.L if ft_i.L > 0 else 0.0

        from backend.domain.state import SD_OK, SD_WARN, state as _state_g
        _sd_w = getattr(_state_g, "sd_warn", SD_WARN)
        status = ("ok"   if delta <= SD_OK  else
                  "warn" if delta <= _sd_w else "fail")

        results.append({
            "node_id":       ft_i.node_id,
            "bedrock":       merge_bedrock_infos(_bed_infos),   # S54
            "z_inf_abs":     round(z_inf_abs[i], 3),   # S54 — z_inf propio
            "z_inf":         round(z_inf_abs[i] - Df_i_list[i], 3),
            "x": ft_i.x, "y": ft_i.y,
            "B": ft_i.B, "L": ft_i.L,
            "puntos":        puntos,
            "Sc_max_mm":     round(Sc_max, 3),
            "Sc_min_mm":     round(Sc_min, 3),
            "delta_mm":      round(delta,  3),
            "inclinacion_x": round(inc_x, 4),
            "inclinacion_y": round(inc_y, 4),
            "status":        status,
            "max_H":         max_H,        # S51 — trazabilidad
            "gamma_water":   gamma_water,   # S51 — trazabilidad
        })

    _prog(100, "Distribución de asentamiento lista.")
    return results


# ═══════════════════════════════════════════════════════════════════════════════
# DISTRIBUCIÓN DE ASENTAMIENTO ELÁSTICO INMEDIATO EN PLANTA (S52)
# ═══════════════════════════════════════════════════════════════════════════════
#
# Análogo elástico de group_settlement_distribution (que es de consolidación).
# Evalúa el asentamiento inmediato en 5 puntos de cada zapata:
#   Centro (C), Noreste (NE), Noroeste (NW), Sureste (SE), Suroeste (SW)
#
# Se_propio(i, punto):
#   - En el CENTRO se usa la solución exacta de Steinbrenner con α=4
#     (elastic_settlement_layers, location="centro") — idéntica a la que
#     reporta el sub-tab "Asentamientos Inmediatos en Grupo".
#   - En cada ESQUINA se usa la solución exacta de Steinbrenner con α=1
#     (location="esquina"): cualquier esquina de una zapata rectangular
#     cargada uniformemente es, por definición, el caso "esquina" del
#     método — no requiere superposición de rectángulos ficticios. Las
#     4 esquinas de una misma zapata comparten el mismo valor (simetría).
#
# Se_vecinos(i, punto):
#   Igual que en group_settlements() — superposición de Δσv (Boussinesq/
#   Fadum, _dsv_offset_vec) de las zapatas j≠i evaluada en cada punto,
#   convertida a deformación con (1-μ²)/Es por capa activa, acotada por
#   min(z_inf_abs[i], z_inf_abs[j]). FR e If_i (el mismo If que usa el
#   propio) se aplican una sola vez al total, igual que en group_settlements.
#
# Se_total(i, punto) = Se_propio(i, punto) + Se_vecinos(i, punto)
# ═══════════════════════════════════════════════════════════════════════════════

def group_settlement_distribution_elastic(
        footings: list,
        layers: list,
        Df: float,
        Nf: float,
        threshold: float = 0.10,
        criterio: str = "clasico",
        if_method: str = "fox",
        progress_cb=None,
        Df_list: list | None = None,
        net_overburden: bool = True,
        nB: float = 5.0,
        overburden_mode: str | None = None) -> list[dict]:
    """
    Distribución espacial del asentamiento ELÁSTICO INMEDIATO en 5 puntos
    de cada zapata (Centro + 4 esquinas), considerando la superposición de
    esfuerzos de todas las zapatas del grupo. Ver cabecera de sección para
    la metodología (S52).

    Nota (S53): admite Df individual por zapata mediante Df_list, igual que
    group_settlements() y las funciones de consolidación en grupo. Si Df_list
    es None, todas las zapatas usan el Df global (comportamiento previo a S53).

    Retorna
    -------
    list[dict] — uno por zapata:
        node_id, x, y, B, L
        puntos       : {"C","NE","NW","SE","SW"} → {"Se_mm", "dx", "dy"}
        Se_max_mm, Se_min_mm, delta_mm
        inclinacion_x, inclinacion_y  [mm/m]
        FR, If       : factores usados (informativo)
        status : "ok" | "warn" | "fail"   (según delta vs SD_OK/sd_warn)
    """
    import types as _types

    n = len(footings)
    NX, NY = 30, 30
    PUNTO_KEYS = ["C", "NE", "NW", "SE", "SW"]

    # S53 — Df absoluto individual por zapata (None → Df global para todas).
    Df_i_list = list(Df_list) if Df_list is not None else [Df] * n
    if len(Df_i_list) != n:
        raise ValueError(
            f"Df_list debe tener {n} elementos (uno por zapata); "
            f"se recibieron {len(Df_i_list)}.")
    Df_min = min(Df_i_list)

    def _prog(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    def _offsets(ft):
        # S53 — convención B en X, L en Y (igual que _dsv_offset_vec y
        # tab_capacidad.py: FancyBboxPatch((x-B/2,y-L/2), B, L)).
        hB, hL = ft.B / 2.0, ft.L / 2.0
        return [(0., 0.), (hB, hL), (-hB, hL), (hB, -hL), (-hB, -hL)]

    _avisos: list[str] = []   # S54 — sustituciones de parámetros, si las hay
    _ob_mode = _resolve_overburden_mode(overburden_mode)   # S58-FIX-3

    # ── 1. Presión neta (misma convención que group_settlements) ─────────
    # S53 — sobrecarga descontada con el Df propio de cada zapata, salvo
    # en modo "bruto" (P/A), donde no se resta (net_overburden=False).
    _prog(0, "Calculando presiones netas…")
    q0s = []
    for i, ft in enumerate(footings):
        if not net_overburden:
            q0 = max(ft.q_act, 1.0)
            q0s.append(q0)
            continue
        _prof_i = SoilProfile(layers, Nf=Nf, Df=Df_i_list[i])
        # S58-FIX-3 — misma convención que M06 individual (configurable).
        q_sob_i = q_overburden_by_mode(_prof_i, Df_i_list[i], _ob_mode)
        q0 = max(ft.q_act - q_sob_i, 0.0)
        if q0 < 1.0:
            q0 = 1.0
        q0s.append(q0)

    # ── 2. Profundidades de influencia por zapata ─────────────────────────
    _prog(6, "Calculando profundidades de influencia…")
    # S54 — z_inf por zapata acoplado al grupo (clásico/geoestático:
    # incluye el Δσv de TODAS las vecinas; n·B: según group_nB_mode),
    # ya truncado al límite de estrato incompresible de M02.
    _bed_infos = []
    z_inf_abs = group_z_inf_abs_list(
        footings, q0s, Df_i_list, layers, Nf=Nf,
        criterio=criterio, threshold=threshold, nB=nB, info_out=_bed_infos,
        nx=NX, ny=NY)

    z_inf_max = max(z_inf_abs)   # S53b — límite de grupo (ver group_settlements)

    # ── 3. Se_propio exacto (Steinbrenner) en Centro y Esquina ────────────
    _prog(12, "Calculando Se_propio (Steinbrenner, centro y esquina)…")
    Se_propio_C  = []
    Se_propio_Sq = []
    If_list      = []
    for i, ft in enumerate(footings):
        res_c = elastic_settlement_layers(
            B=ft.B, L=ft.L, Df=Df_i_list[i], q0=q0s[i], layers=layers,
            location="centro", threshold=threshold, criterio=criterio,
            if_method=if_method, Nf=Nf, nB=nB)      # S54 — nB antes se perdía
        res_e = elastic_settlement_layers(
            B=ft.B, L=ft.L, Df=Df_i_list[i], q0=q0s[i], layers=layers,
            location="esquina", threshold=threshold, criterio=criterio,
            if_method=if_method, Nf=Nf, nB=nB)
        Se_propio_C.append(res_c["Se_total_mm"])
        Se_propio_Sq.append(res_e["Se_total_mm"])
        If_list.append(res_c["If"])

    # ── 4. Capas elásticas activas bajo Df ─────────────────────────────────
    active_layers = [la for la in layers if la.z_bot > Df_min and la.E > 0]  # S53

    if not active_layers:
        _prog(100, "Sin capas elásticas activas.")
        results = []
        for i, ft in enumerate(footings):
            offs = _offsets(ft)
            vals = [Se_propio_C[i]] + [Se_propio_Sq[i]] * 4
            puntos = {k: {"Se_mm": round(v, 3), "dx": dx, "dy": dy}
                      for k, (dx, dy), v in zip(PUNTO_KEYS, offs, vals)}
            delta = max(vals) - min(vals)
            results.append({
                "node_id": ft.node_id, "x": ft.x, "y": ft.y,
                "bedrock":       merge_bedrock_infos(_bed_infos),   # S54
                "z_inf_abs":     round(z_inf_abs[i], 3),   # S54 — z_inf propio
                "z_inf":         round(z_inf_abs[i] - Df_i_list[i], 3),
                "avisos":        _dedup_avisos(_avisos),            # S54
                "B": ft.B, "L": ft.L, "puntos": puntos,
                "Se_max_mm": round(max(vals), 3),
                "Se_min_mm": round(min(vals), 3),
                "delta_mm":  round(delta, 3),
                "inclinacion_x": 0.0, "inclinacion_y": 0.0,
                "FR": FR, "If": If_list[i], "status": "ok",
            })
        return results

    Es_arr = np.array([layer_Es(la, _avisos) for la in active_layers])
    mu_arr = np.array([layer_mu(la, _avisos) for la in active_layers])
    nk = len(active_layers)

    # ── 5. Se_vecinos en los 5 puntos de cada zapata ──────────────────────
    # S52 — vectorizado: para cada fuente j y capa activa k, se evalúan
    # TODOS los receptores i × sus 5 puntos (C+4 esquinas) en un solo
    # llamado a _dsv_offset_vec (arrays de longitud n·5), en vez de un
    # llamado escalar por cada (i, p, j, k). Aquí SÍ se necesita z variable
    # por punto (z_mid_rel depende de z_limit = min(z_inf_i, z_inf_j), que
    # varía por receptor) — por eso _dsv_offset_vec se llama con un array Z
    # (soporte agregado en S52, ver su docstring).
    _prog(25, "Superponiendo esfuerzos vecinos en 5 puntos…")
    from backend.domain.state import SD_OK, SD_WARN, state as _state_g
    _sd_w = getattr(_state_g, "sd_warn", SD_WARN)

    nP = len(PUNTO_KEYS)
    offs_all = [_offsets(ft) for ft in footings]
    px_flat = np.array([ft.x + odx for ft, offs in zip(footings, offs_all)
                         for (odx, ody) in offs], dtype=np.float64)   # (n*nP,)
    py_flat = np.array([ft.y + ody for ft, offs in zip(footings, offs_all)
                         for (odx, ody) in offs], dtype=np.float64)
    recv_idx = np.repeat(np.arange(n), nP)                # (n*nP,) receptor de cada punto
    z_inf_abs_arr = np.array(z_inf_abs, dtype=np.float64)
    Df_arr  = np.array(Df_i_list, dtype=np.float64)      # S53 — Df por zapata
    Df_flat = Df_arr[recv_idx]                            # (n*nP,) Df por punto

    Se_v_flat = np.zeros(n * nP, dtype=np.float64)   # acumulado sin FR·If (varía por receptor)

    for j, ft_j in enumerate(footings):
        q0_j = q0s[j]
        if q0_j <= 0:
            continue
        dx_flat = ft_j.x - px_flat
        dy_flat = ft_j.y - py_flat
        z_limit_flat = np.full(px_flat.shape, z_inf_max, dtype=np.float64)  # S53b
        self_mask = (recv_idx == j)   # la fuente j no aporta "vecino" a sus propios puntos

        for k, la in enumerate(active_layers):
            z_top_ef_flat = np.maximum(la.z_top, Df_flat)   # S53 — por receptor
            z_bot_ef_flat = np.minimum(la.z_bot, z_limit_flat)
            H_flat = z_bot_ef_flat - z_top_ef_flat
            valid = (H_flat >= 1e-4) & (~self_mask)
            if not np.any(valid):
                continue
            z_mid_rel_flat = (z_top_ef_flat + z_bot_ef_flat) / 2.0 - Df_flat
            dsv_flat = _dsv_offset_vec(
                ft_j.B, ft_j.L, q0_j, z_mid_rel_flat, dx_flat, dy_flat, NX, NY)
            Se_v_flat += np.where(
                valid, dsv_flat * H_flat * (1.0 - mu_arr[k]**2) / Es_arr[k], 0.0)

    Se_v_grid = Se_v_flat.reshape(n, nP)
    If_arr = np.array(If_list, dtype=np.float64)
    Se_vecinos_grid_mm = FR * If_arr[:, None] * Se_v_grid * 1000.0

    results = []
    for i, ft_i in enumerate(footings):
        offs = offs_all[i]
        If_i = If_list[i]

        Se_pts = []
        for p_idx in range(nP):
            Se_propio_p = Se_propio_C[i] if p_idx == 0 else Se_propio_Sq[i]
            Se_pts.append(Se_propio_p + float(Se_vecinos_grid_mm[i, p_idx]))

        puntos = {key: {"Se_mm": round(v, 3), "dx": odx, "dy": ody}
                  for key, (odx, ody), v in zip(PUNTO_KEYS, offs, Se_pts)}

        Se_max = max(Se_pts)
        Se_min = min(Se_pts)
        delta  = Se_max - Se_min

        Se_E = (Se_pts[1] + Se_pts[3]) / 2.0   # NE + SE
        Se_W = (Se_pts[2] + Se_pts[4]) / 2.0   # NW + SW
        Se_N = (Se_pts[1] + Se_pts[2]) / 2.0   # NE + NW
        Se_S = (Se_pts[3] + Se_pts[4]) / 2.0   # SE + SW
        inc_x = (Se_E - Se_W) / ft_i.B if ft_i.B > 0 else 0.0
        inc_y = (Se_N - Se_S) / ft_i.L if ft_i.L > 0 else 0.0

        status = ("ok"   if delta <= SD_OK  else
                  "warn" if delta <= _sd_w else "fail")

        results.append({
            "node_id": ft_i.node_id, "x": ft_i.x, "y": ft_i.y,
            "bedrock":       merge_bedrock_infos(_bed_infos),   # S54
            "z_inf_abs":     round(z_inf_abs[i], 3),   # S54 — z_inf propio
            "z_inf":         round(z_inf_abs[i] - Df_i_list[i], 3),
            "avisos":        _dedup_avisos(_avisos),            # S54
            "B": ft_i.B, "L": ft_i.L,
            "puntos":        puntos,
            "Se_max_mm":     round(Se_max, 3),
            "Se_min_mm":     round(Se_min, 3),
            "delta_mm":      round(delta,  3),
            "inclinacion_x": round(inc_x, 4),
            "inclinacion_y": round(inc_y, 4),
            "FR": FR, "If": round(If_i, 4),
            "status": status,
        })

        _prog(25 + int((i + 1) / n * 70), f"Zapata {ft_i.node_id} ({i+1}/{n})…")

    _prog(100, "Distribución elástica lista.")
    return results


# ═══════════════════════════════════════════════════════════════════════════════
# ASENTAMIENTOS DIFERENCIALES (Módulo 08)                               ← S34
# ═══════════════════════════════════════════════════════════════════════════════
#
# Dos modos de cálculo:
#   1. Simple  — δ_ij = |Se_i + Sc_i − Se_j − Sc_j|  (resultados M06 individuales)
#   2. Grupo   — δ_ij = |Sc_grupo_i − Sc_grupo_j|     (consolidación con solapamiento M07)
#
# Adyacencia por triangulación de Delaunay sobre los centros de las zapatas.
# Fallback por distancia < 1.5 · d_min si scipy no está disponible.
#
# Límites NSR-10 (Tabla A.9.3-1 / C.1.4):
#   β = δ/d  (δ en mm, d en m → β = δ_mm / (d_m × 1000))
#   Marcos rígidos        β_adm = 1/500  = 0.002000
#   Muros de carga        β_adm = 1/300  = 0.003333
#   Estructuras sensibles β_adm = 1/750  = 0.001333
# ═══════════════════════════════════════════════════════════════════════════════


def _delaunay_adjacent_pairs(footings: list) -> list:
    """
    Devuelve pares (i, j) con i < j de zapatas adyacentes según
    triangulación de Delaunay. Fallback a distancia si scipy no está.
    """
    n = len(footings)
    if n < 2:
        return []

    pts = [(ft.x, ft.y) for ft in footings]

    # Intento con scipy.spatial.Delaunay
    try:
        from scipy.spatial import Delaunay as _Del
        pts_arr = np.array(pts)
        tri = _Del(pts_arr)
        pairs = set()
        for simplex in tri.simplices:
            a, b, c = int(simplex[0]), int(simplex[1]), int(simplex[2])
            for p, q in [(a, b), (b, c), (a, c)]:
                pairs.add((min(p, q), max(p, q)))
        return sorted(pairs)
    except Exception:
        pass

    # Fallback: distancia < 1.5 × d_min
    dists = []
    for i in range(n):
        for j in range(i + 1, n):
            dx = pts[i][0] - pts[j][0]
            dy = pts[i][1] - pts[j][1]
            dists.append(math.sqrt(dx * dx + dy * dy))
    if not dists:
        return []
    umbral = 1.5 * min(dists)
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            dx = pts[i][0] - pts[j][0]
            dy = pts[i][1] - pts[j][1]
            if math.sqrt(dx * dx + dy * dy) <= umbral + 1e-6:
                pairs.append((i, j))
    return pairs


# Límites NSR-10 predefinidos
# Formato: {key: (descripcion, 1/beta_adm, beta_adm)}
NSR10_LIMITS: dict = {
    "marcos":    ("Marcos rigidos (NSR-10 Tabla A.9.3-1)",    500,  1.0 / 500),
    "muros":     ("Muros de carga (NSR-10 Tabla A.9.3-1)",    300,  1.0 / 300),
    "sensibles": ("Estructuras sensibles",                     750,  1.0 / 750),
}


def differential_settlements(
        footings: list,
        S_totales: list,
        beta_adm: float = 1.0 / 500,
        fuente: str = "total",
) -> dict:
    """
    Calcula asentamientos diferenciales entre zapatas adyacentes (Delaunay).

    Parámetros
    ----------
    footings   : list[Footing]  — zapatas con atributos x, y, node_id
    S_totales  : list[float]    — asentamiento total por zapata en mm,
                                  mismo orden que footings
    beta_adm   : float          — límite NSR-10 (ej. 1/500 = 0.002)
    fuente     : str            — etiqueta para UI/PDF

    Zona warn: beta_adm < β ≤ 1.5·beta_adm
    Zona fail: β > 1.5·beta_adm

    Retorna dict con claves:
        pares, delta_max_mm, beta_max, par_critico,
        n_pares_ok, n_pares_warn, n_pares_fail, fuente, beta_adm
    """
    n = len(footings)
    _vacio = {
        "pares": [], "delta_max_mm": 0.0, "beta_max": 0.0,
        "par_critico": None, "n_pares_ok": 0,
        "n_pares_fail": 0,
        "fuente": fuente, "beta_adm": beta_adm,
    }
    if n < 2:
        return _vacio

    beta_warn = beta_adm  # sin zona warn: todo lo que supere beta_adm es fail
    adj   = _delaunay_adjacent_pairs(footings)
    pares = []

    for (i, j) in adj:
        ft_i = footings[i]
        ft_j = footings[j]
        dx   = ft_i.x - ft_j.x
        dy   = ft_i.y - ft_j.y
        dist = math.sqrt(dx * dx + dy * dy)
        if dist < 1e-6:
            continue

        delta = abs(S_totales[i] - S_totales[j])
        # β = δ[mm] / (d[m] × 1000)  →  adimensional
        beta  = delta / (dist * 1000.0)

        status = "ok" if beta <= beta_adm else "fail"

        pares.append({
            "id_i":     ft_i.node_id,
            "id_j":     ft_j.node_id,
            "x_i":      round(ft_i.x, 3),
            "y_i":      round(ft_i.y, 3),
            "x_j":      round(ft_j.x, 3),
            "y_j":      round(ft_j.y, 3),
            "dist_m":   round(dist,  3),
            "S_i_mm":   round(S_totales[i], 3),
            "S_j_mm":   round(S_totales[j], 3),
            "delta_mm": round(delta, 3),
            "beta":     round(beta,  6),
            "beta_inv": int(round(1.0 / beta)) if beta > 1e-9 else 999999,
            "status":   status,
        })

    if not pares:
        return _vacio

    pares.sort(key=lambda p: p["beta"], reverse=True)
    beta_max  = pares[0]["beta"]
    delta_max = pares[0]["delta_mm"]
    critico   = pares[0]

    return {
        "pares":        pares,
        "delta_max_mm": round(delta_max, 3),
        "beta_max":     round(beta_max,  6),
        "par_critico":  (critico["id_i"], critico["id_j"]),
        "n_pares_ok":   sum(1 for p in pares if p["status"] == "ok"),
        "n_pares_fail": sum(1 for p in pares if p["status"] == "fail"),
        "fuente":       fuente,
        "beta_adm":     beta_adm,
    }
