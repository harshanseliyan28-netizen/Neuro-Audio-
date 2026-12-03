"""Local yt-dlp + FFmpeg extraction engine for the Windows Local Agent."""

import asyncio
import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Coroutine, Optional

import yt_dlp

from .security import sanitize_filename, validate_redirect_destinations

logger = logging.getLogger("neuro_agent.extractor")

MAX_DURATION_SECONDS = 43200  # 12 hours
MAX_FILE_SIZE_BYTES = 2048 * 1024 * 1024  # 2 GB


class AgentExtractionCancelled(Exception):
    pass


class AgentExtractionError(Exception):
    def __init__(self, message: str, code: str = "UNKNOWN_ERROR") -> None:
        super().__init__(message)
        self.code = code


def find_ffmpeg_bin(name: str = "ffmpeg") -> str:
    found = shutil.which(name)
    if found:
        return found
    # Check WinGet package directory on Windows
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        winget_dir = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_dir.exists():
            exe_name = f"{name}.exe" if os.name == "nt" else name
            for match in winget_dir.rglob(exe_name):
                return str(match)
    return name


def _classify_error(raw: str) -> tuple[str, str]:
    msg = raw.lower()
    if any(k in msg for k in ("drm", "widevine", "playready", "fairplay", "encrypted")):
        return ("DRM_PROTECTED", "This content is DRM-protected and cannot be extracted.")
    if any(k in msg for k in ("private video", "members-only", "login", "authentication", "cookies", "http error 401")):
        return ("AUTH_REQUIRED", "Authentication required: this media is private or restricted.")
    if any(k in msg for k in ("not available in your country", "geo-restricted", "geo restricted")):
        return ("GEO_RESTRICTED", "This media is geo-restricted.")
    if any(k in msg for k in ("unsupported url", "http error 404", "video unavailable", "not found")):
        return ("UNSUPPORTED_URL", "This URL is unsupported or unavailable.")
    if any(k in msg for k in ("timed out", "timeout", "connection", "ssl", "http error 50")):
        return ("NETWORK_ERROR", "Network error or timeout while fetching media.")
    if "ffmpeg" in msg or "ffprobe" in msg:
        return ("FFMPEG_ERROR", "FFmpeg/FFprobe processing failed.")
    last_line = raw.strip().splitlines()[-1] if raw.strip() else "Extraction failed"
    return ("UNKNOWN_ERROR", last_line[:220])


def _probe_duration(file_path: Path) -> Optional[float]:
    ffprobe = find_ffmpeg_bin("ffprobe")
    cmd = [
        ffprobe, "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", str(file_path),
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20, check=False)
        if res.returncode == 0 and res.stdout:
            data = json.loads(res.stdout.decode("utf-8", errors="replace"))
            dur = (data.get("format") or {}).get("duration")
            return float(dur) if dur else None
    except Exception:
        return None
    return None


def _build_ffmpeg_args(
    input_path: Path,
    output_path: Path,
    output_format: str,
    quality: str,
    trim_start: Optional[float],
    trim_end: Optional[float],
) -> list[str]:
    ffmpeg = find_ffmpeg_bin("ffmpeg")
    args = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-progress", "pipe:1", "-nostats",
    ]
    if trim_start is not None and trim_start > 0:
        args.extend(["-ss", f"{trim_start:.3f}"])
    if trim_end is not None and trim_end > 0:
        args.extend(["-to", f"{trim_end:.3f}"])

    args.extend(["-i", str(input_path), "-vn", "-map_metadata", "0"])

    fmt = output_format.lower()
    q = (quality or "192").lower().strip()
    valid_bitrates = {"64", "96", "128", "192", "256", "320"}

    if fmt == "mp3":
        args.extend(["-c:a", "libmp3lame", "-b:a", f"{q if q in valid_bitrates else '192'}k"])
    elif fmt in {"m4a", "mp4"}:
        args.extend(["-c:a", "aac", "-b:a", f"{q if q in valid_bitrates else '192'}k", "-movflags", "+faststart"])
    elif fmt == "opus":
        args.extend(["-c:a", "libopus", "-b:a", f"{q if q in valid_bitrates else '128'}k", "-vbr", "on"])
    elif fmt == "wav":
        args.extend(["-c:a", "pcm_s24le" if q in {"24bit", "24bit_96k"} else "pcm_s16le"])
        if q == "24bit_96k":
            args.extend(["-ar", "96000"])
    elif fmt == "flac":
        args.extend(["-c:a", "flac", "-compression_level", q if q in {"0", "5", "8"} else "5"])
        if q in {"24bit", "24bit_96k"}:
            args.extend(["-sample_fmt", "s32"])
        if q == "24bit_96k":
            args.extend(["-ar", "96000"])
    else:
        raise AgentExtractionError(f"Unsupported output format: {output_format}", "UNSUPPORTED_URL")

    args.append(str(output_path))
    return args


