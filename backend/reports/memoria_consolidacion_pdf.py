"""
memoria_consolidacion_pdf.py
============================
Generador PDF de memorias de asentamiento por consolidación primaria
(individuales y consolidadas — modo "all" con portada + índice).

Rediseñado en S37 aplicando las convenciones S35/S36:
  • Fuentes Unicode (DejaVu) vía _register_unicode_fonts()
  • Símbolos griegos y matemáticos en Unicode directo (σ, Δ, ε, ≤, ′, ₀, …)
  • FormulaBox + ResultBox + ExecutiveSummaryBox con tipografía coherente
  • Helpers de tabla _params_table() y _table_with_header()
  • Modo "all" con _DeferredHeaderCanvas (header dinámico por zapata) +
    portada con índice de zapatas

Estructura del documento (zapata individual):
  §0  Resumen ejecutivo + nota metodológica
  §1  Datos de entrada
  §2  Perfil estratigráfico  (gráfico)
  §3  Formulación general — NC / SC / SC+
  §4  Distribución Δσᵥ vs profundidad  (gráfico)
  §5  Estado de esfuerzos efectivos σ′ por capa  (gráfico)
  §6  Tabla resumen de sub-estratos compresibles
  §7  Desarrollo por sub-estrato
  §8  Asentamiento por capa  (gráfico de barras)
  §9  Verificación normativa
  §10 Referencias bibliográficas

API pública:
  export_pdf_consolidacion(footing, res, soil_layers, filepath)
  export_pdf_consolidacion_all(all_results, soil_layers, filepath)
"""
from __future__ import annotations
import io
import math
import re
from datetime import datetime
from typing import Any


# ─── LÍMITES NORMATIVOS ──────────────────────────────────────────────────────
SC_OK = 25.0   # mm — tolerable típico (NSR-10 / ACI 318)

def _get_sc_warn() -> float:
    """SC_WARN configurable por el usuario vía state.se_warn."""
    try:
        from backend.domain.state import state as _s
        return float(getattr(_s, "se_warn", 50.0))
    except Exception:
        return 50.0

SC_WARN = 50.0  # default — usar _get_sc_warn() en runtime

CASO_LABEL = {1: "NC  (Caso I)",  2: "SC  (Caso II)", 3: "SC+ (Caso III)"}
CASO_SHORT = {1: "NC", 2: "SC", 3: "SC+"}


# ═════════════════════════════════════════════════════════════════════════════
# REGISTRO DE FUENTES UNICODE
#   Reutiliza el registrador de dialogo_memoria.py para garantizar consistencia.
#   Las globales _FONT_* se reescriben tras el registro (DejaVu si está
#   disponible, fallback a Helvetica/Courier).
# ═════════════════════════════════════════════════════════════════════════════

_FONT_BODY    = "Helvetica"
_FONT_BODY_B  = "Helvetica-Bold"
_FONT_BODY_I  = "Helvetica-Oblique"
_FONT_BODY_BI = "Helvetica-BoldOblique"
_FONT_MONO    = "Courier"
_FONT_MONO_B  = "Courier-Bold"


def _register_unicode_fonts() -> None:
    """
    Idempotente. Llama al registrador de fuentes del informe de asentamiento y copia las
    globales DejaVu a este módulo. Si el registro de fuentes no está disponible o
    falla, deja los fallbacks Helvetica/Courier.
    """
    global _FONT_BODY, _FONT_BODY_B, _FONT_BODY_I, _FONT_BODY_BI
    global _FONT_MONO, _FONT_MONO_B
    try:
        import backend.reports.memoria_asentamiento_pdf as _dm
        _dm._register_unicode_fonts()
        _FONT_BODY    = getattr(_dm, "_FONT_BODY",    _FONT_BODY)
        _FONT_BODY_B  = getattr(_dm, "_FONT_BODY_B",  _FONT_BODY_B)
        _FONT_BODY_I  = getattr(_dm, "_FONT_BODY_I",  _FONT_BODY_I)
        _FONT_BODY_BI = getattr(_dm, "_FONT_BODY_BI", _FONT_BODY_BI)
        _FONT_MONO    = getattr(_dm, "_FONT_MONO",    _FONT_MONO)
        _FONT_MONO_B  = getattr(_dm, "_FONT_MONO_B",  _FONT_MONO_B)
    except Exception:
        # Fallback silencioso — el PDF se generará con Helvetica/Courier
        # (algunos símbolos Unicode pueden aparecer como □ pero no rompe).
        pass


# ═════════════════════════════════════════════════════════════════════════════
# HELPERS DE PROYECTO / TEMA / COLORES
# ═════════════════════════════════════════════════════════════════════════════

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
    C_LGRAY     = colors.HexColor("#F4F6FA")
    C_GREEN     = colors.HexColor(theme.get("pdf_ok",   "#1B5E20"))
    C_RED       = colors.HexColor(theme.get("pdf_fail", "#B71C1C"))
    C_ORANGE    = colors.HexColor("#E65100")
    C_GREEN_LT  = colors.HexColor("#E8F5E9")
    C_RED_LT    = colors.HexColor("#FFEBEE")
    C_ORANGE_LT = colors.HexColor("#FFF8E1")
    C_WHITE     = colors.white
    return dict(
        C_BLUE=C_BLUE, C_BLUE_MID=C_BLUE_MID, C_BLUE_LITE=C_BLUE_LITE,
        C_DARK=C_DARK, C_GRAY=C_GRAY, C_LGRAY=C_LGRAY,
        C_GREEN=C_GREEN, C_RED=C_RED, C_ORANGE=C_ORANGE,
        C_GREEN_LT=C_GREEN_LT, C_RED_LT=C_RED_LT, C_ORANGE_LT=C_ORANGE_LT,
        C_WHITE=C_WHITE,
    )


def _hex_from_color(c) -> str:
    """Devuelve hex string '#RRGGBB' a partir de un reportlab.lib.colors.Color."""
    try:
        return "#" + "".join(f"{int(x*255):02X}" for x in c.rgb())
    except Exception:
        return "#1565C0"


def _sc_state(sc_mm: float) -> str:
    if sc_mm <= SC_OK:           return "ok"
    if sc_mm <= _get_sc_warn():  return "warn"
    return "fail"


def _verdict_text(state: str) -> str:
    if state == "ok":
        return "CUMPLE — dentro del límite tolerable"
    if state == "warn":
        return "ADVERTENCIA — supera límite tolerable"
    return "EXCEDE LÍMITE — se requiere revisión"


# ═════════════════════════════════════════════════════════════════════════════
# ESTILOS DE PÁRRAFO
#   Todos los estilos referencian las globales _FONT_* (DejaVu si disponible).
# ═════════════════════════════════════════════════════════════════════════════

def _build_styles(col: dict) -> dict:
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums  import TA_LEFT, TA_CENTER, TA_JUSTIFY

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
        # Títulos de sección y subsección
        "sec":      s("sec_c",     fontSize=11.5, fontName=_FONT_BODY_B,
                       textColor=C_BLUE, spaceBefore=10, spaceAfter=2),
        "sub":      s("sub_c",     fontSize=9.5,  fontName=_FONT_BODY_B,
                       textColor=C_BLUE, spaceBefore=6,  spaceAfter=2),
        "subsub":   s("subsub_c",  fontSize=8.8,  fontName=_FONT_BODY_B,
                       textColor=C_DARK, spaceBefore=4,  spaceAfter=1),

        # Texto principal
        "body":     s("body_c",    fontSize=8.6, fontName=_FONT_BODY,
                       textColor=C_DARK, leading=12.6, alignment=TA_JUSTIFY),
        "body_c":   s("bodyc_c",   fontSize=8.6, fontName=_FONT_BODY,
                       textColor=C_DARK, leading=12.6, alignment=TA_CENTER),

        # Mono / fórmulas inline
        "mono":     s("mono_c",    fontSize=8.2, fontName=_FONT_MONO,
                       textColor=C_DARK, leading=11.5),
        "mono_b":   s("monob_c",   fontSize=8.2, fontName=_FONT_MONO_B,
                       textColor=C_BLUE, leading=11.5),

        # Etiquetas, notas, leyendas, captions
        "lbl":      s("lbl_c",     fontSize=7.8, fontName=_FONT_BODY,
                       textColor=C_GRAY),
        "note":     s("note_c",    fontSize=7.6, fontName=_FONT_BODY_I,
                       textColor=C_GRAY, leading=10.4,
                       leftIndent=4, spaceBefore=1, spaceAfter=4,
                       alignment=TA_JUSTIFY),
        "caption":  s("cap_c",     fontSize=7.4, fontName=_FONT_BODY_I,
                       textColor=C_GRAY, alignment=TA_CENTER,
                       spaceBefore=1, spaceAfter=5),
        "ref":      s("ref_c",     fontSize=7.6, fontName=_FONT_BODY_I,
                       textColor=C_GRAY, leading=10.4,
                       leftIndent=14, firstLineIndent=-14,
                       spaceBefore=1, spaceAfter=2),

        # Veredicto
        "ok":       s("ok_c",      fontSize=9, fontName=_FONT_BODY_B,
                       textColor=C_GREEN),
        "warn":     s("warn_c",    fontSize=9, fontName=_FONT_BODY_B,
                       textColor=C_ORANGE),
        "fail":     s("fail_c",    fontSize=9, fontName=_FONT_BODY_B,
                       textColor=C_RED),

        # Portada (modo "all")
        "cover_t":  s("covt_c",    fontSize=24, fontName=_FONT_BODY_B,
                       textColor=C_BLUE, alignment=TA_CENTER,
                       spaceBefore=8, spaceAfter=4, leading=28),
        "cover_st": s("covst_c",   fontSize=12, fontName=_FONT_BODY,
                       textColor=C_DARK, alignment=TA_CENTER,
                       spaceAfter=14, leading=15),
        "cover_h":  s("covh_c",    fontSize=11, fontName=_FONT_BODY_B,
                       textColor=C_BLUE, spaceBefore=12, spaceAfter=4),
    }


# ═════════════════════════════════════════════════════════════════════════════
# FLOWABLES ESPECIALIZADOS
# ═════════════════════════════════════════════════════════════════════════════

