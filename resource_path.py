"""
resource_path.py — CimentApp
Resuelve rutas de assets correctamente tanto en desarrollo (.py)
como empaquetado como ejecutable (.exe con PyInstaller).
"""
import sys
import os


def resource_path(relative_path: str) -> str:
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative_path)
