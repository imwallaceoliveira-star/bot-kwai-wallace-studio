from __future__ import annotations
import base64
import ctypes
import hashlib
import hmac
import json
import os
import re
import re
import secrets
import shutil
import threading
import time
import urllib.request
from datetime import date
from flask import jsonify, request
from ctypes import wintypes

URL_RE = re.compile(r'^https://script\.google\.com/macros/s/[A-Za-z0-9_-]+/exec$')

def protect_local_secret(value: str) -> str:
    if os.name != 'nt':
        raise ValueError('A chave Google só pode ser salva aqui com proteção do Windows.')
    class Blob(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    raw = value.encode('utf-8'); buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))); result = Blob()
    protect = ctypes.windll.crypt32.CryptProtectData
    protect.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.POINTER(Blob), wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(Blob)]
    protect.restype = wintypes.BOOL
    if not protect(ctypes.byref(source), 'Wallace Studio Google sync', None, None, None, 1, ctypes.byref(result)):
        raise OSError('O Windows não conseguiu proteger a chave da sincronização.')
    try: return base64.b64encode(ctypes.string_at(result.data, result.size)).decode('ascii')
    finally:
        free = ctypes.windll.kernel32.LocalFree; free.argtypes = [ctypes.c_void_p]; free.restype = ctypes.c_void_p
        free(ctypes.cast(result.data, ctypes.c_void_p))