def _make_flowables(col: dict):
    """
    Devuelve las clases (HLine, FormulaBox, ResultBox, ExecutiveSummaryBox)
    cerradas sobre los colores activos.
    """
    from reportlab.platypus.flowables import Flowable
    from reportlab.pdfbase import pdfmetrics
    from reportlab.lib import colors

    C_BLUE      = col["C_BLUE"]
    C_BLUE_MID  = col["C_BLUE_MID"]
    C_BLUE_LITE = col["C_BLUE_LITE"]
    C_DARK      = col["C_DARK"]
    C_GRAY      = col["C_GRAY"]
    C_GREEN     = col["C_GREEN"]
    C_RED       = col["C_RED"]
    C_ORANGE    = col["C_ORANGE"]
    C_GREEN_LT  = col["C_GREEN_LT"]
    C_RED_LT    = col["C_RED_LT"]
    C_ORANGE_LT = col["C_ORANGE_LT"]

    # ── HLine ────────────────────────────────────────────────────────────────
    class HLine(Flowable):
        """Línea horizontal decorativa."""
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

    # ── FormulaBox ───────────────────────────────────────────────────────────
    class FormulaBox(Flowable):
        """
        Caja de fórmula con barra lateral azul (4 px) + fondo azul claro +
        fuente monoespaciada. Reemplaza Paragraph(fontName=Courier).

        Args:
            lines     : list[str]  — líneas a renderizar (Unicode permitido)
            width     : float       — ancho del flowable
            font_size : float       — default 8.5
            lbl_first : bool        — si True, primera línea va en bold azul
                                       (típicamente la etiqueta "Sc =", "F1 =")
        """
        def __init__(self, lines: list, width: float,
                     font_size: float = 8.5, lbl_first: bool = False):
            super().__init__()
            self.lines     = list(lines)
            self.width     = width
            self.font_size = font_size
            self.lbl_first = lbl_first
            self._line_h   = font_size * 1.45
            self._pad_v    = 5
            self._pad_l    = 14
            self.height    = self._line_h * len(self.lines) + 2 * self._pad_v

        def draw(self):
            c = self.canv
            W = self.width
            H = self.height
            # Fondo
            c.setFillColor(C_BLUE_LITE)
            c.setStrokeColor(C_BLUE_MID)
            c.setLineWidth(0.4)
            c.roundRect(0, 0, W, H, 3, fill=1, stroke=1)
            # Barra lateral
            c.setFillColor(C_BLUE)
            c.rect(0, 0, 4, H, fill=1, stroke=0)
            # Texto
            y = H - self._pad_v - self.font_size + 1
            for i, ln in enumerate(self.lines):
                if i == 0 and self.lbl_first:
                    c.setFillColor(C_BLUE)
                    c.setFont(_FONT_MONO_B, self.font_size)
                else:
                    c.setFillColor(C_DARK)
                    c.setFont(_FONT_MONO, self.font_size)
                c.drawString(self._pad_l, y, str(ln))
                y -= self._line_h

    # ── ResultBox ────────────────────────────────────────────────────────────
    class ResultBox(Flowable):
        """
        Caja de resultado tricolor (ok/warn/fail) con banda lateral gruesa.
        La primera línea va en bold + tamaño mayor.
        """
        def __init__(self, lines: list, width: float, state: str = "ok"):
            super().__init__()
            self.lines  = list(lines)
            self.width  = width
            self.state  = state
            self._line_h = 13.5
            self._pad_v  = 8
            self._pad_l  = 18
            self.height = self._line_h * len(self.lines) + 2 * self._pad_v + 4

        def draw(self):
            c = self.canv
            W = self.width; H = self.height
            if self.state == "ok":
                fc, bc, tc = C_GREEN_LT,  colors.HexColor("#2E7D32"), C_GREEN
            elif self.state == "warn":
                fc, bc, tc = C_ORANGE_LT, colors.HexColor("#F57F17"), C_ORANGE
            else:
                fc, bc, tc = C_RED_LT,    colors.HexColor("#C62828"), C_RED
            # Fondo
            c.setFillColor(fc)
            c.setStrokeColor(bc)
            c.setLineWidth(1.4)
            c.roundRect(0, 0, W, H, 5, fill=1, stroke=1)
            # Banda lateral
            c.setFillColor(bc)
            c.rect(0, 0, 7, H, fill=1, stroke=0)
            # Texto
            c.setFillColor(tc)
            y = H - self._pad_v - 11
            for i, ln in enumerate(self.lines):
                if i == 0:
                    c.setFont(_FONT_BODY_B, 10)
                else:
                    c.setFont(_FONT_BODY, 8.6)
                c.drawString(self._pad_l, y, str(ln))
                y -= self._line_h

    # ── ExecutiveSummaryBox ──────────────────────────────────────────────────
    class ExecutiveSummaryBox(Flowable):
        """
        Resumen ejecutivo §0:
          • Sₓ prominente (22pt bold) + veredicto colorado a la derecha
          • Grid 3×2 con datos clave abajo
        Posicionamiento del veredicto vía pdfmetrics.stringWidth para evitar
        solapamientos cuando Sc tiene muchos dígitos.
        """
        def __init__(self, footing_id: str, Sc: float, state: str,
                     B: float, L: float, Df: float, q0: float,
                     n_layers: int, criterio_lbl: str, width: float,
                     max_H: float = 3.0):
            super().__init__()
            self.footing_id   = footing_id
            self.Sc           = Sc
            self.state        = state
            self.B            = B
            self.L            = L
            self.Df           = Df
            self.q0           = q0
            self.n_layers     = n_layers
            self.criterio_lbl = criterio_lbl
            self.width        = width
            self.max_H        = max_H
            self.height       = 108

        def draw(self):
            c = self.canv
            W = self.width; H = self.height

            if self.state == "ok":
                fc, bc, tc = C_GREEN_LT,  colors.HexColor("#2E7D32"), C_GREEN
            elif self.state == "warn":
                fc, bc, tc = C_ORANGE_LT, colors.HexColor("#F57F17"), C_ORANGE
            else:
                fc, bc, tc = C_RED_LT,    colors.HexColor("#C62828"), C_RED

            verdict = _verdict_text(self.state)

            # Fondo + banda lateral
            c.setFillColor(fc)
            c.setStrokeColor(bc)
            c.setLineWidth(1.5)
            c.roundRect(0, 0, W, H, 6, fill=1, stroke=1)
            c.setFillColor(bc)
            c.rect(0, 0, 9, H, fill=1, stroke=0)

            # Sc principal (izquierda)
            sc_txt = f"Sc = {self.Sc:.2f} mm"
            c.setFillColor(tc)
            c.setFont(_FONT_BODY_B, 22)
            sc_x = 22
            sc_y = H - 34
            c.drawString(sc_x, sc_y, sc_txt)
            sc_w = pdfmetrics.stringWidth(sc_txt, _FONT_BODY_B, 22)

            # Veredicto (a la derecha de Sc, alineado verticalmente al baseline)
            c.setFont(_FONT_BODY_B, 10)
            verd_x_min = sc_x + sc_w + 18
            verd_w = pdfmetrics.stringWidth(verdict, _FONT_BODY_B, 10)
            # Si no cabe a la derecha, va debajo
            if verd_x_min + verd_w + 14 <= W:
                c.drawString(verd_x_min, sc_y + 6, verdict)
            else:
                c.drawString(sc_x, H - 50, verdict)

            # Línea separadora interna
            c.setStrokeColor(colors.HexColor("#BBBBBB"))
            c.setLineWidth(0.3)
            c.line(sc_x, H - 56, W - 14, H - 56)

            # Grid 3×2 de datos clave
            c.setFillColor(C_DARK)
            c.setFont(_FONT_BODY_B, 8)

            col_w = (W - sc_x - 14) / 3.0
            row_h = 16

            data = [
                [("Geometría", f"B = {self.B:.2f} m   L = {self.L:.2f} m"),
                 ("Profundidad", f"Df = {self.Df:.2f} m"),
                 ("Carga neta", f"q₀ = {self.q0:.1f} kPa")],
                [("Sub-estratos", f"{self.n_layers}  (subdiv. \u2264 {self.max_H:.2f} m)"),
                 ("Criterio z_inf", self.criterio_lbl),
                 ("Límites", f"ok ≤ {SC_OK:.0f} mm  /  warn ≤ {_get_sc_warn():.0f} mm")],
            ]
            base_y = H - 64
            for r, row in enumerate(data):
                for k, (lbl, val) in enumerate(row):
                    x = sc_x + k * col_w
                    y_lbl = base_y - r * (row_h * 2)
                    # Etiqueta gris pequeña
                    c.setFillColor(C_GRAY)
                    c.setFont(_FONT_BODY, 6.6)
                    c.drawString(x, y_lbl, lbl.upper())
                    # Valor en bold
                    c.setFillColor(C_DARK)
                    c.setFont(_FONT_BODY_B, 8)
                    c.drawString(x, y_lbl - 10, val)

    return HLine, FormulaBox, ResultBox, ExecutiveSummaryBox


# ═════════════════════════════════════════════════════════════════════════════
# HELPERS DE TABLA
# ═════════════════════════════════════════════════════════════════════════════

def _params_table(rows: list, styles: dict, col_widths: list,
                  C_WHITE, C_LGRAY, C_BLUE, C_BLUE_MID):
    """
    Tabla 2-col (etiqueta, valor) o 4-col (etiqueta, valor, etiqueta, valor)
    con barra lateral azul de 4 px y bandas alternas.
    """
    from reportlab.platypus import Table, TableStyle, Paragraph
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib import colors

    sty = styles
    # Estilos locales sin justify (los de tablas necesitan alineación a izq.)
    lbl_st = ParagraphStyle(
        "params_lbl", parent=sty["lbl"],
        alignment=TA_LEFT, fontName=_FONT_BODY,
        fontSize=8.4, textColor=colors.HexColor("#666666"),
        leading=11.5,
    )
    val_st = ParagraphStyle(
        "params_val", parent=sty["body"],
        alignment=TA_LEFT, fontName=_FONT_BODY_B,
        fontSize=8.6, textColor=colors.HexColor("#1A1A1A"),
        leading=11.8,
    )

    # Convertir cada celda a Paragraph (sin justify)
    body_data = []
    for row in rows:
        body_data.append([
            Paragraph(str(c), lbl_st) if i % 2 == 0
            else Paragraph(str(c), val_st)
            for i, c in enumerate(row)
        ])

    t = Table(body_data, colWidths=col_widths)
    n = len(body_data)
    ts_cmds = [
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING",   (0, 0), (-1, -1), 7),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 7),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LINEBEFORE",    (0, 0), (0, -1), 3.0, C_BLUE),
        ("ROWBACKGROUNDS",(0, 0), (-1, -1), [C_WHITE, C_LGRAY]),
        ("LINEBELOW",     (0, 0), (-1, -2), 0.25, C_BLUE_MID),
        ("BOX",           (0, 0), (-1, -1), 0.4, C_BLUE_MID),
    ]
    t.setStyle(TableStyle(ts_cmds))
    return t


