"""
state.py — Estado global singleton de CimentApp
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AppState:
    # ── Módulo 01 ────────────────────────────────────────────────────────────
    grid: Any = None                        # Grid | None

    # ── Módulo 02 ────────────────────────────────────────────────────────────
    soil_layers: list = field(default_factory=list)   # list[SoilLayer]
    Nf: float = 9999.0                      # 9999 = sin NF
    Df: float = 1.5

    # ── Peso unitario del agua — Módulo 02 (S49) ────────────────────────────
    # Usado en todo cálculo de esfuerzo efectivo bajo el nivel freático
    # (γ' = γsat − γw): sobrecarga q en capacidad de carga, esfuerzo
    # geostático efectivo en asentamientos/consolidación, etc.
    #
    #   9.81 kN/m³ (default) — valor físico exacto a 4°C, el que ha usado
    #                CimentApp históricamente (hasta S49).
    #   10.00 kN/m³           — valor redondeado usado por GEO5 y buena
    #                parte del software geotécnico comercial (ver GEO5
    #                Manual, "Geostatic Stress, Uplift Pressure": "el peso
    #                unitario del agua se asume en el programa igual a
    #                10 kN/m³"). Seleccionar este valor para comparar
    #                resultados directamente contra GEO5 sin el ~1.9% de
    #                diferencia sistemática que introduce el otro valor
    #                (ver informe "Discrepancias Metodológicas... CimentApp
    #                y GEO5", Benítez & Gómez 2026, §4.5).
    #
    # No es una elección "correcta" vs. "incorrecta" — ambos valores se usan
    # en la práctica profesional; esto solo permite elegir cuál usar.
    gamma_water: float = 9.81

    # ── Límite de estrato incompresible — Módulo 02 (S54) ───────────────────
    # Profundidad (m desde superficie) de un techo rocoso / estrato
    # incompresible. Cuando está activo, TODA profundidad de influencia
    # z_inf_abs calculada por cualquier criterio (clásico, geoestático,
    # estructural, n·B) se trunca a este valor: si el criterio da z_inf_abs
    # = 8 m y el límite está en 5 m, se usa 5 m. No hay compresión por
    # debajo del límite, así que ninguna capa aporta asentamiento allí.
    # Se dibuja en el perfil de M02 como una línea ondulada gris.
    bedrock_on:    bool  = False
    bedrock_depth: float = 10.0

    # ── z_inf en grupo — política por criterio (S54) ─────────────────────────
    # Criterios clásico / geoestático / estructural: z_inf se calcula por
    # zapata usando el Δσv TOTAL en el eje de esa zapata, es decir el propio
    # más el aporte de TODAS las demás zapatas del grupo (superposición
    # Boussinesq). Es intrínsecamente individual y no tiene selector.
    #
    # Criterio n·B: es puramente geométrico (z_inf = n·B), el aporte de las
    # vecinas no lo afecta. Este selector decide cómo se aplica en grupo:
    #   "individual" — cada zapata usa su propio n·B_i (default)
    #   "max"        — todas usan el mayor n·B del grupo
    group_nB_mode: str = "individual"   # "individual" | "max"

    # ── Condición de análisis global — fijada en Módulo 02 ──────────────────
    # "drained" = largo plazo (φ', c')  |  "total" = corto plazo (φᵤ, cᵤ)
    # Este valor se fija al aplicar el perfil y es de solo lectura en los
    # demás módulos (M03, M04, M06).
    analysis_mode: str = "drained"

    # Df es la única profundidad de desplante (desde superficie hasta base zapata).

    # ── Modo de presión aplicada ─────────────────────────────────────────────
    # "calc"  : q_act = (Pu + W_zapata + W_suelo) / A  [comportamiento original]
    # "bruto" : q_act = Pu / A  (Pu ya incluye todos los pesos)
    q_mode: str = "calc"

    # ── Módulo 03 ────────────────────────────────────────────────────────────
    found_type: str   = "Zapata aislada cuadrada"
    LB_ratio:   float = 1.0
    B_proposed: float = 1.2
    FS:         float = 3.0
    hz:          float = 0.50
    selfweight:  bool  = True
    sizing_results: list = field(default_factory=list)   # list[Footing]
    sizing_detail:  list = field(default_factory=list)   # list[dict]
    # Zapatas combinadas (web): cada grupo es la lista de node_id de sus zapatas.
    # capacity_members guarda las zapatas individuales del último cálculo.
    footing_groups:    list = field(default_factory=list)   # list[list[str]]
    capacity_members:  dict = field(default_factory=dict)   # {node_id: Footing}

    # ── Módulo 04 ────────────────────────────────────────────────────────────
    bc4_overrides:   dict = field(default_factory=dict)   # {node_id: {B, L}}
    bearing_results: list = field(default_factory=list)
    bearing_method:  str  = "Meyerhof"

    # ── Módulo 05 ────────────────────────────────────────────────────────────
    bulb_threshold: float = 0.10   # legado M05 — usar influence_alpha para M06
    bulb_z_max:     float = 8.0
    bulb_results:   Any   = None

    # ── Zona de afectación — configuración global (M06) ──────────────────────
    # Criterio para determinar la profundidad de influencia z_a en todos los
    # cálculos de asentamiento (elástico, consolidación, bulbo del M06).
    #
    #   "clasico"     — Δσv(z) < alpha · q₀          (umbral constante, Das)
    #   "geoestatico" — Δσv(z) = alpha · σ'v(z)      (umbral crece con z)
    #   "nB"          — z_inf = n × B                 (múltiplo de B)
    #
    # influence_alpha es la fracción α compartida por clasico y geoestatico.
    # Sustituye a bulb_threshold para los cálculos del M06.
    influence_criterio: str   = "clasico"   # "clasico" | "geoestatico" | "nB"
    influence_alpha:    float = 0.10        # fracción α (default 10 %)
    influence_nB:       float = 5.0         # múltiplo n para criterio "nB": z_inf = n × B
    influence_m:        float = 0.20        # coef. resistencia estructural (CSN 73 001 / GEO5)

    # ── Convención de esfuerzo geostático para netting de q0 — Elástico (S47) ──
    # "total"    → q_total_overburden()  (comportamiento histórico, hasta S46)
    # "efectivo" → q_overburden()        (consistente con criterio "geoestatico"
    #              y con Consolidación; default para proyectos nuevos desde S47)
    # NOTA: este default de clase rige sesiones nuevas / "Nuevo proyecto".
    # La carga de archivos guardados ANTES de S47 (sin esta clave) se fuerza a
    # "total" explícitamente en proyecto.py para no alterar resultados ya
    # reportados — ver load_project() / apply_to_state().
    elastic_overburden_mode: str = "efectivo"

    # ── Convención de esfuerzo geostático no drenado — Capacidad de carga (S48) ──
    # Rige el término de sobrecarga q en la ecuación de capacidad portante
    # de Módulo 04 (Terzaghi y Meyerhof) cuando el análisis está en condición
    # NO drenada (phi=0, parámetros totales cu). Sin efecto en condición
    # drenada (phi>0), donde CimentApp ya usa esfuerzo efectivo — coincidente
    # con GEO5 — sin cambios.
    #
    #   "efectivo" → q_overburden()       (resta presión de poros bajo NF;
    #                replica la convención de GEO5, verificada empíricamente
    #                en los 4 casos de estudio Benítez & Gómez 2026 — ver
    #                "Informe_Comparacion_CimentApp_GEO5_Consolidado", §2.5.1,
    #                §4.4, §5.4. Default para proyectos nuevos desde S48.)
    #   "total"    → q_total_overburden() (comportamiento histórico de
    #                CimentApp hasta S47, sin restar presión de poros)
    #
    # Motivación (Prioridad 3 del informe consolidado): el efecto de esta
    # convención es inversamente proporcional a cu y se concentra en suelo
    # granular saturado o arcilla de baja cohesión no drenada, donde el
    # análisis no drenado es más representativo de condiciones reales de
    # obra a corto plazo — el escenario donde más importa que el resultado
    # sea confiable.
    #
    # NOTA: este default de clase rige sesiones nuevas / "Nuevo proyecto".
    # La carga de archivos guardados ANTES de S48 (sin esta clave) se fuerza
    # a "total" explícitamente en proyecto.py para no alterar resultados ya
    # reportados — ver load_project() / apply_to_state(), mismo patrón que
    # elastic_overburden_mode (S47).
    bearing_undrained_q_mode: str = "efectivo"

    # ── Espesor máximo de sub-estrato — Consolidación (S50) ──────────────────
    # Controla la subdivisión interna del estrato compresible en
    # consolidation_settlement_layers() (Módulo 06, subtab Consolidación).
    # La fórmula de consolidación (Sc = H/(1+e0)·Cc·log10(...)) no es lineal
    # en Δσ, así que un sub-estrato ancho promedia peor el gradiente de Δσ
    # con la profundidad que uno delgado — la diferencia es más marcada
    # cerca de Df (donde Δσ cae rápido) y en suelo sobreconsolidado (dos
    # términos log, Cr+Cc).
    #
    #   3.00 m (default) — comportamiento histórico de CimentApp (hasta S49,
    #                regla fija _MAX_SUBLAYER_H, no configurable).
    #
    # S57 — dentro de cada estrato, los fragmentos que resultan de la rejilla
    # global (medida desde el fondo de cada tramo compresible continuo, más
    # el corte obligado en cada frontera entre estratos) se reordenan de
    # MENOR A MAYOR hacia abajo, en vez de dejarlos en la posición que les
    # tocó por coincidencia con esa rejilla. Así el fragmento más pequeño de
    # un estrato queda siempre junto a la zapata (mayor gradiente de Δσz) y
    # el más grande —hasta max_H— junto al fondo de ese mismo estrato, sin
    # que ninguna partición completa quede justo arriba de una más pequeña
    # dentro de un mismo estrato. El total de sub-estratos y sus longitudes
    # no cambian frente al criterio de la rejilla global — solo el orden en
    # que se colocan. Ver geotecnia.subdivide_profile() para el detalle y
    # un ejemplo numérico.
    #   0.05 – 0.50 m    — subdivisión más fina; acerca el resultado a GEO5
    #                (que subdivide internamente en incrementos de este
    #                orden) a costa de más sub-estratos calculados y una
    #                memoria de cálculo más larga.
    #
    # Verificado empíricamente (casos CONSO_1, CONSO_2, sc_mixto — informe
    # de verificación cruzada CimentApp-GEO5, Benítez & Gómez 2026): NO es
    # una corrección universal — en algunos perfiles el efecto es mínimo
    # (CONSO_2: <0.1 puntos porcentuales) y en otros es grande (sc_mixto,
    # suelo sobreconsolidado: mejora de ~44%). Se expone como parámetro para
    # que el usuario decida la precisión, no como un valor "correcto" único.
    #
    # NOTA: igual que elastic_overburden_mode (S47) y bearing_undrained_q_mode
    # (S48), este default de clase rige solo proyectos nuevos. Los archivos
    # .ciment guardados antes de S50 no tienen esta clave y deben reproducir
    # el comportamiento histórico exacto (3.0 m) al abrirse — ver
    # proyecto.py, load_project() / apply_to_state().
    consolidation_max_sublayer_h: float = 3.0

    # ── Módulo 06 ────────────────────────────────────────────────────────────
    settlement_results:     list = field(default_factory=list)
    consolidation_results:  list = field(default_factory=list)

    # ── Módulo 07 ────────────────────────────────────────────────────────────
    group_results:        list = field(default_factory=list)   # Sc (consolidación)
    group_consolidation_web_results: list = field(default_factory=list)  # caché detallada API web
    group_distribution_results: list = field(default_factory=list)  # Sc en 5 puntos
    group_elastic_results:      list = field(default_factory=list)  # Se (inmediatos) — S52
    group_total_results:        list = field(default_factory=list)  # St = Se+Sc — S52

    # ── Límites normativos configurables por el usuario ─────────────────────────
    # SE_OK = 25 mm es fijo (normativo). SE_WARN es configurable.
    # SD_OK = 20 mm es fijo. SD_WARN es configurable.
    se_warn:  float = 50.0   # mm — límite superior asentamiento inmediato / consolidación
    sd_warn:  float = 40.0   # mm — límite superior asentamiento diferencial

    # ── Factor de mayoración de cargas (S44) ─────────────────────────────────
    # Las cargas Pu ingresadas en M01 son cargas últimas (mayoradas).
    # Para los módulos de asentamiento (M05) se usa la carga de servicio:
    #   Ps = Pu / load_factor
    # Si use_ultimate_for_settlement=True, se usa Pu directamente en asentamientos.
    # La capacidad de carga (M03) siempre usa Pu — sin cambios.
    load_factor:               float = 1.4    # factor f — Ps = Pu / f
    use_ultimate_for_settlement: bool = False  # True → usar Pu en asentamientos

    # ── Zapatas tipo — etiquetas por nodo (S45) ──────────────────────────────
    # node_id → etiqueta ("ZT-1", "ZT-User-1", …). Vacío = sin tipos asignados.
    # Alimentado por M03 al dimensionar (auto) o al aplicar tipos manuales.
    tipo_labels: dict = field(default_factory=dict)

    # ── Asentamientos diferenciales (Módulo 08) — S34 ───────────────────────
    # Resultado del último cálculo de diferencial.
    # differential_simple: modo Se+Sc individual (M06)
    # differential_grupo:  modo Sc con solapamiento Boussinesq (M07)
    differential_simple: dict = field(default_factory=dict)
    differential_grupo:  dict = field(default_factory=dict)

    # ── Personalización ──────────────────────────────────────────────────────
    project_name:    str = ""          # Nombre del proyecto (memorias PDF)
    user_name:       str = ""          # Nombre del proyectista
    logo_path:       str = ""          # Ruta al logo PNG
    active_theme:    dict = None        # Dict completo del tema activo (colores UI + PDF)


state = AppState()

# ── Límites normativos de asentamiento (fuente única — b-04) ─────────────────
# Usados por tab_asentamientos.py y tab_grupo.py. Definir aquí evita
# que los módulos tengan valores distintos si se cambia el límite normativo.
SE_OK   = 25.0   # mm — asentamiento admisible (verde) — FIJO, normativo
# SE_WARN: valor por defecto; el valor real en ejecución viene de state.se_warn
SE_WARN = 50.0   # mm — asentamiento límite (amarillo) — configurable por usuario

# ── Límites normativos de asentamiento DIFERENCIAL entre esquinas ────────────
SD_OK   = 20.0   # mm — diferencial admisible (verde) — FIJO, normativo
# SD_WARN: valor por defecto; el valor real en ejecución viene de state.sd_warn
SD_WARN = 40.0   # mm — diferencial límite (amarillo) — configurable por usuario


def get_limits():
    """
    Devuelve los límites normativos actuales como (SE_OK, se_warn, SD_OK, sd_warn).
    se_warn y sd_warn vienen de state para respetar la configuración del usuario.
    SE_OK y SD_OK son fijos (normativos).
    Siempre importar límites con esta función o leyendo state.se_warn / state.sd_warn
    directamente — nunca usar la constante SE_WARN / SD_WARN en módulos que calculan
    el estado ok/warn/fail, ya que esas constantes no se actualizan en ejecución.
    """
    return SE_OK, state.se_warn, SD_OK, state.sd_warn


# ── Resolución de Df por zapata — fuente única (fix S51) ────────────────────
#
# BUG histórico: cada vez que M03 cargaba/refrescaba zapatas desde la grilla
# (_load / restore_from_state en tab_capacidad.py), grababa un valor NUMÉRICO
# explícito de Df en bc4_overrides[node_id]["Df"] — sin importar si el usuario
# había tecleado ese Df a mano o si solo estaba heredando el Df global tal
# cual. La única forma de "reconocer" una zapata heredada era comparar su Df
# guardado contra el Df global anterior (_sync_inherited_df, tab_capacidad.py)
# — comparación que se rompe después de 2+ vueltas de "cambiar Df global →
# tocar zapatas → cambiar Df global otra vez", porque el Df global "anterior"
# de referencia (_soil_fingerprint) no se actualiza en cada cambio de M02.
# Resultado: zapatas quedaban con un Df obsoleto de una vuelta intermedia,
# sin aviso, y las memorias de cálculo lo imprimían tal cual.
#
# FIX: en vez de comparar valores numéricos, se guarda una bandera explícita
# df_manual en el override. Sin esa bandera (o en False), la zapata SIEMPRE
# sigue al Df global vigente, sin importar qué número quedó grabado antes.
# Solo se "congela" un Df propio cuando el usuario lo edita a mano en el
# panel de M03 (_recalc_current) y se marca df_manual=True explícitamente.
#
# get_ft_df(node_id) es la ÚNICA función que debe usarse en todo el proyecto
# para resolver el Df absoluto de una zapata — reemplaza los patrones
# dispersos "ovr.get('Df', state.Df)" que no distinguían heredado de manual.
def get_ft_df(node_id) -> float:
    """
    Profundidad de desplante (Df) absoluta desde superficie para la zapata
    node_id. Fuente única de verdad — ver nota arriba (fix S51).

    - Si la zapata no tiene override, o el override no tiene df_manual=True:
      devuelve state.Df (el global vigente), SIEMPRE, sin importar qué
      número numérico de Df haya quedado grabado en el override por una
      carga/refresh anterior.
    - Si df_manual=True (el usuario editó Df a mano para esa zapata en M03):
      devuelve el Df propio guardado en el override.
    """
    ovr = state.bc4_overrides.get(node_id, {})
    if ovr.get("df_manual", False):
        return ovr.get("Df", state.Df)
    # Zapata combinada ("A1+A2"): se usa el Df de su zapata más somera, el mismo
    # con el que se calcula su capacidad, para que asentamientos no use otro.
    if "+" in str(node_id):
        return min(get_ft_df(member) for member in str(node_id).split("+"))
    return state.Df


def set_ft_df_manual(node_id, df: float) -> None:
    """Fija un Df individual para node_id, editado a mano por el usuario
    (M03, panel de zapata activa). Marca df_manual=True — esta zapata deja
    de heredar el Df global hasta que se llame a clear_ft_df_manual()."""
    ovr = state.bc4_overrides.get(node_id, {})
    state.bc4_overrides[node_id] = {**ovr, "Df": df, "df_manual": True}


def clear_ft_df_manual(node_id) -> None:
    """Vuelve a hacer que node_id herede el Df global — borra el Df propio
    y la bandera df_manual del override (deja B/L intactos si existen)."""
    if node_id not in state.bc4_overrides:
        return
    ovr = dict(state.bc4_overrides[node_id])
    ovr.pop("Df", None)
    ovr.pop("df_manual", None)
    state.bc4_overrides[node_id] = ovr
