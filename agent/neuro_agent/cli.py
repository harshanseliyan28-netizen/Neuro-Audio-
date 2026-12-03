"""CLI entry point for NeuroAgent (pair, run, status, disconnect, startup, check-update)."""

import argparse
import asyncio
import hashlib
import logging
import os
import platform
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx

from . import __version__
from .client import AgentRunner
from .credentials import (
    AgentCredentials,
    clear_credentials,
    load_credentials,
    save_credentials,
)
from .extractor import find_ffmpeg_bin


def _log_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NeuroAudioAgent"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _configure_logging() -> None:
    log_path = _log_dir() / "agent.log"
    handlers: list[logging.Handler] = [
        logging.StreamHandler(sys.stdout),
        RotatingFileHandler(log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"),
    ]
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def cmd_pair(args: argparse.Namespace) -> int:
    server = args.server.rstrip("/")
    payload = {
        "code": args.code.strip(),
        "device_name": args.name or platform.node() or "Windows Agent",
        "os_info": f"{platform.system()} {platform.release()}",
        "agent_version": __version__,
    }
    try:
        resp = httpx.post(f"{server}/api/devices/pair/exchange", json=payload, timeout=15.0)
        if resp.status_code != 200:
            print(f"[ERROR] Pairing failed ({resp.status_code}): {resp.text}")
            return 1
        data = resp.json()
    except httpx.HTTPError as exc:
        print(f"[ERROR] Could not reach {server}: {exc}")
        return 1

    save_credentials(
        AgentCredentials(
            server_url=server,
            device_id=data["device_id"],
            device_secret=data["device_secret"],
            device_name=data.get("device_name", payload["device_name"]),
        )
    )
    print(f"[OK] Paired as '{data.get('device_name')}' (device_id={data['device_id']}).")
    print("Credentials stored securely in Windows Credential Manager.")
    print("Run `NeuroAgent run` to connect.")
    return 0


def cmd_run(_args: argparse.Namespace) -> int:
    _configure_logging()
    creds = load_credentials()
    if not creds:
        print("[ERROR] No paired credentials found. Run `NeuroAgent pair --server <url> --code <CODE>` first.")
        return 1

    runner = AgentRunner(creds)
    try:
        asyncio.run(runner.run_forever())
    except KeyboardInterrupt:
        runner.stop()
        print("Agent stopped.")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    creds = load_credentials()
    ffmpeg = find_ffmpeg_bin("ffmpeg")
    ffprobe = find_ffmpeg_bin("ffprobe")
    print(f"NeuroAgent version : {__version__}")
    print(f"FFmpeg             : {ffmpeg}")
    print(f"FFprobe            : {ffprobe}")
    print(f"Log directory      : {_log_dir()}")
    if not creds:
        print("Pairing status     : Not paired")
    else:
        print(f"Pairing status     : Paired ({creds.device_name})")
        print(f"Server URL         : {creds.server_url}")
        print(f"Device ID          : {creds.device_id}")
    return 0


def cmd_disconnect(_args: argparse.Namespace) -> int:
    clear_credentials()
    print("[OK] Local device credentials cleared from Windows Credential Manager.")
    return 0


def cmd_startup(args: argparse.Namespace) -> int:
    if os.name != "nt":
        print("[ERROR] Windows startup registration is only supported on Windows.")
        return 1
    import winreg  # type: ignore

    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    value_name = "NeuroAudioAgent"
    exe_cmd = f'"{sys.executable}" run' if not getattr(sys, "frozen", False) else f'"{sys.executable}" run'

    if args.enable:
        answer = input(f"Enable NeuroAgent to start automatically on Windows login?\nCommand: {exe_cmd}\nType 'yes' to consent: ")
        if answer.strip().lower() != "yes":
            print("Cancelled. Startup entry was not modified.")
            return 0
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, exe_cmd)
        print("[OK] Added NeuroAgent to Windows user startup.")
        return 0

    if args.disable:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, value_name)
            print("[OK] Removed NeuroAgent from Windows user startup.")
        except FileNotFoundError:
            print("Startup entry was not present.")
        return 0

    print("Specify --enable or --disable.")
    return 1


def cmd_check_update(args: argparse.Namespace) -> int:
    try:
        resp = httpx.get(args.manifest_url, timeout=15.0)
        resp.raise_for_status()
        manifest = resp.json()
    except Exception as exc:
        print(f"[ERROR] Failed to fetch update manifest: {exc}")
        return 1

    latest = manifest.get("version")
    sha256 = manifest.get("sha256")
    download_url = manifest.get("url")
    print(f"Current version: {__version__}, Latest version: {latest}")
    if not latest or latest == __version__:
        print("Agent is up to date.")
        return 0
    if not sha256 or not download_url:
        print("[ERROR] Manifest missing required 'sha256' or 'url' verification fields.")
        return 1

    out_path = _log_dir() / f"NeuroAgent-{latest}.exe"
    print(f"Downloading verified release to {out_path}...")
    hasher = hashlib.sha256()
    with httpx.stream("GET", download_url, follow_redirects=True, timeout=120.0) as stream:
        stream.raise_for_status()
        with out_path.open("wb") as f:
            for chunk in stream.iter_bytes():
                hasher.update(chunk)
                f.write(chunk)

    if hasher.hexdigest().lower() != sha256.lower():
        out_path.unlink(missing_ok=True)
        print("[ERROR] SHA-256 verification failed! Aborting update.")
        return 1

    print(f"[OK] Verified SHA-256. Downloaded update to: {out_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="NeuroAgent", description="Neuro Audio Windows Local Extraction Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pair = sub.add_parser("pair", help="Pair this Windows device with a one-time pairing code")
    p_pair.add_argument("--server", required=True, help="Neuro Audio server URL, e.g. https://neuro-audio.onrender.com")
    p_pair.add_argument("--code", required=True, help="One-time pairing code from the web dashboard")
    p_pair.add_argument("--name", default="", help="Optional device label")
    p_pair.set_defaults(func=cmd_pair)

    p_run = sub.add_parser("run", help="Connect to Neuro Audio and process assigned local jobs")
    p_run.set_defaults(func=cmd_run)

    p_status = sub.add_parser("status", help="Show local agent pairing and binary status")
    p_status.set_defaults(func=cmd_status)

    p_disc = sub.add_parser("disconnect", help="Remove paired credentials from Windows Credential Manager")
    p_disc.set_defaults(func=cmd_disconnect)

    p_start = sub.add_parser("startup", help="Manage Windows login startup (requires explicit consent)")
    p_start.add_argument("--enable", action="store_true")
    p_start.add_argument("--disable", action="store_true")
    p_start.set_defaults(func=cmd_startup)

    p_upd = sub.add_parser("check-update", help="Check and verify a signed/SHA-256 release manifest")
    p_upd.add_argument("--manifest-url", required=True)
    p_upd.set_defaults(func=cmd_check_update)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
