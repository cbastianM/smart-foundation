"""
memoria_asentamiento_pdf.py
============================
Generador de memorias de cálculo PDF para asentamiento elástico inmediato.

REDISEÑO S35 — siguiendo las mismas convenciones que la memoria de
capacidad de carga:
  • Fuentes Unicode (DejaVu) registradas vía _register_unicode_fonts()
  • Símbolos griegos y subíndices reales (μ, σ, γ, α, π, Δ, Σ, ₀, ′, ≤, …)
  • Helpers de tabla unificados (_params_table, _table_with_header)
  • FormulaBox con barra lateral azul (en lugar de Courier suelto)
  • ResultBox tricolor (ok / warn / fail) consistente

Separación estricta:
  - Lógica de presentación (este archivo)
  - Lógica de cálculo (geotecnia.py — no se toca)

Estructura del documento:
  §0  Resumen ejecutivo
  §1  Datos de entrada
  §2  Perfil del suelo y zona de influencia
  §3  Formulación general (Steinbrenner-Bowles)
  §4  Diagrama de superposición virtual
  §5  Desarrollo del cálculo por capa
  §6  Factores de corrección (FR e If)
  §7  Acumulación y resultado final
  §8  Verificación normativa
  §9  Referencias

Uso:
    from backend.reports.memoria_asentamiento_pdf import (
        export_pdf_asentamiento,
        export_pdf_asentamiento_all,
    )
"""
from __future__ import annotations
import os
import math
from datetime import datetime
from typing import Any


# ─── LÍMITES NORMATIVOS ───────────────────────────────────────────────────────
SE_OK   = 25.0   # mm  tolerable típico  (NSR-10 / ACI 318)
SE_WARN = 50.0   # mm  default — usar _get_se_warn() en runtime


def _get_se_warn() -> float:
    """SE_WARN configurable por el usuario vía state.se_warn (igual que Sc)."""
    try:
        from backend.domain.state import state as _s
        return float(getattr(_s, "se_warn", 50.0))
    except Exception:
        return SE_WARN


# ═══════════════════════════════════════════════════════════════════════════════
# REGISTRO DE FUENTES UNICODE (idéntico a dialogo_memoria.py)
# ═══════════════════════════════════════════════════════════════════════════════
_FONTS_REGISTERED = False
_FONT_BODY     = "Helvetica"
_FONT_BODY_B   = "Helvetica-Bold"
_FONT_BODY_I   = "Helvetica-Oblique"
_FONT_BODY_BI  = "Helvetica-BoldOblique"
_FONT_HEAD     = "Helvetica-Bold"
_FONT_MONO     = "Courier"
_FONT_MONO_B   = "Courier-Bold"


def _register_unicode_fonts():
    """
    Registra DejaVu Sans / DejaVu Sans Mono en ReportLab para soporte Unicode.
    Idempotente. Si DejaVu no se encuentra, mantiene los fallbacks Helvetica.
    """
    global _FONTS_REGISTERED
    global _FONT_BODY, _FONT_BODY_B, _FONT_BODY_I, _FONT_BODY_BI
    global _FONT_HEAD, _FONT_MONO, _FONT_MONO_B

    if _FONTS_REGISTERED:
        return

    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfbase.pdfmetrics import registerFontFamily
    except Exception:
        _FONTS_REGISTERED = True
        return

    # Buscar fuentes DejaVu (incluidas con matplotlib)
    font_dirs = []
    try:
        import matplotlib
        mpl_fonts = os.path.join(os.path.dirname(matplotlib.__file__),
                                  "mpl-data", "fonts", "ttf")
        if os.path.isdir(mpl_fonts):
            font_dirs.append(mpl_fonts)
    except Exception:
        pass

    for p in ("/usr/share/fonts/truetype/dejavu",
              "/usr/share/fonts/dejavu",
              "/Library/Fonts",
              "/System/Library/Fonts"):
        if os.path.isdir(p):
            font_dirs.append(p)

    try:
        here = os.path.dirname(os.path.abspath(__file__))
        for p in (os.path.join(here, "assets", "fonts"),
                  os.path.join(here, "fonts")):
            if os.path.isdir(p):
                font_dirs.append(p)
    except Exception:
        pass

    def _find(name):
        for d in font_dirs:
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
        return None

    sans_r  = _find("DejaVuSans.ttf")
    sans_b  = _find("DejaVuSans-Bold.ttf")
    sans_i  = _find("DejaVuSans-Oblique.ttf")
    sans_bi = _find("DejaVuSans-BoldOblique.ttf")
    mono_r  = _find("DejaVuSansMono.ttf")
    mono_b  = _find("DejaVuSansMono-Bold.ttf")

    try:
        if sans_r and sans_b:
            pdfmetrics.registerFont(TTFont("DejaVuSans",      sans_r))
            pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", sans_b))
            if sans_i:
                pdfmetrics.registerFont(TTFont("DejaVuSans-Oblique", sans_i))
            if sans_bi:
                pdfmetrics.registerFont(TTFont("DejaVuSans-BoldOblique", sans_bi))
            registerFontFamily(
                "DejaVuSans",
                normal="DejaVuSans",
                bold="DejaVuSans-Bold",
                italic=("DejaVuSans-Oblique" if sans_i else "DejaVuSans"),
                boldItalic=("DejaVuSans-BoldOblique" if sans_bi else "DejaVuSans-Bold"))
            _FONT_BODY    = "DejaVuSans"
            _FONT_BODY_B  = "DejaVuSans-Bold"
            _FONT_BODY_I  = "DejaVuSans-Oblique" if sans_i else "DejaVuSans"
            _FONT_BODY_BI = "DejaVuSans-BoldOblique" if sans_bi else "DejaVuSans-Bold"
            _FONT_HEAD    = "DejaVuSans-Bold"

        if mono_r and mono_b:
            pdfmetrics.registerFont(TTFont("DejaVuSansMono",      mono_r))
            pdfmetrics.registerFont(TTFont("DejaVuSansMono-Bold", mono_b))
            registerFontFamily(
                "DejaVuSansMono",
                normal="DejaVuSansMono",
                bold="DejaVuSansMono-Bold")
            _FONT_MONO   = "DejaVuSansMono"
            _FONT_MONO_B = "DejaVuSansMono-Bold"
    except Exception:
        pass

    _FONTS_REGISTERED = True


# =============================================================================
# BLOQUE DE ESTILOS
# =============================================================================

def _build_styles(C_BLUE, C_BLUE_MID, C_DARK, C_GRAY,
                  C_GREEN, C_RED, C_ORANGE, C_WHITE, C_LGRAY):
    """
    Retorna un dict de ParagraphStyle. Usa las fuentes globales _FONT_*
    (que se reconfiguran tras llamar a _register_unicode_fonts()).
    """
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums  import TA_LEFT, TA_CENTER, TA_RIGHT

    base = getSampleStyleSheet()

    def s(name, **kw):
        parent = kw.pop("parent", base["Normal"])
        return ParagraphStyle(name, parent=parent, **kw)

    return {
        # Títulos de sección numerados (azul)
        "sec":      s("sec",     fontSize=11.5, fontName=_FONT_BODY_B,
                      textColor=C_BLUE,    spaceBefore=10, spaceAfter=2),
        # Subtítulos (5.1, 5.2…)
        "sub":      s("sub",     fontSize=9.5,  fontName=_FONT_BODY_B,
                      textColor=C_BLUE,    spaceBefore=6,  spaceAfter=2),
        # Texto descriptivo
        "body":     s("body",    fontSize=9,    fontName=_FONT_BODY,
                      textColor=C_DARK,    leading=13),
        # Texto descriptivo bold
        "body_b":   s("body_b",  fontSize=9,    fontName=_FONT_BODY_B,
                      textColor=C_DARK,    leading=13),
        # Monoespacio (números, sustituciones)
        "mono":     s("mono",    fontSize=8.2,  fontName=_FONT_MONO,
                      textColor=C_DARK,    leading=12),
        # Monoespacio bold (resultado intermedio destacado)
        "mono_b":   s("mono_b",  fontSize=8.2,  fontName=_FONT_MONO_B,
                      textColor=C_BLUE,    leading=12),
        # Etiqueta de columna
        "lbl":      s("lbl",     fontSize=8.2,  fontName=_FONT_BODY_B,
                      textColor=C_DARK),
        # Valor numérico (alineado derecha)
        "val":      s("val",     fontSize=8.5,  fontName=_FONT_BODY_B,
                      textColor=C_DARK,    alignment=TA_RIGHT),
        # Valor centrado
        "val_c":    s("val_c",   fontSize=8.5,  fontName=_FONT_BODY_B,
                      textColor=C_DARK,    alignment=TA_CENTER),
        # Cabecera de tabla (texto blanco sobre azul)
        "hdr_w":    s("hdr_w",   fontSize=8.5,  fontName=_FONT_BODY_B,
                      textColor=C_WHITE,   alignment=TA_CENTER),
        # Estado OK / WARN / FAIL
        "ok":       s("ok",      fontSize=8.8,  fontName=_FONT_BODY_B,
                      textColor=C_GREEN,   alignment=TA_CENTER),
        "warn":     s("warn_",   fontSize=8.8,  fontName=_FONT_BODY_B,
                      textColor=C_ORANGE,  alignment=TA_CENTER),
        "fail":     s("fail_",   fontSize=8.8,  fontName=_FONT_BODY_B,
                      textColor=C_RED,     alignment=TA_CENTER),
        # Nota técnica al final de sección
        "note":     s("note",    fontSize=7.8,  fontName=_FONT_BODY_I,
                      textColor=C_GRAY,    leading=10.5,
                      leftIndent=4, spaceBefore=2, spaceAfter=4),
        # Referencia bibliográfica (italic)
        "ref":      s("ref",     fontSize=7.5,  fontName=_FONT_BODY_I,
                      textColor=C_GRAY,    leading=10.5),
        # Texto centrado genérico
        "center":   s("center",  fontSize=8.5,  fontName=_FONT_BODY,
                      textColor=C_DARK,    alignment=TA_CENTER),
    }


# =============================================================================
# FLOWABLES REUTILIZABLES — siguen las convenciones S35 de capacidad de carga
# =============================================================================