def unprotect_local_secret(value: str) -> str:
    if os.name != 'nt': return ''
    class Blob(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    raw = base64.b64decode(value); buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))); result = Blob()
    unprotect = ctypes.windll.crypt32.CryptUnprotectData
    unprotect.argtypes = [ctypes.POINTER(Blob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(Blob), wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(Blob)]
    unprotect.restype = wintypes.BOOL
    if not unprotect(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        return ''
    try: return ctypes.string_at(result.data, result.size).decode('utf-8')
    finally:
        free = ctypes.windll.kernel32.LocalFree; free.argtypes = [ctypes.c_void_p]; free.restype = ctypes.c_void_p
        free(ctypes.cast(result.data, ctypes.c_void_p))

class GoogleSync:
    def __init__(self, app, studio):
        self.app, self.studio = app, studio
        self.last_sync = 0
        self.last_error = ''
        self.lock = threading.Lock()
        self.running = False
        self.thread = threading.Thread(target=self._loop, daemon=True, name='wallace-google-sync')
        self.thread.start()

    def config(self):
        value = self.studio.settings.get('google_sync') or {}
        if not isinstance(value, dict): return {}
        return {'url':value.get('url',''), 'secret':unprotect_local_secret(value.get('secret_dpapi',''))}

    def public_state(self):
        config = self.config()
        return dict(configured=bool(config.get('url') and config.get('secret')),
                    url=config.get('url', ''), last_sync=self.last_sync,
                    last_error=self.last_error, running=self.running)

    def snapshot(self):
        profiles = self.app.editor.profiles()
        ads = self.app.ads.state(self.app.editor) if hasattr(self.app, 'ads') else {'metrics': {}}
        metrics = ads.get('metrics') or {}
        cal = self.app.mlabs.calendar_state() if hasattr(self.app, 'mlabs') else {}
        mlabs_state = self.app.mlabs.state() if hasattr(self.app, 'mlabs') else {}
        links = mlabs_state.get('links') or {}
        today = date.today().isoformat()
        external = cal.get('external_schedule') or []
        scheduled_by_handle = {}
        upcoming_by_handle = {}
        for item in external:
            if item.get('day', '') >= today:
                handle = str(item.get('handle', '')).lower()
                scheduled_by_handle[handle] = scheduled_by_handle.get(handle, 0) + int(item.get('count') or 0)
                upcoming_by_handle.setdefault(handle, []).append({
                    'day': str(item.get('day') or ''),
                    'count': int(item.get('count') or 0),
                    'times': item.get('times') if isinstance(item.get('times'), list) else [],
                })
        safe_profiles = []
        for profile in profiles:
            profile_id = profile.get('id', '')
            handle = str(profile.get('handle') or '')
            metric = metrics.get(profile_id) or {}
            sync = (cal.get('schedule_sync') or {}).get(handle.lower()) or (cal.get('schedule_sync') or {}).get(handle)
            safe_profiles.append({
                'id': profile_id, 'name': profile.get('name', ''), 'handle': handle,
                'archived': bool(profile.get('archived')), 'created_at': profile.get('created_at', ''),
                'instagram': 'https://www.instagram.com/' + handle.lstrip('@') + '/',
                'mlabs_connected': profile_id in links,
                'calendar_status': (sync or {}).get('status', 'sem sincronização'),
                'calendar_checked_at': (sync or {}).get('synced_at', ''),
                'scheduled_reels': scheduled_by_handle.get(handle.lower(), 0),
                'upcoming': sorted(upcoming_by_handle.get(handle.lower(), []), key=lambda row: row['day'])[:5],
                'followers': metric.get('followers'), 'posts': metric.get('posts'),
            })
        studio_state = self.studio.state()
        render_queue = self.app.editor.queue_state()
        render_items = render_queue if isinstance(render_queue, list) else render_queue.get('items', []) if isinstance(render_queue, dict) else []
        vault = self.app.profile_security.all()
        download_jobs = []
        for job in studio_state.get('jobs', [])[:8]:
            job_status = str(job.get('state') or '')[:80]
            message = str(job.get('info') or '')[:180] if job_status in ('Falhou', 'Erro') else ''
            message = re.sub(r'(?i)\b[A-Z]:\\[^\s]+', '[caminho local omitido]', message)
            download_jobs.append({
                'title': str(job.get('title') or '')[:100],
                'status': job_status,
                'message': message,
                'progress': {'done': int(job.get('done') or 0), 'total': int(job.get('total') or 0)},
            })
        download_queue = [{
            'profiles': [str(label)[:80] for label in (item.get('profiles') or [])[:5]],
            'count': int(item.get('count') or 0),
        } for item in (studio_state.get('download_queue') or [])[:8]]
        render_queue = [{
            'handle': str(item.get('handle') or '')[:100], 'status': str(item.get('status') or '')[:80],
            'count': int(item.get('count') or 0),
            'failed': sum(1 for result in (item.get('results') or []) if str(result.get('status') or '').lower() in ('falhou', 'failed', 'erro')),
        } for item in render_items[:8]]
        mlabs_batches = []
        account_labels = {}
        for profile_id, account in links.items():
            profile = next((p for p in profiles if p.get('id') == profile_id), None)
            if profile:
                account_labels[str(account)] = str(profile.get('handle') or profile.get('name') or account)
        for batch in (mlabs_state.get('batches') or [])[:8]:
            items = batch.get('items') or []
            account = str(batch.get('account') or '')
            mlabs_batches.append({
                'handle': str(batch.get('handle') or account_labels.get(account, account))[:100],
                'status': str(batch.get('status') or '')[:100],
                'total': len(items),
                'done': sum(1 for item in items if any(mark in str(item.get('status') or '').lower() for mark in ('agendado na mlabs', 'enviado para publicação na mlabs', 'conferido por você'))),
                'failed': sum(1 for item in items if str(item.get('status') or '').lower().startswith(('falhou', 'erro', 'failed'))),
            })
        automation_jobs = [{
            'handle': str(item.get('handle') or '')[:100], 'status': str(item.get('status') or '')[:80],
            'message': str(item.get('message') or '')[:180],
        } for item in (mlabs_state.get('automation_jobs') or [])[:8]]
        alerts = []
        if studio_state.get('error'):
            alerts.append({'level': 'error', 'text': str(studio_state['error'])[:180]})
        for job in studio_state.get('jobs', []):
            message = str(job.get('error') or job.get('message') or '')
            job_status = str(job.get('state') or job.get('status') or '')
            message = message or str(job.get('info') or '')
            if job_status in ('Falhou', 'Erro') or message.lower().startswith(('falha', 'erro')):
                message = re.sub(r'(?i)\b[A-Z]:\\[^\s]+', '[caminho local omitido]', message)
                alerts.append({'level': 'error', 'text': (message or job_status)[:180]})
        for batch in mlabs_batches:
            if batch['failed']:
                alerts.append({'level': 'warning', 'text': f"{batch['handle'] or 'Lote mLabs'}: {batch['failed']} de {batch['total']} itens com falha."})
        for job in automation_jobs:
            if str(job['status']).lower().startswith(('falhou', 'pausado')):
                alerts.append({'level': 'warning', 'text': f"{job['handle'] or 'Fluxo automático'}: {job['message'] or job['status']}"[:180]})
        try:
            disk = shutil.disk_usage(self.studio.root)
            storage = {'total_bytes': disk.total, 'free_bytes': disk.free,
                       'used_percent': round((disk.used / disk.total) * 100, 1) if disk.total else 0}
        except OSError:
            storage = {}
        return {
            'version': 1, 'generated_at': int(time.time()),
            'studio': {'busy': bool(studio_state.get('busy')), 'operation': studio_state.get('operation', ''),
                       'downloads_active': sum(1 for job in studio_state.get('jobs', []) if job.get('state') == 'Baixando'),
                       'downloads_queued': len(studio_state.get('download_queue') or []),
                       'renders_active': sum(1 for job in render_items if job.get('status') == 'Renderizando'),
                       'renders_queued': sum(1 for job in render_items if job.get('status') == 'Na fila'),
                       'mlabs_active': int(cal.get('running_count') or 0),
                       'operation': str(studio_state.get('operation') or studio_state.get('status') or '')[:180],
                       'download_jobs': download_jobs, 'download_queue': download_queue,
                       'render_queue': render_queue, 'mlabs_batches': mlabs_batches,
                       'automation_jobs': automation_jobs,
                       'alerts': alerts[:12], 'storage': storage},
            'profiles': safe_profiles, 'vault': vault,
        }

    def sync(self):
        config = self.config()
        url, secret = config.get('url', ''), config.get('secret', '')
        if not URL_RE.fullmatch(url) or not isinstance(secret, str) or len(secret) < 32:
            raise ValueError('Configure o link do Apps Script e uma chave de sincronização com pelo menos 32 caracteres.')
        payload = json.dumps(self.snapshot(), ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode('utf-8')
        encoded = base64.b64encode(payload).decode('ascii')
        timestamp = str(int(time.time() * 1000))
        nonce = secrets.token_urlsafe(18)
        message = (timestamp + '.' + nonce + '.' + encoded).encode('utf-8')
        signature = base64.b64encode(hmac.new(secret.encode('utf-8'), message, hashlib.sha256).digest()).decode('ascii')
        body = json.dumps({'timestamp': timestamp, 'nonce': nonce, 'payload': encoded, 'signature': signature}).encode('utf-8')
        req = urllib.request.Request(url, data=body, headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(req, timeout=25) as response:
            result = json.loads(response.read(200000).decode('utf-8'))
        if not result.get('ok'):
            raise RuntimeError(result.get('error') or 'O Apps Script não confirmou a sincronização.')
        self.last_sync, self.last_error = time.time(), ''
        return result

    def _loop(self):
        while True:
            try:
                if self.config().get('url') and self.config().get('secret'):
                    with self.lock:
                        if not self.running:
                            self.running = True
                            try: self.sync()
                            except Exception as error: self.last_error = str(error)[:350]
                            finally: self.running = False
            except Exception as error:
                self.last_error = str(error)[:350]
            time.sleep(60)


def register_google_sync(app, studio):
    service = GoogleSync(app, studio)
    app.google_sync = service

    @app.get('/api/security/google-sync')
    def google_sync_state():
        return jsonify(service.public_state())

    @app.post('/api/security/google-config')
    def google_sync_config():
        data = request.get_json(silent=True) or {}
        url, secret = str(data.get('url', '')).strip(), str(data.get('secret', '')).strip()
        if url and not URL_RE.fullmatch(url):
            raise ValueError('Cole o URL /exec do Web App do Google Apps Script.')
        current = service.config()
        if url and not secret:
            secret = str(current.get('secret') or '')
        if url and len(secret) < 32:
            raise ValueError('A chave de sincronização precisa ter pelo menos 32 caracteres.')
        studio.settings['google_sync'] = {'url': url, 'secret_dpapi': protect_local_secret(secret)} if url else {}
        temp = studio.settings_path.with_suffix('.tmp')
        temp.write_text(json.dumps(studio.settings, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(studio.settings_path)
        service.last_error = ''
        return jsonify(ok=True, state=service.public_state())

    @app.post('/api/security/google-sync-now')
    def google_sync_now():
        with service.lock:
            if service.running:
                return jsonify(ok=True, running=True)
            service.running = True
        def run():
            try: service.sync()
            except Exception as error: service.last_error = str(error)[:350]
            finally: service.running = False
        threading.Thread(target=run, daemon=True, name='wallace-google-sync-manual').start()
        return jsonify(ok=True, running=True)
