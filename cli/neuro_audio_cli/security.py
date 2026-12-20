"""Security, URL validation, platform detection, and parsing helpers for Neuro Audio CLI."""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Optional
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

DIRECT_MEDIA_EXTENSIONS = (
    ".mp3",
    ".m4a",
    ".aac",
    ".ogg",
    ".opus",
    ".wav",
    ".flac",
    ".webm",
    ".mp4",
    ".mkv",
    ".mov",
    ".avi",
    ".ts",
)

PLATFORM_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("YouTube", ("youtube.com", "youtu.be", "youtube-nocookie.com")),
    ("Vimeo", ("vimeo.com",)),
    ("SoundCloud", ("soundcloud.com",)),
    ("Twitch", ("twitch.tv",)),
    ("TikTok", ("tiktok.com",)),
    ("Instagram", ("instagram.com",)),
    ("X / Twitter", ("x.com", "twitter.com")),
    ("Reddit", ("reddit.com", "redd.it")),
    ("Dailymotion", ("dailymotion.com", "dai.ly")),
    ("Bandcamp", ("bandcamp.com",)),
    ("Facebook", ("facebook.com", "fb.watch")),
    ("Bilibili", ("bilibili.com",)),
    ("Mixcloud", ("mixcloud.com",)),
]


class SecurityError(ValueError):
    """Raised when a URL fails SSRF or security validation."""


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


def validate_public_url(raw_url: str, resolve_dns: bool = True) -> str:
    """Validate that raw_url is a safe, public HTTP/HTTPS URL."""
    url = raw_url.strip()
    if not url or len(url) > 2048:
        raise SecurityError("URL must be between 1 and 2048 characters.")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise SecurityError("Only HTTP and HTTPS URLs are permitted.")
    if not parsed.netloc or not parsed.hostname:
        raise SecurityError("Invalid URL: missing hostname.")
    if parsed.username or parsed.password:
        raise SecurityError("URLs with embedded credentials are not permitted.")
    if parsed.port is not None and parsed.port not in ALLOWED_PORTS:
        raise SecurityError(f"Port {parsed.port} is not permitted.")

    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in BLOCKED_HOSTNAMES or any(hostname.endswith(sfx) for sfx in BLOCKED_HOST_SUFFIXES):
        raise SecurityError("Target hostname is blocked.")

    parsed_ip = None
    try:
        parsed_ip = ipaddress.ip_address(hostname)
    except ValueError:
        parsed_ip = None

    if parsed_ip is not None:
        if not _is_ip_public(hostname):
            raise SecurityError("Private or reserved IP addresses are blocked.")
        return url

    if not resolve_dns:
        return url

    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SecurityError(f"DNS resolution failed for '{hostname}'.") from exc

    for entry in addr_info:
        ip_str = entry[4][0].split("%")[0]
        if not _is_ip_public(ip_str):
            raise SecurityError("Target resolves to a private or restricted IP address.")

    return url


def validate_redirect_destinations(url: str, max_hops: int = 5) -> str:
    """Follow HTTP HEAD redirects safely and verify each hop is public."""
    current = validate_public_url(url)
    try:
        with httpx.Client(follow_redirects=False, timeout=6.0) as client:
            for _ in range(max_hops):
                resp = client.head(current)
                if resp.status_code in {301, 302, 303, 307, 308}:
                    loc = resp.headers.get("location")
                    if not loc:
                        break
                    current = validate_public_url(urljoin(current, loc))
                    continue
                break
    except SecurityError:
        raise
    except httpx.HTTPError:
        return current
    return current


def detect_platform(url: str) -> tuple[str, str]:
    """Return (platform_name, source_type) where source_type is 'direct' or 'platform'."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower().lstrip("www.")
    path = (parsed.path or "").lower()

    for label, domains in PLATFORM_PATTERNS:
        if any(host == d or host.endswith(f".{d}") for d in domains):
            return label, "platform"

    if any(path.endswith(ext) for ext in DIRECT_MEDIA_EXTENSIONS):
        return "Direct Media URL", "direct"

    return (host or "Web Media"), "platform"


def is_url(target: str) -> bool:
    """Return True if target looks like an HTTP/HTTPS URL."""
    stripped = target.strip().lower()
    return stripped.startswith("http://") or stripped.startswith("https://")


def sanitize_filename(name: str, fallback: str = "neuro-audio") -> str:
    """Remove filesystem-unsafe characters and bound length."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return (cleaned or fallback)[:120]


def scrub_sensitive_text(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Scrub proxy credentials and embedded user:pass tokens from logs/errors."""
    out = text
    for secret in extra_secrets:
        if secret:
            out = out.replace(secret, "[REDACTED]")
    out = re.sub(r"(https?|socks[45]h?)://[^\s/@:]+:[^\s/@]+@", r"\1://[REDACTED]@", out, flags=re.IGNORECASE)
    return out


def parse_timestamp(value: Optional[str]) -> Optional[float]:
    """Parse seconds ('90', '90.5'), 'MM:SS', or 'HH:MM:SS' into float seconds."""
    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None

    parts = raw.split(":")
    if len(parts) > 3:
        raise ValueError(f"Invalid timestamp '{value}'. Use seconds, MM:SS, or HH:MM:SS.")

    try:
        nums = [float(p) for p in parts]
    except ValueError as exc:
        raise ValueError(f"Invalid timestamp '{value}'. Use seconds, MM:SS, or HH:MM:SS.") from exc

    if any(n < 0 for n in nums):
        raise ValueError(f"Timestamp '{value}' cannot be negative.")

    if len(nums) == 1:
        return nums[0]
    if len(nums) == 2:
        minutes, seconds = nums
        if seconds >= 60:
            raise ValueError(f"Invalid seconds in timestamp '{value}'.")
        return minutes * 60 + seconds
    hours, minutes, seconds = nums
    if minutes >= 60 or seconds >= 60:
        raise ValueError(f"Invalid minutes/seconds in timestamp '{value}'.")
    return hours * 3600 + minutes * 60 + seconds
