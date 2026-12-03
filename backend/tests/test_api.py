"""API integration tests for Neuro Audio FastAPI backend."""

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health_endpoint():
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["service"] == "Neuro Audio"
    assert "max_concurrent_jobs" in data


def test_analyze_rejects_ssrf_url():
    res = client.post("/api/analyze", json={"url": "http://127.0.0.1:8000/secret"})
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
