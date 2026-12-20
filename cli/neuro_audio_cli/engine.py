"""Core extraction, analysis, probing, and conversion engine for Neuro Audio CLI."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import yt_dlp

from .security import (
    detect_platform,
    sanitize_filename,
    scrub_sensitive_text,
    validate_redirect_destinations,
)

MAX_DURATION_SECONDS = 43200  # 12 hours
MAX_FILE_SIZE_BYTES = 2048 * 1024 * 1024  # 2 GB

VALID_BITRATES = ("64", "96", "128", "192", "256", "320")

FORMAT_CATALOG: dict[str, dict[str, Any]] = {
    "mp3": {
        "label": "MP3 (LAME)",
        "default_quality": "192",
        "qualities": ["64", "96", "128", "192", "256", "320"],
        "description": "Universal compatibility, lossy bitrate in kbps",
    },
    "m4a": {
        "label": "M4A (AAC)",
        "default_quality": "192",
        "qualities": ["64", "96", "128", "192", "256", "320"],
        "description": "Great quality/size ratio for Apple & mobile devices",
    },
    "mp4": {
        "label": "MP4 (AAC Audio)",
        "default_quality": "192",
        "qualities": ["64", "96", "128", "192", "256", "320"],
        "description": "Audio-only MP4 container with faststart streaming",
    },
    "opus": {
        "label": "OPUS (VBR)",
        "default_quality": "128",
        "qualities": ["64", "96", "128", "192", "256", "320"],
        "description": "Modern codec, transparent quality at lower bitrates",
    },
    "wav": {
        "label": "WAV (Uncompressed PCM)",
        "default_quality": "16bit",
        "qualities": ["16bit", "24bit", "24bit_96k"],
        "description": "Lossless studio PCM (16-bit, 24-bit, or 24-bit / 96 kHz)",
    },
    "flac": {
        "label": "FLAC (Lossless)",
        "default_quality": "5",
        "qualities": ["0", "5", "8", "24bit", "24bit_96k"],
        "description": "Compressed lossless (levels 0/5/8, 24-bit, or 24-bit / 96 kHz)",
    },
}

ProgressCallback = Callable[[float, str], None]


class ExtractionError(Exception):
    """Structured extraction error with a code and user-friendly message."""

    def __init__(self, message: str, code: str = "UNKNOWN_ERROR") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class AudioFormatInfo:
    format_id: str
    ext: str
    acodec: Optional[str] = None
    abr_kbps: Optional[float] = None
    asr_hz: Optional[int] = None
    filesize_bytes: Optional[int] = None
    format_note: Optional[str] = None


@dataclass
class MediaInfo:
    source: str
    source_type: str  # "platform", "direct", "local"
    platform: str
    title: str
    duration: Optional[float] = None
    uploader: Optional[str] = None
    audio_codec: Optional[str] = None
    audio_bitrate_kbps: Optional[float] = None
    sample_rate_hz: Optional[int] = None
    channels: Optional[int] = None
    file_size_bytes: Optional[int] = None
    is_live: bool = False
    available_formats: list[AudioFormatInfo] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ExtractionResult:
    output_path: Path
    title: str
    output_format: str
    quality: str
    duration: Optional[float]
    file_size_bytes: int
    source: str
    platform: str


def find_ffmpeg_bin(name: str = "ffmpeg") -> str:
    """Locate ffmpeg/ffprobe on PATH or in WinGet package directories on Windows."""
    found = shutil.which(name)
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        winget_dir = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_dir.exists():
            exe_name = f"{name}.exe" if os.name == "nt" else name
            for match in winget_dir.rglob(exe_name):
                return str(match)
    return name


def _is_bin_available(name: str) -> Optional[str]:
    loc = find_ffmpeg_bin(name)
    if Path(loc).is_file():
        return loc
    found = shutil.which(name)
    return found


def get_downloads_dir() -> Path:
    """Return the user's Downloads folder (respecting Windows Shell folder redirection)."""
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            subkey = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
                val, _ = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")
                expanded = Path(os.path.expandvars(str(val)))
                if expanded.exists() or expanded.parent.exists():
                    expanded.mkdir(parents=True, exist_ok=True)
                    return expanded
        except Exception:
            pass
    downloads = Path.home() / "Downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    return downloads


