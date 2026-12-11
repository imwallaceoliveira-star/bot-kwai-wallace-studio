"""Public-page Kwai collector. No remote JavaScript is executed."""
from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import re
import socket
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class Cancelled(Exception):
    pass


class DataParser:
    """Strict subset of Nuxt's data serialization, never eval/exec."""
    token = re.compile(r'\s*("(?:\\.|[^"\\])*"|-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|[A-Za-z_$][\w$]*|[{}\[\]():,;=])')

    def __init__(self, text, env=None):
        self.tokens = []
        pos = 0
        while pos < len(text):
            m = self.token.match(text, pos)
            if not m:
                if not text[pos:].strip():
                    break
                raise ValueError('Formato de dados não suportado.')
            self.tokens.append(m[1])
            pos = m.end()
        self.i = 0
        self.env = env or {}

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else ''

    def take(self, expected=None):
        value = self.peek()
        if not value or (expected is not None and value != expected):
            raise ValueError('Dados incompletos ou formato alterado.')
        self.i += 1
        return value

    def value(self, depth=0):
        if depth > 100:
            raise ValueError('Dados muito profundos.')
        t = self.take()
        if t == '{':
            result = {}
            while self.peek() != '}':
                key = self.take()
                key = json.loads(key) if key.startswith('"') else key
                self.take(':')
                result[key] = self.value(depth + 1)
                if self.peek() != ',':
                    break
                self.take(',')
            self.take('}')
            return result
        if t == '[':
            result = []
            while self.peek() != ']':
                result.append(self.value(depth + 1))
                if self.peek() != ',':
                    break
                self.take(',')
            self.take(']')
            return result
        if t.startswith('"'):
            return json.loads(t)
        if re.fullmatch(r'-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?', t):
            return float(t) if any(c in t for c in '.eE') else int(t)
        if t in ('true', 'false', 'null', 'undefined'):
            return {'true': True, 'false': False, 'null': None, 'undefined': None}[t]
        if t == 'void':
            self.take('0')
            return None
        if t == 'Array':
            self.take('(')
            n = self.value(depth + 1)
            self.take(')')
            if not isinstance(n, int) or not 0 <= n <= 10000:
                raise ValueError('Array inválido.')
            return [None] * n
        if t in self.env:
            return self.env[t]
        raise ValueError('Expressão não permitida nos dados: ' + t[:40])


def parse_nuxt(page):
    match = re.search(r'window\.__NUXT__\s*=\s*(.*?)</script>', page, re.S)
    if not match:
        return {}
    source = match[1].strip().rstrip(';')
    m = re.fullmatch(r'\(function\(([^)]*)\)\{(.*)\}\((.*)\)\)', source, re.S)
    if not m:
        parser = DataParser(source)
        result = parser.value()
        if parser.peek():
            raise ValueError('Dados adicionais inesperados.')
        return result
    args_parser = DataParser('[' + m[3] + ']')
    args = args_parser.value()
    names = [x.strip() for x in m[1].split(',') if x.strip()]
    if len(names) != len(args):
        raise ValueError('Parâmetros de dados inconsistentes.')
    env = dict(zip(names, args))
    parser = DataParser(m[2], env)
    while parser.peek() != 'return':
        name = parser.take()
        parser.take('[')
        index = parser.value()
        parser.take(']')
        parser.take('=')
        value = parser.value()
        parser.take(';')
        if name not in env or not isinstance(env[name], list) or not isinstance(index, int) or not 0 <= index < len(env[name]):
            raise ValueError('Referência de dados inválida.')
        env[name][index] = value
    parser.take('return')
    result = parser.value()
    if parser.peek() == ';':
        parser.take(';')
    if parser.peek():
        raise ValueError('Expressão adicional não permitida.')
    return result


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def kwai_url(url):
    if not isinstance(url, str):
        raise ValueError('Link inválido.')
    url = url.strip()
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    p = urlparse(url)
    if p.scheme not in ('https', 'http') or p.username or p.password or p.port not in (None, 443, 80) or not (p.hostname == 'kwai.com' or (p.hostname or '').endswith('.kwai.com') or p.hostname == 'm.kwaiapps.com'):
        raise ValueError('Use um link do domínio kwai.com.')
    return p._replace(scheme='https', fragment='').geturl()


