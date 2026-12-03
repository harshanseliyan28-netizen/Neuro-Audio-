"""FastAPI entry point for Neuro Audio."""

import asyncio
import logging
import os
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .agent_hub import agent_hub
from .auth import (
    ClerkPrincipal,
    generate_device_secret,
    generate_pairing_code,
    hash_token,
    normalize_pairing_code,
    optional_clerk_user,
    pair_code_limiter,
    pair_exchange_limiter,
    require_clerk_user,
    verify_device_credentials,
)
from .config import settings
from .db import AgentJobRow, DeviceRow, PairingCodeRow, UserRow, db_healthcheck, get_db, init_db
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
    DeviceInfoResponse,
    ExtractRequest,
    JobResponse,
    JobStatus,
    PairingCodeResponse,
    PairingExchangeRequest,
    PairingExchangeResponse,
    UploadResponse,
)
from .proxy_diag import run_proxy_diagnostics
from .security import (
    SecurityValidationError,
    sanitize_filename,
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
    init_db()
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
        "auth_configured": settings.auth_configured,
        "db_ok": db_healthcheck(),
        "max_concurrent_jobs": settings.max_concurrent_jobs,
        "max_duration_seconds": settings.max_duration_seconds,
        "max_file_size_mb": settings.max_file_size_mb,
        "max_upload_size_mb": settings.max_upload_size_mb,
    }


@app.get("/api/diagnostics/proxy")
async def proxy_diagnostics() -> dict:
    return await run_proxy_diagnostics()


@app.get("/api/auth/me")
async def auth_me(user: ClerkPrincipal = Depends(require_clerk_user)) -> dict:
    return {
        "clerk_user_id": user.clerk_user_id,
        "email": user.email,
        "auth_configured": settings.auth_configured,
    }


@app.post("/api/devices/pair/code", response_model=PairingCodeResponse)
async def create_device_pairing_code(
    user: ClerkPrincipal = Depends(require_clerk_user),
) -> PairingCodeResponse:
    pair_code_limiter.check(f"code:{user.clerk_user_id}")
    code = generate_pairing_code()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=settings.pairing_code_ttl_seconds)

    with get_db() as db:
        db.add(
            PairingCodeRow(
                id=uuid.uuid4().hex,
                code_hash=hash_token(code),
                clerk_user_id=user.clerk_user_id,
                expires_at=expires_at,
                created_at=now,
            )
        )
        db.commit()

    return PairingCodeResponse(
        code=code,
        expires_at=expires_at,
        ttl_seconds=settings.pairing_code_ttl_seconds,
    )


@app.post("/api/devices/pair/exchange", response_model=PairingExchangeResponse)
async def exchange_pairing_code(
    payload: PairingExchangeRequest,
    request: Request,
) -> PairingExchangeResponse:
    client_ip = request.client.host if request.client else "unknown"
    pair_exchange_limiter.check(f"exchange:{client_ip}")

    normalized = normalize_pairing_code(payload.code)
    code_hash = hash_token(normalized)
    now = datetime.now(timezone.utc)

    with get_db() as db:
        row = db.query(PairingCodeRow).filter(PairingCodeRow.code_hash == code_hash).first()
        if row is None or row.used_at is not None:
            raise HTTPException(status_code=400, detail="Invalid or already redeemed pairing code.")

        expires_at = row.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < now:
            raise HTTPException(status_code=400, detail="Pairing code has expired. Generate a new one.")

        row.used_at = now
        device_id = uuid.uuid4().hex
        device_secret = generate_device_secret()

        db.add(
            DeviceRow(
                device_id=device_id,
                clerk_user_id=row.clerk_user_id,
                name=payload.device_name.strip()[:120] or "Windows Agent",
                os_info=payload.os_info,
                agent_version=payload.agent_version,
                credential_hash=hash_token(device_secret),
                last_seen_at=now,
                created_at=now,
            )
        )
        db.commit()

        return PairingExchangeResponse(
            device_id=device_id,
            device_secret=device_secret,
            device_name=payload.device_name.strip()[:120] or "Windows Agent",
            clerk_user_id=row.clerk_user_id,
        )


