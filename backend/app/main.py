"""FastAPI application entrypoint, startup bootstrap, and SPA static serving."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.analytics import router as analytics_router
from app.api.auth import router as auth_router
from app.api.batch import router as batch_router
from app.api.dedup import router as dedup_router
from app.api.groups import router as groups_router
from app.api.health import router as health_router
from app.api.local_index import router as index_router
from app.api.namespaces import router as namespaces_router
from app.batch.worker import mark_interrupted_jobs
from app.config import get_settings
from app.db.seed import seed_defaults
from app.db.session import close_engine, ensure_sqlite_schema, get_session_factory
from app.indexing.client import ensure_local_index

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    if not get_settings().admin_password.strip():
        raise RuntimeError("Set ADMIN_PASSWORD in .env or pass --password to qdedup serve")
    try:
        await ensure_sqlite_schema()
        session_factory = get_session_factory()
        async with session_factory() as session:
            await seed_defaults(session)
        await ensure_local_index()
        await mark_interrupted_jobs()
        yield
    finally:
        await close_engine()


app = FastAPI(
    title="Question Dedup Lite",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(namespaces_router)
app.include_router(dedup_router)
app.include_router(groups_router)
app.include_router(analytics_router)
app.include_router(batch_router)
app.include_router(index_router)


def _mount_frontend(application: FastAPI, static_dir_path: str) -> None:
    dist_dir = Path(static_dir_path)
    if not dist_dir.is_dir():
        logger.info("Frontend static dir %s not found; skipping SPA mount.", dist_dir)
        return

    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        return

    @application.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Unknown API endpoint")
        candidate = (dist_dir / full_path).resolve()
        if full_path and candidate.is_file() and dist_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index_file)


_mount_frontend(app, settings.static_dir)
