from flask import Flask, render_template, request, jsonify, send_from_directory
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, 'downloads')
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.config['JSON_AS_ASCII'] = False

status_data = {
    'downloads': [],
    'total': 0,
    'success': 0,
    'fail': 0,
    'active': 0,
    'running': False,
    'started_at': None,
}
status_lock = threading.Lock()


def reset_status(total=0):
    with status_lock:
        status_data['downloads'] = []
        status_data['total'] = total
        status_data['success'] = 0
        status_data['fail'] = 0
        status_data['active'] = total
        status_data['running'] = total > 0
        status_data['started_at'] = int(time.time()) if total > 0 else None


def append_result(result):
    with status_lock:
        status_data['downloads'].append(result)
        if result['status'] == 'success':
            status_data['success'] += 1
        else:
            status_data['fail'] += 1
        status_data['active'] = max(0, status_data['active'] - 1)
        if status_data['active'] == 0:
            status_data['running'] = False


def get_status_snapshot():
    with status_lock:
        done = status_data['success'] + status_data['fail']
        total = status_data['total']
        progress = round((done / total) * 100, 1) if total else 0
        return {
            **status_data,
            'progress': progress,
        }


def extract_kwai_links(text):
    pattern = r'(https?://[^\s<>"\']+|(?:https?://)?k\.kwai\.com/[^\s<>"\']+|(?:https?://)?(?:www\.)?kwai\.com/[^\s<>"\']+)'
    found = re.findall(pattern, text or '')
    links = []

    for url in found:
        url = url.strip().rstrip('.,);]\'}"')
        if not url.startswith('http'):
            url = 'https://' + url
        parsed = urlparse(url)
        if 'kwai.com' in parsed.netloc:
            links.append(url)

    seen = set()
    unique = []
    for link in links:
        if link not in seen:
            seen.add(link)
            unique.append(link)
    return unique


def resolve_short_link(url):
    headers = {
        'User-Agent': 'Mozilla/5.0',
        'Referer': 'https://www.kwai.com/'
    }
    try:
        response = requests.get(url, headers=headers, allow_redirects=True, timeout=15)
        return response.url
    except Exception:
        return url


def extract_video_id(url):
    if 'k.kwai.com' in url:
        url = resolve_short_link(url)

    patterns = [
        r'kwai\.com/video/(\d+)',
        r'kwai\.com/f/([A-Za-z0-9_\-]+)',
        r'photoId=([A-Za-z0-9_\-]+)',
    ]

    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None


def get_video_url(kwai_id):
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Referer': 'https://www.kwai.com/'
    }

    candidates = [
        f'https://www.kwai.com/video/{kwai_id}',
        f'https://www.kwai.com/f/{kwai_id}',
    ]

    patterns = [
        r'"playUrl"\s*:\s*"([^"]+)"',
        r'"playUrls"\s*:\s*\[\s*"([^"]+)"',
        r'"videoUrl"\s*:\s*"([^"]+)"',
        r'"srcNoMark"\s*:\s*"([^"]+)"',
        r'src="([^"]+\.mp4[^"]*)"',
    ]

    for page_url in candidates:
        try:
            response = requests.get(page_url, headers=headers, timeout=20)
            html = response.text
            for pattern in patterns:
                match = re.search(pattern, html)
                if match:
                    media_url = match.group(1).replace('\\u002F', '/').replace('\\/', '/').replace('\\', '')
                    if '.mp4' in media_url:
                        return media_url
        except Exception:
            continue
    return None


def download_video(video_url, original_link, kwai_id=None):
    if not video_url:
        return {
            'link': original_link,
            'status': 'fail',
            'message': 'Não foi possível localizar o MP4 do vídeo.',
            'timestamp': time.strftime('%H:%M:%S')
        }

    base_name = kwai_id or str(int(time.time()))
    filename = f'kwai_{base_name}_{int(time.time() * 1000)}.mp4'
    filepath = os.path.join(DOWNLOAD_DIR, filename)

    headers = {
        'User-Agent': 'Mozilla/5.0',
        'Referer': 'https://www.kwai.com/'
    }

    try:
        response = requests.get(video_url, headers=headers, stream=True, timeout=90)
        response.raise_for_status()
        with open(filepath, 'wb') as file:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    file.write(chunk)

        return {
            'link': original_link,
            'status': 'success',
            'file': filename,
            'size': os.path.getsize(filepath),
            'video_url': video_url,
            'timestamp': time.strftime('%H:%M:%S')
        }
    except Exception as exc:
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except OSError:
                pass
        return {
            'link': original_link,
            'status': 'fail',
            'message': str(exc),
            'timestamp': time.strftime('%H:%M:%S')
        }


def process_link(link):
    kwai_id = extract_video_id(link)
    if not kwai_id:
        return {
            'link': link,
            'status': 'fail',
            'message': 'ID do vídeo não encontrado.',
            'timestamp': time.strftime('%H:%M:%S')
        }

    video_url = get_video_url(kwai_id)
    return download_video(video_url, link, kwai_id)


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/status')
def status():
    return jsonify(get_status_snapshot())


@app.route('/parse', methods=['POST'])
def parse_links():
    data = request.get_json(silent=True) or {}
    raw = data.get('text', '')
    links = extract_kwai_links(raw)
    return jsonify({'count': len(links), 'links': links})


@app.route('/download', methods=['POST'])
def start_download():
    data = request.get_json(silent=True) or {}
    raw = data.get('text', '')
    links = extract_kwai_links(raw)

    if not links:
        reset_status(0)
        return jsonify({'status': 'error', 'message': 'Nenhum link Kwai válido encontrado.', 'count': 0}), 400

    reset_status(len(links))

    def worker(batch):
        with ThreadPoolExecutor(max_workers=min(5, len(batch))) as executor:
            future_map = {executor.submit(process_link, link): link for link in batch}
            for future in as_completed(future_map):
                try:
                    result = future.result()
                except Exception as exc:
                    result = {
                        'link': future_map[future],
                        'status': 'fail',
                        'message': str(exc),
                        'timestamp': time.strftime('%H:%M:%S')
                    }
                append_result(result)

    threading.Thread(target=worker, args=(links,), daemon=True).start()
    return jsonify({'status': 'started', 'count': len(links), 'links': links})


@app.route('/downloads/<path:filename>')
def serve_download(filename):
    return send_from_directory(DOWNLOAD_DIR, filename, as_attachment=True)


@app.route('/open-folder')
def open_folder():
    return jsonify({'path': DOWNLOAD_DIR})


if __name__ == '__main__':
    print('Kwai Downloader Pro rodando em http://127.0.0.1:5000')
    app.run(host='127.0.0.1', port=5000, debug=True)
