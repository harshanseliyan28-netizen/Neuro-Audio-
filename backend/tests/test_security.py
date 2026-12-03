"""Tests for URL validation, SSRF protection, and filename sanitization."""

import pytest

from app.extractor import classify_ytdlp_error
from app.models import ExtractionErrorCode
from app.security import (
    SecurityValidationError,
    detect_platform,
    sanitize_filename,
    scrub_sensitive_text,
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
    assert sanitize_filename('Track: "One" / Two?*') == "Track_ _One_ _ Two"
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


def test_scrub_sensitive_text():
    raw = "https://alice:s3cr3t@example.com/v socks5://bob:pw@proxy.local:1080 Authorization: Bearer abc.def Cookie: sid=123"
    scrubbed = scrub_sensitive_text(raw, extra_secrets=("socks5://bob:pw@proxy.local:1080",))
    assert "s3cr3t" not in scrubbed
    assert "bob:pw" not in scrubbed
    assert "abc.def" not in scrubbed
    assert "sid=123" not in scrubbed


def test_classify_ytdlp_errors():
    assert classify_ytdlp_error("HTTP Error 407: Proxy Authentication Required")[0] == ExtractionErrorCode.PROXY_AUTH_FAILED
    assert classify_ytdlp_error("Unable to connect to proxy: tunnel connection failed")[0] == ExtractionErrorCode.PROXY_CONNECTION_REJECTED
    assert classify_ytdlp_error("Proxy connection timed out")[0] == ExtractionErrorCode.PROXY_TIMEOUT
    assert classify_ytdlp_error("Sign in to confirm you're not a bot")[0] == ExtractionErrorCode.IP_BLOCKED
    assert classify_ytdlp_error("ERROR: HTTP Error 403: Forbidden")[0] == ExtractionErrorCode.IP_BLOCKED
    assert classify_ytdlp_error("ERROR: HTTP Error 401: Unauthorized")[0] == ExtractionErrorCode.AUTH_REQUIRED
    assert classify_ytdlp_error("Private video. Sign in if you've been granted access")[0] == ExtractionErrorCode.AUTH_REQUIRED
    assert classify_ytdlp_error("This video is not available in your country")[0] == ExtractionErrorCode.GEO_RESTRICTED
    assert classify_ytdlp_error("No supported JavaScript runtime could be found")[0] == ExtractionErrorCode.JAVASCRIPT_RUNTIME_MISSING
    assert classify_ytdlp_error("Unable to extract signature")[0] == ExtractionErrorCode.EXTRACTOR_OUTDATED
    assert classify_ytdlp_error("This video is DRM protected")[0] == ExtractionErrorCode.DRM_PROTECTED
    assert classify_ytdlp_error("ERROR: Unsupported URL: https://example.com")[0] == ExtractionErrorCode.UNSUPPORTED_URL
    assert classify_ytdlp_error("HTTP Error 503: Service Unavailable / timed out")[0] == ExtractionErrorCode.NETWORK_ERROR
    assert classify_ytdlp_error("ffmpeg exited with code 1")[0] == ExtractionErrorCode.FFMPEG_ERROR