def _table_with_header(rows: list, col_widths: list, styles: dict,
                       C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
                       header_row: list = None, highlight_last_n: int = 0,
                       align_cols: dict = None, font_size: float = 8.2):
    """
    Tabla con cabecera azul (fondo C_BLUE, texto blanco) y bandas alternas.

    Args:
        rows           : list[list] — filas de datos (sin cabecera)
        col_widths     : list[float] — ancho de cada columna
        header_row     : list[str]   — primera fila (cabecera azul)
        highlight_last_n : int       — pinta las últimas N filas con fondo
                                        azul claro y texto bold (TOTAL, etc.)
        align_cols     : dict[int → 'LEFT'|'CENTER'|'RIGHT']
                          alineación por columna; default CENTER
        font_size      : float       — tamaño de fuente de las celdas

    Cada celda se envuelve en Paragraph con _FONT_BODY → soporta Unicode.
    """
    from reportlab.platypus import Table, TableStyle, Paragraph
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
    from reportlab.lib import colors

    align_cols = align_cols or {}

    def _align_to_const(a: str):
        return {"LEFT": TA_LEFT, "RIGHT": TA_RIGHT}.get(a, TA_CENTER)

    # Estilos por celda — uno por alineación
    cell_styles = {}
    def _cell_style(align: str, bold: bool = False, color: str = "#1A1A1A"):
        key = (align, bold, color)
        if key in cell_styles:
            return cell_styles[key]
        st = ParagraphStyle(
            f"cell_{align}_{bold}_{color}",
            fontName=_FONT_BODY_B if bold else _FONT_BODY,
            fontSize=font_size,
            leading=font_size * 1.3,
            textColor=colors.HexColor(color),
            alignment=_align_to_const(align),
        )
        cell_styles[key] = st
        return st

    def _hdr_style(align: str):
        key = ("hdr", align)
        if key in cell_styles:
            return cell_styles[key]
        st = ParagraphStyle(
            f"hdr_{align}",
            fontName=_FONT_BODY_B,
            fontSize=font_size,
            leading=font_size * 1.25,
            textColor=colors.white,
            alignment=_align_to_const(align),
        )
        cell_styles[key] = st
        return st

    # Construir filas
    data = []
    if header_row is not None:
        data.append([
            Paragraph(str(c), _hdr_style(align_cols.get(i, "CENTER")))
            for i, c in enumerate(header_row)
        ])
    n_data_start = len(data)
    for ri, row in enumerate(rows):
        is_highlight = (highlight_last_n > 0 and
                        ri >= len(rows) - highlight_last_n)
        data.append([
            Paragraph(
                str(c),
                _cell_style(
                    align_cols.get(ci, "CENTER"),
                    bold=is_highlight,
                    color=("#0D47A1" if is_highlight else "#1A1A1A"),
                ),
            )
            for ci, c in enumerate(row)
        ])

    t = Table(data, colWidths=col_widths, repeatRows=1 if header_row else 0)
    n_total = len(data)
    ts_cmds = [
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING",   (0, 0), (-1, -1), 4),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 4),
        ("TOPPADDING",    (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("BOX",           (0, 0), (-1, -1), 0.5, C_BLUE_MID),
        ("INNERGRID",     (0, 0), (-1, -1), 0.3, C_BLUE_MID),
    ]
    if header_row is not None:
        ts_cmds += [
            ("BACKGROUND", (0, 0), (-1, 0), C_BLUE),
            ("TOPPADDING", (0, 0), (-1, 0), 5),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 5),
            ("LINEBELOW", (0, 0), (-1, 0), 0.7, C_BLUE),
        ]
    # Bandas alternas en filas de datos
    if n_total > n_data_start:
        ts_cmds.append((
            "ROWBACKGROUNDS",
            (0, n_data_start), (-1, -1),
            [C_WHITE, C_LGRAY]
        ))
    # Resaltar últimas N filas
    if highlight_last_n > 0:
        first_h = n_total - highlight_last_n
        ts_cmds.append(
            ("BACKGROUND", (0, first_h), (-1, -1), colors.HexColor("#D6E6F5"))
        )
        ts_cmds.append(
            ("LINEABOVE", (0, first_h), (-1, first_h), 1.2, C_BLUE)
        )

    t.setStyle(TableStyle(ts_cmds))
    return t


# ═════════════════════════════════════════════════════════════════════════════
# GRÁFICOS MATPLOTLIB → io.BytesIO
# ═════════════════════════════════════════════════════════════════════════════

def _fig_to_buf(fig) -> io.BytesIO:
    import matplotlib.pyplot as plt
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=140,
                bbox_inches="tight", facecolor="white")
    buf.seek(0)
    plt.close(fig)
    return buf


def _graf_perfil(res: dict, soil_layers: list, col_hex: str = "#1565C0") -> io.BytesIO:
    """§2 — Perfil estratigráfico a escala con zona de influencia y NF."""
    import matplotlib.pyplot as plt
    import numpy as np

    Df        = res["Df"]
    Nf        = res["Nf"]
    z_inf_abs = res["z_inf_abs"]

    SCOL = {"Arena":   "#FBC02D", "Arcilla": "#8D6E63",
            "Limo":    "#A5D6A7", "Grava":   "#90A4AE",
            "Roca":    "#546E7A", "otro":    "#CE93D8"}
    HATCH = {"Arena": "...", "Arcilla": "///", "Limo": "---",
             "Grava": "ooo", "Roca": "xxx"}

    layers = sorted(soil_layers, key=lambda l: l.z_top)
    if not layers:
        total_depth = max(Df + 4.0, z_inf_abs + 0.5)
    else:
        total_depth = max(max(l.z_bot for l in layers), z_inf_abs + 0.5)

    fig, ax = plt.subplots(figsize=(3.8, 5.6), facecolor="white")
    ax.set_facecolor("white")
    ax.set_xlim(0, 1)
    ax.set_ylim(total_depth + 0.2, -0.3)

    for layer in layers:
        st = getattr(layer, "soil_type", "otro")
        fc = SCOL.get(st, "#BDBDBD")
        ht = HATCH.get(st, "")
        ax.barh(layer.z_top, 0.7, height=layer.z_bot - layer.z_top,
                left=0.15, align="edge",
                color=fc, alpha=0.55, edgecolor="#555", linewidth=0.7,
                hatch=ht)
        z_mid = (layer.z_top + layer.z_bot) / 2
        ax.text(0.50, z_mid, getattr(layer, "name", ""), ha="center", va="center",
                fontsize=7, fontfamily="monospace", color="#222")

    # Zona de influencia
    ax.axhspan(Df, z_inf_abs, xmin=0.15, xmax=0.85,
               color=col_hex, alpha=0.10, zorder=3)
    ax.plot([0.15, 0.85], [z_inf_abs, z_inf_abs],
            color=col_hex, lw=1.3, ls=":", zorder=4)
    ax.text(0.87, z_inf_abs, f"z_inf\n{z_inf_abs:.2f} m",
            va="center", fontsize=6.5, color=col_hex)

    # Df
    ax.plot([0.05, 0.85], [Df, Df], color="#C62828", lw=1.4, ls="--", zorder=5)
    ax.text(0.03, Df, f"Df\n{Df:.2f} m",
            ha="right", va="center", fontsize=7,
            fontfamily="monospace", fontweight="bold", color="#C62828")

    # NF
    if Nf < 9000:
        ax.plot([0.15, 0.85], [Nf, Nf],
                color="#1565C0", lw=1.6, ls="-.", zorder=5)
        ax.text(0.87, Nf, f"NF\n{Nf:.2f} m",
                va="center", fontsize=6.5, color="#1565C0")

    # Escala lateral
    for zt in np.arange(0, total_depth + 0.5, 0.5):
        ax.plot([0.10, 0.14], [zt, zt], color="#AAA", lw=0.6)
        ax.text(0.09, zt, f"{zt:.1f}", ha="right", va="center",
                fontsize=5.5, color="#666")

    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_ylabel("Profundidad (m)", fontsize=8, color="#444")
    ax.set_title("Perfil estratigráfico", fontsize=9.5, fontweight="bold",
                 color=col_hex, pad=4)
    for sp in ["top", "right", "bottom", "left"]:
        ax.spines[sp].set_visible(False)
    fig.tight_layout(pad=0.4)
    return _fig_to_buf(fig)


def _graf_dsv_z(res: dict, col_hex: str = "#1565C0") -> io.BytesIO:
    """§4 — Curva Δσᵥ vs profundidad bajo el centro de la zapata."""
    import matplotlib.pyplot as plt
    import numpy as np

    B    = res["B"];   L   = res["L"]
    q0   = res["q0"];  Df  = res["Df"]
    threshold = res.get("threshold", 0.10)
    criterio  = res.get("criterio", "clasico")
    nB_graf   = res.get("nB", 5.0)
    z_inf     = res["z_inf"]
    layers_r  = res["layers"]

    # Generar curva Δσᵥ
    try:
        from backend.calculations.geotecnia import _delta_sigma_boussinesq
        zs = np.linspace(0.01, max(z_inf * 1.15, 0.5), 220)
        dsv_vals = np.array([_delta_sigma_boussinesq(B, L, q0, float(z))
                             for z in zs])
    except Exception:
        zs = np.array([0.01, z_inf])
        dsv_vals = np.array([q0, q0 * threshold])

    fig, ax = plt.subplots(figsize=(4.6, 4.0), facecolor="white")
    ax.set_facecolor("white")

    # Bandas por capa
    BCOL = ["#FFF9C4", "#E1F5FE", "#F3E5F5", "#E8F5E9", "#FBE9E7",
            "#FFF3E0", "#E0F2F1", "#FCE4EC"]
    for i, lr in enumerate(layers_r):
        z_top_rel = lr["z_top_abs"] - Df
        z_bot_rel = lr["z_bot_abs"] - Df
        ax.axhspan(z_top_rel, z_bot_rel,
                   color=BCOL[i % len(BCOL)], alpha=0.55, zorder=1)
        ax.text(q0 * 0.02, (z_top_rel + z_bot_rel) / 2,
                f"C{i+1}: {lr['name'][:14]}", va="center",
                fontsize=6.5, color="#333", style="italic")

    # Curva
    ax.plot(dsv_vals, zs, color=col_hex, lw=1.9, zorder=5,
            label="Δσᵥ (Boussinesq)")

    # Umbral
    if criterio == "clasico":
        q_umbral = threshold * q0
        ax.axvline(q_umbral, color="#E65100", lw=1.0, ls="--",
                   label=f"Umbral {threshold*100:.0f}%·q₀ = {q_umbral:.1f} kPa",
                   zorder=4)

    # Puntos Simpson
    for lr in layers_r:
        for z_abs, ds, mark in [
            (lr["z_top_abs"], lr["ds_top"], "▲"),
            (lr["z_mid_abs"], lr["ds_mid"], "●"),
            (lr["z_bot_abs"], lr["ds_bot"], "▼"),
        ]:
            z_rel = z_abs - Df
            ax.scatter(ds, z_rel, s=20, color=col_hex, zorder=6,
                       edgecolor="white", linewidth=0.5)

    # z_inf
    if criterio == "nB":
        zinf_label = f"z_inf = {nB_graf:.1f}·B = {z_inf:.2f} m"
    else:
        zinf_label = f"z_inf = {z_inf:.2f} m"
    ax.axhline(z_inf, color=col_hex, lw=1.0, ls=":",
               label=zinf_label, zorder=4)

    ax.set_xlabel("Δσᵥ (kPa)", fontsize=8.5)
    ax.set_ylabel("z desde Df (m)", fontsize=8.5)
    ax.invert_yaxis()
    ax.set_title("Distribución de Δσᵥ vs profundidad",
                 fontsize=9.5, fontweight="bold", color=col_hex)
    ax.legend(fontsize=6.8, loc="lower right", framealpha=0.92)
    ax.grid(axis="x", ls="--", alpha=0.3)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(pad=0.5)
    return _fig_to_buf(fig)


