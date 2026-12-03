"""FastAPI entry point for Neuro Audio."""

import asyncio
import logging
import os
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import (
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .extractor import (
    ExtractionError,
    analyze_url,
    extract_probe_summary,
    probe_media_file,
)
from .jobs import UploadRecord, job_manager
from .models import (
    AnalyzeRequest,
    AnalyzeResponse,
    ExtractRequest,
    JobResponse,
    JobStatus,
    UploadResponse,
)
from .proxy_diag import run_proxy_diagnostics
from .security import (
    SecurityValidationError,
    validate_public_url,
    validate_token_id,
    validate_upload_filename,
)
from .storage import build_streaming_audio_response, save_upload_stream, storage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("neuro_audio.api")


async def _cleanup_loop() -> None:
    while True:
        try:
            await asyncio.sleep(settings.cleanup_interval_seconds)
            job_manager.prune_expired_records()
            removed = storage.cleanup_expired(protected_ids=job_manager.active_job_ids())
            if removed:
                logger.info("Swept %d expired temporary directories", removed)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("Cleanup loop error: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    storage.ensure_roots()
    sweeper = asyncio.create_task(_cleanup_loop())
    logger.info("Neuro Audio backend started (storage=%s)", settings.storage_root)
    try:
        yield
    finally:
        sweeper.cancel()
        try:
            await sweeper
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="Neuro Audio API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Content-Length", "Content-Range", "Accept-Ranges"],
)


@app.get("/api/health")
async def health_check() -> dict:
    import yt_dlp

    return {
        "status": "ok",
        "service": settings.app_name,
        "ytdlp_version": yt_dlp.version.__version__,
        "ffmpeg_available": shutil.which(settings.ffmpeg_bin) is not None,
        "ffprobe_available": shutil.which(settings.ffprobe_bin) is not None,
        "node_available": shutil.which("node") is not None,
        "proxy_configured": bool(settings.ytdlp_proxy.strip()),
        "max_concurrent_jobs": settings.max_concurrent_jobs,
        "max_duration_seconds": settings.max_duration_seconds,
        "max_file_size_mb": settings.max_file_size_mb,
        "max_upload_size_mb": settings.max_upload_size_mb,
    }


@app.get("/api/diagnostics/proxy")
async def proxy_diagnostics() -> dict:
    return await run_proxy_diagnostics()


@app.post("/api/analyze", response_model=AnalyzeResponse)
async def analyze_media_url(payload: AnalyzeRequest) -> AnalyzeResponse:
    try:
        return await analyze_url(payload.url)
    except SecurityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/upload", response_model=UploadResponse)
async def upload_local_media(file: UploadFile = File(...)) -> UploadResponse:
    try:
        safe_filename = validate_upload_filename(file.filename or "upload.mp4")
    except SecurityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    upload_id = uuid.uuid4().hex
    upload_dir = storage.get_upload_dir(upload_id, create=True)
    ext = Path(safe_filename).suffix.lower()
    dest_path = upload_dir / f"input{ext}"

    try:
        total_bytes = await save_upload_stream(
            file,
            dest_path,
            max_bytes=settings.max_upload_size_bytes,
        )
        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        probe = await probe_media_file(str(dest_path), timeout=20)
        summary = extract_probe_summary(probe)
        if not summary["has_audio"]:
            raise HTTPException(
                status_code=422,
                detail="The uploaded file does not contain an audio stream.",
            )

        duration = summary["duration"]
        if duration and duration > settings.max_duration_seconds:
            raise HTTPException(
                status_code=422,
                detail=f"Uploaded media exceeds maximum duration of {settings.max_duration_seconds // 60} minutes.",
            )

        title = Path(safe_filename).stem or "Local Media"
        record = UploadRecord(
            upload_id=upload_id,
            filename=safe_filename,
            file_path=dest_path,
            file_size_bytes=total_bytes,
            duration=duration,
            title=title,
            created_at=datetime.now(timezone.utc),
        )
        job_manager.register_upload(record)

        return UploadResponse(
            upload_id=upload_id,
            filename=safe_filename,
            file_size_bytes=total_bytes,
            duration=duration,
            title=title,
            audio_codec=summary["audio_codec"],
            audio_bitrate_kbps=summary["audio_bitrate_kbps"],
            sample_rate_hz=summary["sample_rate_hz"],
            channels=summary["channels"],
            has_audio=True,
        )
    except HTTPException:
        storage.cleanup_upload_dir(upload_id)
        raise
    except ExtractionError as exc:
        storage.cleanup_upload_dir(upload_id)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        storage.cleanup_upload_dir(upload_id)
        logger.exception("Upload processing error")
        raise HTTPException(status_code=500, detail="Failed to process uploaded file.") from exc
    finally:
        await file.close()


@app.post("/api/extract", response_model=JobResponse, status_code=202)
async def start_extraction(payload: ExtractRequest) -> JobResponse:
    if payload.url:
        try:
            payload.url = validate_public_url(payload.url)
        except SecurityValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if payload.upload_id:
        try:
            validate_token_id(payload.upload_id)
        except SecurityValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        job = await job_manager.create_job(payload)
        return job.to_response()
    except ExtractionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/jobs/{job_id}", response_model=JobResponse)
async def get_job_status(job_id: str) -> JobResponse:
    try:
        validate_token_id(job_id)
    except SecurityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found or has expired.")
    return job.to_response()


@app.get("/api/jobs/{job_id}/download")
async def download_job_audio(
    job_id: str,
    inline: bool = Query(default=False),
    range_header: Optional[str] = Header(default=None, alias="Range"),
):
    try:
        validate_token_id(job_id)
    except SecurityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found or has expired.")
    if job.status != JobStatus.COMPLETED or not job.output_path:
        raise HTTPException(status_code=409, detail="Audio file is not ready for download.")

    return build_streaming_audio_response(
        file_path=job.output_path,
        download_filename=job.output_filename or f"neuro-audio.{job.output_format.value}",
        range_header=range_header,
        as_attachment=not inline,
    )


@app.delete("/api/jobs/{job_id}")
async def delete_or_cancel_job(job_id: str) -> dict:
    try:
        validate_token_id(job_id)
    except SecurityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    existed = await job_manager.cancel_and_delete_job(job_id)
    if not existed:
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"status": "deleted", "job_id": job_id}


@app.websocket("/ws/jobs/{job_id}")
async def job_progress_ws(websocket: WebSocket, job_id: str) -> None:
    try:
        validate_token_id(job_id)
    except SecurityValidationError:
        await websocket.close(code=1008)
        return

    job = await job_manager.subscribe(job_id, websocket)
    if not job:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    try:
        # Send immediate snapshot
        await websocket.send_json(job.to_response().model_dump(mode="json"))
        while True:
            # Keep connection open until client disconnects or sends ping
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        job_manager.unsubscribe(job_id, websocket)


# Serve built frontend in single-container deployments (e.g. Render)
_static_dir = Path(os.environ.get("STATIC_DIR", "/app/static"))
if _static_dir.is_dir() and (_static_dir / "index.html").is_file():
    _assets_dir = _static_dir / "assets"
    if _assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_assets_dir)), name="static-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path.startswith("ws/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (_static_dir / full_path).resolve()
        if full_path and candidate.is_file() and _static_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(_static_dir / "index.html")
