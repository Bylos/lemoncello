from fastapi import FastAPI

app = FastAPI(
    title="Lemoncello",
    description="Self-hosted score library and playback server",
    version="0.1.0",
)


@app.get("/")
def root() -> dict[str, str]:
    return {"name": "Lemoncello", "version": "0.1.0", "docs": "/docs"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
