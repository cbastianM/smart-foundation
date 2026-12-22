"""
memoria_tiempo_pdf.py
=====================
Memoria PDF del tiempo de consolidación (S29).
Arquitectura espejo de memoria_consolidacion_pdf.py.

Estructura del documento:
  §0  Resumen  — hitos globales por zapata
  §1  Datos de entrada  — parámetros de cada capa (Cv, Hdr, drenaje)
  §2  Fundamento teórico — Tv, Ec. 9.42 / 9.43
  §3  Gráfico U(%) vs t  — curvas por capa
  §4  Tabla de hitos por capa — t50, t75, t90, t95
  §5  Desarrollo numérico por capa — Tv, t para cada hito
  §6  Referencias

API pública:
    export_pdf_tiempo(footing, res, tiempo_res, filepath)
    export_pdf_tiempo_all(all_results, filepath)

Parámetros de tiempo_res: dict retornado por consolidation_time_layers()
  Claves: layers_time, t_arr_global, U_arr_global,
          t_50_global, t_75_global, t_90_global, t_95_global,
          t_max_years, controlling_layer
  layers_time[i]: name, cv, Hdr, H_layer, drainage,
                  Sc_mm, t_50, t_75, t_90, t_95,
                  t_arr (array), U_arr (array)
"""
from __future__ import annotations
import io
import math
from datetime import datetime
from typing import Any


# =============================================================================
# HELPERS INTERNOS
# =============================================================================

def _get_theme() -> dict:
    try:
        from backend.theme import get_active_theme as _g
        return _g()
    except Exception:
        return {}


def _get_project_info() -> tuple[str, str, str]:
    try:
        from backend.domain.state import state as _s
        return (getattr(_s, "project_name", "") or "",
                getattr(_s, "user_name",    "") or "",
                getattr(_s, "logo_path",    "") or "")
    except Exception:
        return "", "", ""


def _get_colors(theme: dict) -> dict:
    from reportlab.lib import colors
    C_BLUE      = colors.HexColor(theme.get("pdf_primary",      "#1565C0"))
    C_BLUE_MID  = colors.HexColor(theme.get("pdf_primary_mid",  "#90B8E8"))
    C_BLUE_LITE = colors.HexColor(theme.get("pdf_primary_lite", "#E3F0FF"))
    C_DARK      = colors.HexColor("#1A1A1A")
    C_GRAY      = colors.HexColor("#666666")
    C_LGRAY     = colors.HexColor(theme.get("pdf_primary_lite", "#F4F6FA"))
    C_GREEN     = colors.HexColor(theme.get("pdf_ok",   "#1B5E20"))
    C_RED       = colors.HexColor(theme.get("pdf_fail", "#B71C1C"))
    C_ORANGE    = colors.HexColor("#E65100")
    C_WHITE     = colors.white
    C_GREEN_LT  = colors.HexColor("#E8F5E9")
    C_RED_LT    = colors.HexColor("#FFEBEE")
    C_ORANGE_LT = colors.HexColor("#FFF8E1")
    return dict(
        C_BLUE=C_BLUE, C_BLUE_MID=C_BLUE_MID, C_BLUE_LITE=C_BLUE_LITE,
        C_DARK=C_DARK, C_GRAY=C_GRAY, C_LGRAY=C_LGRAY,
        C_GREEN=C_GREEN, C_RED=C_RED, C_ORANGE=C_ORANGE,
        C_WHITE=C_WHITE,
        C_GREEN_LT=C_GREEN_LT, C_RED_LT=C_RED_LT, C_ORANGE_LT=C_ORANGE_LT,
    )


# =============================================================================
# ESTILOS
# =============================================================================

