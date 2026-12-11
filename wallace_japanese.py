"""Japanese batch lab: local experiment, Explore handoff, and mLabs reuse."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
import csv
import io
import json
import math
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
import uuid
import zipfile
import shutil

from flask import jsonify, request, send_file

MAX_ITEMS = 30
MAX_VIDEO_BYTES = 300 * 1024 * 1024


def build_schedule(start_at: str, quantity: int, window_hours: int, now: datetime | None = None):
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= MAX_ITEMS:
        raise ValueError('A quantidade precisa estar entre 1 e 30 Reels.')
    if isinstance(window_hours, bool) or not isinstance(window_hours, int) or not 1 <= window_hours <= 24:
        raise ValueError('A janela precisa estar entre 1 e 24 horas.')
    try:
        start = datetime.strptime(str(start_at), '%Y-%m-%dT%H:%M')
    except (TypeError, ValueError):
        raise ValueError('Escolha a data e o horário inicial.')
    current = now or datetime.now().replace(second=0, microsecond=0)
    if start < current + timedelta(minutes=15):
        raise ValueError('Escolha um início com pelo menos 15 minutos de antecedência.')
    spacing_minutes = window_hours * 60 / quantity
    return [(start + timedelta(minutes=index * spacing_minutes)).strftime('%Y-%m-%dT%H:%M')
            for index in range(quantity)]


class JapaneseStore:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.file = self.root / 'studio_baskets.sqlite3'
        self.media_root = self.root / 'studio_japanese'
        self.covers_dir = self.media_root / 'covers'
        self.exports_dir = self.media_root / 'exports'
        self.lock = threading.RLock()
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS japanese_experiments(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Ativo',
                    profile_id TEXT NOT NULL DEFAULT '', quantity INTEGER NOT NULL DEFAULT 30,
                    window_hours INTEGER NOT NULL DEFAULT 24, start_at TEXT NOT NULL DEFAULT '',
                    cover_path TEXT NOT NULL DEFAULT '', caption TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL, updated TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS japanese_items(
                    id TEXT PRIMARY KEY, experiment TEXT NOT NULL, source_id TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '', source_url TEXT NOT NULL DEFAULT '', data TEXT NOT NULL,
                    path TEXT NOT NULL DEFAULT '', duration REAL, validation TEXT NOT NULL DEFAULT '{}',
                    cover_applied INTEGER NOT NULL DEFAULT 0, caption_applied INTEGER NOT NULL DEFAULT 0,
                    cover_snapshot TEXT NOT NULL DEFAULT '', caption_snapshot TEXT NOT NULL DEFAULT '',
                    caption_override TEXT, caption_custom INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'Recebido', scheduled_at TEXT NOT NULL DEFAULT '',
                    external_batch TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
                    position INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL,
                    UNIQUE(experiment, source_id),
                    FOREIGN KEY(experiment) REFERENCES japanese_experiments(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS japanese_items_experiment_order
                    ON japanese_items(experiment, position, created);
                CREATE TABLE IF NOT EXISTS japanese_preferences(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            ''')
            item_columns = {row['name'] for row in db.execute('PRAGMA table_info(japanese_items)')}
            if 'cover_snapshot' not in item_columns:
                db.execute("ALTER TABLE japanese_items ADD COLUMN cover_snapshot TEXT NOT NULL DEFAULT ''")
            if 'caption_snapshot' not in item_columns:
                db.execute("ALTER TABLE japanese_items ADD COLUMN caption_snapshot TEXT NOT NULL DEFAULT ''")
            self._seed_preferences(db)

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.file, timeout=20)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                connection.execute('PRAGMA foreign_keys=ON')
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _seed_preferences(db):
        defaults = {'auto_cover': True, 'auto_caption': True,
                    'auto_process': True, 'add_to_current': True, 'schedule_after_approval': True}
        for key, value in defaults.items():
            db.execute('INSERT OR IGNORE INTO japanese_preferences(key,value) VALUES(?,?)',
                       (key, json.dumps(value)))

    def preferences(self, db=None):
        if db is not None:
            return {row['key']: json.loads(row['value']) for row in db.execute('SELECT key,value FROM japanese_preferences')}
        with self.db() as connection:
            return self.preferences(connection)

    def get_or_create(self):
        with self.lock, self.db() as db:
            row = db.execute("SELECT id FROM japanese_experiments WHERE status='Ativo' ORDER BY created DESC LIMIT 1").fetchone()
            if row:
                return row['id']
            now = datetime.now().isoformat(timespec='seconds')
            experiment_id = uuid.uuid4().hex
            db.execute('INSERT INTO japanese_experiments(id,name,status,quantity,window_hours,created,updated) VALUES(?,?,?,?,?,?,?)',
                       (experiment_id, 'Instagram Zero — Japonês', 'Ativo', 30, 24, now, now))
            return experiment_id

    def new_experiment(self):
        with self.lock, self.db() as db:
            now = datetime.now().isoformat(timespec='seconds')
            db.execute("UPDATE japanese_experiments SET status='Arquivado',updated=? WHERE status='Ativo'", (now,))
            experiment_id = uuid.uuid4().hex
            db.execute('INSERT INTO japanese_experiments(id,name,status,quantity,window_hours,created,updated) VALUES(?,?,?,?,?,?,?)',
                       (experiment_id, 'Instagram Zero — Japonês', 'Ativo', 30, 24, now, now))
            return experiment_id

    def save_settings(self, data, profile_lookup):
        experiment_id = str(data.get('experiment_id') or self.get_or_create())
        name, profile_id = data.get('name', 'Instagram Zero — Japonês'), data.get('profile_id', '')
        quantity, window_hours = data.get('quantity', 30), data.get('window_hours', 24)
        start_at, caption = data.get('start_at', ''), data.get('caption', '')
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            raise ValueError('Dê um nome de até 100 caracteres para o experimento.')
        if not isinstance(profile_id, str):
            raise ValueError('Escolha um perfil Instagram válido.')
        profile_id = profile_id.strip()
        if profile_id and not profile_lookup(profile_id):
            raise ValueError('O destino precisa ser um perfil Instagram ativo no Studio.')
        if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= MAX_ITEMS:
            raise ValueError('A quantidade precisa estar entre 1 e 30 Reels.')
        if isinstance(window_hours, bool) or not isinstance(window_hours, int) or not 1 <= window_hours <= 24:
            raise ValueError('A janela precisa estar entre 1 e 24 horas.')
        if not isinstance(start_at, str):
            raise ValueError('Data e horário inicial inválidos.')
        if start_at:
            try:
                datetime.strptime(start_at, '%Y-%m-%dT%H:%M')
            except ValueError:
                raise ValueError('Data e horário inicial inválidos.')
        if not isinstance(caption, str) or len(caption) > 2200:
            raise ValueError('A legenda precisa ter até 2.200 caracteres. O texto não foi alterado.')
        now = datetime.now().isoformat(timespec='seconds')
        with self.lock, self.db() as db:
            row = db.execute("SELECT id FROM japanese_experiments WHERE id=? AND status='Ativo'", (experiment_id,)).fetchone()
            if not row:
                raise ValueError('Este experimento não está mais ativo. Abra ou crie outro experimento.')
            current = db.execute('SELECT quantity,window_hours,start_at FROM japanese_experiments WHERE id=?', (experiment_id,)).fetchone()
            if (current['quantity'], current['window_hours'], current['start_at']) != (quantity, window_hours, start_at):
                db.execute("UPDATE japanese_items SET scheduled_at='',updated=? WHERE experiment=? AND external_batch='' AND status='Aprovado'",
                           (now, experiment_id))
            db.execute('UPDATE japanese_experiments SET name=?,profile_id=?,quantity=?,window_hours=?,start_at=?,caption=?,updated=? WHERE id=?',
                       (name.strip(), profile_id, quantity, window_hours, start_at, caption, now, experiment_id))
        return experiment_id

    def add_videos(self, experiment_id, videos, context, preferences):
        added, duplicate = [], []
        now = datetime.now().isoformat(timespec='seconds')
        source = str((context or {}).get('network') or 'Explorar')[:40]
        with self.lock, self.db() as db:
            exp = db.execute("SELECT * FROM japanese_experiments WHERE id=? AND status='Ativo'", (experiment_id,)).fetchone()
            if not exp:
                raise ValueError('O experimento atual não está disponível.')
            existing = db.execute('SELECT COUNT(*) FROM japanese_items WHERE experiment=?', (experiment_id,)).fetchone()[0]
            for video in videos:
                source_id = str(video.id)
                if db.execute('SELECT 1 FROM japanese_items WHERE experiment=? AND source_id=?', (experiment_id, source_id)).fetchone():
                    duplicate.append(source_id)
                    continue
                if existing + len(added) >= MAX_ITEMS:
                    raise ValueError('O experimento aceita até 30 vídeos. Crie outro experimento para continuar.')
                data = video.__dict__ if hasattr(video, '__dict__') else dict(video)
                cover_ok = bool(preferences.get('auto_cover') and exp['cover_path'])
                caption_ok = bool(preferences.get('auto_caption') and exp['caption'])
                item_id = uuid.uuid4().hex
                db.execute('''INSERT INTO japanese_items(
                    id,experiment,source_id,source,source_url,data,duration,cover_applied,caption_applied,
                    cover_snapshot,caption_snapshot,status,position,created,updated)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (item_id, experiment_id, source_id, source, str(getattr(video, 'url', '') or data.get('url', '')),
                     json.dumps(data, ensure_ascii=False), getattr(video, 'duration', None) if hasattr(video, 'duration') else data.get('duration'),
                     int(cover_ok), int(caption_ok), exp['cover_path'] if cover_ok else '',
                     exp['caption'] if caption_ok else '', 'Recebido', existing + len(added), now, now))
                added.append(item_id)
            if added:
                db.execute("UPDATE japanese_items SET scheduled_at='',updated=? WHERE experiment=? AND external_batch='' AND status='Aprovado'",
                           (now, experiment_id))
        return added, duplicate

    def experiment(self, experiment_id):
        with self.db() as db:
            row = db.execute('SELECT * FROM japanese_experiments WHERE id=?', (experiment_id,)).fetchone()
            if not row:
                return None, []
            items = [dict(item) for item in db.execute('SELECT * FROM japanese_items WHERE experiment=? ORDER BY position,created',
                                                        (experiment_id,)).fetchall()]
        result = dict(row)
        for item in items:
            try:
                item['validation'] = json.loads(item['validation'] or '{}')
                item['video'] = json.loads(item.pop('data'))
            except (TypeError, ValueError):
                item['validation'], item['video'] = {}, {}
            item['caption'] = item['caption_override'] if item['caption_custom'] else (item.get('caption_snapshot') or result['caption'])
            cover_path = item.get('cover_snapshot') or result['cover_path']
            item['cover_url'] = f"/api/japanese/cover/{Path(cover_path).name}" if cover_path else ''
            item['cover_applied'] = bool(item['cover_applied'])
            item['caption_applied'] = bool(item['caption_applied'])
            item['caption_custom'] = bool(item['caption_custom'])
        return result, items

    def history(self):
        with self.db() as db:
            rows = db.execute('''SELECT e.*,COUNT(i.id) AS item_count,
                SUM(CASE WHEN i.status IN ('Pronto','Aguardando aprovação','Aprovado','Agendando','Agendado','Publicado') THEN 1 ELSE 0 END) AS prepared,
                SUM(CASE WHEN i.status IN ('Aprovado','Agendando','Agendado','Publicado') THEN 1 ELSE 0 END) AS approved,
                SUM(CASE WHEN i.status='Agendado' THEN 1 ELSE 0 END) AS scheduled,
                SUM(CASE WHEN i.status='Publicado' THEN 1 ELSE 0 END) AS published
                FROM japanese_experiments e LEFT JOIN japanese_items i ON i.experiment=e.id
                WHERE e.status!='Ativo' GROUP BY e.id ORDER BY e.created DESC LIMIT 50''').fetchall()
        return [dict(row) for row in rows]


def validate_video(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError('O arquivo do vídeo não foi encontrado.')
    if path.suffix.lower() != '.mp4':
        raise ValueError('O publicador atual aceita MP4 nesta fila. O original foi preservado.')
    size = path.stat().st_size
    if size <= 0:
        raise ValueError('O arquivo está vazio.')
    if size > MAX_VIDEO_BYTES:
        raise ValueError('O Reel ultrapassa 300 MB. Ele foi mantido na pasta original, mas não pode ser enviado à mLabs.')
    from wallace_editor import executable
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    result = subprocess.run([executable('ffprobe'), '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)],
                            capture_output=True, timeout=30, creationflags=flags)
    if result.returncode:
        raise ValueError('O ffprobe não conseguiu ler o MP4.')
    try:
        data = json.loads(result.stdout)
    except (ValueError, TypeError):
        raise ValueError('O ffprobe retornou dados inválidos.')
    video = next((stream for stream in data.get('streams', []) if stream.get('codec_type') == 'video'), None)
    if not video:
        raise ValueError('O arquivo não contém uma faixa de vídeo.')
    duration = float(data.get('format', {}).get('duration') or video.get('duration') or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('A duração do vídeo não foi identificada.')
    width, height = int(video.get('width') or 0), int(video.get('height') or 0)
    if width <= 0 or height <= 0:
        raise ValueError('A resolução do vídeo não foi identificada.')
    codec = str(video.get('codec_name') or 'desconhecido')
    audio = next((stream for stream in data.get('streams', []) if stream.get('codec_type') == 'audio'), None)
    return dict(path=str(path), size=size, width=width, height=height,
                orientation='vertical' if height >= width else 'horizontal', duration=round(duration, 2),
                video_codec=codec, audio=bool(audio), audio_codec=str(audio.get('codec_name') or '') if audio else '',
                compatible=(codec == 'h264' and height >= width))


def prepare_video(path, store, experiment_id, item_id):
    """Keep source media intact; create a compatible H.264 copy only when needed."""
    source = Path(path).resolve()
    info = validate_video(source)
    if info['compatible']:
        return str(source), info
    from wallace_editor import executable
    output_dir = store.media_root / 'prepared' / experiment_id
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / ('reel_' + re.sub(r'[^a-zA-Z0-9_-]', '_', item_id) + '_h264.mp4')
    temporary = output.with_name(output.stem + '.part.mp4')
    command = [executable('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-i', str(source),
               '-map', '0:v:0', '-map', '0:a?', '-map_metadata', '0', '-vf',
               'scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2',
               '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p']
    if info['audio']:
        if info['audio_codec'] == 'aac':
            command.extend(['-c:a', 'copy'])
        else:
            command.extend(['-c:a', 'aac', '-b:a', '192k'])
    else:
        command.append('-an')
    command.extend(['-movflags', '+faststart', str(temporary)])
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        result = subprocess.run(command, capture_output=True, timeout=3600, creationflags=flags)
        if result.returncode:
            raise ValueError('O FFmpeg não conseguiu preparar uma cópia compatível deste vídeo.')
        prepared = validate_video(temporary)
        if not prepared['compatible']:
            raise ValueError('A cópia preparada ainda não atende ao formato H.264 vertical.')
        temporary.replace(output)
        prepared['path'] = str(output.resolve())
        return str(output.resolve()), prepared
    except Exception:
        temporary.unlink(missing_ok=True)
        output.unlink(missing_ok=True)
        raise


def normalize_cover_image(raw):
    if not raw or len(raw) > 20 * 1024 * 1024:
        raise ValueError('A imagem está vazia ou excede 20 MB.')
    try:
        from PIL import Image, ImageOps
        source = Image.open(io.BytesIO(raw))
        if source.format not in ('PNG', 'JPEG', 'WEBP'):
            raise ValueError('O conteúdo não corresponde a uma imagem PNG, JPG ou WEBP válida.')
        source.load()
        image = ImageOps.exif_transpose(source)
        if 'A' in image.getbands():
            rgba = image.convert('RGBA')
            background = Image.new('RGB', rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel('A'))
            image = background
        else:
            image = image.convert('RGB')
        image.thumbnail((1080, 1920), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        quality = 92
        while True:
            output.seek(0)
            output.truncate(0)
            image.save(output, format='JPEG', quality=quality, optimize=True, progressive=True)
            if output.tell() <= 7_800_000:
                return output.getvalue()
            if quality > 62:
                quality -= 8
            else:
                image = image.resize((max(1, int(image.width * .88)), max(1, int(image.height * .88))), Image.Resampling.LANCZOS)
                quality = 78
            if image.width < 320 or image.height < 320:
                raise ValueError('Não foi possível reduzir a capa para o limite aceito pela mLabs.')
    except ValueError:
        raise
    except Exception as error:
        raise ValueError('Não consegui abrir essa imagem. Escolha um PNG, JPG ou WEBP válido.') from error


def register_japanese(app, studio):
    store = JapaneseStore(studio.root)
    app.japanese = store
    store.get_or_create()

    def find_instagram_profile(profile_id):
        profile = app.editor.profile(profile_id)
        if not profile or profile.get('archived') or profile.get('platform', 'instagram') != 'instagram':
            return None
        return profile

    def account_state(profile):
        try:
            account = app.mlabs.binding(profile['id'])
            with app.mlabs.db() as db:
                blocked = app.mlabs.access_block_reason(db, account)
            return dict(connected=not bool(blocked), reason=str(blocked or ''), account=account)
        except Exception as error:
            return dict(connected=False, reason=str(error)[:180], account='')

    def save_cover(experiment_id, raw):
        content = normalize_cover_image(raw)
        store.covers_dir.mkdir(parents=True, exist_ok=True)
        cover_path = store.covers_dir / ('japanese_cover_' + uuid.uuid4().hex + '.jpg')
        cover_path.write_bytes(content)
        with store.lock, store.db() as db:
            changed = db.execute("UPDATE japanese_experiments SET cover_path=?,updated=? WHERE id=? AND status='Ativo'",
                                 (str(cover_path.resolve()), datetime.now().isoformat(timespec='seconds'), experiment_id)).rowcount
            if not changed:
                cover_path.unlink(missing_ok=True)
                raise ValueError('O experimento atual mudou. Atualize a seção e tente novamente.')
            if store.preferences(db).get('auto_cover'):
                db.execute("""UPDATE japanese_items SET cover_applied=1,cover_snapshot=?,updated=?
                    WHERE experiment=? AND external_batch='' AND status NOT IN ('Agendando','Agendado','Publicado')""",
                           (str(cover_path.resolve()), datetime.now().isoformat(timespec='seconds'), experiment_id))
        return cover_path

    def sync_external(experiment_id):
        experiment, items = store.experiment(experiment_id)
        if not experiment or not getattr(app, 'mlabs', None):
            return
        batches = {item['external_batch'] for item in items if item.get('external_batch')}
        for batch_id in batches:
            try:
                with app.mlabs.db() as db:
                    rows = db.execute('SELECT i.path,i.status FROM items i JOIN batches b ON b.id=i.batch WHERE b.id=?',
                                      (batch_id,)).fetchall()
                results = {str(Path(row['path']).resolve()).casefold(): row for row in rows}
                with store.lock, store.db() as db:
                    for item in items:
                        if item.get('external_batch') != batch_id:
                            continue
                        remote = results.get(str(Path(item.get('path') or '').resolve()).casefold())
                        if not remote:
                            continue
                        status = str(remote['status'] or '')
                        low = status.casefold()
                        mapped, error = 'Agendando', ''
                        if 'publicad' in low:
                            mapped = 'Publicado'
                        elif 'agendado na mlabs' in low:
                            mapped = 'Agendado'
                        elif 'falh' in low or 'erro' in low:
                            mapped, error = 'Falhou', status[:300]
                        elif 'conferir resultado' in low:
                            error = 'A mLabs pediu conferência manual do resultado.'
                        db.execute('UPDATE japanese_items SET status=?,error=?,updated=? WHERE id=?',
                                   (mapped, error, datetime.now().isoformat(timespec='seconds'), item['id']))
            except Exception:
                continue

    @app.get('/api/japanese/state')
    def japanese_state():
        experiment_id = store.get_or_create()
        sync_external(experiment_id)
        experiment, items = store.experiment(experiment_id)
        with studio.lock:
            active_jobs = {key: dict(value) for key, value in studio.jobs.items()}
        for item in items:
            job = active_jobs.get(item['source_id']) if item['status'] == 'Processando' else None
            item['download_progress'] = ({
                'state': str(job.get('state') or ''),
                'done': max(0, int(job.get('done') or 0)),
                'total': max(0, int(job.get('total') or 0)),
                'info': str(job.get('info') or '')[:180],
            } if job else None)
        profiles = []
        for profile in app.editor.profile_catalog():
            if profile.get('archived') or profile.get('platform', 'instagram') != 'instagram':
                continue
            access = account_state(profile)
            profiles.append(dict(id=profile['id'], handle=profile.get('handle') or profile.get('name') or 'Instagram',
                                 name=profile.get('name') or '', connected=access['connected'], reason=access['reason']))
        counts = dict(received=0, prepared=0, approved=0, scheduled=0, published=0, failed=0)
        for item in items:
            counts['received'] += item['status'] == 'Recebido'
            counts['prepared'] += item['status'] in ('Pronto', 'Aguardando aprovação', 'Aprovado', 'Agendando', 'Agendado', 'Publicado')
            counts['approved'] += item['status'] in ('Aprovado', 'Agendando', 'Agendado', 'Publicado')
            counts['scheduled'] += item['status'] == 'Agendado'
            counts['published'] += item['status'] == 'Publicado'
            counts['failed'] += item['status'] == 'Falhou'
        cover_url = f"/api/japanese/cover/{Path(experiment['cover_path']).name}" if experiment.get('cover_path') else ''
        return jsonify(experiment=experiment, items=items, profiles=profiles, counts=counts,
                       preferences=store.preferences(), history=store.history(), cover_url=cover_url,
                       capacity_note='O experimento Japonês admite até 30 Reels na janela escolhida; a agenda real da mLabs é conferida antes do envio.')

    @app.post('/api/japanese/settings')
    def japanese_settings():
        data = request.get_json(silent=True) or {}
        store.save_settings(data, lambda profile_id: bool(find_instagram_profile(profile_id)))
        return jsonify(ok=True)

    @app.post('/api/japanese/preferences')
    def japanese_preferences():
        data = request.get_json(silent=True) or {}
        allowed = {'auto_cover', 'auto_caption', 'auto_process', 'add_to_current', 'schedule_after_approval'}
        if not data or any(key not in allowed or not isinstance(value, bool) for key, value in data.items()):
            raise ValueError('Preferências inválidas.')
        with store.lock, store.db() as db:
            for key, value in data.items():
                db.execute('INSERT OR REPLACE INTO japanese_preferences(key,value) VALUES(?,?)',
                           (key, json.dumps(value)))
        return jsonify(ok=True, preferences=store.preferences())

    @app.post('/api/japanese/new')
    def japanese_new():
        return jsonify(ok=True, experiment_id=store.new_experiment())

    @app.post('/api/japanese/cover')
    def japanese_cover_upload():
        experiment_id = str(request.form.get('experiment_id') or store.get_or_create())
        uploaded = request.files.get('file')
        if not uploaded or not uploaded.filename:
            raise ValueError('Escolha uma imagem PNG, JPG ou WEBP para a capa.')
        if Path(uploaded.filename).suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp'):
            raise ValueError('A capa precisa estar em PNG, JPG ou WEBP.')
        raw = uploaded.stream.read(20 * 1024 * 1024 + 1)
        cover_path = save_cover(experiment_id, raw)
        return jsonify(ok=True, cover_url=f'/api/japanese/cover/{cover_path.name}', cover_path=str(cover_path.resolve()))

    @app.post('/api/japanese/cover/use-mlabs')
    def japanese_cover_from_mlabs():
        data = request.get_json(silent=True) or {}
        experiment_id = str(data.get('experiment_id') or store.get_or_create())
        profile = find_instagram_profile(str(data.get('profile_id') or ''))
        if not profile:
            raise ValueError('Escolha um perfil Instagram ativo para localizar a capa salva na mLabs.')
        account = app.mlabs.binding(profile['id'])
        with app.mlabs.db() as db:
            source = app.mlabs.cover_for_account(account, db)
        if not source or not Path(source).is_file():
            raise ValueError('Esse perfil não tem uma capa salva na mLabs. Importe uma imagem do computador primeiro.')
        cover_path = save_cover(experiment_id, Path(source).read_bytes())
        return jsonify(ok=True, cover_url=f'/api/japanese/cover/{cover_path.name}', cover_path=str(cover_path.resolve()))

    @app.get('/api/japanese/cover/<filename>')
    def japanese_cover(filename):
        if not re.fullmatch(r'japanese_cover_[a-f0-9]{32}\.jpg', filename):
            return jsonify(error='Capa não encontrada.'), 404
        path = (store.covers_dir / filename).resolve()
        if path.parent != store.covers_dir.resolve() or not path.is_file():
            return jsonify(error='Capa não encontrada.'), 404
        return send_file(path, mimetype='image/jpeg', max_age=0)

    @app.post('/api/japanese/import')
    def japanese_import():
        data = request.get_json(silent=True) or {}
        session_id, ids = data.get('session_id'), data.get('ids')
        if data.get('rights_confirmed') is not True:
            raise ValueError('Confirme que você tem permissão para reutilizar os vídeos selecionados.')
        if not isinstance(ids, list) or not ids or len(ids) > MAX_ITEMS or any(not isinstance(item, str) for item in ids):
            raise ValueError('Selecione de 1 a 30 vídeos do Explorar.')
        ids = list(dict.fromkeys(ids))
        if len(ids) > MAX_ITEMS:
            raise ValueError('Selecione até 30 vídeos por envio.')
        with studio.lock:
            session = studio._explore_session(session_id) if hasattr(studio, '_explore_session') else None
            available = session.get('records') or {} if session else studio.records
            context = session.get('context') or {} if session else (studio.context or {})
            videos = [available.get(video_id) for video_id in ids]
        if any(video is None for video in videos):
            raise ValueError('A busca mudou ou expirou. Atualize o Explorar e envie os vídeos novamente.')
        if any(not getattr(video, 'url', '') for video in videos):
            raise ValueError('Um vídeo selecionado não tem uma origem pública disponível.')
        experiment_id = store.get_or_create()
        preferences = store.preferences()
        if not preferences.get('add_to_current', True):
            _, current_items = store.experiment(experiment_id)
            if current_items:
                experiment_id = store.new_experiment()
        added, duplicates = store.add_videos(experiment_id, videos, context, store.preferences())
        process_error, queued = '', False
        if added and store.preferences().get('auto_process'):
            try:
                result = queue_items(added)
                queued = bool(result.get('queued') or result.get('ready'))
            except Exception as error:
                process_error = str(error)[:240]
        return jsonify(ok=True, experiment_id=experiment_id, added=len(added), duplicates=len(duplicates),
                       queued=queued, process_error=process_error,
                       message=f'{len(added)} vídeo(s) recebido(s).' + (f' {len(duplicates)} duplicado(s) ignorado(s).' if duplicates else '') +
                       (' O download foi aceito na fila do Studio.' if queued else ''))

    def queue_items(item_ids):
        if not isinstance(item_ids, list) or not item_ids or len(item_ids) > MAX_ITEMS:
            raise ValueError('Selecione itens válidos para processar.')
        experiment_id = store.get_or_create()
        _, all_items = store.experiment(experiment_id)
        wanted = set(item_ids)
        selected = [item for item in all_items if item['id'] in wanted]
        if len(selected) != len(wanted):
            raise ValueError('A seleção mudou. Atualize os itens e tente novamente.')
        if any(item.get('external_batch') for item in selected):
            raise ValueError('Um ou mais Reels já foram enviados à mLabs e não podem ser processados novamente.')
        allowed_states = {'Recebido', 'Falhou', 'Cancelado', 'Pronto'}
        if any(item['status'] not in allowed_states for item in selected):
            raise ValueError('Um ou mais Reels já estão em processamento, aprovados ou enviados. Aguarde ou escolha apenas itens recebidos/falhos.')
        download_items, source_by_id, source_profiles = [], {}, set()
        for item in selected:
            if item['status'] in ('Agendado', 'Publicado', 'Agendando'):
                raise ValueError('Reels já enviados não podem ser processados novamente.')
            source_id, video_data = item['source_id'], item['video']
            local_path = Path(item['path']) if item.get('path') else None
            if local_path and local_path.is_file():
                try:
                    path, info = prepare_video(local_path, store, experiment_id, item['id'])
                    with store.lock, store.db() as db:
                        db.execute("UPDATE japanese_items SET path=?,status='Pronto',validation=?,error='',updated=? WHERE id=?",
                                   (path, json.dumps(info, ensure_ascii=False), datetime.now().isoformat(timespec='seconds'), item['id']))
                    continue
                except Exception:
                    pass
            cached = studio.library.completed(source_id)
            if cached:
                try:
                    path, info = prepare_video(cached, store, experiment_id, item['id'])
                    with store.lock, store.db() as db:
                        db.execute("UPDATE japanese_items SET path=?,status='Pronto',validation=?,error='',updated=? WHERE id=?",
                                   (path, json.dumps(info, ensure_ascii=False), datetime.now().isoformat(timespec='seconds'), item['id']))
                    continue
                except Exception as error:
                    with store.lock, store.db() as db:
                        db.execute("UPDATE japanese_items SET status='Falhou',error=?,updated=? WHERE id=?",
                                   (str(error)[:300], datetime.now().isoformat(timespec='seconds'), item['id']))
                    continue
            try:
                from wallace_core import Video
                video = Video(**video_data)
            except Exception as error:
                raise ValueError(f"Não consegui restaurar o vídeo {item['id'][:8]} para baixar: {error}")
            download_items.append(video)
            source_by_id[source_id] = item['id']
            author = str(getattr(video, 'author', '') or '').strip().removeprefix('@')
            if author:
                source_profiles.add(author)
        if not download_items:
            return dict(queued=False, ready=True)
        now = datetime.now().isoformat(timespec='seconds')
        with store.lock, store.db() as db:
            for item_id in source_by_id.values():
                db.execute("UPDATE japanese_items SET status='Processando',error='',updated=? WHERE id=?", (now, item_id))

        def finished(success_ids):
            successes = set(success_ids or [])
            with studio.lock:
                job_map = {key: dict(value) for key, value in studio.jobs.items()}
            with store.lock, store.db() as db:
                for source_id, item_id in source_by_id.items():
                    job = job_map.get(source_id, {})
                    if source_id in successes:
                        path = str((job.get('outputs') or [job.get('info') or ''])[0] or '')
                        try:
                            path, info = prepare_video(path, store, experiment_id, item_id)
                            status, error = 'Pronto', ''
                        except Exception as issue:
                            info, status, error = {}, 'Falhou', str(issue)[:300]
                        db.execute('UPDATE japanese_items SET path=?,status=?,validation=?,error=?,updated=? WHERE id=?',
                                   (path if status == 'Pronto' else '', status, json.dumps(info, ensure_ascii=False), error,
                                    datetime.now().isoformat(timespec='seconds'), item_id))
                    else:
                        status = 'Cancelado' if job.get('state') == 'Cancelado' else 'Falhou'
                        error = str(job.get('info') or 'O download não foi concluído.')[:300]
                        db.execute('UPDATE japanese_items SET status=?,error=?,updated=? WHERE id=?',
                                   (status, error, datetime.now().isoformat(timespec='seconds'), item_id))
        try:
            started = studio.enqueue_batch([video.id for video in download_items],
                str(store.media_root / 'originals'), '', editor=None, videos=download_items,
                after=finished, origin='japanese_lab', search_context={'mode': 'Japonês'},
                download_profiles=sorted(source_profiles))
        except Exception:
            with store.lock, store.db() as db:
                db.executemany("UPDATE japanese_items SET status='Recebido',updated=? WHERE id=?",
                               [(datetime.now().isoformat(timespec='seconds'), item_id) for item_id in source_by_id.values()])
            raise
        return dict(queued=True, started=bool(started), ready=False, items=len(download_items))

    @app.post('/api/japanese/process')
    def japanese_process():
        data = request.get_json(silent=True) or {}
        ids = data.get('ids')
        if ids is None:
            _, items = store.experiment(store.get_or_create())
            ids = [item['id'] for item in items if item['status'] in ('Recebido', 'Falhou', 'Cancelado')]
        return jsonify(ok=True, **queue_items(ids))

    @app.post('/api/japanese/apply')
    def japanese_apply():
        data = request.get_json(silent=True) or {}
        experiment_id = store.get_or_create()
        ids, replace_custom = data.get('ids'), data.get('replace_custom') is True
        with store.lock, store.db() as db:
            exp = db.execute("SELECT cover_path,caption FROM japanese_experiments WHERE id=? AND status='Ativo'", (experiment_id,)).fetchone()
            if not exp or not exp['cover_path'] or not Path(exp['cover_path']).is_file():
                raise ValueError('Importe e salve uma capa antes de aplicar aos Reels.')
            if not exp['caption'].strip():
                raise ValueError('Cole e salve a legenda japonesa antes de aplicar aos Reels.')
            params = [datetime.now().isoformat(timespec='seconds'), experiment_id]
            where = "experiment=? AND external_batch='' AND status NOT IN ('Agendado','Publicado','Agendando')"
            if ids is not None:
                if not isinstance(ids, list) or not ids or any(not isinstance(value, str) for value in ids):
                    raise ValueError('Selecione os Reels que receberão capa e legenda.')
                where += ' AND id IN (' + ','.join('?' for _ in ids) + ')'
                params.extend(ids)
            custom_clause = '' if replace_custom else ' AND caption_custom=0'
            if replace_custom:
                changed = db.execute('''UPDATE japanese_items SET cover_applied=1,caption_applied=1,
                    cover_snapshot=?,caption_snapshot=?,caption_override=NULL,caption_custom=0,updated=? WHERE ''' + where,
                    [exp['cover_path'], exp['caption'], *params]).rowcount
            else:
                changed = db.execute('''UPDATE japanese_items SET cover_applied=1,caption_applied=1,
                    cover_snapshot=?,caption_snapshot=?,updated=? WHERE ''' + where + custom_clause,
                    [exp['cover_path'], exp['caption'], *params]).rowcount
        return jsonify(ok=True, updated=changed, preserved_custom=not replace_custom)

    @app.post('/api/japanese/approve')
    def japanese_approve():
        data = request.get_json(silent=True) or {}
        ids, experiment_id = data.get('ids'), store.get_or_create()
        schedule_generated, schedule_error = False, ''
        with store.lock, store.db() as db:
            if ids is None:
                rows = db.execute("SELECT id,path,validation,status FROM japanese_items WHERE experiment=? AND status='Pronto'", (experiment_id,)).fetchall()
            else:
                if not isinstance(ids, list) or not ids or any(not isinstance(value, str) for value in ids):
                    raise ValueError('Selecione Reels prontos para aprovar.')
                rows = db.execute('SELECT id,path,validation,status FROM japanese_items WHERE experiment=? AND id IN (' + ','.join('?' for _ in ids) + ')',
                                  (experiment_id, *ids)).fetchall()
            if not rows:
                raise ValueError('Não há vídeos prontos nesta seleção.')
            for row in rows:
                if row['status'] not in ('Pronto', 'Aprovado'):
                    raise ValueError('Aprove apenas Reels que passaram pela validação técnica.')
                validation = json.loads(row['validation'] or '{}')
                if not validation.get('path') or not Path(row['path']).is_file():
                    raise ValueError('Um Reel pronto perdeu o arquivo local. Tente processá-lo novamente.')
            db.executemany("UPDATE japanese_items SET status='Aprovado',updated=? WHERE id=?",
                           [(datetime.now().isoformat(timespec='seconds'), row['id']) for row in rows])
            prefs = store.preferences(db)
            if prefs.get('schedule_after_approval'):
                experiment = db.execute("SELECT quantity,window_hours,start_at FROM japanese_experiments WHERE id=? AND status='Ativo'", (experiment_id,)).fetchone()
                approved_rows = db.execute("SELECT id FROM japanese_items WHERE experiment=? AND status='Aprovado' AND external_batch='' ORDER BY position,created", (experiment_id,)).fetchall()
                all_count = db.execute('SELECT COUNT(*) FROM japanese_items WHERE experiment=?', (experiment_id,)).fetchone()[0]
                if experiment and all_count == experiment['quantity'] and len(approved_rows) == experiment['quantity']:
                    try:
                        times = build_schedule(experiment['start_at'], experiment['quantity'], experiment['window_hours'])
                        db.executemany('UPDATE japanese_items SET scheduled_at=?,updated=? WHERE id=?',
                            [(when, datetime.now().isoformat(timespec='seconds'), row['id']) for row, when in zip(approved_rows, times)])
                        schedule_generated = True
                    except ValueError as issue:
                        schedule_error = str(issue)
        return jsonify(ok=True, approved=len(rows), schedule_generated=schedule_generated, schedule_error=schedule_error)

    @app.post('/api/japanese/caption')
    def japanese_caption():
        data = request.get_json(silent=True) or {}
        item_id, reset, caption = str(data.get('id') or ''), data.get('reset') is True, data.get('caption', '')
        experiment_id = store.get_or_create()
        if not reset and (not isinstance(caption, str) or len(caption) > 2200):
            raise ValueError('A legenda individual pode ter até 2.200 caracteres.')
        with store.lock, store.db() as db:
            row = db.execute('SELECT status,external_batch FROM japanese_items WHERE id=? AND experiment=?', (item_id, experiment_id)).fetchone()
            if not row:
                raise ValueError('Reel não encontrado neste experimento.')
            if row['external_batch'] or row['status'] in ('Agendando', 'Agendado', 'Publicado'):
                raise ValueError('A legenda de um Reel enviado à mLabs não é alterada automaticamente.')
            default_caption = db.execute('SELECT caption FROM japanese_experiments WHERE id=?', (experiment_id,)).fetchone()['caption']
            db.execute('''UPDATE japanese_items SET caption_override=?,caption_custom=?,caption_snapshot=?,
                caption_applied=1,updated=? WHERE id=?''',
                (None if reset else caption, 0 if reset else 1, default_caption if reset else caption,
                 datetime.now().isoformat(timespec='seconds'), item_id))
        return jsonify(ok=True)

    @app.post('/api/japanese/remove')
    def japanese_remove():
        data = request.get_json(silent=True) or {}
        ids = data.get('ids')
        if not isinstance(ids, list) or not ids or any(not isinstance(value, str) for value in ids):
            raise ValueError('Selecione itens para remover da fila.')
        experiment_id = store.get_or_create()
        with store.lock, store.db() as db:
            rows = db.execute('SELECT id,external_batch,status FROM japanese_items WHERE experiment=? AND id IN (' + ','.join('?' for _ in ids) + ')',
                              (experiment_id, *ids)).fetchall()
            if len(rows) != len(set(ids)):
                raise ValueError('Um ou mais itens não estão mais no experimento.')
            if any(row['external_batch'] or row['status'] in ('Agendando', 'Agendado', 'Publicado') for row in rows):
                raise ValueError('Itens enviados à mLabs permanecem no histórico; confira ou cancele na própria mLabs.')
            db.executemany('DELETE FROM japanese_items WHERE id=?', [(item_id,) for item_id in ids])
            db.execute("UPDATE japanese_items SET scheduled_at='' WHERE experiment=? AND external_batch='' AND status='Aprovado'", (experiment_id,))
        return jsonify(ok=True, removed=len(ids))

    @app.post('/api/japanese/reorder')
    def japanese_reorder():
        ids = (request.get_json(silent=True) or {}).get('ids')
        if not isinstance(ids, list) or any(not isinstance(value, str) for value in ids):
            raise ValueError('Ordem de Reels inválida.')
        experiment_id = store.get_or_create()
        with store.lock, store.db() as db:
            rows = db.execute('SELECT id,external_batch FROM japanese_items WHERE experiment=?', (experiment_id,)).fetchall()
            if set(ids) != {row['id'] for row in rows}:
                raise ValueError('A lista de Reels mudou. Atualize antes de reordenar.')
            if any(row['external_batch'] for row in rows):
                raise ValueError('Itens enviados à mLabs não podem ser reordenados.')
            db.executemany('UPDATE japanese_items SET position=?,updated=? WHERE id=?',
                           [(index, datetime.now().isoformat(timespec='seconds'), item_id) for index, item_id in enumerate(ids)])
            db.execute("UPDATE japanese_items SET scheduled_at='' WHERE experiment=? AND external_batch='' AND status='Aprovado'", (experiment_id,))
        return jsonify(ok=True)

    @app.post('/api/japanese/schedule/preview')
    def japanese_schedule_preview():
        experiment_id = store.get_or_create()
        experiment, items = store.experiment(experiment_id)
        approved = [item for item in items if item['status'] == 'Aprovado' and not item.get('external_batch')]
        if len(items) != experiment['quantity'] or len(approved) != experiment['quantity']:
            raise ValueError(f"A programação exige {experiment['quantity']} vídeos, todos prontos e aprovados. Há {len(items)} recebido(s) e {len(approved)} aprovado(s).")
        times = build_schedule(experiment['start_at'], experiment['quantity'], experiment['window_hours'])
        for item in approved:
            if not item.get('path') or not Path(item['path']).is_file():
                raise ValueError('Um dos vídeos aprovados não existe mais no computador.')
        with store.lock, store.db() as db:
            db.executemany('UPDATE japanese_items SET scheduled_at=?,updated=? WHERE id=?',
                           [(when, datetime.now().isoformat(timespec='seconds'), item['id']) for item, when in zip(approved, times)])
        return jsonify(ok=True, times=times, interval_minutes=experiment['window_hours'] * 60 / experiment['quantity'], count=len(times))

    @app.post('/api/japanese/schedule/submit')
    def japanese_schedule_submit():
        data = request.get_json(silent=True) or {}
        if data.get('confirm') is not True:
            raise ValueError('Confirme o envio à mLabs depois de revisar a programação.')
        experiment_id = store.get_or_create()
        experiment, items = store.experiment(experiment_id)
        profile = find_instagram_profile(experiment.get('profile_id') or '')
        if not profile:
            raise ValueError('Escolha um perfil Instagram ativo.')
        access = account_state(profile)
        if not access['connected']:
            raise ValueError('O perfil não está pronto na mLabs: ' + access['reason'])
        if not experiment.get('cover_path') or not Path(experiment['cover_path']).is_file():
            raise ValueError('A capa do experimento não está disponível.')
        if not experiment.get('caption', '').strip():
            raise ValueError('Cole e salve a legenda japonesa antes do agendamento.')
        if len(items) != experiment['quantity'] or any(item['status'] != 'Aprovado' or not item.get('scheduled_at') or item.get('external_batch') for item in items):
            raise ValueError('Gere a programação e aprove todos os Reels antes de enviar.')
        if any(not item.get('cover_applied') or not item.get('caption_applied') for item in items):
            raise ValueError('Aplique a capa e a legenda aos Reels antes de enviar.')
        if {item.get('cover_snapshot') or experiment['cover_path'] for item in items} != {experiment['cover_path']}:
            raise ValueError('A capa padrão mudou. Aplique a capa atual a todos os Reels pendentes antes de enviar.')
        if {item['caption'] for item in items} != {experiment['caption']}:
            raise ValueError('A mLabs atual recebe uma legenda por lote. Para usar legendas individuais, exporte o pacote ou restaure a legenda padrão antes do envio.')
        times = [item['scheduled_at'] for item in items]
        bridge = app.mlabs
        bridge.ensure_calendar_fresh(profile['id'], months=3)
        account = bridge.binding(profile['id'])
        daily_limit = 30
        with bridge.lock, bridge.db() as db:
            blocked = bridge.access_block_reason(db, account)
            if blocked:
                raise ValueError(blocked)
            capacity = dict(bridge._reserved_by_day(db, account))
            for value in times:
                day = datetime.strptime(value, '%Y-%m-%dT%H:%M').strftime('%Y-%m-%d')
                capacity[day] = capacity.get(day, 0) + 1
                if capacity[day] > daily_limit:
                    raise ValueError(f"A agenda da mLabs já tem {capacity[day] - 1} publicação(ões) nessa data. O limite desta seção é {daily_limit} por dia; ajuste a janela ou exporte o pacote para agendar manualmente.")
            jobs = []
            for item in items:
                info = validate_video(item['path'])
                if not info.get('compatible'):
                    raise ValueError(f"{Path(item['path']).name}: o publicador atual exige MP4 H.264 vertical. O original continua preservado; revise este arquivo antes de enviar.")
                jobs.append(dict(state='Concluído', path=item['path']))
            batch_id = bridge.enqueue(profile, account, jobs, times, mode='scheduled', schedule_variant='japanese',
                                      cover_path=experiment['cover_path'], caption=experiment['caption'],
                                      network='instagram', daily_limit=daily_limit, caption_exact=True)
            with store.lock, store.db() as local_db:
                local_db.executemany("UPDATE japanese_items SET status='Agendando',external_batch=?,updated=? WHERE id=?",
                    [(batch_id, datetime.now().isoformat(timespec='seconds'), item['id']) for item in items])
            with bridge.db() as queue_db:
                queue_db.execute("UPDATE batches SET status='Aguardando vaga' WHERE id=?", (batch_id,))
        bridge.dispatch_waiting()
        return jsonify(ok=True, batch_id=batch_id, status='Agendando',
                       message='Lote colocado na fila mLabs. O Studio só marcará como agendado após a confirmação real do publicador.')

    @app.post('/api/japanese/export')
    def japanese_export():
        data = request.get_json(silent=True) or {}
        if data.get('confirm') is not True:
            raise ValueError('Confirme a criação do pacote local. Ele copia os vídeos e pode ocupar espaço em disco.')
        experiment_id = store.get_or_create()
        experiment, items = store.experiment(experiment_id)
        if not items or any(item['status'] not in ('Aprovado', 'Agendando', 'Agendado', 'Publicado') or not item.get('path') for item in items):
            raise ValueError('O pacote exige vídeos aprovados com arquivo local.')
        if any(not item.get('cover_applied') or not item.get('caption_applied') for item in items):
            raise ValueError('Aplique a capa e a legenda antes de exportar o pacote.')
        if any(not Path(item['path']).is_file() for item in items):
            raise ValueError('Um dos arquivos aprovados não está mais disponível.')
        if any(not item.get('scheduled_at') for item in items):
            times = build_schedule(experiment['start_at'], len(items), experiment['window_hours'])
            with store.lock, store.db() as db:
                db.executemany('UPDATE japanese_items SET scheduled_at=?,updated=? WHERE id=?',
                               [(when, datetime.now().isoformat(timespec='seconds'), item['id']) for item, when in zip(items, times)])
            _, items = store.experiment(experiment_id)
        store.exports_dir.mkdir(parents=True, exist_ok=True)
        total_bytes = sum(Path(item['path']).stat().st_size for item in items)
        cover_paths = []
        for item in items:
            raw_cover = item.get('cover_snapshot') or experiment.get('cover_path')
            cover_path = Path(raw_cover).resolve() if raw_cover else None
            if not cover_path or not cover_path.is_file():
                raise ValueError('Uma das capas associadas aos Reels não está mais disponível.')
            if cover_path.parent != store.covers_dir.resolve():
                raise ValueError('O caminho de uma capa não pertence à biblioteca local do experimento.')
            if cover_path not in cover_paths:
                cover_paths.append(cover_path)
            item['export_cover_path'] = cover_path
        total_bytes += sum(path.stat().st_size for path in cover_paths)
        if shutil.disk_usage(store.exports_dir).free < total_bytes + 100 * 1024 * 1024:
            raise ValueError('Não há espaço livre suficiente para criar o pacote sem risco de encher o disco.')
        package = store.exports_dir / ('japones_' + experiment_id + '_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.zip')
        cover_names = {path: ('Capa_padrao.jpg' if len(cover_paths) == 1 else f'Capas/Capa_{index:02d}.jpg')
                       for index, path in enumerate(cover_paths, 1)}
        rows = []
        for index, item in enumerate(items, 1):
            rows.append(dict(numero=index, id=item['source_id'], origem=item['source'], video=f'Reel_{index:02d}.mp4',
                             capa=cover_names[item['export_cover_path']], legenda=item['caption'],
                             horario=item['scheduled_at'], status=item['status']))
        try:
            with zipfile.ZipFile(package, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                for row, item in zip(rows, items):
                    archive.write(item['path'], row['video'])
                    archive.writestr(f"legendas/Legenda_{row['numero']:02d}.txt", row['legenda'].encode('utf-8'))
                for cover_path, archive_name in cover_names.items():
                    archive.write(cover_path, archive_name)
                csv_buffer = io.StringIO(newline='')
                writer = csv.DictWriter(csv_buffer, fieldnames=['numero', 'id', 'origem', 'video', 'capa', 'horario', 'status'], delimiter=';')
                writer.writeheader()
                writer.writerows([{key: value for key, value in row.items() if key != 'legenda'} for row in rows])
                archive.writestr('cronograma.csv', ('\ufeff' + csv_buffer.getvalue()).encode('utf-8'))
                archive.writestr('manifesto.json', json.dumps(dict(experimento=experiment['name'],
                    perfil=profile_handle(app, experiment['profile_id']), janela_horas=experiment['window_hours'],
                    quantidade=experiment['quantity'], itens=rows), ensure_ascii=False, indent=2).encode('utf-8'))
        except Exception:
            package.unlink(missing_ok=True)
            raise
        return send_file(package, mimetype='application/zip', as_attachment=True, download_name=package.name, conditional=True)


def profile_handle(app, profile_id):
    try:
        profile = app.editor.profile(profile_id)
        return str((profile or {}).get('handle') or '')
    except Exception:
        return ''
