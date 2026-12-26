import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from lemoncello import __version__
from lemoncello.config import settings
from lemoncello.health import health_report
from lemoncello.routers import (
    admin,
    audio_tracks,
    auth,
    enrichment,
    libraries,
    page_syncs,
    scores,
    soundfonts,
)

logger = logging.getLogger("lemoncello")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    data_dir = Path(settings.data_dir)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.warning(
            "DATA_DIR %s is not writable (%s) — file uploads will fail. "
            "Create it and give the app user ownership.",
            data_dir,
            e,
        )
    yield


app = FastAPI(
    title="Lemoncello",
    description="Self-hosted score library and playback server",
    version=__version__,
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(libraries.router)
app.include_router(scores.router)
app.include_router(audio_tracks.router)
app.include_router(soundfonts.router)
app.include_router(page_syncs.router)
app.include_router(enrichment.router)


@app.get("/")
def root() -> dict[str, str]:
    return {"name": "Lemoncello", "version": __version__, "docs": "/docs"}


@app.get("/health")
def health() -> JSONResponse:
    """Version + dependency status. 200 when ok, 503 when degraded (database/redis down)."""
    payload, status_code = health_report()
    return JSONResponse(payload, status_code=status_code)
