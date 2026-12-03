"""Persistent WSS client for the Neuro Audio Windows Local Agent."""

import asyncio
import json
import logging
import os
import platform
import shutil
import tempfile
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import urlparse

import httpx
import websockets
from pydantic import BaseModel, Field, ValidationError

from . import __version__
from .credentials import AgentCredentials
from .extractor import AgentExtractionCancelled, AgentExtractionError, extract_audio_locally
from .security import AgentSecurityError

logger = logging.getLogger("neuro_agent.client")


class ServerInboundMessage(BaseModel):
    type: Literal["job_assigned", "job_cancelled", "heartbeat_request", "error"]
    device_id: Optional[str] = None
    job_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    url: Optional[str] = None
    format: Optional[str] = Field(default="mp3")
    quality: Optional[str] = Field(default="192")
    trim_start: Optional[float] = None
    trim_end: Optional[float] = None
    detail: Optional[str] = None


def _build_ws_url(server_url: str) -> str:
    parsed = urlparse(server_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return f"{scheme}://{parsed.netloc}/ws/agent"


class AgentRunner:
    """Maintains WSS connection, heartbeats, job execution, and multipart uploads."""

    def __init__(self, creds: AgentCredentials) -> None:
        self.creds = creds
        self._active_cancels: dict[str, asyncio.Event] = {}
        self._seen_keys: set[str] = set()
        self._stop = False

    def stop(self) -> None:
        self._stop = True
        for ev in self._active_cancels.values():
            ev.set()

    async def run_forever(self) -> None:
        backoff = 2.0
        ws_url = _build_ws_url(self.creds.server_url)
        headers = {"Authorization": f"Bearer {self.creds.device_id}.{self.creds.device_secret}"}

        while not self._stop:
            try:
                logger.info("Connecting to %s ...", ws_url)
                async with websockets.connect(
                    ws_url,
                    additional_headers=headers,
                    ping_interval=20,
                    ping_timeout=20,
                ) as ws:
                    backoff = 2.0
                    await self._send_json(ws, {
                        "type": "agent_connected",
                        "device_id": self.creds.device_id,
                        "agent_version": __version__,
                        "os_info": f"{platform.system()} {platform.release()}",
                    })
                    logger.info("Connected as device %s", self.creds.device_id)

                    hb_task = asyncio.create_task(self._heartbeat_loop(ws))
                    try:
                        async for raw in ws:
                            await self._handle_message(ws, raw)
                    finally:
                        hb_task.cancel()
                        try:
                            await hb_task
                        except asyncio.CancelledError:
                            pass

            except websockets.InvalidStatus as exc:
                if getattr(exc.response, "status_code", None) in {401, 403}:
                    logger.error("Device credential rejected or revoked. Re-pair required.")
                    break
                logger.warning("WebSocket rejected (%s). Retrying in %.0fs...", exc, backoff)
            except websockets.ConnectionClosed as exc:
                if exc.code == 1008:
                    logger.error("Connection closed by server (%s). Re-pair required.", exc.reason)
                    break
                logger.warning("Connection closed (%s). Reconnecting in %.0fs...", exc.code, backoff)
            except Exception as exc:
                logger.warning("Agent connection error: %s. Retrying in %.0fs...", exc, backoff)

            if not self._stop:
                await asyncio.sleep(backoff)
                backoff = min(30.0, backoff * 1.5)

    async def _heartbeat_loop(self, ws: Any) -> None:
        while True:
            await asyncio.sleep(15)
            await self._send_json(ws, {
                "type": "agent_heartbeat",
                "device_id": self.creds.device_id,
                "agent_version": __version__,
            })

    async def _send_json(self, ws: Any, payload: dict[str, Any]) -> None:
        await ws.send(json.dumps(payload))

    async def _handle_message(self, ws: Any, raw: str) -> None:
        try:
            msg = ServerInboundMessage.model_validate_json(raw)
        except ValidationError as exc:
            logger.warning("Ignored invalid server message: %s", exc)
            return

        if msg.type == "heartbeat_request":
            await self._send_json(ws, {
                "type": "agent_heartbeat",
                "device_id": self.creds.device_id,
                "agent_version": __version__,
            })
            return

        if msg.type == "job_cancelled" and msg.job_id:
            ev = self._active_cancels.get(msg.job_id)
            if ev:
                ev.set()
            return

        if msg.type == "job_assigned":
            if not msg.job_id or not msg.url:
                return
            if msg.idempotency_key and msg.idempotency_key in self._seen_keys:
                logger.info("Skipping duplicate job_assigned idempotency_key=%s", msg.idempotency_key)
                return
            if msg.idempotency_key:
                self._seen_keys.add(msg.idempotency_key)

            asyncio.create_task(self._execute_job(ws, msg))

    async def _execute_job(self, ws: Any, msg: ServerInboundMessage) -> None:
        assert msg.job_id and msg.url
        job_id = msg.job_id
        cancel_event = asyncio.Event()
        self._active_cancels[job_id] = cancel_event
        job_dir = Path(tempfile.mkdtemp(prefix=f"neuro_agent_{job_id[:8]}_"))

        async def on_progress(
            status: str,
            pct: float,
            stage: str,
            title: Optional[str],
            thumb: Optional[str],
            duration: Optional[float],
        ) -> None:
            payload: dict[str, Any] = {
                "type": "job_progress",
                "device_id": self.creds.device_id,
                "job_id": job_id,
                "status": status,
                "progress": round(pct, 1),
                "stage_message": stage,
            }
            if title:
                payload["title"] = title
            if thumb:
                payload["thumbnail"] = thumb
            if duration is not None:
                payload["duration"] = duration
            try:
                await self._send_json(ws, payload)
            except Exception:
                pass

        try:
            await self._send_json(ws, {
                "type": "job_accepted",
                "device_id": self.creds.device_id,
                "job_id": job_id,
                "idempotency_key": msg.idempotency_key,
                "stage_message": "Accepted by Windows Local Agent",
            })

            output_path, safe_name, title, duration = await extract_audio_locally(
                url=msg.url,
                job_dir=job_dir,
                output_format=msg.format or "mp3",
                quality=msg.quality or "192",
                trim_start=msg.trim_start,
                trim_end=msg.trim_end,
                cancel_event=cancel_event,
                on_progress=on_progress,
            )

            await on_progress("converting", 96.0, "Uploading audio to Neuro Audio...", title, None, duration)
            await self._upload_completed_audio(job_id, output_path, safe_name, title, duration)

        except AgentExtractionCancelled:
            logger.info("Job %s cancelled", job_id)
        except (AgentExtractionError, AgentSecurityError) as exc:
            code = exc.code if isinstance(exc, AgentExtractionError) else "UNSUPPORTED_URL"
            logger.warning("Job %s failed (%s): %s", job_id, code, exc)
            try:
                await self._send_json(ws, {
                    "type": "job_failed",
                    "device_id": self.creds.device_id,
                    "job_id": job_id,
                    "error": str(exc),
                    "error_code": code,
                })
            except Exception:
                pass
        except Exception as exc:
            logger.exception("Unexpected error in local agent job %s", job_id)
            try:
                await self._send_json(ws, {
                    "type": "job_failed",
                    "device_id": self.creds.device_id,
                    "job_id": job_id,
                    "error": str(exc)[:220],
                    "error_code": "UNKNOWN_ERROR",
                })
            except Exception:
                pass
        finally:
            self._active_cancels.pop(job_id, None)
            shutil.rmtree(job_dir, ignore_errors=True)

    async def _upload_completed_audio(
        self,
        job_id: str,
        output_path: Path,
        safe_name: str,
        title: str,
        duration: Optional[float],
    ) -> None:
        upload_url = f"{self.creds.server_url}/api/agent/jobs/{job_id}/upload"
        headers = {"Authorization": f"Bearer {self.creds.device_id}.{self.creds.device_secret}"}
        data: dict[str, str] = {"title": title}
        if duration is not None:
            data["duration"] = str(duration)

        async with httpx.AsyncClient(timeout=300.0) as client:
            with output_path.open("rb") as f:
                files = {"file": (safe_name, f, "application/octet-stream")}
                resp = await client.post(upload_url, headers=headers, data=data, files=files)
                resp.raise_for_status()
