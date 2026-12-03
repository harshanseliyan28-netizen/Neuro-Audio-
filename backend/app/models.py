"""Pydantic models for Neuro Audio API."""

from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field, model_validator


class AudioFormat(str, Enum):
    MP3 = "mp3"
    MP4 = "mp4"
    WAV = "wav"
    M4A = "m4a"
    FLAC = "flac"
    OPUS = "opus"


class JobStatus(str, Enum):
    QUEUED = "queued"
    ANALYZING = "analyzing"
    DOWNLOADING = "downloading"
    CONVERTING = "converting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SourceType(str, Enum):
    PLATFORM = "platform"
    DIRECT = "direct"
    LOCAL = "local"


class ExecutionTarget(str, Enum):
    AUTO = "auto"
    CLOUD = "cloud"
    LOCAL_AGENT = "local_agent"


class ExtractionErrorCode(str, Enum):
    AUTH_REQUIRED = "AUTH_REQUIRED"
    GEO_RESTRICTED = "GEO_RESTRICTED"
    IP_BLOCKED = "IP_BLOCKED"
    PROXY_AUTH_FAILED = "PROXY_AUTH_FAILED"
    PROXY_TIMEOUT = "PROXY_TIMEOUT"
    PROXY_CONNECTION_REJECTED = "PROXY_CONNECTION_REJECTED"
    EXTRACTOR_OUTDATED = "EXTRACTOR_OUTDATED"
    JAVASCRIPT_RUNTIME_MISSING = "JAVASCRIPT_RUNTIME_MISSING"
    DRM_PROTECTED = "DRM_PROTECTED"
    UNSUPPORTED_URL = "UNSUPPORTED_URL"
    NETWORK_ERROR = "NETWORK_ERROR"
    FFMPEG_ERROR = "FFMPEG_ERROR"
    UNKNOWN_ERROR = "UNKNOWN_ERROR"


class SourceAudioFormatInfo(BaseModel):
    format_id: str
    ext: str
    acodec: Optional[str] = None
    abr_kbps: Optional[float] = None
    asr_hz: Optional[int] = None
    filesize_bytes: Optional[int] = None
    format_note: Optional[str] = None


class AnalyzeRequest(BaseModel):
    url: str = Field(..., min_length=4, max_length=2048)


class AnalyzeResponse(BaseModel):
    url: str
    platform: str
    source_type: SourceType
    title: str
    thumbnail: Optional[str] = None
    duration: Optional[float] = None
    uploader: Optional[str] = None
    source_audio_codec: Optional[str] = None
    source_audio_bitrate_kbps: Optional[float] = None
    source_sample_rate_hz: Optional[int] = None
    estimated_size_bytes: Optional[int] = None
    available_formats: list[SourceAudioFormatInfo] = Field(default_factory=list)
    is_live: bool = False
    warnings: list[str] = Field(default_factory=list)


class ExtractRequest(BaseModel):
    url: Optional[str] = Field(default=None, max_length=2048)
    upload_id: Optional[str] = Field(default=None, max_length=64)
    format: AudioFormat = AudioFormat.MP3
    quality: str = Field(default="192", max_length=32)
    trim_start: Optional[float] = Field(default=None, ge=0)
    trim_end: Optional[float] = Field(default=None, gt=0)
    title_hint: Optional[str] = Field(default=None, max_length=200)
    thumbnail_hint: Optional[str] = Field(default=None, max_length=2048)
    execution_target: ExecutionTarget = ExecutionTarget.CLOUD
    device_id: Optional[str] = Field(default=None, max_length=64)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_source_and_trim(self) -> "ExtractRequest":
        if not self.url and not self.upload_id:
            raise ValueError("Either 'url' or 'upload_id' must be provided.")
        if self.url and self.upload_id:
            raise ValueError("Provide either 'url' or 'upload_id', not both.")
        if self.trim_start is not None and self.trim_end is not None:
            if self.trim_end <= self.trim_start:
                raise ValueError("'trim_end' must be greater than 'trim_start'.")
        return self


class JobResponse(BaseModel):
    job_id: str
    status: JobStatus
    progress: float = Field(default=0.0, ge=0.0, le=100.0)
    stage_message: str = "Queued"
    source_type: SourceType
    execution_target: ExecutionTarget = ExecutionTarget.CLOUD
    device_id: Optional[str] = None
    platform: Optional[str] = None
    title: str = "Untitled Audio"
    thumbnail: Optional[str] = None
    duration: Optional[float] = None
    output_format: AudioFormat
    quality: str
    trim_start: Optional[float] = None
    trim_end: Optional[float] = None
    file_size_bytes: Optional[int] = None
    output_filename: Optional[str] = None
    download_url: Optional[str] = None
    error: Optional[str] = None
    error_code: Optional[ExtractionErrorCode] = None
    created_at: datetime
    updated_at: datetime
    expires_at: Optional[datetime] = None


class UploadResponse(BaseModel):
    upload_id: str
    filename: str
    file_size_bytes: int
    duration: Optional[float] = None
    title: str
    audio_codec: Optional[str] = None
    audio_bitrate_kbps: Optional[float] = None
    sample_rate_hz: Optional[int] = None
    channels: Optional[int] = None
    has_audio: bool = True


class PairingCodeResponse(BaseModel):
    code: str
    expires_at: datetime
    ttl_seconds: int


class PairingExchangeRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=32)
    device_name: str = Field(default="Windows Agent", min_length=1, max_length=120)
    os_info: Optional[str] = Field(default=None, max_length=120)
    agent_version: Optional[str] = Field(default=None, max_length=32)


class PairingExchangeResponse(BaseModel):
    device_id: str
    device_secret: str
    device_name: str
    clerk_user_id: str


class DeviceInfoResponse(BaseModel):
    device_id: str
    name: str
    os_info: Optional[str] = None
    agent_version: Optional[str] = None
    online: bool
    last_seen_at: Optional[datetime] = None
    created_at: datetime
    revoked_at: Optional[datetime] = None
