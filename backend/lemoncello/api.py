from fastapi import FastAPI

from lemoncello.routers import auth, libraries, scores

app = FastAPI(
    title="Lemoncello",
    description="Self-hosted score library and playback server",
    version="0.1.0",
)

app.include_router(auth.router)
app.include_router(libraries.router)
app.include_router(scores.router)


@app.get("/")
def root() -> dict[str, str]:
    return {"name": "Lemoncello", "version": "0.1.0", "docs": "/docs"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