def check_environment() -> dict[str, Any]:
    """Inspect runtime prerequisites for `neuro-audio doctor`."""
    ffmpeg = _is_bin_available("ffmpeg")
    ffprobe = _is_bin_available("ffprobe")
    ffplay = _is_bin_available("ffplay")
    node = shutil.which("node")
    return {
        "python": sys.version.split()[0],
        "yt_dlp": getattr(yt_dlp.version, "__version__", "unknown"),
        "ffmpeg": ffmpeg,
        "ffprobe": ffprobe,
        "ffplay": ffplay,
        "node": node,
        "ready": bool(ffmpeg and ffprobe),
    }


def classify_error(raw: str, proxy: str = "") -> tuple[str, str]:
    """Map raw yt-dlp/ffmpeg error output to a structured code and clean message."""
    cleaned = scrub_sensitive_text(raw, (proxy,) if proxy else ())
    msg = cleaned.lower()

    if "407" in msg or "proxy authentication" in msg:
        return ("PROXY_AUTH_FAILED", "Proxy authentication failed (HTTP 407). Verify --proxy credentials.")
    if any(k in msg for k in ("unable to connect to proxy", "tunnel connection failed", "proxyerror", "cannot connect to proxy")):
        return ("PROXY_CONNECTION_REJECTED", "The configured proxy rejected or could not establish the connection.")
    if "proxy" in msg and any(k in msg for k in ("timed out", "timeout")):
        return ("PROXY_TIMEOUT", "The configured proxy timed out while forwarding the request.")
    if any(k in msg for k in ("drm", "widevine", "playready", "fairplay", "encrypted")):
        return ("DRM_PROTECTED", "This content is DRM-protected and cannot be extracted.")
    if (
        "not a bot" in msg
        or ("bot" in msg and "sign in" in msg)
        or any(k in msg for k in ("captcha", "too many requests", "http error 429", "rate limit"))
    ):
        return ("IP_BLOCKED", "The platform blocked this request (anti-bot/rate-limit). Try again later or use --proxy.")
    if any(k in msg for k in ("not available in your country", "geo-restricted", "geo restricted", "blocked in your country")):
        return ("GEO_RESTRICTED", "This media is geo-restricted and unavailable from your region.")
    if any(k in msg for k in ("javascript runtime", "js runtime", "no supported javascript", "n challenge solving failed")):
        return ("JAVASCRIPT_RUNTIME_MISSING", "A JavaScript runtime (Node.js) is recommended to resolve this media.")
    if any(k in msg for k in ("unable to extract", "signature extraction failed", "nsig extraction failed")):
        return ("EXTRACTOR_OUTDATED", "Extractor could not parse this page (yt-dlp may need updating).")
    if any(k in msg for k in ("private video", "members-only", "login", "authentication", "cookies", "http error 401")):
        return ("AUTH_REQUIRED", "Authentication required: this media is private, members-only, or requires sign-in.")
    if "http error 403" in msg or "403 forbidden" in msg or "access denied" in msg:
        return ("IP_BLOCKED", "Access denied (HTTP 403) by the media host.")
    if any(k in msg for k in ("unsupported url", "http error 404", "video unavailable", "not found", "no video formats")):
        return ("UNSUPPORTED_URL", "This URL is unsupported, unavailable, or contains no downloadable media.")
    if any(k in msg for k in ("timed out", "timeout", "connection reset", "connection refused", "ssl", "http error 50")):
        return ("NETWORK_ERROR", "Network error or timeout while communicating with the media host.")
    if "ffmpeg" in msg or "ffprobe" in msg:
        return ("FFMPEG_ERROR", "FFmpeg/FFprobe failed while processing the audio stream.")

    last_line = cleaned.strip().splitlines()[-1] if cleaned.strip() else "Extraction failed."
    return ("UNKNOWN_ERROR", last_line[:240])


