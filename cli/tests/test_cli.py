"""Unit tests for Neuro Audio CLI."""

from pathlib import Path

import pytest

from neuro_audio_cli.engine import (
    build_ffmpeg_args,
    classify_error,
    get_downloads_dir,
    normalize_format_and_quality,
    resolve_unique_output_path,
)
from neuro_audio_cli.main import build_parser
from neuro_audio_cli.ui import _path_to_file_uri, render_spectrum_card, terminal_link
from neuro_audio_cli.security import (
    SecurityError,
    detect_platform,
    parse_timestamp,
    sanitize_filename,
    scrub_sensitive_text,
    validate_public_url,
)


def test_parse_timestamp_valid():
    assert parse_timestamp(None) is None
    assert parse_timestamp("") is None
    assert parse_timestamp("45") == 45.0
    assert parse_timestamp("12.5") == 12.5
    assert parse_timestamp("1:30") == 90.0
    assert parse_timestamp("02:05") == 125.0
    assert parse_timestamp("1:02:03") == 3723.0


@pytest.mark.parametrize("bad", ["-5", "1:60", "1:60:00", "abc", "1:2:3:4"])
def test_parse_timestamp_invalid(bad):
    with pytest.raises(ValueError):
        parse_timestamp(bad)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/audio.mp3",
        "http://127.0.0.1/test",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/secret",
        "http://user:pass@example.com/audio.mp3",
        "ftp://example.com/file.mp3",
        "http://example.com:22/file.mp3",
    ],
)
def test_validate_public_url_blocks_unsafe(url):
    with pytest.raises(SecurityError):
        validate_public_url(url, resolve_dns=False)


def test_validate_public_url_allows_public():
    assert validate_public_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ", resolve_dns=False).startswith("https://")
    assert validate_public_url("https://8.8.8.8/audio.mp3", resolve_dns=False) == "https://8.8.8.8/audio.mp3"


def test_detect_platform():
    assert detect_platform("https://youtu.be/abc") == ("YouTube", "platform")
    assert detect_platform("https://soundcloud.com/artist/track") == ("SoundCloud", "platform")
    assert detect_platform("https://cdn.example.com/song.mp3") == ("Direct Media URL", "direct")


def test_sanitize_and_scrub():
    assert sanitize_filename('My:Track*Name? "HD"') == "My_Track_Name_ _HD"
    assert sanitize_filename("   ") == "neuro-audio"
    scrubbed = scrub_sensitive_text("failed via http://alice:s3cr3t@proxy.local:8080")
    assert "s3cr3t" not in scrubbed
    assert "[REDACTED]" in scrubbed


def test_normalize_format_and_quality():
    assert normalize_format_and_quality("mp3", None) == ("mp3", "192")
    assert normalize_format_and_quality("MP3", "320") == ("mp3", "320")
    assert normalize_format_and_quality("wav", "24bit_96k") == ("wav", "24bit_96k")
    assert normalize_format_and_quality("flac", "8") == ("flac", "8")
    with pytest.raises(ValueError):
        normalize_format_and_quality("ogg", "192")
    with pytest.raises(ValueError):
        normalize_format_and_quality("mp3", "999")


def test_build_ffmpeg_args_mp3_trim():
    cmd = build_ffmpeg_args(
        Path("in.mp4"),
        Path("out.mp3"),
        "mp3",
        "320",
        trim_start=30.0,
        trim_end=90.0,
    )
    assert "-ss" in cmd and "30.000" in cmd
    assert "-to" in cmd and "90.000" in cmd
    assert "libmp3lame" in cmd and "320k" in cmd
    assert "-vn" in cmd


def test_build_ffmpeg_args_wav_and_flac_hd():
    wav_cmd = build_ffmpeg_args(Path("in.mp4"), Path("out.wav"), "wav", "24bit_96k")
    assert "pcm_s24le" in wav_cmd and "96000" in wav_cmd

    flac_cmd = build_ffmpeg_args(Path("in.mp4"), Path("out.flac"), "flac", "24bit_96k")
    assert "flac" in flac_cmd and "s32" in flac_cmd and "96000" in flac_cmd

    mp4_cmd = build_ffmpeg_args(Path("in.wav"), Path("out.mp4"), "mp4", "256")
    assert "aac" in mp4_cmd and "256k" in mp4_cmd and "+faststart" in mp4_cmd


def test_resolve_unique_output_path(tmp_path: Path):
    first = resolve_unique_output_path(tmp_path, "Song", "mp3")
    assert first == tmp_path / "Song.mp3"
    first.write_bytes(b"data")
    second = resolve_unique_output_path(tmp_path, "Song", "mp3")
    assert second == tmp_path / "Song (1).mp3"
    over = resolve_unique_output_path(tmp_path, "Song", "mp3", overwrite=True)
    assert over == tmp_path / "Song.mp3"


def test_classify_error():
    code, _ = classify_error("ERROR: This video is DRM protected")
    assert code == "DRM_PROTECTED"
    code, _ = classify_error("ERROR: HTTP Error 401: Unauthorized")
    assert code == "AUTH_REQUIRED"
    code, _ = classify_error("ERROR: Sign in to confirm you're not a bot")
    assert code == "IP_BLOCKED"


def test_cli_parser_extract_and_analyze():
    parser = build_parser()
    args = parser.parse_args(["extract", "https://youtu.be/abc", "-f", "flac", "-q", "24bit_96k", "--start", "0:10", "--end", "1:00"])
    assert args.command == "extract"
    assert args.format == "flac"
    assert args.quality == "24bit_96k"
    assert args.start == "0:10"
    assert args.end == "1:00"

    ana = parser.parse_args(["analyze", "https://youtu.be/abc", "--json"])
    assert ana.command == "analyze"
    assert ana.json is True


def test_render_spectrum_card():
    lines = render_spectrum_card(
        title="NEURO AUDIO",
        subtitle="Converting to MP3...",
        frame=1.5,
        progress=62.5,
        bands=24,
        rows=4,
    )
    assert len(lines) == 9  # top + header + 4 spectrum rows + rail + subtitle + bottom
    joined = "\n".join(lines)
    assert "NEURO AUDIO" in joined
    assert "62.5%" in joined
    assert "Converting to MP3..." in joined


def test_file_uri_and_flags(tmp_path: Path):
    sample = tmp_path / "my song.mp3"
    sample.write_bytes(b"id3")
    uri = _path_to_file_uri(sample)
    assert uri.startswith("file:///") or uri.startswith("file://")
    assert "my%20song.mp3" in uri
    assert "my song.mp3" in terminal_link(sample)

    parser = build_parser()
    args = parser.parse_args(["extract", "https://youtu.be/abc", "--play", "--no-play", "--open", "--no-prompt"])
    assert args.play is True
    assert args.no_play is True
    assert args.open is True
    assert args.no_prompt is True

    dl = get_downloads_dir()
    assert isinstance(dl, Path)
