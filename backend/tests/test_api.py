"""API integration tests for Neuro Audio FastAPI backend."""

import shutil
import time

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


client = TestClient(app)


def test_health_endpoint_does_not_expose_proxy_secret():
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["service"] == "Neuro Audio"
    assert "max_concurrent_jobs" in data
    assert "proxy_configured" in data
    assert "ytdlp_proxy" not in data


def test_proxy_diagnostics_endpoint_redacts_secrets():
    res = client.get("/api/diagnostics/proxy")
    assert res.status_code == 200
    data = res.json()
    assert "proxy_configured" in data
    assert "status" in data
    assert "ytdlp_proxy" not in data


def test_public_direct_mp4_analyze_and_extract():
    """Safe integration test using a publicly accessible direct MP4 sample."""
    sample_mp4 = "https://www.w3schools.com/html/mov_bbb.mp4"
    with TestClient(app) as live_client:
        analyze_res = live_client.post("/api/analyze", json={"url": sample_mp4})
        assert analyze_res.status_code == 200, analyze_res.text
        meta = analyze_res.json()
        assert meta["source_type"] == "direct"
        assert meta["platform"] == "Direct Media"
        assert meta["title"]

        if not shutil.which(settings.ffmpeg_bin):
            pytest.skip("FFmpeg binary not on local PATH; skipping conversion step")

        extract_res = live_client.post(
            "/api/extract",
            json={"url": sample_mp4, "format": "mp3", "quality": "128"},
        )
        assert extract_res.status_code == 202
        job_id = extract_res.json()["job_id"]

        deadline = time.time() + 45
        job_data = {}
        while time.time() < deadline:
            poll = live_client.get(f"/api/jobs/{job_id}")
            assert poll.status_code == 200
            job_data = poll.json()
            if job_data["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.5)

        assert job_data.get("status") == "completed", job_data
        assert (job_data.get("file_size_bytes") or 0) > 0
        dl = live_client.get(f"/api/jobs/{job_id}/download")
        assert dl.status_code == 200
        assert len(dl.content) == job_data["file_size_bytes"]
        live_client.delete(f"/api/jobs/{job_id}")


def test_analyze_rejects_ssrf_url():
    res = client.post("/api/analyze", json={"url": "http://127.0.0.1/secret"})
    assert res.status_code == 400
    assert "private" in res.json()["detail"].lower() or "not allowed" in res.json()["detail"].lower()


def test_extract_requires_url_or_upload_id():
    res = client.post("/api/extract", json={"format": "mp3", "quality": "192"})
    assert res.status_code == 422


def test_extract_rejects_invalid_trim_range():
    res = client.post(
        "/api/extract",
        json={
            "url": "https://8.8.8.8/video.mp4",
            "format": "mp3",
            "quality": "192",
            "trim_start": 30,
            "trim_end": 10,
        },
    )
    assert res.status_code == 422


def test_job_not_found_and_invalid_id():
    res = client.get("/api/jobs/not-a-valid-id")
    assert res.status_code == 400

    res = client.get(f"/api/jobs/{'0' * 32}")
    assert res.status_code == 404


def test_upload_rejects_unsupported_extension():
    res = client.post(
        "/api/upload",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert res.status_code == 400
