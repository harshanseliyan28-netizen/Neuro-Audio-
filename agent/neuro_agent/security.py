"""SSRF protection and URL/redirect validation for the Windows Local Agent."""

import ipaddress
import re
import socket
from urllib.parse import urljoin, urlparse

import httpx

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {80, 443, 8080, 8443}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}
BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".localhost", ".lan", ".home", ".corp")


class AgentSecurityError(ValueError):
    """Raised when a remote job URL fails SSRF or security validation."""


def _is_ip_public(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def validate_public_url(raw_url: str) -> str:
    url = raw_url.strip()
    if not url or len(url) > 2048:
        raise AgentSecurityError("URL must be between 1 and 2048 characters.")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise AgentSecurityError("Only HTTP and HTTPS URLs are permitted.")
    if not parsed.netloc or not parsed.hostname:
        raise AgentSecurityError("Invalid URL: missing hostname.")
    if parsed.username or parsed.password:
        raise AgentSecurityError("URLs with embedded credentials are not permitted.")
    if parsed.port is not None and parsed.port not in ALLOWED_PORTS:
        raise AgentSecurityError(f"Port {parsed.port} is not permitted.")

    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in BLOCKED_HOSTNAMES or any(hostname.endswith(sfx) for sfx in BLOCKED_HOST_SUFFIXES):
        raise AgentSecurityError("Target hostname is blocked.")

    try:
        ipaddress.ip_address(hostname)
        if not _is_ip_public(hostname):
            raise AgentSecurityError("Private or reserved IP addresses are blocked.")
        return url
    except ValueError:
        pass

    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise AgentSecurityError(f"DNS resolution failed for '{hostname}'.") from exc

    for entry in addr_info:
        ip_str = entry[4][0].split("%")[0]
        if not _is_ip_public(ip_str):
            raise AgentSecurityError("Target resolves to a private or restricted IP address.")

    return url


async def validate_redirect_destinations(url: str, max_hops: int = 5) -> str:
    current = validate_public_url(url)
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=6.0) as client:
            for _ in range(max_hops):
                resp = await client.head(current)
                if resp.status_code in {301, 302, 303, 307, 308}:
                    loc = resp.headers.get("location")
                    if not loc:
                        break
                    current = validate_public_url(urljoin(current, loc))
                    continue
                break
    except AgentSecurityError:
        raise
    except httpx.HTTPError:
        return current
    return current


def sanitize_filename(name: str, fallback: str = "neuro-audio") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return (cleaned or fallback)[:120]