async def extract_audio_locally(
    *,
    url: str,
    job_dir: Path,
    output_format: str,
    quality: str,
    trim_start: Optional[float],
    trim_end: Optional[float],
    cancel_event: asyncio.Event,
    on_progress: Callable[[str, float, str, Optional[str], Optional[str], Optional[float]], Coroutine[Any, Any, None]],
) -> tuple[Path, str, str, Optional[float]]:
    validated_url = await validate_redirect_destinations(url)
    await on_progress("analyzing", 8.0, "Fetching media info locally...", None, None, None)

    loop = asyncio.get_running_loop()
    last_emit = 0.0

    def _download_sync() -> tuple[Path, dict[str, Any]]:
        def _hook(d: dict[str, Any]) -> None:
            nonlocal last_emit
            if cancel_event.is_set():
                raise AgentExtractionCancelled()
            if d.get("status") == "downloading":
                dl = d.get("downloaded_bytes") or 0
                tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if tot > 0:
                    ratio = min(1.0, dl / tot)
                    pct = 10.0 + ratio * 45.0
                    if pct - last_emit >= 2.0 or ratio >= 0.99:
                        last_emit = pct
                        asyncio.run_coroutine_threadsafe(
                            on_progress("downloading", pct, "Downloading source stream locally...", None, None, None),
                            loop,
                        )

        ffmpeg_loc = find_ffmpeg_bin("ffmpeg")
        ydl_opts: dict[str, Any] = {
            "format": "bestaudio/best",
            "outtmpl": str(job_dir / "source.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 20,
            "max_filesize": MAX_FILE_SIZE_BYTES,
            "progress_hooks": [_hook],
        }
        if Path(ffmpeg_loc).is_file():
            ydl_opts["ffmpeg_location"] = ffmpeg_loc
        if shutil.which("node"):
            ydl_opts["js_runtimes"] = {"node": {}}
            ydl_opts["remote_components"] = ["ejs:github"]

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(validated_url, download=True)
                if not info:
                    raise AgentExtractionError("No media returned.", "UNKNOWN_ERROR")
                if "entries" in info and info["entries"]:
                    info = info["entries"][0]
        except yt_dlp.utils.DownloadError as exc:
            if cancel_event.is_set():
                raise AgentExtractionCancelled() from exc
            code, msg = _classify_error(str(exc))
            raise AgentExtractionError(msg, code) from exc

        files = [
            p for p in job_dir.iterdir()
            if p.is_file() and p.name.startswith("source.") and not p.name.endswith(".part")
        ]
        if not files:
            raise AgentExtractionError("Downloaded source file missing.", "UNKNOWN_ERROR")
        return files[0], info

    source_path, info = await asyncio.to_thread(_download_sync)
    if cancel_event.is_set():
        raise AgentExtractionCancelled()

    title = info.get("title") or "Neuro Audio Track"
    thumb = info.get("thumbnail")
    duration = float(info["duration"]) if info.get("duration") else _probe_duration(source_path)

    if duration and duration > MAX_DURATION_SECONDS:
        raise AgentExtractionError("Media exceeds 12-hour duration limit.", "UNSUPPORTED_URL")

    await on_progress("converting", 56.0, f"Converting locally to {output_format.upper()}...", title, thumb, duration)

    output_path = job_dir / f"output.{output_format.lower()}"
    cmd = _build_ffmpeg_args(source_path, output_path, output_format, quality, trim_start, trim_end)

    def _ffmpeg_sync() -> None:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            if proc.stdout:
                for raw_line in proc.stdout:
                    if cancel_event.is_set():
                        proc.terminate()
                        raise AgentExtractionCancelled()
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if line.startswith("out_time_us=") and duration and duration > 0:
                        try:
                            out_us = int(line.split("=", 1)[1])
                            ratio = min(1.0, max(0.0, (out_us / 1_000_000.0) / duration))
                            pct = 56.0 + ratio * 38.0
                            asyncio.run_coroutine_threadsafe(
                                on_progress("converting", pct, f"Converting to {output_format.upper()}...", None, None, None),
                                loop,
                            )
                        except ValueError:
                            pass
            rc = proc.wait()
            if cancel_event.is_set():
                raise AgentExtractionCancelled()
            if rc != 0:
                err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
                logger.error("Local FFmpeg error (rc=%s): %s", rc, err)
                raise AgentExtractionError("FFmpeg conversion failed.", "FFMPEG_ERROR")
        finally:
            if proc.poll() is None:
                proc.kill()

    await asyncio.to_thread(_ffmpeg_sync)
    try:
        source_path.unlink(missing_ok=True)
    except OSError:
        pass

    safe_name = f"{sanitize_filename(title)}.{output_format.lower()}"
    return output_path, safe_name, title, duration