def _make_flowables(C_BLUE, C_BLUE_LITE, C_BLUE_MID, C_DARK, C_GRAY,
                    C_GREEN, C_RED, C_ORANGE, C_WHITE,
                    C_GREEN_LT, C_RED_LT, C_ORANGE_LT):
    """
    Construye las clases Flowable especializadas. Recibe los colores
    como objetos reportlab ya construidos.
    """
    from reportlab.platypus.flowables import Flowable
    from reportlab.lib import colors as _rc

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

    class FormulaBox(Flowable):
        """
        Bloque de fórmula con barra lateral azul de 4 px y fondo azul muy
        claro. Reemplaza el viejo Paragraph con fontName=Courier.

        lines: lista de strings — cada línea se dibuja con fuente mono.
        Se admite una primera línea "etiqueta" en bold (lbl_first=True).
        """
        def __init__(self, lines, width, lbl_first=False, font_size=9):
            super().__init__()
            self.lines     = lines if isinstance(lines, list) else [lines]
            self.width     = width
            self.lbl_first = lbl_first
            self.font_size = font_size
            self._line_h   = font_size + 4
            self._pad_v    = 7
            self.height    = len(self.lines) * self._line_h + 2 * self._pad_v

        def draw(self):
            c = self.canv
            W = self.width; H = self.height
            # Fondo
            c.setFillColor(C_BLUE_LITE)
            c.setStrokeColor(C_BLUE_MID)
            c.setLineWidth(0.4)
            c.rect(0, 0, W, H, fill=1, stroke=1)
            # Barra lateral
            c.setFillColor(C_BLUE)
            c.rect(0, 0, 4, H, fill=1, stroke=0)
            # Texto
            y = H - self._pad_v - self.font_size + 2
            for i, ln in enumerate(self.lines):
                if i == 0 and self.lbl_first:
                    c.setFont(_FONT_BODY_B, self.font_size)
                    c.setFillColor(C_BLUE)
                else:
                    c.setFont(_FONT_MONO, self.font_size)
                    c.setFillColor(C_DARK)
                c.drawString(14, y, str(ln))
                y -= self._line_h

    class ResultBox(Flowable):
        """
        Caja de resultado con banda lateral gruesa de color (estado).
        state: 'ok' | 'warn' | 'fail'
        lines[0] siempre se dibuja como título en negrita.
        """
        def __init__(self, lines, width, state="ok"):
            super().__init__()
            self.lines  = lines
            self.width  = width
            self.state  = state
            self._line_h = 14
            self._pad_v  = 10
            self.height = len(lines) * self._line_h + 2 * self._pad_v

        def draw(self):
            c = self.canv
            W = self.width; H = self.height
            if self.state == "ok":
                fc, bc, tc = C_GREEN_LT,  _rc.HexColor("#2E7D32"), C_GREEN
            elif self.state == "warn":
                fc, bc, tc = C_ORANGE_LT, _rc.HexColor("#F57F17"), C_ORANGE
            else:
                fc, bc, tc = C_RED_LT,    _rc.HexColor("#C62828"), C_RED

            c.setFillColor(fc); c.setStrokeColor(bc); c.setLineWidth(1.2)
            c.roundRect(0, 0, W, H, 5, fill=1, stroke=1)
            # Banda lateral
            c.setFillColor(bc)
            c.roundRect(0, 0, 7, H, 3, fill=1, stroke=0)
            # Texto
            y = H - self._pad_v - 9
            for i, ln in enumerate(self.lines):
                c.setFillColor(tc if i == 0 else C_DARK)
                c.setFont(_FONT_BODY_B if i == 0 else _FONT_BODY,
                          10 if i == 0 else 8.8)
                c.drawString(16, y, str(ln))
                y -= self._line_h

    class ExecutiveSummaryBox(Flowable):
        """
        Bloque de resumen ejecutivo (§0). Dos zonas:
          ▸ Cabecera con resultado prominente y veredicto
          ▸ Grid 3×2 con datos clave (B, L, Df, q₀, capas, límites)
        """
        def __init__(self, footing_id, footing_name,
                     Se, state, B, L, Df, q0, n_layers, width):
            super().__init__()
            self.footing_id   = footing_id
            self.footing_name = footing_name or ""
            self.Se       = Se
            self.state    = state
            self.B        = B
            self.L        = L
            self.Df       = Df
            self.q0       = q0
            self.n_layers = n_layers
            self.width    = width
            self.height   = 96

        def draw(self):
            c = self.canv
            W = self.width; H = self.height

            if self.state == "ok":
                fc, bc, tc = C_GREEN_LT,  _rc.HexColor("#2E7D32"), C_GREEN
                verdict = "CUMPLE — dentro del límite tolerable"
            elif self.state == "warn":
                fc, bc, tc = C_ORANGE_LT, _rc.HexColor("#F57F17"), C_ORANGE
                verdict = "ADVERTENCIA — supera límite tolerable"
            else:
                fc, bc, tc = C_RED_LT,    _rc.HexColor("#C62828"), C_RED
                verdict = "EXCEDE LÍMITE — se requiere revisión"

            # Fondo principal
            c.setFillColor(fc); c.setStrokeColor(bc); c.setLineWidth(1.3)
            c.roundRect(0, 0, W, H, 6, fill=1, stroke=1)
            # Banda lateral
            c.setFillColor(bc)
            c.roundRect(0, 0, 9, H, 4, fill=1, stroke=0)

            # ▸ Etiqueta superior
            c.setFont(_FONT_BODY_B, 9.5); c.setFillColor(C_BLUE)
            ft_label = f"RESUMEN EJECUTIVO — Zapata {self.footing_id}"
            if self.footing_name:
                ft_label += f"  ·  {self.footing_name}"
            c.drawString(20, H - 16, ft_label)

            # ▸ Resultado prominente (Se = …) — medimos el ancho real
            from reportlab.pdfbase import pdfmetrics as _pm
            c.setFont(_FONT_BODY_B, 22); c.setFillColor(tc)
            se_txt = f"Sₑ = {self.Se:.2f} mm"
            c.drawString(20, H - 44, se_txt)
            se_w = _pm.stringWidth(se_txt, _FONT_BODY_B, 22)

            # Veredicto a la derecha del resultado, con margen seguro
            c.setFont(_FONT_BODY_B, 10); c.setFillColor(tc)
            c.drawString(20 + se_w + 18, H - 38, verdict)

            # Línea separadora horizontal
            c.setStrokeColor(bc); c.setLineWidth(0.7)
            c.line(20, H - 56, W - 14, H - 56)

            # ▸ Datos clave (3 columnas × 2 filas)
            # Cada celda interna mide la etiqueta y coloca el valor después
            col_w = (W - 40) / 3.0
            row_y1 = H - 70
            row_y2 = H - 84

            data = [
                ("B × L",            f"{self.B:.2f} × {self.L:.2f} m"),
                ("Df",               f"{self.Df:.2f} m"),
                ("Capas activas",    f"{self.n_layers}"),
                ("q₀",               f"{self.q0:.2f} kPa"),
                ("Tolerable",        f"≤ {SE_OK:.0f} mm"),
                ("Máximo",           f"≤ {_get_se_warn():.0f} mm"),
            ]
            for idx, (lbl, val) in enumerate(data):
                col = idx % 3
                row_y = row_y1 if idx < 3 else row_y2
                x = 20 + col * col_w
                c.setFont(_FONT_BODY, 7.5); c.setFillColor(C_GRAY)
                c.drawString(x, row_y, lbl)
                lbl_w = _pm.stringWidth(lbl, _FONT_BODY, 7.5)
                c.setFont(_FONT_BODY_B, 8.5); c.setFillColor(C_DARK)
                c.drawString(x + lbl_w + 8, row_y, val)

    class SuperposicionDiagram(Flowable):
        """
        Diagrama de superposición virtual de estratos.
        Layout: |Perfil| + |bloque₁| + |bloque₂| + … = |resultado|

        Tipografía mejorada (mín 6.5 pt) y símbolos Unicode.
        """
        SOIL_COLORS = {
            "Arena":   "#FFF3CD",
            "Arcilla": "#D7CCC8",
            "Limo":    "#C8E6C9",
            "Grava":   "#CFD8DC",
            "Roca":    "#B0BEC5",
        }
        BLOCK_COLORS = [
            "#BBDEFB", "#C8E6C9", "#FFE0B2",
            "#F8BBD0", "#E1BEE7", "#B2EBF2",
        ]

        def __init__(self, layers, B, L, Df, q0, location,
                     Se_sum, FR_ap, If_ap, Se_corr,
                     width=500, height=240):
            super().__init__()
            self._layers  = layers
            self.B = B; self.L = L; self.Df = Df
            self.q0       = q0
            self.location = location
            self.Se_sum   = Se_sum
            self.FR_ap    = FR_ap
            self.If_ap    = If_ap
            self.Se_corr  = Se_corr
            self.width    = width
            self.height   = height

        def draw(self):
            c   = self.canv
            W   = self.width; H = self.height
            lrs = self._layers
            if not lrs:
                return

            n = len(lrs)

            # ── Layout horizontal ────────────────────────────────────────
            perf_w  = W * 0.13
            eq_w    = W * 0.035
            res_w   = W * 0.20
            disponible = W - perf_w - res_w - eq_w
            blk_w   = max(disponible / max(n + 0.5, 1) - eq_w, W * 0.10)

            top_y = H * 0.82
            bot_y = H * 0.18

            z_max = max(lr["z_bot_ef"] for lr in lrs)
            sc    = (top_y - bot_y) / max(z_max - self.Df, 0.5)

            def zy(z):
                return top_y - (z - self.Df) * sc

            # ── 1. PERFIL DE ESTRATOS ────────────────────────────────────
            c.setFont(_FONT_BODY_B, 7.5); c.setFillColor(C_BLUE)
            c.drawCentredString(perf_w / 2, top_y + 12, "Perfil")

            for lr in lrs:
                y0 = zy(lr["z_top_ef"]); y1 = zy(lr["z_bot_ef"])
                ht = abs(y0 - y1)
                fc_hex = self.SOIL_COLORS.get(lr["soil_type"], "#EEEEEE")
                c.setFillColor(_rc.HexColor(fc_hex))
                c.setStrokeColor(_rc.HexColor("#888888"))
                c.setLineWidth(0.5)
                c.rect(0, min(y0, y1), perf_w, ht, fill=1, stroke=1)
                mid = (y0 + y1) / 2
                c.setFillColor(C_DARK); c.setFont(_FONT_BODY_B, 6.5)
                c.drawCentredString(perf_w / 2, mid + 4, lr["name"][:11])
                c.setFont(_FONT_BODY, 6)
                c.drawCentredString(perf_w / 2, mid - 4,
                                    f"E={lr['Es']/1000:.0f} MPa")
                c.drawCentredString(perf_w / 2, mid - 12,
                                    f"μₛ={lr['mu_s']:.2f}")

            # Cotas laterales (a la izquierda del perfil)
            c.setFont(_FONT_BODY, 6); c.setFillColor(C_GRAY)
            depths = set()
            for lr in lrs:
                for z in (lr["z_top_ef"], lr["z_bot_ef"]):
                    rz = round(z, 2)
                    if rz not in depths:
                        depths.add(rz)
                        yy = zy(z)
                        c.setStrokeColor(C_GRAY); c.setLineWidth(0.3)
                        c.line(-4, yy, 0, yy)
                        c.drawRightString(-5, yy - 2.5, f"{z:.2f} m")

            # Línea Df (roja punteada)
            c.setStrokeColor(C_RED); c.setDash(4, 2); c.setLineWidth(0.9)
            c.line(-6, top_y, perf_w + 4, top_y)
            c.setDash()
            c.setFillColor(C_RED); c.setFont(_FONT_BODY_B, 6)
            c.drawRightString(-7, top_y + 2, f"Df = {self.Df:.2f} m")

            # ── 2. BLOQUES VIRTUALES ─────────────────────────────────────
            cur_x = perf_w + 4
            for i, lr in enumerate(lrs):
                fc_blk = _rc.HexColor(
                    self.BLOCK_COLORS[i % len(self.BLOCK_COLORS)])

                # Signo "+"
                c.setFont(_FONT_BODY_B, 14)
                c.setFillColor(C_BLUE if i == 0 else _rc.HexColor("#444444"))
                c.drawCentredString(cur_x + eq_w / 2,
                                    (top_y + bot_y) / 2 - 4, "+")
                cur_x += eq_w

                y_blk_top = (zy(self.Df + lr["H_top"])
                             if lr["H_top"] > 1e-4 else top_y)
                y_blk_bot = zy(self.Df + lr["H_bot"])
                blk_h     = abs(y_blk_top - y_blk_bot)
                blk_y     = min(y_blk_top, y_blk_bot)
                blk_x     = cur_x

                # Fondo columna (gris muy claro)
                c.setFillColor(_rc.HexColor("#F5F5F5"))
                c.setStrokeColor(_rc.HexColor("#CCCCCC"))
                c.setLineWidth(0.3)
                c.rect(blk_x, bot_y, blk_w, top_y - bot_y, fill=1, stroke=1)

                # Bloque activo (color por capa)
                c.setFillColor(fc_blk)
                c.setStrokeColor(_rc.HexColor("#555555"))
                c.setLineWidth(1.0)
                c.rect(blk_x, blk_y, blk_w, blk_h, fill=1, stroke=1)

                mid_blk = blk_y + blk_h / 2

                # Cabecera "Capa i"
                c.setFont(_FONT_BODY_B, 7.5); c.setFillColor(C_BLUE)
                c.drawCentredString(blk_x + blk_w / 2, top_y + 12,
                                    f"Capa {i+1}")

                # Contenido del bloque
                c.setFont(_FONT_BODY_B, 6.8); c.setFillColor(C_DARK)
                c.drawCentredString(blk_x + blk_w / 2, mid_blk + 22,
                                    f"E{i+1} = {lr['Es']/1000:.0f} MPa")
                c.setFont(_FONT_BODY, 6.2)
                c.drawCentredString(blk_x + blk_w / 2, mid_blk + 13,
                                    f"H: {lr['H_top']:.2f} → {lr['H_bot']:.2f} m")

                c.setFont(_FONT_BODY_B, 6.5); c.setFillColor(C_BLUE)
                c.drawCentredString(blk_x + blk_w / 2, mid_blk + 1,
                                    f"S(H_bot) = {lr['S_bot_mm']:.3f} mm")
                c.setFont(_FONT_BODY, 6); c.setFillColor(_rc.HexColor("#555555"))
                c.drawCentredString(blk_x + blk_w / 2, mid_blk - 8,
                                    f"S(H_top) = {lr['S_top_mm']:.3f} mm")
                c.setFont(_FONT_BODY_B, 7.5); c.setFillColor(C_RED)
                c.drawCentredString(blk_x + blk_w / 2, mid_blk - 21,
                                    f"ΔS = {lr['Se_mm_capa']:.3f} mm")

                # Cotas laterales H_bot/H_top (a la derecha del bloque)
                c.setFont(_FONT_BODY, 5.5); c.setFillColor(C_GRAY)
                c.setStrokeColor(C_GRAY); c.setLineWidth(0.3)
                c.line(blk_x + blk_w + 1, blk_y, blk_x + blk_w + 5, blk_y)
                c.drawString(blk_x + blk_w + 6, blk_y - 3,
                             f"H_bot={lr['H_bot']:.2f}")
                if lr["H_top"] > 1e-4:
                    yy_t = zy(self.Df + lr["H_top"])
                    c.line(blk_x + blk_w + 1, yy_t,
                           blk_x + blk_w + 5, yy_t)
                    c.drawString(blk_x + blk_w + 6, yy_t - 3,
                                 f"H_top={lr['H_top']:.2f}")

                cur_x += blk_w + 4

            # ── 3. SIGNO "=" Y CAJA RESULTADO ───────────────────────────
            res_x = W - res_w - 2
            mid_y = (top_y + bot_y) / 2

            c.setFont(_FONT_BODY_B, 18)
            c.setFillColor(C_DARK)
            c.drawCentredString(res_x - 10, mid_y - 5, "=")

            if self.Se_corr <= SE_OK:
                box_fc, box_bc, box_tc = (
                    _rc.HexColor("#E8F5E9"),
                    _rc.HexColor("#2E7D32"), C_GREEN)
            elif self.Se_corr <= _get_se_warn():
                box_fc, box_bc, box_tc = (
                    _rc.HexColor("#FFF8E1"),
                    _rc.HexColor("#F57F17"), C_ORANGE)
            else:
                box_fc, box_bc, box_tc = (
                    _rc.HexColor("#FFEBEE"),
                    _rc.HexColor("#C62828"), C_RED)

            box_h = (top_y - bot_y) * 0.92
            box_y = bot_y + (top_y - bot_y) * 0.04
            box_w = res_w - 4

            c.setFillColor(box_fc); c.setStrokeColor(box_bc); c.setLineWidth(1.3)
            c.roundRect(res_x, box_y, box_w, box_h, 4, fill=1, stroke=1)

            # Cabecera "Resultado"
            c.setFont(_FONT_BODY_B, 7.5); c.setFillColor(C_BLUE)
            c.drawCentredString(res_x + box_w / 2, top_y + 12, "Resultado")

            # Líneas de resultado
            lines_res = [
                ("ΣΔSᵢ =",   f"{self.Se_sum:.3f} mm"),
                ("× FR  =",  f"{self.FR_ap:.3f}"),
                ("× If  =",  f"{self.If_ap:.4f}"),
                ("───────", "──────────"),
                ("Sₑ =",     f"{self.Se_corr:.3f} mm"),
            ]
            ty = box_y + box_h - 14
            for lbl, val in lines_res:
                is_final = lbl.startswith("Sₑ")
                c.setFont(_FONT_BODY_B if is_final else _FONT_BODY, 7)
                c.setFillColor(box_tc if is_final else C_DARK)
                c.drawString(res_x + 6, ty, lbl)
                c.setFont(_FONT_BODY_B, 7.2)
                c.setFillColor(box_tc if is_final else C_DARK)
                c.drawRightString(res_x + box_w - 5, ty, val)
                ty -= 11
                if ty < box_y + 4:
                    break

            # ── 4. ECUACIÓN AL PIE ──────────────────────────────────────
            partes = []
            for i, lr in enumerate(lrs):
                partes.append(f"S(E{i+1}, H={lr['H_bot']:.2f})")
                if lr["H_top"] > 1e-4:
                    partes.append(f"− S(E{i+1}, H={lr['H_top']:.2f})")

            formula = "Sₑ = " + " ".join(
                [partes[0]] +
                [p if p.startswith("−") else "+ " + p for p in partes[1:]]
            )
            c.setFont(_FONT_BODY_B, 7.5); c.setFillColor(C_DARK)
            c.drawCentredString(W / 2, bot_y - 12, formula)

            partes_sum = " + ".join(
                [f"ΔS{j+1}={lr2['Se_mm_capa']:.3f}"
                 for j, lr2 in enumerate(lrs)])
            linea2 = (f"= FR({self.FR_ap:.2f}) · If({self.If_ap:.4f}) · "
                      f"[{partes_sum}] = {self.Se_corr:.3f} mm")
            c.setFont(_FONT_BODY, 6.8); c.setFillColor(C_BLUE)
            c.drawCentredString(W / 2, bot_y - 23, linea2)

    return HLine, FormulaBox, ResultBox, ExecutiveSummaryBox, SuperposicionDiagram