def _build_styles(col: dict) -> dict:
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums  import TA_LEFT, TA_CENTER

    base = getSampleStyleSheet()

    def s(name, **kw):
        parent = kw.pop("parent", base["Normal"])
        return ParagraphStyle(name, parent=parent, **kw)

    C_BLUE   = col["C_BLUE"]
    C_DARK   = col["C_DARK"]
    C_GRAY   = col["C_GRAY"]
    C_GREEN  = col["C_GREEN"]
    C_RED    = col["C_RED"]
    C_ORANGE = col["C_ORANGE"]

    return {
        "sec":     s("sec_t",   fontSize=11, fontName="Helvetica-Bold",
                      textColor=C_BLUE,   spaceBefore=12, spaceAfter=3),
        "sub":     s("sub_t",   fontSize=9,  fontName="Helvetica-Bold",
                      textColor=C_BLUE,   spaceBefore=6,  spaceAfter=2),
        "body":    s("body_t",  fontSize=8.5,fontName="Helvetica",
                      textColor=C_DARK,   leading=13),
        "mono":    s("mono_t",  fontSize=8,  fontName="Courier",
                      textColor=C_DARK,   leading=12),
        "mono_b":  s("monob_t", fontSize=8,  fontName="Courier-Bold",
                      textColor=C_BLUE,   leading=12),
        "lbl":     s("lbl_t",   fontSize=8,  fontName="Helvetica",
                      textColor=C_GRAY),
        "ok":      s("ok_t",    fontSize=9,  fontName="Helvetica-Bold",
                      textColor=C_GREEN),
        "warn":    s("warn_t",  fontSize=9,  fontName="Helvetica-Bold",
                      textColor=C_ORANGE),
        "fail":    s("fail_t",  fontSize=9,  fontName="Helvetica-Bold",
                      textColor=C_RED),
        "note":    s("note_t",  fontSize=7.5,fontName="Helvetica-Oblique",
                      textColor=C_GRAY,   leading=10,
                      leftIndent=6, spaceBefore=2, spaceAfter=4),
        "formula": s("form_t",  fontSize=8.5,fontName="Courier-Bold",
                      textColor=C_DARK,   leading=14,
                      leftIndent=18, spaceBefore=3, spaceAfter=3),
        "ref":     s("ref_t",   fontSize=7.5,fontName="Helvetica-Oblique",
                      textColor=C_GRAY,   leading=10),
        "center":  s("ctr_t",   fontSize=8,  fontName="Helvetica",
                      textColor=C_DARK,   alignment=TA_CENTER),
        "caption": s("cap_t",   fontSize=7.5,fontName="Helvetica-Oblique",
                      textColor=C_GRAY,   alignment=TA_CENTER,
                      spaceBefore=1, spaceAfter=4),
    }


# =============================================================================
# FLOWABLES
# =============================================================================

