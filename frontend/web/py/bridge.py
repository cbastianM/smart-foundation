"""Atiende en el navegador (Pyodide) las mismas peticiones que el servidor local.

Llama a la aplicación FastAPI directamente, sin red. El navegador no tiene hilos,
así que lo que el servidor mandaría a un hilo se ejecuta en el momento.
"""
import asyncio
import sys
from pathlib import Path
from urllib.parse import unquote

if sys.platform == "emscripten":
    # app.py publica esta carpeta como archivos estáticos: debe existir aunque aquí esté vacía.
    (Path(__file__).resolve().parent / "frontend" / "web").mkdir(parents=True, exist_ok=True)

from backend.api.app import app  # noqa: E402


async def _run_now(function, /, *args, **kwargs):
    return function(*args, **kwargs)


for _name, _module in list(sys.modules.items()):
    if _name.startswith(("starlette", "fastapi")) and hasattr(_module, "run_in_threadpool"):
        _module.run_in_threadpool = _run_now


async def handle(method: str, url: str, body: bytes = b""):
    """Devuelve (estado, cabeceras, contenido) de una petición como PUT /api/soil/profile."""
    # Desde el navegador el cuerpo llega como un arreglo de JavaScript.
    body = body.to_bytes() if hasattr(body, "to_bytes") else bytes(body)
    path, _, query = url.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": unquote(path),
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        "client": ("browser", 0),
        "server": ("browser", 443),
    }
    finished = asyncio.Event()
    sent_body = False
    status, headers, chunks = 500, {}, []

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        await finished.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status, headers
        if message["type"] == "http.response.start":
            status = message["status"]
            headers = {key.decode(): value.decode() for key, value in message.get("headers", [])}
        elif message["type"] == "http.response.body":
            chunks.append(bytes(message.get("body", b"")))
            if not message.get("more_body", False):
                finished.set()

    try:
        await app(scope, receive, send)
    except Exception:
        # Starlette vuelve a lanzar los errores inesperados después de responder con el 500.
        if not finished.is_set():
            raise
    finally:
        finished.set()
    return status, headers, b"".join(chunks)