# =============================================================================
# HELPERS DE TABLAS — convención S35 (idéntica a capacidad de carga)
# =============================================================================

def _params_table(rows, styles, col_widths,
                  C_WHITE, C_LGRAY, C_BLUE, C_BLUE_MID):
    """
    Tabla 2 columnas: etiqueta | valor.
    Estilo: bandas alternas blanco / azul muy claro, barra lateral azul de 2.5 px,
    sin grid pesado.

    rows: [(etiqueta_str, valor_str), ...]
    col_widths: [w_label, w_value]
    """
    from reportlab.platypus import Table, TableStyle, Paragraph

    sLbl = styles["lbl"]; sVal = styles["val"]
    data = [[Paragraph(str(lbl), sLbl), Paragraph(str(val), sVal)]
            for lbl, val in rows]

    tbl = Table(data, colWidths=col_widths)
    tbl.setStyle(TableStyle([
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (0, -1),  10),
        ("LEFTPADDING",   (1, 0), (1, -1),  6),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
        ("ROWBACKGROUNDS",(0, 0), (-1, -1), [C_WHITE, C_LGRAY]),
        # Barra lateral azul a la izquierda
        ("LINEBEFORE",    (0, 0), (0, -1),  2.5, C_BLUE),
    ]))
    return tbl


