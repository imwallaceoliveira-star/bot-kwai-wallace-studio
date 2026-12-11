"""Local, resumable visual scene search and clip export for Wallace Studio.

All image analysis uses classical OpenCV descriptors and stays on this machine.
Similarity values are ranking signals; they are not identity or accuracy claims.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid

from flask import jsonify, request, send_file

VIDEO_SUFFIXES = {'.mp4', '.mkv', '.mov'}
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp'}
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def _cv2():
    try:
        import cv2
        import numpy as np
        return cv2, np
    except Exception as error:
        raise ValueError('O OpenCV não está disponível neste Python. Instale os requisitos locais do Wallace Studio.') from error


def _downloads_directory():
    """Return the user's actual Downloads known folder when running on Windows."""
    if os.name == 'nt':
        try:
            import ctypes

            class GUID(ctypes.Structure):
                _fields_ = [('Data1', ctypes.c_uint32), ('Data2', ctypes.c_uint16),
                            ('Data3', ctypes.c_uint16), ('Data4', ctypes.c_ubyte * 8)]

            folder_id = GUID(0x374DE290, 0x123F, 0x4565,
                             (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
            path = ctypes.c_wchar_p()
            shell32 = ctypes.WinDLL('shell32', use_last_error=True)
            shell32.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), ctypes.c_uint32, ctypes.c_void_p,
                                                     ctypes.POINTER(ctypes.c_wchar_p)]
            shell32.SHGetKnownFolderPath.restype = ctypes.c_long
            result = shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(path))
            if result == 0 and path.value:
                value = Path(path.value)
                ole32 = ctypes.WinDLL('ole32')
                ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
                ole32.CoTaskMemFree.restype = None
                ole32.CoTaskMemFree(ctypes.cast(path, ctypes.c_void_p))
                return value
            if path.value:
                ole32 = ctypes.WinDLL('ole32')
                ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
                ole32.CoTaskMemFree.restype = None
                ole32.CoTaskMemFree(ctypes.cast(path, ctypes.c_void_p))
        except Exception:
            pass
    return Path.home() / 'Downloads'


def _image_feature(image):
    cv2, np = _cv2()
    if image is None or image.size == 0:
        raise ValueError('Não consegui ler esta imagem.')
    h, w = image.shape[:2]
    scale = min(1.0, 480.0 / max(h, w))
    if scale < 1:
        image = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
    hist = cv2.normalize(hist, None).astype(np.float32).flatten()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    orb = cv2.ORB_create(nfeatures=180, scaleFactor=1.2, nlevels=6, fastThreshold=10)
    keypoints, descriptors = orb.detectAndCompute(gray, None)
    if descriptors is not None and keypoints:
        order = sorted(range(len(keypoints)), key=lambda index: keypoints[index].response, reverse=True)[:120]
        descriptors = descriptors[order].astype(np.uint8, copy=False)
    else:
        descriptors = np.empty((0, 32), dtype=np.uint8)
    # A compact perceptual hash is a complementary signal, not facial recognition.
    square = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(square)[:8, :8]
    median = float(np.median(dct.reshape(-1)[1:]))
    phash = 0
    for bit, value in enumerate(dct.reshape(-1)):
        if value > median:
            phash |= 1 << bit
    return {
        'hist': base64.b64encode(hist.tobytes()).decode('ascii'),
        'desc': base64.b64encode(descriptors.tobytes()).decode('ascii'),
        'desc_n': int(len(descriptors)), 'phash': str(phash),
        'width': int(image.shape[1]), 'height': int(image.shape[0]),
    }


def _decode_feature(feature):
    cv2, np = _cv2()
    hist_bytes = base64.b64decode(feature.get('hist') or '')
    hist = np.frombuffer(hist_bytes, dtype=np.float32).copy()
    descriptors = np.frombuffer(base64.b64decode(feature.get('desc') or ''), dtype=np.uint8).copy()
    count = int(feature.get('desc_n') or 0)
    descriptors = descriptors.reshape((count, 32)) if count else np.empty((0, 32), dtype=np.uint8)
    return hist, descriptors, int(feature.get('phash') or 0)


def _visual_score(frame_feature, reference_feature):
    """Return a 0..1 comparison index, not a probability or identity verdict."""
    cv2, np = _cv2()
    fh, fd, fp = _decode_feature(frame_feature)
    rh, rd, rp = _decode_feature(reference_feature)
    color = 0.0
    if fh.size and rh.size:
        color = max(0.0, min(1.0, 1.0 - float(cv2.compareHist(fh, rh, cv2.HISTCMP_BHATTACHARYYA))))
    points = 0.0
    if len(fd) >= 2 and len(rd) >= 2:
        matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
        try:
            pairs = matcher.knnMatch(rd, fd, k=2)
            good = sum(1 for pair in pairs if len(pair) == 2 and pair[0].distance < .76 * pair[1].distance)
            points = min(1.0, good / 10.0)
        except cv2.error:
            points = 0.0
    hash_score = 1.0 - ((fp ^ rp).bit_count() / 64.0)
    return max(0.0, min(1.0, .58 * points + .27 * color + .15 * hash_score))


def _read_image(path):
    cv2, np = _cv2()
    try:
        raw = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(raw, cv2.IMREAD_COLOR)
    except Exception:
        return None


def _apply_crop(image, crop):
    cv2, _ = _cv2()
    h, w = image.shape[:2]
    normalized = _normalize_crop(crop)
    x, y, width, height = (normalized[key] for key in ('x', 'y', 'width', 'height'))
    left, top = round(x * w), round(y * h)
    right, bottom = round((x + width) * w), round((y + height) * h)
    roi = image[top:bottom, left:right]
    if roi.size == 0:
        raise ValueError('A área recortada da referência ficou vazia.')
    return roi


def _normalize_crop(crop):
    crop = crop if isinstance(crop, dict) else {}
    try:
        x, y = float(crop.get('x', 0)), float(crop.get('y', 0))
        width, height = float(crop.get('width', 1)), float(crop.get('height', 1))
    except (TypeError, ValueError) as error:
        raise ValueError('A área da foto precisa ser um recorte retangular válido.') from error
    if not all(math.isfinite(value) for value in (x, y, width, height)):
        raise ValueError('A área da foto precisa ser um recorte retangular válido.')
    if x < 0 or y < 0 or x >= 1 or y >= 1 or width <= 0 or height <= 0:
        raise ValueError('A área da foto precisa ficar dentro da imagem.')
    width, height = min(1 - x, width), min(1 - y, height)
    if width < .02 or height < .02:
        raise ValueError('Selecione uma área maior da foto para comparar.')
    return dict(x=x, y=y, width=width, height=height)


