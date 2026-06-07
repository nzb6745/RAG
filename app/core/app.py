from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.import_router import router as import_router
from app.api.query_router import router as query_router
from app.core.logging import setup_logging
from app.core.paths import ensure_data_dirs, get_web_dir
from app.core.settings import get_settings


def create_app() -> FastAPI:
    """创建应用实例。"""
    settings = get_settings()
    setup_logging()
    ensure_data_dirs()

    app = FastAPI(title=settings.app_name, description="轻量 RAG_B 服务")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    web_dir = get_web_dir()
    app.mount("/web", StaticFiles(directory=str(web_dir)), name="web")
    app.include_router(import_router)
    app.include_router(query_router)

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(web_dir / "index.html")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": settings.app_name}

    return app
