import os
import uuid
from typing import List

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .. import store
from ..schemas import ScreenshotOut

router = APIRouter(prefix="/api/runs/{run_id}/cassette-screenshots", tags=["cassette-screenshots"])


def _to_out(run_id: str, entry: dict) -> ScreenshotOut:
    return ScreenshotOut(
        id=entry["id"], caption=entry["caption"], url=f"/api/runs/{run_id}/cassette-screenshots/{entry['id']}"
    )


@router.post("", response_model=ScreenshotOut)
async def upload_screenshot(run_id: str, file: UploadFile = File(...), caption: str = Form("")):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    screenshots_dir = os.path.join(run.run_dir, "cassette_screenshots")
    os.makedirs(screenshots_dir, exist_ok=True)

    screenshot_id = uuid.uuid4().hex[:12]
    ext = os.path.splitext(file.filename or "")[1] or ".png"
    filename = f"{screenshot_id}{ext}"
    path = os.path.join(screenshots_dir, filename)

    contents = await file.read()
    with open(path, "wb") as f:
        f.write(contents)

    entry = {"id": screenshot_id, "filename": filename, "caption": caption}
    run.snapgene_screenshots.append(entry)

    return _to_out(run_id, entry)


@router.get("", response_model=List[ScreenshotOut])
def list_screenshots(run_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    return [_to_out(run_id, s) for s in run.snapgene_screenshots]


@router.get("/{screenshot_id}")
def get_screenshot(run_id: str, screenshot_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    entry = next((s for s in run.snapgene_screenshots if s["id"] == screenshot_id), None)
    if entry is None:
        raise HTTPException(404, "Screenshot not found")

    path = os.path.join(run.run_dir, "cassette_screenshots", entry["filename"])
    if not os.path.exists(path):
        raise HTTPException(404, "Screenshot file missing")

    return FileResponse(path)


@router.delete("/{screenshot_id}")
def delete_screenshot(run_id: str, screenshot_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    entry = next((s for s in run.snapgene_screenshots if s["id"] == screenshot_id), None)
    if entry is None:
        raise HTTPException(404, "Screenshot not found")

    path = os.path.join(run.run_dir, "cassette_screenshots", entry["filename"])
    if os.path.exists(path):
        os.remove(path)
    run.snapgene_screenshots.remove(entry)
    return {"status": "deleted"}
