"""Windows Credential Manager integration via keyring."""

import json
from dataclasses import dataclass
from typing import Optional

import keyring
from keyring.errors import PasswordDeleteError

SERVICE_NAME = "NeuroAudioAgent"
ACCOUNT_KEY = "device_credentials"


@dataclass
class AgentCredentials:
    server_url: str
    device_id: str
    device_secret: str
    device_name: str = "Windows Agent"


def save_credentials(creds: AgentCredentials) -> None:
    payload = json.dumps({
        "server_url": creds.server_url.rstrip("/"),
        "device_id": creds.device_id,
        "device_secret": creds.device_secret,
        "device_name": creds.device_name,
    })
    keyring.set_password(SERVICE_NAME, ACCOUNT_KEY, payload)


def load_credentials() -> Optional[AgentCredentials]:
    raw = keyring.get_password(SERVICE_NAME, ACCOUNT_KEY)
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return AgentCredentials(
            server_url=data["server_url"].rstrip("/"),
            device_id=data["device_id"],
            device_secret=data["device_secret"],
            device_name=data.get("device_name", "Windows Agent"),
        )
    except (ValueError, KeyError):
        return None


def clear_credentials() -> None:
    try:
        keyring.delete_password(SERVICE_NAME, ACCOUNT_KEY)
    except PasswordDeleteError:
        pass