def _table_with_header(rows, col_widths, styles,
                       C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
                       header_row=None, highlight_last_n=0,
                       align_cols=None, font_size=8.2):
    """
    Tabla con cabecera azul oscuro y bandas alternas en el cuerpo.
    rows  : lista de filas (cada fila = lista de Paragraph o str)
    header_row: lista (cabecera). Si es None, rows[0] se asume como cabecera.
    highlight_last_n: las últimas N filas se pintan con fondo azul claro y bold
                     (típico para totales, qu/qa, Sₑ TOTAL, etc.)
    align_cols: lista [n_cols] con "L" / "C" / "R" para alineación
    """
    from reportlab.platypus import Table, TableStyle, Paragraph

    sHdr = styles["hdr_w"]

    if header_row is not None:
        hdr = [Paragraph(str(h), sHdr) for h in header_row]
        full_data = [hdr] + list(rows)
    else:
        full_data = list(rows)

    tbl = Table(full_data, colWidths=col_widths)
    style = [
        # Cabecera
        ("BACKGROUND",    (0, 0), (-1, 0),  C_BLUE),
        ("TEXTCOLOR",     (0, 0), (-1, 0),  C_WHITE),
        ("FONTNAME",      (0, 0), (-1, 0),  _FONT_BODY_B),
        ("FONTSIZE",      (0, 0), (-1, 0),  font_size + 0.3),
        ("ALIGN",         (0, 0), (-1, 0),  "CENTER"),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
        ("FONTSIZE",      (0, 1), (-1, -1), font_size),
        # Cuerpo: bandas alternas
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [C_WHITE, C_LGRAY]),
        # Línea acento bajo cabecera
        ("LINEBELOW",     (0, 0), (-1, 0),  1.4, C_BLUE),
        # Grid muy ligero entre celdas del cuerpo
        ("INNERGRID",     (0, 1), (-1, -1), 0.25, C_BLUE_MID),
        ("BOX",           (0, 0), (-1, -1), 0.5,  C_BLUE_MID),
    ]
    # Alineación por columna
    if align_cols:
        align_map = {"L": "LEFT", "C": "CENTER", "R": "RIGHT"}
        for ci, a in enumerate(align_cols):
            if a in align_map:
                style.append(("ALIGN", (ci, 1), (ci, -1), align_map[a]))

    # Filas destacadas al final (totales)
    if highlight_last_n > 0:
        n_rows = len(full_data)
        first_h = n_rows - highlight_last_n
        style.append(("BACKGROUND", (0, first_h), (-1, -1),
                      C_LGRAY))
        style.append(("LINEABOVE",  (0, first_h), (-1, first_h),
                      1.2, C_BLUE))
        style.append(("FONTNAME",   (0, first_h), (-1, -1),
                      _FONT_BODY_B))

    tbl.setStyle(TableStyle(style))
    return tbl


# =============================================================================
# TABLA COMPACTA DE CAPAS — rediseñada (10 columnas en lugar de 14)
# =============================================================================

def _compact_layers_table(layers, styles, CW,
                          C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY):
    """
    Tabla resumen de capas (10 columnas claras y legibles).

    Capa | z_top | z_bot | H_ef | Es | μₛ | F1 | F2 | Iₛ | ΔSᵢ
    """
    from reportlab.platypus import Paragraph

    sMono = styles["mono"]
    sVal  = styles["val_c"]

    headers = ["Capa", "z_top\n(m)", "z_bot\n(m)", "H_ef\n(m)",
               "Es\n(MPa)", "μₛ", "F1", "F2", "Iₛ", "ΔSᵢ\n(mm)"]

    data_rows = []
    for lr in layers:
        ri = lr["res"]
        data_rows.append([
            Paragraph(lr["name"], sMono),
            Paragraph(f"{lr['z_top_ef']:.3f}", sVal),
            Paragraph(f"{lr['z_bot_ef']:.3f}", sVal),
            Paragraph(f"{lr['H_i']:.3f}",      sVal),
            Paragraph(f"{lr['Es']/1000:.1f}",   sVal),
            Paragraph(f"{lr['mu_s']:.3f}",      sVal),
            Paragraph(f"{ri['F1']:.4f}",        sVal),
            Paragraph(f"{ri['F2']:.4f}",        sVal),
            Paragraph(f"{ri['Is']:.4f}",        sVal),
            Paragraph(f"{lr['Se_mm_capa']:.3f}", sVal),
        ])

    fr = [0.16, 0.085, 0.085, 0.085, 0.090, 0.075, 0.090, 0.090, 0.090, 0.105]
    s = sum(fr)
    col_ws = [CW * f / s for f in fr]

    align = ["L", "C", "C", "C", "C", "C", "C", "C", "C", "C"]
    return _table_with_header(
        data_rows, col_ws, styles,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        header_row=headers,
        align_cols=align,
        font_size=7.8,
    )


# =============================================================================
# BLOQUE DE DETALLE POR CAPA  (§5.2)
# =============================================================================

def _layer_detail_block(lr, k, B, B_prime, location, n_lbl, q0,
                        styles, CW, FormulaBox,
                        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY):
    """
    Bloque de detalle Steinbrenner para una capa.
    Estructura:
      • Subtítulo de capa
      • Tabla de parámetros (3 columnas: Parámetro | H_bot | H_top)
      • FormulaBox con sustitución y cálculo de S(H_bot)
      • FormulaBox con sustitución y cálculo de S(H_top) (o aviso)
      • Línea con ΔSₖ destacada
    """
    from reportlab.platypus import Paragraph, Spacer, KeepTogether

    ri    = lr["res"]
    Es_i  = lr["Es"]
    mu_i  = lr["mu_s"]
    H_bot = lr["H_bot"]
    H_top = lr["H_top"]
    S_bot = lr["S_bot_mm"]
    S_top = lr["S_top_mm"]
    Se_i  = lr["Se_mm_capa"]

    sMono = styles["mono"]
    sVal  = styles["val"]
    sValC = styles["val_c"]
    sLbl  = styles["lbl"]
    sSub  = styles["sub"]
    sBody = styles["body"]
    sBodyB = styles["body_b"]

    # Subtítulo
    titulo = Paragraph(
        f"5.2.{k}  Capa {k}: <b>{lr['name']}</b> "
        f"({lr['soil_type']}) — z = {lr['z_top_ef']:.2f}…{lr['z_bot_ef']:.2f} m, "
        f"H_ef = {lr['H_i']:.3f} m",
        sSub)

    # ── Tabla de parámetros Steinbrenner (3 columnas) ────────────────────────
    n_bot = H_bot / B_prime if B_prime > 0 else 0
    n_top = H_top / B_prime if B_prime > 0 else 0

    if abs(mu_i - 0.5) < 0.01:
        is_note = "μₛ = 0.5 → término F2 se anula"
    else:
        is_note = "Iₛ = F1 + [(1−2μₛ)/(1−μₛ)] · F2"

    headers = ["Parámetro", "Virtual INFERIOR (H_bot)", "Virtual SUPERIOR (H_top)"]
    data = [
        [Paragraph("H (m)", sMono),
         Paragraph(f"{H_bot:.4f}", sVal),
         Paragraph("0.0000  (arranca en Df)" if H_top < 1e-4
                   else f"{H_top:.4f}", sValC if H_top < 1e-4 else sVal)],
        [Paragraph(f"n′ = {n_lbl}", sMono),
         Paragraph(f"{n_bot:.4f}", sVal),
         Paragraph("—" if H_top < 1e-4 else f"{n_top:.4f}", sValC)],
        [Paragraph(f"m′ = L/B = {ri['m_prime']:.4f}", sMono),
         Paragraph(f"{ri['m_prime']:.4f}", sVal),
         Paragraph(f"{ri['m_prime']:.4f}", sVal)],
        [Paragraph("F1 (Steinbrenner)", sMono),
         Paragraph(f"{ri['F1']:.6f}", sVal),
         Paragraph("—", sValC)],
        [Paragraph("F2 (Steinbrenner)", sMono),
         Paragraph(f"{ri['F2']:.6f}", sVal),
         Paragraph("—", sValC)],
        [Paragraph(f"Iₛ ({is_note})", sMono),
         Paragraph(f"{ri['Is']:.6f}", sVal),
         Paragraph("—", sValC)],
    ]

    cw_p = [CW * 0.40, CW * 0.30, CW * 0.30]
    tbl_p = _table_with_header(
        data, cw_p, styles,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        header_row=headers,
        align_cols=["L", "R", "R"],
        font_size=8.0,
    )

    # ── FormulaBox 1 — cálculo de S(H_bot) ───────────────────────────────────
    alpha = ri.get("alpha", 4)
    bp    = ri.get("B_prime", B_prime)
    formula_bot_lines = [
        "Cálculo de S(H_bot)",
        "S = q₀ · α · B′ · [(1 − μₛ²) / Eₛ] · Iₛ",
        f"  = {q0:.3f} · {alpha} · {bp:.4f} · [(1 − {mu_i:.3f}²) / {Es_i:.0f}] · {ri['Is']:.6f}",
        f"  = {S_bot:.4f} mm",
    ]
    fb_bot = FormulaBox(formula_bot_lines, CW, lbl_first=True, font_size=8.5)

    # ── FormulaBox 2 — cálculo de S(H_top) ───────────────────────────────────
    if H_top < 1e-4:
        formula_top_lines = [
            "Cálculo de S(H_top)",
            "S(H_top) = 0   (la capa arranca en Df, no hay parte virtual superior)",
        ]
    else:
        # Recalcular Is_top a mano sería complejo; usamos texto descriptivo
        formula_top_lines = [
            "Cálculo de S(H_top)",
            "S = q₀ · α · B′ · [(1 − μₛ²) / Eₛ] · Iₛ(H_top)",
            f"  = {q0:.3f} · {alpha} · {bp:.4f} · [(1 − {mu_i:.3f}²) / {Es_i:.0f}] · Iₛ(H_top)",
            f"  = {S_top:.4f} mm",
        ]
    fb_top = FormulaBox(formula_top_lines, CW, lbl_first=True, font_size=8.5)

    # ── Resultado ΔSₖ ────────────────────────────────────────────────────────
    delta_lines = [
        f"ΔS{k} = S(H_bot) − S(H_top)",
        f"      = {S_bot:.4f} − {S_top:.4f}",
        f"      = {Se_i:.4f} mm",
    ]
    delta_box = FormulaBox(
        [f"Aporte ΔS{k} de la capa {k}"] + delta_lines,
        CW, lbl_first=True, font_size=8.7,
    )

    return KeepTogether([
        titulo,
        Spacer(1, 4),
        tbl_p,
        Spacer(1, 5),
        fb_bot,
        Spacer(1, 4),
        fb_top,
        Spacer(1, 4),
        delta_box,
        Spacer(1, 8),
    ])


