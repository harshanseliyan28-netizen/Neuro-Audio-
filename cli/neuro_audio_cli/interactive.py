"""Interactive terminal menu for Neuro Audio CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from . import __version__
from .engine import FORMAT_CATALOG, ExtractionError, MediaInfo, analyze_local_file, analyze_url, check_environment, extract_from_local_file, extract_from_url
from .security import SecurityError, is_url, parse_timestamp
from .ui import (
    ProgressBar,
    bold,
    cyan,
    dim,
    format_bytes,
    format_duration,
    green,
    play_audio_in_cli,
    play_spectrum_intro,
    print_result_links,
    prompt_post_extract_actions,
    red,
    reveal_in_file_manager,
    yellow,
)


def _strip_quotes(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        return s[1:-1].strip()
    return s


def _prompt_format_and_quality() -> tuple[str, str]:
    formats = list(FORMAT_CATALOG.keys())
    print("\n  Choose output format:")
    for idx, fmt in enumerate(formats, 1):
        spec = FORMAT_CATALOG[fmt]
        print(f"    {cyan(str(idx))}) {bold(f'{fmt.upper():<5}')}  {dim(spec['label'])}  - {spec['description']}")

    while True:
        choice = input(f"\n  Format [1-{len(formats)}] (default 1 = MP3): ").strip()
        if not choice:
            fmt = "mp3"
            break
        if choice.isdigit() and 1 <= int(choice) <= len(formats):
            fmt = formats[int(choice) - 1]
            break
        if choice.lower() in FORMAT_CATALOG:
            fmt = choice.lower()
            break
        print(f"  {yellow('Please enter a valid format number or name.')}")

    spec = FORMAT_CATALOG[fmt]
    qualities = spec["qualities"]
    default_q = spec["default_quality"]
    print(f"\n  Available quality presets for {fmt.upper()}: {', '.join(qualities)}")
    while True:
        q = input(f"  Quality (default {default_q}): ").strip().lower()
        if not q:
            return fmt, default_q
        if q in qualities:
            return fmt, q
        allowed = ", ".join(qualities)
        print(f"  {yellow(f'Choose one of: {allowed}')}")


def _prompt_trim() -> tuple[Optional[float], Optional[float]]:
    raw_start = input("  Trim start (optional, e.g. 0:30 or 30, Enter to skip): ").strip()
    raw_end = input("  Trim end   (optional, e.g. 2:15 or 135, Enter to skip): ").strip()
    try:
        t_start = parse_timestamp(raw_start)
        t_end = parse_timestamp(raw_end)
        if t_start is not None and t_end is not None and t_end <= t_start:
            print(f"  {yellow('Trim end must be greater than start. Ignoring trim.')}")
            return None, None
        return t_start, t_end
    except ValueError as exc:
        print(f"  {yellow(str(exc))} Ignoring trim.")
        return None, None


def _prompt_output_dir(default_dir: Path) -> Path:
    raw = _strip_quotes(input(f"  Output folder (default {default_dir}): "))
    return Path(raw).expanduser() if raw else default_dir


def _print_media_info(info: MediaInfo) -> None:
    print()
    print(f"  {bold('Title')}       : {info.title}")
    print(f"  {bold('Platform')}    : {info.platform} ({info.source_type})")
    if info.uploader:
        print(f"  {bold('Uploader')}    : {info.uploader}")
    print(f"  {bold('Duration')}    : {format_duration(info.duration)}")
    if info.audio_codec:
        print(f"  {bold('Audio Codec')} : {info.audio_codec}")
    if info.audio_bitrate_kbps:
        print(f"  {bold('Bitrate')}     : {info.audio_bitrate_kbps:.1f} kbps")
    if info.sample_rate_hz:
        print(f"  {bold('Sample Rate')} : {info.sample_rate_hz} Hz")
    if info.channels:
        print(f"  {bold('Channels')}    : {info.channels}")
    if info.file_size_bytes:
        print(f"  {bold('Size')}        : {format_bytes(info.file_size_bytes)}")
    for w in info.warnings:
        print(f"  {yellow('[WARN]')} {w}")


def run_interactive(default_out_dir: Path) -> int:
    play_spectrum_intro(__version__)

    while True:
        print(bold("  Main Menu"))
        print(f"    {cyan('1')}) Extract audio from a URL")
        print(f"    {cyan('2')}) Extract / convert a local video or audio file")
        print(f"    {cyan('3')}) Batch extract from multiple URLs / text file")
        print(f"    {cyan('4')}) Analyze URL or local file metadata")
        print(f"    {cyan('5')}) Show supported formats & quality presets")
        print(f"    {cyan('6')}) System check (doctor)")
        print(f"    {cyan('0')}) Exit\n")

        try:
            choice = input("  Select an option [0-6]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n  Goodbye!")
            return 0

        if choice == "0" or choice.lower() in {"q", "quit", "exit"}:
            print("  Goodbye!")
            return 0

        if choice in {"1", "2"}:
            while True:
                label = "Paste media URL" if choice == "1" else "Enter or drag local file path"
                target = _strip_quotes(input(f"\n  {label}: "))
                if not target:
                    print(f"  {yellow('No input provided.')}\n")
                    break

                fmt, quality = _prompt_format_and_quality()
                t_start, t_end = _prompt_trim()
                out_dir = default_out_dir
                print(f"  {dim('Saving to:')} {cyan(str(out_dir))}")
                custom_name = input("  Custom filename without extension (optional): ").strip() or None

                bar = ProgressBar()
                print()
                try:
                    if is_url(target):
                        res = extract_from_url(
                            url=target,
                            output_dir=out_dir,
                            output_format=fmt,
                            quality=quality,
                            trim_start=t_start,
                            trim_end=t_end,
                            custom_name=custom_name,
                            on_progress=bar.update,
                        )
                    else:
                        res = extract_from_local_file(
                            input_path=Path(target).expanduser(),
                            output_dir=out_dir,
                            output_format=fmt,
                            quality=quality,
                            trim_start=t_start,
                            trim_end=t_end,
                            custom_name=custom_name,
                            on_progress=bar.update,
                        )
                    bar.finish()
                    print_result_links(res.output_path, f"({res.output_format.upper()} / {res.quality}, {format_bytes(res.file_size_bytes)})")
                    play_audio_in_cli(res.output_path, duration=res.duration, title=res.title)
                    next_step = prompt_post_extract_actions(
                        res.output_path,
                        show_another=True,
                        duration=res.duration,
                        title=res.title,
                    )
                    print()
                    if next_step != "another":
                        break
                except (ExtractionError, SecurityError, ValueError) as exc:
                    print(f"\n  {red('[ERROR]')} {exc}\n")
                    break
                except KeyboardInterrupt:
                    print(f"\n  {yellow('[CANCELLED]')} Job stopped by user.\n")
                    break

        elif choice == "3":
            raw = _strip_quotes(input("\n  Path to a .txt file with URLs/paths (one per line), or comma-separated list: "))
            if not raw:
                print(f"  {yellow('No input provided.')}\n")
                continue
            maybe_file = Path(raw).expanduser()
            if maybe_file.exists() and maybe_file.is_file():
                targets = [
                    _strip_quotes(line)
                    for line in maybe_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                    if line.strip() and not line.strip().startswith("#")
                ]
            else:
                targets = [_strip_quotes(t) for t in raw.split(",") if t.strip()]

            if not targets:
                print(f"  {yellow('No valid URLs or files found.')}\n")
                continue

            fmt, quality = _prompt_format_and_quality()
            out_dir = default_out_dir
            print(f"  {dim('Saving all to:')} {cyan(str(out_dir))}")

            ok = 0
            failed = 0
            for idx, target in enumerate(targets, 1):
                print(f"\n  {bold(f'[{idx}/{len(targets)}]')} {target}")
                bar = ProgressBar()
                try:
                    if is_url(target):
                        res = extract_from_url(target, out_dir, fmt, quality, on_progress=bar.update)
                    else:
                        res = extract_from_local_file(Path(target).expanduser(), out_dir, fmt, quality, on_progress=bar.update)
                    bar.finish()
                    print_result_links(res.output_path, f"({format_bytes(res.file_size_bytes)})")
                    ok += 1
                except (ExtractionError, SecurityError, ValueError) as exc:
                    print(f"\n  {red('[ERROR]')} {exc}")
                    failed += 1
                except KeyboardInterrupt:
                    print(f"\n  {yellow('[CANCELLED]')} Batch stopped.")
                    break
            print(f"\n  Summary: {green(f'{ok} succeeded')}, {red(f'{failed} failed') if failed else '0 failed'}")
            if ok > 0:
                open_ans = input("  Open output folder now? [y/N]: ").strip().lower()
                if open_ans in {"y", "yes"}:
                    reveal_in_file_manager(out_dir)
            print()

        elif choice == "4":
            target = _strip_quotes(input("\n  Paste URL or local file path: "))
            if not target:
                continue
            try:
                info = analyze_url(target) if is_url(target) else analyze_local_file(Path(target).expanduser())
                _print_media_info(info)
                print()
            except (ExtractionError, SecurityError, ValueError) as exc:
                print(f"\n  {red('[ERROR]')} {exc}\n")

        elif choice == "5":
            print()
            for fmt, spec in FORMAT_CATALOG.items():
                print(f"  {bold(f'{fmt.upper():<5}')}  {spec['label']:<24}  qualities: {', '.join(spec['qualities'])}  (default: {spec['default_quality']})")
                print(f"         {dim(spec['description'])}")
            print()

        elif choice == "6":
            env = check_environment()
            print()
            print(f"  Python  : {green(env['python'])}")
            print(f"  yt-dlp  : {green(env['yt_dlp'])}")
            print(f"  FFmpeg  : {green(env['ffmpeg']) if env['ffmpeg'] else red('MISSING — run: winget install Gyan.FFmpeg')}")
            print(f"  FFprobe : {green(env['ffprobe']) if env['ffprobe'] else red('MISSING — run: winget install Gyan.FFmpeg')}")
            print(f"  Node.js : {green(env['node']) if env['node'] else yellow('Optional (recommended for YouTube JS challenges)')}")
            print()
        else:
            print(f"  {yellow('Invalid choice. Enter 0-6.')}\n")
