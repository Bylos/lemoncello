import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from lemoncello.config import settings
from lemoncello.routers import auth, libraries, scores, soundfonts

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
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(libraries.router)
app.include_router(scores.router)
app.include_router(soundfonts.router)


@app.get("/")
def root() -> dict[str, str]:
    return {"name": "Lemoncello", "version": "0.1.0", "docs": "/docs"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