@app.get("/api/devices", response_model=list[DeviceInfoResponse])
async def list_paired_devices(
    user: ClerkPrincipal = Depends(require_clerk_user),
) -> list[DeviceInfoResponse]:
    with get_db() as db:
        rows = (
            db.query(DeviceRow)
            .filter(DeviceRow.clerk_user_id == user.clerk_user_id, DeviceRow.revoked_at.is_(None))
            .order_by(DeviceRow.created_at.desc())
            .all()
        )
    return [
        DeviceInfoResponse(
            device_id=r.device_id,
            name=r.name,
            os_info=r.os_info,
            agent_version=r.agent_version,
            online=agent_hub.is_device_online(r.device_id),
            last_seen_at=r.last_seen_at,
            created_at=r.created_at,
            revoked_at=r.revoked_at,
        )
        for r in rows
    ]


@app.delete("/api/devices/{device_id}")
async def revoke_device(
    device_id: str,
    user: ClerkPrincipal = Depends(require_clerk_user),
) -> dict:
    try:
        validate_token_id(device_id)
    except SecurityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with get_db() as db:
        dev = db.get(DeviceRow, device_id)
        if dev is None or dev.clerk_user_id != user.clerk_user_id:
            raise HTTPException(status_code=404, detail="Device not found.")
        dev.revoked_at = datetime.now(timezone.utc)
        db.commit()

    await agent_hub.disconnect_device(device_id, reason="Device revoked by user")
    return {"status": "revoked", "device_id": device_id}


@app.post("/api/agent/jobs/{job_id}/upload")
async def upload_agent_completed_audio(
    job_id: str,
    file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    duration: Optional[float] = Form(default=None),
    authorization: Optional[str] = Header(default=None),
) -> dict:
    device = verify_device_credentials(authorization)
    try:
        validate_token_id(job_id)
    except SecurityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found or expired.")
    if job.device_id != device.device_id or job.clerk_user_id != device.clerk_user_id:
        raise HTTPException(status_code=403, detail="Device is not authorized for this job.")

    safe_ext = f".{job.output_format.value}"
    job_dir = storage.get_job_dir(job_id, create=True)
    output_path = job_dir / f"output{safe_ext}"

    try:
        total_bytes = await save_upload_stream(
            file,
            output_path,
            max_bytes=settings.max_file_size_bytes,
        )
        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")

        safe_stem = sanitize_filename(title or job.title, fallback="neuro-audio")
        download_name = f"{safe_stem}{safe_ext}"
        await job_manager.complete_agent_job(
            job_id=job_id,
            output_path=output_path,
            output_filename=download_name,
            file_size_bytes=total_bytes,
            title=title,
            duration=duration,
        )
        return {"status": "completed", "job_id": job_id, "file_size_bytes": total_bytes}
    finally:
        await file.close()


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
async def start_extraction(
    payload: ExtractRequest,
    user: Optional[ClerkPrincipal] = Depends(optional_clerk_user),
) -> JobResponse:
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
        job = await job_manager.create_job(
            payload,
            clerk_user_id=user.clerk_user_id if user else None,
        )
        return job.to_response()
    except ExtractionError as exc:
        status_code = 401 if exc.code.value == "AUTH_REQUIRED" else 404
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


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


@app.websocket("/ws/agent")
async def agent_websocket(websocket: WebSocket) -> None:
    auth_header = websocket.headers.get("authorization")
    try:
        device = verify_device_credentials(auth_header)
    except HTTPException:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    await agent_hub.register_connection(device, websocket)
    try:
        await websocket.send_json({
            "type": "heartbeat_request",
            "device_id": device.device_id,
        })
        while True:
            raw_data = await websocket.receive_json()
            try:
                msg = agent_hub.validate_inbound(device, raw_data)
            except ValueError as exc:
                await websocket.send_json({"type": "error", "detail": str(exc)})
                continue

            if msg.type in {"agent_connected", "agent_heartbeat"}:
                agent_hub.record_heartbeat(device.device_id, msg)
            else:
                await job_manager.handle_agent_event(msg)
    except WebSocketDisconnect:
        pass
    finally:
        agent_hub.unregister_connection(device.device_id, websocket)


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
