import os
import uuid
from functools import wraps

from flask import Flask, render_template, request, jsonify
from celery import Celery
from dotenv import load_dotenv
import redis

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-key')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max request

# Celery configuration
app.config['CELERY_BROKER_URL'] = os.environ.get('CELERY_BROKER_URL', 'redis://localhost:6379/0')
app.config['CELERY_RESULT_BACKEND'] = os.environ.get('CELERY_RESULT_BACKEND', 'redis://localhost:6379/0')

celery = Celery(app.name, broker=app.config['CELERY_BROKER_URL'])
celery.conf.update(app.config)

# Redis client for rate limiting (reuses the same Redis as Celery)
redis_client = redis.Redis.from_url(
    os.environ.get('CELERY_BROKER_URL', 'redis://localhost:6379/0'),
    decode_responses=True
)

RATE_LIMIT_MAX = int(os.environ.get('RATE_LIMIT_MAX', '5'))
RATE_LIMIT_WINDOW = int(os.environ.get('RATE_LIMIT_WINDOW', '3600'))


def rate_limit(f):
    """Redis-backed rate limiter. Survives container restarts."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        ip = request.headers.get('CF-Connecting-IP', request.remote_addr)
        key = f"ratelimit:{ip}"

        try:
            current = redis_client.get(key)
            if current and int(current) >= RATE_LIMIT_MAX:
                return jsonify({'error': f'Rate limit exceeded. Maximum {RATE_LIMIT_MAX} transcriptions per hour.'}), 429
            pipe = redis_client.pipeline()
            pipe.incr(key)
            pipe.expire(key, RATE_LIMIT_WINDOW)
            pipe.execute()
        except redis.ConnectionError:
            pass  # If Redis is down, allow the request through

        return f(*args, **kwargs)
    return decorated_function


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/transcribe', methods=['POST'])
@rate_limit
def transcribe():
    data = request.get_json()
    video_url = data.get('url', '').strip()

    if not video_url:
        return jsonify({'error': 'URL is required'}), 400

    # Basic sanity check — must look like a URL
    if not video_url.startswith(('http://', 'https://')):
        return jsonify({'error': 'Please enter a valid video URL (starting with http:// or https://)'}), 400

    # Generate task ID
    task_id = str(uuid.uuid4())

    # Queue the task
    from tasks import process_video
    task = process_video.delay(task_id, video_url)

    return jsonify({
        'task_id': task.id,
        'status': 'queued',
        'message': 'Video queued for transcription'
    }), 202


@app.route('/api/status/<task_id>')
def get_status(task_id):
    from tasks import process_video
    task = process_video.AsyncResult(task_id)

    response = {
        'task_id': task_id,
        'state': task.state,
    }

    if task.state == 'PENDING':
        response['status'] = 'pending'
        response['message'] = 'Waiting to start...'
    elif task.state == 'PROGRESS':
        response['status'] = task.info.get('status', 'processing')
        response['message'] = task.info.get('message', 'Processing...')
        response['progress'] = task.info.get('progress', 0)
    elif task.state == 'SUCCESS':
        result = task.result
        response['status'] = 'completed'
        response['transcription'] = result.get('transcription', '')
        response['srt'] = result.get('srt', '')
        response['title'] = result.get('title', '')
        response['duration'] = result.get('duration', 0)
    elif task.state == 'FAILURE':
        response['status'] = 'failed'
        response['error'] = str(task.info) if task.info else 'Unknown error'
    else:
        response['status'] = task.state.lower()
        response['message'] = 'Processing...'

    return jsonify(response)


@app.route('/api/health')
def health():
    return jsonify({
        'status': 'healthy',
        'service': 'video-transcriber',
        'version': '2.0.0'
    })


@app.route('/robots.txt')
def robots():
    return 'User-agent: *\nAllow: /\nSitemap: /sitemap.xml\n', 200, {'Content-Type': 'text/plain'}


@app.route('/sitemap.xml')
def sitemap():
    # Domain will be set via canonical URL / env var later
    domain = os.environ.get('SITE_URL', 'https://example.com')
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>{domain}/</loc>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>
</urlset>'''
    return xml, 200, {'Content-Type': 'application/xml'}


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
