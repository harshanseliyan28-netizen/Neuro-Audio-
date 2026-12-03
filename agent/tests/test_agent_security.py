"""SSRF and filename sanitization tests for the Windows Local Agent."""

import pytest

from neuro_agent.security import AgentSecurityError, sanitize_filename, validate_public_url


def test_agent_blocks_ssrf_and_non_http():
    for bad in (
        "file:///C:/Windows/System32/drivers/etc/hosts",
        "http://127.0.0.1/secret",
        "http://localhost:8000/api/health",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/admin",
        "http://[::1]/",
        "http://example.com:6379/",
    ):
        with pytest.raises(AgentSecurityError):
            validate_public_url(bad)


def test_agent_allows_public_ip_and_sanitizes_filename():
    assert validate_public_url("https://8.8.8.8/media.mp4") == "https://8.8.8.8/media.mp4"
    assert sanitize_filename('Audio: "Test" / 1?*') == "Audio_ _Test_ _ 1"