# =============================================================================
# HEADER / FOOTER
# =============================================================================

def _build_header_footer(canv, doc, PH, MT, PW, ML, MR, MB,
                         C_BLUE, C_BLUE_MID, C_DARK, C_GRAY,
                         now, footing_id, subtitle,
                         proj_name, user_name, logo_path,
                         page_num_box):
    """Encabezado azul + sub-encabezado de proyecto + pie de página."""
    from reportlab.lib import colors as _rc
    from reportlab.lib.units import cm

    page_num_box[0] += 1
    canv.saveState()

    y_hdr = PH - MT + 0.3 * cm

    # ── Franja azul superior ──────────────────────────────────────────
    canv.setFillColor(C_BLUE)
    canv.rect(ML, y_hdr - 22, PW - ML - MR, 24, fill=1, stroke=0)

    # Logo
    logo_drawn = False
    if logo_path:
        try:
            from reportlab.lib.utils import ImageReader
            _img = ImageReader(logo_path)
            canv.drawImage(_img, ML + 3, y_hdr - 20,
                           width=58, height=20,
                           preserveAspectRatio=True, mask="auto")
            logo_drawn = True
        except Exception:
            pass

    x_left = ML + (66 if logo_drawn else 4)
    canv.setFont(_FONT_BODY_B, 11); canv.setFillColor(_rc.white)
    canv.drawString(x_left, y_hdr - 6, "CimentApp")
    canv.setFont(_FONT_BODY, 6.8)
    canv.setFillColor(_rc.HexColor("#BBDEFB"))
    canv.drawString(x_left, y_hdr - 16, "Software de Diseño Geotécnico")

    canv.setFont(_FONT_BODY_B, 10.5); canv.setFillColor(_rc.white)
    canv.drawCentredString(PW / 2, y_hdr - 6, "MEMORIA DE CÁLCULO")
    canv.setFont(_FONT_BODY, 7.3)
    canv.setFillColor(_rc.HexColor("#BBDEFB"))
    canv.drawCentredString(PW / 2, y_hdr - 16, subtitle)

    canv.setFont(_FONT_BODY, 7); canv.setFillColor(_rc.white)
    canv.drawRightString(PW - MR - 4, y_hdr - 6, now)
    canv.setFont(_FONT_BODY_B, 7.5)
    canv.drawRightString(PW - MR - 4, y_hdr - 16, f"Zapata {footing_id}")

    # ── Sub-encabezado proyecto/proyectista ───────────────────────────
    if proj_name or user_name:
        parts = []
        if proj_name: parts.append(f"Proyecto: {proj_name}")
        if user_name: parts.append(f"Proyectista: {user_name}")
        canv.setFont(_FONT_BODY, 7.2); canv.setFillColor(C_GRAY)
        canv.drawString(ML, y_hdr - 32, "   ·   ".join(parts))

    # ── Pie de página ─────────────────────────────────────────────────
    y_foot = MB - 0.5 * cm
    canv.setStrokeColor(C_BLUE_MID); canv.setLineWidth(0.5)
    canv.line(ML, y_foot + 11, PW - MR, y_foot + 11)
    canv.setFont(_FONT_BODY, 6.8); canv.setFillColor(C_GRAY)
    canv.drawString(ML, y_foot, "CimentApp · Generado automáticamente")
    canv.drawCentredString(PW / 2, y_foot, f"Página {page_num_box[0]}")
    canv.drawRightString(PW - MR, y_foot, now)
    canv.restoreState()


# =============================================================================
# CONSTRUCTOR DEL STORY
# =============================================================================

