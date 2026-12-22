"""Arranque local del servidor web."""
import uvicorn


def run() -> None:
    uvicorn.run("backend.api.app:app", host="127.0.0.1", port=8000, reload=False)
