"""Persistent WebSocket hub for paired Windows Local Extraction Agents."""

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from fastapi import WebSocket
from pydantic import BaseModel, Field, ValidationError

from .config import settings
from .db import AgentJobRow, DeviceRow, get_db

logger = logging.getLogger("neuro_audio.agent_hub")


class AgentInboundMessage(BaseModel):
    type: Literal[
        "agent_connected",
        "agent_heartbeat",
        "job_accepted",
        "job_progress",
        "job_completed",
        "job_failed",
    ]
    device_id: str = Field(..., min_length=32, max_length=64)
    job_id: Optional[str] = Field(default=None, max_length=64)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    agent_version: Optional[str] = Field(default=None, max_length=32)
    os_info: Optional[str] = Field(default=None, max_length=120)
    status: Optional[str] = Field(default=None, max_length=32)
    progress: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    stage_message: Optional[str] = Field(default=None, max_length=256)
    title: Optional[str] = Field(default=None, max_length=200)
    thumbnail: Optional[str] = Field(default=None, max_length=2048)
    duration: Optional[float] = Field(default=None, ge=0.0)
    error: Optional[str] = Field(default=None, max_length=500)
    error_code: Optional[str] = Field(default=None, max_length=64)


@dataclass
class AgentConnection:
    device_id: str
    clerk_user_id: str
    websocket: WebSocket
    connected_at: float = field(default_factory=time.monotonic)
    last_heartbeat: float = field(default_factory=time.monotonic)


class AgentHub:
    """Manages active WSS connections from paired Windows local agents."""

    def __init__(self) -> None:
        self._connections: dict[str, AgentConnection] = {}

    def is_device_online(self, device_id: str) -> bool:
        conn = self._connections.get(device_id)
        if not conn:
            return False
        return (time.monotonic() - conn.last_heartbeat) <= settings.agent_heartbeat_timeout_seconds

    def find_online_device_for_user(
        self,
        clerk_user_id: str,
        preferred_device_id: Optional[str] = None,
    ) -> Optional[str]:
        if preferred_device_id:
            conn = self._connections.get(preferred_device_id)
            if conn and conn.clerk_user_id == clerk_user_id and self.is_device_online(preferred_device_id):
                return preferred_device_id
            return None

        for dev_id, conn in self._connections.items():
            if conn.clerk_user_id == clerk_user_id and self.is_device_online(dev_id):
                return dev_id
        return None

    async def register_connection(self, device: DeviceRow, websocket: WebSocket) -> AgentConnection:
        old = self._connections.get(device.device_id)
        if old and old.websocket is not websocket:
            try:
                await old.websocket.close(code=1000, reason="Replaced by newer agent session")
            except Exception:
                pass
        conn = AgentConnection(
            device_id=device.device_id,
            clerk_user_id=device.clerk_user_id,
            websocket=websocket,
        )
        self._connections[device.device_id] = conn
        self._touch_device_last_seen(device.device_id)
        logger.info("Agent connected: device_id=%s", device.device_id)
        return conn

    def unregister_connection(self, device_id: str, websocket: Optional[WebSocket] = None) -> None:
        conn = self._connections.get(device_id)
        if not conn:
            return
        if websocket is not None and conn.websocket is not websocket:
            return
        self._connections.pop(device_id, None)
        logger.info("Agent disconnected: device_id=%s", device_id)

    async def disconnect_device(self, device_id: str, reason: str = "Device revoked") -> None:
        conn = self._connections.pop(device_id, None)
        if conn:
            try:
                await conn.websocket.close(code=1008, reason=reason)
            except Exception:
                pass

    def _touch_device_last_seen(
        self,
        device_id: str,
        agent_version: Optional[str] = None,
        os_info: Optional[str] = None,
    ) -> None:
        now = datetime.now(timezone.utc)
        with get_db() as db:
            dev = db.get(DeviceRow, device_id)
            if dev is not None:
                dev.last_seen_at = now
                if agent_version:
                    dev.agent_version = agent_version[:32]
                if os_info:
                    dev.os_info = os_info[:120]
                db.commit()

    async def send_to_device(self, device_id: str, payload: dict[str, Any]) -> bool:
        conn = self._connections.get(device_id)
        if not conn or not self.is_device_online(device_id):
            return False
        try:
            await conn.websocket.send_json(payload)
            return True
        except Exception as exc:
            logger.warning("Failed sending message to agent %s: %s", device_id, exc)
            self.unregister_connection(device_id, conn.websocket)
            return False

    async def dispatch_job(
        self,
        *,
        device_id: str,
        job_id: str,
        url: str,
        output_format: str,
        quality: str,
        trim_start: Optional[float],
        trim_end: Optional[float],
        idempotency_key: str,
    ) -> bool:
        return await self.send_to_device(
            device_id,
            {
                "type": "job_assigned",
                "device_id": device_id,
                "job_id": job_id,
                "idempotency_key": idempotency_key,
                "url": url,
                "format": output_format,
                "quality": quality,
                "trim_start": trim_start,
                "trim_end": trim_end,
            },
        )

    async def cancel_job(self, device_id: str, job_id: str) -> bool:
        return await self.send_to_device(
            device_id,
            {
                "type": "job_cancelled",
                "device_id": device_id,
                "job_id": job_id,
            },
        )

    def validate_inbound(self, device: DeviceRow, raw_data: Any) -> AgentInboundMessage:
        try:
            msg = AgentInboundMessage.model_validate(raw_data)
        except ValidationError as exc:
            raise ValueError(f"Invalid agent message schema: {exc.errors()[0].get('msg')}") from exc

        if msg.device_id != device.device_id:
            raise ValueError("Device ID mismatch in agent message.")

        if msg.type in {"job_accepted", "job_progress", "job_completed", "job_failed"}:
            if not msg.job_id:
                raise ValueError("Missing job_id for job event.")
            with get_db() as db:
                row = db.get(AgentJobRow, msg.job_id)
                if row is None or row.device_id != device.device_id or row.clerk_user_id != device.clerk_user_id:
                    raise ValueError("Unauthorized or unknown job_id for this device.")

        return msg

    def record_heartbeat(self, device_id: str, msg: AgentInboundMessage) -> None:
        conn = self._connections.get(device_id)
        if conn:
            conn.last_heartbeat = time.monotonic()
        self._touch_device_last_seen(
            device_id,
            agent_version=msg.agent_version,
            os_info=msg.os_info,
        )


agent_hub = AgentHub()
