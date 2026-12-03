# Neuro Audio

**Extract audio. Keep what matters.**

Neuro Audio is a production-ready web application for extracting and converting audio from public video URLs, direct media URLs, and local video files.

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

### 4. Split Frontend + Backend Hosting

If you deploy the frontend to a static host (e.g. Vercel using `frontend/vercel.json`) and the backend to a container host (e.g. Railway, Fly.io, Render, or a VPS with Docker):
1. Set `VITE_API_BASE_URL=https://api.yourdomain.com` when building the frontend.
2. Set `CORS_ORIGINS=https://yourdomain.com` on the backend.