def _build_story(footing, res, location, use_FR, use_If, CW,
                 styles, HLine, FormulaBox, ResultBox,
                 ExecutiveSummaryBox, SuperposicionDiagram,
                 C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
                 C_GREEN, C_RED, C_ORANGE):
    """Construye el story completo para una zapata."""
    from reportlab.platypus import (Paragraph, Spacer, KeepTogether)

    B        = res["B"];    L  = res["L"];    Df = res["Df"]
    q0       = res["q0"];   layers = res["layers"]
    Se_sum   = res["Se_sum_mm"]
    FR_val   = res["FR"]
    If_val   = res["If"]
    FR_ap    = FR_val if use_FR else 1.0
    If_ap    = If_val if use_If else 1.0
    Se_corr  = round(Se_sum * FR_ap * If_ap, 3)

    if Se_corr <= SE_OK:
        estado = "ok"
    elif Se_corr <= _get_se_warn():
        estado = "warn"
    else:
        estado = "fail"

    alpha_txt = "4 (centro)" if location == "centro" else "1 (esquina)"
    alpha_val = 4 if location == "centro" else 1
    B_prime   = B / 2.0 if location == "centro" else B
    n_lbl     = "H/(B/2)" if location == "centro" else "H/B"

    story = []

    def sec(title, note=""):
        elems = [
            Paragraph(title, styles["sec"]),
            HLine(CW, thickness=1.0, color=C_BLUE),
        ]
        if note:
            elems.append(Paragraph(note, styles["note"]))
        return KeepTogether(elems)

    def sub(title):
        return Paragraph(title, styles["sub"])

    def body(text):
        return Paragraph(text, styles["body"])

    # ═════════════════════════════════════════════════════════════════════
    # §0  RESUMEN EJECUTIVO
    # ═════════════════════════════════════════════════════════════════════
    story.append(sec("0.  RESUMEN EJECUTIVO"))
    story.append(ExecutiveSummaryBox(
        footing_id=footing.node_id,
        footing_name=getattr(footing, "name", ""),
        Se=Se_corr, state=estado,
        B=B, L=L, Df=Df, q0=q0,
        n_layers=res["n_layers"],
        width=CW,
    ))
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        "<i>Método: Janbu, Bjerrum y Kjaernsli (1956), modificado por Bowles "
        "(1987). Superposición virtual de Steinbrenner / Barnes. "
        "Ref: Das (2015), Cap. 5.</i>",
        styles["note"],
    ))
    story.append(Spacer(1, 8))

    # ═════════════════════════════════════════════════════════════════════
    # §1  DATOS DE ENTRADA
    # ═════════════════════════════════════════════════════════════════════
    story.append(sec("1.  DATOS DE ENTRADA"))

    from backend.domain.state import state as _st_pdf_ind
    _q_mode_pdf_ind = getattr(_st_pdf_ind, "q_mode", "calc")
    _q0_desc = ("q_act, sin descuento de esfuerzo geostático (modo P/A)"
                if _q_mode_pdf_ind == "bruto" else
                "q_act − σᵥ₀(Df), incluye NF")
    id_rows = [
        ("Zapata · Nodo",                 f"{footing.node_id}  —  {footing.name}"),
        ("Dimensiones B × L",             f"{B:.3f} m × {L:.3f} m"),
        ("Profundidad de desplante Df",   f"{Df:.3f} m"),
        ("Presión neta aplicada q₀",      f"{q0:.3f} kPa  ({_q0_desc})"),
        ("Punto de cálculo",              f"{location.capitalize()} "
                                          f"(α = {alpha_txt})"),
        ("Semi-ancho efectivo B′",        f"{B_prime:.3f} m"),
        ("Factor de rigidez FR",          f"{'0.93 (activo, Bowles 1987)' if use_FR else '1.00 (inactivo)'}"),
        ("Factor de profundidad If",      f"{If_ap:.4f} "
                                          f"({'Fox 1948' if use_If else 'inactivo'})"),
        ("Capas activas en zona influencia", str(res["n_layers"])),
    ]
    story.append(_params_table(
        id_rows, styles,
        col_widths=[CW * 0.42, CW * 0.58],
        C_WHITE=C_WHITE, C_LGRAY=C_LGRAY,
        C_BLUE=C_BLUE, C_BLUE_MID=C_BLUE_MID,
    ))
    story.append(Spacer(1, 10))

    # ═════════════════════════════════════════════════════════════════════
    # §2  PERFIL DEL SUELO Y ZONA DE INFLUENCIA
    # ═════════════════════════════════════════════════════════════════════
    _crit  = res.get("criterio", "clasico")
    _nB    = res.get("nB", 5.0)
    _thr   = res.get("threshold", 0.10)
    if _crit == "nB":
        _crit_lbl  = f"n·B  (n = {_nB:.1f})"
        _crit_note = (f"La profundidad de influencia se fija como "
                      f"z_inf = {_nB:.1f} · B (criterio empírico, Das usa n=5).")
    elif _crit == "geoestatico":
        _crit_lbl  = f"Geoestático  (α = {_thr*100:.0f}% · σ′ᵥ)"
        _crit_note = (f"La profundidad de influencia se determina donde "
                      f"Δσᵥ = {_thr*100:.0f}% · σᵥ(z) (criterio geoestático). "
                      "El umbral crece con la profundidad.")
    else:
        _crit_lbl  = f"Clásico  (α = {_thr*100:.0f}% · q₀)"
        _crit_note = (f"La profundidad de influencia se determina donde "
                      f"Δσᵥ = {_thr*100:.0f}% · q₀ "
                      "usando la solución de Boussinesq/Fadum analítica.")

    story.append(sec(
        "2.  PERFIL DEL SUELO Y ZONA DE INFLUENCIA",
        note=_crit_note,
    ))

    inf_rows = [
        ("Criterio de zona de afectación",              _crit_lbl),
        ("Profundidad de influencia z_inf (desde Df)",  f"{res['z_inf']:.3f} m"),
        ("Límite absoluto (desde superficie)",          f"{res['z_inf_abs']:.3f} m"),
        ("Capas activas dentro de la zona",            str(res["n_layers"])),
    ]
    story.append(_params_table(
        inf_rows, styles,
        col_widths=[CW * 0.55, CW * 0.45],
        C_WHITE=C_WHITE, C_LGRAY=C_LGRAY,
        C_BLUE=C_BLUE, C_BLUE_MID=C_BLUE_MID,
    ))
    story.append(Spacer(1, 8))

    # Tabla del perfil activo
    from reportlab.platypus import Paragraph
    sMono = styles["mono"]; sValC = styles["val_c"]
    prof_data = []
    for lr in layers:
        trunc = "Sí (*)" if lr["truncada"] else "No"
        prof_data.append([
            Paragraph(lr["name"], sMono),
            Paragraph(f"{lr['z_top_ef']:.3f}", sValC),
            Paragraph(f"{lr['z_bot_ef']:.3f}", sValC),
            Paragraph(f"{lr['H_i']:.3f}", sValC),
            Paragraph(f"{lr['Es']/1000:.1f}", sValC),
            Paragraph(f"{lr['mu_s']:.3f}", sValC),
            Paragraph(trunc, sValC),
        ])

    cw_prof = [CW * f for f in [0.24, 0.11, 0.11, 0.11, 0.13, 0.10, 0.20]]
    story.append(_table_with_header(
        prof_data, cw_prof, styles,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        header_row=["Capa", "z_top (m)", "z_bot (m)",
                    "H_ef (m)", "Es (MPa)", "μₛ", "Truncada"],
        align_cols=["L", "C", "C", "C", "C", "C", "C"],
        font_size=8.0,
    ))

    if any(lr["truncada"] for lr in layers):
        story.append(Spacer(1, 2))
        story.append(Paragraph(
            "(*) La capa se truncó al límite de la zona de influencia.",
            styles["note"]))

    story.append(Spacer(1, 10))

    # ═════════════════════════════════════════════════════════════════════
    # §3  FORMULACIÓN GENERAL
    # ═════════════════════════════════════════════════════════════════════
    story.append(sec("3.  FORMULACIÓN GENERAL — SUPERPOSICIÓN VIRTUAL"))

    story.append(sub("3.1  Ecuación principal"))
    story.append(FormulaBox([
        "Sₑ = FR · If · Σ ΔSᵢ",
        "   = FR · If · Σ [ S(H_botᵢ, Eᵢ) − S(H_topᵢ, Eᵢ) ]",
    ], CW, font_size=9.5))
    story.append(Spacer(1, 4))

    story.append(sub("3.2  Asentamiento de un estrato virtual (Steinbrenner 1934 / Barnes 1995)"))
    story.append(FormulaBox([
        "S(H, Eᵢ) = q₀ · α · B′ · [(1 − μₛ²) / Eₛ] · Iₛ",
        "Iₛ = F1 + [(1 − 2μₛ) / (1 − μₛ)] · F2",
        f"α = {alpha_val}  ({'centro' if location == 'centro' else 'esquina'})    "
        f"B′ = {B_prime:.3f} m",
    ], CW, font_size=9.5))
    story.append(Spacer(1, 4))

    story.append(sub("3.3  Funciones de Steinbrenner"))
    story.append(FormulaBox([
        "F1 = (1/π) · (A0 + A1)",
        "F2 = (n′ / 2π) · arctan(A2)",
        f"m′ = L / B          n′ = H / B′  (= {n_lbl})",
    ], CW, font_size=9.5))
    story.append(Spacer(1, 4))

    story.append(sub("3.4  Principio de superposición virtual"))
    story.append(FormulaBox([
        "ΔSᵢ = S(H_botᵢ, Eᵢ) − S(H_topᵢ, Eᵢ)",
    ], CW, font_size=9.5))
    story.append(body(
        "Donde <b>H_botᵢ</b> es la distancia desde Df hasta el fondo de la "
        "capa i, y <b>H_topᵢ</b> es la distancia desde Df hasta la cima de "
        "la capa i. Para la primera capa que arranca en Df se tiene "
        "H_top = 0, por lo que S(H_top) = 0."))
    story.append(Spacer(1, 10))

    # ═════════════════════════════════════════════════════════════════════
    # §4  DIAGRAMA DE SUPERPOSICIÓN VIRTUAL
    # ═════════════════════════════════════════════════════════════════════
    story.append(sec(
        "4.  DIAGRAMA DE SUPERPOSICIÓN VIRTUAL DE ESTRATOS",
        note=("Cada bloque representa la contribución de una capa al "
              "asentamiento elástico. ΔSᵢ = S(H_bot) − S(H_top) usando la "
              "formulación de Steinbrenner."),
    ))
    story.append(Spacer(1, 4))
    story.append(SuperposicionDiagram(
        layers=layers, B=B, L=L, Df=Df, q0=q0,
        location=location,
        Se_sum=Se_sum, FR_ap=FR_ap, If_ap=If_ap, Se_corr=Se_corr,
        width=CW, height=240,
    ))
    story.append(Spacer(1, 10))

    # ═════════════════════════════════════════════════════════════════════
    # §5  DESARROLLO DEL CÁLCULO POR CAPA
    # ═════════════════════════════════════════════════════════════════════
    story.append(sec(
        "5.  DESARROLLO DEL CÁLCULO POR CAPA",
        note=(f"m′ = L/B  ·  n′ = {n_lbl}  ·  Iₛ = F1 + [(1−2μₛ)/(1−μₛ)] · F2  "
              f"·  ΔS = q₀ · α · B′ · (1−μₛ²)/Eₛ · Iₛ"),
    ))

    story.append(sub("5.1  Tabla resumen de parámetros y aporte por capa"))
    story.append(_compact_layers_table(
        layers, styles, CW,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
    ))
    story.append(Spacer(1, 8))

    story.append(sub("5.2  Detalle del cálculo por capa (Steinbrenner)"))
    for k, lr in enumerate(layers, 1):
        story.append(_layer_detail_block(
            lr, k, B, B_prime, location, n_lbl, q0,
            styles, CW, FormulaBox,
            C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        ))

    # ═════════════════════════════════════════════════════════════════════
    # §6  FACTORES DE CORRECCIÓN
    # ═════════════════════════════════════════════════════════════════════
    story.append(sec(
        "6.  FACTORES DE CORRECCIÓN",
        note=("FR = 0.93: factor de rigidez de Bowles (1987) para "
              "cimentaciones rígidas. If: factor de profundidad de Fox "
              "(1948), corrige el asentamiento por efecto del desplante."),
    ))

    mu_rep_v  = res.get("mu_rep",    0.3)
    Df_over_B = res.get("Df_over_B", Df / B if B > 0 else 0)
    B_over_L  = res.get("B_over_L",  B / L  if L > 0 else 1)

    sMono = styles["mono"]; sValC = styles["val_c"]
    corr_data = [
        [Paragraph("FR", sMono),
         Paragraph("Rigidez (Bowles 1987) — cimentación rígida", sMono),
         Paragraph("0.9300", sValC),
         Paragraph("Activo" if use_FR else "Inactivo",
                   styles["ok"] if use_FR else styles["lbl"])],
        [Paragraph("If", sMono),
         Paragraph(f"Profundidad (Fox 1948) — μ_rep = {mu_rep_v:.3f}, "
                   f"Df/B = {Df_over_B:.3f}, B/L = {B_over_L:.3f}", sMono),
         Paragraph(f"{If_val:.4f}", sValC),
         Paragraph("Activo" if use_If else "Inactivo",
                   styles["ok"] if use_If else styles["lbl"])],
    ]
    cw_corr = [CW * 0.10, CW * 0.58, CW * 0.14, CW * 0.18]
    story.append(_table_with_header(
        corr_data, cw_corr, styles,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        header_row=["Factor", "Descripción", "Valor", "Aplicado"],
        align_cols=["C", "L", "C", "C"],
        font_size=8.2,
    ))
    story.append(Spacer(1, 10))

    # ═════════════════════════════════════════════════════════════════════
    # §7  ACUMULACIÓN Y RESULTADO FINAL
    # ═════════════════════════════════════════════════════════════════════
    story.append(sec("7.  ACUMULACIÓN Y RESULTADO FINAL"))

    acum_data = [
        [Paragraph("Σ ΔSᵢ  (sin correcciones)", sMono),
         Paragraph(f"{Se_sum:.4f} mm", styles["val"]),
         Paragraph("Suma directa por superposición virtual", sMono)],
        [Paragraph(f"× FR = {FR_ap:.4f}  ({'activo' if use_FR else 'inactivo'})",
                   sMono),
         Paragraph(f"{Se_sum * FR_ap:.4f} mm", styles["val"]),
         Paragraph("Factor de rigidez de Bowles (1987)", sMono)],
        [Paragraph(f"× If = {If_ap:.4f}  ({'activo' if use_If else 'inactivo'})",
                   sMono),
         Paragraph(f"{Se_corr:.4f} mm", styles["val"]),
         Paragraph("Factor de profundidad de Fox (1948)", sMono)],
        [Paragraph("Sₑ inmediato TOTAL", styles["body_b"]),
         Paragraph(f"{Se_corr:.3f} mm", styles["val"]),
         Paragraph("Resultado final de diseño", styles["body_b"])],
    ]
    cw_acum = [CW * 0.40, CW * 0.20, CW * 0.40]
    story.append(_table_with_header(
        acum_data, cw_acum, styles,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        header_row=["Concepto", "Valor", "Observación"],
        align_cols=["L", "R", "L"],
        font_size=8.2,
        highlight_last_n=1,
    ))
    story.append(Spacer(1, 8))

    # Caja de resultado tricolor
    mark_txt = {
        "ok":   f"CUMPLE  ·  Sₑ = {Se_corr:.3f} mm  ≤  {SE_OK:.0f} mm  (límite tolerable)",
        "warn": f"ADVERTENCIA  ·  {SE_OK:.0f} mm  <  Sₑ = {Se_corr:.3f} mm  ≤  {_get_se_warn():.0f} mm",
        "fail": f"EXCEDE LÍMITE  ·  Sₑ = {Se_corr:.3f} mm  >  {_get_se_warn():.0f} mm",
    }[estado]

    story.append(ResultBox([
        mark_txt,
        f"FR = {FR_ap:.4f}     If = {If_ap:.4f}     Σ ΔSᵢ = {Se_sum:.4f} mm",
        f"Sₑ = FR · If · Σ ΔSᵢ = {Se_corr:.3f} mm",
    ], CW, state=estado))
    story.append(Spacer(1, 10))

    # ═════════════════════════════════════════════════════════════════════
    # §8  VERIFICACIÓN NORMATIVA
    # ═════════════════════════════════════════════════════════════════════
    story.append(sec("8.  VERIFICACIÓN NORMATIVA"))

    state_ok   = "CUMPLE" if Se_corr <= SE_OK   else "NO CUMPLE"
    state_warn = "CUMPLE" if Se_corr <= _get_se_warn() else "EXCEDE"

    norm_data = [
        [Paragraph("Asentamiento tolerable típico (NSR-10 / ACI 318)", sMono),
         Paragraph(f"≤ {SE_OK:.0f}", sValC),
         Paragraph(f"{Se_corr:.3f}", sValC),
         Paragraph(state_ok,
                   styles["ok"] if Se_corr <= SE_OK else styles["fail"])],
        [Paragraph("Asentamiento admisible máximo (Das 2015, estructuras)", sMono),
         Paragraph(f"≤ {_get_se_warn():.0f}", sValC),
         Paragraph(f"{Se_corr:.3f}", sValC),
         Paragraph(state_warn,
                   styles["ok"] if Se_corr <= _get_se_warn() else styles["fail"])],
    ]
    cw_norm = [CW * 0.50, CW * 0.14, CW * 0.18, CW * 0.18]
    story.append(_table_with_header(
        norm_data, cw_norm, styles,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        header_row=["Criterio", "Límite (mm)", "Sₑ calculado (mm)", "Estado"],
        align_cols=["L", "C", "C", "C"],
        font_size=8.2,
    ))
    story.append(Spacer(1, 6))

    # Párrafo de interpretación
    if estado == "ok":
        interp = (
            f"<b>Interpretación:</b> El asentamiento inmediato calculado "
            f"({Se_corr:.3f} mm) es inferior al límite tolerable de "
            f"{SE_OK:.0f} mm. La cimentación presenta un comportamiento "
            f"satisfactorio bajo la carga aplicada.")
    elif estado == "warn":
        interp = (
            f"<b>Interpretación:</b> El asentamiento inmediato "
            f"({Se_corr:.3f} mm) supera el límite tolerable de "
            f"{SE_OK:.0f} mm pero es inferior al máximo admisible de "
            f"{_get_se_warn():.0f} mm. Se recomienda revisar los módulos elásticos "
            f"de los estratos o reducir la presión de contacto.")
    else:
        interp = (
            f"<b>Interpretación:</b> El asentamiento inmediato "
            f"({Se_corr:.3f} mm) excede el límite máximo admisible de "
            f"{_get_se_warn():.0f} mm. Se requiere redimensionar la cimentación "
            f"o mejorar el suelo de fundación.")

    story.append(Paragraph(interp, styles["body"]))
    story.append(Spacer(1, 10))

    # ═════════════════════════════════════════════════════════════════════
    # §9  REFERENCIAS
    # ═════════════════════════════════════════════════════════════════════
    story.append(HLine(CW, thickness=0.4))
    story.append(Spacer(1, 2))
    story.append(Paragraph(
        "<b>Referencias bibliográficas</b>",
        styles["sub"]))
    story.append(Paragraph(
        "Das, B.M. (2015). <i>Principles of Foundation Engineering</i>, "
        "8.ª ed. Cengage Learning, Cap. 5.",
        styles["ref"]))
    story.append(Paragraph(
        "Bowles, J.E. (1987). <i>Elastic Foundation Settlements on Sand "
        "Deposits</i>. Journal of Geotechnical and Geoenvironmental "
        "Engineering, ASCE.",
        styles["ref"]))
    story.append(Paragraph(
        "Fox, E.N. (1948). <i>The mean elastic settlement of a uniformly "
        "loaded area at a depth below the ground surface</i>. Proc. 2nd "
        "ICSMFE, Rotterdam.",
        styles["ref"]))
    story.append(Paragraph(
        "Steinbrenner, W. (1934). <i>Tafeln zur Setzungsberechnung</i>. "
        "Die Strasse, Berlín.",
        styles["ref"]))
    story.append(Paragraph(
        "Janbu, N., Bjerrum, L. & Kjaernsli, B. (1956). <i>Veiledning ved "
        "løsning av fundamenteringsoppgaver</i>. Norwegian Geotechnical "
        "Institute, Publ. No. 16.",
        styles["ref"]))
    story.append(Spacer(1, 4))

    return story


