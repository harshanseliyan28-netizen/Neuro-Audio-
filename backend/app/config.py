"""Application configuration loaded from environment variables."""

from pathlib import Path
from tempfile import gettempdir
from urllib.parse import urlparse
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Neuro Audio"
    environment: str = "production"
    debug: bool = False

    # Server & CORS
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: str = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173"

    # Storage & Cleanup
    temp_storage_dir: str = str(Path(gettempdir()) / "neuro_audio_storage")
    file_ttl_seconds: int = 1800  # 30 minutes
    cleanup_interval_seconds: int = 120

    # Limits & Concurrency
    max_concurrent_jobs: int = 3
    max_duration_seconds: int = 43200  # 12 hours
    max_file_size_mb: int = 2048  # 2 GB
    max_upload_size_mb: int = 2048  # 2 GB
    analyze_timeout_seconds: int = 45
    extraction_timeout_seconds: int = 14400  # 4 hours

    # Database & Clerk Auth
    database_url: str = ""
    clerk_issuer: str = ""
    clerk_audience: str = ""
    clerk_jwks_url: str = ""
    pairing_code_ttl_seconds: int = 300
    agent_heartbeat_timeout_seconds: int = 45

    # Binaries & Optional Outbound Proxy
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    ytdlp_proxy: str = ""
    ytdlp_proxy_fallback_to_direct: bool = False

    @property
    def validated_ytdlp_proxy(self) -> str:
        raw = self.ytdlp_proxy.strip()
        if not raw:
            return ""
        parsed = urlparse(raw)
        if parsed.scheme.lower() not in {"http", "https", "socks4", "socks4a", "socks5", "socks5h"}:
            return ""
        if not parsed.hostname:
            return ""
        return raw

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def storage_root(self) -> Path:
        return Path(self.temp_storage_dir).resolve()

    @property
    def effective_database_url(self) -> str:
        raw = self.database_url.strip()
        if not raw:
            db_path = (self.storage_root / "neuro_audio.db").as_posix()
            return f"sqlite:///{db_path}"
        if raw.startswith("postgres://"):
            return "postgresql+psycopg://" + raw[len("postgres://"):]
        if raw.startswith("postgresql://"):
            return "postgresql+psycopg://" + raw[len("postgresql://"):]
        return raw

    @property
    def effective_clerk_jwks_url(self) -> str:
        if self.clerk_jwks_url.strip():
            return self.clerk_jwks_url.strip()
        if self.clerk_issuer.strip():
            return f"{self.clerk_issuer.strip().rstrip('/')}/.well-known/jwks.json"
        return ""

    @property
    def auth_configured(self) -> bool:
        return bool(self.clerk_issuer.strip() and self.effective_clerk_jwks_url)


settings = Settings()
