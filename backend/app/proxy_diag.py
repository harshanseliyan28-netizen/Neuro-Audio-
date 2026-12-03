"""Proxy connectivity diagnostics without exposing proxy credentials or hostnames."""

import asyncio
import logging
import socket
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from .config import settings
from .security import scrub_sensitive_text

logger = logging.getLogger("neuro_audio.proxy_diag")

IP_CHECK_URL = "https://api.ipify.org?format=json"


async def run_proxy_diagnostics() -> dict[str, Any]:
    """Verify proxy DNS, TCP, HTTP CONNECT/auth, and exit IP safely."""
    proxy_url = settings.validated_ytdlp_proxy
    if not proxy_url:
        direct_ip = await _fetch_direct_ip()
        return {
            "proxy_configured": False,
            "status": "PROXY_NOT_CONFIGURED",
            "dns_ok": False,
            "tcp_ok": False,
            "https_connect_ok": False,
            "proxy_auth_ok": False,
            "exit_ip": None,
            "direct_ip": direct_ip,
            "error": None,
        }

    parsed = urlparse(proxy_url)
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    port = parsed.port or (1080 if scheme.startswith("socks") else (443 if scheme == "https" else 80))

    result: dict[str, Any] = {
        "proxy_configured": True,
        "scheme": scheme,
        "port": port,
        "status": "UNKNOWN",
        "dns_ok": False,
        "tcp_ok": False,
        "https_connect_ok": False,
        "proxy_auth_ok": False,
        "exit_ip": None,
        "direct_ip": None,
        "error": None,
    }

    # 1. DNS resolution
    try:
        await asyncio.to_thread(socket.getaddrinfo, host, port, 0, socket.SOCK_STREAM)
        result["dns_ok"] = True
    except socket.gaierror as exc:
        result["status"] = "PROXY_DNS_ERROR"
        result["error"] = f"Proxy DNS resolution failed: {exc}"
        logger.warning("Proxy diagnostic DNS failed: %s", result["error"])
        return result

    # 2. TCP connection
    try:
        def _tcp_connect() -> None:
            with socket.create_connection((host, port), timeout=5.0):
                pass

        await asyncio.to_thread(_tcp_connect)
        result["tcp_ok"] = True
    except TimeoutError:
        result["status"] = "PROXY_CONNECTION_TIMEOUT"
        result["error"] = "Timed out establishing TCP connection to proxy."
        return result
    except OSError as exc:
        result["status"] = "PROXY_REJECTED_CONNECTION"
        result["error"] = scrub_sensitive_text(f"TCP connection to proxy failed: {exc}", extra_secrets=(proxy_url, host))
        return result

    # 3. HTTPS CONNECT + Auth + Exit IP via proxy (and direct IP in parallel)
    direct_task = asyncio.create_task(_fetch_direct_ip())
    try:
        async with httpx.AsyncClient(proxy=proxy_url, timeout=10.0) as client:
            resp = await client.get(IP_CHECK_URL)
            if resp.status_code == 407:
                result["status"] = "PROXY_AUTH_FAILED"
                result["error"] = "Proxy authentication failed (HTTP 407)."
            elif resp.status_code >= 400:
                result["status"] = "PROXY_HTTP_ERROR"
                result["error"] = f"Proxy returned HTTP {resp.status_code} during HTTPS check."
            else:
                data = resp.json()
                result["https_connect_ok"] = True
                result["proxy_auth_ok"] = True
                result["exit_ip"] = data.get("ip")
                result["status"] = "PROXY_OK"
    except httpx.ProxyError as exc:
        msg = scrub_sensitive_text(str(exc), extra_secrets=(proxy_url, host))
        if "407" in msg or "auth" in msg.lower():
            result["status"] = "PROXY_AUTH_FAILED"
            result["error"] = "Proxy authentication failed (HTTP 407)."
        else:
            result["status"] = "PROXY_REJECTED_CONNECTION"
            result["error"] = f"Proxy rejected HTTPS CONNECT tunnel: {msg[:180]}"
    except httpx.TimeoutException:
        result["status"] = "PROXY_CONNECTION_TIMEOUT"
        result["error"] = "HTTPS request through proxy timed out."
    except httpx.HTTPError as exc:
        msg = scrub_sensitive_text(str(exc), extra_secrets=(proxy_url, host))
        result["status"] = "PROXY_CONNECTION_ERROR"
        result["error"] = f"HTTPS request through proxy failed: {msg[:180]}"
    finally:
        result["direct_ip"] = await direct_task

    logger.info(
        "Proxy diagnostic completed: status=%s dns_ok=%s tcp_ok=%s https_ok=%s auth_ok=%s exit_ip=%s",
        result["status"],
        result["dns_ok"],
        result["tcp_ok"],
        result["https_connect_ok"],
        result["proxy_auth_ok"],
        result["exit_ip"],
    )
    return result


async def _fetch_direct_ip() -> Optional[str]:
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(IP_CHECK_URL)
            if resp.status_code == 200:
                return resp.json().get("ip")
    except Exception:
        return None
    return None