def _make_flowables(col: dict):
    from reportlab.platypus.flowables import Flowable
    from reportlab.lib import colors

    C_BLUE      = col["C_BLUE"]
    C_BLUE_MID  = col["C_BLUE_MID"]
    C_GREEN     = col["C_GREEN"]
    C_RED       = col["C_RED"]
    C_ORANGE    = col["C_ORANGE"]
    C_GREEN_LT  = col["C_GREEN_LT"]
    C_RED_LT    = col["C_RED_LT"]
    C_ORANGE_LT = col["C_ORANGE_LT"]

    class HLine(Flowable):
        def __init__(self, width, thickness=0.5, color=None, space=4):
            super().__init__()
            self.width     = width
            self.thickness = thickness
            self.color     = color or C_BLUE_MID
            self._space    = space
            self.height    = thickness + space

        def draw(self):
            self.canv.setStrokeColor(self.color)
            self.canv.setLineWidth(self.thickness)
            self.canv.line(0, self._space / 2, self.width, self._space / 2)

    class SummaryBox(Flowable):
        """Caja de resumen temporal prominente."""
        def __init__(self, footing_id: str,
                     t_50: float, t_90: float, t_95: float,
                     controlling: str, n_layers: int,
                     Sc_total: float, width: float):
            super().__init__()
            self.footing_id  = footing_id
            self.t_50        = t_50
            self.t_90        = t_90
            self.t_95        = t_95
            self.controlling = controlling
            self.n_layers    = n_layers
            self.Sc_total    = Sc_total
            self.width       = width
            self.height      = 100

        def draw(self):
            c = self.canv
            W = self.width; H = self.height
            fc = C_BLUE_LT  = colors.HexColor("#E3F0FF")
            bc = C_BLUE
            tc = C_BLUE

            c.setFillColor(fc)
            c.setStrokeColor(bc)
            c.setLineWidth(1.5)
            c.roundRect(0, 0, W, H, 6, fill=1, stroke=1)
            c.setFillColor(bc)
            c.roundRect(0, 0, 8, H, 4, fill=1, stroke=0)

            # Título
            c.setFillColor(tc)
            c.setFont("Helvetica-Bold", 11)
            c.drawString(20, H - 22,
                         f"Zapata {self.footing_id}  —  Tiempo de Consolidacion")

            # Hitos principales
            c.setFont("Helvetica-Bold", 9)
            c.setFillColor(colors.HexColor("#1A1A1A"))
            c.drawString(20, H - 40,
                         f"t90 = {self.t_90:.3f} anos     "
                         f"t50 = {self.t_50:.3f} anos     "
                         f"t95 = {self.t_95:.3f} anos")

            # Capa controlante y Sc
            c.setFont("Helvetica", 8)
            c.setFillColor(colors.HexColor("#444444"))
            c.drawString(20, H - 58,
                         f"Capa mas lenta: {self.controlling}     "
                         f"Capas compresibles: {self.n_layers}     "
                         f"Sc total = {self.Sc_total:.2f} mm")

            # Nota metodológica
            c.setFont("Helvetica-Oblique", 7)
            c.setFillColor(colors.HexColor("#666666"))
            c.drawString(20, H - 74,
                "Teoria de Terzaghi (1925): Tv = Cv·t / Hdr²")
            c.drawString(20, H - 86,
                "U<=60%: Tv = (pi/4)·(U/100)²  |  U>60%: Tv = 1.781 - 0.933·log(100-U%)  "
                "[Das (2015) Ec. 9.42-9.43]")

    return HLine, SummaryBox


# =============================================================================
# GRÁFICO U vs t
# =============================================================================

def _fig_to_buf(fig) -> io.BytesIO:
    import matplotlib.pyplot as plt
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=140,
                bbox_inches="tight", facecolor="white")
    buf.seek(0)
    plt.close(fig)
    return buf


