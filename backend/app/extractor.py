"""Media analysis and asynchronous audio extraction using yt-dlp, FFprobe, and FFmpeg."""

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Coroutine, Optional

import yt_dlp

from .config import settings
from .models import (
    AnalyzeResponse,
    AudioFormat,
    ExtractionErrorCode,
    JobStatus,
    SourceAudioFormatInfo,
    SourceType,
)
from .security import (
    SecurityValidationError,
    detect_platform,
    sanitize_filename,
    scrub_sensitive_text,
    validate_public_url,
    validate_redirect_destinations,
)

logger = logging.getLogger("neuro_audio.extractor")

TRANSIENT_RETRY_CODES = {
    ExtractionErrorCode.NETWORK_ERROR,
    ExtractionErrorCode.PROXY_TIMEOUT,
}
PROXY_FALLBACK_CODES = {
    ExtractionErrorCode.NETWORK_ERROR,
    ExtractionErrorCode.PROXY_TIMEOUT,
    ExtractionErrorCode.PROXY_CONNECTION_REJECTED,
}


class ExtractionCancelled(Exception):
    """Raised when a job is cancelled by the user."""


class ExtractionError(Exception):
    """Raised when analysis or extraction fails with a structured code and user-safe message."""

    def __init__(
        self,
        message: str,
        code: ExtractionErrorCode = ExtractionErrorCode.UNKNOWN_ERROR,
    ) -> None:
        super().__init__(message)
        self.code = code


def _scrub(text: str) -> str:
    proxy_secret = settings.ytdlp_proxy.strip()
    return scrub_sensitive_text(text, extra_secrets=(proxy_secret,) if proxy_secret else ())


def _log_diagnostic(event: str, **fields: Any) -> None:
    safe_fields = {k: (_scrub(str(v)) if isinstance(v, str) else v) for k, v in fields.items()}
    logger.info("diagnostic=%s %s", event, json.dumps(safe_fields, default=str))


