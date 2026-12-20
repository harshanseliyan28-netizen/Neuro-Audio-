# Neuro Audio

**Extract audio. Keep what matters.**

Neuro Audio is a production-ready web application for extracting and converting audio from public video URLs, direct media URLs, and local video files.

## Use as a CLI (One-Line PowerShell Install)

Anyone on Windows can install and use all Neuro Audio features directly from PowerShell by pasting:

```powershell
irm https://raw.githubusercontent.com/harshanseliyan28-netizen/Neuro-Audio-/main/install.ps1 | iex
```

Then run `neuro-audio` for the interactive menu, or pass commands directly:

```powershell
neuro "https://www.youtube.com/watch?v=VIDEO_ID" -f mp3 -q 320
neuro "video.mp4" -f flac -q 24bit_96k --start 0:30 --end 2:00
neuro extract --batch-file urls.txt -f m4a -q 256
neuro analyze "https://www.youtube.com/watch?v=VIDEO_ID"
neuro doctor
```

See [cli/README.md](cli/README.md) for the full CLI guide.

---

## Architecture

- **Frontend:** React + Vite + TypeScript + Tailwind CSS
- **Backend:** Python + FastAPI + WebSockets
- **Extraction & Processing:** `yt-dlp`, `FFmpeg`, `FFprobe`
- **Storage:** Isolated per-job temporary filesystem directories with automatic TTL cleanup

> **Important:** The backend requires a server or container runtime with **FFmpeg**, **FFprobe**, and Python (`yt-dlp`) installed. Static hosting platforms (Vercel, Netlify, Cloudflare Pages) can host the built frontend only; they cannot run the extraction engine.

---

## Features

- **URL & Platform Extraction:** Automatic platform detection (YouTube, Vimeo, SoundCloud, Twitch, TikTok, Instagram, X/Twitter, Reddit, Dailymotion, Bandcamp, Direct Media URLs, etc.)
- **Local Video Extraction:** Drag-and-drop upload with `ffprobe` stream inspection
- **Output Formats:** `MP3`, `M4A (AAC)`, `OPUS`, `WAV` (16-bit / 24-bit PCM), and `FLAC`
- **Audio Trimming:** Optional start and end timestamps (`MM:SS`, `HH:MM:SS`, or seconds)
- **Batch Queue:** Queue multiple URLs with independent real-time WebSocket progress
- **Audio Preview & Streaming:** HTTP Range-enabled audio preview player and streamed file downloads (no full-file RAM buffering)
- **Job Control:** Live cancellation, retry on failure, and automatic temporary file cleanup
- **Security:** Strict HTTP/HTTPS URL validation, DNS/IP SSRF protection, port restrictions, upload/download size & duration limits, and UUID-isolated storage

---

## API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Health check and binary availability |
| `POST` | `/api/analyze` | Validate URL and fetch media metadata |
| `POST` | `/api/upload` | Upload local video/audio file and probe streams |
| `POST` | `/api/extract` | Start async extraction job (`url` or `upload_id`) |
| `GET` | `/api/jobs/{job_id}` | Get current job status and metadata |
| `GET` | `/api/jobs/{job_id}/download` | Stream extracted audio (`?inline=true` for preview) |
| `DELETE` | `/api/jobs/{job_id}` | Cancel active job and delete temporary files |
| `WS` | `/ws/jobs/{job_id}` | Real-time job progress stream |

---

## Deployment with Docker Compose (Recommended)

1. Copy the example environment file:
   ```bash
   cp .env.example .env
   ```
2. Build and start both services:
   ```bash
   docker compose up --build -d
   ```
3. Open `http://localhost:3000` in your browser.
   - Nginx serves the React frontend and proxies `/api/*` and `/ws/*` to the FastAPI backend (`backend:8000`).

---

## Local Development

### Prerequisites

- Python 3.11+
- Node.js 20+
- `ffmpeg` and `ffprobe` installed and available on `PATH`

### 1. Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Run backend tests:
```bash
cd backend
pytest
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` and `/ws` requests to `http://localhost:8000`.

### 3. Deploy to Render (Single Web Service)

This repository includes a root [Dockerfile](Dockerfile) and [render.yaml](render.yaml) that bundle the React frontend and FastAPI + FFmpeg + yt-dlp backend into a single Render Web Service:

1. Push this repository to GitHub.
2. In the [Render Dashboard](https://dashboard.render.com/), click **New +** -> **Blueprint** (or **Web Service**), connect your GitHub repo (`Neuro-Audio-`), and Render will automatically detect `render.yaml` / `Dockerfile`.
3. Health check is configured at `/api/health`.
4. **Render Environment Variables:**
   - `MAX_CONCURRENT_JOBS`: Concurrent extractions (default `2` in `render.yaml`).
   - `MAX_DURATION_SECONDS`: Maximum media duration in seconds (`43200` = 12 hours).
   - `MAX_FILE_SIZE_MB` / `MAX_UPLOAD_SIZE_MB`: Maximum download/upload size (`2048` MB).
   - `FILE_TTL_SECONDS`: Temporary file retention before cleanup (`1800` seconds).
   - `YTDLP_PROXY` *(optional)*: Authorized HTTP/HTTPS/SOCKS4/SOCKS5 proxy URL passed only to `yt-dlp` (e.g. `http://user:pass@host:port` or `socks5://host:port`) for platforms that block cloud datacenter IPs. Never exposed in API responses, logs, or frontend code.
   - `YTDLP_PROXY_FALLBACK_TO_DIRECT` *(optional, default `false`)*: If `true`, falls back to direct extraction when the configured proxy itself fails with a network/connection error.

### 4. Split Frontend + Backend Hosting

If you deploy the frontend to a static host (e.g. Vercel using `frontend/vercel.json`) and the backend to a container host (e.g. Railway, Fly.io, Render, or a VPS with Docker):
1. Set `VITE_API_BASE_URL=https://api.yourdomain.com` when building the frontend.
2. Set `CORS_ORIGINS=https://yourdomain.com` on the backend.
