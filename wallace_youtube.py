"""Public YouTube Shorts discovery and download for Wallace Studio Explore."""
from __future__ import annotations
import hashlib
from pathlib import Path
import re
import tempfile
import time
import uuid
from urllib.parse import urlsplit
from itertools import islice

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError
from wallace_core import Cancelled, SearchPage, Video
from wallace_editor import executable, probe

SHORTS_MAX_SECONDS = 180
MAX_BYTES = 1024 ** 3

class Quiet:
    def debug(self, *args): pass
    def warning(self, *args): pass
    def error(self, *args): pass

def _youtube_channel_shorts(value: str) -> str:
    value = value.strip()
    if value.startswith(('http://', 'https://')):
        parts = urlsplit(value)
        host = (parts.hostname or '').lower()
        if host not in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
            raise ValueError('Use um @handle ou link de canal do YouTube.')
        path = parts.path.strip('/')
        if path.endswith('/shorts'):
            return f'https://www.youtube.com/{path}'
        if re.fullmatch(r'@[^/]+', path) or re.fullmatch(r'(channel|c|user)/[^/]+', path):
            return f'https://www.youtube.com/{path}/shorts'
        raise ValueError('Cole o link principal do canal ou use @handle; links de vídeo vão na busca por palavra-chave.')
    handle = value.removeprefix('@').strip()
    if not re.fullmatch(r'[A-Za-z0-9._-]{1,100}', handle):
        raise ValueError('Digite um @handle válido do YouTube.')
    return f'https://www.youtube.com/@{handle}/shorts'

def _thumbnail_urls(entry: dict, video_id: str) -> list[str]:
    """Keep a usable YouTube poster even when flat search omits `thumbnail`."""
    candidates = []
    direct = entry.get('thumbnail')
    if isinstance(direct, str):
        candidates.append((0, direct))
    thumbnails = entry.get('thumbnails')
    if isinstance(thumbnails, list):
        for item in thumbnails:
            if not isinstance(item, dict) or not isinstance(item.get('url'), str):
                continue
            url = item['url']
            parsed = urlsplit(url)
            host = (parsed.hostname or '').lower()
            if parsed.scheme != 'https' or not (host == 'i.ytimg.com' or host == 'img.youtube.com' or host.endswith('.ytimg.com')):
                continue
            width = item.get('width') if isinstance(item.get('width'), int) else 0
            height = item.get('height') if isinstance(item.get('height'), int) else 0
            candidates.append((width * height, url))
    for _, url in sorted(candidates, reverse=True):
        parsed = urlsplit(url)
        host = (parsed.hostname or '').lower()
        if parsed.scheme == 'https' and (host == 'i.ytimg.com' or host == 'img.youtube.com' or host.endswith('.ytimg.com')):
            return [url]
    return [f'https://i.ytimg.com/vi/{video_id}/hqdefault.jpg']