class _YtdlpCaptureLogger:
    """Captures yt-dlp warning/error lines with sensitive tokens and proxy credentials scrubbed."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        cleaned = _scrub(str(msg)).strip()
        if cleaned:
            self.messages.append(cleaned)
            logger.warning("yt-dlp warning: %s", cleaned)

    def error(self, msg: str) -> None:
        cleaned = _scrub(str(msg)).strip()
        if cleaned:
            self.messages.append(cleaned)
            logger.error("yt-dlp error: %s", cleaned)


ProgressCallback = Callable[[JobStatus, float, str], Coroutine[Any, Any, None]]


def _extract_http_status(raw: str) -> Optional[int]:
    m = re.search(r"http\s+error\s+(\d{3})", raw, flags=re.IGNORECASE)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return None
    return None


def classify_ytdlp_error(raw: str) -> tuple[ExtractionErrorCode, str]:
    """Map raw yt-dlp stderr/exception text to a structured ExtractionErrorCode."""
    cleaned = _scrub(raw)
    msg = cleaned.lower()

    if "407" in msg or "proxy authentication" in msg:
        return (
            ExtractionErrorCode.PROXY_AUTH_FAILED,
            "Proxy authentication failed (HTTP 407). Verify YTDLP_PROXY credentials.",
        )

    if any(k in msg for k in ("unable to connect to proxy", "tunnel connection failed", "proxyerror", "cannot connect to proxy")):
        return (
            ExtractionErrorCode.PROXY_CONNECTION_REJECTED,
            "The configured proxy rejected or could not establish the connection.",
        )

    if "proxy" in msg and any(k in msg for k in ("timed out", "timeout")):
        return (
            ExtractionErrorCode.PROXY_TIMEOUT,
            "The configured proxy timed out while forwarding the request.",
        )

    if any(k in msg for k in ("drm", "widevine", "playready", "fairplay", "encrypted")):
        return (
            ExtractionErrorCode.DRM_PROTECTED,
            "This content is DRM-protected and cannot be extracted.",
        )

    if (
        "not a bot" in msg
        or ("bot" in msg and "sign in" in msg)
        or any(k in msg for k in ("captcha", "too many requests", "http error 429", "rate limit"))
    ):
        return (
            ExtractionErrorCode.IP_BLOCKED,
            "The platform blocked this request from the server IP (anti-bot/rate-limit check). "
            "On cloud hosting like Render, configure YTDLP_PROXY with an authorized residential proxy, "
            "use a direct media URL, upload a local file, or run Neuro Audio locally.",
        )

    if any(k in msg for k in ("not available in your country", "geo-restricted", "geo restricted", "blocked in your country")):
        return (
            ExtractionErrorCode.GEO_RESTRICTED,
            "This media is geo-restricted and unavailable from the server's region.",
        )

    if any(k in msg for k in ("javascript runtime", "js runtime", "no supported javascript", "n challenge solving failed")):
        return (
            ExtractionErrorCode.JAVASCRIPT_RUNTIME_MISSING,
            "A compatible JavaScript runtime (Node.js/Deno) is missing or failed while resolving this media.",
        )

    if any(k in msg for k in ("unable to extract", "signature extraction failed", "nsig extraction failed")):
        return (
            ExtractionErrorCode.EXTRACTOR_OUTDATED,
            "The extractor could not parse this page's format metadata (extractor may be outdated).",
        )

    # Distinguish HTTP 401 (authentication required) from HTTP 403 (typically IP/WAF/forbidden restriction)
    if any(k in msg for k in ("private video", "members-only", "login", "authentication", "cookies", "http error 401", "sign in")):
        return (
            ExtractionErrorCode.AUTH_REQUIRED,
            "Authentication required: this media is private, members-only, or requires sign-in. Only publicly accessible content you are authorized to access is supported.",
        )

    if "http error 403" in msg or "403 forbidden" in msg or "access denied" in msg:
        return (
            ExtractionErrorCode.IP_BLOCKED,
            "Platform IP restriction (HTTP 403): access from this server's IP was denied by the host.",
        )

    if any(k in msg for k in ("unsupported url", "http error 404", "video unavailable", "not found", "no video formats")):
        return (
            ExtractionErrorCode.UNSUPPORTED_URL,
            "This URL is unsupported, unavailable, or contains no downloadable media.",
        )

    if any(
        k in msg
        for k in (
            "timed out",
            "timeout",
            "connection reset",
            "connection refused",
            "proxy",
            "socks",
            "tunnel",
            "ssl",
            "name resolution",
            "temporary failure in name resolution",
            "http error 502",
            "http error 503",
            "http error 504",
            "incomplete read",
        )
    ):
        return (
            ExtractionErrorCode.NETWORK_ERROR,
            "Network error or timeout while communicating with the media host.",
        )

    if "ffmpeg" in msg or "ffprobe" in msg:
        return (
            ExtractionErrorCode.FFMPEG_ERROR,
            "FFmpeg/FFprobe failed while processing the audio stream.",
        )

    last_line = cleaned.strip().splitlines()[-1] if cleaned.strip() else "Unknown extraction error"
    return (
        ExtractionErrorCode.UNKNOWN_ERROR,
        f"Extraction failed: {last_line[:220]}",
    )


def _base_ytdlp_opts(
    capture_logger: Optional[_YtdlpCaptureLogger] = None,
    use_proxy: bool = True,
) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": False,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 2,
    }
    if capture_logger is not None:
        opts["logger"] = capture_logger

    ffmpeg_path = shutil.which(settings.ffmpeg_bin)
    if ffmpeg_path:
        opts["ffmpeg_location"] = ffmpeg_path

    if shutil.which("node"):
        opts["js_runtimes"] = {"node": {}}
        opts["remote_components"] = ["ejs:github"]

    if use_proxy and settings.validated_ytdlp_proxy:
        opts["proxy"] = settings.validated_ytdlp_proxy

    return opts


async def probe_media_file(target: str, timeout: int = 20) -> dict[str, Any]:
    """Run ffprobe on a local path or validated URL and return parsed JSON."""
    cmd = [
        settings.ffprobe_bin,
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        target,
    ]

    def _run_probe() -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )

    try:
        result = await asyncio.to_thread(_run_probe)
    except FileNotFoundError as exc:
        raise ExtractionError("FFprobe binary is not installed on the server.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ExtractionError("Timed out while inspecting media streams.") from exc

    if result.returncode != 0 or not result.stdout:
        raise ExtractionError("Could not inspect media file. Ensure it is a valid video or audio file.")

    try:
        return json.loads(result.stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise ExtractionError("Failed to parse media stream metadata.") from exc


def extract_probe_summary(probe_data: dict[str, Any]) -> dict[str, Any]:
    """Extract duration, audio codec, bitrate, sample rate, and channels from ffprobe JSON."""
    fmt = probe_data.get("format") or {}
    streams = probe_data.get("streams") or []
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration: Optional[float] = None
    if fmt.get("duration"):
        try:
            duration = float(fmt["duration"])
        except (TypeError, ValueError):
            pass
    elif audio_stream and audio_stream.get("duration"):
        try:
            duration = float(audio_stream["duration"])
        except (TypeError, ValueError):
            pass

    bitrate_kbps: Optional[float] = None
    raw_br = (audio_stream or {}).get("bit_rate") or fmt.get("bit_rate")
    if raw_br:
        try:
            bitrate_kbps = round(float(raw_br) / 1000.0, 1)
        except (TypeError, ValueError):
            pass

    sample_rate: Optional[int] = None
    if audio_stream and audio_stream.get("sample_rate"):
        try:
            sample_rate = int(audio_stream["sample_rate"])
        except (TypeError, ValueError):
            pass

    channels: Optional[int] = None
    if audio_stream and audio_stream.get("channels"):
        try:
            channels = int(audio_stream["channels"])
        except (TypeError, ValueError):
            pass

    size_bytes: Optional[int] = None
    if fmt.get("size"):
        try:
            size_bytes = int(fmt["size"])
        except (TypeError, ValueError):
            pass

    return {
        "has_audio": audio_stream is not None,
        "duration": duration,
        "audio_codec": (audio_stream or {}).get("codec_name"),
        "audio_bitrate_kbps": bitrate_kbps,
        "sample_rate_hz": sample_rate,
        "channels": channels,
        "size_bytes": size_bytes,
    }


def _ytdlp_extract_info_sync(url: str, use_proxy: bool = True) -> dict[str, Any]:
    capture_logger = _YtdlpCaptureLogger()
    ydl_opts = _base_ytdlp_opts(capture_logger, use_proxy=use_proxy)
    ydl_opts.update({
        "skip_download": True,
        "socket_timeout": 15,
        "extract_flat": False,
    })
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                raise ExtractionError("No media metadata returned.", ExtractionErrorCode.UNKNOWN_ERROR)
            if "entries" in info and info["entries"]:
                info = info["entries"][0]
            _log_diagnostic(
                "analyze_ytdlp_ok",
                proxy_configured=bool(settings.validated_ytdlp_proxy),
                ytdlp_proxy_applied="proxy" in ydl_opts,
                extractor=info.get("extractor_key") or info.get("extractor"),
            )
            return info
    except yt_dlp.utils.DownloadError as exc:
        combined = "\n".join([str(exc), *capture_logger.messages])
        code, msg = classify_ytdlp_error(combined)
        _log_diagnostic(
            "analyze_ytdlp_error",
            code=code.value,
            proxy_configured=bool(settings.validated_ytdlp_proxy),
            ytdlp_proxy_applied="proxy" in ydl_opts,
            http_status=_extract_http_status(combined),
            detail=msg,
        )
        raise ExtractionError(msg, code=code) from exc
    except ExtractionError:
        raise
    except Exception as exc:
        combined = "\n".join([f"{type(exc).__name__}: {exc}", *capture_logger.messages])
        code, msg = classify_ytdlp_error(combined)
        _log_diagnostic(
            "analyze_unexpected_error",
            code=code.value,
            proxy_configured=bool(settings.validated_ytdlp_proxy),
            ytdlp_proxy_applied="proxy" in ydl_opts,
            http_status=_extract_http_status(combined),
            exc_type=type(exc).__name__,
            detail=msg,
        )
        raise ExtractionError(msg, code=code) from exc


async def analyze_url(raw_url: str) -> AnalyzeResponse:
    """Validate URL + redirects, detect platform, and fetch metadata via yt-dlp or ffprobe."""
    url = await validate_redirect_destinations(raw_url)
    platform, is_direct = detect_platform(url)
    warnings: list[str] = []

    try:
        last_err: Optional[ExtractionError] = None
        info: Optional[dict[str, Any]] = None
        use_proxy = bool(settings.validated_ytdlp_proxy)
        for attempt in range(3):
            try:
                info = await asyncio.wait_for(
                    asyncio.to_thread(_ytdlp_extract_info_sync, url, use_proxy),
                    timeout=settings.analyze_timeout_seconds,
                )
                break
            except ExtractionError as exc:
                last_err = exc
                if (
                    use_proxy
                    and settings.ytdlp_proxy_fallback_to_direct
                    and exc.code in PROXY_FALLBACK_CODES
                ):
                    _log_diagnostic("analyze_proxy_fallback_direct", platform=platform)
                    use_proxy = False
                    continue
                if exc.code in TRANSIENT_RETRY_CODES and attempt < 2:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                raise
        if info is None:
            raise last_err or ExtractionError("No media metadata returned.")
        formats_raw = info.get("formats") or []
        audio_formats: list[SourceAudioFormatInfo] = []
        seen_keys: set[tuple[str, Optional[float]]] = set()

        for f in formats_raw:
            acodec = f.get("acodec")
            if not acodec or acodec == "none":
                continue
            abr = f.get("abr") or f.get("tbr")
            abr_val = round(float(abr), 1) if abr else None
            ext = f.get("ext") or "unknown"
            key = (f"{ext}:{acodec}", abr_val)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            filesize = f.get("filesize") or f.get("filesize_approx")
            audio_formats.append(
                SourceAudioFormatInfo(
                    format_id=str(f.get("format_id", "")),
                    ext=ext,
                    acodec=acodec,
                    abr_kbps=abr_val,
                    asr_hz=f.get("asr"),
                    filesize_bytes=int(filesize) if filesize else None,
                    format_note=f.get("format_note"),
                )
            )

        audio_formats.sort(key=lambda item: item.abr_kbps or 0.0, reverse=True)
        best_audio = audio_formats[0] if audio_formats else None

        duration = float(info["duration"]) if info.get("duration") else None
        is_live = bool(info.get("is_live"))
        if is_live:
            warnings.append("Live streams cannot be extracted as finite audio files.")
        if duration and duration > settings.max_duration_seconds:
            warnings.append(
                f"Media duration exceeds the server limit of {settings.max_duration_seconds // 60} minutes."
            )

        return AnalyzeResponse(
            url=url,
            platform=platform if platform != "Web Video" else (info.get("extractor_key") or "Web Video"),
            source_type=SourceType.DIRECT if is_direct else SourceType.PLATFORM,
            title=info.get("title") or "Untitled Media",
            thumbnail=info.get("thumbnail"),
            duration=duration,
            uploader=info.get("uploader") or info.get("channel"),
            source_audio_codec=best_audio.acodec if best_audio else info.get("acodec"),
            source_audio_bitrate_kbps=best_audio.abr_kbps if best_audio else None,
            source_sample_rate_hz=best_audio.asr_hz if best_audio else None,
            estimated_size_bytes=best_audio.filesize_bytes if best_audio else None,
            available_formats=audio_formats[:12],
            is_live=is_live,
            warnings=warnings,
        )
    except SecurityValidationError:
        raise
    except asyncio.TimeoutError as exc:
        raise ExtractionError(
            "Timed out while analyzing the URL.",
            code=ExtractionErrorCode.NETWORK_ERROR,
        ) from exc
    except ExtractionError as exc:
        if is_direct and exc.code in {
            ExtractionErrorCode.UNSUPPORTED_URL,
            ExtractionErrorCode.UNKNOWN_ERROR,
        }:
            # Fallback to ffprobe for direct media URLs
            probe = await probe_media_file(url, timeout=20)
            summary = extract_probe_summary(probe)
            if not summary["has_audio"]:
                raise ExtractionError(
                    "The direct media URL does not contain an audio stream.",
                    code=ExtractionErrorCode.UNSUPPORTED_URL,
                ) from exc
            title = Path(url.split("?")[0]).stem or "Direct Media"
            return AnalyzeResponse(
                url=url,
                platform="Direct Media",
                source_type=SourceType.DIRECT,
                title=title,
                thumbnail=None,
                duration=summary["duration"],
                uploader=None,
                source_audio_codec=summary["audio_codec"],
                source_audio_bitrate_kbps=summary["audio_bitrate_kbps"],
                source_sample_rate_hz=summary["sample_rate_hz"],
                estimated_size_bytes=summary["size_bytes"],
                available_formats=[],
                is_live=False,
                warnings=warnings,
            )
        raise
    except Exception as exc:
        logger.exception("Unexpected analyze error")
        raise ExtractionError("Unable to analyze this URL.", code=ExtractionErrorCode.UNKNOWN_ERROR) from exc


def _build_ffmpeg_args(
    input_path: Path,
    output_path: Path,
    output_format: AudioFormat,
    quality: str,
    trim_start: Optional[float],
    trim_end: Optional[float],
) -> list[str]:
    args = [
        settings.ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-progress", "pipe:1",
        "-nostats",
    ]

    if trim_start is not None and trim_start > 0:
        args.extend(["-ss", f"{trim_start:.3f}"])
    if trim_end is not None and trim_end > 0:
        args.extend(["-to", f"{trim_end:.3f}"])

    args.extend(["-i", str(input_path), "-vn", "-map_metadata", "0"])

    # Normalize quality token
    q = (quality or "192").lower().strip()
    valid_bitrates = {"64", "96", "128", "192", "256", "320"}

    if output_format == AudioFormat.MP3:
        bitrate = q if q in valid_bitrates else "192"
        args.extend(["-c:a", "libmp3lame", "-b:a", f"{bitrate}k"])
    elif output_format in {AudioFormat.M4A, AudioFormat.MP4}:
        bitrate = q if q in valid_bitrates else "192"
        args.extend(["-c:a", "aac", "-b:a", f"{bitrate}k", "-movflags", "+faststart"])
    elif output_format == AudioFormat.OPUS:
        bitrate = q if q in valid_bitrates else "128"
        args.extend(["-c:a", "libopus", "-b:a", f"{bitrate}k", "-vbr", "on"])
    elif output_format == AudioFormat.WAV:
        codec = "pcm_s24le" if q in {"24bit", "24bit_96k"} else "pcm_s16le"
        args.extend(["-c:a", codec])
        if q == "24bit_96k":
            args.extend(["-ar", "96000"])
        elif q in {"44100", "48000", "96000"}:
            args.extend(["-ar", q])
    elif output_format == AudioFormat.FLAC:
        level = q if q in {"0", "5", "8"} else "5"
        args.extend(["-c:a", "flac", "-compression_level", level])
        if q in {"24bit", "24bit_96k"}:
            args.extend(["-sample_fmt", "s32"])
        if q == "24bit_96k":
            args.extend(["-ar", "96000"])

    args.append(str(output_path))
    return args


def _run_ffmpeg_sync(
    cmd: list[str],
    output_format: AudioFormat,
    effective_duration: Optional[float],
    cancel_event: asyncio.Event,
    register_proc: Callable[[Optional[Any]], None],
    loop: asyncio.AbstractEventLoop,
    on_progress: Callable[[float, str], Coroutine[Any, Any, None]],
    progress_base: float,
    progress_span: float,
) -> None:
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise ExtractionError("FFmpeg binary is not installed on the server.") from exc

    register_proc(proc)
    try:
        if proc.stdout is not None:
            for line_bytes in proc.stdout:
                if cancel_event.is_set():
                    proc.terminate()
                    raise ExtractionCancelled()
                line = line_bytes.decode("utf-8", errors="replace").strip()
                if line.startswith("out_time_us="):
                    try:
                        out_us = int(line.split("=", 1)[1])
                        if effective_duration and effective_duration > 0:
                            ratio = min(1.0, max(0.0, (out_us / 1_000_000.0) / effective_duration))
                            pct = progress_base + ratio * progress_span
                            asyncio.run_coroutine_threadsafe(
                                on_progress(pct, f"Converting to {output_format.value.upper()}..."),
                                loop,
                            )
                    except ValueError:
                        pass
                elif line == "progress=end":
                    asyncio.run_coroutine_threadsafe(
                        on_progress(progress_base + progress_span, "Finalizing audio file..."),
                        loop,
                    )

        rc = proc.wait()
        stderr_data = proc.stderr.read() if proc.stderr is not None else b""
        if cancel_event.is_set():
            raise ExtractionCancelled()
        if rc != 0:
            err_text = stderr_data.decode("utf-8", errors="replace").strip()
            logger.error("FFmpeg failed (rc=%s): %s", rc, err_text)
            raise ExtractionError("Audio conversion failed during FFmpeg processing.")
    finally:
        register_proc(None)
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass


async def run_ffmpeg_convert(
    input_path: Path,
    output_path: Path,
    output_format: AudioFormat,
    quality: str,
    trim_start: Optional[float],
    trim_end: Optional[float],
    total_duration: Optional[float],
    cancel_event: asyncio.Event,
    register_proc: Callable[[Optional[Any]], None],
    on_progress: Callable[[float, str], Coroutine[Any, Any, None]],
    progress_base: float = 55.0,
    progress_span: float = 42.0,
) -> None:
    """Execute FFmpeg conversion/trimming with real-time progress parsing and cancellation."""
    if cancel_event.is_set():
        raise ExtractionCancelled()

    effective_duration = total_duration
    if trim_start is not None or trim_end is not None:
        start = trim_start or 0.0
        end = trim_end if trim_end is not None else (total_duration or 0.0)
        if end > start:
            effective_duration = end - start

    cmd = _build_ffmpeg_args(
        input_path=input_path,
        output_path=output_path,
        output_format=output_format,
        quality=quality,
        trim_start=trim_start,
        trim_end=trim_end,
    )

    loop = asyncio.get_running_loop()
    await asyncio.to_thread(
        _run_ffmpeg_sync,
        cmd,
        output_format,
        effective_duration,
        cancel_event,
        register_proc,
        loop,
        on_progress,
        progress_base,
        progress_span,
    )


def _download_with_ytdlp_sync(
    url: str,
    job_dir: Path,
    cancel_event: asyncio.Event,
    loop: asyncio.AbstractEventLoop,
    on_progress: ProgressCallback,
    use_proxy: bool = True,
) -> tuple[Path, dict[str, Any]]:
    """Download best audio stream using yt-dlp into job_dir."""
    last_emit = 0.0

    def _hook(d: dict[str, Any]) -> None:
        nonlocal last_emit
        if cancel_event.is_set():
            raise ExtractionCancelled("Cancelled by user")

        status = d.get("status")
        if status == "downloading":
            downloaded = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total > 0:
                ratio = min(1.0, downloaded / total)
                pct = 10.0 + ratio * 45.0
                if pct - last_emit >= 1.5 or ratio >= 0.99:
                    last_emit = pct
                    asyncio.run_coroutine_threadsafe(
                        on_progress(JobStatus.DOWNLOADING, pct, "Downloading source audio stream..."),
                        loop,
                    )
        elif status == "finished":
            asyncio.run_coroutine_threadsafe(
                on_progress(JobStatus.CONVERTING, 55.0, "Source downloaded. Preparing conversion..."),
                loop,
            )

    out_tmpl = str(job_dir / "source.%(ext)s")
    capture_logger = _YtdlpCaptureLogger()
    ydl_opts = _base_ytdlp_opts(capture_logger, use_proxy=use_proxy)
    ydl_opts.update({
        "format": "bestaudio/best",
        "outtmpl": out_tmpl,
        "max_filesize": settings.max_file_size_bytes,
        "progress_hooks": [_hook],
    })

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                raise ExtractionError("Failed to download media.", ExtractionErrorCode.UNKNOWN_ERROR)
            if "entries" in info and info["entries"]:
                info = info["entries"][0]
    except yt_dlp.utils.DownloadError as exc:
        if "Cancelled by user" in str(exc) or cancel_event.is_set():
            raise ExtractionCancelled() from exc
        combined = "\n".join([str(exc), *capture_logger.messages])
        code, msg = classify_ytdlp_error(combined)
        _log_diagnostic("download_ytdlp_error", code=code.value, use_proxy=use_proxy and bool(settings.validated_ytdlp_proxy), detail=msg)
        raise ExtractionError(msg, code=code) from exc
    except (ExtractionCancelled, ExtractionError):
        raise
    except Exception as exc:
        if cancel_event.is_set():
            raise ExtractionCancelled() from exc
        combined = "\n".join([f"{type(exc).__name__}: {exc}", *capture_logger.messages])
        code, msg = classify_ytdlp_error(combined)
        _log_diagnostic("download_unexpected_error", code=code.value, exc_type=type(exc).__name__, detail=msg)
        raise ExtractionError(msg, code=code) from exc

    # Locate downloaded file in job_dir
    downloaded_files = [
        p for p in job_dir.iterdir()
        if p.is_file() and p.name.startswith("source.") and not p.name.endswith(".part")
    ]
    if not downloaded_files:
        raise ExtractionError("Downloaded source file could not be located.")

    return downloaded_files[0], info


async def execute_url_extraction(
    url: str,
    job_dir: Path,
    output_format: AudioFormat,
    quality: str,
    trim_start: Optional[float],
    trim_end: Optional[float],
    cancel_event: asyncio.Event,
    register_proc: Callable[[Optional[Any]], None],
    on_progress: ProgressCallback,
) -> tuple[Path, str, str, Optional[str], Optional[float]]:
    """Run full URL extraction pipeline: validate -> download -> convert -> return output."""
    validated_url = await validate_redirect_destinations(url)
    await on_progress(JobStatus.ANALYZING, 5.0, "Validating URL and fetching stream info...")

    loop = asyncio.get_running_loop()
    source_path: Optional[Path] = None
    info: Optional[dict[str, Any]] = None
    use_proxy = bool(settings.validated_ytdlp_proxy)
    try:
        for attempt in range(3):
            try:
                source_path, info = await asyncio.wait_for(
                    asyncio.to_thread(
                        _download_with_ytdlp_sync,
                        validated_url,
                        job_dir,
                        cancel_event,
                        loop,
                        on_progress,
                        use_proxy,
                    ),
                    timeout=settings.extraction_timeout_seconds,
                )
                break
            except ExtractionCancelled:
                raise
            except ExtractionError as exc:
                if (
                    use_proxy
                    and settings.ytdlp_proxy_fallback_to_direct
                    and exc.code in PROXY_FALLBACK_CODES
                    and not cancel_event.is_set()
                ):
                    _log_diagnostic("extract_proxy_fallback_direct")
                    use_proxy = False
                    await on_progress(
                        JobStatus.ANALYZING,
                        6.0,
                        "Proxy connection failed; falling back to direct extraction...",
                    )
                    continue
                if exc.code in TRANSIENT_RETRY_CODES and attempt < 2 and not cancel_event.is_set():
                    await on_progress(
                        JobStatus.ANALYZING,
                        6.0,
                        f"Transient network error, retrying ({attempt + 2}/3)...",
                    )
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                raise
    except ExtractionCancelled:
        raise
    except asyncio.TimeoutError as exc:
        raise ExtractionError("Extraction timed out.", code=ExtractionErrorCode.NETWORK_ERROR) from exc

    if source_path is None or info is None:
        raise ExtractionError("Failed to download source media.", code=ExtractionErrorCode.UNKNOWN_ERROR)

    if cancel_event.is_set():
        raise ExtractionCancelled()

    title = info.get("title") or "Neuro Audio Track"
    thumbnail = info.get("thumbnail")
    duration = float(info["duration"]) if info.get("duration") else None

    if duration and duration > settings.max_duration_seconds:
        raise ExtractionError(
            f"Media exceeds maximum allowed duration of {settings.max_duration_seconds // 60} minutes."
        )

    # Probe if duration is missing
    if duration is None:
        try:
            probe = await probe_media_file(str(source_path), timeout=15)
            summary = extract_probe_summary(probe)
            duration = summary["duration"]
        except ExtractionError:
            pass

    if trim_start is not None and duration is not None and trim_start >= duration:
        raise ExtractionError("Trim start timestamp exceeds media duration.")

    safe_stem = sanitize_filename(title, fallback="neuro-audio")
    download_filename = f"{safe_stem}.{output_format.value}"
    output_path = job_dir / f"output.{output_format.value}"

    await on_progress(JobStatus.CONVERTING, 56.0, f"Converting audio to {output_format.value.upper()}...")

    async def _ffmpeg_prog(pct: float, msg: str) -> None:
        await on_progress(JobStatus.CONVERTING, pct, msg)

    await run_ffmpeg_convert(
        input_path=source_path,
        output_path=output_path,
        output_format=output_format,
        quality=quality,
        trim_start=trim_start,
        trim_end=trim_end,
        total_duration=duration,
        cancel_event=cancel_event,
        register_proc=register_proc,
        on_progress=_ffmpeg_prog,
        progress_base=56.0,
        progress_span=42.0,
    )

    # Clean up intermediate source file immediately
    try:
        if source_path.exists() and source_path != output_path:
            source_path.unlink(missing_ok=True)
    except OSError:
        pass

    final_duration = duration
    if trim_start is not None or trim_end is not None:
        s = trim_start or 0.0
        e = trim_end if trim_end is not None else (duration or 0.0)
        if e > s:
            final_duration = round(e - s, 2)

    return output_path, download_filename, title, thumbnail, final_duration


async def execute_local_extraction(
    upload_path: Path,
    original_filename: str,
    job_dir: Path,
    output_format: AudioFormat,
    quality: str,
    trim_start: Optional[float],
    trim_end: Optional[float],
    cancel_event: asyncio.Event,
    register_proc: Callable[[Optional[asyncio.subprocess.Process]], None],
    on_progress: ProgressCallback,
) -> tuple[Path, str, str, Optional[float]]:
    """Extract and convert audio from an uploaded local media file."""
    await on_progress(JobStatus.ANALYZING, 10.0, "Inspecting uploaded media streams...")
    probe = await probe_media_file(str(upload_path), timeout=20)
    summary = extract_probe_summary(probe)

    if not summary["has_audio"]:
        raise ExtractionError("The uploaded file does not contain an audio stream.")

    duration = summary["duration"]
    if duration and duration > settings.max_duration_seconds:
        raise ExtractionError(
            f"Media exceeds maximum allowed duration of {settings.max_duration_seconds // 60} minutes."
        )

    if trim_start is not None and duration is not None and trim_start >= duration:
        raise ExtractionError("Trim start timestamp exceeds media duration.")

    title = Path(original_filename).stem or "Local Audio"
    safe_stem = sanitize_filename(title, fallback="neuro-audio")
    download_filename = f"{safe_stem}.{output_format.value}"
    output_path = job_dir / f"output.{output_format.value}"

    await on_progress(JobStatus.CONVERTING, 20.0, f"Extracting audio to {output_format.value.upper()}...")

    async def _ffmpeg_prog(pct: float, msg: str) -> None:
        await on_progress(JobStatus.CONVERTING, pct, msg)

    await run_ffmpeg_convert(
        input_path=upload_path,
        output_path=output_path,
        output_format=output_format,
        quality=quality,
        trim_start=trim_start,
        trim_end=trim_end,
        total_duration=duration,
        cancel_event=cancel_event,
        register_proc=register_proc,
        on_progress=_ffmpeg_prog,
        progress_base=20.0,
        progress_span=78.0,
    )

    final_duration = duration
    if trim_start is not None or trim_end is not None:
        s = trim_start or 0.0
        e = trim_end if trim_end is not None else (duration or 0.0)
        if e > s:
            final_duration = round(e - s, 2)

    return output_path, download_filename, title, final_duration
