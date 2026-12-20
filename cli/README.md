# Neuro Audio CLI

**Extract audio. Keep what matters.** — Directly in PowerShell or any terminal.

## One-Line PowerShell Install

Paste this into PowerShell on Windows:

```powershell
irm https://raw.githubusercontent.com/harshanseliyan28-netizen/Neuro-Audio-/main/install.ps1 | iex
```

The installer checks for Python 3.10+ and FFmpeg (installing them via `winget` if missing), sets up an isolated virtual environment in `%LOCALAPPDATA%\NeuroAudioCLI`, and adds `neuro-audio` and `neuro` to your `PATH`.

## Usage

### Interactive Mode (Easiest)

Just run:

```powershell
neuro-audio
```

### Direct Commands

```powershell
# Extract MP3 at 320 kbps from a URL (shorthand)
neuro "https://www.youtube.com/watch?v=VIDEO_ID" -f mp3 -q 320

# Extract studio-quality 24-bit / 96 kHz WAV with trimming
neuro extract "https://www.youtube.com/watch?v=VIDEO_ID" -f wav -q 24bit_96k --start 0:30 --end 2:15 -o "$HOME\Music"

# Convert a local video file to FLAC
neuro "C:\Videos\clip.mp4" -f flac -q 5

# Batch extract from a text file (one URL or file path per line)
neuro extract --batch-file urls.txt -f m4a -q 256 -o "$HOME\Music\Batch"

# Analyze metadata & available audio streams (or add --json)
neuro analyze "https://www.youtube.com/watch?v=VIDEO_ID"

# List all supported formats & quality presets
neuro formats

# Check Python, yt-dlp, FFmpeg, FFprobe, and Node.js
neuro doctor
```

## Supported Formats

| Format | Qualities |
| --- | --- |
| `mp3` | `64`, `96`, `128`, `192` *(default)*, `256`, `320` kbps |
| `m4a` | `64`, `96`, `128`, `192` *(default)*, `256`, `320` kbps |
| `mp4` | `64`, `96`, `128`, `192` *(default)*, `256`, `320` kbps |
| `opus` | `64`, `96`, `128` *(default)*, `192`, `256`, `320` kbps |
| `wav` | `16bit` *(default)*, `24bit`, `24bit_96k` |
| `flac` | `0`, `5` *(default)*, `8`, `24bit`, `24bit_96k` |
