"""Isolated temporary filesystem storage, streaming I/O, and TTL cleanup."""

import logging
import os
import shutil
import time
from pathlib import Path
from typing import AsyncGenerator, Optional
from urllib.parse import quote

import aiofiles
from fastapi import HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from .config import settings
from .security import validate_token_id

logger = logging.getLogger("neuro_audio.storage")

CHUNK_SIZE = 64 * 1024  # 64 KB streaming chunks

MEDIA_TYPES = {
    ".mp3": "audio/mpeg",
    ".mp4": "audio/mp4",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".opus": "audio/ogg; codecs=opus",
}


class StorageManager:
    """Manages isolated per-job and per-upload temporary directories."""

    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = (root or settings.storage_root).resolve()
        self.jobs_root = self.root / "jobs"
        self.uploads_root = self.root / "uploads"
        self.ensure_roots()

    def ensure_roots(self) -> None:
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self.uploads_root.mkdir(parents=True, exist_ok=True)

    def get_job_dir(self, job_id: str, create: bool = False) -> Path:
        validate_token_id(job_id)
        path = (self.jobs_root / job_id).resolve()
        if path.parent != self.jobs_root:
            raise ValueError("Invalid job directory resolution.")
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return path

    def get_upload_dir(self, upload_id: str, create: bool = False) -> Path:
        validate_token_id(upload_id)
        path = (self.uploads_root / upload_id).resolve()
        if path.parent != self.uploads_root:
            raise ValueError("Invalid upload directory resolution.")
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return path

    def cleanup_job_dir(self, job_id: str) -> None:
        try:
            path = self.get_job_dir(job_id, create=False)
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
        except Exception as exc:
            logger.warning("Failed cleaning job dir %s: %s", job_id, exc)

    def cleanup_upload_dir(self, upload_id: str) -> None:
        try:
            path = self.get_upload_dir(upload_id, create=False)
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
        except Exception as exc:
            logger.warning("Failed cleaning upload dir %s: %s", upload_id, exc)

    def cleanup_expired(
        self,
        ttl_seconds: Optional[int] = None,
        protected_ids: Optional[set[str]] = None,
    ) -> int:
        """Delete job and upload directories older than ttl_seconds, skipping active IDs."""
        ttl = ttl_seconds if ttl_seconds is not None else settings.file_ttl_seconds
        protected = protected_ids or set()
        now = time.time()
        removed = 0
        for base in (self.jobs_root, self.uploads_root):
            if not base.exists():
                continue
            for entry in base.iterdir():
                if not entry.is_dir() or entry.name in protected:
                    continue
                try:
                    mtime = entry.stat().st_mtime
                    if now - mtime > ttl:
                        shutil.rmtree(entry, ignore_errors=True)
                        removed += 1
                except Exception as exc:
                    logger.warning("Error sweeping %s: %s", entry.name, exc)
        return removed


storage = StorageManager()


async def save_upload_stream(
    upload_file: UploadFile,
    dest_path: Path,
    max_bytes: int,
) -> int:
    """Stream an UploadFile to disk in chunks, enforcing max_bytes."""
    total_bytes = 0
    try:
        async with aiofiles.open(dest_path, "wb") as out:
            while True:
                chunk = await upload_file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Uploaded file exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
                    )
                await out.write(chunk)
    except Exception:
        if dest_path.exists():
            dest_path.unlink(missing_ok=True)
        raise
    return total_bytes


async def _iter_file_range(path: Path, start: int, end: int) -> AsyncGenerator[bytes, None]:
    remaining = end - start + 1
    async with aiofiles.open(path, "rb") as f:
        await f.seek(start)
        while remaining > 0:
            read_size = min(CHUNK_SIZE, remaining)
            data = await f.read(read_size)
            if not data:
                break
            remaining -= len(data)
            yield data


def build_streaming_audio_response(
    file_path: Path,
    download_filename: str,
    range_header: Optional[str] = None,
    as_attachment: bool = True,
) -> StreamingResponse:
    """Stream an audio file with HTTP Range support for seeking & low RAM usage."""
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found or expired.")

    file_size = os.path.getsize(file_path)
    ext = file_path.suffix.lower()
    media_type = MEDIA_TYPES.get(ext, "application/octet-stream")
    disposition = "attachment" if as_attachment else "inline"
    clean_name = download_filename.replace('"', "").replace("\r", "").replace("\n", "")
    ascii_fallback = clean_name.encode("ascii", "ignore").decode("ascii").strip(" ._") or f"neuro-audio{ext}"
    if not ascii_fallback.lower().endswith(ext):
        ascii_fallback = f"{ascii_fallback}{ext}"
    utf8_name = quote(clean_name, safe="")

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f"{disposition}; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_name}",
        "Cache-Control": "no-store",
    }

    if range_header and range_header.startswith("bytes="):
        range_spec = range_header[len("bytes="):].split(",")[0].strip()
        start_str, _, end_str = range_spec.partition("-")
        try:
            if start_str == "":
                suffix_len = int(end_str)
                start = max(0, file_size - suffix_len)
                end = file_size - 1
            else:
                start = int(start_str)
                end = int(end_str) if end_str else file_size - 1
        except ValueError as exc:
            raise HTTPException(status_code=416, detail="Invalid Range header.") from exc

        if start < 0 or end >= file_size or start > end:
            raise HTTPException(
                status_code=416,
                detail="Requested range not satisfiable.",
                headers={"Content-Range": f"bytes */{file_size}"},
            )

        content_length = end - start + 1
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        headers["Content-Length"] = str(content_length)
        return StreamingResponse(
            _iter_file_range(file_path, start, end),
            status_code=206,
            media_type=media_type,
            headers=headers,
        )

    headers["Content-Length"] = str(file_size)
    return StreamingResponse(
        _iter_file_range(file_path, 0, max(0, file_size - 1)),
        status_code=200,
        media_type=media_type,
        headers=headers,
    )