# =============================================================================
# API PÚBLICA
# =============================================================================

def _get_colors(theme):
    """Construye los colores reportlab desde el tema activo."""
    from reportlab.lib import colors
    C_BLUE      = colors.HexColor(theme.get("pdf_primary",      "#1565C0"))
    C_BLUE_LITE = colors.HexColor(theme.get("pdf_primary_lite", "#E3F0FF"))
    C_BLUE_MID  = colors.HexColor(theme.get("pdf_primary_mid",  "#90B8E8"))
    C_DARK      = colors.HexColor("#1A1A1A")
    C_GRAY      = colors.HexColor("#666666")
    # Para bandas alternas usamos un azul muy suave (no gris)
    C_LGRAY     = colors.HexColor(theme.get("pdf_primary_lite", "#F4F6FA"))
    C_GREEN     = colors.HexColor(theme.get("pdf_ok",   "#1B5E20"))
    C_RED       = colors.HexColor(theme.get("pdf_fail", "#B71C1C"))
    C_ORANGE    = colors.HexColor("#E65100")
    C_WHITE     = colors.white
    C_GREEN_LT  = colors.HexColor("#E8F5E9")
    C_RED_LT    = colors.HexColor("#FFEBEE")
    C_ORANGE_LT = colors.HexColor("#FFF8E1")
    return dict(
        C_BLUE=C_BLUE, C_BLUE_LITE=C_BLUE_LITE, C_BLUE_MID=C_BLUE_MID,
        C_DARK=C_DARK, C_GRAY=C_GRAY, C_LGRAY=C_LGRAY,
        C_GREEN=C_GREEN, C_RED=C_RED, C_ORANGE=C_ORANGE,
        C_WHITE=C_WHITE, C_GREEN_LT=C_GREEN_LT,
        C_RED_LT=C_RED_LT, C_ORANGE_LT=C_ORANGE_LT,
    )


def _get_theme():
    try:
        from backend.theme import get_active_theme as _gat
        return _gat()
    except Exception:
        return {}


def _get_project_info():
    try:
        from backend.domain.state import state as _s
        return (getattr(_s, "project_name", "") or "",
                getattr(_s, "user_name",    "") or "",
                getattr(_s, "logo_path",    "") or "")
    except Exception:
        return "", "", ""


# =============================================================================
# PORTADA E ÍNDICE PARA MODO "ALL"
# =============================================================================

def _build_cover_page(results, location, use_FR, use_If,
                      proj_name, user_name, now, CW,
                      styles, HLine, ResultBox,
                      C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
                      C_GREEN, C_RED, C_ORANGE):
    """
    Página de portada con índice de zapatas y veredicto general.
    """
    from reportlab.platypus import (Paragraph, Spacer, KeepTogether,
                                     PageBreak)

    cover = []

    # Título
    cover.append(Spacer(1, 30))
    cover.append(Paragraph(
        '<para alignment="center"><font size="18" color="#1565C0">'
        '<b>MEMORIA DE CÁLCULO</b></font></para>',
        styles["body"]))
    cover.append(Spacer(1, 6))
    cover.append(Paragraph(
        '<para alignment="center"><font size="13" color="#1565C0">'
        'Asentamiento Elástico Inmediato</font></para>',
        styles["body"]))
    cover.append(Spacer(1, 4))
    cover.append(Paragraph(
        f'<para alignment="center"><font size="10" color="#666666">'
        f'Reporte consolidado · {len(results)} zapata(s)</font></para>',
        styles["body"]))
    cover.append(Spacer(1, 20))
    cover.append(HLine(CW, thickness=1.2, color=C_BLUE))
    cover.append(Spacer(1, 14))

    # Datos del proyecto
    proj_rows = [
        ("Proyecto",     proj_name or "—"),
        ("Proyectista",  user_name or "—"),
        ("Fecha de generación", now),
        ("Punto de cálculo", location.capitalize()),
        ("Factor de rigidez FR",   "Activo (0.93)" if use_FR else "Inactivo"),
        ("Factor de profundidad If", "Activo (Fox 1948)" if use_If else "Inactivo"),
        ("Total de zapatas analizadas", str(len(results))),
    ]
    cover.append(_params_table(
        proj_rows, styles,
        col_widths=[CW * 0.40, CW * 0.60],
        C_WHITE=C_WHITE, C_LGRAY=C_LGRAY,
        C_BLUE=C_BLUE, C_BLUE_MID=C_BLUE_MID,
    ))
    cover.append(Spacer(1, 16))

    # Índice resumen de todas las zapatas
    cover.append(Paragraph(
        '<font color="#1565C0"><b>Índice de zapatas analizadas</b></font>',
        styles["sub"]))
    cover.append(HLine(CW, thickness=0.6, color=C_BLUE))
    cover.append(Spacer(1, 4))

    sMono = styles["mono"]; sValC = styles["val_c"]
    idx_data = []
    n_ok = 0; n_warn = 0; n_fail = 0
    for r in results:
        ft  = r["footing"]
        rs  = r["res"]
        FR_ap = rs["FR"] if use_FR else 1.0
        If_ap = rs["If"] if use_If else 1.0
        Se_c  = round(rs["Se_sum_mm"] * FR_ap * If_ap, 3)
        if Se_c <= SE_OK:
            estado_lbl = "CUMPLE"
            est_style  = styles["ok"]
            n_ok += 1
        elif Se_c <= _get_se_warn():
            estado_lbl = "ADVERT."
            est_style  = styles["warn"]
            n_warn += 1
        else:
            estado_lbl = "EXCEDE"
            est_style  = styles["fail"]
            n_fail += 1
        idx_data.append([
            Paragraph(str(ft.node_id), sMono),
            Paragraph(getattr(ft, "name", "") or "—", sMono),
            Paragraph(f"{rs['B']:.2f} × {rs['L']:.2f}", sValC),
            Paragraph(f"{rs['Df']:.2f}", sValC),
            Paragraph(f"{rs['q0']:.1f}", sValC),
            Paragraph(f"{Se_c:.2f}", sValC),
            Paragraph(estado_lbl, est_style),
        ])

    cw_idx = [CW * f for f in [0.10, 0.20, 0.16, 0.10, 0.13, 0.13, 0.18]]
    cover.append(_table_with_header(
        idx_data, cw_idx, styles,
        C_BLUE, C_BLUE_MID, C_WHITE, C_LGRAY,
        header_row=["Nodo", "Nombre", "B × L (m)",
                    "Df (m)", "q₀ (kPa)", "Sₑ (mm)", "Estado"],
        align_cols=["C", "L", "C", "C", "C", "C", "C"],
        font_size=8.0,
    ))
    cover.append(Spacer(1, 14))

    # Resumen agregado
    if n_fail > 0:
        ag_state = "fail"
        ag_msg   = (f"{n_fail} zapata(s) exceden el límite máximo. "
                    "Se requiere revisión.")
    elif n_warn > 0:
        ag_state = "warn"
        ag_msg   = (f"{n_warn} zapata(s) en zona de advertencia (≤ "
                    f"{_get_se_warn():.0f} mm pero > {SE_OK:.0f} mm).")
    else:
        ag_state = "ok"
        ag_msg   = (f"Las {n_ok} zapatas analizadas cumplen el límite "
                    f"tolerable de {SE_OK:.0f} mm.")

    cover.append(ResultBox([
        f"RESUMEN GLOBAL — {len(results)} zapata(s) analizadas",
        f"Cumplen: {n_ok}     ·     Advertencia: {n_warn}     ·     Exceden: {n_fail}",
        ag_msg,
    ], CW, state=ag_state))

    cover.append(PageBreak())
    return cover