def _graf_u_vs_t(tiempo_res: dict, footing_id: str,
                 col_hex: str = "#1565C0") -> io.BytesIO:
    """Curva U(%) vs t por capa — idéntica a la UI pero adaptada para PDF."""
    import matplotlib.pyplot as plt
    import numpy as np

    layers_t = tiempo_res["layers_time"]

    fig, ax = plt.subplots(figsize=(7.0, 3.8), facecolor="white")
    ax.set_facecolor("#FAFAFA")

    if not layers_t:
        ax.text(0.5, 0.5, "Sin capas compresibles",
                ha="center", va="center", transform=ax.transAxes,
                fontsize=11, color="#888")
        return _fig_to_buf(fig)

    LAYER_COLORS = [
        "#1565C0", "#2E7D32", "#E65100", "#6A1B9A",
        "#00838F", "#AD1457", "#F57F17", "#37474F",
    ]

    t_max = max(float(lt["t_arr"][-1]) for lt in layers_t)

    # Líneas de referencia
    for u_ref in [50.0, 75.0, 90.0, 95.0]:
        ax.axhline(u_ref, color="#BDBDBD", lw=0.7, ls=":", alpha=0.7, zorder=1)
        ax.text(t_max * 1.001, u_ref, f"{int(u_ref)}%",
                va="center", fontsize=6, color="#999")

    # Curva por capa
    for i, lt in enumerate(layers_t):
        col = LAYER_COLORS[i % len(LAYER_COLORS)]
        lbl = lt["name"]
        if len(lbl) > 18:
            lbl = lbl[:17] + "..."
        drain_lbl = "2v" if lt["drainage"] == "doble" else "1v"
        legend_lbl = f"{lbl}  [Cv={lt['cv']:.2f} | Hdr={lt['Hdr']:.2f}m | {drain_lbl}]"

        ax.plot(lt["t_arr"], lt["U_arr"],
                color=col, lw=2.0, ls="-", label=legend_lbl, zorder=4)

        # Marcadores en hitos
        for u_hit, t_hit, mk in [(50.0, lt["t_50"], "o"),
                                  (90.0, lt["t_90"], "s"),
                                  (95.0, lt["t_95"], "^")]:
            if t_hit <= t_max * 0.999:
                ax.plot(t_hit, u_hit, marker=mk, color=col,
                        ms=5, zorder=5, clip_on=False)
                ax.annotate(f"{t_hit:.2f}a",
                            xy=(t_hit, u_hit),
                            xytext=(0, 6), textcoords="offset points",
                            fontsize=5, color=col, ha="center", zorder=6)

    ax.set_xlim(0, t_max)
    ax.set_ylim(0, 102)
    ax.set_xlabel("Tiempo (anos)", fontsize=8)
    ax.set_ylabel("Grado de consolidacion U (%)", fontsize=8)
    ax.set_title(
        f"Evolucion temporal U(%) — Zapata {footing_id}\n"
        f"Marcadores: circulo=t50  cuadrado=t90  triangulo=t95",
        fontsize=8.5, color=col_hex, fontweight="bold")
    n_capas = len(layers_t)
    if n_capas <= 3:
        ax.legend(fontsize=6.5, loc="lower right", framealpha=0.92)
    else:
        ax.legend(fontsize=6, loc="upper center",
                  bbox_to_anchor=(0.5, -0.18),
                  ncol=2, framealpha=0.92)
    ax.grid(True, ls="--", alpha=0.25)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(pad=0.6)
    return _fig_to_buf(fig)


# =============================================================================
# HEADER / FOOTER
# =============================================================================

def _build_header_footer(canv, doc, PH, MT, PW, ML, MR, MB,
                         col, now, footing_id, proj, user, logo, page_num):
    from reportlab.lib.units import cm

    C_BLUE     = col["C_BLUE"]
    C_BLUE_MID = col["C_BLUE_MID"]
    C_GRAY     = col["C_GRAY"]
    C_WHITE    = col["C_WHITE"]

    page_num[0] += 1
    canv.saveState()

    hdr_h = 1.1 * cm
    hdr_y = PH - MT
    canv.setFillColor(C_BLUE)
    canv.rect(ML, hdr_y, PW - ML - MR, hdr_h, fill=1, stroke=0)

    if logo:
        try:
            from reportlab.lib.utils import ImageReader
            img = ImageReader(logo)
            logo_h = hdr_h * 0.82
            logo_w = logo_h * 2.0
            canv.drawImage(img, ML + 4, hdr_y + (hdr_h - logo_h) / 2,
                           width=logo_w, height=logo_h,
                           preserveAspectRatio=True, mask="auto")
        except Exception:
            pass

    canv.setFillColor(C_WHITE)
    canv.setFont("Helvetica-Bold", 9)
    tx = ML + (6.0 * cm if logo else 0.3 * cm)
    ty = hdr_y + hdr_h / 2 - 3
    title_txt = (f"{proj}  —  " if proj else "") + "CimentApp"
    canv.drawString(tx, ty, title_txt)
    canv.setFont("Helvetica", 7.5)
    canv.drawRightString(PW - MR - 0.2 * cm, ty,
                         f"Tiempo de Consolidacion  |  Zapata {footing_id}")

    canv.setFillColor(C_GRAY)
    canv.setFont("Helvetica", 7)
    info_y = hdr_y - 0.45 * cm
    if user:
        canv.drawString(ML, info_y, f"Proyectista: {user}")
    canv.drawRightString(PW - MR, info_y, f"{now}")

    canv.setStrokeColor(C_BLUE_MID)
    canv.setLineWidth(0.4)
    canv.line(ML, MB, PW - MR, MB)
    canv.setFillColor(C_GRAY)
    canv.setFont("Helvetica", 7)
    canv.drawString(ML, MB - 0.35 * cm,
                    "CimentApp — Memoria Tiempo de Consolidacion — Das (2015) Cap. 9")
    canv.drawRightString(PW - MR, MB - 0.35 * cm,
                         f"Pagina {page_num[0]}")
    canv.restoreState()


