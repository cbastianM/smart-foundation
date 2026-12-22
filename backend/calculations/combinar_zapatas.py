"""
combinar_zapatas.py — Combinación de zapatas (Módulo 03)

Une zapatas en una sola zapata rectangular que cubre la envolvente de sus
huellas. La carga de la zapata combinada es la suma de las cargas de sus
columnas, y su capacidad se recalcula con las nuevas dimensiones mediante una
función de evaluación que entrega el llamador (así este módulo no depende de
Tkinter ni del estado).

Se usa de dos formas:
  - automática: combinar_traslapes() une solo los grupos que se superponen.
  - manual:     combinar_grupo() une las zapatas que elija el usuario.
"""
from __future__ import annotations
from typing import Callable

from backend.domain.models import Footing


def _caja(members: list[Footing]) -> tuple[float, float, float, float]:
    """Envolvente (x0, x1, y0, y1) de las huellas de un grupo."""
    x0 = min(f.x - f.B / 2 for f in members)
    x1 = max(f.x + f.B / 2 for f in members)
    y0 = min(f.y - f.L / 2 for f in members)
    y1 = max(f.y + f.L / 2 for f in members)
    return x0, x1, y0, y1


def _solapan(a: tuple, b: tuple) -> bool:
    """Mismo criterio que _check_overlaps: traslape estricto de cajas AABB."""
    ax0, ax1, ay0, ay1 = a
    bx0, bx1, by0, by1 = b
    return ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0


def grupos_traslapados(footings: list[Footing]) -> list[list[Footing]]:
    """
    Agrupa las zapatas que se traslapan, directa o indirectamente.
    Un grupo se fusiona con otro mientras sus envolventes se toquen, de modo
    que la zapata combinada final no se superponga con ninguna otra.
    Los grupos quedan ordenados según la aparición de su primer miembro.
    """
    grupos: list[list[Footing]] = [[f] for f in footings]
    cambio = True
    while cambio:
        cambio = False
        for i in range(len(grupos)):
            for j in range(i + 1, len(grupos)):
                if _solapan(_caja(grupos[i]), _caja(grupos[j])):
                    grupos[i] = grupos[i] + grupos[j]
                    del grupos[j]
                    cambio = True
                    break
            if cambio:
                break

    orden = {id(f): k for k, f in enumerate(footings)}
    grupos.sort(key=lambda g: min(orden[id(f)] for f in g))
    return grupos


def zapatas_traslapadas(nueva: Footing, otras: list[Footing]) -> list[Footing]:
    """Zapatas de `otras` cuya huella se superpone con la huella de `nueva`."""
    caja = _caja([nueva])
    return [f for f in otras if _solapan(caja, _caja([f]))]


def combinar_grupo(
    grupo: list[Footing],
    evaluar: Callable[[float, float, float], dict],
) -> tuple[Footing, dict, dict]:
    """
    Une las zapatas de `grupo` en una zapata rectangular que cubre su envolvente.

    evaluar(B, L, Pu_total) debe devolver un dict con q_adm, q_act, ratio,
    status y, opcionalmente, _terz / _meye.

    Devuelve (zapata combinada, dict de evaluar, info), donde info contiene:
    ids, B, L, Pu, ex, ey y kern (True si la carga cae dentro del tercio
    central, es decir |ex| <= B/6 y |ey| <= L/6).
    """
    x0, x1, y0, y1 = _caja(grupo)
    B, L = x1 - x0, y1 - y0
    xc, yc = (x0 + x1) / 2, (y0 + y1) / 2
    Pu = sum(f.Pu for f in grupo)

    ev = evaluar(B, L, Pu)

    # Excentricidad de la resultante de cargas respecto al centro de la zapata
    if Pu > 0:
        xg = sum(f.Pu * f.x for f in grupo) / Pu
        yg = sum(f.Pu * f.y for f in grupo) / Pu
    else:
        xg, yg = xc, yc
    ex, ey = xg - xc, yg - yc

    node_id = "+".join(f.node_id for f in grupo)
    ft = Footing(
        node_id=node_id, name=node_id,
        x=xc, y=yc, B=B, L=L, Pu=Pu,
        q_adm=ev["q_adm"], q_act=ev["q_act"],
        ratio=ev["ratio"], status=ev["status"])

    info = {
        "ids": [f.node_id for f in grupo],
        "B": B, "L": L, "Pu": Pu,
        "ex": ex, "ey": ey,
        "kern": abs(ex) <= B / 6 + 1e-9 and abs(ey) <= L / 6 + 1e-9,
    }
    return ft, ev, info


def combinar_traslapes(
    footings: list[Footing],
    evaluar: Callable[[float, float, float], dict],
) -> list[tuple[Footing, dict | None, dict | None]]:
    """
    Combina automáticamente los grupos traslapados de `footings`.

    Devuelve una lista de tuplas (zapata, extra, info), una por grupo:
      - grupo de una sola zapata: (zapata original, None, None)
      - grupo combinado:          (zapata combinada, dict de evaluar, info)
    """
    resultado: list[tuple[Footing, dict | None, dict | None]] = []
    for grupo in grupos_traslapados(footings):
        if len(grupo) == 1:
            resultado.append((grupo[0], None, None))
        else:
            resultado.append(combinar_grupo(grupo, evaluar))
    return resultado