def video_id(url):
    p = urlparse(kwai_url(url))
    m = re.search(r'/(?:video|f)/([\w-]+)(?:/|$)', p.path)
    if m:
        return m[1]
    m = re.search(r'/photo/\d+/([\w-]+)(?:/|$)', p.path)
    if m:
        return m[1]
    for key in ('photoId', 'photo_id'):
        values = parse_qs(p.query).get(key, [])
        if values and re.fullmatch(r'[\w-]+', values[0]):
            return values[0]
    return None


def extract_links(text):
    found = re.findall(r'(?:https?://|(?:www\.|k\.)?kwai\.com/)[^\s<>"\']+', text)
    result = []
    for raw in found:
        try:
            url = kwai_url(raw.rstrip('.,);]}\'"'))
            if url not in result:
                result.append(url)
        except ValueError:
            continue
    return result


def public_url(url):
    p = urlparse(url)
    if p.scheme not in ('https', 'http') or not p.hostname or p.username or p.password or p.port not in (None, 443, 80):
        raise ValueError('Endereço de mídia inválido.')
    addresses = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == 'https' else 80), type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError('Endereços locais não são permitidos.')
    return url


def number(value):
    try:
        n = int(value)
        return n if n >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def timestamp(value):
    if isinstance(value, (int, float)):
        return value / 1000 if value > 100000000000 else value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
        except ValueError:
            pass
    return None


@dataclass
class Video:
    id: str
    url: str
    title: str = 'Vídeo do Kwai'
    author: str = ''
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    published: float | None = None
    media: list[str] = field(default_factory=list)
    source: str = ''
    velocity: float | None = None
    covers: list[str] = field(default_factory=list)
    duration: float | None = None
    external_id: str = ''
    video_url: str = ''
    needs_resolve: bool = False
    # Only populated for locally-planned Reel segments. Normal downloads unchanged.
    clip_start: float | None = None
    clip_length: float | None = None
    clip_source_id: str = ''
    # Optional provenance retained by the Kwai mining library and profile baskets.
    mining_source_id: str = ''
    mining_source_input: str = ''
    mining_album_id: str = ''
    # Optional per-video visual headline chosen in the Explore headline flow.
    headline_override: str = ''


def video_duration(obj):
    """Seconds from schema.org ISO duration or Kwai's millisecond manifest."""
    if obj.get('@type') == 'VideoObject':
        match = re.fullmatch(r'PT(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?', str(obj.get('duration', '')))
        if match and any(match.groups()):
            value = sum(float(n or 0)*scale for n, scale in zip(match.groups(), (3600,60,1)))
            return value if value > 0 else None
    manifest = obj.get('transcode_manifest_info') or {}
    if isinstance(manifest, str):
        try:
            manifest = json.loads(manifest)
        except ValueError:
            return None
    if isinstance(manifest, dict):
        for adaptation in manifest.get('adaptationSet') or []:
            value = adaptation.get('duration') if isinstance(adaptation, dict) else None
            if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 86400000:
                return value / 1000
    return None


@dataclass
class SearchPage:
    videos: list[Video]
    cursor: str | int | None
    has_more: bool
    origin: str


def collect_records(state, source=''):
    result = {}
    for obj in walk(state):
        if obj.get('@type') == 'VideoObject':
            url = obj.get('url') or obj.get('mainEntityOfPage', {}).get('@id')
            try:
                vid = video_id(url)
                if not vid:
                    continue
                url = kwai_url(url)
            except (ValueError, TypeError):
                continue
            creator = obj.get('creator', {})
            person = creator.get('mainEntity', creator) if isinstance(creator, dict) else {}
            v = Video(vid, url, obj.get('description') or obj.get('name') or 'Vídeo do Kwai', person.get('alternateName') or person.get('name', ''), published=timestamp(obj.get('uploadDate')), comments=number(obj.get('commentCount')), source=source)
            media = obj.get('contentUrl')
            thumbnails = obj.get('thumbnailUrl', [])
            v.covers = [x for x in (thumbnails if isinstance(thumbnails, list) else [thumbnails]) if isinstance(x, str)]
            if isinstance(media, str):
                v.media.append(media)
            for stat in obj.get('interactionStatistic', []):
                kind = stat.get('interactionType', {}).get('@type', '').split('/')[-1]
                field_name = {'WatchAction': 'views', 'LikeAction': 'likes', 'ShareAction': 'shares'}.get(kind)
                if field_name:
                    setattr(v, field_name, number(stat.get('userInteractionCount')))
        elif 'photo_id_str' in obj or ('photo_id' in obj and 'caption' in obj):
            vid = str(obj.get('photo_id_str') or obj.get('photo_id'))
            author = str(obj.get('kwai_id') or obj.get('user_name') or '')
            url = 'https://www.kwai.com/@' + quote(str(obj.get('kwai_id') or obj.get('user_id_str') or 'user'), safe='') + '/video/' + vid
            v = Video(vid, url, obj.get('caption') or 'Vídeo do Kwai', author, number(obj.get('view_count')), number(obj.get('like_count')), number(obj.get('comment_count')), number(obj.get('forward_count')), timestamp(obj.get('timestamp')), source=source)
            v.media = [x['url'] for x in obj.get('main_mv_urls', []) if isinstance(x, dict) and isinstance(x.get('url'), str)]
            v.covers = [x['url'] for key in ('cover_thumbnail_urls', 'cover_first_frame_urls') for x in (obj.get(key) or []) if isinstance(x, dict) and isinstance(x.get('url'), str)]
        else:
            continue
        v.duration = video_duration(obj)
        if v.id not in result or (not result[v.id].media and v.media):
            result[v.id] = v
    return list(result.values())