# =============================================================================
# STORY
# =============================================================================

def _build_story(footing, res: dict, tiempo_res: dict,
                 CW: float, styles: dict,
                 HLine, SummaryBox, col: dict) -> list:
    from reportlab.platypus import (Paragraph, Spacer, Table, TableStyle,
                                    KeepTogether, Image as RLImage)
    from reportlab.lib import colors
    from reportlab.lib.units import cm

    C_BLUE     = col["C_BLUE"]
    C_BLUE_MID = col["C_BLUE_MID"]
    C_LGRAY    = col["C_LGRAY"]
    C_WHITE    = col["C_WHITE"]
    C_GREEN    = col["C_GREEN"]
    C_RED      = col["C_RED"]
    C_ORANGE   = col["C_ORANGE"]
    try:
        col_hex = "#" + "".join(f"{int(x*255):02X}"
                                 for x in col["C_BLUE"].rgb())
    except Exception:
        col_hex = "#1565C0"

    sty       = styles
    story     = []
    layers_t  = tiempo_res.get("layers_time", [])
    Sc_total  = res.get("Sc_total_mm", 0.0)
    B   = res.get("B", 0);   L   = res.get("L", 0)
    Df  = res.get("Df", 0);  q0  = res.get("q0", 0)

    # Hito de la capa más lenta (t90 máximo)
    if layers_t:
        ctrl = max(layers_t, key=lambda lt: lt["t_90"])
        ctrl_name = ctrl["name"]
    else:
        ctrl_name = "—"

    t_50 = tiempo_res.get("t_50_global", 0.0)
    t_75 = tiempo_res.get("t_75_global", 0.0)
    t_90 = tiempo_res.get("t_90_global", 0.0)
    t_95 = tiempo_res.get("t_95_global", 0.0)

    def P(txt, s="body"):
        safe = str(txt).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
        return Paragraph(safe, sty[s])

    def sec(title):
        story.append(Spacer(1, 4))
        story.append(P(title, "sec"))
        story.append(HLine(CW, thickness=0.8, color=C_BLUE, space=3))

    def subsec(title):
        story.append(P(title, "sub"))
        story.append(HLine(CW, thickness=0.3, color=C_BLUE_MID, space=2))

    def tbl(data, col_widths, header_rows=1):
        t = Table(data, colWidths=col_widths)
        ts = TableStyle([
            ("BACKGROUND",    (0, 0), (-1, header_rows - 1), C_BLUE),
            ("TEXTCOLOR",     (0, 0), (-1, header_rows - 1), C_WHITE),
            ("FONTNAME",      (0, 0), (-1, header_rows - 1), "Helvetica-Bold"),
            ("FONTSIZE",      (0, 0), (-1, -1), 7.5),
            ("GRID",          (0, 0), (-1, -1), 0.3, C_BLUE_MID),
            ("ROWBACKGROUNDS",(0, header_rows), (-1, -1), [C_WHITE, C_LGRAY]),
            ("ALIGN",         (0, 0), (-1, -1), "CENTER"),
            ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING",    (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ])
        t.setStyle(ts)
        return t

    # ─────────────────────────────────────────────────────────────────────────
    # §0  RESUMEN
    # ─────────────────────────────────────────────────────────────────────────
    story.append(SummaryBox(
        footing_id=footing.node_id,
        t_50=t_50, t_90=t_90, t_95=t_95,
        controlling=ctrl_name,
        n_layers=len(layers_t),
        Sc_total=Sc_total,
        width=CW,
    ))
    story.append(Spacer(1, 10))

    # ─────────────────────────────────────────────────────────────────────────
    # §1  DATOS DE ENTRADA
    # ─────────────────────────────────────────────────────────────────────────
    sec("1. DATOS DE ENTRADA")

    entrada = [
        ["Parametro", "Valor", "Parametro", "Valor"],
        ["Nodo / Zapata", footing.node_id,
         "Carga columna  P", f"{footing.Pu:.0f} kN"],
        ["Ancho B", f"{B:.3f} m",
         "Largo L", f"{L:.3f} m"],
        ["Profundidad Df", f"{Df:.3f} m",
         "q0 presion neta", f"{q0:.2f} kPa"],
        ["Sc total", f"{Sc_total:.3f} mm",
         "Capas compresibles", str(len(layers_t))],
        ["Capa mas lenta", ctrl_name,
         "t_max grafico", f"{tiempo_res.get('t_max_years', 0):.3f} anos"],
    ]
    cw_e = [CW * f for f in [0.25, 0.25, 0.25, 0.25]]
    story.append(tbl(entrada, cw_e))
    story.append(Spacer(1, 8))

    # ─────────────────────────────────────────────────────────────────────────
    # §2  FUNDAMENTO TEÓRICO
    # ─────────────────────────────────────────────────────────────────────────
    sec("2. FUNDAMENTO TEORICO")
    for ln in [
        "Teoria de consolidacion unidimensional de Terzaghi (1925).",
        "",
        "Factor tiempo adimensional:     Tv = Cv . t / Hdr^2",
        "",
        "Grado de consolidacion promedio U:",
        "  Para U = 0 a 60%:   Tv = (pi/4) . (U/100)^2                  [Ec. 9.42]",
        "  Para U > 60%:       Tv = 1.781 - 0.933 . log10(100 - U%)     [Ec. 9.43]",
        "",
        "Donde:",
        "  Cv   = coeficiente de consolidacion vertical (m^2/ano)",
        "  t    = tiempo (anos)",
        "  Hdr  = altura de drenaje (m):",
        "         drenaje doble via → Hdr = H_capa / 2",
        "         drenaje una via   → Hdr = H_capa",
        "",
        "Deteccion automatica del tipo de drenaje (S29):",
        "  Una capa drena por su cara superior si hay Arena/Grava encima,",
        "  o si su cara superior coincide con la base de la zapata (Df).",
        "  Una capa drena por su cara inferior si hay Arena/Grava debajo.",
        "  Si ambas caras drenan → doble via. Si solo una → una via.",
        "",
        "Valores tipicos de Cv por tipo de suelo (Das 2015, Tabla 9.1):",
        "  Arcilla blanda:  0.5 - 2.0  m^2/ano   (default 1.5)",
        "  Limo:            1.0 - 5.0  m^2/ano   (default 3.0)",
        "  Arcilla firme:   0.05 - 0.5 m^2/ano",
        "  El usuario puede ingresar Cv en el Modulo 02 o sobreescribirlo en M06.",
    ]:
        story.append(P(ln, "formula" if (ln and not ln.startswith(" ")
                                         and not ln.startswith("T")
                                         and not ln.startswith("G")
                                         and not ln.startswith("D")
                                         and not ln.startswith("V")) else "body"))
    story.append(Spacer(1, 6))

    # ─────────────────────────────────────────────────────────────────────────
    # §3  GRÁFICO U vs t
    # ─────────────────────────────────────────────────────────────────────────
    sec("3. GRAFICO — EVOLUCION U(%) VS TIEMPO")
    story.append(P("Curvas de grado de consolidacion por capa. "
                   "Marcadores: circulo = t50,  cuadrado = t90,  triangulo = t95.",
                   "note"))

    buf_graf = _graf_u_vs_t(tiempo_res, footing.node_id, col_hex)
    # Ancho adaptativo: si muchas capas la leyenda crece abajo
    n_capas = len(layers_t)
    fig_h_ratio = 0.48 if n_capas <= 3 else 0.58
    img = RLImage(buf_graf, width=CW * 0.96, height=CW * fig_h_ratio)
    story.append(img)
    story.append(P("Fig. 1 — Evolucion del grado de consolidacion U(%) con el tiempo "
                   "por capa compresible.", "caption"))
    story.append(Spacer(1, 6))

    # ─────────────────────────────────────────────────────────────────────────
    # §4  TABLA DE HITOS
    # ─────────────────────────────────────────────────────────────────────────
    sec("4. TABLA DE HITOS POR CAPA")
    story.append(P("Tiempo en anos para alcanzar cada grado de consolidacion.", "note"))

    hdr_h = ["Capa", "Cv (m^2/a)", "H (m)", "Hdr (m)", "Drenaje",
              "t50 (anos)", "t75 (anos)", "t90 (anos)", "t95 (anos)", "Sc (mm)"]
    rows_h = [hdr_h]
    for lt in layers_t:
        rows_h.append([
            lt["name"],
            f"{lt['cv']:.3f}",
            f"{lt['H_layer']:.3f}",
            f"{lt['Hdr']:.3f}",
            "2 vias" if lt["drainage"] == "doble" else "1 via",
            f"{lt['t_50']:.3f}",
            f"{lt['t_75']:.3f}",
            f"{lt['t_90']:.3f}",
            f"{lt['t_95']:.3f}",
            f"{lt['Sc_mm']:.3f}",
        ])
    cw_h = [CW * f for f in [0.17, 0.09, 0.07, 0.07, 0.07,
                               0.10, 0.10, 0.10, 0.10, 0.08]]
    story.append(tbl(rows_h, cw_h))
    story.append(Spacer(1, 8))

    # ─────────────────────────────────────────────────────────────────────────
    # §5  DESARROLLO NUMÉRICO POR CAPA
    # ─────────────────────────────────────────────────────────────────────────
    sec("5. DESARROLLO NUMERICO POR CAPA")

    try:
        from backend.calculations.geotecnia import _tv_from_u
    except ImportError:
        def _tv_from_u(u):
            import math as _m
            if u <= 60:
                return (_m.pi / 4) * (u / 100) ** 2
            return 1.781 - 0.933 * _m.log10(100 - u)

    for i, lt in enumerate(layers_t):
        cv_v  = lt["cv"]
        Hdr_v = lt["Hdr"]
        H_v   = lt["H_layer"]
        dr    = "doble via  (Hdr = H/2)" if lt["drainage"] == "doble" else "una via  (Hdr = H)"
        Sc_v  = lt["Sc_mm"]

        subsec(f"Capa {i+1}: {lt['name']}")
        story.append(P(
            f"Cv = {cv_v:.4f} m^2/ano   |   "
            f"H = {H_v:.3f} m   |   "
            f"Drenaje: {dr}   |   "
            f"Hdr = {Hdr_v:.3f} m   |   "
            f"Sc = {Sc_v:.3f} mm",
            "body"))
        story.append(Spacer(1, 3))

        # Tabla de desarrollo por hito
        hdr_d = ["U (%)", "Tv = f(U)", "t = Tv . Hdr^2 / Cv (anos)", "Verificacion"]
        rows_d = [hdr_d]
        for u_hit in [50.0, 75.0, 90.0, 95.0]:
            tv = _tv_from_u(u_hit)
            t  = tv * Hdr_v ** 2 / cv_v
            eq_label = ("pi/4 . (U/100)^2" if u_hit <= 60
                        else "1.781 - 0.933.log(100-U%)")
            verify = f"Tv={tv:.5f} . {Hdr_v:.3f}^2 / {cv_v:.4f} = {t:.4f} a"
            rows_d.append([
                f"{u_hit:.0f}%",
                f"Tv = {tv:.5f}  [{eq_label}]",
                f"{t:.4f}",
                verify,
            ])
        cw_d = [CW * f for f in [0.08, 0.36, 0.20, 0.36]]
        story.append(tbl(rows_d, cw_d))
        story.append(Spacer(1, 6))

    # ─────────────────────────────────────────────────────────────────────────
    # §6  REFERENCIAS
    # ─────────────────────────────────────────────────────────────────────────
    sec("6. REFERENCIAS")
    for ref in [
        "Das, B. M. (2015). Fundamentos de Ingenieria Geotecnica. 4a ed. Cengage Learning. Cap. 9.",
        "Terzaghi, K. (1925). Erdbaumechanik auf bodenphysikalischer Grundlage. Deuticke, Wien.",
        "NSR-10 Titulo H — Estudios geotecnicos.",
    ]:
        story.append(P(f"• {ref}", "ref"))

    return story


# =============================================================================
# EXPORT INDIVIDUAL
# =============================================================================

def export_pdf_tiempo(footing, res: dict, tiempo_res: dict,
                      filepath: str) -> None:
    """
    Genera el PDF de tiempo de consolidacion para una zapata.

    Parametros
    ----------
    footing    : Footing (con node_id, Pu, B, L)
    res        : dict de consolidation_settlement_layers()
    tiempo_res : dict de consolidation_time_layers()
    filepath   : ruta de salida (.pdf)
    """
    from reportlab.platypus import (SimpleDocTemplate, Spacer)
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units   import cm

    theme = _get_theme()
    col   = _get_colors(theme)
    sty   = _build_styles(col)
    HLine, SummaryBox = _make_flowables(col)

    proj, user, logo = _get_project_info()
    now = datetime.now().strftime("%d/%m/%Y  %H:%M")

    PW, PH = A4
    ML = MR = 1.8 * cm
    MT = 2.4 * cm
    MB = 1.5 * cm
    CW = PW - ML - MR

    page_num = [0]

    def on_page(canv, doc):
        _build_header_footer(
            canv, doc, PH, MT, PW, ML, MR, MB,
            col, now, footing.node_id, proj, user, logo, page_num)

    doc = SimpleDocTemplate(
        filepath,
        pagesize=A4,
        leftMargin=ML, rightMargin=MR,
        topMargin=MT + 1.2 * cm,
        bottomMargin=MB + 0.8 * cm,
    )

    story = _build_story(
        footing, res, tiempo_res, CW,
        sty, HLine, SummaryBox, col)

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)


# =============================================================================
# EXPORT TODAS LAS ZAPATAS
# =============================================================================

def export_pdf_tiempo_all(all_results: list[dict], filepath: str) -> None:
    """
    Genera un PDF con la memoria de tiempo de consolidacion
    para todas las zapatas calculadas.

    all_results: lista de dicts con claves 'footing', 'res', 'tiempo_res'
    """
    from reportlab.platypus import (SimpleDocTemplate, Spacer, PageBreak)
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units   import cm

    theme = _get_theme()
    col   = _get_colors(theme)
    sty   = _build_styles(col)
    HLine, SummaryBox = _make_flowables(col)

    proj, user, logo = _get_project_info()
    now = datetime.now().strftime("%d/%m/%Y  %H:%M")

    PW, PH = A4
    ML = MR = 1.8 * cm
    MT = 2.4 * cm
    MB = 1.5 * cm
    CW = PW - ML - MR

    page_num = [0]
    # Guardamos el footing actual para el header dinámico
    _current_footing_id = [""]

    def on_page(canv, doc):
        _build_header_footer(
            canv, doc, PH, MT, PW, ML, MR, MB,
            col, now, _current_footing_id[0],
            proj, user, logo, page_num)

    doc = SimpleDocTemplate(
        filepath,
        pagesize=A4,
        leftMargin=ML, rightMargin=MR,
        topMargin=MT + 1.2 * cm,
        bottomMargin=MB + 0.8 * cm,
    )

    full_story = []
    for i, rt in enumerate(all_results):
        ft        = rt["footing"]
        res_c     = rt["res"]
        tiempo_res = rt["tiempo_res"]
        _current_footing_id[0] = ft.node_id

        story_i = _build_story(
            ft, res_c, tiempo_res, CW,
            sty, HLine, SummaryBox, col)

        full_story.extend(story_i)
        if i < len(all_results) - 1:
            full_story.append(PageBreak())

    doc.build(full_story, onFirstPage=on_page, onLaterPages=on_page)
