"""URL validation, SSRF protection, platform detection, and filename sanitization."""

import ipaddress
import re
import socket
from pathlib import Path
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

DIRECT_MEDIA_EXTENSIONS = {
    ".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v", ".flv", ".wmv",
    ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma",
}

ALLOWED_UPLOAD_EXTENSIONS = {
    ".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v", ".flv", ".wmv",
    ".mpeg", ".mpg", ".3gp", ".ts", ".m4a", ".mp3", ".wav", ".flac", ".ogg", ".opus",
}

UUID_HEX_RE = re.compile(r"^[a-f0-9]{32}$")


class SecurityValidationError(ValueError):
    """Raised when a URL, hostname, or identifier fails security checks."""


def _is_ip_public(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    ):
        return False

    return True


def validate_public_url(raw_url: str) -> str:
    """Validate URL syntax, scheme, port, and resolve DNS to block SSRF targets."""
    url = raw_url.strip()
    if not url or len(url) > 2048:
        raise SecurityValidationError("URL must be between 1 and 2048 characters.")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise SecurityValidationError("Only HTTP and HTTPS URLs are supported.")

    if not parsed.netloc or not parsed.hostname:
        raise SecurityValidationError("Invalid URL: missing hostname.")

    if parsed.username or parsed.password:
        raise SecurityValidationError("URLs containing embedded credentials are not allowed.")

    if parsed.port is not None and parsed.port not in ALLOWED_PORTS:
        raise SecurityValidationError(
            f"Port {parsed.port} is not permitted. Only standard web ports (80, 443, 8080, 8443) are allowed."
        )

    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in BLOCKED_HOSTNAMES or any(hostname.endswith(sfx) for sfx in BLOCKED_HOST_SUFFIXES):
        raise SecurityValidationError("Target hostname is not permitted.")

    # Direct IP literal check
    try:
        ipaddress.ip_address(hostname)
        if not _is_ip_public(hostname):
            raise SecurityValidationError("Private, loopback, or reserved IP addresses are not allowed.")
        return url
    except ValueError:
        pass

    # Resolve DNS and verify all returned addresses are public
    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SecurityValidationError(f"Could not resolve hostname '{hostname}'.") from exc

    if not addr_info:
        raise SecurityValidationError(f"No network addresses found for '{hostname}'.")

    for entry in addr_info:
        sockaddr = entry[4]
        ip_str = sockaddr[0].split("%")[0]
        if not _is_ip_public(ip_str):
            raise SecurityValidationError(
                "Target URL resolves to a private, loopback, or restricted network address."
            )

    return url


def detect_platform(url: str) -> tuple[str, bool]:
    """Return (platform_name, is_direct_media_url) for a validated URL."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()

    if any(path.endswith(ext) for ext in DIRECT_MEDIA_EXTENSIONS):
        return ("Direct Media", True)

    platform_rules = [
        (("youtube.com", "youtu.be", "music.youtube.com"), "YouTube"),
        (("vimeo.com", "player.vimeo.com"), "Vimeo"),
        (("soundcloud.com", "on.soundcloud.com"), "SoundCloud"),
        (("twitch.tv", "clips.twitch.tv"), "Twitch"),
        (("tiktok.com", "vm.tiktok.com"), "TikTok"),
        (("instagram.com",), "Instagram"),
        (("x.com", "twitter.com"), "X / Twitter"),
        (("reddit.com", "v.redd.it"), "Reddit"),
        (("dailymotion.com", "dai.ly"), "Dailymotion"),
        (("bandcamp.com",), "Bandcamp"),
        (("bilibili.com", "b23.tv"), "Bilibili"),
        (("facebook.com", "fb.watch"), "Facebook"),
        (("loom.com",), "Loom"),
        (("streamable.com",), "Streamable"),
    ]

    for domains, label in platform_rules:
        if any(host == d or host.endswith(f".{d}") for d in domains):
            return (label, False)

    return ("Web Video", False)


def sanitize_filename(name: str, fallback: str = "neuro-audio") -> str:
    """Create a safe, cross-platform filename stem without path separators."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    if not cleaned:
        cleaned = fallback
    return cleaned[:120]


def validate_token_id(token: str) -> str:
    """Ensure job_id / upload_id is a strict 32-char lowercase hex UUID."""
    if not UUID_HEX_RE.match(token):
        raise SecurityValidationError("Invalid resource identifier.")
    return token


def validate_upload_filename(filename: str) -> str:
    """Validate uploaded filename has an allowed video/audio extension."""
    base = Path(filename or "upload.mp4").name
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise SecurityValidationError(
            f"Unsupported file extension '{ext or 'none'}'. Upload a standard video or audio file."
        )
    return base


async def validate_redirect_destinations(url: str, max_hops: int = 5) -> str:
    """Follow HTTP redirects manually and validate every hop against SSRF rules."""
    current = validate_public_url(url)
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=6.0) as client:
            for _ in range(max_hops):
                resp = await client.head(current)
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("location")
                    if not location:
                        break
                    next_url = urljoin(current, location)
                    current = validate_public_url(next_url)
                    continue
                break
    except SecurityValidationError:
        raise
    except httpx.HTTPError:
        # Remote may reject HEAD or block preflight; initial URL is already validated.
        return current
    return current


def scrub_sensitive_text(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Redact credentials, cookies, proxy URLs, and auth headers from diagnostic logs/errors."""
    if not text:
        return ""
    scrubbed = text
    for secret in extra_secrets:
        if secret and secret in scrubbed:
            scrubbed = scrubbed.replace(secret, "[REDACTED_PROXY]")
    scrubbed = re.sub(r"(https?://|socks[45]h?://)([^/@\s]+@)", r"\1[REDACTED]@", scrubbed, flags=re.IGNORECASE)
    scrubbed = re.sub(
        r"(authorization|cookie|set-cookie|proxy-authorization|x-auth-token)\s*[:=]\s*[^\r\n;]+",
        r"\1: [REDACTED]",
        scrubbed,
        flags=re.IGNORECASE,
    )
    scrubbed = re.sub(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", "Bearer [REDACTED]", scrubbed, flags=re.IGNORECASE)
    return scrubbed
