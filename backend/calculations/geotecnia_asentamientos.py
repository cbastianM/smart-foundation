"""
══════════════════════════════════════════════════════════════════════════════
FRAGMENTO PARA AGREGAR AL FINAL DE geotecnia.py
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
    Asentamiento elástico (Das, Ec. 17.2):
        Se = q₀ · (α·B') · (1−μs²)/Es · Is · If

    Parámetros
    ----------
    B, L     : dimensiones de la zapata (m); L ≥ B
    Df       : profundidad de cimentación (m)
    q0       : presión neta aplicada (kPa)
    Es       : módulo de elasticidad promedio del suelo, z=0 a z=4B (kPa)
    mu_s     : coeficiente de Poisson del suelo
    H        : espesor del estrato compresible (m); None → 4B
    location : "centro" | "esquina"

    Retorna dict con Se_mm, todos los factores intermedios y datos de entrada.
    """
    L = max(L, B)           # garantizar L ≥ B
    H = H if (H and H > 0) else 4.0 * B

    if location == "centro":
        alpha   = 4
        B_prime = B / 2.0
        m_prime = L / B
        n_prime = H / (B / 2.0)
    else:   # esquina
        alpha   = 1
        B_prime = B
        m_prime = L / B
        n_prime = H / B

    Is_dict = _shape_factor_Is(m_prime, n_prime, mu_s)
    Is = Is_dict["Is"]

    B_over_L  = B / L if L > 0 else 1.0
    Df_over_B = Df / B if B > 0 else 0.0
    If = _if_fox(mu_s, Df_over_B, B_over_L)

    # Se en metros (q0 en kPa, B' en m, Es en kPa → resultado en m)
    Se_m  = q0 * (alpha * B_prime) * ((1.0 - mu_s**2) / Es) * Is * If
    Se_mm = Se_m * 1000.0

    return {
        "Se_mm":    round(Se_mm, 3),
        "Se_m":     round(Se_m, 6),
        "Is":       round(Is, 5),
        "If":       round(If, 4),
        "alpha":    alpha,
        "B_prime":  round(B_prime, 4),
        "F1":       Is_dict["F1"],
        "F2":       Is_dict["F2"],
        "A0":       Is_dict["A0"],
        "A1":       Is_dict["A1"],
        "A2":       Is_dict["A2"],
        "m_prime":  round(m_prime, 4),
        "n_prime":  round(n_prime, 4),
        "B": B, "L": L, "Df": Df,
        "q0":       round(q0, 3),
        "Es_kPa":   round(Es, 1),
        "mu_s":     mu_s,
        "H":        round(H, 3),
        "location": location,
        "Df_over_B": round(Df_over_B, 4),
        "B_over_L":  round(B_over_L, 4),
    }


def elastic_settlement_profile(B: float, L: float, Df: float,
                                q0: float, Es: float, mu_s: float,
                                n_points: int = 40
                                ) -> tuple[np.ndarray, np.ndarray]:
    """
    Perfil Se vs. H (espesor del estrato compresible).
    H varía de 0.3B a 6B — útil para la gráfica de convergencia.
    Devuelve (H_array_m, Se_array_mm).
    """
    H_vals = np.linspace(0.3 * B, 6.0 * B, n_points)
    Se_vals = np.array([
        elastic_settlement(B, L, Df, q0, Es, mu_s, H=h, location="centro")["Se_mm"]
        for h in H_vals
    ])
    return H_vals, Se_vals
