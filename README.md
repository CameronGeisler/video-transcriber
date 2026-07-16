# 🎥 YouTube Transcript Generator

Free, open-source web app for generating transcripts from YouTube videos. Built with Flask, Celery, Redis, yt-dlp, and OpenAI's Whisper.

## Features

- 🎬 **Paste & Go** — Just paste a YouTube URL, get your transcript
- 📝 **Dual Output** — Plain text and timestamped SRT subtitles
- ⚡ **Fast Processing** — Async task queue handles multiple videos
- 🎯 **Auto Quality** — Whisper auto-detects language
- 💰 **Free & Open Source** — No API keys, no signup

## Quick Start

### Prerequisites

- Docker + Docker Compose
- ~2GB free disk space (for Whisper model)

### Run Locally

```bash
# Clone
git clone https://github.com/CameronGeisler/video-transcriber.git
cd video-transcriber

# Configure
cp .env.example .env

# Start
docker-compose up -d

# Open http://localhost:5000
```

### Stop

```bash
docker-compose down
```

## Architecture

```
┌─────────────┐     ┌──────────┐     ┌──────────────┐
│  Flask Web  │────▶│  Redis   │────▶│Celery Worker │
│  (Port 5000)│     │  Queue   │     │              │
└─────────────┘     └──────────┘     └──────────────┘
                                              │
                                         ┌────┴────┐
                                      yt-dlp   Whisper
```

## How It Works

1. You paste a YouTube URL
2. Flask receives the request and queues a Celery task
3. Worker downloads audio with yt-dlp (best quality)
4. Whisper transcribes the audio (auto-detects language)
5. Results: plain text + timestamped SRT

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `WHISPER_MODEL` | `base` | Whisper model (tiny/base/small/medium/large) |
| `SECRET_KEY` | - | Flask secret key |
| `MAX_VIDEO_DURATION` | - | Optional limit in seconds |

### Model Size Trade-offs

| Model | Size | Speed | Accuracy |
|-------|------|-------|----------|
| tiny | 39 MB | Fastest | Good |
| **base** | **74 MB** | **Fast** | **Better** |
| small | 244 MB | Medium | Strong |
| medium | 769 MB | Slower | Excellent |
| large | 1550 MB | Slowest | Best |

## Development

### Without Docker

```bash
# Install dependencies
python -m pip install -r requirements.txt

# Start Redis (requires local Redis)
redis-server

# Terminal 1: Flask
python app/app.py

# Terminal 2: Celery Worker
celery -A celery_worker worker --loglevel=info
```

## Deployment

### Railway

```bash
railway up
```

### Render

Use the included `render.yaml` (add this file for one-click deploy).

### VPS/Dedicated Server

```bash
# Clone and configure
git clone <repo>
cd video-transcriber
cp .env.example .env
# Edit .env with production values

# Start with docker-compose
docker-compose up -d

# Setup reverse proxy (nginx/traefik) for SSL
```

## Rate Limits

- 5 transcriptions per hour per IP (configurable in `app.py`)
- 30-minute timeout per video
- Recommended max: 2-hour videos

## SEO Keywords Target

- free youtube transcript generator
- youtube video to text
- youtube subtitle extractor
- transcript youtube video free
- youtube audio to text

## Tech Stack

- **Backend:** Flask, Gunicorn
- **Task Queue:** Celery, Redis
- **Video:** yt-dlp, ffmpeg
- **AI:** OpenAI Whisper
- **Deployment:** Docker, Docker Compose

## License

MIT — Cameron Geisler

## Contributing

PRs welcome. Please:
1. Fork the repo
2. Create a branch
3. Test changes
4. Submit PR with description