# =============================================================================
# EXPORT — UNA ZAPATA
# =============================================================================

def export_pdf_asentamiento(footing, res, location,
                             use_FR, use_If, filepath):
    """
    Genera el PDF de memoria de asentamiento elástico para UNA zapata.
    """
    try:
        from reportlab.lib.pagesizes   import A4
        from reportlab.lib.units       import cm
        from reportlab.platypus        import SimpleDocTemplate
    except ImportError:
        raise ImportError(
            "reportlab no instalado. Ejecute: pip install reportlab")

    _register_unicode_fonts()

    now        = datetime.now().strftime("%d/%m/%Y  %H:%M")
    theme      = _get_theme()
    col        = _get_colors(theme)
    proj, user, logo = _get_project_info()

    PW, PH = A4
    ML = MR = 2.0 * cm
    MT = 2.5 * cm
    MB = 2.2 * cm
    CW = PW - ML - MR

    styles = _build_styles(
        col["C_BLUE"],  col["C_BLUE_MID"], col["C_DARK"],  col["C_GRAY"],
        col["C_GREEN"], col["C_RED"],       col["C_ORANGE"],col["C_WHITE"],
        col["C_LGRAY"],
    )
    (HLine, FormulaBox, ResultBox,
     ExecBox, SuperDiag) = _make_flowables(
        col["C_BLUE"],     col["C_BLUE_LITE"], col["C_BLUE_MID"],
        col["C_DARK"],     col["C_GRAY"],
        col["C_GREEN"],    col["C_RED"],       col["C_ORANGE"],
        col["C_WHITE"],
        col["C_GREEN_LT"], col["C_RED_LT"],    col["C_ORANGE_LT"],
    )

    story = _build_story(
        footing, res, location, use_FR, use_If, CW,
        styles, HLine, FormulaBox, ResultBox, ExecBox, SuperDiag,
        col["C_BLUE"], col["C_BLUE_MID"],
        col["C_WHITE"], col["C_LGRAY"],
        col["C_GREEN"], col["C_RED"], col["C_ORANGE"],
    )

    page_num = [0]
    subtitle = "Asentamiento Elástico Inmediato — Zapata Superficial"

    def _hf(canv, doc):
        _build_header_footer(
            canv, doc, PH, MT, PW, ML, MR, MB,
            col["C_BLUE"], col["C_BLUE_MID"], col["C_DARK"], col["C_GRAY"],
            now, footing.node_id, subtitle, proj, user, logo, page_num,
        )

    doc = SimpleDocTemplate(
        filepath, pagesize=A4,
        leftMargin=ML, rightMargin=MR,
        topMargin=MT + 1.2 * cm, bottomMargin=MB + 0.6 * cm,
    )
    doc.build(story, onFirstPage=_hf, onLaterPages=_hf)


# =============================================================================
# EXPORT — TODAS LAS ZAPATAS
# =============================================================================

def export_pdf_asentamiento_all(results, location,
                                 use_FR, use_If, filepath):
    """
    Genera un único PDF con la memoria de asentamiento de TODAS las zapatas.
    Estructura:
      • Página 1: portada con índice y resumen global
      • Páginas siguientes: una memoria completa por cada zapata
    """
    if not results:
        raise ValueError("No hay resultados para exportar.")

    try:
        from reportlab.lib.pagesizes   import A4
        from reportlab.lib.units       import cm
        from reportlab.platypus        import SimpleDocTemplate, PageBreak
    except ImportError:
        raise ImportError(
            "reportlab no instalado. Ejecute: pip install reportlab")

    _register_unicode_fonts()

    now        = datetime.now().strftime("%d/%m/%Y  %H:%M")
    theme      = _get_theme()
    col        = _get_colors(theme)
    proj, user, logo = _get_project_info()

    PW, PH = A4
    ML = MR = 2.0 * cm
    MT = 2.5 * cm
    MB = 2.2 * cm
    CW = PW - ML - MR

    styles = _build_styles(
        col["C_BLUE"],  col["C_BLUE_MID"], col["C_DARK"],  col["C_GRAY"],
        col["C_GREEN"], col["C_RED"],       col["C_ORANGE"],col["C_WHITE"],
        col["C_LGRAY"],
    )
    (HLine, FormulaBox, ResultBox,
     ExecBox, SuperDiag) = _make_flowables(
        col["C_BLUE"],     col["C_BLUE_LITE"], col["C_BLUE_MID"],
        col["C_DARK"],     col["C_GRAY"],
        col["C_GREEN"],    col["C_RED"],       col["C_ORANGE"],
        col["C_WHITE"],
        col["C_GREEN_LT"], col["C_RED_LT"],    col["C_ORANGE_LT"],
    )

    # full_story se construye más abajo, después de definir SetFootingMarker
    # un BaseDocTemplate con un flowable "marker" invisible al inicio de
    # cada zapata que actualiza una variable mutable. El callback _hf lee
    # esta variable al dibujar cada página.
    from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame,
                                     Flowable as _Fl)
    from reportlab.pdfgen import canvas as _canvasmod

    class SetFootingMarker(_Fl):
        """Flowable invisible que marca el inicio de la sección de una zapata."""
        def __init__(self, footing_id):
            super().__init__()
            self.footing_id = footing_id
            self.height = 0
            self.width  = 0
        def wrap(self, *args):
            return (0, 0)
        def draw(self):
            # Registra en el canvas actual qué zapata corresponde a esta página
            try:
                pg = self.canv.getPageNumber()
                # Acceso a la lista compartida vía atributo del canvas
                if hasattr(self.canv, "_footing_per_page"):
                    self.canv._footing_per_page[pg] = self.footing_id
            except Exception:
                pass

    # Construcción del story:
    full_story = []
    full_story.extend(_build_cover_page(
        results, location, use_FR, use_If,
        proj, user, now, CW,
        styles, HLine, ResultBox,
        col["C_BLUE"], col["C_BLUE_MID"],
        col["C_WHITE"], col["C_LGRAY"],
        col["C_GREEN"], col["C_RED"], col["C_ORANGE"],
    ))

    for i, r in enumerate(results):
        ft  = r["footing"]
        res = r["res"]
        # Marker al inicio del bloque de la zapata (justo después del PageBreak
        # de la portada o de la zapata anterior)
        full_story.append(SetFootingMarker(str(ft.node_id)))
        zapata_story = _build_story(
            ft, res, location, use_FR, use_If, CW,
            styles, HLine, FormulaBox, ResultBox, ExecBox, SuperDiag,
            col["C_BLUE"], col["C_BLUE_MID"],
            col["C_WHITE"], col["C_LGRAY"],
            col["C_GREEN"], col["C_RED"], col["C_ORANGE"],
        )
        full_story.extend(zapata_story)
        if i < len(results) - 1:
            full_story.append(PageBreak())

    subtitle  = (f"Asentamiento Elástico Inmediato — "
                 f"Reporte consolidado ({len(results)} zapatas)")

    # Canvasmaker que aplaza el dibujado de header/footer hasta que
    # conocemos el mapeo página→zapata. Acumula todas las páginas en
    # memoria y las re-emite al final con el header correcto.
    class _DeferredHeaderCanvas(_canvasmod.Canvas):
        # Diccionario compartido entre todas las instancias de esta clase
        # (ReportLab puede crear varias durante el build).
        _footing_per_page_class = {}

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []
            # Compartido por referencia con la clase
            self._footing_per_page = self._footing_per_page_class

        def showPage(self):
            # Guardamos el estado de la página actual sin emitirla
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            # Ahora ya conocemos _footing_per_page completo. Re-emitimos
            # cada página dibujando el header correcto.
            total_pages = len(self._saved_page_states)
            for idx, state in enumerate(self._saved_page_states, start=1):
                self.__dict__.update(state)
                # ID para esta página: si no hay marker aún, es la portada
                hdr_id = self._footing_per_page.get(idx, None)
                if hdr_id is None:
                    # Heredamos el ID de la página anterior si existe
                    for j in range(idx - 1, 0, -1):
                        if j in self._footing_per_page:
                            hdr_id = self._footing_per_page[j]
                            break
                if hdr_id is None:
                    hdr_id = "Índice"
                # Dibujar el header (page_num implícito = idx)
                page_num_local = [idx - 1]  # _build_header_footer hace +=1
                _build_header_footer(
                    self, None, PH, MT, PW, ML, MR, MB,
                    col["C_BLUE"], col["C_BLUE_MID"], col["C_DARK"], col["C_GRAY"],
                    now, hdr_id, subtitle, proj, user, logo, page_num_local,
                )
                _canvasmod.Canvas.showPage(self)
            _canvasmod.Canvas.save(self)

    # Reset del diccionario por si se llama varias veces
    _DeferredHeaderCanvas._footing_per_page_class = {}

    frame = Frame(
        ML, MB,
        PW - ML - MR,
        PH - (MT + 1.2 * cm) - (MB + 0.6 * cm),
        leftPadding=0, rightPadding=0,
        topPadding=0, bottomPadding=0,
        showBoundary=0,
    )
    doc = BaseDocTemplate(
        filepath, pagesize=A4,
        leftMargin=ML, rightMargin=MR,
        topMargin=MT + 1.2 * cm, bottomMargin=MB + 0.6 * cm,
    )
    # PageTemplate sin onPage (el header lo dibujamos en el canvasmaker
    # de forma diferida, una vez conocemos el mapeo página→zapata)
    doc.addPageTemplates([
        PageTemplate(id="main", frames=[frame]),
    ])
    doc.build(full_story, canvasmaker=_DeferredHeaderCanvas)