def _graf_sigma_capas(res: dict, col_hex: str = "#1565C0") -> io.BytesIO:
    """§5 — Diagrama horizontal de σ′ por capa (NC vs SC vs SC+)."""
    import matplotlib.pyplot as plt
    import numpy as np

    layers_r = res["layers"]
    if not layers_r:
        fig, ax = plt.subplots(figsize=(4.5, 2))
        ax.text(0.5, 0.5, "Sin capas compresibles", ha="center",
                transform=ax.transAxes, fontsize=9)
        ax.axis("off")
        return _fig_to_buf(fig)

    n = len(layers_r)
    y = np.arange(n)
    h = 0.26

    fig, ax = plt.subplots(figsize=(5.4, max(2.4, n * 1.0 + 0.8)),
                           facecolor="white")
    ax.set_facecolor("white")

    sv0_vals  = [lr["sv0"]                 for lr in layers_r]
    sc_vals   = [lr["sigma_c"]             for lr in layers_r]
    svf_vals  = [lr["sv0"] + lr["ds_prom"] for lr in layers_r]
    caso_vals = [lr["caso"]                for lr in layers_r]

    ax.barh(y + h, sc_vals,  height=h, align="center",
            color="#CE93D8", label="σ′c = OCR·σ′ᵥ₀",
            zorder=3, alpha=0.85, edgecolor="#7B1FA2", linewidth=0.4)
    ax.barh(y, sv0_vals, height=h, align="center",
            color="#90CAF9", label="σ′ᵥ₀",
            zorder=3, edgecolor="#1565C0", linewidth=0.4)
    ax.barh(y - h, svf_vals, height=h, align="center",
            color=col_hex, label="σ′ᵥ₀ + Δσ_prom",
            zorder=3, alpha=0.88, edgecolor="#0D47A1", linewidth=0.4)

    # Línea vertical en σc para comparación
    max_v = max(svf_vals) if svf_vals else 1
    for i, (sc, svf, caso) in enumerate(zip(sc_vals, svf_vals, caso_vals)):
        color_caso = ("#2E7D32" if caso == 1 else
                      "#E65100" if caso == 2 else "#C62828")
        ax.plot([sc, sc], [i - h - 0.10, i + h + h + 0.10],
                color=color_caso, lw=1.5, ls="--", zorder=4)
        ax.text(max_v * 1.04, i,
                CASO_SHORT[caso], va="center",
                fontsize=8, fontweight="bold", color=color_caso)

    ax.set_yticks(y)
    ax.set_yticklabels([f"C{i+1}: {lr['name'][:14]}"
                        for i, lr in enumerate(layers_r)], fontsize=7.5)
    ax.invert_yaxis()
    ax.set_xlabel("Esfuerzo efectivo (kPa)", fontsize=8.5)
    ax.set_title("Esfuerzos efectivos σ′ por capa",
                 fontsize=9.5, fontweight="bold", color=col_hex)
    ax.legend(fontsize=7, loc="lower right", framealpha=0.92)
    ax.grid(axis="x", ls="--", alpha=0.3)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(pad=0.5)
    return _fig_to_buf(fig)


def _graf_sc_barras(res: dict, col_hex: str = "#1565C0") -> io.BytesIO:
    """§8 — Barras de Sc por capa con líneas normativas y total."""
    import matplotlib.pyplot as plt
    import numpy as np

    layers_r  = res["layers"]
    Sc_total  = res["Sc_total_mm"]
    if not layers_r:
        fig, ax = plt.subplots(figsize=(4.5, 2))
        ax.text(0.5, 0.5, "Sin capas compresibles", ha="center",
                transform=ax.transAxes, fontsize=9)
        ax.axis("off")
        return _fig_to_buf(fig)

    BCOL_CASO = {1: "#90CAF9", 2: "#FFCC80", 3: "#EF9A9A"}
    EDGE_CASO = {1: "#1565C0", 2: "#E65100", 3: "#C62828"}

    labels    = [f"C{i+1}\n{lr['name'][:10]}"
                 for i, lr in enumerate(layers_r)]
    sc_vals   = [lr["Sc_mm"] for lr in layers_r]
    caso_vals = [lr["caso"]  for lr in layers_r]
    colors_b  = [BCOL_CASO.get(c, "#BDBDBD") for c in caso_vals]
    edges_b   = [EDGE_CASO.get(c, "#555555") for c in caso_vals]

    x = np.arange(len(layers_r))

    fig, ax = plt.subplots(
        figsize=(max(4.4, len(layers_r) * 1.0 + 1.4), 3.9),
        facecolor="white"
    )
    ax.set_facecolor("white")

    bars = ax.bar(x, sc_vals, color=colors_b, edgecolor=edges_b,
                  linewidth=0.9, zorder=3)

    # Etiqueta sobre cada barra
    max_h = max(sc_vals + [Sc_total]) if sc_vals else 1
    for bar, val in zip(bars, sc_vals):
        ax.text(bar.get_x() + bar.get_width() / 2,
                val + max_h * 0.01, f"{val:.3f}", ha="center", va="bottom",
                fontsize=7.2, fontfamily="monospace", fontweight="bold")

    # Líneas normativas y total
    _sc_w = _get_sc_warn()

    # Construir leyenda manual (sin duplicados)
    from matplotlib.patches import Patch
    leg_handles = [
        Patch(facecolor=BCOL_CASO[1], edgecolor=EDGE_CASO[1], label="Caso I — NC"),
        Patch(facecolor=BCOL_CASO[2], edgecolor=EDGE_CASO[2], label="Caso II — SC"),
        Patch(facecolor=BCOL_CASO[3], edgecolor=EDGE_CASO[3], label="Caso III — SC+"),
        plt.Line2D([0], [0], color=col_hex, lw=1.6,
                   label=f"Total = {Sc_total:.2f} mm"),
        plt.Line2D([0], [0], color="#2E7D32", lw=1.1, ls="--",
                   label=f"ok ≤ {SC_OK:.0f} mm"),
        plt.Line2D([0], [0], color="#C62828", lw=1.1, ls=":",
                   label=f"warn ≤ {_sc_w:.0f} mm"),
    ]
    ax.axhline(Sc_total, color=col_hex, lw=1.6, ls="-", zorder=5)
    ax.axhline(SC_OK,   color="#2E7D32", lw=1.1, ls="--", zorder=4)
    ax.axhline(_sc_w,   color="#C62828", lw=1.1, ls=":",  zorder=4)

    ax.legend(handles=leg_handles, fontsize=7, loc="upper right", ncol=2,
              framealpha=0.92)

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=7.2)
    ax.set_ylabel("Sc (mm)", fontsize=8.5)
    ax.set_title("Asentamiento por consolidación — contribución por capa",
                 fontsize=9.5, fontweight="bold", color=col_hex)
    ax.grid(axis="y", ls="--", alpha=0.3)
    ax.spines[["top", "right"]].set_visible(False)
    # margen superior para etiquetas + leyenda
    ax.set_ylim(0, max_h * 1.45 + 0.5)
    fig.tight_layout(pad=0.5)
    return _fig_to_buf(fig)


# ═════════════════════════════════════════════════════════════════════════════
# HEADER / FOOTER  (modo individual)
# ═════════════════════════════════════════════════════════════════════════════

def _draw_header_footer(canv, PH, MT, PW, ML, MR, MB,
                        col, now, footing_id, subtitle,
                        proj, user, logo, page_idx, total_pages=None):
    """
    Dibuja franja superior (azul) + info debajo + pie de página.
    page_idx : entero 1-based.
    """
    from reportlab.lib.units import cm
    from reportlab.lib import colors
    from reportlab.lib.utils import ImageReader

    C_BLUE     = col["C_BLUE"]
    C_BLUE_MID = col["C_BLUE_MID"]
    C_GRAY     = col["C_GRAY"]
    C_WHITE    = col["C_WHITE"]

    canv.saveState()

    # ── Franja superior ─────────────────────────────────────────────────────
    hdr_h = 1.05 * cm
    hdr_y = PH - MT
    canv.setFillColor(C_BLUE)
    canv.rect(ML, hdr_y, PW - ML - MR, hdr_h, fill=1, stroke=0)

    # Logo
    logo_w_drawn = 0
    if logo:
        try:
            img = ImageReader(logo)
            logo_h = hdr_h * 0.82
            logo_w = logo_h * 2.0
            canv.drawImage(img, ML + 4, hdr_y + (hdr_h - logo_h) / 2,
                           width=logo_w, height=logo_h,
                           preserveAspectRatio=True, mask="auto")
            logo_w_drawn = logo_w + 6
        except Exception:
            pass

    # Título (en la franja, izquierda)
    canv.setFillColor(C_WHITE)
    canv.setFont(_FONT_BODY_B, 10)
    tx = ML + max(logo_w_drawn, 0.3 * cm) + 4
    ty = hdr_y + hdr_h / 2 - 3.5
    title_txt = (f"{proj}  —  " if proj else "") + "CimentApp"
    # Truncar si excede mitad de la franja
    from reportlab.pdfbase import pdfmetrics
    max_title_w = (PW - ML - MR) * 0.55
    while pdfmetrics.stringWidth(title_txt, _FONT_BODY_B, 10) > max_title_w \
            and len(title_txt) > 6:
        title_txt = title_txt[:-1]
    canv.drawString(tx, ty, title_txt)

    # Zapata ID (en la franja, derecha) — solo el ID
    canv.setFont(_FONT_BODY, 8.5)
    fp_lbl = footing_id if footing_id else "—"
    canv.drawRightString(PW - MR - 0.2 * cm, ty,
                         f"Zapata  {fp_lbl}")

    # Línea inferior debajo de la franja: subtítulo (izq) + proyectista + fecha (der)
    canv.setFillColor(C_GRAY)
    canv.setFont(_FONT_BODY, 7.5)
    info_y = hdr_y - 0.4 * cm
    # Subtítulo a la izquierda
    canv.drawString(ML, info_y, subtitle or "")
    # Proyectista + fecha a la derecha
    right_parts = []
    if user:
        right_parts.append(f"Proyectista: {user}")
    right_parts.append(now)
    canv.drawRightString(PW - MR, info_y, "    ·    ".join(right_parts))

    # ── Pie ──────────────────────────────────────────────────────────────────
    canv.setStrokeColor(C_BLUE_MID)
    canv.setLineWidth(0.4)
    canv.line(ML, MB, PW - MR, MB)
    canv.setFillColor(C_GRAY)
    canv.setFont(_FONT_BODY, 7.2)
    canv.drawString(ML, MB - 0.35 * cm,
                    "CimentApp — Memoria de Consolidación Primaria — Das (2015) Cap. 5")
    if total_pages:
        page_lbl = f"Página {page_idx} de {total_pages}"
    else:
        page_lbl = f"Página {page_idx}"
    canv.drawRightString(PW - MR, MB - 0.35 * cm, page_lbl)
    canv.restoreState()


# ═════════════════════════════════════════════════════════════════════════════
# CANVAS DIFERIDO  (modo "all" — header dinámico por zapata)
# ═════════════════════════════════════════════════════════════════════════════

def _SetFootingMarker(footing_id: str):
    """
    Devuelve un Flowable invisible que, al renderizarse, anota en el canvas
    el footing_id activo. El _DeferredHeaderCanvas lo lee al guardar las
    páginas para construir el mapeo página→zapata.

    Se implementa como factory porque la subclase de Flowable necesita
    importarse perezosamente (el módulo se importa antes que reportlab si el
    usuario sólo lo escanea).
    """
    from reportlab.platypus.flowables import Flowable

    class _Marker(Flowable):
        def __init__(self, fid):
            super().__init__()
            self.footing_id = fid
            self.width  = 0
            self.height = 0

        def wrap(self, availWidth, availHeight):
            return (0, 0)

        def draw(self):
            # Pinta nada, pero sí escribe en el canvas activo
            try:
                self.canv._cur_footing_id = self.footing_id
            except Exception:
                pass

    return _Marker(footing_id)


