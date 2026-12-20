"""Terminal formatting, ANSI colors, and dot-matrix Spectrum Music Player UI."""

from __future__ import annotations

import math
import os
import sys
import time
from typing import Optional


def _enable_windows_vt() -> None:
    """Enable ANSI/VT100 escape sequences on Windows PowerShell / cmd consoles."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


_enable_windows_vt()


def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _supports_unicode() -> bool:
    enc = (getattr(sys.stdout, "encoding", None) or "").lower()
    return "utf" in enc


USE_COLOR = _supports_color()
USE_UNICODE = _supports_unicode()

# Dot-matrix characters inspired by ASCII Magic `look="dots"`
_DOT_FULL = "●" if USE_UNICODE else "o"
_DOT_MED = "◉" if USE_UNICODE else "O"
_DOT_LOW = "•" if USE_UNICODE else "."
_DOT_BG = "·" if USE_UNICODE else " "
_PLAY_ICON = "▸" if USE_UNICODE else ">"
_RAIL_FILL = "●" if USE_UNICODE else "="
_RAIL_EMPTY = "·" if USE_UNICODE else "-"
_BORDER_TL = "╭" if USE_UNICODE else "+"
_BORDER_TR = "╮" if USE_UNICODE else "+"
_BORDER_BL = "╰" if USE_UNICODE else "+"
_BORDER_BR = "╯" if USE_UNICODE else "+"
_BORDER_H = "─" if USE_UNICODE else "-"
_BORDER_V = "│" if USE_UNICODE else "|"

# Palette across spectrum frequency bands (ANSI 256-color cyan -> sky -> violet -> magenta)
_BAND_COLORS = (51, 45, 39, 75, 111, 147, 141, 177, 213)


def _c(code: str, text: str) -> str:
    if not USE_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


def _fg256(color_id: int, text: str) -> str:
    if not USE_COLOR:
        return text
    return f"\033[38;5;{color_id}m{text}\033[0m"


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


def _band_color(col: int, total_cols: int) -> int:
    idx = int((col / max(1, total_cols - 1)) * (len(_BAND_COLORS) - 1))
    return _BAND_COLORS[min(len(_BAND_COLORS) - 1, max(0, idx))]


def _compute_spectrum_heights(frame: float, bands: int, rows: int, energy: float = 1.0) -> list[int]:
    """Generate smooth, musical-looking equalizer bar heights for a given animation frame."""
    heights: list[int] = []
    center = (bands - 1) / 2.0
    for i in range(bands):
        norm = abs(i - center) / max(1.0, center)
        envelope = 1.0 - 0.35 * (norm ** 1.6)
        wave1 = math.sin(frame * 0.65 + i * 0.55)
        wave2 = math.sin(frame * 0.38 - i * 0.9 + 1.2)
        wave3 = math.cos(frame * 1.05 + i * 0.28)
        raw = 0.5 + 0.28 * wave1 + 0.16 * wave2 + 0.10 * wave3
        scaled = max(0.08, min(1.0, raw * envelope * energy))
        h = max(1, int(round(scaled * rows)))
        heights.append(h)
    return heights


def render_spectrum_card(
    title: str,
    subtitle: str,
    frame: float = 0.0,
    progress: Optional[float] = None,
    bands: int = 24,
    rows: int = 4,
    energy: float = 1.0,
) -> list[str]:
    """Render a framed dot-matrix Spectrum Music Player block as a list of lines."""
    inner_w = max(bands * 2 + 2, 52)
    heights = _compute_spectrum_heights(frame, bands, rows, energy=energy)
    lines: list[str] = []

    top = f"  {dim(_BORDER_TL + _BORDER_H * inner_w + _BORDER_TR)}"
    lines.append(top)

    # Header line inside card: play icon + real heading + right-aligned percent
    if progress is not None:
        pct_text = f"{max(0.0, min(100.0, progress)):5.1f}%"
    else:
        pct_text = "LIVE"
    header_plain = f" {_PLAY_ICON} {title}"
    max_title_len = inner_w - len(pct_text) - 5
    if len(title) > max_title_len:
        short_title = title[: max(0, max_title_len - 1)] + "…"
        header_plain = f" {_PLAY_ICON} {short_title}"
    else:
        short_title = title
    pad = max(1, inner_w - len(header_plain) - len(pct_text) - 1)
    header_line = (
        f"  {dim(_BORDER_V)} "
        f"{_fg256(51, _PLAY_ICON)} {bold(short_title)}"
        f"{' ' * pad}"
        f"{cyan(pct_text)} {dim(_BORDER_V)}"
    )
    lines.append(header_line)

    # Dot-matrix spectrum visualizer rows (top to bottom)
    spec_pad_total = inner_w - (bands * 2 - 1)
    left_pad = spec_pad_total // 2
    right_pad = spec_pad_total - left_pad
    for r in range(rows, 0, -1):
        cells: list[str] = []
        for col, h in enumerate(heights):
            if h >= r:
                if r == h and h >= rows - 1:
                    glyph = _DOT_FULL
                elif r >= h - 1:
                    glyph = _DOT_MED
                else:
                    glyph = _DOT_LOW
                cells.append(_fg256(_band_color(col, bands), glyph))
            else:
                cells.append(dim(_DOT_BG))
        row_str = " ".join(cells)
        lines.append(f"  {dim(_BORDER_V)}{' ' * left_pad}{row_str}{' ' * right_pad}{dim(_BORDER_V)}")

    # Dotted progress rail or divider
    rail_w = inner_w - 4
    if progress is not None:
        pct = max(0.0, min(100.0, progress))
        filled = int(round((pct / 100.0) * rail_w))
        rail_parts = []
        for idx in range(rail_w):
            if idx < filled:
                rail_parts.append(_fg256(_band_color(idx, rail_w), _RAIL_FILL))
            else:
                rail_parts.append(dim(_RAIL_EMPTY))
        rail = "".join(rail_parts)
    else:
        rail = dim(_BORDER_H * rail_w)
    lines.append(f"  {dim(_BORDER_V)}  {rail}  {dim(_BORDER_V)}")

    # Subtitle / stage text line
    sub_text = subtitle[: inner_w - 2] if len(subtitle) > inner_w - 2 else subtitle
    sub_pad = max(0, inner_w - 2 - len(sub_text))
    lines.append(f"  {dim(_BORDER_V)} {dim(sub_text)}{' ' * sub_pad} {dim(_BORDER_V)}")

    bottom = f"  {dim(_BORDER_BL + _BORDER_H * inner_w + _BORDER_BR)}"
    lines.append(bottom)
    return lines


class ProgressBar:
    """Animated dot-matrix Spectrum Music Player progress display with non-TTY fallback."""

    def __init__(self, width: int = 28) -> None:
        self.width = width
        self._last_pct = -1.0
        self._frame = 0
        self._drawn_lines = 0
        self._last_render_ts = 0.0
        self._tty = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()

    def _clear_previous(self) -> None:
        if self._drawn_lines > 0:
            sys.stdout.write(f"\033[{self._drawn_lines}A\r\033[J")
            self._drawn_lines = 0

    def update(self, percent: float, message: str) -> None:
        pct = max(0.0, min(100.0, percent))
        if not self._tty:
            if pct - self._last_pct >= 15.0 or pct >= 100.0:
                self._last_pct = pct
                print(f"  [{pct:5.1f}%] {message}")
            return

        now = time.monotonic()
        if pct < 100.0 and (now - self._last_render_ts) < 0.06 and abs(pct - self._last_pct) < 0.8:
            return
        self._last_render_ts = now
        self._last_pct = pct
        self._frame += 1

        energy = 0.55 + 0.45 * (pct / 100.0) if pct < 100.0 else 0.75
        lines = render_spectrum_card(
            title="NEURO AUDIO",
            subtitle=message,
            frame=float(self._frame),
            progress=pct,
            bands=24,
            rows=4,
            energy=energy,
        )
        self._clear_previous()
        sys.stdout.write("\n".join(lines) + "\n")
        sys.stdout.flush()
        self._drawn_lines = len(lines)

    def finish(self, message: Optional[str] = None) -> None:
        if self._tty:
            self._clear_previous()
        if message:
            print(f"  {green('[OK]')} {message}")


def print_banner(version: str) -> None:
    """Print the static dot-matrix Spectrum Music Player banner."""
    print()
    lines = render_spectrum_card(
        title=f"NEURO AUDIO CLI v{version}",
        subtitle="Extract audio. Keep what matters.",
        frame=2.4,
        progress=None,
        bands=24,
        rows=4,
        energy=0.95,
    )
    print("\n".join(lines))
    print()


def play_spectrum_intro(version: str, frames: int = 10, delay: float = 0.065) -> None:
    """Play a brief animated dot-matrix spectrum wave intro when launching interactively."""
    if not (hasattr(sys.stdout, "isatty") and sys.stdout.isatty()):
        print_banner(version)
        return

    print()
    drawn = 0
    try:
        for i in range(frames):
            lines = render_spectrum_card(
                title=f"NEURO AUDIO CLI v{version}",
                subtitle="Extract audio. Keep what matters.",
                frame=i * 0.9,
                progress=None,
                bands=24,
                rows=4,
                energy=0.5 + 0.5 * math.sin((i / max(1, frames - 1)) * math.pi),
            )
            if drawn:
                sys.stdout.write(f"\033[{drawn}A\r\033[J")
            sys.stdout.write("\n".join(lines) + "\n")
            sys.stdout.flush()
            drawn = len(lines)
            time.sleep(delay)
    except KeyboardInterrupt:
        pass
    print()