def _as_video(entry: dict, *, channel: bool) -> Video | None:
    if not isinstance(entry, dict):
        return None
    video_id = str(entry.get('id') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{6,20}', video_id):
        return None
    duration = entry.get('duration')
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        if not channel:
            return None
        duration = None
    elif duration <= 0 or duration > SHORTS_MAX_SECONDS:
        return None
    published = None
    date = str(entry.get('upload_date') or '')
    if re.fullmatch(r'\d{8}', date):
        try:
            published = time.mktime(time.strptime(date, '%Y%m%d'))
        except ValueError:
            pass
    url = f'https://www.youtube.com/shorts/{video_id}'
    views = entry.get('view_count')
    if isinstance(views, bool) or not isinstance(views, int) or views < 0:
        views = None
    return Video(
        id='youtube_' + video_id,
        url=url,
        title=str(entry.get('title') or 'Short sem título')[:300],
        author=str(entry.get('uploader') or entry.get('channel') or entry.get('uploader_id') or '').strip()[:120],
        views=views,
        published=published,
        source='YouTube Shorts',
        covers=_thumbnail_urls(entry, video_id),
        duration=float(duration) if duration is not None else None,
        external_id=video_id,
    )

def search_shorts(query: str, mode: str, cancel, cursor=None, count=20) -> SearchPage:
    query = str(query or '').strip()
    if not query or len(query) > 200:
        raise ValueError('Digite uma palavra-chave ou canal do YouTube de até 200 caracteres.')
    if mode not in ('Palavra-chave', 'Canal'):
        raise ValueError('No YouTube Shorts, escolha Palavra-chave ou Canal.')
    try:
        offset = max(0, int(cursor or 0))
    except (TypeError, ValueError):
        raise ValueError('Cursor de busca do YouTube inválido.') from None
    count = max(1, min(int(count or 20), 50))
    if cancel.is_set():
        raise Cancelled()
    if mode == 'Canal':
        targets = [_youtube_channel_shorts(query)]
        playlist = True
    else:
        # Combine normal relevance with #shorts-tagged results for more
        # variety, while _as_video still excludes videos longer than 3 min.
        targets = [f'ytsearch{offset + count}:' + query + ' #shorts',
                   f'ytsearch{offset + count}:' + query]
        playlist = False
    sources = []
    source_has_more = []
    errors = []
    for target in targets:
        if cancel.is_set():
            raise Cancelled()
        options = dict(
            quiet=True, no_warnings=True, logger=Quiet(), skip_download=True,
            extract_flat='in_playlist', ignoreerrors=True, noplaylist=not playlist,
            playliststart=offset + 1, playlistend=offset + count,
            socket_timeout=20, retries=1, extractor_retries=1,
        )
        try:
            with YoutubeDL(options) as ydl:
                result = ydl.extract_info(target, download=False)
        except DownloadError as exc:
            if cancel.is_set():
                raise Cancelled()
            errors.append(exc)
            sources.append([])
            source_has_more.append(False)
            continue
        if cancel.is_set():
            raise Cancelled()
        entries = result.get('entries', []) if isinstance(result, dict) else []
        entries = list(islice(entries or [], count))
        source_has_more.append(len(entries) >= count)
        source_videos = []
        for entry in entries:
            if cancel.is_set():
                raise Cancelled()
            video = _as_video(entry, channel=mode == 'Canal')
            if video:
                source_videos.append(video)
        sources.append(source_videos)
    if not any(sources) and errors:
        raise ValueError('O YouTube não liberou esta busca agora. Tente novamente ou abra o canal no navegador.') from None
    videos = []
    seen = set()
    # Interleave the ranked lists so one query variant does not dominate.
    for rank in range(max((len(source) for source in sources), default=0)):
        for source in sources:
            if rank >= len(source):
                continue
            video = source[rank]
            if video.id not in seen:
                seen.add(video.id)
                videos.append(video)
    has_more = any(source_has_more)
    next_cursor = str(offset + count) if has_more else None
    if not videos and offset == 0:
        raise ValueError('Não encontrei Shorts públicos nesta busca. Tente outro termo ou confirme o @ do canal.')
    origin = 'YouTube Shorts · busca pública por canal' if mode == 'Canal' else 'YouTube Shorts · busca ampliada'
    return SearchPage(videos, next_cursor, has_more, origin)

def download(video: Video, folder, library, cancel, progress):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    prior = library.completed(video.id)
    if prior and Path(prior).resolve().parent == folder:
        return prior, 'Já baixado'
    safe_id = re.sub(r'[^\w-]', '_', video.id)[:80]
    target = folder / (safe_id + '.mp4')
    if target.exists():
        target = folder / (safe_id + '_' + uuid.uuid4().hex[:8] + '.mp4')
    def hook(data):
        if cancel.is_set():
            raise Cancelled()
        done = int(data.get('downloaded_bytes') or 0)
        total = int(data.get('total_bytes') or data.get('total_bytes_estimate') or 0)
        if done > MAX_BYTES or total > MAX_BYTES:
            raise ValueError('O Short ultrapassa o limite de 1 GB.')
        progress(done, total)
    with tempfile.TemporaryDirectory(prefix='.wallace-youtube-', dir=folder) as temp:
        options = dict(
            quiet=True, no_warnings=True, logger=Quiet(), noplaylist=True,
            format='bv*[height<=1920]+ba/b[height<=1920]/best',
            merge_output_format='mp4', outtmpl=str(Path(temp) / 'short.%(ext)s'),
            ffmpeg_location=str(Path(executable('ffmpeg')).parent),
            socket_timeout=25, retries=2, fragment_retries=2,
            concurrent_fragment_downloads=2, max_filesize=MAX_BYTES,
            progress_hooks=[hook],
        )
        try:
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info(video.url, download=True)
        except DownloadError:
            if cancel.is_set():
                raise Cancelled()
            raise ValueError('O YouTube não liberou o download deste Short. Pode estar restrito ou indisponível.') from None
        if cancel.is_set():
            raise Cancelled()
        candidates = [path for path in Path(temp).glob('short.*') if path.suffix.lower() in ('.mp4', '.mkv', '.webm', '.mov')]
        if not candidates:
            raise ValueError('O download não produziu um vídeo completo.')
        source = candidates[0]
        metadata = probe(source)
        if metadata.get('width') and metadata.get('height') and metadata['width'] > metadata['height']:
            raise ValueError('Este vídeo é horizontal, então não se encaixa no formato Shorts.')
        if info.get('duration') and abs(metadata['duration'] - info['duration']) > 2:
            raise ValueError('Download incompleto: duração diferente da informada pelo YouTube.')
        if source.stat().st_size > MAX_BYTES:
            raise ValueError('O Short ultrapassa o limite de 1 GB.')
        with source.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        source.replace(target)
        library.mark(video.id, target, target.stat().st_size, digest)
        return target, 'Concluído'
