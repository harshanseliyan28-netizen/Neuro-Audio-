"""Tests for URL validation, SSRF protection, and filename sanitization."""

import pytest

from app.security import (
    SecurityValidationError,
    detect_platform,
    sanitize_filename,
    validate_public_url,
    validate_token_id,
    validate_upload_filename,
)


def test_rejects_non_http_schemes():
    for bad in ("file:///etc/passwd", "ftp://example.com/a.mp4", "javascript:alert(1)"):
        with pytest.raises(SecurityValidationError):
            validate_public_url(bad)


def test_rejects_ssrf_localhost_and_private_ips():
    for bad in (
        "http://127.0.0.1/video.mp4",
        "http://localhost:8000/api/health",
        "http://10.0.0.1/media.mp4",
        "http://192.168.1.10/stream",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/test.mp4",
        "http://user:pass@example.com/video.mp4",
        "http://example.com:6379/",
    ):
        with pytest.raises(SecurityValidationError):
            validate_public_url(bad)


def test_allows_public_ip_literal():
    assert validate_public_url("https://8.8.8.8/media.mp4") == "https://8.8.8.8/media.mp4"


def test_detect_platform():
    assert detect_platform("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == ("YouTube", False)
    assert detect_platform("https://youtu.be/dQw4w9WgXcQ") == ("YouTube", False)
    assert detect_platform("https://vimeo.com/123456") == ("Vimeo", False)
    assert detect_platform("https://cdn.example.com/audio/sample.mp4") == ("Direct Media", True)
    assert detect_platform("https://example.com/watch/123") == ("Web Video", False)


def test_sanitize_filename():
    assert sanitize_filename('Track: "One" / Two?*') == "Track_ _One_ _ Two_"
    assert sanitize_filename("...") == "neuro-audio"


def test_validate_token_id():
    valid = "a" * 32
    assert validate_token_id(valid) == valid
    for bad in ("../etc/passwd", "short", "ZZZZ" * 8):
        with pytest.raises(SecurityValidationError):
            validate_token_id(bad)


def test_validate_upload_filename():
    assert validate_upload_filename("../../evil/video.mp4") == "video.mp4"
    with pytest.raises(SecurityValidationError):
        validate_upload_filename("script.exe")
