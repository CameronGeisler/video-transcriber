import os
import tempfile
from datetime import timedelta

import yt_dlp
from faster_whisper import WhisperModel
from celery.exceptions import SoftTimeLimitExceeded

from celery_worker import celery

# Load model once at module level (shared across tasks)
MODEL_SIZE = os.environ.get('WHISPER_MODEL', 'base')
MAX_VIDEO_DURATION = int(os.environ.get('MAX_VIDEO_DURATION', '7200'))
_model = None


def get_model():
    global _model
    if _model is None:
        # Auto-detect GPU, fall back to CPU with int8
        try:
            _model = WhisperModel(MODEL_SIZE, device="cuda", compute_type="float16")
        except Exception:
            _model = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8")
    return _model


@celery.task(bind=True)
def process_video(self, task_id, video_url):
    """
    Download audio from a video and transcribe using faster-whisper.
    Supports any site yt-dlp can handle (YouTube, Rumble, Vimeo, etc.).
    """
    try:
        # Step 1: Check video info (duration, title) before downloading
        self.update_state(
            state='PROGRESS',
            meta={'status': 'checking', 'message': 'Checking video...', 'progress': 5}
        )

        info = get_video_info(video_url)
        title = info.get('title', 'Unknown Title')
        duration = info.get('duration') or 0

        if duration and duration > MAX_VIDEO_DURATION:
            minutes = MAX_VIDEO_DURATION // 60
            raise Exception(f"Video too long ({duration // 60} min). Maximum is {minutes} minutes.")

        # Step 2: Download audio
        self.update_state(
            state='PROGRESS',
            meta={'status': 'downloading', 'message': 'Downloading audio...', 'progress': 10}
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            audio_path = download_audio(video_url, tmpdir)

            if not audio_path or not os.path.exists(audio_path):
                raise Exception("Failed to download audio")

            # Step 3: Transcribe with faster-whisper
            self.update_state(
                state='PROGRESS',
                meta={'status': 'transcribing', 'message': 'Transcribing with AI...', 'progress': 40}
            )

            model = get_model()
            segments, seg_info = model.transcribe(
                audio_path,
                beam_size=5,
                language=None,  # Auto-detect
                initial_prompt="Use normal English capitalization and punctuation. Write full sentences.",
                condition_on_previous_text=True,
                vad_filter=True,
            )

            # Materialize the generator (faster-whisper returns a generator)
            segments = list(segments)

            # Step 4: Format output
            self.update_state(
                state='PROGRESS',
                meta={'status': 'formatting', 'message': 'Formatting output...', 'progress': 90}
            )

            full_text = " ".join(seg.text.strip() for seg in segments if seg.text.strip())
            srt_content = generate_srt(segments)

            return {
                'transcription': full_text,
                'srt': srt_content,
                'title': title,
                'duration': duration or seg_info.duration,
                'model': MODEL_SIZE
            }

    except SoftTimeLimitExceeded:
        raise Exception("Transcription timed out (30 minutes max)")
    except Exception as e:
        error_msg = str(e)
        # Provide user-friendly messages for common yt-dlp errors
        if 'Private video' in error_msg or 'Sign in' in error_msg:
            raise Exception("This video is private or requires sign-in.")
        if 'Video unavailable' in error_msg:
            raise Exception("This video is unavailable or has been removed.")
        if 'age' in error_msg.lower() and 'restrict' in error_msg.lower():
            raise Exception("This video is age-restricted and cannot be transcribed.")
        if 'geo' in error_msg.lower() and 'block' in error_msg.lower():
            raise Exception("This video is not available in the server's region.")
        if 'Unsupported URL' in error_msg:
            raise Exception("This URL is not supported. Try a YouTube, Rumble, Vimeo, or other video URL.")
        # Re-raise with original message for other errors
        raise self.retry(exc=e, countdown=5, max_retries=1)


def get_video_info(video_url):
    """Get video metadata without downloading."""
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'skip_download': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(video_url, download=False)
    except Exception:
        return {}


def download_audio(video_url, output_dir):
    """Download audio from any yt-dlp supported site."""
    ydl_opts = {
        'format': 'bestaudio/best',
        'postprocessors': [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'mp3',
            'preferredquality': '192',
        }],
        'outtmpl': os.path.join(output_dir, '%(id)s.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'no_playlist': True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(video_url, download=True)
        # yt-dlp changes the extension after postprocessing
        audio_path = os.path.join(output_dir, f"{info['id']}.mp3")
        if not os.path.exists(audio_path):
            # Fallback: try the original prepare_filename approach
            audio_path = ydl.prepare_filename(info)
            base, _ = os.path.splitext(audio_path)
            audio_path = base + '.mp3'
        return audio_path


def format_timestamp(seconds):
    """Convert seconds to SRT timestamp format."""
    td = timedelta(seconds=seconds)
    total_seconds = int(td.total_seconds())
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    milliseconds = int((seconds % 1) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{milliseconds:03d}"


def generate_srt(segments):
    """Generate SRT subtitle content from faster-whisper segments."""
    srt_lines = []

    for i, segment in enumerate(segments, start=1):
        start_time = format_timestamp(segment.start)
        end_time = format_timestamp(segment.end)
        text = segment.text.strip()

        if not text:
            continue

        srt_lines.append(f"{i}")
        srt_lines.append(f"{start_time} --> {end_time}")
        srt_lines.append(text)
        srt_lines.append("")  # Empty line between entries

    return "\n".join(srt_lines)
