"""Command-line entry point for Neuro Audio CLI (`neuro-audio` / `neuro`)."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from . import __version__
from .engine import (
    FORMAT_CATALOG,
    ExtractionError,
    analyze_local_file,
    analyze_url,
    check_environment,
    extract_from_local_file,
    extract_from_url,
    get_downloads_dir,
)
from .interactive import _print_media_info, run_interactive
from .security import SecurityError, is_url, parse_timestamp
from .ui import (
    ProgressBar,
    bold,
    cyan,
    dim,
    format_bytes,
    green,
    play_audio_in_cli,
    print_banner,
    print_result_links,
    prompt_post_extract_actions,
    red,
    reveal_in_file_manager,
    yellow,
)


KNOWN_COMMANDS = {"extract", "analyze", "formats", "doctor", "interactive"}


def _default_output_dir() -> Path:
    return get_downloads_dir()


def _load_batch_file(path: Path) -> list[str]:
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Batch file not found: {path}")
    items: list[str] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
            s = s[1:-1].strip()
        if s:
            items.append(s)
    return items


def cmd_extract(args: argparse.Namespace) -> int:
    targets: list[str] = list(args.targets or [])
    if args.batch_file:
        try:
            targets.extend(_load_batch_file(Path(args.batch_file).expanduser()))
        except OSError as exc:
            print(f"{red('[ERROR]')} {exc}", file=sys.stderr)
            return 1

    if not targets:
        print(f"{red('[ERROR]')} Provide at least one URL, local file path, or --batch-file.", file=sys.stderr)
        return 1

    try:
        trim_start = parse_timestamp(args.start)
        trim_end = parse_timestamp(args.end)
    except ValueError as exc:
        print(f"{red('[ERROR]')} {exc}", file=sys.stderr)
        return 1

    out_dir = Path(args.output).expanduser() if args.output else _default_output_dir()
    if args.name and len(targets) > 1:
        print(f"{yellow('[WARN]')} --name is ignored when extracting multiple items.")
        custom_name: Optional[str] = None
    else:
        custom_name = args.name

    succeeded = 0
    failed = 0
    total = len(targets)
    last_result = None

    for idx, target in enumerate(targets, 1):
        if total > 1:
            print(f"\n{bold(f'[{idx}/{total}]')} {target}")
        bar = ProgressBar()
        try:
            if is_url(target):
                res = extract_from_url(
                    url=target,
                    output_dir=out_dir,
                    output_format=args.format,
                    quality=args.quality,
                    trim_start=trim_start,
                    trim_end=trim_end,
                    custom_name=custom_name,
                    proxy=args.proxy,
                    overwrite=args.overwrite,
                    on_progress=bar.update,
                )
            else:
                res = extract_from_local_file(
                    input_path=Path(target).expanduser(),
                    output_dir=out_dir,
                    output_format=args.format,
                    quality=args.quality,
                    trim_start=trim_start,
                    trim_end=trim_end,
                    custom_name=custom_name,
                    overwrite=args.overwrite,
                    on_progress=bar.update,
                )
            bar.finish()
            print_result_links(
                res.output_path,
                f"({res.output_format.upper()} / {res.quality}, {format_bytes(res.file_size_bytes)})",
            )
            last_result = res
            succeeded += 1
        except (ExtractionError, SecurityError, ValueError) as exc:
            code = getattr(exc, "code", None)
            prefix = f"[ERROR:{code}]" if code else "[ERROR]"
            print(f"\n  {red(prefix)} {exc}", file=sys.stderr)
            failed += 1
        except KeyboardInterrupt:
            print(f"\n  {yellow('[CANCELLED]')} Stopped by user.", file=sys.stderr)
            return 130

    if total > 1:
        print(f"\nSummary: {green(f'{succeeded} succeeded')}, {red(f'{failed} failed') if failed else '0 failed'}")

    if succeeded > 0 and last_result is not None:
        is_interactive_tty = hasattr(sys.stdin, "isatty") and sys.stdin.isatty() and hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
        should_autoplay = (args.play or (is_interactive_tty and total == 1 and not args.no_prompt)) and not args.no_play

        if should_autoplay:
            play_audio_in_cli(
                last_result.output_path,
                duration=last_result.duration,
                title=last_result.title,
            )
        if args.open:
            reveal_target = out_dir if total > 1 else last_result.output_path
            if reveal_in_file_manager(reveal_target):
                print(f"  {green('[OPEN]')} Opened location: {reveal_target}")
            else:
                print(f"  {red('[ERROR]')} Could not open file location.")
        if not args.no_prompt and is_interactive_tty:
            if total == 1:
                prompt_post_extract_actions(
                    last_result.output_path,
                    show_another=False,
                    duration=last_result.duration,
                    title=last_result.title,
                )
            elif not args.open:
                ans = input("\n  Open Downloads folder now? [y/N]: ").strip().lower()
                if ans in {"y", "yes"}:
                    reveal_in_file_manager(out_dir)

    return 0 if failed == 0 else 1


def cmd_analyze(args: argparse.Namespace) -> int:
    target = args.target
    try:
        info = analyze_url(target, proxy=args.proxy) if is_url(target) else analyze_local_file(Path(target).expanduser())
    except (ExtractionError, SecurityError, ValueError) as exc:
        code = getattr(exc, "code", None)
        prefix = f"[ERROR:{code}]" if code else "[ERROR]"
        print(f"{red(prefix)} {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(asdict(info), indent=2))
        return 0

    _print_media_info(info)
    if info.available_formats:
        print(f"\n  {bold('Top Source Audio Streams:')}")
        for f in info.available_formats:
            abr = f"{f.abr_kbps:.0f} kbps" if f.abr_kbps else "-"
            asr = f"{f.asr_hz} Hz" if f.asr_hz else "-"
            sz = format_bytes(f.filesize_bytes) if f.filesize_bytes else "-"
            print(f"    {cyan(f.format_id):<6} {f.ext:<5} {str(f.acodec or '-'):<10} {abr:<10} {asr:<10} {sz}")
    print()
    return 0


def cmd_formats(_args: argparse.Namespace) -> int:
    print_banner(__version__)
    print(bold("  Supported Output Formats & Quality Presets\n"))
    for fmt, spec in FORMAT_CATALOG.items():
        default_q = spec["default_quality"]
        print(f"  {cyan(fmt.upper()):<6} {bold(spec['label'])}")
        print(f"         Qualities : {', '.join(spec['qualities'])}  {dim(f'(default: {default_q})')}")
        print(f"         {dim(spec['description'])}\n")
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    print_banner(__version__)
    env = check_environment()
    print(f"  Python   : {green(env['python'])}")
    print(f"  yt-dlp   : {green(env['yt_dlp'])}")
    print(f"  FFmpeg   : {green(env['ffmpeg']) if env['ffmpeg'] else red('MISSING — install with: winget install Gyan.FFmpeg')}")
    print(f"  FFprobe  : {green(env['ffprobe']) if env['ffprobe'] else red('MISSING — install with: winget install Gyan.FFmpeg')}")
    print(f"  FFplay   : {green(env['ffplay']) if env.get('ffplay') else yellow('Optional (needed for in-CLI audio playback)')}")
    print(f"  Node.js  : {green(env['node']) if env['node'] else yellow('Not found (optional, helps YouTube JS challenges)')}")
    print(f"  Downloads: {cyan(str(get_downloads_dir()))}")
    print()
    if env["ready"]:
        print(f"  {green('[OK]')} All required tools are ready!\n")
        return 0
    print(f"  {red('[ACTION REQUIRED]')} Install FFmpeg and restart PowerShell.\n")
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="neuro-audio",
        description="Neuro Audio CLI — Extract, analyze, trim, and convert audio from URLs and local files.",
    )
    parser.add_argument("-v", "--version", action="version", version=f"neuro-audio {__version__}")

    sub = parser.add_subparsers(dest="command")

    p_ext = sub.add_parser("extract", help="Extract/convert audio from one or more URLs or local files")
    p_ext.add_argument("targets", nargs="*", help="Public media URL(s) or local file path(s)")
    p_ext.add_argument("-f", "--format", default="mp3", choices=list(FORMAT_CATALOG.keys()), help="Output format (default: mp3)")
    p_ext.add_argument("-q", "--quality", default=None, help="Quality preset (e.g. 192, 320, 16bit, 24bit, 24bit_96k, 5)")
    p_ext.add_argument("--start", default=None, help="Trim start timestamp (seconds, MM:SS, or HH:MM:SS)")
    p_ext.add_argument("--end", default=None, help="Trim end timestamp (seconds, MM:SS, or HH:MM:SS)")
    p_ext.add_argument("-o", "--output", default=None, help="Output directory (default: your Downloads folder)")
    p_ext.add_argument("--name", default=None, help="Custom output filename without extension (single item only)")
    p_ext.add_argument("--batch-file", default=None, help="Text file containing URLs/paths, one per line")
    p_ext.add_argument("--proxy", default=None, help="Optional HTTP/HTTPS/SOCKS proxy URL for yt-dlp")
    p_ext.add_argument("--overwrite", action="store_true", help="Overwrite existing output file instead of renaming")
    p_ext.add_argument("--play", action="store_true", help="Play the extracted audio inside the CLI")
    p_ext.add_argument("--no-play", action="store_true", help="Do not auto-play extracted audio inside the CLI")
    p_ext.add_argument("--open", action="store_true", help="Open the output file location in File Explorer")
    p_ext.add_argument("--no-prompt", action="store_true", help="Skip auto-play and the interactive quick actions menu")
    p_ext.set_defaults(func=cmd_extract)

    p_ana = sub.add_parser("analyze", help="Inspect media metadata and available audio streams")
    p_ana.add_argument("target", help="Public media URL or local file path")
    p_ana.add_argument("--proxy", default=None, help="Optional HTTP/HTTPS/SOCKS proxy URL for yt-dlp")
    p_ana.add_argument("--json", action="store_true", help="Output metadata as JSON")
    p_ana.set_defaults(func=cmd_analyze)

    p_fmt = sub.add_parser("formats", help="List all supported output formats and quality presets")
    p_fmt.set_defaults(func=cmd_formats)

    p_doc = sub.add_parser("doctor", help="Check Python, yt-dlp, FFmpeg, FFprobe, and Node.js availability")
    p_doc.set_defaults(func=cmd_doctor)

    p_int = sub.add_parser("interactive", help="Launch the interactive terminal menu")
    p_int.set_defaults(func=lambda _a: run_interactive(_default_output_dir()))

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)

    # No args -> launch interactive menu
    if not raw_args:
        return run_interactive(_default_output_dir())

    # Allow shorthand: `neuro-audio <url-or-file> [flags]` -> `neuro-audio extract <url-or-file> [flags]`
    first = raw_args[0]
    if first not in KNOWN_COMMANDS and first not in {"-h", "--help", "-v", "--version"}:
        raw_args = ["extract", *raw_args]

    parser = build_parser()
    args = parser.parse_args(raw_args)
    if not hasattr(args, "func"):
        return run_interactive(_default_output_dir())
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
