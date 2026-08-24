import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .routers import (
    analysis,
    cassette,
    cassette_screenshots,
    cbs7435,
    cctop,
    chopchop,
    documents,
    homology,
    idt,
    ncbi,
    primer,
    primer_registry,
    primers,
    runs,
    screenshots,
    snapgene,
    sop,
    sop_codes,
    tm,
)

app = FastAPI(title="ChopTop", description="CHOPCHOP + CCTop gRNA design pipeline for K. phaffii")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(runs.router)
app.include_router(chopchop.router)
app.include_router(cctop.router)
app.include_router(analysis.router)
app.include_router(cassette.router)
app.include_router(cassette_screenshots.router)
app.include_router(primer.router)
app.include_router(primer_registry.router)
app.include_router(primers.router)
app.include_router(tm.router)
app.include_router(idt.router)
app.include_router(screenshots.router)
app.include_router(documents.router)
app.include_router(sop.router)
app.include_router(sop_codes.router)
app.include_router(ncbi.router)
app.include_router(homology.router)
app.include_router(cbs7435.router)
app.include_router(snapgene.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


FRONTEND_DIR = os.environ.get("CHOPTOP_FRONTEND_DIR", "/app/frontend")
if os.path.isdir(FRONTEND_DIR):
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