def _make_deferred_canvas(PH, MT, PW, ML, MR, MB,
                          col, now, subtitle,
                          proj, user, logo, footing_per_page_ref):
    """
    Devuelve una subclase de Canvas que:
      • Difiere el dibujo del header/footer hasta save() (segunda pasada)
      • Mapea cada página al footing_id activo (o "Índice" en la portada)
      • Permite numerar "Página X de N" con N ya conocido
    """
    from reportlab.pdfgen.canvas import Canvas

    class _DeferredHeaderCanvas(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []
            self._cur_footing_id = "Índice"

        def showPage(self):
            # Guarda el estado de esta página sin dibujarla todavía
            self._saved_page_states.append(dict(self.__dict__))
            # Anota qué zapata estaba activa
            footing_per_page_ref.append(self._cur_footing_id)
            self._startPage()

        def save(self):
            total = len(self._saved_page_states)
            for idx, state in enumerate(self._saved_page_states):
                self.__dict__.update(state)
                page_num = idx + 1
                fid = (footing_per_page_ref[idx]
                       if idx < len(footing_per_page_ref) else "—")
                _draw_header_footer(
                    self, PH, MT, PW, ML, MR, MB,
                    col, now, fid, subtitle,
                    proj, user, logo, page_num, total_pages=total
                )
                Canvas.showPage(self)
            Canvas.save(self)

    return _DeferredHeaderCanvas


# ═════════════════════════════════════════════════════════════════════════════
# CONSTRUCCIÓN DEL STORY (UNA ZAPATA)
# ═════════════════════════════════════════════════════════════════════════════

def _criterio_label(res: dict) -> str:
    """Etiqueta corta del criterio de zona de afectación."""
    criterio  = res.get("criterio", "clasico")
    threshold = res.get("threshold", 0.10)
    nB_val    = res.get("nB", 5.0)
    if criterio == "nB":
        return f"n·B  (n={nB_val:.1f})"
    if criterio == "geoestatico":
        return f"Geoest. ({threshold*100:.0f}%·σ′ᵥ(z))"
    return f"Clásico ({threshold*100:.0f}%·q₀)"


def _padre_name(name: str) -> str:
    """Extrae el nombre del estrato padre quitando el sufijo (k/n)."""
    return re.sub(r'\s*\(\d+/\d+\)$', '', str(name))


def _padre_key(lr: dict) -> tuple:
    return (round(lr["z_top"], 6), round(lr["z_bot"], 6))


def _build_story_for_footing(footing, res: dict, soil_layers: list, CW: float,
                             styles: dict, flowables: tuple, col: dict) -> list:
    """
    Devuelve la lista de Flowables (story) para UNA zapata.
    No incluye PageBreak al final (lo gestiona el caller).
    """
    from reportlab.platypus import (Paragraph, Spacer, KeepTogether,
                                    Image as RLImage, PageBreak)
    from reportlab.lib.units import cm

    HLine, FormulaBox, ResultBox, ExecBox = flowables

    # Colores
    C_BLUE     = col["C_BLUE"]
    C_BLUE_MID = col["C_BLUE_MID"]
    C_LGRAY    = col["C_LGRAY"]
    C_WHITE    = col["C_WHITE"]
    col_hex    = _hex_from_color(C_BLUE)

    sty = styles
    story = []

    # Datos clave
    Sc_total  = res["Sc_total_mm"]
    state     = _sc_state(Sc_total)
    layers_r  = res["layers"]
    B  = res["B"];  L  = res["L"];  Df = res["Df"]
    q0 = res["q0"]; Nf = res["Nf"]
    z_inf     = res["z_inf"]
    z_inf_abs = res["z_inf_abs"]
    threshold = res.get("threshold", 0.10)
    criterio  = res.get("criterio", "clasico")
    crit_lbl  = _criterio_label(res)

    def P(txt, s="body"):
        safe = (str(txt)
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;"))
        return Paragraph(safe, sty[s])

    def sec(title):
        story.append(Spacer(1, 4))
        story.append(P(title, "sec"))
        story.append(HLine(CW, thickness=0.9, color=C_BLUE, space=3))

    def sub(title):
        story.append(P(title, "sub"))
        story.append(HLine(CW, thickness=0.3, color=C_BLUE_MID, space=2))

    # ─────────────────────────────────────────────────────────────────────────
    # §0  RESUMEN EJECUTIVO
    # ─────────────────────────────────────────────────────────────────────────
    story.append(ExecBox(
        footing_id=footing.node_id, Sc=Sc_total, state=state,
        B=B, L=L, Df=Df, q0=q0,
        n_layers=len(layers_r),
        criterio_lbl=crit_lbl,
        width=CW,
        max_H=res.get("max_H", 3.0)))
    story.append(Spacer(1, 6))
    story.append(P(
        "Método: consolidación primaria de Terzaghi (1925) con clasificación "
        "NC / SC / SC+ — incremento de esfuerzo Δσᵥ por solución analítica de "
        "Boussinesq/Fadum bajo el centro de la zapata, integrado por la regla "
        f"de Simpson (3 puntos por sub-estrato). Estratos > {res.get('max_H', 3.0):.2f} m "
        f"se subdividen automáticamente en sub-estratos iguales ≤ {res.get('max_H', 3.0):.2f} m.",
        "note"))

    # ─────────────────────────────────────────────────────────────────────────
    # §1  DATOS DE ENTRADA
    # ─────────────────────────────────────────────────────────────────────────
    sec("1. DATOS DE ENTRADA")

    nf_txt = "Sin nivel freático" if Nf >= 9000 else f"{Nf:.2f} m"
    rows_in = [
        ["Nodo / Zapata",   footing.node_id,
         "Carga columna  P", f"{footing.Pu:.2f} kN"],
        ["Ancho B",         f"{B:.3f} m",
         "Largo L",         f"{L:.3f} m"],
        ["Profundidad Df",  f"{Df:.3f} m",
         "Nivel freático",  nf_txt],
        ["Presión neta q₀", f"{q0:.3f} kPa",
         "Criterio z_inf",  crit_lbl],
        ["z_inf (desde Df)",f"{z_inf:.3f} m",
         "z_inf absoluta",  f"{z_inf_abs:.3f} m"],
        ["Sub-estratos calculados", f"{len(layers_r)}  (subdiv. \u2264 {res.get('max_H', 3.0):.2f} m)",
         "Sc total",        f"{Sc_total:.3f} mm"],
    ]
    cw_in = [CW * f for f in [0.22, 0.28, 0.22, 0.28]]
    story.append(_params_table(rows_in, sty, cw_in,
                               C_WHITE, C_LGRAY, C_BLUE, C_BLUE_MID))
    story.append(Spacer(1, 8))

    # ─────────────────────────────────────────────────────────────────────────
    # §2  PERFIL ESTRATIGRÁFICO
    # ─────────────────────────────────────────────────────────────────────────
    sec("2. PERFIL ESTRATIGRÁFICO")
    story.append(P(
        "Distribución vertical de los estratos a escala con cota de desplante "
        "(Df), nivel freático (NF) y zona de influencia sombreada hasta z_inf.",
        "note"))

    buf_perfil = _graf_perfil(res, soil_layers, col_hex)
    img_p = RLImage(buf_perfil, width=CW * 0.42, height=CW * 0.60)
    img_p.hAlign = "CENTER"
    story.append(img_p)
    story.append(P("Fig. 1 — Perfil estratigráfico con zona de influencia sombreada.",
                   "caption"))
    story.append(Spacer(1, 4))

    # ─────────────────────────────────────────────────────────────────────────
    # §3  FORMULACIÓN GENERAL — NC / SC / SC+
    # ─────────────────────────────────────────────────────────────────────────
    sec("3. FORMULACIÓN GENERAL")

    sub("3.1  Incremento de esfuerzo vertical Δσᵥ")
    story.append(P(
        "Solución analítica exacta de Boussinesq/Fadum bajo el centro de la "
        "zapata, obtenida por superposición de cuatro rectángulos con esquina "
        "en el punto receptor. Para cada sub-estrato se evalúan tres puntos "
        "(▲ tope, ● medio, ▼ fondo) y se promedia con la regla de Simpson:",
        "body"))
    story.append(FormulaBox(
        ["Δσ_prom  =  (Δσ_top  +  4·Δσ_mid  +  Δσ_bot) / 6"],
        CW, font_size=9))
    story.append(Spacer(1, 4))

    sub("3.2  Esfuerzo de preconsolidación")
    story.append(P(
        "El esfuerzo de preconsolidación σ′c determina el caso de "
        "consolidación de cada sub-estrato:",
        "body"))
    story.append(FormulaBox(
        ["σ′c  =  OCR · σ′ᵥ₀"],
        CW, font_size=9))
    story.append(Spacer(1, 4))

    sub("3.3  Asentamiento por consolidación — Terzaghi (1925)")
    story.append(P(
        "Para cada sub-estrato compresible se evalúa uno de tres casos según "
        "la posición del esfuerzo final σ′ᵥ₀ + Δσ respecto a σ′c:",
        "body"))
    story.append(Spacer(1, 2))

    # Caso I — NC
    story.append(P("Caso I — NC  (σ′ᵥ₀ + Δσ > σ′c  ∧  σ′ᵥ₀ ≥ σ′c)", "subsub"))
    story.append(FormulaBox(
        ["Sc =  H / (1 + e₀)  ·  Cc  ·  log₁₀ [ (σ′ᵥ₀ + Δσ) / σ′ᵥ₀ ]"],
        CW, font_size=9))
    story.append(Spacer(1, 3))

    # Caso II — SC
    story.append(P("Caso II — SC  (σ′ᵥ₀ + Δσ ≤ σ′c)", "subsub"))
    story.append(FormulaBox(
        ["Sc =  H / (1 + e₀)  ·  Cs  ·  log₁₀ [ (σ′ᵥ₀ + Δσ) / σ′ᵥ₀ ]"],
        CW, font_size=9))
    story.append(Spacer(1, 3))

    # Caso III — SC+
    story.append(P("Caso III — SC+  (σ′ᵥ₀ < σ′c < σ′ᵥ₀ + Δσ)", "subsub"))
    story.append(FormulaBox(
        ["Sc =  H / (1 + e₀)  ·  { Cs · log₁₀(σ′c / σ′ᵥ₀)",
         "                       +  Cc · log₁₀[ (σ′ᵥ₀ + Δσ) / σ′c ] }"],
        CW, font_size=9))
    story.append(Spacer(1, 4))

    story.append(P(
        "Donde H es el espesor del sub-estrato (no del estrato padre completo); "
        "e₀ es la relación de vacíos inicial; Cc el índice de compresión y Cs "
        "el índice de recompresión. El asentamiento total es Sc = Σ Sc_i sobre "
        "todos los sub-estratos compresibles dentro de la zona de influencia.",
        "note"))

    # ─────────────────────────────────────────────────────────────────────────
    # §4  DISTRIBUCIÓN DE Δσᵥ vs PROFUNDIDAD
    # ─────────────────────────────────────────────────────────────────────────
    sec("4. DISTRIBUCIÓN DE Δσᵥ vs PROFUNDIDAD")
    story.append(P(
        f"Curva Δσᵥ(z) bajo el centro de la zapata — solución de Boussinesq/Fadum. "
        f"Los marcadores ▲ ● ▼ representan los tres puntos de Simpson por capa. "
        + ("Línea discontinua = umbral de "
           f"{threshold*100:.0f}%·q₀."
           if criterio == "clasico" else ""),
        "note"))

    buf_dsv = _graf_dsv_z(res, col_hex)
    img_dsv = RLImage(buf_dsv, width=CW * 0.72, height=CW * 0.55)
    img_dsv.hAlign = "CENTER"
    story.append(KeepTogether([
        img_dsv,
        P("Fig. 2 — Distribución vertical de Δσᵥ con puntos de Simpson por capa.",
          "caption"),
    ]))
    story.append(Spacer(1, 4))

    # ─────────────────────────────────────────────────────────────────────────
    # §5  ESTADO DE ESFUERZOS EFECTIVOS σ′ POR CAPA
    # ─────────────────────────────────────────────────────────────────────────
    sec("5. ESTADO DE ESFUERZOS EFECTIVOS σ′ POR CAPA")
    story.append(P(
        "Comparación visual de σ′ᵥ₀ (inicial), σ′c (preconsolidación) y "
        "σ′ᵥ₀ + Δσ_prom (final) por capa. La línea discontinua indica σ′c: si "
        "σ′ᵥ₀ + Δσ supera σ′c, la capa es NC (Caso I) o cruza σ′c durante la "
        "carga (Caso III); si permanece por debajo, es SC (Caso II).",
        "note"))

    buf_sig = _graf_sigma_capas(res, col_hex)
    n_lyr = max(1, len(layers_r))
    img_sig = RLImage(
        buf_sig,
        width=CW * 0.78,
        height=CW * min(0.50, max(0.22, n_lyr * 0.10 + 0.10)),
    )
    img_sig.hAlign = "CENTER"
    story.append(KeepTogether([
        img_sig,
        P("Fig. 3 — Esfuerzos efectivos por capa con clasificación NC / SC / SC+.",
          "caption"),
    ]))
    story.append(Spacer(1, 4))

    # ─────────────────────────────────────────────────────────────────────────
    # §6  TABLA RESUMEN — SUB-ESTRATOS COMPRESIBLES (compacta)
    # ─────────────────────────────────────────────────────────────────────────
    sec("6. TABLA RESUMEN — SUB-ESTRATOS COMPRESIBLES")
    if not layers_r:
        story.append(P("Sin capas compresibles con Cc > 0 bajo Df. "
                       "El asentamiento por consolidación es despreciable.",
                       "note"))
    else:
        story.append(P(
            f"Subdivisión automática: máx. {res.get('max_H', 3.0):.2f} m por sub-estrato. "
            f"Total: {len(layers_r)} sub-estrato(s). "
            "El detalle completo de cada cálculo se presenta en §7.",
            "note"))

        # Cabecera (9 columnas — manejable en A4)
        hdr = ["#", "Sub-estrato", "z_top\n(m)", "z_bot\n(m)", "H\n(m)",
               "σ′ᵥ₀\n(kPa)", "σ′c\n(kPa)", "Δσ_prom\n(kPa)",
               "Caso", "Sc\n(mm)"]

        rows = []
        for i, lr in enumerate(layers_r):
            rows.append([
                str(i + 1),
                str(lr['name'])[:22],
                f"{lr['z_top_abs']:.2f}", f"{lr['z_bot_abs']:.2f}",
                f"{lr['H_layer']:.3f}",
                f"{lr['sv0']:.2f}", f"{lr['sigma_c']:.2f}",
                f"{lr['ds_prom']:.3f}",
                CASO_SHORT[lr['caso']],
                f"{lr['Sc_mm']:.4f}",
            ])
        # Fila TOTAL
        rows.append([
            "", "Σ TOTAL", "", "", "", "", "", "", "",
            f"{Sc_total:.4f}",
        ])

        cw_r = [CW * f for f in
                [0.04, 0.20, 0.07, 0.07, 0.07,
                 0.09, 0.09, 0.10, 0.07, 0.10]]
        # Re-escalar a CW exacto
        s = sum(cw_r); cw_r = [w * CW / s for w in cw_r]

        align = {0: "CENTER", 1: "LEFT",
                 2: "RIGHT", 3: "RIGHT", 4: "RIGHT",
                 5: "RIGHT", 6: "RIGHT", 7: "RIGHT",
                 8: "CENTER", 9: "RIGHT"}

        story.append(_table_with_header(
            rows, cw_r, sty,
            C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
            header_row=[hdr[0], hdr[1], hdr[2], hdr[3], hdr[4],
                        hdr[5], hdr[6], hdr[7], hdr[8], hdr[9]],
            highlight_last_n=1,
            align_cols=align,
            font_size=7.6,
        ))
    story.append(Spacer(1, 8))

    # ─────────────────────────────────────────────────────────────────────────
    # §7  DESARROLLO POR SUB-ESTRATO
    # ─────────────────────────────────────────────────────────────────────────
    sec("7. DESARROLLO POR SUB-ESTRATO")

    if not layers_r:
        story.append(P("Sin capas compresibles — sección omitida.", "note"))
    else:
        story.append(P(
            f"Cada estrato compresible con espesor mayor a {res.get('max_H', 3.0):.2f} m "
            f"se subdivide automáticamente en sub-estratos iguales ≤ {res.get('max_H', 3.0):.2f} m. "
            "El cálculo se desarrolla por separado en cada sub-estrato para representar "
            "fielmente la variación de σ′ᵥ₀ y Δσ con la profundidad.",
            "note"))

        # Agrupar sub-estratos por estrato padre
        seen_pk = []
        groups = {}
        for lr in layers_r:
            pk = _padre_key(lr)
            if pk not in groups:
                groups[pk] = []
                seen_pk.append(pk)
            groups[pk].append(lr)

        grupo_num = 0
        sub_global = 0

        for pk in seen_pk:
            grupo_num += 1
            subs_g  = groups[pk]
            n_sub   = len(subs_g)
            primer  = subs_g[0]
            np_str  = _padre_name(primer["name"])
            H_total = sum(s["H_layer"] for s in subs_g)

            # ── Cabecera del estrato padre ──────────────────────────────────
            sub(f"7.{grupo_num}  Estrato {grupo_num}: {np_str}  "
                f"({primer['soil_type']})")

            # Tabla de parámetros del estrato padre
            rows_p = [
                ["z_top original", f"{primer['z_top']:.3f} m",
                 "z_bot original", f"{primer['z_bot']:.3f} m"],
                ["H total efectivo", f"{H_total:.4f} m",
                 "Sub-estratos",     str(n_sub)],
                ["Cc",  f"{primer['Cc']:.4f}",
                 "Cs",  f"{primer['Cs']:.4f}"],
                ["e₀",  f"{primer['e0']:.3f}",
                 "OCR", f"{primer['OCR']:.2f}"],
            ]
            cw_p = [CW * f for f in [0.22, 0.28, 0.22, 0.28]]
            story.append(_params_table(rows_p, sty, cw_p,
                                       C_WHITE, C_LGRAY, C_BLUE, C_BLUE_MID))
            story.append(Spacer(1, 4))

            if n_sub > 1:
                _MAX_SUB = res.get("max_H", 3.0)
                H_std = min(_MAX_SUB, H_total)
                H_rem = H_total - H_std * (n_sub - 1)
                if abs(H_rem - H_std) < 1e-6:
                    desc = f"{n_sub} sub-estratos de {H_std:.4f} m cada uno"
                else:
                    desc = (f"{n_sub - 1} sub-estrato(s) de {H_std:.4f} m + "
                            f"remanente de {H_rem:.4f} m")
                story.append(P(
                    f"H = {H_total:.4f} m > {_MAX_SUB:.2f} m → subdivisión: {desc}.",
                    "note"))
            else:
                story.append(P(
                    f"H = {H_total:.4f} m ≤ {res.get('max_H', 3.0):.2f} m → sin subdivisión.",
                    "note"))
            story.append(Spacer(1, 2))

            # ── Límite de detalle por capa (S50) ─────────────────────────
            # Ver misma nota en dialogo_memoria.py — con max_H<=0.05 un
            # estrato puede generar decenas/cientos de sub-estratos; se
            # muestran en detalle solo los primeros 10, el resto como
            # resumen (Sc_acum ya viene calculado por geotecnia.py, no
            # depende de recorrer todos los sub-estratos aquí).
            _resumir_pdf = res.get("max_H", 3.0) <= 0.05 + 1e-6 and n_sub > 10
            _LIM_PDF = 10

            # ── Desarrollo individual por sub-estrato ───────────────────────
            for k, lr in enumerate(subs_g):
                if _resumir_pdf and k >= _LIM_PDF:
                    sub_global += 1
                    continue
                sub_global += 1
                sv0     = lr["sv0"]
                sig_c   = lr["sigma_c"]
                ds_prom = lr["ds_prom"]
                ds_top  = lr["ds_top"]
                ds_mid  = lr["ds_mid"]
                ds_bot  = lr["ds_bot"]
                caso    = lr["caso"]
                Hk      = lr["H_layer"]
                e0      = lr["e0"]
                Cc      = lr["Cc"]
                Cs      = lr["Cs"]

                titulo = (f"Sub-estrato {k+1}/{n_sub}: {lr['name']}"
                          if n_sub > 1
                          else f"Cálculo: {lr['name']}")
                story.append(P(
                    f"{titulo}  —  {CASO_LABEL[caso]}",
                    "subsub"))

                # Bloque que se mantiene junto: parámetros + Simpson +
                # clasificación + fórmula + ResultBox
                block = []

                # 7.x.a  Parámetros del sub-estrato
                rows_sub = [
                    ["z_top efectivo", f"{lr['z_top_abs']:.4f} m",
                     "z_bot efectivo", f"{lr['z_bot_abs']:.4f} m"],
                    ["H sub-estrato",  f"{Hk:.4f} m",
                     "1 + e₀",         f"{1 + e0:.4f}"],
                    ["σ′ᵥ₀",           f"{sv0:.3f} kPa",
                     "σ′c (= OCR·σ′ᵥ₀)",f"{sig_c:.3f} kPa"],
                    ["Δσ_prom",        f"{ds_prom:.4f} kPa",
                     "σ′ᵥ₀ + Δσ_prom", f"{sv0 + ds_prom:.3f} kPa"],
                ]
                cw_sp = [CW * f for f in [0.22, 0.28, 0.22, 0.28]]
                block.append(_params_table(rows_sub, sty, cw_sp,
                                           C_WHITE, C_LGRAY, C_BLUE, C_BLUE_MID))
                block.append(Spacer(1, 3))

                # 7.x.b  Tabla de puntos Simpson
                z_top_rel = lr['z_top_abs'] - Df
                z_mid_rel = lr['z_mid_abs'] - Df
                z_bot_rel = lr['z_bot_abs'] - Df
                Ic_top = lr.get('Ic_top', None)
                Ic_mid = lr.get('Ic_mid', None)
                Ic_bot = lr.get('Ic_bot', None)
                fmt_Ic = lambda v: f"{v:.6f}" if isinstance(v, (int, float)) else "—"

                hdr_simp = ["Punto Simpson", "z_abs (m)", "z desde Df (m)",
                            "Ic", "Δσᵥ (kPa)"]
                rows_simp = [
                    ["▲  z_top", f"{lr['z_top_abs']:.4f}", f"{z_top_rel:.4f}",
                     fmt_Ic(Ic_top), f"{ds_top:.4f}"],
                    ["●  z_mid", f"{lr['z_mid_abs']:.4f}", f"{z_mid_rel:.4f}",
                     fmt_Ic(Ic_mid), f"{ds_mid:.4f}"],
                    ["▼  z_bot", f"{lr['z_bot_abs']:.4f}", f"{z_bot_rel:.4f}",
                     fmt_Ic(Ic_bot), f"{ds_bot:.4f}"],
                    ["Δσ_prom = (▲ + 4·● + ▼) / 6", "", "", "",
                     f"{ds_prom:.4f}"],
                ]
                cw_simp = [CW * f for f in [0.30, 0.16, 0.18, 0.18, 0.18]]
                block.append(_table_with_header(
                    rows_simp, cw_simp, sty,
                    C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
                    header_row=hdr_simp,
                    highlight_last_n=1,
                    align_cols={0: "LEFT", 1: "RIGHT", 2: "RIGHT",
                                3: "RIGHT", 4: "RIGHT"},
                    font_size=7.8,
                ))
                block.append(Spacer(1, 4))

                # 7.x.c  Clasificación + cálculo del caso
                clf = (f"σ′ᵥ₀ + Δσ = {sv0:.3f} + {ds_prom:.3f} = "
                       f"{sv0+ds_prom:.3f} kPa    |    σ′c = {sig_c:.3f} kPa "
                       f"   →   {CASO_LABEL[caso]}")

                if caso == 1:
                    arg = (sv0 + ds_prom) / max(sv0, 1e-9)
                    log_arg = math.log10(max(arg, 1e-9))
                    fac = Hk / (1 + e0)
                    formula_lines = [
                        f"Sc  =  H / (1+e₀)  ·  Cc  ·  log₁₀[ (σ′ᵥ₀ + Δσ) / σ′ᵥ₀ ]",
                        f"     =  {Hk:.4f} / {1+e0:.4f}  ·  {Cc:.4f}  ·  log₁₀({arg:.5f})",
                        f"     =  {fac:.6f}  ·  {Cc:.4f}  ·  {log_arg:.6f}",
                        f"     =  {lr['Sc_mm']/1000:.6f} m  =  {lr['Sc_mm']:.4f} mm",
                    ]
                elif caso == 2:
                    arg = (sv0 + ds_prom) / max(sv0, 1e-9)
                    log_arg = math.log10(max(arg, 1e-9))
                    fac = Hk / (1 + e0)
                    formula_lines = [
                        f"Sc  =  H / (1+e₀)  ·  Cs  ·  log₁₀[ (σ′ᵥ₀ + Δσ) / σ′ᵥ₀ ]",
                        f"     =  {Hk:.4f} / {1+e0:.4f}  ·  {Cs:.4f}  ·  log₁₀({arg:.5f})",
                        f"     =  {fac:.6f}  ·  {Cs:.4f}  ·  {log_arg:.6f}",
                        f"     =  {lr['Sc_mm']/1000:.6f} m  =  {lr['Sc_mm']:.4f} mm",
                    ]
                else:  # caso 3 — SC+
                    arg_r = sig_c / max(sv0, 1e-9)
                    arg_c = (sv0 + ds_prom) / max(sig_c, 1e-9)
                    log_r = math.log10(max(arg_r, 1e-9))
                    log_c = math.log10(max(arg_c, 1e-9))
                    tr = Cs * log_r
                    tc = Cc * log_c
                    fac = Hk / (1 + e0)
                    formula_lines = [
                        f"Sc  =  H / (1+e₀)  ·  {{ Cs · log₁₀(σ′c/σ′ᵥ₀)  +  Cc · log₁₀[(σ′ᵥ₀+Δσ)/σ′c] }}",
                        f"     =  {Hk:.4f} / {1+e0:.4f}  ·  {{ {Cs:.4f}·log₁₀({arg_r:.5f})  +  {Cc:.4f}·log₁₀({arg_c:.5f}) }}",
                        f"     =  {fac:.6f}  ·  {{ {tr:.6f}  +  {tc:.6f} }}",
                        f"     =  {fac:.6f}  ·  {tr+tc:.6f}",
                        f"     =  {lr['Sc_mm']/1000:.6f} m  =  {lr['Sc_mm']:.4f} mm",
                    ]

                # Clasificación
                block.append(P(clf, "mono"))
                block.append(Spacer(1, 2))
                # Fórmula desarrollada
                block.append(FormulaBox(
                    formula_lines, CW, font_size=8.4, lbl_first=True))
                block.append(Spacer(1, 4))

                # ResultBox del sub-estrato
                rb_state = _sc_state(lr["Sc_acum_mm"])
                block.append(ResultBox(
                    [f"Sc sub-estrato {sub_global}  ({lr['name']})  =  "
                     f"{lr['Sc_mm']:.4f} mm",
                     f"Sc acumulado  =  {lr['Sc_acum_mm']:.4f} mm"],
                    CW * 0.72, state=rb_state))
                block.append(Spacer(1, 6))

                story.append(KeepTogether(block))

            # ── Resumen de sub-estratos omitidos del detalle (S50) ───────
            if _resumir_pdf:
                _n_om = n_sub - _LIM_PDF
                _Sc_om = sum(s["Sc_mm"] for s in subs_g[_LIM_PDF:])
                _Sc_acum_final = subs_g[-1]["Sc_acum_mm"]
                story.append(P(
                    f"+ {_n_om} sub-estratos adicionales "
                    f"({subs_g[_LIM_PDF]['name']} … {subs_g[-1]['name']}), "
                    f"mismo procedimiento — detalle omitido por brevedad. "
                    f"Aporte conjunto: {_Sc_om:.4f} mm.",
                    "note"))
                story.append(ResultBox(
                    [f"Sc acumulado tras estrato {grupo_num}  =  "
                     f"{_Sc_acum_final:.4f} mm"],
                    CW * 0.72, state=_sc_state(_Sc_acum_final)))
                story.append(Spacer(1, 6))

    story.append(Spacer(1, 4))

    # ─────────────────────────────────────────────────────────────────────────
    # §8  ASENTAMIENTO POR CAPA — GRÁFICO DE BARRAS
    # ─────────────────────────────────────────────────────────────────────────
    sec("8. ASENTAMIENTO POR CAPA")
    story.append(P(
        "Contribución de cada sub-estrato compresible al asentamiento total. "
        f"Líneas de referencia normativa: ok ≤ {SC_OK:.0f} mm (NSR-10) "
        f"y warn ≤ {_get_sc_warn():.0f} mm.",
        "note"))

    if layers_r:
        buf_bar = _graf_sc_barras(res, col_hex)
        n_lyr = len(layers_r)
        img_bar = RLImage(
            buf_bar,
            width=CW * min(0.92, max(0.62, n_lyr * 0.13 + 0.30)),
            height=CW * 0.50,
        )
        img_bar.hAlign = "CENTER"
        story.append(KeepTogether([
            img_bar,
            P("Fig. 4 — Contribución por capa al asentamiento por consolidación.",
              "caption"),
        ]))
        story.append(Spacer(1, 6))

    # Resultado final
    story.append(ResultBox([
        f"Zapata {footing.node_id}  —  Consolidación primaria",
        f"Sc TOTAL  =  {Sc_total:.3f} mm",
        f"Estado: {('CUMPLE' if state == 'ok' else ('ADVERTENCIA' if state == 'warn' else 'NO CUMPLE'))}    "
        f"(ok ≤ {SC_OK:.0f} mm  |  warn ≤ {_get_sc_warn():.0f} mm  |  fail > {_get_sc_warn():.0f} mm)",
    ], CW, state=state))
    story.append(Spacer(1, 8))

    # ─────────────────────────────────────────────────────────────────────────
    # §9  VERIFICACIÓN NORMATIVA
    # ─────────────────────────────────────────────────────────────────────────
    sec("9. VERIFICACIÓN NORMATIVA")

    sc_w = _get_sc_warn()
    verdict_ok   = "CUMPLE" if Sc_total <= SC_OK else "NO CUMPLE"
    verdict_warn = "CUMPLE" if Sc_total <= sc_w  else "NO CUMPLE"

    rows_v = [
        ["NSR-10  —  asentamiento tolerable típico",
         f"{SC_OK:.0f}", f"{Sc_total:.3f}", verdict_ok],
        [f"Límite configurable (warn)",
         f"{sc_w:.0f}",  f"{Sc_total:.3f}", verdict_warn],
    ]
    cw_v = [CW * f for f in [0.46, 0.16, 0.20, 0.18]]
    story.append(_table_with_header(
        rows_v, cw_v, sty,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        header_row=["Criterio", "Límite (mm)",
                    "Sc calculado (mm)", "Verificación"],
        align_cols={0: "LEFT", 1: "CENTER", 2: "RIGHT", 3: "CENTER"},
        font_size=8.2,
    ))
    story.append(Spacer(1, 4))

    # Interpretación
    if state == "ok":
        interp = (f"El asentamiento por consolidación primaria calculado "
                  f"({Sc_total:.2f} mm) se encuentra dentro del límite "
                  f"tolerable de {SC_OK:.0f} mm establecido en la NSR-10 "
                  f"para edificaciones convencionales. La cimentación es "
                  f"adecuada desde el punto de vista del asentamiento "
                  f"diferido por consolidación.")
    elif state == "warn":
        interp = (f"El asentamiento por consolidación calculado "
                  f"({Sc_total:.2f} mm) supera el límite tolerable típico "
                  f"de {SC_OK:.0f} mm de la NSR-10, pero permanece por "
                  f"debajo del límite configurado de {sc_w:.0f} mm. "
                  f"Se recomienda evaluar la sensibilidad estructural a "
                  f"asentamientos diferidos y considerar acciones de "
                  f"mitigación (precarga, mejora del suelo, redimensionamiento).")
    else:
        interp = (f"El asentamiento por consolidación calculado "
                  f"({Sc_total:.2f} mm) excede el límite configurado "
                  f"de {sc_w:.0f} mm. Se requiere revisión del diseño: "
                  f"redimensionar la zapata, reubicar el desplante en un "
                  f"estrato más competente o aplicar técnicas de mejora "
                  f"del suelo.")
    story.append(P(interp, "body"))
    story.append(Spacer(1, 6))

    # ─────────────────────────────────────────────────────────────────────────
    # §10  REFERENCIAS BIBLIOGRÁFICAS
    # ─────────────────────────────────────────────────────────────────────────
    sec("10. REFERENCIAS BIBLIOGRÁFICAS")
    refs = [
        "Das, B. M. (2015). Principles of Foundation Engineering, 8th ed. "
        "Cengage Learning — Cap. 5: Consolidación primaria.",
        "Terzaghi, K. (1925). Erdbaumechanik auf bodenphysikalischer Grundlage. "
        "Franz Deuticke, Wien.",
        "Boussinesq, J. (1885). Application des potentiels à l'étude de "
        "l'équilibre et du mouvement des solides élastiques. Gauthier-Villars, "
        "Paris.",
        "Fadum, R. E. (1948). Influence values for estimating stresses in "
        "elastic foundations. Proc. 2nd ICSMFE, Rotterdam, Vol. 3, pp. 77–84.",
        "NSR-10. Reglamento Colombiano de Construcción Sismo Resistente — "
        "Título H: Estudios Geotécnicos. AIS, Bogotá.",
        "ACI 318-19. Building Code Requirements for Structural Concrete. "
        "American Concrete Institute, Farmington Hills.",
    ]
    refs_block = [P(f"[{i}]  {r}", "ref") for i, r in enumerate(refs, start=1)]
    story.append(KeepTogether(refs_block))

    return story


# ═════════════════════════════════════════════════════════════════════════════
# PORTADA + ÍNDICE  (modo "all")
# ═════════════════════════════════════════════════════════════════════════════

def _build_cover_page(all_results: list, CW: float, styles: dict,
                      flowables: tuple, col: dict) -> list:
    """
    Genera la portada + índice de zapatas para el modo "all".
    Retorna lista de Flowables (incluye PageBreak al final).
    """
    from reportlab.platypus import (Paragraph, Spacer, KeepTogether,
                                    PageBreak, Image as RLImage)
    from reportlab.lib.units import cm

    HLine, FormulaBox, ResultBox, ExecBox = flowables

    C_BLUE     = col["C_BLUE"]
    C_BLUE_MID = col["C_BLUE_MID"]
    C_LGRAY    = col["C_LGRAY"]
    C_WHITE    = col["C_WHITE"]

    sty = styles
    proj, user, _ = _get_project_info()
    now = datetime.now().strftime("%d/%m/%Y  %H:%M")

    story = []

    def P(txt, s="body"):
        safe = (str(txt)
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;"))
        return Paragraph(safe, sty[s])

    # Margen superior
    story.append(Spacer(1, 0.6 * cm))

    # Título
    story.append(P("Memoria de Cálculo", "cover_t"))
    story.append(P("Asentamiento por Consolidación Primaria", "cover_st"))
    story.append(HLine(CW, thickness=1.2, color=C_BLUE, space=8))
    story.append(Spacer(1, 0.3 * cm))

    # Datos del proyecto
    story.append(P("Información del proyecto", "cover_h"))
    rows_proj = [
        ["Proyecto",   proj or "—",
         "Fecha",      now],
        ["Proyectista", user or "—",
         "Zapatas",    f"{len(all_results)}"],
        ["Norma",      "NSR-10 / Das 2015",
         "Método",     "Terzaghi (NC/SC/SC+) — Boussinesq/Fadum"],
    ]
    cw_proj = [CW * f for f in [0.20, 0.30, 0.20, 0.30]]
    story.append(_params_table(rows_proj, sty, cw_proj,
                               C_WHITE, C_LGRAY, C_BLUE, C_BLUE_MID))
    story.append(Spacer(1, 0.5 * cm))

    # Índice de zapatas
    story.append(P("Índice de zapatas", "cover_h"))

    sc_w = _get_sc_warn()
    n_ok = n_warn = n_fail = 0
    sc_max = 0.0
    sc_min = float("inf")

    rows_idx = []
    for i, r in enumerate(all_results, start=1):
        ft  = r["footing"]
        res = r["res"]
        Sc  = res["Sc_total_mm"]
        st  = _sc_state(Sc)
        sc_max = max(sc_max, Sc)
        sc_min = min(sc_min, Sc)
        if st == "ok":   n_ok   += 1
        elif st == "warn": n_warn += 1
        else:            n_fail += 1

        estado_lbl = ("CUMPLE" if st == "ok"
                      else "ADVERT." if st == "warn"
                      else "EXCEDE")
        # Color de la celda de estado
        color_hex = ("#1B5E20" if st == "ok"
                     else "#E65100" if st == "warn"
                     else "#B71C1C")
        estado_html = f'<font color="{color_hex}"><b>{estado_lbl}</b></font>'

        rows_idx.append([
            str(i),
            str(ft.node_id),
            f"{res['B']:.2f} × {res['L']:.2f} m",
            f"{res['Df']:.2f} m",
            f"{Sc:.2f} mm",
            estado_html,
        ])

    cw_idx = [CW * f for f in [0.07, 0.18, 0.22, 0.14, 0.18, 0.21]]
    story.append(_table_with_header(
        rows_idx, cw_idx, sty,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        header_row=["#", "Zapata", "Geometría B × L", "Df",
                    "Sc total", "Estado"],
        align_cols={0: "CENTER", 1: "CENTER", 2: "CENTER", 3: "CENTER",
                    4: "RIGHT",  5: "CENTER"},
        font_size=8.2,
    ))
    story.append(Spacer(1, 0.4 * cm))

    # Resumen global
    if sc_min == float("inf"): sc_min = 0.0
    if n_fail > 0:
        global_state = "fail"
    elif n_warn > 0:
        global_state = "warn"
    else:
        global_state = "ok"

    story.append(P("Resumen global", "cover_h"))
    story.append(ResultBox(
        [f"Total de zapatas analizadas: {len(all_results)}",
         f"Cumplen (≤ {SC_OK:.0f} mm): {n_ok}    "
         f"Advertencia (≤ {sc_w:.0f} mm): {n_warn}    "
         f"Exceden (> {sc_w:.0f} mm): {n_fail}",
         f"Sc mínimo: {sc_min:.2f} mm    Sc máximo: {sc_max:.2f} mm"],
        CW, state=global_state))

    story.append(Spacer(1, 0.4 * cm))
    story.append(P(
        "Cada zapata se desarrolla en una memoria individual a continuación, "
        "con su perfil estratigráfico, distribución de esfuerzos, desarrollo "
        "por sub-estrato y verificación normativa.",
        "note"))

    story.append(PageBreak())
    return story


# ═════════════════════════════════════════════════════════════════════════════
# API PÚBLICA
# ═════════════════════════════════════════════════════════════════════════════

def export_pdf_consolidacion(footing, res: dict, soil_layers: list,
                              filepath: str) -> None:
    """
    Genera el PDF de memoria de consolidación primaria para UNA zapata.

    Parámetros:
        footing     : objeto Footing (node_id, name, B, L, Pu)
        res         : dict de consolidation_settlement_layers()
        soil_layers : lista de SoilLayer del estado (para el perfil §2)
        filepath    : ruta de salida .pdf
    """
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units     import cm
        from reportlab.platypus      import SimpleDocTemplate
    except ImportError:
        raise ImportError("reportlab no instalado. Ejecute: pip install reportlab")

    # Registro de fuentes Unicode (debe ir SIEMPRE al inicio)
    _register_unicode_fonts()

    now   = datetime.now().strftime("%d/%m/%Y  %H:%M")
    theme = _get_theme()
    col   = _get_colors(theme)
    proj, user, logo = _get_project_info()

    PW, PH = A4
    ML = MR = 2.0 * cm
    MT = 2.5 * cm
    MB = 2.2 * cm
    CW = PW - ML - MR

    styles    = _build_styles(col)
    flowables = _make_flowables(col)

    story = _build_story_for_footing(
        footing, res, soil_layers, CW, styles, flowables, col
    )

    subtitle = "Consolidación Primaria"

    # Numeración simple para modo individual
    page_counter = [0]

    def _on_page(canv, doc):
        page_counter[0] += 1
        _draw_header_footer(canv, PH, MT, PW, ML, MR, MB,
                            col, now, footing.node_id, subtitle,
                            proj, user, logo, page_counter[0])

    doc = SimpleDocTemplate(
        filepath, pagesize=A4,
        leftMargin=ML, rightMargin=MR,
        topMargin=MT + 1.2 * cm, bottomMargin=MB + 0.6 * cm,
        title=f"Memoria de Consolidación — Zapata {footing.node_id}",
        author=user or "CimentApp",
    )
    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)


def export_pdf_consolidacion_all(all_results: list, soil_layers: list,
                                  filepath: str) -> None:
    """
    Genera un único PDF con TODAS las zapatas:
      • Portada con datos del proyecto + índice + resumen global
      • Una memoria completa por zapata (separadas por PageBreak)
      • Header dinámico que muestra "Zapata Z-XX" en cada página
        (mediante _DeferredHeaderCanvas)

    Parámetros:
        all_results : [{"footing": Footing, "res": dict, ...}, ...]
        soil_layers : lista de SoilLayer del estado
        filepath    : ruta de salida .pdf
    """
    if not all_results:
        raise ValueError("No hay resultados para exportar.")

    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units     import cm
        from reportlab.platypus      import (BaseDocTemplate, PageTemplate,
                                              Frame, PageBreak)
    except ImportError:
        raise ImportError("reportlab no instalado. Ejecute: pip install reportlab")

    # Registro de fuentes Unicode (debe ir SIEMPRE al inicio)
    _register_unicode_fonts()

    now   = datetime.now().strftime("%d/%m/%Y  %H:%M")
    theme = _get_theme()
    col   = _get_colors(theme)
    proj, user, logo = _get_project_info()

    PW, PH = A4
    ML = MR = 2.0 * cm
    MT = 2.5 * cm
    MB = 2.2 * cm
    CW = PW - ML - MR

    styles    = _build_styles(col)
    flowables = _make_flowables(col)

    # Story unificado
    full_story = []

    # 1) Portada + índice
    full_story.extend(_build_cover_page(all_results, CW, styles,
                                        flowables, col))

    # 2) Cada zapata (con marcador para el header dinámico)
    n_total = len(all_results)
    for i, r in enumerate(all_results):
        ft  = r["footing"]
        res = r["res"]
        # Marcador invisible — el canvas diferido lo lee para etiquetar el
        # header de las páginas siguientes con el footing_id correcto
        full_story.append(_SetFootingMarker(ft.node_id))
        full_story.extend(_build_story_for_footing(
            ft, res, soil_layers, CW, styles, flowables, col
        ))
        if i < n_total - 1:
            full_story.append(PageBreak())

    subtitle = f"Consolidación Primaria  —  {n_total} zapata(s)"

    # Acumulador página → footing_id (lo llena el canvas en showPage)
    footing_per_page = []

    DeferredCanvas = _make_deferred_canvas(
        PH, MT, PW, ML, MR, MB,
        col, now, subtitle,
        proj, user, logo, footing_per_page
    )

    # BaseDocTemplate con un único PageTemplate (header/footer los pinta el
    # canvas diferido en save(), no el PageTemplate)
    doc = BaseDocTemplate(
        filepath, pagesize=A4,
        leftMargin=ML, rightMargin=MR,
        topMargin=MT + 1.2 * cm, bottomMargin=MB + 0.6 * cm,
        title=f"Memoria de Consolidación — {n_total} zapatas",
        author=user or "CimentApp",
    )
    frame = Frame(
        ML, MB + 0.6 * cm,
        CW, PH - (MT + 1.2 * cm) - (MB + 0.6 * cm),
        id="main", showBoundary=0,
    )
    doc.addPageTemplates([PageTemplate(id="default", frames=[frame])])

    doc.build(full_story, canvasmaker=DeferredCanvas)
