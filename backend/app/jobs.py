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

from .config import settings
from .extractor import (
    ExtractionCancelled,
    ExtractionError,
    execute_local_extraction,
    execute_url_extraction,
)
from .models import AudioFormat, ExtractionErrorCode, ExtractRequest, JobResponse, JobStatus, SourceType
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

    async def create_job(self, req: ExtractRequest) -> JobRecord:
        now = datetime.now(timezone.utc)
        job_id = uuid.uuid4().hex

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
            stage_message="Queued for extraction",
            source_type=source_type,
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
        job.task = asyncio.create_task(self._run_job(job, req))
        return job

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
