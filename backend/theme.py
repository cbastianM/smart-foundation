"""Valores de tema compartidos por la interfaz y los informes."""

from __future__ import annotations

from backend.domain.state import state

DEFAULT_THEME: dict[str, str] = {
    "ui_bg": "#F5F7FA",
    "ui_bg_side": "#ECEFF4",
    "ui_bg_panel": "#FFFFFF",
    "ui_accent": "#1565C0",
    "pdf_primary": "#1565C0",
    "pdf_primary_mid": "#90B8E8",
    "pdf_primary_lite": "#E3F0FF",
    "pdf_ok": "#1B5E20",
    "pdf_warn": "#E65100",
    "pdf_fail": "#B71C1C",
}


def get_active_theme() -> dict[str, str]:
    """Devuelve el tema guardado en el proyecto o una copia del tema base."""
    active = getattr(state, "active_theme", None)
    if isinstance(active, dict) and "pdf_primary" in active:
        return active
    return DEFAULT_THEME.copy()