class KwaiClient:
    def __init__(self, cancel=None):
        self.cancel = cancel or threading.Event()
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36', 'Referer': 'https://www.kwai.com/', 'Accept-Language': 'pt-BR,pt;q=0.9'})
        retry = Retry(total=2, connect=2, read=0, backoff_factor=.7, status_forcelist=[429, 500, 502, 503, 504], allowed_methods=['GET'], respect_retry_after_header=False)
        self.session.mount('https://', HTTPAdapter(max_retries=retry))

    def check(self):
        if self.cancel.is_set():
            raise Cancelled('Cancelado.')

    def get(self, url, page=False):
        for _ in range(6):
            self.check()
            if page:
                url = kwai_url(url)
            public_url(url)
            response = self.session.get(url, timeout=(10, 20), stream=True, allow_redirects=False)
            if response.status_code in (301, 302, 303, 307, 308):
                target = urljoin(url, response.headers.get('Location', ''))
                response.close()
                url = target
                continue
            response.raise_for_status()
            return response
        raise ValueError('Muitos redirecionamentos.')

    def page(self, url):
        with self.get(url, page=True) as r:
            content = bytearray()
            for chunk in r.iter_content(65536):
                self.check()
                content.extend(chunk)
                if len(content) > 8 * 1024 * 1024:
                    raise ValueError('Página maior que o limite de segurança.')
            return r.url, content.decode('utf-8', errors='replace')

    def discover(self, query, mode='Palavra-chave', limit=50):
        query = query.strip()
        if not query:
            raise ValueError('Digite um perfil ou uma palavra-chave.')
        if mode == 'Perfil':
            if query.startswith(('http://', 'https://')):
                url = kwai_url(query)
                username = unquote(urlparse(url).path.strip('/')).removeprefix('@')
            else:
                username = query.removeprefix('@')
                url = 'https://www.kwai.com/@' + quote(username, safe='')
            if not username or '/' in username:
                raise ValueError('Use @usuario ou o link da página do perfil.')
        else:
            url = 'https://www.kwai.com/discover/' + quote(query, safe='')
        _, page = self.page(url)
        state = parse_nuxt(page)
        data = state.get('data', [])
        if mode == 'Perfil':
            records = collect_records([d.get('feedsData', {}) for d in data if isinstance(d, dict)], query)
        else:
            # Recommended feeds are not search results. Only use the page's
            # explicitly described VideoObjects for keyword discovery.
            objects = [x for x in walk(data) if x.get('@type') == 'VideoObject']
            records = collect_records(objects, query)
        if mode == 'Perfil':
            records = [v for v in records if unquote(urlparse(v.url).path.split('/')[1]).removeprefix('@').casefold() == username.casefold() or v.author.casefold() == username.casefold()]
        if not records:
            raise ValueError('A página não expôs vídeos deste perfil/termo. Ela pode exigir carregamento no navegador ou estar indisponível. Nenhum resultado foi inventado.')
        return records[:max(1, min(limit, 200))]

    def search_page(self, query, mode='Palavra-chave', cursor=None, count=20):
        """Public web API; cursor values stay opaque for profile searches.

        Keyword pages currently omit a cursor, but accept a numeric offset.
        The UI also stops if an offset is ignored and returns only duplicates.
        """
        query = query.strip()
        if not query or len(query) > 200:
            raise ValueError('Digite uma busca de até 200 caracteres.')
        count = max(1, min(int(count), 50))
        username = ''
        if mode == 'Perfil':
            if query.startswith(('https://', 'http://')):
                username = unquote(urlparse(kwai_url(query)).path.strip('/')).removeprefix('@')
            else:
                username = query.removeprefix('@')
            if not username or '/' in username or any(c.isspace() for c in username):
                raise ValueError('No modo Perfil, use o @ exato ou o link do perfil. Para nomes de famosos, use Palavra-chave.')
            endpoint = '/rest/o/w/pc/feed/profile'
            referer = 'https://www.kwai.com/@' + quote(username, safe='')
            payload = {'userId': username, 'fromPage': 'PC_PROFILE', 'beforePage': '', 'pcursor': '' if cursor is None else cursor, 'count': count}
        else:
            endpoint = '/rest/o/w/pwa/v2/search/word/outer'
            term = quote(re.sub(r'\s+', '-', query), safe='')
            referer = 'https://www.kwai.com/discover/' + term
            payload = {'ai_content': False, 'need_ld_json': False, 'need_tdk': False, 'searchWord': term, 'pcursor': 0 if cursor is None else cursor, 'count': count, 'mobile': True, 'request_source': 1102, 'fromUser': False, 'crawler': 'unidentified', 'seoDefaultFilterV2': True, 'url': referer}
        self.check()
        with self.session.post('https://www.kwai.com' + endpoint, json=payload, headers={'Referer': referer, 'Origin': 'https://www.kwai.com'}, timeout=(10, 25), stream=True, allow_redirects=False) as response:
            if 300 <= response.status_code < 400:
                raise ValueError('O Kwai redirecionou a pesquisa. Abra a página no navegador para verificar sua disponibilidade.')
            response.raise_for_status()
            raw = bytearray()
            for chunk in response.iter_content(65536):
                self.check()
                raw.extend(chunk)
                if len(raw) > 16 * 1024 * 1024:
                    raise ValueError('A resposta da pesquisa ultrapassou o limite por página.')
            try:
                data = json.loads(raw)
            except (ValueError, UnicodeError):
                raise ValueError('O Kwai não retornou dados de pesquisa válidos.') from None
        if not isinstance(data, dict) or data.get('result') != 1:
            raise ValueError('O Kwai não liberou esta consulta. Nenhuma recomendação substituiu os resultados; tente novamente mais tarde.')
        feeds = data.get('feeds') or []
        if not isinstance(feeds, list):
            raise ValueError('Formato de pesquisa alterado pelo Kwai.')
        videos = collect_records(feeds, query)
        # Profile response is already scoped by the server; retain only the
        # requested handle when it is supplied in each returned item.
        if mode == 'Perfil':
            videos = [v for v in videos if v.author.casefold() == username.casefold() or unquote(urlparse(v.url).path.split('/')[1]).removeprefix('@').casefold() == username.casefold()]
        next_cursor = data.get('cursor', data.get('pcursor'))
        if next_cursor == 'no_more' or not videos:
            return SearchPage(videos, None, False, referer)
        if next_cursor is None or next_cursor == '':
            if mode == 'Perfil':
                return SearchPage(videos, None, False, referer)
            next_cursor = int(cursor or 0) + len(feeds)
        if next_cursor == cursor:
            return SearchPage(videos, None, False, referer)
        return SearchPage(videos, next_cursor, True, referer)

    def resolve(self, url):
        original_id = video_id(url)
        final_url, page = self.page(url)
        expected = original_id or video_id(final_url)
        records = collect_records(parse_nuxt(page), url)
        if not expected:
            raise ValueError('O link não revelou um ID de vídeo. Use o link completo.')
        for v in records:
            if v.id == expected and v.media:
                return v
        raise ValueError('O vídeo solicitado não está disponível nesta página. Recomendações de outros vídeos foram ignoradas.')