def normalize_format_and_quality(output_format: str, quality: Optional[str]) -> tuple[str, str]:
    """Validate and normalize output format and quality preset."""
    fmt = output_format.lower().strip()
    if fmt not in FORMAT_CATALOG:
        supported = ", ".join(FORMAT_CATALOG.keys())
        raise ValueError(f"Unsupported format '{output_format}'. Choose from: {supported}")
    spec = FORMAT_CATALOG[fmt]
    q = (quality or spec["default_quality"]).lower().strip()
    if q not in spec["qualities"]:
        allowed = ", ".join(spec["qualities"])
        raise ValueError(f"Invalid quality '{quality}' for {fmt.upper()}. Choose from: {allowed}")
    return fmt, q


def probe_media_file(file_path: Path, timeout: int = 20) -> dict[str, Any]:
    """Run ffprobe on a local file and return parsed JSON."""
    ffprobe = find_ffmpeg_bin("ffprobe")
    cmd = [
        ffprobe,
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(file_path),
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise ExtractionError("ffprobe was not found. Install FFmpeg (e.g. `winget install Gyan.FFmpeg`).", "FFMPEG_ERROR") from exc
    except subprocess.TimeoutExpired as exc:
        raise ExtractionError("ffprobe timed out while inspecting the media file.", "FFMPEG_ERROR") from exc

    if res.returncode != 0:
        raise ExtractionError("ffprobe could not read this media file.", "FFMPEG_ERROR")
    try:
        return json.loads(res.stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise ExtractionError("Invalid ffprobe output.", "FFMPEG_ERROR") from exc


def _extract_audio_stream_info(probe: dict[str, Any]) -> tuple[Optional[float], Optional[str], Optional[float], Optional[int], Optional[int], bool]:
    fmt = probe.get("format") or {}
    duration: Optional[float] = None
    if fmt.get("duration") is not None:
        try:
            duration = float(fmt["duration"])
        except (TypeError, ValueError):
            duration = None

    streams = probe.get("streams") or []
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not audio_stream:
        return duration, None, None, None, None, False

    codec = audio_stream.get("codec_name")
    br_raw = audio_stream.get("bit_rate") or fmt.get("bit_rate")
    abr_kbps: Optional[float] = None
    if br_raw is not None:
        try:
            abr_kbps = round(float(br_raw) / 1000.0, 1)
        except (TypeError, ValueError):
            abr_kbps = None

    sr_raw = audio_stream.get("sample_rate")
    sample_rate = int(sr_raw) if sr_raw else None
    channels = int(audio_stream["channels"]) if audio_stream.get("channels") else None
    return duration, codec, abr_kbps, sample_rate, channels, True


def _base_ytdlp_opts(proxy: Optional[str] = None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 2,
    }
    ffmpeg_loc = _is_bin_available("ffmpeg")
    if ffmpeg_loc:
        opts["ffmpeg_location"] = ffmpeg_loc
    if shutil.which("node"):
        opts["js_runtimes"] = {"node": {}}
        opts["remote_components"] = ["ejs:github"]
    if proxy and proxy.strip():
        opts["proxy"] = proxy.strip()
    return opts


def analyze_local_file(path: Path) -> MediaInfo:
    """Inspect a local media file using ffprobe."""
    if not path.exists() or not path.is_file():
        raise ExtractionError(f"Local file not found: {path}", "UNSUPPORTED_URL")

    probe = probe_media_file(path)
    duration, codec, abr, sr, channels, has_audio = _extract_audio_stream_info(probe)
    warnings: list[str] = []
    if not has_audio:
        warnings.append("No audio stream was detected in this file.")
    if duration and duration > MAX_DURATION_SECONDS:
        warnings.append("Media exceeds the 12-hour recommended duration limit.")

    return MediaInfo(
        source=str(path.resolve()),
        source_type="local",
        platform="Local File",
        title=path.stem,
        duration=duration,
        audio_codec=codec,
        audio_bitrate_kbps=abr,
        sample_rate_hz=sr,
        channels=channels,
        file_size_bytes=path.stat().st_size,
        warnings=warnings,
    )


def analyze_url(url: str, proxy: Optional[str] = None) -> MediaInfo:
    """Validate URL and fetch media metadata without downloading."""
    validated_url = validate_redirect_destinations(url)
    platform_name, source_type = detect_platform(validated_url)

    opts = _base_ytdlp_opts(proxy)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(validated_url, download=False)
            if not info:
                raise ExtractionError("No media metadata returned.", "UNKNOWN_ERROR")
            if "entries" in info and info["entries"]:
                info = info["entries"][0]
    except yt_dlp.utils.DownloadError as exc:
        code, msg = classify_error(str(exc), proxy or "")
        raise ExtractionError(msg, code) from exc

    formats: list[AudioFormatInfo] = []
    for f in info.get("formats") or []:
        acodec = f.get("acodec")
        if acodec and acodec != "none":
            formats.append(
                AudioFormatInfo(
                    format_id=str(f.get("format_id", "")),
                    ext=str(f.get("ext", "")),
                    acodec=acodec,
                    abr_kbps=f.get("abr"),
                    asr_hz=f.get("asr"),
                    filesize_bytes=f.get("filesize") or f.get("filesize_approx"),
                    format_note=f.get("format_note"),
                )
            )
    formats.sort(key=lambda x: (x.abr_kbps or 0.0), reverse=True)

    best = formats[0] if formats else None
    duration = float(info["duration"]) if info.get("duration") else None
    warnings: list[str] = []
    if info.get("is_live"):
        warnings.append("This appears to be a live stream.")
    if duration and duration > MAX_DURATION_SECONDS:
        warnings.append("Media exceeds the 12-hour recommended duration limit.")

    return MediaInfo(
        source=validated_url,
        source_type=source_type,
        platform=platform_name,
        title=info.get("title") or "Untitled Audio",
        duration=duration,
        uploader=info.get("uploader") or info.get("channel"),
        audio_codec=best.acodec if best else info.get("acodec"),
        audio_bitrate_kbps=best.abr_kbps if best else info.get("abr"),
        sample_rate_hz=best.asr_hz if best else info.get("asr"),
        file_size_bytes=best.filesize_bytes if best else info.get("filesize"),
        is_live=bool(info.get("is_live")),
        available_formats=formats[:8],
        warnings=warnings,
    )


def build_ffmpeg_args(
    input_path: Path,
    output_path: Path,
    output_format: str,
    quality: str,
    trim_start: Optional[float] = None,
    trim_end: Optional[float] = None,
) -> list[str]:
    """Build FFmpeg command arguments for audio extraction/conversion."""
    ffmpeg = find_ffmpeg_bin("ffmpeg")
    fmt, q = normalize_format_and_quality(output_format, quality)

    args = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-progress", "pipe:1", "-nostats",
    ]
    if trim_start is not None and trim_start > 0:
        args.extend(["-ss", f"{trim_start:.3f}"])
    if trim_end is not None and trim_end > 0:
        args.extend(["-to", f"{trim_end:.3f}"])

    args.extend(["-i", str(input_path), "-vn", "-map_metadata", "0"])

    if fmt == "mp3":
        args.extend(["-c:a", "libmp3lame", "-b:a", f"{q}k"])
    elif fmt in {"m4a", "mp4"}:
        args.extend(["-c:a", "aac", "-b:a", f"{q}k", "-movflags", "+faststart"])
    elif fmt == "opus":
        args.extend(["-c:a", "libopus", "-b:a", f"{q}k", "-vbr", "on"])
    elif fmt == "wav":
        args.extend(["-c:a", "pcm_s24le" if q in {"24bit", "24bit_96k"} else "pcm_s16le"])
        if q == "24bit_96k":
            args.extend(["-ar", "96000"])
    elif fmt == "flac":
        if q in {"0", "5", "8"}:
            args.extend(["-c:a", "flac", "-compression_level", q])
        else:
            args.extend(["-c:a", "flac", "-compression_level", "5", "-sample_fmt", "s32"])
            if q == "24bit_96k":
                args.extend(["-ar", "96000"])

    args.append(str(output_path))
    return args


def resolve_unique_output_path(output_dir: Path, base_name: str, ext: str, overwrite: bool = False) -> Path:
    """Return a safe output path, appending ' (1)', ' (2)', etc. if a file already exists."""
    output_dir.mkdir(parents=True, exist_ok=True)
    safe = sanitize_filename(base_name)
    candidate = output_dir / f"{safe}.{ext}"
    if overwrite or not candidate.exists():
        return candidate
    idx = 1
    while True:
        alt = output_dir / f"{safe} ({idx}).{ext}"
        if not alt.exists():
            return alt
        idx += 1


def _run_ffmpeg_conversion(
    input_path: Path,
    output_path: Path,
    output_format: str,
    quality: str,
    duration: Optional[float],
    trim_start: Optional[float],
    trim_end: Optional[float],
    on_progress: Optional[ProgressCallback],
    start_pct: float = 55.0,
    end_pct: float = 98.0,
) -> None:
    cmd = build_ffmpeg_args(input_path, output_path, output_format, quality, trim_start, trim_end)

    target_dur = duration
    if trim_start is not None and trim_end is not None and trim_end > trim_start:
        target_dur = trim_end - trim_start
    elif trim_end is not None and trim_end > 0:
        target_dur = trim_end
    elif trim_start is not None and duration and duration > trim_start:
        target_dur = duration - trim_start

    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as exc:
        raise ExtractionError("FFmpeg was not found. Install it with `winget install Gyan.FFmpeg`.", "FFMPEG_ERROR") from exc

    try:
        if proc.stdout:
            for raw_line in proc.stdout:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if on_progress and line.startswith("out_time_us=") and target_dur and target_dur > 0:
                    try:
                        out_us = int(line.split("=", 1)[1])
                        ratio = min(1.0, max(0.0, (out_us / 1_000_000.0) / target_dur))
                        pct = start_pct + ratio * (end_pct - start_pct)
                        on_progress(pct, f"Converting to {output_format.upper()}...")
                    except ValueError:
                        pass
        rc = proc.wait()
        if rc != 0:
            err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            tail = err.strip().splitlines()[-1] if err.strip() else "FFmpeg exited with non-zero status."
            raise ExtractionError(f"FFmpeg conversion failed: {tail[:200]}", "FFMPEG_ERROR")
    except KeyboardInterrupt:
        proc.terminate()
        output_path.unlink(missing_ok=True)
        raise
    finally:
        if proc.poll() is None:
            proc.kill()


def _validate_trim(trim_start: Optional[float], trim_end: Optional[float]) -> None:
    if trim_start is not None and trim_start < 0:
        raise ValueError("Trim start cannot be negative.")
    if trim_end is not None and trim_end <= 0:
        raise ValueError("Trim end must be greater than 0.")
    if trim_start is not None and trim_end is not None and trim_end <= trim_start:
        raise ValueError("Trim end must be greater than trim start.")


def extract_from_url(
    url: str,
    output_dir: Path,
    output_format: str = "mp3",
    quality: Optional[str] = None,
    trim_start: Optional[float] = None,
    trim_end: Optional[float] = None,
    custom_name: Optional[str] = None,
    proxy: Optional[str] = None,
    overwrite: bool = False,
    on_progress: Optional[ProgressCallback] = None,
) -> ExtractionResult:
    """Download audio from a public URL and convert to the requested format."""
    fmt, q = normalize_format_and_quality(output_format, quality)
    _validate_trim(trim_start, trim_end)
    validated_url = validate_redirect_destinations(url)
    platform_name, _ = detect_platform(validated_url)

    if on_progress:
        on_progress(4.0, f"Analyzing {platform_name} URL...")

    with tempfile.TemporaryDirectory(prefix="neuro-audio-") as tmp:
        tmp_dir = Path(tmp)

        def _hook(d: dict[str, Any]) -> None:
            if not on_progress:
                return
            if d.get("status") == "downloading":
                dl = d.get("downloaded_bytes") or 0
                tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if tot > 0:
                    ratio = min(1.0, dl / tot)
                    on_progress(8.0 + ratio * 46.0, "Downloading source stream...")
            elif d.get("status") == "finished":
                on_progress(54.0, "Download complete. Preparing conversion...")

        opts = _base_ytdlp_opts(proxy)
        opts.update(
            {
                "format": "bestaudio/best",
                "outtmpl": str(tmp_dir / "source.%(ext)s"),
                "max_filesize": MAX_FILE_SIZE_BYTES,
                "progress_hooks": [_hook],
            }
        )

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(validated_url, download=True)
                if not info:
                    raise ExtractionError("No media returned from URL.", "UNKNOWN_ERROR")
                if "entries" in info and info["entries"]:
                    info = info["entries"][0]
        except yt_dlp.utils.DownloadError as exc:
            code, msg = classify_error(str(exc), proxy or "")
            raise ExtractionError(msg, code) from exc

        candidates = [
            p for p in tmp_dir.iterdir()
            if p.is_file() and p.name.startswith("source.") and not p.name.endswith(".part")
        ]
        if not candidates:
            raise ExtractionError("Downloaded source file was not found.", "UNKNOWN_ERROR")
        source_path = candidates[0]

        title = info.get("title") or "Neuro Audio Track"
        duration: Optional[float] = None
        if info.get("duration"):
            duration = float(info["duration"])
        else:
            try:
                probe = probe_media_file(source_path)
                duration, *_ = _extract_audio_stream_info(probe)
            except ExtractionError:
                duration = None

        if duration and duration > MAX_DURATION_SECONDS:
            raise ExtractionError("Media exceeds the 12-hour duration limit.", "UNSUPPORTED_URL")

        out_name = custom_name.strip() if custom_name and custom_name.strip() else title
        output_path = resolve_unique_output_path(output_dir, out_name, fmt, overwrite=overwrite)

        if on_progress:
            on_progress(55.0, f"Converting to {fmt.upper()} ({q})...")

        _run_ffmpeg_conversion(
            input_path=source_path,
            output_path=output_path,
            output_format=fmt,
            quality=q,
            duration=duration,
            trim_start=trim_start,
            trim_end=trim_end,
            on_progress=on_progress,
            start_pct=55.0,
            end_pct=99.0,
        )

    if on_progress:
        on_progress(100.0, "Done")

    return ExtractionResult(
        output_path=output_path,
        title=title,
        output_format=fmt,
        quality=q,
        duration=duration,
        file_size_bytes=output_path.stat().st_size,
        source=validated_url,
        platform=platform_name,
    )


def extract_from_local_file(
    input_path: Path,
    output_dir: Path,
    output_format: str = "mp3",
    quality: Optional[str] = None,
    trim_start: Optional[float] = None,
    trim_end: Optional[float] = None,
    custom_name: Optional[str] = None,
    overwrite: bool = False,
    on_progress: Optional[ProgressCallback] = None,
) -> ExtractionResult:
    """Extract and convert audio from a local video or audio file."""
    fmt, q = normalize_format_and_quality(output_format, quality)
    _validate_trim(trim_start, trim_end)

    if not input_path.exists() or not input_path.is_file():
        raise ExtractionError(f"Local file not found: {input_path}", "UNSUPPORTED_URL")

    if on_progress:
        on_progress(5.0, "Inspecting local media file...")

    info = analyze_local_file(input_path)
    if any("No audio stream" in w for w in info.warnings):
        raise ExtractionError("This local file does not contain an audio stream.", "FFMPEG_ERROR")

    out_name = custom_name.strip() if custom_name and custom_name.strip() else input_path.stem
    output_path = resolve_unique_output_path(output_dir, out_name, fmt, overwrite=overwrite)

    # Avoid overwriting the input file directly if paths match
    if output_path.resolve() == input_path.resolve():
        output_path = resolve_unique_output_path(output_dir, f"{out_name}_converted", fmt, overwrite=overwrite)

    if on_progress:
        on_progress(12.0, f"Converting to {fmt.upper()} ({q})...")

    _run_ffmpeg_conversion(
        input_path=input_path,
        output_path=output_path,
        output_format=fmt,
        quality=q,
        duration=info.duration,
        trim_start=trim_start,
        trim_end=trim_end,
        on_progress=on_progress,
        start_pct=12.0,
        end_pct=99.0,
    )

    if on_progress:
        on_progress(100.0, "Done")

    return ExtractionResult(
        output_path=output_path,
        title=info.title,
        output_format=fmt,
        quality=q,
        duration=info.duration,
        file_size_bytes=output_path.stat().st_size,
        source=str(input_path.resolve()),
        platform="Local File",
    )