class SceneCutter:
    MODES = {'Rápido': 2.0, 'Equilibrado': 1.0, 'Detalhado': .5}
    THRESHOLDS = {'Rigoroso': .54, 'Equilibrado': .42, 'Amplo': .31}

    def __init__(self, app, editor, studio):
        self.app, self.editor, self.studio = app, editor, studio
        self.root = editor.root / 'scene_cutter'
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.threads = {}
        self.cancel_events = {}
        self.worker_slot = threading.Semaphore(1)
        with editor.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS scene_projects (id TEXT PRIMARY KEY, data TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS scene_frames (project_id TEXT NOT NULL, ts REAL NOT NULL, score REAL NOT NULL, scene_cut INTEGER NOT NULL DEFAULT 0, features TEXT NOT NULL, PRIMARY KEY(project_id,ts))')
            rows = db.execute('SELECT id,data FROM scene_projects').fetchall()
            for project_id, raw in rows:
                try:
                    data = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if data.get('analysis_status') in ('Analisando', 'Na fila'):
                    data['analysis_status'] = 'Pausado'
                    data['message'] = 'A análise anterior foi pausada ao encerrar o Studio. Retome para continuar do último quadro salvo.'
                    self._store(data, db=db)
                if data.get('refinement_status') in ('Recalculando', 'Na fila'):
                    data['refinement_status'] = 'Pausado'
                    data['refinement_message'] = 'O refinamento parou ao encerrar o Studio. Recalcule os exemplos para continuar.'
                    self._store(data, db=db)
                if data.get('export', {}).get('status') in ('Exportando', 'Na fila'):
                    data['export']['status'] = 'Interrompida'
                    data['export']['message'] = 'A exportação parou ao encerrar o Studio. Arquivos concluídos foram preservados.'
                    self._store(data, db=db)

    def _store(self, data, db=None):
        data['updated_at'] = time.time()
        if db is not None:
            db.execute('INSERT OR REPLACE INTO scene_projects(id,data,created,updated) VALUES(?,?,?,?)',
                       (data['id'], json.dumps(data, ensure_ascii=False), data.get('created_at', time.time()), data['updated_at']))
            return
        with self.editor.db() as connection:
            connection.execute('INSERT OR REPLACE INTO scene_projects(id,data,created,updated) VALUES(?,?,?,?)',
                               (data['id'], json.dumps(data, ensure_ascii=False), data.get('created_at', time.time()), data['updated_at']))

    def _get(self, project_id):
        with self.editor.db() as db:
            row = db.execute('SELECT data FROM scene_projects WHERE id=?', (project_id,)).fetchone()
        if not row:
            raise ValueError('Projeto do Cortador Inteligente não encontrado.')
        return json.loads(row[0])

    @staticmethod
    def _validate_movie_snapshot(data):
        path = Path(data['movie_path'])
        try:
            stat = path.stat()
        except OSError as error:
            raise ValueError('O filme original não está mais disponível no caminho salvo.') from error
        if stat.st_size != data.get('movie_size') or stat.st_mtime_ns != data.get('movie_modified'):
            raise ValueError('O filme original mudou desde a análise. Crie um novo projeto com o arquivo atual.')
        return path

    def _summary(self, data):
        safe = dict(data)
        for key in ('references_private', 'movie_path', 'movie_size', 'movie_modified', 'positive_features', 'negative_features'):
            safe.pop(key, None)
        safe['references'] = [dict(id=item['id'], name=item['name'], crop=item.get('crop', {'x': 0, 'y': 0, 'width': 1, 'height': 1})) for item in data.get('references_private', [])]
        return safe

    def list_projects(self):
        with self.editor.db() as db:
            rows = db.execute('SELECT data FROM scene_projects ORDER BY updated DESC').fetchall()
        result = []
        for (raw,) in rows:
            try:
                result.append(self._summary(json.loads(raw)))
            except (TypeError, ValueError, KeyError):
                continue
        return result

    def create(self, movie_path):
        path = Path(str(movie_path or '')).expanduser().resolve(strict=True)
        if path.suffix.casefold() not in VIDEO_SUFFIXES or not path.is_file():
            raise ValueError('Selecione um filme local MP4, MKV ou MOV.')
        from wallace_editor import probe
        info = probe(path)
        if info['duration'] > 7200:
            raise ValueError('Analise arquivos de até duas horas por projeto.')
        stat = path.stat()
        project_id = uuid.uuid4().hex
        folder = self.root / project_id
        folder.mkdir(parents=True, exist_ok=False)
        data = dict(id=project_id, movie_path=str(path), movie_name=path.name, movie_size=stat.st_size,
                    movie_modified=stat.st_mtime_ns, duration=float(info['duration']), width=int(info['width']),
                    height=int(info['height']), references_private=[], candidates=[], scene_cuts=[],
                    analysis_status='Pronto para analisar', progress=0, sampled=0, sensitivity='Equilibrado',
                    analysis_mode='Equilibrado', reviewed_filter='Todos', message='Adicione uma foto local da personagem e inicie a análise.',
                    export=dict(status='Pronto', progress=0, items=[], message=''), created_at=time.time())
        self._store(data)
        return self._summary(data)

    def import_extension_download(self, movie_path):
        """Import only completed MP4s placed by the extension in its fixed folder."""
        try:
            path = Path(str(movie_path or '')).expanduser().resolve(strict=True)
            import_root = (_downloads_directory() / 'Wallace Studio Imports').resolve(strict=False)
            path.relative_to(import_root)
        except (OSError, RuntimeError, ValueError) as error:
            raise ValueError('O MP4 precisa estar concluído na pasta Downloads\\Wallace Studio Imports.') from error
        if path.suffix.casefold() != '.mp4' or not path.is_file():
            raise ValueError('A extensão só transfere arquivos MP4 diretos já concluídos.')
        if path.stat().st_size < 1024:
            raise ValueError('O download está vazio ou incompleto. Aguarde o navegador terminar e tente novamente.')
        project = self.create(path)
        data = self._get(project['id'])
        data['import_source'] = 'Extensão · MP4 direto'
        data['imported_at'] = time.time()
        self._store(data)
        return self._summary(data)

    def add_reference(self, project_id, image_path):
        data = self._get(project_id)
        if data.get('analysis_status') in ('Na fila', 'Analisando') or data.get('refinement_status') in ('Na fila', 'Recalculando'):
            raise ValueError('Aguarde ou pause a análise atual antes de alterar as referências.')
        try:
            path = Path(str(image_path or '')).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise ValueError('A imagem selecionada não está mais disponível.') from error
        if path.suffix.casefold() not in IMAGE_SUFFIXES or not path.is_file():
            raise ValueError('Selecione uma imagem PNG, JPG ou WebP local.')
        image = _read_image(path)
        if image is None:
            raise ValueError('Não consegui abrir a imagem escolhida.')
        if image.shape[0] * image.shape[1] > 20_000_000:
            raise ValueError('Escolha uma imagem com até 20 megapixels.')
        ref_id = uuid.uuid4().hex[:16]
        out = self.root / project_id / ('reference_' + ref_id + '.jpg')
        cv2, _ = _cv2()
        if not cv2.imwrite(str(out), image, [cv2.IMWRITE_JPEG_QUALITY, 94]):
            raise ValueError('Não consegui salvar uma cópia local da referência.')
        feature = _image_feature(image)
        data.setdefault('references_private', []).append(dict(id=ref_id, name=path.name, path=str(out), crop=dict(x=0, y=0, width=1, height=1), feature=feature))
        data['candidates'] = []
        data['analysis_status'] = 'Pronto para analisar'
        data['message'] = 'Referência salva neste computador. Você pode ajustar o recorte antes de analisar.'
        self._store(data)
        return self._summary(data)

    def set_reference_crop(self, project_id, ref_id, crop):
        data = self._get(project_id)
        if data.get('analysis_status') in ('Na fila', 'Analisando') or data.get('refinement_status') in ('Na fila', 'Recalculando'):
            raise ValueError('Aguarde ou pause a análise atual antes de alterar o recorte.')
        ref = next((item for item in data.get('references_private', []) if item['id'] == ref_id), None)
        if not ref:
            raise ValueError('Referência não encontrada.')
        image = _read_image(Path(ref['path']))
        if image is None:
            raise ValueError('A imagem de referência local não está disponível.')
        normalized = _normalize_crop(crop)
        roi = _apply_crop(image, normalized)
        ref['crop'] = normalized
        ref['feature'] = _image_feature(roi)
        data['candidates'] = []
        data['analysis_status'] = 'Pronto para analisar'
        data['message'] = 'Recorte da referência salvo.'
        self._store(data)
        return self._summary(data)

    def reference_image(self, project_id, ref_id):
        data = self._get(project_id)
        ref = next((item for item in data.get('references_private', []) if item['id'] == ref_id), None)
        if not ref or not Path(ref['path']).is_file():
            return '', 404
        return send_file(ref['path'], mimetype='image/jpeg', conditional=True)

    def _job_event(self, project_id):
        with self.lock:
            event = self.cancel_events.get(project_id)
            if event is None:
                event = threading.Event()
                self.cancel_events[project_id] = event
            return event

    def _run_limited(self, project_id, event, kind, worker, args):
        while not event.is_set():
            if self.worker_slot.acquire(timeout=.25):
                break
        else:
            data = self._get(project_id)
            if kind == 'analysis':
                data['analysis_status'] = 'Pausado'
                data['message'] = 'Tarefa cancelada antes de entrar em execução; você pode retomar depois.'
            elif kind == 'refinement':
                data['refinement_status'] = 'Pausado'
                data['refinement_message'] = 'Refinamento cancelado antes de entrar em execução.'
            elif kind == 'export':
                data['export']['status'] = 'Cancelado'
                data['export']['message'] = 'Exportação cancelada antes de entrar em execução.'
                for item in data['export'].get('items', []):
                    if item.get('status') == 'Na fila': item['status'] = 'Cancelado'
            elif kind == 'transfer':
                data['transfer_status'] = 'Cancelado'
                data['transfer_message'] = 'Transferência cancelada antes de entrar em execução.'
            self._store(data)
            return
        try:
            worker(*args)
        except Exception as error:
            data = self._get(project_id)
            message = str(error)[:400] or 'A tarefa local falhou.'
            if kind == 'analysis':
                data['analysis_status'], data['message'] = 'Falhou', message
            elif kind == 'refinement':
                data['refinement_status'], data['refinement_message'] = 'Falhou', message
            elif kind == 'export':
                data['export']['status'], data['export']['message'] = 'Falhou', message
            elif kind == 'transfer':
                data['transfer_status'], data['transfer_message'] = 'Falhou', message
            self._store(data)
        finally:
            self.worker_slot.release()

    def start_analysis(self, project_id, mode, sensitivity, resume=False):
        data = self._get(project_id)
        if not data.get('references_private'):
            raise ValueError('Adicione ao menos uma foto de referência antes de analisar.')
        if mode not in self.MODES or sensitivity not in self.THRESHOLDS:
            raise ValueError('Escolha uma velocidade e sensibilidade válidas.')
        if data['analysis_status'] in ('Analisando', 'Na fila'):
            raise ValueError('Este projeto já está sendo analisado.')
        self._validate_movie_snapshot(data)
        with self.lock:
            thread = self.threads.get(project_id)
            if thread and thread.is_alive():
                raise ValueError('A tarefa local deste projeto ainda está encerrando.')
            event = self._job_event(project_id)
            event.clear()
            data['analysis_mode'], data['sensitivity'] = mode, sensitivity
            data['analysis_status'] = 'Na fila'
            data['message'] = 'Análise local na fila do Cortador; o Studio continua disponível.'
            self._store(data)
            thread = threading.Thread(target=self._run_limited, args=(project_id, event, 'analysis', self._analyze, (project_id, event, resume)), daemon=True, name='wallace-scene-'+project_id[:8])
            self.threads[project_id] = thread
            thread.start()
        return self._summary(data)

    def cancel(self, project_id):
        data = self._get(project_id)
        self._job_event(project_id).set()
        data['message'] = 'Cancelamento solicitado. O último ponto salvo poderá ser retomado.'
        self._store(data)
        return self._summary(data)

    def _analyze(self, project_id, event, resume):
        cv2, _ = _cv2()
        data = self._get(project_id)
        self._validate_movie_snapshot(data)
        data['analysis_status'] = 'Analisando'
        data['message'] = 'Análise local em segundo plano. Você pode continuar usando o Studio.'
        self._store(data)
        cap = cv2.VideoCapture(data['movie_path'])
        if not cap.isOpened():
            data['analysis_status'] = 'Falhou'; data['message'] = 'Não consegui decodificar o vídeo com OpenCV.'; self._store(data); return
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
        if not math.isfinite(fps) or fps <= 0:
            cap.release(); data['analysis_status'] = 'Falhou'; data['message'] = 'O vídeo não informa uma taxa de quadros válida.'; self._store(data); return
        duration = float(data['duration'])
        interval = self.MODES[data['analysis_mode']]
        threshold = self.THRESHOLDS[data['sensitivity']]
        with self.editor.db() as db:
            last = db.execute('SELECT MAX(ts) FROM scene_frames WHERE project_id=?', (project_id,)).fetchone()[0] if resume else None
            if not resume:
                db.execute('DELETE FROM scene_frames WHERE project_id=?', (project_id,))
                data['candidates'], data['scene_cuts'], data['sampled'], data['progress'] = [], [], 0, 0
        start_at = max(0.0, float(last or -interval) + min(interval, .25)) if resume else 0.0
        cap.set(cv2.CAP_PROP_POS_MSEC, start_at * 1000)
        refs = [item['feature'] for item in data.get('references_private', [])]
        negatives = [item['feature'] for item in data.get('negative_features', [])]
        previous_hist = None
        pending = []
        sampled = int(data.get('sampled') or 0)
        scene_cuts = list(data.get('scene_cuts') or [])
        next_sample = start_at
        latest_timestamp = start_at
        adaptive_until = start_at + 2.5 if resume else -1.0
        try:
            while not event.is_set() and next_sample <= duration:
                ok, frame = cap.read()
                if not ok:
                    break
                timestamp = float(cap.get(cv2.CAP_PROP_POS_MSEC) or (next_sample * 1000)) / 1000.0
                if timestamp + .03 < next_sample:
                    continue
                latest_timestamp = timestamp
                frame_feature = _image_feature(frame)
                scores = [_visual_score(frame_feature, ref) for ref in refs]
                score = max(scores, default=0.0)
                if negatives:
                    score = max(0.0, score - .45 * max(_visual_score(frame_feature, ref) for ref in negatives))
                # Densify sampling around promising regions without analyzing every
                # frame of the full movie. The next sample remains resumable.
                if score >= threshold * .8:
                    adaptive_until = max(adaptive_until, timestamp + 2.5)
                hist, _, _ = _decode_feature(frame_feature)
                scene_cut = 0
                if previous_hist is not None:
                    delta = float(cv2.compareHist(previous_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
                    if delta >= .55:
                        scene_cut = 1
                        scene_cuts.append(round(timestamp, 3))
                previous_hist = hist
                pending.append((project_id, round(timestamp, 3), float(score), scene_cut,
                                json.dumps(frame_feature, separators=(',', ':'))))
                sampled += 1
                if len(pending) >= 8:
                    with self.editor.db() as db:
                        db.executemany('INSERT OR REPLACE INTO scene_frames(project_id,ts,score,scene_cut,features) VALUES(?,?,?,?,?)', pending)
                    pending.clear()
                    data['sampled'] = sampled
                    data['progress'] = min(99, round(timestamp / duration * 100))
                    data['scene_cuts'] = scene_cuts[-5000:]
                    data['message'] = f'{sampled:,} quadros amostrados · {timestamp/60:.1f} de {duration/60:.1f} min · somente análise local'.replace(',', '.')
                    self._store(data)
                next_sample = timestamp + (min(interval, .25) if timestamp < adaptive_until else interval)
                while cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0 < next_sample - .02:
                    if event.is_set(): break
                    if not cap.grab(): break
            if pending:
                with self.editor.db() as db:
                    db.executemany('INSERT OR REPLACE INTO scene_frames(project_id,ts,score,scene_cut,features) VALUES(?,?,?,?,?)', pending)
            if event.is_set():
                data['sampled'] = sampled
                data['progress'] = min(99, round(latest_timestamp / duration * 100))
                data['scene_cuts'] = sorted(set(scene_cuts))[-5000:]
                data['analysis_status'] = 'Pausado'
                data['message'] = 'Análise pausada com o ponto de retomada salvo.'
            else:
                data['sampled'] = sampled
                data['progress'] = 100
                data['scene_cuts'] = sorted(set(scene_cuts))[-5000:]
                data['candidates'] = self._build_candidates(project_id, data, threshold)
                data['analysis_status'] = 'Concluído'
                data['message'] = (f'Análise local concluída: {len(data["candidates"])} trecho(s) candidato(s). '
                                   'O índice visual ordena semelhanças; ele não confirma identidade nem representa precisão.')
            self._store(data)
        except Exception as error:
            data['analysis_status'] = 'Pausado' if event.is_set() else 'Falhou'
            data['message'] = ('Análise pausada; retome para continuar.' if event.is_set() else str(error)[:400])
            self._store(data)
        finally:
            cap.release()

    def _build_candidates(self, project_id, data, threshold):
        with self.editor.db() as db:
            rows = db.execute('SELECT ts,score,scene_cut,features FROM scene_frames WHERE project_id=? ORDER BY ts', (project_id,)).fetchall()
        hits = [row for row in rows if float(row[1]) >= threshold]
        groups = []
        for row in hits:
            if groups and row[0] - groups[-1][-1][0] <= max(4.0, self.MODES[data['analysis_mode']] * 3.1):
                groups[-1].append(row)
            else:
                groups.append([row])
        cuts = data.get('scene_cuts') or []
        candidates = []
        cv2, _ = _cv2()
        cap = cv2.VideoCapture(data['movie_path'])
        folder = self.root / project_id
        for group in groups[:500]:
            best = max(group, key=lambda row: row[1])
            start, end = max(0.0, group[0][0] - 2.0), min(data['duration'], group[-1][0] + 3.0)
            # Snap a boundary toward a nearby detected cut without expanding too far.
            before = [cut for cut in cuts if start - 2 <= cut <= start + 2]
            after = [cut for cut in cuts if end - 2 <= cut <= end + 2]
            if before: start = max(0.0, min(before, key=lambda item: abs(item - start)))
            if after: end = min(data['duration'], min(after, key=lambda item: abs(item - end)))
            if end - start < 1.0: start, end = max(0, best[0] - 2), min(data['duration'], best[0] + 3)
            candidate_id = hashlib.sha256(f'{project_id}:{start:.3f}:{end:.3f}:{best[0]:.3f}'.encode()).hexdigest()[:20]
            thumb_name = 'candidate_' + candidate_id + '.jpg'
            cap.set(cv2.CAP_PROP_POS_MSEC, best[0] * 1000)
            ok, frame = cap.read()
            if ok:
                cv2.imwrite(str(folder / thumb_name), frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
            candidates.append(dict(id=candidate_id, start=round(start, 3), end=round(end, 3), duration=round(end-start, 3),
                                   score=round(float(best[1]), 4), sample_time=round(best[0], 3), thumbnail=thumb_name,
                                   status='pending', source='automatico', reviewed=False))
        cap.release()
        return sorted(candidates, key=lambda item: (-item['score'], item['start']))

    def candidate_thumbnail(self, project_id, candidate_id):
        data = self._get(project_id)
        item = next((row for row in data.get('candidates', []) if row['id'] == candidate_id), None)
        if not item:
            return '', 404
        path = self.root / project_id / item.get('thumbnail', '')
        if not path.is_file():
            return '', 404
        return send_file(path, mimetype='image/jpeg', conditional=True)

    def update_candidate(self, project_id, candidate_id, patch):
        data = self._get(project_id)
        if data.get('refinement_status') in ('Na fila', 'Recalculando'):
            raise ValueError('Aguarde o refinamento visual atual terminar.')
        if data.get('analysis_status') in ('Na fila', 'Analisando'):
            raise ValueError('Aguarde a análise local terminar antes de revisar os trechos.')
        item = next((row for row in data.get('candidates', []) if row['id'] == candidate_id), None)
        if not item:
            raise ValueError('Trecho não encontrado.')
        if 'status' in patch and data.get('analysis_status') in ('Na fila', 'Analisando'):
            raise ValueError('Aguarde a análise terminar antes de usar exemplos para refinar a busca.')
        refinement_feature = None
        if 'status' in patch:
            if patch['status'] not in ('pending', 'confirmed', 'rejected'):
                raise ValueError('Estado de revisão inválido.')
            item['status'] = patch['status']; item['reviewed'] = True
            if patch['status'] == 'confirmed':
                with self.editor.db() as db:
                    row = db.execute('SELECT features FROM scene_frames WHERE project_id=? ORDER BY ABS(ts-?) LIMIT 1', (project_id, item['sample_time'])).fetchone()
                if row:
                    refinement_feature = ('positive_features', json.loads(row[0]))
            elif patch['status'] == 'rejected':
                with self.editor.db() as db:
                    row = db.execute('SELECT features FROM scene_frames WHERE project_id=? ORDER BY ABS(ts-?) LIMIT 1', (project_id, item['sample_time'])).fetchone()
                if row:
                    refinement_feature = ('negative_features', json.loads(row[0]))
        if 'start' in patch or 'end' in patch:
            start = float(patch.get('start', item['start'])); end = float(patch.get('end', item['end']))
            if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end > data['duration'] or end - start < .5:
                raise ValueError('Ajuste um intervalo válido dentro da duração do filme.')
            item.update(start=round(start, 3), end=round(end, 3), duration=round(end-start, 3), source='manual')
        if refinement_feature:
            key, feature = refinement_feature
            data.setdefault(key, []).append(feature)
            data[key] = data[key][-20:]
            data['refinement_status'] = 'Na fila'
            data['refinement_progress'] = 0
            data['refinement_message'] = 'Recalculando candidatos com este exemplo local.'
            self._store(data)
            self._start_rerank(project_id)
            return self._summary(data)
        self._store(data)
        return self._summary(data)

    def _start_rerank(self, project_id):
        with self.lock:
            current = self.threads.get(project_id)
            if current and current.is_alive():
                raise ValueError('Aguarde a tarefa local deste projeto terminar e tente novamente.')
            event = self._job_event(project_id)
            event.clear()
            thread = threading.Thread(target=self._run_limited, args=(project_id, event, 'refinement', self._rerank_worker, (project_id, event)), daemon=True,
                                      name='wallace-scene-refine-'+project_id[:8])
            self.threads[project_id] = thread
            thread.start()

    def start_refinement(self, project_id):
        with self.lock:
            current = self.threads.get(project_id)
            if current and current.is_alive():
                raise ValueError('Aguarde a tarefa local deste projeto terminar antes de recalcular.')
            data = self._get(project_id)
            if data.get('analysis_status') != 'Concluído':
                raise ValueError('Conclua a análise do filme antes de recalcular os exemplos.')
            if not data.get('positive_features') and not data.get('negative_features'):
                raise ValueError('Marque ao menos um trecho como personagem ou descarte um falso resultado primeiro.')
            data['refinement_status'] = 'Na fila'
            data['refinement_progress'] = 0
            data['refinement_message'] = 'Recalculando os quadros salvos com seus exemplos locais.'
            self._store(data)
            self._start_rerank(project_id)
        return self._summary(data)

    def _rerank_worker(self, project_id, event):
        data = self._get(project_id)
        positive = [item['feature'] for item in data.get('references_private', [])] + data.get('positive_features', [])
        negative = data.get('negative_features', [])
        with self.editor.db() as db:
            rows = db.execute('SELECT ts,features FROM scene_frames WHERE project_id=? ORDER BY ts', (project_id,)).fetchall()
        total = max(1, len(rows))
        try:
            for start in range(0, len(rows), 32):
                if event.is_set():
                    break
                updates = []
                for ts, raw in rows[start:start+32]:
                    feat = json.loads(raw)
                    score = max((_visual_score(feat, ref) for ref in positive), default=0.0)
                    if negative:
                        score = max(0.0, score - .45 * max(_visual_score(feat, ref) for ref in negative))
                    updates.append((score, project_id, ts))
                with self.editor.db() as db:
                    db.executemany('UPDATE scene_frames SET score=? WHERE project_id=? AND ts=?', updates)
                data = self._get(project_id)
                data['refinement_status'] = 'Recalculando'
                data['refinement_progress'] = min(99, round(min(len(rows), start+len(updates)) / total * 100))
                data['refinement_message'] = f'{min(len(rows), start+len(updates))} de {len(rows)} quadros recalculados com os exemplos.'
                self._store(data)
            data = self._get(project_id)
            if event.is_set():
                data['refinement_status'] = 'Pausado'
                data['refinement_message'] = 'Refinamento pausado. Use Recalcular exemplos para retomar.'
            else:
                threshold = self.THRESHOLDS.get(data['sensitivity'], .42)
                old = list(data.get('candidates', []))
                new = self._build_candidates(project_id, data, threshold)
                for item in new:
                    overlap = [prior for prior in old if max(item['start'], prior['start']) < min(item['end'], prior['end'])]
                    if overlap:
                        prior = max(overlap, key=lambda row: min(item['end'], row['end'])-max(item['start'], row['start']))
                        item['status'], item['reviewed'] = prior.get('status', 'pending'), prior.get('reviewed', False)
                manual = [item for item in old if item.get('source') == 'manual']
                reviewed = [item for item in old if item.get('reviewed') and item['id'] not in {row['id'] for row in new} and item.get('source') != 'manual']
                data['candidates'] = new + manual + reviewed
                data['refinement_status'] = 'Concluído'
                data['refinement_progress'] = 100
                data['refinement_message'] = 'Os quadros foram reordenados com os exemplos locais. Revise os candidatos atualizados.'
            self._store(data)
        except Exception as error:
            data = self._get(project_id)
            data['refinement_status'] = 'Pausado' if event.is_set() else 'Falhou'
            data['refinement_message'] = 'Refinamento pausado.' if event.is_set() else str(error)[:300]
            self._store(data)

    def add_manual(self, project_id, start, end):
        data = self._get(project_id)
        if data.get('analysis_status') in ('Na fila', 'Analisando') or data.get('refinement_status') in ('Na fila', 'Recalculando'):
            raise ValueError('Aguarde a tarefa local atual terminar antes de adicionar um corte manual.')
        start, end = float(start), float(end)
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end > data['duration'] or end - start < .5:
            raise ValueError('Marque início e fim válidos na timeline.')
        candidate_id = hashlib.sha256(f'{project_id}:manual:{start:.3f}:{end:.3f}'.encode()).hexdigest()[:20]
        candidate = dict(id=candidate_id, start=round(start, 3), end=round(end, 3), duration=round(end-start, 3),
                         score=None, sample_time=round((start+end)/2, 3), thumbnail='', status='confirmed', source='manual', reviewed=True)
        data['candidates'] = [item for item in data.get('candidates', []) if item['id'] != candidate_id] + [candidate]
        self._store(data)
        return self._summary(data)

    def split_candidates(self, project_id, candidate_ids, maximum, preserve_scenes):
        data = self._get(project_id)
        if data.get('analysis_status') in ('Na fila', 'Analisando') or data.get('refinement_status') in ('Na fila', 'Recalculando'):
            raise ValueError('Aguarde a análise ou o refinamento atual terminar antes de dividir os cortes.')
        try: maximum = float(maximum)
        except (TypeError, ValueError): raise ValueError('Duração inválida.')
        if not math.isfinite(maximum) or not 5 <= maximum <= 600:
            raise ValueError('Use duração máxima entre 5 e 600 segundos.')
        if not isinstance(candidate_ids, list) or not 1 <= len(candidate_ids) <= 200:
            raise ValueError('Selecione de 1 a 200 trechos para dividir.')
        cuts = data.get('scene_cuts') or []
        by_id = {item['id']: item for item in data.get('candidates', [])}
        additions = []
        for candidate_id in candidate_ids:
            item = by_id.get(candidate_id)
            if not item or item.get('status') == 'rejected': continue
            duration = item['end'] - item['start']
            if duration <= maximum:
                continue
            points = [cut - item['start'] for cut in cuts if item['start'] < cut < item['end']]
            if preserve_scenes:
                boundaries = [0.0] + sorted(points) + [duration]
                normalized, cursor = [], 0
                while cursor < len(boundaries)-1:
                    end_index = cursor + 1
                    while end_index + 1 < len(boundaries) and boundaries[end_index+1] - boundaries[cursor] <= maximum:
                        end_index += 1
                    end = boundaries[end_index]
                    # A single shot longer than the chosen target stays intact.
                    normalized.append(dict(start=boundaries[cursor], end=end, duration=end-boundaries[cursor], reason='Planos agrupados'))
                    cursor = end_index
            else:
                count = max(1, math.ceil(duration / maximum))
                normalized, cursor = [], 0.0
                floor = min(1.0, maximum / 4)
                for index in range(count):
                    remaining = count - index - 1
                    if not remaining:
                        end = duration
                        reason = 'Final do trecho'
                    else:
                        low = max(cursor + floor, duration - remaining * maximum)
                        high = min(cursor + maximum, duration - remaining * floor)
                        target = cursor + (duration - cursor) / (remaining + 1)
                        choices = [cut for cut in points if low <= cut <= high]
                        end = min(choices, key=lambda cut: abs(cut - target)) if choices else target
                        reason = 'Mudança de cena' if choices else 'Limite de duração'
                    end = round(min(duration, max(cursor + .1, end)), 3)
                    normalized.append(dict(start=cursor, end=end, duration=end-cursor, reason=reason))
                    cursor = end
            for index, part in enumerate(normalized, 1):
                start = round(item['start'] + part['start'], 3); end = round(item['start'] + part['end'], 3)
                additions.append(dict(id=hashlib.sha256(f'{item["id"]}:cut:{start:.3f}:{end:.3f}'.encode()).hexdigest()[:20],
                    parent_id=item['id'], start=start, end=end, duration=round(end-start, 3), score=item.get('score'),
                    sample_time=round((start+end)/2, 3), thumbnail=item.get('thumbnail',''), status='pending', source='derivado', reviewed=False,
                    label=f'Corte {index} · até {maximum:g}s'))
        known = {candidate['id'] for candidate in data.get('candidates', [])}
        fresh = [item for item in additions if item['id'] not in known]
        data['candidates'].extend(fresh)
        self._store(data)
        return dict(project=self._summary(data), created=len(fresh), ids=[item['id'] for item in fresh])

    def start_export(self, project_id, candidate_ids, folder):
        data = self._get(project_id)
        self._validate_movie_snapshot(data)
        if not isinstance(candidate_ids, list) or not 1 <= len(candidate_ids) <= 200:
            raise ValueError('Selecione de 1 a 200 trechos para exportar.')
        target = Path(str(folder or '')).expanduser().resolve()
        target.mkdir(parents=True, exist_ok=True)
        by_id = {item['id']: item for item in data.get('candidates', [])}
        items = [by_id[item] for item in dict.fromkeys(candidate_ids) if item in by_id and by_id[item].get('status') != 'rejected']
        if not items: raise ValueError('Nenhum trecho selecionado está disponível para exportação.')
        with self.lock:
            thread = self.threads.get(project_id)
            if thread and thread.is_alive(): raise ValueError('Aguarde a tarefa atual deste projeto terminar.')
            event = self._job_event(project_id); event.clear()
            data['export'] = dict(status='Na fila', progress=0, items=[dict(id=item['id'], name=item.get('label') or f'Cena {index+1:03d}', status='Na fila', progress=0) for index, item in enumerate(items)], message='Exportação local; nenhum arquivo existente será sobrescrito.')
            data['export_folder'] = str(target)
            self._store(data)
            thread = threading.Thread(target=self._run_limited, args=(project_id, event, 'export', self._export, (project_id, items, target, event)), daemon=True, name='wallace-scene-export-'+project_id[:8])
            self.threads[project_id] = thread; thread.start()
        return self._summary(data)

    def _export(self, project_id, items, target, event):
        data = self._get(project_id); export = data['export']; export['status'] = 'Exportando'; self._store(data)
        ffmpeg = shutil.which('ffmpeg')
        if not ffmpeg:
            export['status'] = 'Falhou'; export['message'] = 'FFmpeg não está disponível neste computador.'; self._store(data); return
        completed = []
        for index, item in enumerate(items):
            if event.is_set(): break
            self._validate_movie_snapshot(data)
            entry = next(row for row in export['items'] if row['id'] == item['id'])
            stem = f"Cena_{index+1:03d}"
            serial = 0
            while True:
                suffix = '' if serial == 0 else f'_{serial}'
                final = target / f'{stem}{suffix}.mp4'
                try:
                    reservation = os.open(str(final), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    os.close(reservation)
                    break
                except FileExistsError:
                    serial += 1
            reserved = True
            temp = final.with_name('.' + final.stem + '_' + uuid.uuid4().hex[:8] + '.part.mp4')
            command = [ffmpeg, '-hide_banner', '-nostdin', '-loglevel', 'error', '-y', '-ss', f"{item['start']:.3f}",
                       '-i', data['movie_path'], '-t', f"{item['duration']:.3f}", '-map', '0:v:0', '-map', '0:a:0?',
                       '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p',
                       '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', '-progress', 'pipe:1', '-nostats', str(temp)]
            entry['status'] = 'Exportando'; export['status'] = 'Exportando'
            process = None
            reader = None
            stderr_file = None
            try:
                stderr_file = tempfile.TemporaryFile(mode='w+b')
                process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr_file, text=True, encoding='utf-8', errors='replace',
                                           bufsize=1, creationflags=FLAGS)
                lines = queue.Queue()
                def collect_progress():
                    try:
                        for line in process.stdout:
                            lines.put(line)
                    finally:
                        lines.put(None)
                reader = threading.Thread(target=collect_progress, daemon=True, name='wallace-scene-ffmpeg-progress')
                reader.start()
                deadline = time.monotonic() + max(120, float(item['duration']) * 20)
                timed_out = False
                while process.poll() is None:
                    if event.is_set():
                        process.terminate()
                        try: process.wait(timeout=4)
                        except subprocess.TimeoutExpired: process.kill(); process.wait()
                        break
                    if time.monotonic() > deadline:
                        timed_out = True
                        process.kill()
                        process.wait()
                        break
                    try:
                        line = lines.get(timeout=.2)
                    except queue.Empty:
                        continue
                    if line is None:
                        continue
                    if line.startswith('out_time_us='):
                        try: elapsed = max(0, int(line.partition('=')[2] or 0) / 1_000_000)
                        except ValueError: continue
                        entry['progress'] = min(99, round(elapsed / max(.1, item['duration']) * 100))
                        export['progress'] = round((index + entry['progress']/100) / len(items) * 100)
                        data['export'] = export; self._store(data)
                if event.is_set():
                    reader.join(timeout=2)
                    if process.stdout: process.stdout.close()
                    temp.unlink(missing_ok=True); final.unlink(missing_ok=True); reserved = False
                    stderr_file.close()
                    entry['status'] = 'Cancelado'; break
                code = process.wait()
                reader.join(timeout=2)
                if process.stdout: process.stdout.close()
                stderr_file.seek(0)
                error = stderr_file.read().decode('utf-8', errors='replace')
                stderr_file.close()
                if timed_out:
                    raise ValueError('Tempo máximo de exportação excedido.')
                if code or not temp.is_file() or temp.stat().st_size < 1024:
                    raise ValueError(error.strip()[:300] or 'FFmpeg não criou um MP4 válido.')
                # Confirm the resulting container before making it visible as completed.
                from wallace_editor import probe
                probe(temp)
                os.replace(temp, final)
                reserved = False
                entry.update(status='Concluído', progress=100, path=str(final)); completed.append(str(final))
            except Exception as error:
                if process is not None and process.poll() is None:
                    process.kill(); process.wait()
                if reader is not None: reader.join(timeout=2)
                if process is not None and process.stdout:
                    process.stdout.close()
                if stderr_file is not None and not stderr_file.closed:
                    stderr_file.close()
                temp.unlink(missing_ok=True); entry.update(status='Falhou', error=str(error)[:300])
                if reserved:
                    try:
                        if final.is_file() and final.stat().st_size == 0: final.unlink()
                    except OSError:
                        pass
            export['progress'] = round((index + 1) / len(items) * 100)
            data['export'] = export; self._store(data)
        if event.is_set():
            export['status'] = 'Cancelado'; export['message'] = f'{len(completed)} arquivo(s) concluído(s) preservado(s).'
        elif any(row['status'] == 'Falhou' for row in export['items']):
            export['status'] = 'Concluído com falhas'; export['message'] = 'Cada erro está identificado no item correspondente; os MP4s concluídos foram preservados.'
        else:
            export['status'] = 'Concluído'; export['progress'] = 100; export['message'] = f'{len(completed)} MP4(s) exportado(s) com o áudio original.'
        data['export'] = export; self._store(data)

    def start_editor_transfer(self, project_id, candidate_ids):
        data = self._get(project_id)
        self._validate_movie_snapshot(data)
        if not isinstance(candidate_ids, list) or not 1 <= len(candidate_ids) <= 200: raise ValueError('Selecione de 1 a 200 trechos para o Editor.')
        by_id = {item['id']: item for item in data.get('candidates', [])}
        items = [by_id[item] for item in dict.fromkeys(candidate_ids) if item in by_id and by_id[item].get('status') != 'rejected']
        if not items: raise ValueError('Nenhum trecho válido foi selecionado.')
        with self.lock:
            thread = self.threads.get(project_id)
            if thread and thread.is_alive(): raise ValueError('Aguarde a tarefa atual deste projeto terminar.')
            event = self._job_event(project_id); event.clear()
            data.pop('transfer', None)
            data['transfer_status'] = 'Preparando clipes para o Editor'
            self._store(data)
            thread = threading.Thread(target=self._run_limited, args=(project_id, event, 'transfer', self._transfer_to_editor, (project_id, items, event)), daemon=True,
                                      name='wallace-scene-editor-'+project_id[:8])
            self.threads[project_id] = thread; thread.start()
        return self._summary(data)

    def _transfer_to_editor(self, project_id, items, event):
        data = self._get(project_id)
        try:
            path = self._validate_movie_snapshot(data).resolve()
            source = next((row for row in self.editor.sources.values() if Path(row['path']).resolve() == path), None)
            if source is None:
                self.editor.add([str(path)], event, quick=True)
                source = next(row for row in self.editor.sources.values() if Path(row['path']).resolve() == path)
            ranges = [dict(start=item['start'], end=item['end']) for item in items]
            ids = self.editor.create_clip_sources(source, ranges, origin_label='Cortador Inteligente')
            transfer = dict(token='scene-'+uuid.uuid4().hex, ids=ids)
            with self.studio.lock:
                self.studio.editor_transfer = transfer
            data['transfer_status'] = 'Enviado ao Editor'
            data['transfer_message'] = f'{len(ids)} trecho(s) carregado(s) no Editor. Escolha o perfil e siga para Preparar Lote; nada foi publicado ou agendado.'
            data['transfer'] = transfer
        except Exception as error:
            data['transfer_status'] = 'Falhou'
            data['transfer_message'] = str(error)[:400]
        self._store(data)

    def movie_file(self, project_id):
        data = self._get(project_id)
        path = Path(data['movie_path'])
        try:
            stat = path.stat()
            valid = stat.st_size == data['movie_size'] and stat.st_mtime_ns == data['movie_modified']
        except OSError:
            valid = False
        if not valid: return jsonify(error='O filme original não está mais disponível ou foi alterado.'), 404
        return send_file(path, mimetype='video/mp4' if path.suffix.casefold() == '.mp4' else None, conditional=True)


def register_scene_cutter(app, studio):
    service = SceneCutter(app, app.editor, studio)
    app.scene_cutter = service

    @app.get('/api/scene-cutter/projects')
    def scene_cutter_projects():
        return jsonify(projects=service.list_projects())

    @app.post('/api/scene-cutter/projects')
    def scene_cutter_create():
        data = request.get_json(silent=True) or {}
        return jsonify(project=service.create(data.get('movie_path')))

    @app.post('/api/scene-cutter/import-download')
    def scene_cutter_import_download():
        data = request.get_json(silent=True) or {}
        return jsonify(project=service.import_extension_download(data.get('path')))

    @app.get('/api/scene-cutter/<project_id>')
    def scene_cutter_state(project_id):
        return jsonify(project=service._summary(service._get(project_id)))

    @app.get('/api/scene-cutter/<project_id>/movie')
    def scene_cutter_movie(project_id):
        return service.movie_file(project_id)

    @app.get('/api/scene-cutter/<project_id>/reference/<ref_id>')
    def scene_cutter_reference(project_id, ref_id):
        return service.reference_image(project_id, ref_id)

    @app.get('/api/scene-cutter/<project_id>/candidate/<candidate_id>/thumb')
    def scene_cutter_thumbnail(project_id, candidate_id):
        return service.candidate_thumbnail(project_id, candidate_id)

    @app.post('/api/scene-cutter/<project_id>/references')
    def scene_cutter_add_reference(project_id):
        data = request.get_json(silent=True) or {}
        return jsonify(project=service.add_reference(project_id, data.get('path')))

    @app.post('/api/scene-cutter/<project_id>/references/<ref_id>/crop')
    def scene_cutter_crop_reference(project_id, ref_id):
        data = request.get_json(silent=True) or {}
        return jsonify(project=service.set_reference_crop(project_id, ref_id, data.get('crop')))

    @app.post('/api/scene-cutter/<project_id>/analyze')
    def scene_cutter_analyze(project_id):
        data = request.get_json(silent=True) or {}
        return jsonify(project=service.start_analysis(project_id, data.get('mode', 'Equilibrado'), data.get('sensitivity', 'Equilibrado')))

    @app.post('/api/scene-cutter/<project_id>/resume')
    def scene_cutter_resume(project_id):
        data = request.get_json(silent=True) or {}
        project = service._get(project_id)
        return jsonify(project=service.start_analysis(project_id, data.get('mode', project.get('analysis_mode', 'Equilibrado')),
                                                       data.get('sensitivity', project.get('sensitivity', 'Equilibrado')), True))

    @app.post('/api/scene-cutter/<project_id>/cancel')
    def scene_cutter_cancel(project_id):
        return jsonify(project=service.cancel(project_id))

    @app.post('/api/scene-cutter/<project_id>/candidate/<candidate_id>')
    def scene_cutter_candidate(project_id, candidate_id):
        data = request.get_json(silent=True) or {}
        return jsonify(project=service.update_candidate(project_id, candidate_id, data))

    @app.post('/api/scene-cutter/<project_id>/refine')
    def scene_cutter_refine(project_id):
        return jsonify(project=service.start_refinement(project_id))

    @app.post('/api/scene-cutter/<project_id>/manual')
    def scene_cutter_manual(project_id):
        data = request.get_json(silent=True) or {}
        return jsonify(project=service.add_manual(project_id, data.get('start'), data.get('end')))

    @app.post('/api/scene-cutter/<project_id>/split')
    def scene_cutter_split(project_id):
        data = request.get_json(silent=True) or {}
        return jsonify(service.split_candidates(project_id, data.get('ids'), data.get('maximum'), bool(data.get('preserve_scenes'))))

    @app.post('/api/scene-cutter/<project_id>/export')
    def scene_cutter_export(project_id):
        data = request.get_json(silent=True) or {}
        return jsonify(project=service.start_export(project_id, data.get('ids'), data.get('folder')))

    @app.post('/api/scene-cutter/<project_id>/send-editor')
    def scene_cutter_send_editor(project_id):
        data = request.get_json(silent=True) or {}
        return jsonify(project=service.start_editor_transfer(project_id, data.get('ids')))

    return service