class Library:
    def __init__(self, path):
        self.path = str(path)
        with self.connect() as db:
            db.executescript('CREATE TABLE IF NOT EXISTS videos(id TEXT PRIMARY KEY, data TEXT NOT NULL); CREATE TABLE IF NOT EXISTS snapshots(id TEXT, at REAL, views INTEGER, likes INTEGER); CREATE INDEX IF NOT EXISTS snap_idx ON snapshots(id,at); CREATE TABLE IF NOT EXISTS downloads(id TEXT PRIMARY KEY, path TEXT, size INTEGER, sha256 TEXT, at REAL);')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=20)
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, records):
        now = time.time()
        with self.connect() as db:
            for v in records:
                old = db.execute('SELECT at,views FROM snapshots WHERE id=? AND at<=? AND views IS NOT NULL ORDER BY at DESC LIMIT 1', (v.id, now - 60)).fetchone()
                if old and v.views is not None and v.views >= old[1]:
                    v.velocity = (v.views - old[1]) / ((now - old[0]) / 3600)
                db.execute('INSERT OR REPLACE INTO videos VALUES (?,?)', (v.id, json.dumps(asdict(v), ensure_ascii=False)))
                db.execute('INSERT INTO snapshots VALUES (?,?,?,?)', (v.id, now, v.views, v.likes))
            db.execute('DELETE FROM snapshots WHERE at < ?', (now - 90*86400,))

    def load(self):
        with self.connect() as db:
            rows = db.execute('SELECT data FROM videos ORDER BY rowid DESC LIMIT 2000').fetchall()
        return [Video(**json.loads(r[0])) for r in rows]

    def completed(self, vid):
        with self.connect() as db:
            row = db.execute('SELECT path,size,sha256 FROM downloads WHERE id=?', (vid,)).fetchone()
        if row:
            p = Path(row[0])
            if p.is_file() and p.stat().st_size == row[1]:
                with p.open('rb') as f:
                    digest = hashlib.file_digest(f, 'sha256').hexdigest()
                if digest == row[2]:
                    return p
        return None

    def mark(self, vid, path, size, digest):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO downloads VALUES (?,?,?,?,?)', (vid, str(path), size, digest, time.time()))


