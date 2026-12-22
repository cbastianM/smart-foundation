"""Prepara la versión para Netlify, donde los cálculos corren en el navegador.

    python tools/build_netlify.py

1. Empaqueta el código de cálculo en frontend/web/py/backend.zip.
2. Arma la carpeta dist_netlify/, que es lo único que se publica.
"""
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "frontend" / "web"
BACKEND = ROOT / "backend"
DIST = ROOT / "dist_netlify"
# La web no genera las memorias PDF ni arranca un servidor.
SKIPPED = {"reports", "__pycache__"}
SKIPPED_FILES = {"server.py"}


def pack_backend() -> int:
    files = sorted(
        path for path in BACKEND.rglob("*.py")
        if not SKIPPED & set(path.relative_to(BACKEND).parts) and path.name not in SKIPPED_FILES
    )
    with zipfile.ZipFile(WEB / "py" / "backend.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
    return len(files)


def build_site() -> None:
    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(WEB, DIST / "static", ignore=shutil.ignore_patterns("__pycache__", "index.html"))
    page = (WEB / "index.html").read_text(encoding="utf-8")
    marker = '<meta charset="utf-8">'
    if marker not in page:
        raise SystemExit("index.html cambió: no se encontró dónde marcar el motor del navegador.")
    page = page.replace(marker, marker + '\n  <meta name="engine" content="browser">', 1)
    (DIST / "index.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    count = pack_backend()
    build_site()
    size = sum(path.stat().st_size for path in DIST.rglob("*") if path.is_file())
    print(f"{count} archivos de cálculo empaquetados. dist_netlify/ lista ({size / 1024:.0f} KB).")
