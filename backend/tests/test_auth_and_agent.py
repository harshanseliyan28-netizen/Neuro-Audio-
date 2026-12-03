"""Tests for Clerk JWT verification, device pairing, revocation, and agent WSS + multipart upload."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


@pytest.fixture()
def clerk_rsa_env(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    issuer = "https://clerk.example.test"

    monkeypatch.setattr(settings, "clerk_issuer", issuer)
    monkeypatch.setattr(settings, "clerk_audience", "neuro-audio-api")
    monkeypatch.setattr(settings, "clerk_jwks_url", f"{issuer}/.well-known/jwks.json")

    class FakeJWKClient:
        def get_signing_key_from_jwt(self, _token: str):
            return SimpleNamespace(key=public_key)

    import app.auth as auth_mod
    monkeypatch.setattr(auth_mod, "_get_jwks_client", lambda: FakeJWKClient())

    def make_token(
        sub: str = "user_test_123",
        iss: str = issuer,
        aud: str = "neuro-audio-api",
        exp_delta: timedelta = timedelta(minutes=10),
    ) -> str:
        now = datetime.now(timezone.utc)
        payload = {
            "sub": sub,
            "iss": iss,
            "aud": aud,
            "email": f"{sub}@example.com",
            "iat": int(now.timestamp()),
            "exp": int((now + exp_delta).timestamp()),
        }
        return jwt.encode(payload, private_key, algorithm="RS256")

    return make_token


def test_clerk_jwt_verification_cases(clerk_rsa_env):
    with TestClient(app) as client:
        # Missing token -> 401
        assert client.get("/api/auth/me").status_code == 401

        # Valid token -> 200
        tok = clerk_rsa_env(sub="user_alice")
        res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert res.status_code == 200
        assert res.json()["clerk_user_id"] == "user_alice"

        # Expired token -> 401
        expired = clerk_rsa_env(exp_delta=timedelta(minutes=-5))
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

        # Wrong issuer -> 401
        wrong_iss = clerk_rsa_env(iss="https://evil.example.com")
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {wrong_iss}"}).status_code == 401

        # Wrong audience -> 401
        wrong_aud = clerk_rsa_env(aud="other-app")
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {wrong_aud}"}).status_code == 401


def test_device_pairing_wss_job_upload_and_revocation(clerk_rsa_env):
    tok_alice = clerk_rsa_env(sub="user_alice_pair")
    tok_bob = clerk_rsa_env(sub="user_bob_other")

    with TestClient(app) as client:
        # 1. Generate pairing code
        code_res = client.post(
            "/api/devices/pair/code",
            headers={"Authorization": f"Bearer {tok_alice}"},
        )
        assert code_res.status_code == 200
        code = code_res.json()["code"]

        # 2. Exchange pairing code for device credentials
        ex_res = client.post(
            "/api/devices/pair/exchange",
            json={"code": code, "device_name": "Alice-PC", "os_info": "Windows 11", "agent_version": "1.0.0"},
        )
        assert ex_res.status_code == 200
        creds = ex_res.json()
        device_id = creds["device_id"]
        device_secret = creds["device_secret"]

        # 3. Single-use enforcement
        reuse = client.post(
            "/api/devices/pair/exchange",
            json={"code": code, "device_name": "Attacker"},
        )
        assert reuse.status_code == 400

        # 4. Before WSS connects, device must be offline (not falsely online)
        devs = client.get("/api/devices", headers={"Authorization": f"Bearer {tok_alice}"}).json()
        matched = [d for d in devs if d["device_id"] == device_id]
        assert len(matched) == 1
        assert matched[0]["online"] is False

        # 5. Connect via WS /ws/agent with device Bearer credential
        agent_headers = {"Authorization": f"Bearer {device_id}.{device_secret}"}
        with client.websocket_connect("/ws/agent", headers=agent_headers) as ws:
            hb_req = ws.receive_json()
            assert hb_req["type"] == "heartbeat_request"

            ws.send_json({
                "type": "agent_connected",
                "device_id": device_id,
                "agent_version": "1.0.0",
                "os_info": "Windows 11",
            })

            # Now device is live online
            devs_online = client.get("/api/devices", headers={"Authorization": f"Bearer {tok_alice}"}).json()
            assert [d for d in devs_online if d["device_id"] == device_id][0]["online"] is True

            # 6. Dispatch a local_agent job
            ext_res = client.post(
                "/api/extract",
                headers={"Authorization": f"Bearer {tok_alice}"},
                json={
                    "url": "https://8.8.8.8/sample.mp4",
                    "format": "mp3",
                    "quality": "192",
                    "execution_target": "local_agent",
                },
            )
            assert ext_res.status_code == 202
            job_id = ext_res.json()["job_id"]
            assert ext_res.json()["execution_target"] == "local_agent"
            assert ext_res.json()["device_id"] == device_id

            assigned = ws.receive_json()
            assert assigned["type"] == "job_assigned"
            assert assigned["job_id"] == job_id

            # 7. Report accepted & progress
            ws.send_json({
                "type": "job_accepted",
                "device_id": device_id,
                "job_id": job_id,
            })
            ws.send_json({
                "type": "job_progress",
                "device_id": device_id,
                "job_id": job_id,
                "status": "downloading",
                "progress": 42.5,
                "stage_message": "Downloading locally",
            })

            # 8. Upload completed audio via multipart endpoint
            fake_mp3 = b"ID3" + b"\x00" * 128
            up_res = client.post(
                f"/api/agent/jobs/{job_id}/upload",
                headers=agent_headers,
                data={"title": "Local Track", "duration": "12.5"},
                files={"file": ("track.mp3", fake_mp3, "audio/mpeg")},
            )
            assert up_res.status_code == 200
            assert up_res.json()["status"] == "completed"

            # Verify job completed and downloadable
            job_state = client.get(f"/api/jobs/{job_id}").json()
            assert job_state["status"] == "completed"
            dl = client.get(f"/api/jobs/{job_id}/download")
            assert dl.status_code == 200
            assert dl.content == fake_mp3

            # Cleanup job
            client.delete(f"/api/jobs/{job_id}")

        # 9. Bob cannot revoke Alice's device -> 404
        bob_rev = client.delete(
            f"/api/devices/{device_id}",
            headers={"Authorization": f"Bearer {tok_bob}"},
        )
        assert bob_rev.status_code == 404

        # 10. Alice revokes device -> 200, and subsequent upload/WSS fails with 401
        alice_rev = client.delete(
            f"/api/devices/{device_id}",
            headers={"Authorization": f"Bearer {tok_alice}"},
        )
        assert alice_rev.status_code == 200

        bad_up = client.post(
            f"/api/agent/jobs/{'0' * 32}/upload",
            headers=agent_headers,
            files={"file": ("x.mp3", b"abc", "audio/mpeg")},
        )
        assert bad_up.status_code == 401