def download(v, folder, library, cancel, progress=lambda *_: None, resolver=None):
    client = KwaiClient(cancel)
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    client.check()
    existing = library.completed(v.id)
    if existing and Path(existing).resolve().parent == folder:
        client.session.close()
        return existing, 'Já baixado'
    safe_id = re.sub(r'[^\w-]', '_', v.id)[:80]
    prefix = '' if v.id.startswith(('instagram_', 'tiktok_')) else 'kwai_'
    target = folder / (prefix + safe_id + '.mp4')
    if target.exists():
        target = folder / (prefix + safe_id + '_' + str(time.time_ns()) + '.mp4')
    part = target.with_suffix('.mp4.part')
    candidates = list(v.media)
    refreshed = False
    errors = []
    try:
        while True:
            if not candidates:
                if refreshed:
                    raise ValueError('Não foi possível baixar a mídia. ' + (errors[-1] if errors else ''))
                refreshed = True
                candidates = (resolver(v.url) if resolver else client.resolve(v.url)).media
                if not candidates:
                    raise ValueError('Nenhum MP4 direto disponível para este vídeo.')
            media = candidates.pop(0)
            client.check()
            try:
                with client.get(media) as r:
                    total = number(r.headers.get('Content-Length')) or 0
                    if total > 1024**3:
                        raise ValueError('Arquivo maior que 1 GB.')
                    # Larger network blocks reduce Python/progress callback overhead
                    # on large videos while keeping cancellation checks responsive.
                    chunks = r.iter_content(1024 * 1024)
                    first = next(chunks, b'')
                    # MP4 uses an ISO BMFF ftyp box near the beginning.
                    if len(first) < 12 or b'ftyp' not in first[:64]:
                        raise ValueError('A resposta não é um MP4 válido.')
                    done = 0
                    digest = hashlib.sha256()
                    with part.open('wb') as output:
                        for chunk in _with_first(first, chunks):
                            client.check()
                            done += len(chunk)
                            if done > 1024**3:
                                raise ValueError('Limite de 1 GB excedido.')
                            output.write(chunk)
                            digest.update(chunk)
                            progress(done, total)
                    if total and done != total:
                        raise ValueError('Download incompleto; tamanho divergente.')
                    client.check()
                    part.replace(target)
                    library.mark(v.id, target, done, digest.hexdigest())
                    return target, 'Concluído'
            except Cancelled:
                raise
            except (requests.RequestException, ValueError, OSError) as exc:
                errors.append(str(exc).split('?')[0][:200])
                part.unlink(missing_ok=True)
    finally:
        part.unlink(missing_ok=True)
        client.session.close()


def _with_first(first, chunks):
    yield first
    yield from chunks
