"""Async job manager, concurrency control, and WebSocket progress broadcasting."""

import asyncio
import logging
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import WebSocket

from .agent_hub import agent_hub
from .config import settings
from .db import AgentJobRow, get_db
from .extractor import (
    ExtractionCancelled,
    ExtractionError,
    execute_local_extraction,
    execute_url_extraction,
)
from .models import (
    AudioFormat,
    ExecutionTarget,
    ExtractionErrorCode,
    ExtractRequest,
    JobResponse,
    JobStatus,
    SourceType,
)
from .security import SecurityValidationError, detect_platform, validate_token_id
from .storage import storage

logger = logging.getLogger("neuro_audio.jobs")


@dataclass
class UploadRecord:
    upload_id: str
    filename: str
    file_path: Path
    file_size_bytes: int
    duration: Optional[float]
    title: str
    created_at: datetime


@dataclass
class JobRecord:
    job_id: str
    status: JobStatus
    progress: float
    stage_message: str
    source_type: SourceType
    execution_target: ExecutionTarget
    device_id: Optional[str]
    clerk_user_id: Optional[str]
    platform: Optional[str]
    title: str
    thumbnail: Optional[str]
    duration: Optional[float]
    output_format: AudioFormat
    quality: str
    trim_start: Optional[float]
    trim_end: Optional[float]
    created_at: datetime
    updated_at: datetime
    expires_at: Optional[datetime] = None
    file_size_bytes: Optional[int] = None
    output_filename: Optional[str] = None
    output_path: Optional[Path] = None
    error: Optional[str] = None
    error_code: Optional[ExtractionErrorCode] = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    active_proc: Optional[Any] = None
    task: Optional[asyncio.Task] = None
    subscribers: set[WebSocket] = field(default_factory=set)

    def to_response(self) -> JobResponse:
        download_url = (
            f"/api/jobs/{self.job_id}/download"
            if self.status == JobStatus.COMPLETED and self.output_path is not None
            else None
        )
        return JobResponse(
            job_id=self.job_id,
            status=self.status,
            progress=round(self.progress, 1),
            stage_message=self.stage_message,
            source_type=self.source_type,
            execution_target=self.execution_target,
            device_id=self.device_id,
            platform=self.platform,
            title=self.title,
            thumbnail=self.thumbnail,
            duration=self.duration,
            output_format=self.output_format,
            quality=self.quality,
            trim_start=self.trim_start,
            trim_end=self.trim_end,
            file_size_bytes=self.file_size_bytes,
            output_filename=self.output_filename,
            download_url=download_url,
            error=self.error,
            error_code=self.error_code,
            created_at=self.created_at,
            updated_at=self.updated_at,
            expires_at=self.expires_at,
        )


