"""
config_helpers.py — Funciones auxiliares para acceder a la configuración
del proyecto desde cualquier módulo.

Uso en memorias PDF:
    from backend.reports.config_helpers import get_pdf_header_info
    info = get_pdf_header_info()
    # info["project_name"], info["user_name"], info["logo_path"]
"""
from __future__ import annotations
import os


def get_pdf_header_info() -> dict:
    """
    Retorna los datos del proyecto para el encabezado de las memorias PDF.
    Lee desde state si está disponible; si no, retorna valores vacíos.
    """
    try:
        from backend.domain.state import state
        return {
            "project_name": getattr(state, "project_name", "") or "",
            "user_name":    getattr(state, "user_name",    "") or "",
            "logo_path":    getattr(state, "logo_path",    "") or "",
        }
    except Exception:
        return {"project_name": "", "user_name": "", "logo_path": ""}


def get_logo_image_data() -> tuple[bytes | None, str]:
    """
    Retorna (bytes_imagen, extension) del logo configurado, o (None, "").
    Listo para usar con reportlab ImageReader.
    """
    info = get_pdf_header_info()
    path = info["logo_path"]
    if not path or not os.path.isfile(path):
        return None, ""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    try:
        with open(path, "rb") as f:
            return f.read(), ext
    except Exception:
        return None, ""


def build_pdf_header_lines(Df: float, Nf: float, fecha: str) -> list[str]:
    """
    Retorna lista de strings para el sub-encabezado de las memorias PDF.
    Incluye proyecto, proyectista, Df, NF y fecha.
    """
    info = get_pdf_header_info()
    lines = []
    if info["project_name"]:
        lines.append(f"Proyecto: {info['project_name']}")
    if info["user_name"]:
        lines.append(f"Proyectista: {info['user_name']}")
    nf_txt = "Sin NF" if Nf >= 9000 else f"{Nf:.2f} m"
    lines.append(f"Df = {Df:.2f} m  |  NF = {nf_txt}  |  Fecha: {fecha}")
    return lines


# ── Serialización en proyecto.py ────────────────────────────────────────────
# En proyecto.py, agregar en save_project():
#
#   data["config"] = {
#       "project_name": state.project_name,
#       "user_name":    state.user_name,
#       "logo_path":    state.logo_path,
#       "theme_bg":     state.theme_bg,
#       "theme_bg_side":  state.theme_bg_side,
#       "theme_bg_panel": state.theme_bg_panel,
#   }
#
# En apply_to_state():
#
#   cfg = data.get("config", {})
#   state.project_name    = cfg.get("project_name", "")
#   state.user_name       = cfg.get("user_name", "")
#   state.logo_path       = cfg.get("logo_path", "")
#   state.theme_bg        = cfg.get("theme_bg",       "#F5F7FA")
#   state.theme_bg_side   = cfg.get("theme_bg_side",  "#ECEFF4")
#   state.theme_bg_panel  = cfg.get("theme_bg_panel", "#FFFFFF")
#
#   # Aplicar colores al módulo ui_widgets
#   import ui_widgets as _uw
#   _uw.BG       = state.theme_bg
#   _uw.BG_SIDE  = state.theme_bg_side
#   _uw.BG_PANEL = state.theme_bg_panel
