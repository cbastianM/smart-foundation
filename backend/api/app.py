"""FastAPI application serving the static interface and API."""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.api.errors import describe_validation
from backend.api.routers import api_router

ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT / "frontend" / "web"
ASSETS_DIR = ROOT / "assets"

app = FastAPI(
    title="FoundationAPP",
    description="Web interface for shallow and deep foundation analysis.",
    version="2.0.0-web-preview",
)
app.include_router(api_router)


@app.exception_handler(RequestValidationError)
async def invalid_values(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": describe_validation(exc.errors())})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    # El detalle completo sigue apareciendo en la ventana del servidor.
    return JSONResponse(status_code=500, content={"detail": {
        "title": "The calculation failed unexpectedly",
        "message": f"{type(exc).__name__}: {exc}",
        "fix": "Check the values of the soil layers and supports. If it happens again, copy this message "
               "to report it.",
    }})


@app.middleware("http")
async def no_cache_static(request: Request, call_next):
    # The interface is served from local files that change during development.
    response = await call_next(request)
    if request.url.path.startswith("/static/") or request.url.path == "/":
        response.headers["Cache-Control"] = "no-cache"
    return response

app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
if ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")