class JobManager:
    """Coordinates extraction jobs, concurrency limits, and WebSocket updates."""

    def __init__(self) -> None:
        self._jobs: dict[str, JobRecord] = {}
        self._uploads: dict[str, UploadRecord] = {}
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_jobs)

    def register_upload(self, record: UploadRecord) -> None:
        self._uploads[record.upload_id] = record

    def get_upload(self, upload_id: str) -> Optional[UploadRecord]:
        validate_token_id(upload_id)
        return self._uploads.get(upload_id)

    def get_job(self, job_id: str) -> Optional[JobRecord]:
        validate_token_id(job_id)
        return self._jobs.get(job_id)

    async def subscribe(self, job_id: str, websocket: WebSocket) -> Optional[JobRecord]:
        job = self.get_job(job_id)
        if not job:
            return None
        job.subscribers.add(websocket)
        return job

    def unsubscribe(self, job_id: str, websocket: WebSocket) -> None:
        job = self._jobs.get(job_id)
        if job:
            job.subscribers.discard(websocket)

    async def _broadcast(self, job: JobRecord) -> None:
        if not job.subscribers:
            return
        payload = job.to_response().model_dump(mode="json")
        dead: list[WebSocket] = []
        for ws in list(job.subscribers):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            job.subscribers.discard(ws)

    async def create_job(
        self,
        req: ExtractRequest,
        clerk_user_id: Optional[str] = None,
    ) -> JobRecord:
        now = datetime.now(timezone.utc)
        job_id = uuid.uuid4().hex

        # Resolve execution target (cloud vs local_agent)
        resolved_target = req.execution_target
        assigned_device_id: Optional[str] = None

        if resolved_target in {ExecutionTarget.LOCAL_AGENT, ExecutionTarget.AUTO}:
            if req.upload_id:
                resolved_target = ExecutionTarget.CLOUD
            elif clerk_user_id:
                online_dev = agent_hub.find_online_device_for_user(
                    clerk_user_id,
                    preferred_device_id=req.device_id,
                )
                if online_dev:
                    resolved_target = ExecutionTarget.LOCAL_AGENT
                    assigned_device_id = online_dev
                elif resolved_target == ExecutionTarget.LOCAL_AGENT:
                    raise ExtractionError(
                        "No online Windows Local Agent found for your account. Start your agent or switch to Cloud mode.",
                        code=ExtractionErrorCode.NETWORK_ERROR,
                    )
                else:
                    resolved_target = ExecutionTarget.CLOUD
            else:
                if resolved_target == ExecutionTarget.LOCAL_AGENT:
                    raise ExtractionError(
                        "Sign in with Clerk and pair a Windows Local Agent to use Local Agent mode.",
                        code=ExtractionErrorCode.AUTH_REQUIRED,
                    )
                resolved_target = ExecutionTarget.CLOUD

        if req.upload_id:
            upload = self.get_upload(req.upload_id)
            if not upload or not upload.file_path.exists():
                raise ExtractionError("Uploaded file not found or has expired. Please upload again.")
            source_type = SourceType.LOCAL
            platform = "Local File"
            title = req.title_hint or upload.title
            thumbnail = None
            duration = upload.duration
        else:
            assert req.url is not None
            platform_name, is_direct = detect_platform(req.url)
            source_type = SourceType.DIRECT if is_direct else SourceType.PLATFORM
            platform = platform_name
            title = req.title_hint or "Extracting Audio..."
            thumbnail = req.thumbnail_hint
            duration = None

        job = JobRecord(
            job_id=job_id,
            status=JobStatus.QUEUED,
            progress=0.0,
            stage_message=(
                "Dispatching to Windows Local Agent..."
                if resolved_target == ExecutionTarget.LOCAL_AGENT
                else "Queued for extraction"
            ),
            source_type=source_type,
            execution_target=resolved_target,
            device_id=assigned_device_id,
            clerk_user_id=clerk_user_id,
            platform=platform,
            title=title,
            thumbnail=thumbnail,
            duration=duration,
            output_format=req.format,
            quality=req.quality,
            trim_start=req.trim_start,
            trim_end=req.trim_end,
            created_at=now,
            updated_at=now,
        )
        self._jobs[job_id] = job

        if resolved_target == ExecutionTarget.LOCAL_AGENT and assigned_device_id and clerk_user_id:
            idem = req.idempotency_key or uuid.uuid4().hex
            with get_db() as db:
                db.add(
                    AgentJobRow(
                        job_id=job_id,
                        clerk_user_id=clerk_user_id,
                        device_id=assigned_device_id,
                        idempotency_key=idem,
                        status=JobStatus.QUEUED.value,
                        created_at=now,
                        updated_at=now,
                    )
                )
                db.commit()

            assert req.url is not None
            dispatched = await agent_hub.dispatch_job(
                device_id=assigned_device_id,
                job_id=job_id,
                url=req.url,
                output_format=req.format.value,
                quality=req.quality,
                trim_start=req.trim_start,
                trim_end=req.trim_end,
                idempotency_key=idem,
            )
            if not dispatched:
                job.status = JobStatus.FAILED
                job.error = "Windows Local Agent disconnected before accepting the job."
                job.error_code = ExtractionErrorCode.NETWORK_ERROR
                job.stage_message = "Agent unreachable"
                job.updated_at = datetime.now(timezone.utc)
        else:
            job.task = asyncio.create_task(self._run_job(job, req))

        return job

    async def handle_agent_event(self, msg: Any) -> None:
        """Apply validated agent WebSocket progress/failure updates and notify browser subscribers."""
        if not msg.job_id:
            return
        job = self._jobs.get(msg.job_id)
        if not job or job.device_id != msg.device_id:
            return

        now = datetime.now(timezone.utc)
        if msg.type == "job_accepted":
            job.status = JobStatus.ANALYZING
            job.progress = max(job.progress, 5.0)
            job.stage_message = msg.stage_message or "Accepted by Windows Local Agent"
        elif msg.type == "job_progress":
            status_map = {
                "analyzing": JobStatus.ANALYZING,
                "downloading": JobStatus.DOWNLOADING,
                "converting": JobStatus.CONVERTING,
            }
            if msg.status in status_map:
                job.status = status_map[msg.status]
            if msg.progress is not None:
                job.progress = min(98.0, max(job.progress, msg.progress))
            if msg.stage_message:
                job.stage_message = msg.stage_message
            if msg.title:
                job.title = msg.title
            if msg.thumbnail:
                job.thumbnail = msg.thumbnail
            if msg.duration is not None:
                job.duration = msg.duration
        elif msg.type == "job_failed":
            job.status = JobStatus.FAILED
            job.error = msg.error or "Extraction failed on Windows Local Agent."
            if msg.error_code:
                try:
                    job.error_code = ExtractionErrorCode(msg.error_code)
                except ValueError:
                    job.error_code = ExtractionErrorCode.UNKNOWN_ERROR
            job.stage_message = f"Extraction failed ({(job.error_code or ExtractionErrorCode.UNKNOWN_ERROR).value})"
            self._update_agent_job_status(job.job_id, JobStatus.FAILED.value)

        job.updated_at = now
        await self._broadcast(job)

    async def complete_agent_job(
        self,
        job_id: str,
        output_path: Path,
        output_filename: str,
        file_size_bytes: int,
        title: Optional[str] = None,
        duration: Optional[float] = None,
    ) -> JobRecord:
        job = self._jobs.get(job_id)
        if not job:
            raise ExtractionError("Job not found or expired.")
        now = datetime.now(timezone.utc)
        if title:
            job.title = title
        if duration is not None:
            job.duration = duration
        job.output_path = output_path
        job.output_filename = output_filename
        job.file_size_bytes = file_size_bytes
        job.status = JobStatus.COMPLETED
        job.progress = 100.0
        job.stage_message = "Extraction complete (Windows Local Agent)"
        job.updated_at = now
        job.expires_at = now + timedelta(seconds=settings.file_ttl_seconds)
        self._update_agent_job_status(job_id, JobStatus.COMPLETED.value)
        await self._broadcast(job)
        return job

    def _update_agent_job_status(self, job_id: str, status: str) -> None:
        with get_db() as db:
            row = db.get(AgentJobRow, job_id)
            if row is not None:
                row.status = status
                row.updated_at = datetime.now(timezone.utc)
                db.commit()

    async def _run_job(self, job: JobRecord, req: ExtractRequest) -> None:
        job_dir = storage.get_job_dir(job.job_id, create=True)

        async def on_progress(status: JobStatus, pct: float, msg: str) -> None:
            if job.cancel_event.is_set():
                return
            job.status = status
            job.progress = max(job.progress, min(99.0, pct))
            job.stage_message = msg
            job.updated_at = datetime.now(timezone.utc)
            await self._broadcast(job)

        def register_proc(proc: Optional[asyncio.subprocess.Process]) -> None:
            job.active_proc = proc

        try:
            async with self._semaphore:
                if job.cancel_event.is_set():
                    raise ExtractionCancelled()

                if req.upload_id:
                    upload = self.get_upload(req.upload_id)
                    if not upload or not upload.file_path.exists():
                        raise ExtractionError("Uploaded file expired before extraction started.")
                    output_path, download_name, title, final_dur = await execute_local_extraction(
                        upload_path=upload.file_path,
                        original_filename=upload.filename,
                        job_dir=job_dir,
                        output_format=req.format,
                        quality=req.quality,
                        trim_start=req.trim_start,
                        trim_end=req.trim_end,
                        cancel_event=job.cancel_event,
                        register_proc=register_proc,
                        on_progress=on_progress,
                    )
                    job.title = title
                    job.duration = final_dur
                else:
                    assert req.url is not None
                    output_path, download_name, title, thumb, final_dur = await execute_url_extraction(
                        url=req.url,
                        job_dir=job_dir,
                        output_format=req.format,
                        quality=req.quality,
                        trim_start=req.trim_start,
                        trim_end=req.trim_end,
                        cancel_event=job.cancel_event,
                        register_proc=register_proc,
                        on_progress=on_progress,
                    )
                    job.title = title
                    if thumb:
                        job.thumbnail = thumb
                    job.duration = final_dur

                if job.cancel_event.is_set():
                    raise ExtractionCancelled()

                if not output_path.exists():
                    raise ExtractionError("Output audio file was not produced.")

                file_size = os.path.getsize(output_path)
                now = datetime.now(timezone.utc)
                job.output_path = output_path
                job.output_filename = download_name
                job.file_size_bytes = file_size
                job.status = JobStatus.COMPLETED
                job.progress = 100.0
                job.stage_message = "Extraction complete"
                job.updated_at = now
                job.expires_at = now + timedelta(seconds=settings.file_ttl_seconds)
                await self._broadcast(job)

        except ExtractionCancelled:
            now = datetime.now(timezone.utc)
            job.status = JobStatus.CANCELLED
            job.stage_message = "Extraction cancelled"
            job.updated_at = now
            storage.cleanup_job_dir(job.job_id)
            await self._broadcast(job)

        except ExtractionError as exc:
            now = datetime.now(timezone.utc)
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.error_code = exc.code
            job.stage_message = f"Extraction failed ({exc.code.value})"
            job.updated_at = now
            storage.cleanup_job_dir(job.job_id)
            await self._broadcast(job)

        except SecurityValidationError as exc:
            now = datetime.now(timezone.utc)
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.error_code = ExtractionErrorCode.UNSUPPORTED_URL
            job.stage_message = "URL validation failed"
            job.updated_at = now
            storage.cleanup_job_dir(job.job_id)
            await self._broadcast(job)

        except asyncio.CancelledError:
            now = datetime.now(timezone.utc)
            job.status = JobStatus.CANCELLED
            job.stage_message = "Extraction cancelled"
            job.updated_at = now
            storage.cleanup_job_dir(job.job_id)
            await self._broadcast(job)

        except Exception as exc:
            logger.exception("Unhandled job error for %s", job.job_id)
            now = datetime.now(timezone.utc)
            job.status = JobStatus.FAILED
            job.error = "An unexpected error occurred during audio extraction."
            job.stage_message = "Extraction failed"
            job.updated_at = now
            storage.cleanup_job_dir(job.job_id)
            await self._broadcast(job)

    async def cancel_and_delete_job(self, job_id: str) -> bool:
        job = self.get_job(job_id)
        if not job:
            return False

        job.cancel_event.set()
        if job.execution_target == ExecutionTarget.LOCAL_AGENT and job.device_id:
            await agent_hub.cancel_job(job.device_id, job_id)
            self._update_agent_job_status(job_id, JobStatus.CANCELLED.value)

        if job.active_proc and job.active_proc.returncode is None:
            try:
                job.active_proc.terminate()
            except ProcessLookupError:
                pass

        if job.task and not job.task.done():
            job.task.cancel()
            try:
                await asyncio.wait_for(job.task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass

        storage.cleanup_job_dir(job_id)
        self._jobs.pop(job_id, None)
        return True

    def active_job_ids(self) -> set[str]:
        active_states = {
            JobStatus.QUEUED,
            JobStatus.ANALYZING,
            JobStatus.DOWNLOADING,
            JobStatus.CONVERTING,
        }
        return {jid for jid, job in self._jobs.items() if job.status in active_states}

    def prune_expired_records(self) -> None:
        now = datetime.now(timezone.utc)
        ttl = timedelta(seconds=settings.file_ttl_seconds)

        expired_jobs = [
            jid for jid, job in self._jobs.items()
            if (job.expires_at and now > job.expires_at)
            or (job.status in {JobStatus.FAILED, JobStatus.CANCELLED} and now - job.updated_at > ttl)
        ]
        for jid in expired_jobs:
            storage.cleanup_job_dir(jid)
            self._jobs.pop(jid, None)

        expired_uploads = [
            uid for uid, up in self._uploads.items()
            if now - up.created_at > ttl
        ]
        for uid in expired_uploads:
            storage.cleanup_upload_dir(uid)
            self._uploads.pop(uid, None)


job_manager = JobManager()
