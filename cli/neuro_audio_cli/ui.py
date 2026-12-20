"""Terminal formatting, ANSI colors, and progress bar helpers."""

from __future__ import annotations

import os
import sys
from typing import Optional


def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


USE_COLOR = _supports_color()


def _c(code: str, text: str) -> str:
    if not USE_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


def bold(text: str) -> str:
    return _c("1", text)


def dim(text: str) -> str:
    return _c("2", text)


def cyan(text: str) -> str:
    return _c("36", text)


def green(text: str) -> str:
    return _c("32", text)


def yellow(text: str) -> str:
    return _c("33", text)


def red(text: str) -> str:
    return _c("31", text)


def format_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "Unknown"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def format_bytes(size: Optional[int]) -> str:
    if size is None or size < 0:
        return "Unknown"
    units = ("B", "KB", "MB", "GB")
    val = float(size)
    for unit in units:
        if val < 1024 or unit == units[-1]:
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{size} B"


class ProgressBar:
    """Simple single-line terminal progress bar with non-TTY fallback."""

    def __init__(self, width: int = 28) -> None:
        self.width = width
        self._last_len = 0
        self._last_pct = -1.0
        self._tty = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()

    def update(self, percent: float, message: str) -> None:
        pct = max(0.0, min(100.0, percent))
        if not self._tty:
            if pct - self._last_pct >= 15.0 or pct >= 100.0:
                self._last_pct = pct
                print(f"  [{pct:5.1f}%] {message}")
            return

        filled = int(round((pct / 100.0) * self.width))
        bar = "#" * filled + "-" * (self.width - filled)
        line = f"\r  [{cyan(bar)}] {pct:5.1f}%  {message}"
        pad = max(0, self._last_len - len(line))
        self._last_len = len(line)
        sys.stdout.write(line + (" " * pad))
        sys.stdout.flush()

    def finish(self, message: Optional[str] = None) -> None:
        if self._tty:
            sys.stdout.write("\n")
            sys.stdout.flush()
            self._last_len = 0
        if message:
            print(f"  {green('[OK]')} {message}")


def print_banner(version: str) -> None:
    print(bold(cyan(f"\n  NEURO AUDIO CLI v{version}")))
    print(dim("  Extract audio. Keep what matters.\n"))
