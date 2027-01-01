"""The media library in the dashboard: list, upload and delete files, and how much space they use."""

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.auth import require_auth
from app.core.config import ALLOWED_EXTENSIONS, ASSETS_DIR
from app.features.media_storage import library
from app.features.media_storage.previews import get_preview

router = APIRouter(prefix="/api/media", tags=["media"], dependencies=[Depends(require_auth)])


@router.get("")
def list_media():
    return library.list_files()


@router.get("/previews/{filename}")
def show_preview(filename: str):
    """A small copy of a picture. Browsers keep it: a file never changes, a new one gets a new name."""
    preview = get_preview(filename)
    if not preview:
        raise HTTPException(404, "No preview for this file")
    return FileResponse(preview, media_type="image/webp", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.post("/upload")
def upload_media(file: UploadFile = File(...)):
    name = file.filename or "uploaded_file"
    ending = Path(name).suffix.lower()
    if ending not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(ALLOWED_EXTENSIONS)
        raise HTTPException(400, f"File extension '{ending}' is not supported. Allowed: {allowed}")
    try:
        saved = library.add_file(file.file.read(), name, file.content_type or ALLOWED_EXTENSIONS[ending])
    except Exception as e:
        raise HTTPException(500, f"Failed to upload file: {e}")
    return {**saved, "message": "File uploaded successfully"}


@router.delete("/{media_id}")
def delete_media(media_id: int):
    if not library.get_file(media_id):
        raise HTTPException(404, "Media file not found")
    commands = library.commands_using(media_id)
    if commands:
        raise HTTPException(400, f"Cannot delete. File is in use by commands: {', '.join(commands)}")
    scheduled = library.scheduled_using(media_id)
    if scheduled:
        raise HTTPException(400, f"Cannot delete. File is in use by scheduled messages: {', '.join(scheduled)}")
    library.delete_file(media_id)
    return {"message": "Media file deleted successfully"}


@router.get("/storage/analytics")
def storage_analytics():
    disk, used = shutil.disk_usage(str(ASSETS_DIR)), library.used_space()
    size = library.format_size
    return {
        "total_media_files": library.count_files(),
        "assets_used_bytes": used,
        "assets_used_formatted": size(used),
        "host_total_bytes": disk.total,
        "host_total_formatted": size(disk.total),
        "host_used_bytes": disk.used,
        "host_used_formatted": size(disk.used),
        "host_free_bytes": disk.free,
        "host_free_formatted": size(disk.free),
        "host_percent_used": round(disk.used / disk.total * 100, 1) if disk.total else 0,
        "display_summary": f"{size(used)} used by bot / {size(disk.free)} free remaining",
    }
