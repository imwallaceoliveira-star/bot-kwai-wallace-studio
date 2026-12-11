"""Local React host and Python API. No public listening address or cloud storage."""
from __future__ import annotations
import argparse
import copy
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime
from io import BytesIO, StringIO
import csv
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from flask import Flask, request, jsonify, send_from_directory, Response, redirect
from werkzeug.serving import make_server
from wallace_core import KwaiClient, Library, Video, download, Cancelled, extract_links
from wallace_destination import destination
from wallace_covers import fetch_cover
from wallace_editor import register_editor
from wallace_hover import register_hover
from wallace_social import resolve as resolve_social, platform as social_platform, profile_search
from wallace_instagram import download as instagram_download, is_instagram_url, instagram_url
from wallace_viral import shorten as viral_shorten, multiply as viral_multiply, processing_config
from wallace_dailymotion import search as dm_search, resolve as dm_resolve, video_id as dm_id, download as dm_download
from wallace_youtube import search_shorts as yt_shorts_search, download as yt_shorts_download
from wallace_radar import register_radar
from wallace_scanner import register_scanner
from wallace_commercial import register_commercial
from wallace_ads import register_ads
from wallace_google_sync import register_google_sync
from wallace_explore_store import ExploreStore

BASE = Path(__file__).resolve().parent


def _session_cookie_name(data_dir):
    """Keep browser sessions isolated when Studio runs from separate data dirs.

    Cookies are scoped by host, not port, so two local Studio instances on
    127.0.0.1 would otherwise overwrite the same authentication cookie.
    Preserve the existing cookie name for the primary installation.
    """
    root = Path(data_dir).resolve()
    if root == BASE:
        return 'wallace_session'
    identity = os.path.normcase(str(root)).encode('utf-8')
    suffix = hashlib.sha256(identity).hexdigest()[:12]
    return f'wallace_session_{suffix}'


class Studio:
    def __init__(self, data_dir):
        self.root = Path(data_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.library = Library(self.root / 'wallace_library.sqlite3')
        self.settings_path = self.root / 'wallace_settings.json'
        try:
            self.settings = json.loads(self.settings_path.read_text(encoding='utf-8'))
            if not isinstance(self.settings, dict):
                raise ValueError()
        except (OSError, ValueError):
            self.settings = {}
        self.settings.setdefault('pasta', str(self.root / 'downloads'))
        self.settings.setdefault('nichos', ['receitas', 'humor', 'pets', 'curiosidades'])
        self.settings.setdefault('instagram_cookies_file', '')
        self.settings.setdefault('tasks_paused', False)
        self.task_pause_event = threading.Event()
        self.task_resume_event = threading.Event()
        if self.settings.get('tasks_paused'):
            self.task_pause_event.set()
        else:
            self.task_resume_event.set()
        self.records = {}
        self.current = list(self.records)
        self.context = None
        self.cursor = None
        self.more = False
        self.pages = 0
        self.source = 'Resultados temporários · faça uma busca para começar'
        self.status = 'Pronto para a próxima descoberta.'
        self.error = ''
        self.busy = False
        self.operation = ''
        self.jobs = {}
        self.batch_folder = ''
        self.batch_id = ''
        self.job_history_path = self.root / 'wallace_download_history.json'
        try:
            loaded_history = json.loads(self.job_history_path.read_text(encoding='utf-8-sig')) if self.job_history_path.is_file() else []
            self.job_history = loaded_history if isinstance(loaded_history, list) else [loaded_history] if isinstance(loaded_history, dict) else []
        except (OSError, ValueError, TypeError):
            self.job_history = []
        self.pending_batches = []
        self.active_download_profiles = set()
        self.parallel_download_workers = {}
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.search_busy = False
        self.search_error = ''
        self.search_cancel = None
        self.state_revision = 0
        self.shutting_down = False
        # Explore searches are temporary, independent workspaces. Their cursors
        # and visible result lists must not overwrite the legacy single search.
        self.explore_sessions = OrderedDict()
        self.explore_store = ExploreStore(self.root)
        self.covers = OrderedDict()
        self.cover_slots = threading.BoundedSemaphore(4)
        self.provider = None

    def state(self):
        with self.lock:
            parallel=[worker for worker in self.parallel_download_workers.values() if worker.busy]
            videos = []
            for vid in self.current:
                v = asdict(self.records[vid])
                v.pop('media', None)
                v['cover'] = bool(v.pop('covers', []))
                videos.append(v)
            return dict(videos=videos, total=len(self.records), context=self.context,state_revision=self.state_revision,
                        tasks_paused=self.tasks_paused,
                        editor_transfer=getattr(self,'editor_transfer',None),
                        more=self.more, pages=self.pages, source=self.source,
                        status=self.status, error=self.error, busy=bool(self.busy or parallel),
                        search_busy=self.search_busy, search_error=self.search_error,
                        operation=self.operation or ('Baixando vídeos · 2 lotes' if parallel else ''), jobs=list(self.jobs.values())+[job for worker in parallel for job in worker.jobs.values()],
                        batch_folder=self.batch_folder, batch_id=self.batch_id,
                        job_history=list(self.job_history), pending_batches=len(self.pending_batches),
                        download_queue=[dict(
                            id=batch.get('queue_id',''),
                            profiles=list(batch.get('profile_labels') or ([batch['profile_target']] if batch.get('profile_target') else [])),
                            count=len(batch.get('ids') or []),
                            folder=str(destination(batch.get('base') or self.settings['pasta'], batch.get('name',''))),
                        ) for batch in self.pending_batches],
                        download_profiles=sorted(self._blocked_download_profiles()),
                        active_download_profile_known=bool(self.active_download_profiles or any(worker.busy for worker in self.parallel_download_workers.values())),
                        settings=dict(self.settings),provider=dict(connected=bool(self.provider),budget=self.provider['budget'] if self.provider else .2,limit=self.provider['limit'] if self.provider else 60))

    @property
    def tasks_paused(self):
        return self.task_pause_event.is_set()

    def set_tasks_paused(self, paused):
        """Persist a global queue pause while allowing active files to reach safe checkpoints."""
        with self.lock:
            self.settings['tasks_paused'] = bool(paused)
            temp = self.settings_path.with_suffix('.tmp')
            temp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(self.settings_path)
            if paused:
                self.task_pause_event.set()
                self.task_resume_event.clear()
            else:
                self.task_pause_event.clear()
                self.task_resume_event.set()
        return self.tasks_paused

    def wait_for_task_resume(self, cancel=None):
        """Pause at file boundaries; never interrupt a download or render mid-file."""
        while self.task_pause_event.is_set():
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            self.task_resume_event.wait(.25)
        if cancel is not None and cancel.is_set():
            raise Cancelled()

    def activity_state(self, known_revision=None):
        """Compact shell poll: queue activity without resending the video catalog."""
        with self.lock:
            catalog_changed = known_revision is None or str(known_revision) != str(self.state_revision)
            videos=[]
            if catalog_changed:
                for vid in self.current:
                    video=asdict(self.records[vid])
                    video.pop('media',None)
                    video['cover']=bool(video.pop('covers',[]))
                    videos.append(video)
            jobs = [{key: value for key, value in job.items() if key != 'outputs'}
                    for job in self.jobs.values()]
            parallel=[worker for worker in self.parallel_download_workers.values() if worker.busy]
            jobs.extend({key:value for key,value in job.items() if key!='outputs'} for worker in parallel for job in worker.jobs.values())
            return dict(
                catalog_changed=catalog_changed,videos=videos,
                state_revision=self.state_revision,total=len(self.records),context=self.context,
                more=self.more,pages=self.pages,source=self.source,
                tasks_paused=self.tasks_paused,
                status=self.status, error=self.error,
                busy=bool(self.busy or parallel), search_busy=self.search_busy, search_error=self.search_error,
                operation=self.operation or ('Baixando vídeos · 2 lotes' if parallel else ''), jobs=jobs, editor_transfer=getattr(self,'editor_transfer',None),batch_folder=self.batch_folder,
                batch_id=self.batch_id, job_history=list(self.job_history),
                pending_batches=len(self.pending_batches),
                download_queue=[dict(
                    id=batch.get('queue_id',''),
                    profiles=list(batch.get('profile_labels') or ([batch['profile_target']] if batch.get('profile_target') else [])),
                    count=len(batch.get('ids') or []),
                    folder=str(destination(batch.get('base') or self.settings['pasta'], batch.get('name',''))),
                ) for batch in self.pending_batches],
                download_profiles=sorted(self._blocked_download_profiles()),
                active_download_profile_known=bool(self.active_download_profiles or parallel),
                provider=dict(connected=bool(self.provider),budget=self.provider['budget'] if self.provider else .2,limit=self.provider['limit'] if self.provider else 60),
            )

    @staticmethod
    def _profile_key(value):
        if not isinstance(value, str):
            return ''
        value = value.strip().strip('/')
        if not value:
            return ''
        return value.removeprefix('@').strip().casefold()

    def _batch_profile_labels(self, context, videos):
        labels = []
        for video in videos:
            author = video.get('author','') if isinstance(video,dict) else getattr(video,'author','')
            if isinstance(author,str) and author.strip():
                label = author.strip().removeprefix('@')
                if label.casefold() not in {item.casefold() for item in labels}:
                    labels.append(label)
        if isinstance(context,dict) and context.get('mode') == 'Perfil':
            query = context.get('query','')
            if isinstance(query,str) and query.strip():
                label = query.strip().removeprefix('@')
                if label.casefold() not in {item.casefold() for item in labels}:
                    labels.append(label)
        return labels

    def _blocked_download_profiles(self):
        blocked = set(self.active_download_profiles)
        for worker in self.parallel_download_workers.values():
            if worker.busy:
                blocked.update(worker.active_download_profiles)
        for batch in self.pending_batches:
            blocked.update(batch.get('download_profiles') or [])
        return blocked

    def start(self, operation, task, download_profiles=None):
        with self.lock:
            if self.shutting_down:
                raise ValueError('O Wallace Studio está parando os lotes para reiniciar.')
            if self.tasks_paused:
                raise ValueError('As tarefas estão pausadas. Retome o fluxo antes de iniciar outro trabalho.')
            if self.busy:
                raise ValueError('Aguarde a tarefa atual ou cancele antes de continuar.')
            self.busy = True
            self.operation = operation
            if operation == 'Baixando vídeos':
                self.active_download_profiles = set(download_profiles or [])
            self.error = ''
            self.status = operation + '…'
            self.cancel.clear()
        def run():
            try:
                task()
            except Cancelled:
                with self.lock:
                    self.status = 'Tarefa cancelada.'
            except Exception as error:
                with self.lock:
                    self.error = str(error).split('?')[0][:600]
                    self.status = self.error
            finally:
                pending = None
                with self.lock:
                    self.busy = False
                    self.operation = ''
                    if self.pending_batches and not self.shutting_down and not self.tasks_paused:
                        pending = self.pending_batches.pop(0)
                        self.active_download_profiles = set(pending.get('download_profiles') or [])
                    elif self.shutting_down:
                        self.pending_batches.clear()
                    else:
                        self.active_download_profiles.clear()
                if pending:
                    try:
                        self.batch(**pending)
                    except Exception as error:
                        with self.lock:
                            self.error = str(error).split('?')[0][:600]
                            self.status = self.error
        threading.Thread(target=run, daemon=True).start()

    def search(self, query, mode, append=False, network='Kwai'):
        with self.lock:
            if self.shutting_down:
                raise ValueError('O Wallace Studio está reiniciando. Aguarde para iniciar uma nova busca.')
            if self.search_busy:
                raise ValueError('A busca atual ainda está carregando. Aguarde para iniciar outra.')
            if append:
                if not self.more or not self.context:
                    raise ValueError('Não há outra página disponível.')
                query, mode = self.context['query'], self.context['mode']
                network = self.context.get('network','Kwai')
            if network not in ('Kwai','Dailymotion','YouTube Shorts'):
                raise ValueError('Rede inválida.')
            if not isinstance(query, str) or not query.strip() or len(query) > 200:
                raise ValueError('Digite uma palavra-chave ou @perfil de até 200 caracteres.')
            if mode not in ('Palavra-chave', 'Perfil', 'Canal'):
                raise ValueError('Modo de busca inválido.')
            query = query.strip()
            cursor = self.cursor if append else None
            previous = set(self.current) if append else set()
            cancel = threading.Event()
            self.search_cancel = cancel
            self.search_busy = True
            self.search_error = ''
            if not self.busy:
                self.status = 'Buscando no '+network+'…'
        def task():
            client = KwaiClient(cancel)
            try:
                collected = {}
                next_cursor = cursor
                loaded = 0
                partial_error = ''
                while True:
                    try:
                        count = min(20, 50-len(collected)) if network=='Kwai' else 20
                        page = client.search_page(query, mode, next_cursor, count) if network=='Kwai' else dm_search(query,mode,cancel,next_cursor,20) if network=='Dailymotion' else yt_shorts_search(query,mode,cancel,next_cursor,20)
                        client.check()
                    except Cancelled:
                        raise
                    except Exception as exc:
                        if not loaded: raise
                        partial_error = str(exc)
                        break
                    loaded += 1
                    for video in page.videos:
                        if video.id not in previous:
                            collected[video.id] = video
                    advanced = page.cursor != next_cursor
                    next_cursor = page.cursor
                    with self.lock:
                        if not self.busy:
                            self.status = f'{len(collected)} vídeos novos encontrados…'
                    if network=='Dailymotion' or len(collected)>=50 or not page.has_more or not advanced or loaded>=5:
                        break
                client.check()
                with self.lock:
                    fresh = list(collected)
                    if not append:
                        self.records = {vid:self.records[vid] for vid in self.jobs if vid in self.records}
                        self.covers.clear()
                    self.records.update(collected)
                    self.state_revision += 1
                    self.current = list(dict.fromkeys((self.current if append else []) + fresh))
                    self.context = dict(query=query, mode=mode,network=network,provider='public')
                    self.cursor, self.more = next_cursor, page.has_more and advanced
                    self.pages = self.pages + loaded if append else loaded
                    self.source = f'{network} · {query} · {datetime.now():%d/%m às %H:%M:%S} · {self.pages} página(s)'
                    if not self.busy:
                        self.status = f'{len(fresh)} novos vídeos.' + (' Carregue mais para ampliar a busca.' if self.more else ' Fim dos resultados disponíveis nesta consulta.')
                    if partial_error:
                        if not self.busy:
                            self.status += ' Busca parcial; tente carregar mais.'
                        self.search_error = partial_error
            except Cancelled:
                with self.lock:
                    self.search_error = 'Busca cancelada.'
            except Exception as error:
                with self.lock:
                    self.search_error = str(error).split('?')[0][:600]
                    if not self.busy:
                        self.error = self.search_error
                        self.status = self.search_error
            finally:
                client.session.close()
                with self.lock:
                    self.search_busy = False
                    self.search_cancel = None
        threading.Thread(target=task, daemon=True, name='wallace-explore-search').start()

    def _explore_session(self, session_id, create=False):
        if not isinstance(session_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', session_id):
            raise ValueError('Identificador de busca inválido.')
        with self.lock:
            session = self.explore_sessions.get(session_id)
            if session is None and create:
                saved = self.explore_store.load(session_id)
                session = dict(id=session_id, records={}, current=[], context=None, cursor=None,
                               more=False, pages=0, source='Nova busca · digite um tema ou @perfil',
                               history=[], video_queries={}, busy=False, error='', cancel=None,
                               resume=threading.Event(), active_run=None, revision=0)
                session['resume'].set()
                if saved:
                    session.update({key: saved[key] for key in ('records','current','context','cursor','more','pages','source','history','video_queries')})
                    self.records.update(session['records'])
                self.explore_sessions[session_id] = session
            if session is not None:
                self.explore_sessions.move_to_end(session_id)
            return session

    def explore_session_revision(self, session_id):
        """Return a cheap change token for polling without serializing all videos."""
        session = self._explore_session(session_id, create=True)
        if session is None:
            return 0
        with self.lock:
            return int(session.get('revision') or 0)

    def explore_session_state(self, session_id):
        session = self._explore_session(session_id, create=True)
        if session is None:
            return dict(id=session_id, videos=[], total=0, context=None, more=False, pages=0,
                        source='Nova busca · digite um tema ou @perfil', search_busy=False, search_error='',history=[],
                        clear_videos_supported=True, revision=0)
        with self.lock:
            videos = []
            for vid in session['current']:
                video = session['records'].get(vid)
                if video is None:
                    continue
                value = asdict(video)
                value.pop('media', None)
                value['cover'] = bool(value.pop('covers', []))
                value['search_queries'] = session.get('video_queries', {}).get(vid, [])
                videos.append(value)
            active = dict(session['active_run']) if session.get('active_run') else None
            history = self.explore_store.history(session_id)
            return dict(id=session_id, videos=videos, total=len(session['records']),
                        context=session['context'], more=session['more'], pages=session['pages'],
                        source=session['source'], search_busy=session['busy'], search_error=session['error'],
                        history=history, active_run=active, clear_videos_supported=True,
                        revision=int(session.get('revision') or 0))

    def search_explore(self, session_id, query, mode, append=False, network='Kwai', accumulate=False, operations=5,
                       max_videos=None):
        session = self._explore_session(session_id, create=True)
        if isinstance(operations, bool) or not isinstance(operations, int) or not 1 <= operations <= 200:
            raise ValueError('Escolha de 1 a 200 operações de busca.')
        if max_videos is not None:
            if isinstance(max_videos, bool) or not isinstance(max_videos, int) or not 1 <= max_videos <= 2000:
                raise ValueError('O limite da coleção deve estar entre 1 e 2000 vídeos.')
        with self.lock:
            if self.shutting_down:
                raise ValueError('O Wallace Studio está reiniciando. Aguarde para iniciar uma nova busca.')
            if session['busy']:
                raise ValueError('Esta aba ainda está carregando. Você pode abrir outra busca em paralelo.')
            if append:
                if not session['more'] or not session['context']:
                    raise ValueError('Não há outra página disponível nesta busca.')
                query, mode = session['context']['query'], session['context']['mode']
                network = session['context'].get('network', 'Kwai')
            if network not in ('Kwai', 'Dailymotion', 'YouTube Shorts'):
                raise ValueError('Rede inválida.')
            if not isinstance(query, str) or not query.strip() or len(query) > 200:
                raise ValueError('Digite uma palavra-chave ou @perfil de até 200 caracteres.')
            if mode not in ('Palavra-chave', 'Perfil', 'Canal'):
                raise ValueError('Modo de busca inválido.')
            query = query.strip()
            cursor = session['cursor'] if append else None
            previous = set(session['current']) if append or accumulate else set()
            if max_videos is not None and len(previous) >= max_videos:
                raise ValueError(
                    f'Esta coleção já atingiu o limite de {max_videos} vídeos. Limpe os vídeos para fazer uma nova coleta.'
                )
            if not append and not accumulate:
                session['records'] = {}
                session['current'] = []
                session['video_queries'] = {}
                session['pages'] = 0
            # Mark the transition to a new run even when existing results are
            # being accumulated, so another poller immediately sees the busy
            # state instead of receiving a false 304.
            session['revision'] = int(session.get('revision') or 0) + 1
            cancel = threading.Event()
            resume = session.get('resume') or threading.Event()
            resume.set()
            run_id = secrets.token_hex(12)
            session['cancel'] = cancel
            session['busy'] = True
            session['error'] = ''
            session['active_run'] = dict(id=run_id,query=query,mode=mode,network=network,requested=operations,
                                         executed=0,result_count=0,unique_added=0,duplicates=0,failures=0,status='Buscando')
            session['resume'] = resume
            session['context'] = dict(query=query, mode=mode, network=network, provider='public')
            if not append:
                session['cursor'], session['more'] = None, False
            self.explore_store.start_run(run_id,session_id,query,mode,network,operations)
            self.explore_store.save_collection(session_id,session)
        def task():
            client = KwaiClient(cancel)
            try:
                collected = {}
                next_cursor = cursor
                loaded = 0
                result_count = duplicates = 0
                partial_error = ''
                target_remaining = None if max_videos is None else max(0, max_videos - len(previous))
                while True:
                    while not resume.wait(.1):
                        if cancel.is_set(): raise Cancelled()
                    if cancel.is_set(): raise Cancelled()
                    try:
                        count = 20 if network in ('Kwai','Dailymotion') else 50
                        page = client.search_page(query, mode, next_cursor, count) if network == 'Kwai' else dm_search(query, mode, cancel, next_cursor, 20) if network == 'Dailymotion' else yt_shorts_search(query, mode, cancel, next_cursor, 50)
                        client.check()
                    except Cancelled:
                        raise
                    except Exception as exc:
                        if not loaded:
                            raise
                        partial_error = str(exc)
                        break
                    loaded += 1
                    result_count += len(page.videos)
                    page_ids=[]
                    for video in page.videos:
                        page_ids.append(video.id)
                        if video.id in previous or video.id in collected:
                            duplicates += 1
                        elif target_remaining is None or len(collected) < target_remaining:
                            collected[video.id] = video
                    self.explore_store.attach_query(session_id,page_ids,query)
                    advanced = page.cursor != next_cursor
                    next_cursor = page.cursor
                    with self.lock:
                        if self.explore_sessions.get(session_id) is session:
                            session['records'].update(collected)
                            for video_id in page_ids:
                                session['video_queries'].setdefault(video_id,[])
                                if query not in session['video_queries'][video_id]:
                                    session['video_queries'][video_id].append(query)
                            session['current'] = list(dict.fromkeys([*session['current'],*collected]))
                            reached_limit = max_videos is not None and len(session['current']) >= max_videos
                            session['cursor'],session['more'] = next_cursor,bool(page.has_more and advanced and not reached_limit)
                            session['pages'] += 1
                            session['source'] = f'{network} · {len(session["history"])+1} pesquisa(s) · {len(session["records"])} vídeo(s) únicos'
                            session['active_run'].update(executed=loaded,result_count=result_count,
                                                         unique_added=len(collected),duplicates=duplicates)
                            session['revision'] = int(session.get('revision') or 0) + 1
                            self.records.update(collected)
                            self.explore_store.save_collection(session_id,session)
                            self.explore_store.update_run(run_id,executed=loaded,result_count=result_count,
                                unique_added=len(collected),duplicates=duplicates,status='Buscando')
                    reached_limit = max_videos is not None and len(previous) + len(collected) >= max_videos
                    if reached_limit or not page.has_more or not advanced or loaded >= operations:
                        break
                    # Public pages are queried in sequence with a short delay to avoid burst traffic.
                    if cancel.wait(.45): raise Cancelled()
                client.check()
                with self.lock:
                    # A closed tab can finish its in-flight request safely; its
                    # videos remain in the shared download lookup pool only.
                    if self.explore_sessions.get(session_id) is session:
                        session['context'] = dict(query=query, mode=mode, network=network, provider='public')
                        reached_limit = max_videos is not None and len(session['current']) >= max_videos
                        session['cursor'], session['more'] = next_cursor, page.has_more and advanced and not reached_limit
                        session['source'] = f'{network} · {len(session["history"])+1} pesquisa(s) · {len(session["records"])} vídeos únicos'
                        if partial_error:
                            session['error'] = partial_error
                        session['history'] = self.explore_store.history(session_id)
                        session['active_run'].update(executed=loaded,result_count=result_count,
                                                     unique_added=len(collected),duplicates=duplicates,status='Concluída')
                        session['revision'] = int(session.get('revision') or 0) + 1
                        self.explore_store.update_run(run_id,executed=loaded,result_count=result_count,
                            unique_added=len(collected),duplicates=duplicates,failures=int(bool(partial_error)),
                            status='Concluída com falhas' if partial_error else 'Concluída',error=partial_error,done=True)
                        self.explore_store.save_collection(session_id,session)
            except Cancelled:
                with self.lock:
                    if self.explore_sessions.get(session_id) is session:
                        session['error'] = 'Busca cancelada.'
                        if session.get('active_run'):
                            session['active_run']['status']='Cancelada'
                        session['revision'] = int(session.get('revision') or 0) + 1
                        self.explore_store.update_run(run_id,executed=loaded,result_count=result_count,
                            unique_added=len(collected),duplicates=duplicates,failures=0,status='Cancelada',done=True)
                        self.explore_store.save_collection(session_id,session)
            except Exception as error:
                with self.lock:
                    if self.explore_sessions.get(session_id) is session:
                        session['error'] = str(error).split('?')[0][:600]
                        if session.get('active_run'):
                            session['active_run']['status']='Falhou'
                        session['revision'] = int(session.get('revision') or 0) + 1
                        self.explore_store.update_run(run_id,executed=loaded,result_count=result_count,
                            unique_added=len(collected),duplicates=duplicates,failures=1,status='Falhou',error=session['error'],done=True)
                        self.explore_store.save_collection(session_id,session)
            finally:
                client.session.close()
                with self.lock:
                    if self.explore_sessions.get(session_id) is session:
                        session['busy'] = False
                        session['cancel'] = None
                        session['revision'] = int(session.get('revision') or 0) + 1
                        session['history'] = self.explore_store.history(session_id)
        threading.Thread(target=task, daemon=True, name='wallace-explore-tab-search').start()

    def control_explore_search(self, session_id, action):
        session = self._explore_session(session_id)
        if not session:
            raise ValueError('Esta busca não está aberta.')
        with self.lock:
            if not session.get('busy'):
                raise ValueError('Não há busca em andamento nesta aba.')
            if action == 'pause':
                session['resume'].clear()
                if session.get('active_run'): session['active_run']['status']='Pausada'
            elif action == 'resume':
                session['resume'].set()
                if session.get('active_run'): session['active_run']['status']='Buscando'
            elif action == 'cancel':
                session['cancel'].set()
                session['resume'].set()
            else:
                raise ValueError('Ação de busca inválida.')
            session['revision'] = int(session.get('revision') or 0) + 1

    def clear_explore_videos(self, session_id):
        session = self._explore_session(session_id, create=True)
        if session is None:
            raise ValueError('Esta busca não está aberta.')
        with self.lock:
            if session.get('busy'):
                raise ValueError('Espere a busca desta aba terminar antes de limpar os vídeos.')
            session['records'] = {}
            session['current'] = []
            session['video_queries'] = {}
            session['cursor'] = None
            session['more'] = False
            session['pages'] = 0
            session['source'] = 'Vídeos removidos · histórico de buscas preservado'
            session['revision'] = int(session.get('revision') or 0) + 1
            self.explore_store.save_collection(session_id, session)
        return self.explore_session_state(session_id)

    def close_explore_session(self, session_id):
        session = self._explore_session(session_id)
        if session is None:
            return
        with self.lock:
            if session.get('cancel'):
                session['cancel'].set()
            if session.get('resume'):
                session['resume'].set()
            self.explore_sessions.pop(session_id, None)
            still_used = set(self.current) | set(self.jobs)
            for other in self.explore_sessions.values():
                still_used.update(other.get('current') or [])
            for vid, video in session.get('records', {}).items():
                if vid not in still_used:
                    self.records.pop(vid, None)
                    if video.covers:
                        self.covers.pop(tuple(video.covers), None)

    def _save_job_history(self):
        try:
            self.job_history_path.write_text(json.dumps(self.job_history[:20], ensure_ascii=False, indent=2), encoding='utf-8')
        except OSError:
            pass

    def _archive_current_batch(self):
        if not self.jobs:
            return
        jobs = list(self.jobs.values())
        entry = dict(
            id=self.batch_id or secrets.token_hex(6),
            origin=getattr(self, 'batch_origin', 'manual'),
            folder=self.batch_folder,
            count=sum(len(j.get('outputs') or []) or 1 for j in jobs),
            completed=sum((len(j.get('outputs') or []) or 1) for j in jobs if j.get('state') in ('Concluído','Já baixado')),
            failed=sum(1 for j in jobs if j.get('state') == 'Falhou'),
            cancelled=sum(1 for j in jobs if j.get('state') == 'Cancelado'),
            timestamp=int(time.time()),
        )
        # Evita arquivar duas vezes o mesmo lote.
        if not self.job_history or self.job_history[0].get('id') != entry['id']:
            self.job_history.insert(0, entry)
            self.job_history = self.job_history[:20]
            self._save_job_history()

    def stop_for_restart(self):
        """Stop accepting work, cancel active downloads/searches and discard queued downloads safely."""
        with self.lock:
            self.shutting_down = True
            self.cancel.set()
            for worker in self.parallel_download_workers.values():
                worker.cancel.set()
            if self.search_cancel:
                self.search_cancel.set()
            for session in self.explore_sessions.values():
                if session.get('cancel'):
                    session['cancel'].set()
            queued = list(self.pending_batches)
            self.pending_batches.clear()
            for job in self.jobs.values():
                if job.get('state') == 'Na fila':
                    job.update(state='Cancelado', info='Cancelado pelo reinício do Wallace Studio.')
            for batch in queued:
                count = len(batch.get('ids') or [])
                self.job_history.insert(0, dict(
                    id=batch.get('queue_id') or secrets.token_hex(6),
                    origin=batch.get('origin','manual'),
                    folder=str(destination(batch.get('base') or self.settings['pasta'],batch.get('name',''))),
                    count=count, completed=0, failed=0, cancelled=count, timestamp=int(time.time()),
                ))
            if queued:
                self.job_history = self.job_history[:20]
                self._save_job_history()
            self.status = 'Parando tarefas e filas para reiniciar o Studio…'
            return len(queued)

    def restart_work_active(self):
        with self.lock:
            return bool(self.busy or any(worker.busy for worker in self.parallel_download_workers.values()) or self.search_busy or any(s.get('busy') for s in self.explore_sessions.values()))

    def resume_pending_batches(self):
        """Start one queued download only when the active batch is free."""
        with self.lock:
            if self.tasks_paused or self.shutting_down or self.busy or not self.pending_batches:
                return False
            pending = self.pending_batches.pop(0)
            self.active_download_profiles = set(pending.get('download_profiles') or [])
        try:
            self.batch(**pending)
            return True
        except Exception as error:
            with self.lock:
                self.active_download_profiles.clear()
                self.error = str(error).split('?')[0][:600]
                self.status = self.error
            return False

    def prioritize_pending_batch(self, queue_id):
        """Start a selected waiting lot in the second isolated download slot."""
        if not isinstance(queue_id, str) or not queue_id.strip():
            raise ValueError('Lote de download inválido.')
        with self.lock:
            index=next((i for i,batch in enumerate(self.pending_batches)
                        if batch.get('queue_id')==queue_id.strip()),None)
            if index is None:
                raise ValueError('Este lote não está mais aguardando na fila.')
            batch=self.pending_batches.pop(index)
            self.pending_batches.insert(0,batch)
            position=1
            busy_workers=[worker for worker in self.parallel_download_workers.values() if worker.busy]
            launch_parallel=self.busy and not busy_workers and not self.tasks_paused and not self.shutting_down
            can_start=not self.busy and not self.tasks_paused and not self.shutting_down
            if launch_parallel:
                self.pending_batches.pop(0)
        if launch_parallel:
            self._launch_parallel_download(batch)
            started=True
        else:
            started=self.resume_pending_batches() if can_start else False
        return dict(ok=True,position=position,started=started,
                    message='Segundo lote iniciado agora.' if started and launch_parallel else 'Lote iniciado agora.' if started else 'Lote priorizado para a próxima vaga de download.')

    def _launch_parallel_download(self, payload):
        """Run one queued lot in a private Studio state while sharing safe services."""
        worker=copy.copy(self)
        worker.lock=threading.RLock()
        worker.cancel=threading.Event()
        worker.jobs={}
        worker.busy=False
        worker.operation=''
        worker.status='Preparando segundo lote…'
        worker.error=''
        worker.batch_id=''
        worker.batch_folder=''
        worker.batch_origin=payload.get('origin','manual')
        worker.active_download_profiles=set(payload.get('download_profiles') or [])
        worker.pending_batches=[]
        worker.parallel_download_workers={}
        worker.job_history=list(self.job_history)
        worker.job_history_path=self.root/'wallace_parallel_download_history.tmp'
        key=payload.get('queue_id') or secrets.token_hex(6)
        labels=payload.get('profile_labels') or ([payload.get('profile_target')] if payload.get('profile_target') else [])
        profile_label=labels[0] if labels else 'perfil priorizado'
        with self.lock:
            self.parallel_download_workers[key]=worker
        def monitor():
            try:
                worker.batch(**payload)
                while worker.busy and not self.shutting_down:
                    with worker.lock:
                        for job in worker.jobs.values():
                            job.setdefault('parallel_batch_id',key)
                            job.setdefault('profile_handle',profile_label)
                    time.sleep(.25)
                with self.lock:
                    for job in worker.jobs.values():
                        job.setdefault('parallel_batch_id',key)
                    self.parallel_download_workers.pop(key,None)
                    self.status='Segundo lote concluído; resultados atualizados.'
                self.resume_pending_batches()
            except Exception as error:
                with self.lock:
                    self.parallel_download_workers.pop(key,None)
                    self.error=str(error).split('?')[0][:600]
                    self.status=self.error
        threading.Thread(target=monitor,daemon=True,name='wallace-priority-download').start()

    def enqueue_batch(self, ids, base, name, editor=None, videos=None, prepare_profile=None, after=None, transfer_profile=None, origin='manual', viral_test=False, viral_mode='', viral_config=None, search_context=None, profile_target='', auto_schedule=None, review_context=None, download_profiles=None, edit_options=None, direct_mlabs=False):
        with self.lock:
            if self.shutting_down:
                raise ValueError('O Wallace Studio está parando os lotes para reiniciar.')
            if not isinstance(ids,list) or not ids:
                raise ValueError('Selecione vídeos válidos antes de baixar.')
            available = {v.id:v for v in videos} if videos is not None else self.records
            unique_ids = list(dict.fromkeys(ids))
            if any(not isinstance(video_id,str) or video_id not in available for video_id in unique_ids):
                raise ValueError('A busca mudou. Selecione os vídeos novamente antes de baixar.')
            snapshot = [Video(**asdict(available[video_id])) for video_id in unique_ids]
            context = dict(search_context if isinstance(search_context,dict) else (self.context or {}))
            profile_labels = self._batch_profile_labels(context,snapshot)
            profile_keys = ({self._profile_key(label) for label in profile_labels if self._profile_key(label)}
                            if download_profiles is None else
                            {self._profile_key(label) for label in download_profiles if self._profile_key(label)})
            config=processing_config(viral_config)
            if config:
                viral_mode=('shorten' if config['shorten'] else 'multiply' if config['multiply'] else '') if config['adjust_duration'] else ''
            payload = dict(
                ids=unique_ids,
                base=base,
                name=name,
                editor=editor,
                videos=snapshot,
                prepare_profile=prepare_profile,
                after=after,
                transfer_profile=transfer_profile,
                origin=origin,
                viral_test=bool(viral_test),
                viral_mode=viral_mode,
                viral_config=config,
                edit_options=dict(edit_options) if isinstance(edit_options,dict) else None,
                search_context=context,
                profile_labels=profile_labels,
                profile_target=profile_target.strip().removeprefix('@') if isinstance(profile_target,str) else '',
                auto_schedule=dict(auto_schedule) if isinstance(auto_schedule,dict) else None,
                review_context=dict(review_context) if isinstance(review_context,dict) else None,
                direct_mlabs=bool(direct_mlabs),
                download_profiles=sorted(profile_keys),
                queue_id=secrets.token_hex(6),
            )
            if self.search_busy:
                raise ValueError('Aguarde a busca terminar antes de colocar este lote na fila.')
            if self.tasks_paused:
                self.pending_batches.append(payload)
                self.status = f'Lote de {len(payload["ids"])} vídeo(s) aguardando a retomada das tarefas.'
                return False
            if self.busy or self.active_download_profiles:
                if self.operation != 'Baixando vídeos' and self.busy:
                    raise ValueError('Aguarde a tarefa atual terminar antes de baixar.')
                if self.busy and self.operation == 'Baixando vídeos' and not self.active_download_profiles:
                    raise ValueError('Não consegui identificar o perfil do lote atual. Aguarde este download terminar antes de enfileirar outro.')
                if not profile_keys:
                    raise ValueError('Durante um download ativo, selecione vídeos de outro perfil para enfileirar.')
                self.pending_batches.append(payload)
                if self.operation != 'Baixando vídeos':
                    self.status = f'Lote de {len(payload["ids"])} vídeo(s) aguardando a fila de downloads.'
                return False
        self.batch(**payload)
        return True

    def batch(self, ids, base, name, editor=None, videos=None, prepare_profile=None, after=None, transfer_profile=None, origin='manual', viral_test=False, viral_mode='', viral_config=None, search_context=None, profile_labels=None, profile_target='', download_profiles=None, queue_id=None, auto_schedule=None, review_context=None, edit_options=None, direct_mlabs=False):
        with self.lock:
            if self.shutting_down:
                raise ValueError('O Wallace Studio está parando os lotes para reiniciar.')
        available={v.id:v for v in videos} if videos is not None else self.records
        if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in available for i in ids):
            raise ValueError('Selecione vídeos válidos antes de baixar.')
        if download_profiles is None:
            profile_labels = self._batch_profile_labels(search_context or self.context, [available[i] for i in ids])
            download_profiles = sorted({self._profile_key(label) for label in profile_labels if self._profile_key(label)})
        config=processing_config(viral_config)
        from wallace_editor import normalize_edit_options
        normalized_edit_options=normalize_edit_options(edit_options)
        viral_mode = (('shorten' if config['shorten'] else 'multiply' if config['multiply'] else '') if config['adjust_duration'] else '') if config else (viral_mode if viral_mode in ('shorten','multiply') else ('shorten' if viral_test else ''))
        folder = destination(base, name)
        records = [available[i] for i in dict.fromkeys(ids)]
        if editor is not None:
            self.editor_transfer = None
        profile_labels=profile_labels or self._batch_profile_labels(search_context or self.context,records)
        profile_handle=profile_labels[0] if profile_labels else profile_target
        def task():
            folder.mkdir(parents=True, exist_ok=True)
            with self.lock:
                self._archive_current_batch()
                self.batch_id = secrets.token_hex(8)
                self.batch_origin = origin
                self.batch_folder = str(folder)
                self.jobs = {v.id:dict(id=v.id, title=v.title, state='Na fila', done=0, total=0, info='',profile_handle=profile_handle,batch_id=self.batch_id) for v in records}
            clip_cache = {}
            clip_lock = threading.RLock()
            downloaded_paths = {}
            def one(v):
                def update(**kwargs):
                    with self.lock:
                        self.jobs[v.id].update(kwargs)
                try:
                    if self.cancel.is_set():
                        raise Cancelled()
                    self.wait_for_task_resume(self.cancel)
                    update(state='Baixando')
                    resolver = (lambda url:resolve_social(url,self.cancel)) if social_platform(v.url) else None
                    if is_instagram_url(v.url) or str(getattr(v,'source','') or '').casefold() == 'instagram':
                        path, state = instagram_download(
                            v, folder, self.library, self.cancel,
                            lambda done,total:update(done=done,total=total or 0),
                            cookies_file=self.settings.get('instagram_cookies_file') or None,
                        )
                    elif getattr(v,'clip_source_id',''):
                        # One original download per URL in this batch, even for ten
                        # independent non-overlapping segments from that source.
                        with clip_lock:
                            path = clip_cache.get(v.clip_source_id)
                            if path:
                                state = 'Já baixado'
                            else:
                                original = Video(**asdict(v))
                                original.id = v.clip_source_id
                                original.clip_start = None
                                original.clip_length = None
                                original.clip_source_id = ''
                                path, state = download(
                                    original,folder,self.library,self.cancel,
                                    lambda done,total:update(done=done,total=total or 0))
                                clip_cache[v.clip_source_id] = path
                    elif str(getattr(v, 'source', '') or '').casefold() == 'facebook' or str(v.id).startswith('facebook_'):
                        from wallace_facebook_download import download_facebook_reel
                        path, state = download_facebook_reel(v,folder,self.library,self.cancel,lambda done,total:update(done=done,total=total or 0))
                    elif dm_id(v.url):
                        path, state = dm_download(v,folder,self.library,self.cancel,lambda done,total:update(done=done,total=total or 0))
                    elif str(getattr(v,'source','') or '').casefold().startswith('youtube shorts') or 'youtube.com/' in v.url or 'youtu.be/' in v.url:
                        path, state = yt_shorts_download(v,folder,self.library,self.cancel,lambda done,total:update(done=done,total=total or 0))
                    else:
                        path, state = download(v, folder, self.library, self.cancel, lambda done, total:update(done=done, total=total or 0),resolver=resolver)
                    self.wait_for_task_resume(self.cancel)
                    downloaded_path=Path(path).resolve() if state in ('Concluído','Já baixado') and path else None
                    if downloaded_path and getattr(self,'cleanup',None):
                        self.cleanup.track(downloaded_path,'original')
                    if downloaded_path:
                        with self.lock:downloaded_paths[v.id]=str(downloaded_path)
                    viral_applied = False
                    outputs = [Path(path)]
                    original_duration=getattr(v,'duration',None)
                    mode_for_video=viral_mode
                    if mode_for_video and state in ('Concluído','Já baixado'):
                        from wallace_editor import probe
                        original_duration=float(probe(path)['duration'])
                    if normalized_edit_options['cut_segments'] and getattr(v,'clip_start',None) is not None and state in ('Concluído','Já baixado'):
                        from wallace_clip_segments import cut_segment
                        update(state='Recortando trecho')
                        segment=cut_segment(path,v.clip_start,v.clip_length,self.cancel)
                        outputs=[segment]
                        viral_applied=True
                        state='Concluído'
                        update(clip=True,clip_start=v.clip_start,clip_length=v.clip_length)
                    if mode_for_video and not viral_applied and state in ('Concluído','Já baixado'):
                        update(state='Teste viral')
                        threshold=float(config['maximum']) if config else None
                        policy=config.get('exception_policy','keep_original') if config else 'keep_original'
                        minimum=float(config.get('minimum',1)) if config else 1.0
                        maximum=float(config.get('maximum',threshold or 90)) if config else float(threshold or 90)
                        preserve_audio=bool(config.get('preserve_audio',True)) if config else True
                        preserve_scenes=bool(config.get('preserve_scenes',True)) if config else True
                        if config and config.get('preserve_short',True) and original_duration is not None and original_duration < minimum:
                            update(viral=False,viral_mode=mode_for_video,duration_original=round(original_duration,1),
                                   duration_final=round(original_duration,1),duration_operation='curto preservado')
                            mode_for_video=''
                        if not mode_for_video:
                            pass
                        else:
                         try:
                            if mode_for_video == 'multiply':
                                outputs, viral_applied, durations, scene_report = viral_multiply(path, self.cancel,threshold=maximum,max_part=maximum,
                                    preserve_audio=preserve_audio,minimum_part=minimum,preserve_scenes=preserve_scenes,include_metadata=True)
                                if viral_applied:
                                    state = 'Concluído'
                                    update(viral=True, viral_mode='multiply', viral_parts=len(outputs), viral_duration=round(sum(durations),1),
                                           duration_original=round(original_duration or 0,1),duration_final=round(sum(durations),1),duration_operation='multiplicado',
                                           scene_report=scene_report,processing_preset=config.get('preset') if config else 'original')
                            else:
                                target_seconds=float(config['target']) if config else 85.0
                                path, viral_applied, viral_duration, scene_report = viral_shorten(path, self.cancel, self.library, v.id,
                                    threshold=maximum,target=target_seconds,preserve_audio=preserve_audio,minimum=minimum,
                                    preserve_scenes=preserve_scenes,include_metadata=True)
                                outputs = [Path(path)]
                                if viral_applied:
                                    state = 'Concluído'
                                    update(viral=True, viral_mode='shorten', viral_parts=1, viral_duration=round(viral_duration,1),
                                           duration_original=round(original_duration or 0,1),duration_final=round(viral_duration,1),duration_operation='encurtado',
                                           scene_report=scene_report,processing_preset=config.get('preset') if config else 'original')
                                else:
                                    update(viral=False,viral_mode='shorten',duration_original=round(original_duration or 0,1),
                                           duration_final=round(original_duration or viral_duration,1),duration_operation='faixa preservada',
                                           scene_report=scene_report,processing_preset=config.get('preset') if config else 'original')
                         except Cancelled:
                            raise
                         except Exception as processing_error:
                            if policy=='keep_original':
                                from wallace_editor import probe
                                try:
                                    kept_duration=float(probe(path)['duration'])
                                except Exception:
                                    raise processing_error
                                outputs=[Path(path)];state='Concluído'
                                update(viral=False,viral_mode=mode_for_video,duration_original=round(original_duration or kept_duration,1),
                                       duration_final=round(kept_duration,1),duration_operation='original preservado',
                                       processing_preset=config.get('preset') if config else 'original',
                                       processing_warning=str(processing_error).split('?')[0][:220])
                            elif policy=='skip':
                                update(state='Pulado',info=str(processing_error).split('?')[0][:280],duration_original=round(original_duration or 0,1))
                                return
                            else:
                                update(state='Revisão necessária',info=str(processing_error).split('?')[0][:280],
                                       duration_original=round(original_duration or 0,1),review_reason='Falha no ajuste de duração')
                                return
                    elif original_duration is not None:
                        update(duration_original=round(float(original_duration),1),duration_final=round(float(original_duration),1),duration_operation='preservado')
                    update(state=state, info=str(outputs[0]), outputs=[str(item) for item in outputs])
                    if state in ('Concluído','Já baixado') and getattr(self,'cleanup',None):
                        for output in outputs:
                            output_path=Path(output).resolve()
                            self.cleanup.track(output_path,'original' if output_path==downloaded_path else 'viral')
                except Cancelled:
                    update(state='Cancelado')
                except Exception as error:
                    update(state='Falhou', info=str(error).split('?')[0][:300])
            with ThreadPoolExecutor(max_workers=3) as pool:
                for _ in as_completed([pool.submit(one,v) for v in records]):
                    pass
            if getattr(self,'cleanup',None):
                with self.lock:
                    completed_jobs=[(job.copy(),downloaded_paths.get(video_id)) for video_id,job in self.jobs.items()]
                for job,source_path in completed_jobs:
                    if not source_path or job.get('state') not in ('Concluído','Já baixado'):
                        continue
                    outputs=[Path(path).resolve() for path in (job.get('outputs') or []) if path]
                    source=Path(source_path).resolve()
                    if outputs and all(path!=source for path in outputs):
                        self.cleanup.mark_source_eligible(source)
            with self.lock:
                self.status = 'Lote encerrado. Confira os resultados em Downloads.'
            if direct_mlabs and not self.cancel.is_set():
                # The direct route deliberately stops here: downloaded original
                # MP4s go to the mLabs pipeline without Editor/FFmpeg render.
                successful = []
                failed_downloads = 0
                with self.lock:
                    for job in self.jobs.values():
                        path = downloaded_paths.get(job['id'])
                        if job.get('state') in ('Concluído', 'Já baixado') and path and Path(path).is_file():
                            successful.append((job['id'], path))
                            job.update(state='Pronto para mLabs', info=path,
                                       render_status='skipped', render_reason='direct_mlabs')
                        else:
                            failed_downloads += 1
                pipeline = dict(auto_schedule) if isinstance(auto_schedule, dict) else None
                app_ref = getattr(self, 'app', None)
                if pipeline and app_ref:
                    try:
                        app_ref.mlabs.update_auto_pipeline(
                            pipeline['id'], 'Enviando à mLabs',
                            'Vídeos originais validados; renderização pulada.'
                        )
                        fake_render = {
                            'id': 'direct-' + secrets.token_hex(8),
                            'status': 'Concluído' if successful and not failed_downloads else 'Concluído com falhas',
                            'results': [
                                {'id': video_id, 'path': path, 'state': 'Concluído', 'validated': True}
                                for video_id, path in successful
                            ],
                        }
                        batch_ids = app_ref.mlabs.schedule_auto_pipeline(pipeline, fake_render)
                        app_ref.mlabs.update_auto_pipeline(
                            pipeline['id'], 'Na fila mLabs' if batch_ids else 'Conferir resultado',
                            (f'{len(successful)} vídeo(s) original(is) enviado(s); nenhum render foi criado.'
                             if batch_ids else
                             'Nenhum MP4 original entrou na fila da mLabs; confira o download e o acesso da conta.'),
                            batch_ids=batch_ids,
                            failure_counts={'download_failed_count': failed_downloads,
                                            'prepare_failed_count': 0,
                                            'render_failed_count': 0,
                                            'skipped_count': len(successful)},
                        )
                        with self.lock:
                            self.status = f'{len(successful)} vídeo(s) original(is) na fila da mLabs; renderização pulada.'
                    except Exception as error:
                        if pipeline:
                            try:
                                app_ref.mlabs.update_auto_pipeline(
                                    pipeline['id'], 'Conferir resultado',
                                    f'Envio direto com resultado incerto: {str(error)[:220]}',
                                    failure_counts={'download_failed_count': failed_downloads,
                                                    'prepare_failed_count': 0,
                                                    'render_failed_count': 0,
                                                    'skipped_count': len(successful)},
                                )
                            except Exception:
                                pass
                        with self.lock:
                            self.status = 'Conferir resultado do envio direto à mLabs.'
                elif pipeline:
                    try:
                        app_ref.mlabs.update_auto_pipeline(
                            pipeline['id'], 'Conferir resultado',
                            'O backend mLabs não está disponível para o envio direto.',
                        )
                    except Exception:
                        pass
                if after:
                    after([video_id for video_id, _ in successful])
                return
            if editor is not None and not self.cancel.is_set():
                paths = []
                failed_downloads = 0
                for job in self.jobs.values():
                    if job['state'] in ('Concluído','Já baixado'):
                        paths.extend(job.get('outputs') or [job['info']])
                    else:
                        failed_downloads += 1
                prepared = []
                prepare_failures = 0
                processing_by_output={}
                for path in paths:
                    try:
                        self.wait_for_task_resume(self.cancel)
                        editor.add([path], self.cancel)
                        prepared.extend(sid for sid,s in editor.sources.items() if s['path']==str(Path(path).resolve()))
                        source_job=next((job for job in self.jobs.values()
                                         if str(Path(path).resolve()) in [str(Path(item).resolve()) for item in (job.get('outputs') or [job.get('info','')]) if item]),{})
                        source_video=available.get(source_job.get('id')) if isinstance(source_job,dict) else None
                        processing_by_output[str(Path(path).resolve())]={
                            'duration_original':source_job.get('duration_original'),
                            'duration_processed':source_job.get('duration_final'),
                            'duration_operation':source_job.get('duration_operation','preservado'),
                            'processing_preset':source_job.get('processing_preset',(config or {}).get('preset','original')),
                            'scene_report':source_job.get('scene_report'),
                            'headline_override':(getattr(source_video,'headline_override','') or '').strip() if source_video else '',
                        }
                    except Cancelled:
                        raise
                    except Exception:
                        prepare_failures += 1
                        continue
                with self.lock:
                    self.editor_transfer = dict(token=secrets.token_hex(8), ids=list(dict.fromkeys(prepared)),
                                                profile=transfer_profile)
                    self.status = f'{len(prepared)} vídeo(s) levado(s) ao editor; {failed_downloads + prepare_failures} não preparado(s).'
                if prepare_profile and prepared:
                    from wallace_editor import crop_settings
                    render_profile=dict(prepare_profile)
                    if not normalized_edit_options['apply_headline']:
                        render_profile['phrase_enabled']=False
                        render_profile['headlines']=[]
                    if not normalized_edit_options['apply_template']:
                        render_profile['identity_mode']='raw_clippers'
                        render_profile['template']=None
                        render_profile.pop('template_clone',None)
                    items=[]
                    for sid in dict.fromkeys(prepared):
                        source=editor.sources.get(sid,{})
                        crop=crop_settings(dict(top=source.get('auto_crop_top',0),bottom=source.get('auto_crop_bottom',0),
                                                left=source.get('auto_crop_left',0),right=source.get('auto_crop_right',0),
                                                x=50,y=50,fit='contain'))
                        processing_report=processing_by_output.get(str(Path(source.get('path','')).resolve()),{})
                        headline_override=(processing_report.get('headline_override') or '').strip()
                        items.append(dict(id=sid,crop=crop,headline=headline_override,processing=processing_report))
                    base_folder=prepare_profile.get('folder') or base
                    export_folder=destination(base_folder,prepare_profile['handle']+'_editados')
                    pipeline=dict(auto_schedule) if isinstance(auto_schedule,dict) else None
                    # Keep the outer batch argument visible inside this worker.
                    # Assigning to ``review_context`` here shadows the captured
                    # argument and raised UnboundLocalError after every download,
                    # leaving the imported videos in the Editor without a render.
                    prepared_review_context=dict(review_context) if isinstance(review_context,dict) else None
                    tracked_pipeline=pipeline
                    failure_counts=dict(download_failed_count=failed_downloads,prepare_failed_count=prepare_failures,
                                        render_failed_count=0,skipped_count=0)
                    if pipeline:
                        pipeline.update(failure_counts)
                    if prepared_review_context and tracked_pipeline:
                        tracked_pipeline.update(failure_counts)
                        prepared_review_context['schedule_request']=tracked_pipeline
                    try:
                        render_settings=dict(config or {})
                        render_settings.update(normalized_edit_options)
                        editor.start_export(render_profile,items,export_folder,auto_schedule=pipeline,render_options=render_settings,review_context=prepared_review_context)
                    except Exception as error:
                        if tracked_pipeline:
                            updater=getattr(self,'auto_pipeline_status',None)
                            if updater:
                                updater(tracked_pipeline['id'],'Pausado',f'Não consegui iniciar a renderização: {str(error)[:180]}')
                        raise
                    with self.lock:
                        self.status=f'{len(items)} vídeo(s) na fila de exportação de {prepare_profile["handle"]}.'
                    if tracked_pipeline:
                        updater=getattr(self,'auto_pipeline_status',None)
                        if updater:
                            message=(f'{len(items)} vídeo(s) estão sendo editados e renderizados; depois aguardam seu agendamento.'
                                     if prepared_review_context else f'{len(items)} vídeo(s) estão sendo editados e renderizados automaticamente.')
                            if failed_downloads or prepare_failures:
                                message+=f' {failed_downloads} download(s) e {prepare_failures} importação(ões) falharam; os itens válidos seguem.'
                            updater(tracked_pipeline['id'],'Renderizando',message,failure_counts=failure_counts)
                elif isinstance(auto_schedule,dict):
                    updater=getattr(self,'auto_pipeline_status',None)
                    if updater:
                        tracked_pipeline=(auto_schedule if isinstance(auto_schedule,dict) else
                                          (review_context.get('schedule_request') if isinstance(review_context,dict) else None))
                        failures=[str(job.get('info') or '') for job in self.jobs.values() if job.get('state')=='Falhou']
                        detail=failures[0][:180] if failures else 'Confira os resultados em Downloads.'
                        counts=dict(download_failed_count=failed_downloads,prepare_failed_count=prepare_failures,
                                    render_failed_count=0,skipped_count=0)
                        if isinstance(tracked_pipeline,dict) and tracked_pipeline.get('id'):
                            updater(tracked_pipeline['id'],'Concluído com falhas',
                                    f'Nenhum vídeo válido foi preparado: {failed_downloads} download(s) e {prepare_failures} importação(ões) falharam. Primeiro erro: {detail}. Os outros perfis seguem normalmente.',
                                    failure_counts=counts)
            if after:
                successful=[j['id'] for j in self.jobs.values() if j['state'] in ('Concluído','Já baixado')]
                after(successful)
        self.start('Baixando vídeos', task, download_profiles=download_profiles)


def create_app(data_dir=BASE, token=None, session_cookie_name='wallace_session'):
    app = Flask(__name__, static_folder=None)
    app.config['MAX_CONTENT_LENGTH'] = 25 * 1024 * 1024
    candidate_frontend_dist = Path(data_dir).resolve() / 'frontend_dist'
    app.config['FRONTEND_DIST'] = candidate_frontend_dist if candidate_frontend_dist.is_dir() else BASE/'frontend'/'dist'
    extension_token_path = BASE / 'wallace_extension_token.txt'
    app.config['EXTENSION_TOKEN'] = extension_token_path.read_text(encoding='ascii').strip() if extension_token_path.is_file() else ''
    studio = Studio(data_dir)
    app.studio = studio
    # Keep the application reference available to background batch workers.
    # This is assigned before any request can enqueue a batch and does not
    # change the production process or its external sessions.
    studio.app = app
    token = token or secrets.token_urlsafe(32)
    app.local_token = token
    app.config['WALLACE_SESSION_COOKIE'] = session_cookie_name

    @app.before_request
    def guard():
        if request.host.split(':')[0] not in ('127.0.0.1', 'localhost'):
            return jsonify(error='Host inválido.'), 403
        if (app.config.get('RESTARTING') and request.method == 'POST' and
                request.path.startswith('/api/') and request.path != '/api/restart'):
            return jsonify(error='O Wallace Studio está parando os lotes para reiniciar.'), 503
        origin = request.headers.get('Origin')
        if request.path.startswith('/api/extension/'):
            # O import da extensão v1.6 é aceito apenas do origin de uma
            # extensão Chrome/Edge e somente no servidor local.
            if request.path in ('/api/extension/instagram/import', '/api/extension/instagram/performance'):
                if not origin or not origin.startswith('chrome-extension://'):
                    return jsonify(error='Origem da extensão inválida.'), 403
                if request.method == 'OPTIONS':
                    return '', 204
                return None
            supplied = request.headers.get('X-Wallace-Extension-Token', '')
            expected = app.config.get('EXTENSION_TOKEN', '')
            if request.method == 'OPTIONS':
                if origin and not origin.startswith('chrome-extension://'):
                    return jsonify(error='Origem da extensão inválida.'), 403
                return '', 204
            if not expected or not supplied or not secrets.compare_digest(supplied, expected):
                return jsonify(error='Extensão não autorizada.'), 403
            if origin and not origin.startswith('chrome-extension://'):
                return jsonify(error='Origem da extensão inválida.'), 403
            return None
        if origin and origin != request.host_url.rstrip('/'):
            return jsonify(error='Origem inválida.'), 403
        if request.path == '/' and secrets.compare_digest(request.args.get('launch', ''), token):
            response = redirect('/')
            response.set_cookie(app.config['WALLACE_SESSION_COOKIE'], token, httponly=True, samesite='Strict')
            return response
        if not secrets.compare_digest(request.cookies.get(app.config['WALLACE_SESSION_COOKIE'], ''), token):
            return jsonify(error='Abra o app pelo atalho Iniciar Wallace App.'), 403
        if request.method == 'POST' and request.headers.get('X-Wallace-App') != '1':
            return jsonify(error='Requisição inválida.'), 403

    @app.after_request
    def headers(response):
        origin = request.headers.get('Origin', '')
        if request.path.startswith('/api/extension/') and origin.startswith('chrome-extension://'):
            response.headers['Access-Control-Allow-Origin'] = origin
            response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
            response.headers['Access-Control-Allow-Headers'] = 'Content-Type, X-Wallace-Extension-Token'
            response.headers['Access-Control-Allow-Private-Network'] = 'true'
            response.headers['Vary'] = 'Origin'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://e-images.mlabs.com.br; media-src 'self' blob:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
        return response

    @app.errorhandler(ValueError)
    def invalid(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(OSError)
    def io_error(error):
        return jsonify(error=str(error)), 400

    @app.post('/api/restart')
    def restart_studio():
        with studio.lock:
            if app.config.get('RESTARTING'):
                return jsonify(error='O reinício já está em andamento.'), 409
            app.config['RESTARTING'] = True
            downloads=sum(1 for job in studio.jobs.values() if job.get('state') in ('Na fila','Baixando','Teste viral'))
            downloads_queued=len(studio.pending_batches)
        editor_state=app.editor.queue_state()
        render_active=sum(item.get('status')=='Renderizando' for item in editor_state)
        render_queued=sum(item.get('status')=='Na fila' for item in editor_state)
        mlabs_state=app.mlabs.state()
        report=dict(downloads=downloads,downloads_queued=downloads_queued,renders=render_active,
                    renders_queued=render_queued,mlabs_active=mlabs_state.get('running_count',0))

        def restart_after_stopping():
            studio.stop_for_restart()
            app.multi_batch.stop_for_restart()
            app.editor.stop_for_restart()
            app.mlabs.stop_for_restart()
            for name in ('podcast','scanner'):
                service=getattr(app,name,None)
                cancel=getattr(service,'cancel',None)
                if cancel:
                    cancel.set()

            def work_active():
                return (studio.restart_work_active() or app.multi_batch.restart_work_active() or
                        app.editor.restart_work_active() or app.mlabs.restart_work_active() or
                        bool(getattr(getattr(app,'podcast',None),'busy',False)) or
                        bool(getattr(getattr(app,'scanner',None),'busy',False)))

            # Give cooperative downloads, renders, searches and mLabs workers time to
            # observe their cancellation signal and persist a safe final state.
            deadline=time.monotonic()+60
            while work_active() and time.monotonic()<deadline:
                time.sleep(.25)
            if app.mlabs.restart_work_active():
                app.mlabs.force_stop_workers_for_restart()
                force_deadline=time.monotonic()+8
                while app.mlabs.restart_work_active() and time.monotonic()<force_deadline:
                    time.sleep(.25)
            with studio.lock:
                if not studio.busy:
                    studio._archive_current_batch()
            shutdown=app.config.get('SHUTDOWN')
            closed=app.config.get('SERVER_CLOSED')
            if shutdown:
                shutdown()
            if closed:
                closed.wait(15)
            command=app.config.get('RESTART_COMMAND')
            if command:
                try:
                    subprocess.Popen(command,cwd=str(BASE),stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),close_fds=True)
                except Exception as error:
                    app.config['RESTART_ERROR']=str(error)[:220]

        # Keep the coordinator alive after server.shutdown(); otherwise the main
        # thread can exit before the replacement desktop process is launched.
        threading.Thread(target=restart_after_stopping,daemon=False,name='wallace-safe-restart').start()
        return jsonify(ok=True,restarting=True,stopping=report),202

    @app.get('/api/state')
    def state():
        return jsonify(studio.state())

    @app.get('/api/activity')
    def activity():
        return jsonify(studio.activity_state(request.args.get('revision')))

    @app.post('/api/tasks/<action>')
    def control_tasks(action):
        if action not in ('pause','resume'):
            raise ValueError('Ação de tarefa inválida.')
        paused = action == 'pause'
        studio.set_tasks_paused(paused)
        if paused:
            app.editor.pause_tasks()
        app.mlabs.set_tasks_paused(paused)
        if paused:
            message='Pausa solicitada. Downloads e renderizações em andamento terminam o arquivo atual; as próximas etapas aguardam.'
        else:
            app.editor.resume_tasks()
            studio.resume_pending_batches()
            app.mlabs.dispatch_waiting()
            message='Fluxo retomado. As filas continuarão nos próximos horários livres.'
        return jsonify(ok=True,paused=paused,message=message)

    @app.get('/api/overview/state')
    def overview_state():
        editor_state=app.editor.overview_state()
        mlabs_state=app.mlabs.overview_state(editor_state['profiles'])
        performance_state=app.performance.overview_state(editor_state['profiles'])
        return jsonify(
            editor=editor_state,
            mlabs=mlabs_state['activity'],
            calendar=mlabs_state['calendar'],
            performance=performance_state,
            production_flows=app.onlypult_flow.activity_state() if getattr(app, 'onlypult_flow', None) else [],
        )

    @app.get('/api/explore/session/<session_id>')
    def explore_session_state(session_id):
        known = request.args.get('revision', '').strip()
        if known:
            try:
                current = studio.explore_session_revision(session_id)
                if str(current) == known:
                    return '', 304
            except ValueError:
                pass
        return jsonify(studio.explore_session_state(session_id))

    @app.post('/api/explore/search')
    def explore_search():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        studio.search_explore(data.get('session_id'), data.get('query'), data.get('mode', 'Palavra-chave'),
                              network=data.get('network', 'Kwai'), accumulate=bool(data.get('accumulate',False)),
                              operations=data.get('operations',5), max_videos=data.get('max_videos'))
        return jsonify(ok=True)

    @app.post('/api/explore/more')
    def explore_more():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        studio.search_explore(data.get('session_id'), '', '', append=True, max_videos=data.get('max_videos'))
        return jsonify(ok=True)

    @app.post('/api/explore/close')
    def explore_close():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        studio.close_explore_session(data.get('session_id'))
        return jsonify(ok=True)

    @app.post('/api/explore/clear-videos')
    def explore_clear_videos():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        snapshot = studio.clear_explore_videos(data.get('session_id'))
        return jsonify(ok=True, snapshot=snapshot)

    @app.post('/api/explore/control')
    def explore_control():
        data=request.get_json(silent=True) or {}
        if not isinstance(data,dict):raise ValueError('Dados inválidos.')
        studio.control_explore_search(data.get('session_id'),data.get('action'))
        return jsonify(ok=True)

    @app.post('/api/<action>')
    def action(action):
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        with studio.lock:
            safe_picker = action == 'choose-folder' or (action == 'choose-files' and data.get('kind') in ('avatar','videos'))
            if studio.busy and action not in ('cancel', 'search', 'more', 'download', 'download-priority', 'explore-search', 'explore-more') and not safe_picker:
                raise ValueError('Aguarde ou cancele a tarefa atual.')
            if studio.search_busy and action not in ('search', 'explore-search', 'explore-more', 'download-priority') and not safe_picker:
                raise ValueError('Aguarde a busca atual terminar antes de continuar.')
            if action == 'search':
                studio.search(data.get('query'), data.get('mode', 'Palavra-chave'),network=data.get('network','Kwai'))
            elif action == 'import':
                links = extract_links(data.get('text', ''))
                if not links:
                    raise ValueError('Cole pelo menos um link público do Kwai.')
                if len(links) > 100:
                    raise ValueError('Importe no máximo 100 links por rodada.')
                studio.cancel.clear()
                studio.busy = True
                studio.operation = 'import'
                studio.error = ''
                studio.status = f'Resolvendo {len(links)} link(s) público(s) do Kwai…'
                def resolve_imports():
                    client = KwaiClient(studio.cancel)
                    resolved = []
                    failures = []
                    try:
                        for link in links:
                            try:
                                video = client.resolve(link)
                                resolved.append(video)
                            except Cancelled:
                                raise
                            except Exception as error:
                                failures.append((link, str(error)[:180]))
                    except Cancelled:
                        with studio.lock:
                            studio.status = 'Importação cancelada; os itens resolvidos foram preservados.'
                    finally:
                        client.session.close()
                    with studio.lock:
                        for video in resolved:
                            studio.records[video.id] = video
                        studio.current = [video.id for video in resolved]
                        studio.context = dict(query='Links importados', mode='Importar links', network='Kwai')
                        studio.source = 'Links públicos do Kwai · metadados resolvidos'
                        if failures:
                            studio.status = f'{len(resolved)} vídeos carregados; {len(failures)} links indisponíveis.'
                            studio.error = '; '.join(f'{link}: {reason}' for link, reason in failures[:5])
                        elif not resolved:
                            studio.status = 'Nenhum vídeo pôde ser resolvido.'
                        else:
                            studio.status = f'{len(resolved)} vídeos carregados dos links informados.'
                        studio.busy = False
                        studio.operation = ''
                threading.Thread(target=resolve_imports, daemon=True, name='wallace-kwai-link-import').start()
            elif action == 'more':
                studio.search('', '', True)
            elif action == 'library':
                studio.current = list(studio.current)
                studio.context, studio.more = None, False
                studio.source = 'Resultados desta sessão · não são guardados ao encerrar'
            elif action == 'download':
                studio.enqueue_batch(
                    data.get('ids'), data.get('base') or studio.settings['pasta'], data.get('name', ''),
                    app.editor if data.get('to_editor') else None,
                    search_context=data.get('search_context') or studio.context,
                )
            elif action == 'download-priority':
                result=studio.prioritize_pending_batch(data.get('queue_id'))
                return jsonify(result)
            elif action == 'retry':
                studio.batch([j['id'] for j in studio.jobs.values() if j['state'] in ('Falhou','Cancelado')], studio.batch_folder, '')
            elif action == 'cancel':
                studio.cancel.set()
                for worker in studio.parallel_download_workers.values():
                    worker.cancel.set()
                studio.status = 'Cancelando… aguardando solicitações em andamento.'
            elif action == 'settings':
                folder = data.get('pasta', studio.settings['pasta'])
                if not isinstance(folder, str) or not folder.strip():
                    raise ValueError('Escolha uma pasta válida.')
                niches = data.get('nichos', studio.settings['nichos'])
                if not isinstance(niches, list) or len(niches) > 200 or any(not isinstance(n,str) or not n.strip() or len(n)>200 for n in niches):
                    raise ValueError('Lista de termos inválida.')
                cookies_file = data.get('instagram_cookies_file', studio.settings.get('instagram_cookies_file',''))
                if not isinstance(cookies_file, str):
                    raise ValueError('Arquivo de cookies inválido.')
                cookies_file = cookies_file.strip()
                if cookies_file and (Path(cookies_file).suffix.lower() != '.txt' or not Path(cookies_file).is_file()):
                    raise ValueError('Selecione um cookies.txt válido.')
                settings = dict(studio.settings, pasta=str(destination(folder)), nichos=list(dict.fromkeys(niches)), instagram_cookies_file=cookies_file)
                temp = studio.settings_path.with_suffix('.tmp')
                temp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding='utf-8')
                temp.replace(studio.settings_path)
                studio.settings = settings
            elif action == 'provider':
                studio.provider = None
                raise ValueError('O modo atual é 100% gratuito. Nenhuma API paga foi ativada.')
            elif action in ('choose-folder','choose-files'):
                try:
                    python = str(Path(sys.executable).with_name('python.exe')) if os.name == 'nt' else sys.executable
                    kind = data.get('kind','videos') if action=='choose-files' else 'folder'
                    if kind not in ('folder','videos','avatar','cookies'): raise ValueError('Seletor inválido.')
                    result = subprocess.run([python, '-X', 'utf8', str(BASE/'wallace_folder_picker.py'), studio.settings['pasta'],kind], capture_output=True, text=True, encoding='utf-8', timeout=180, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                except subprocess.TimeoutExpired:
                    raise ValueError('O seletor expirou. Tente novamente ou digite o caminho da pasta.')
                if result.returncode:
                    raise ValueError('Não foi possível abrir o seletor. Digite o caminho da pasta.')
                return jsonify(paths=json.loads(result.stdout)) if action=='choose-files' else jsonify(folder=result.stdout.strip())
            elif action == 'open-folder':
                folder = Path(studio.batch_folder or studio.settings['pasta'])
                folder.mkdir(parents=True, exist_ok=True)
                os.startfile(str(folder))
            elif action == 'quit':
                shutdown = app.config.get('SHUTDOWN')
                if shutdown:
                    threading.Timer(.3, shutdown).start()
            else:
                return jsonify(error='Ação não encontrada.'), 404
        return jsonify(ok=True)

    @app.get('/api/cover/<vid>')
    def cover(vid):
        with studio.lock:
            v = studio.records.get(vid)
            urls = tuple(v.covers) if v else ()
            cached = studio.covers.get(urls)
        if not urls:
            return '', 404
        if cached is None:
            with studio.cover_slots:
                picture = fetch_cover(urls, threading.Event(), size=(420, 560))
            if picture is None:
                return '', 404
            output = BytesIO()
            picture.save(output, format='JPEG', quality=90)
            cached = output.getvalue()
            with studio.lock:
                studio.covers[urls] = cached
                while len(studio.covers) > 256:
                    studio.covers.popitem(last=False)
        return Response(cached, mimetype='image/jpeg')

    @app.get('/')
    def index():
        return send_from_directory(app.config['FRONTEND_DIST'],'index.html')

    @app.get('/assets/<path:name>')
    def assets(name):
        return send_from_directory(Path(app.config['FRONTEND_DIST'])/'assets',name)

    register_editor(app,studio)
    from wallace_scene_cutter import register_scene_cutter
    register_scene_cutter(app,studio)
    from wallace_mlabs import register_mlabs
    register_mlabs(app,studio)
    from wallace_cleanup import register_cleanup
    register_cleanup(app,studio)
    from wallace_baskets import register_baskets
    register_baskets(app,studio)
    from wallace_kwai_mining import register_kwai_mining
    register_kwai_mining(app,studio)
    from wallace_onlypult_flow import register_onlypult_flow
    register_onlypult_flow(app,studio)
    from wallace_multibatch import register_multi_batch
    register_multi_batch(app,studio)
    from wallace_extension import register_extension
    register_extension(app,studio)
    from wallace_facebook_collector import register_facebook_collector
    register_facebook_collector(app,studio)
    from wallace_tiktok_collector import register_tiktok_collector
    register_tiktok_collector(app,studio)
    register_hover(app,studio)
    register_radar(app,studio)
    register_scanner(app,studio)
    register_commercial(app,studio)
    register_ads(app,studio)
    from wallace_performance import register_performance
    register_performance(app,studio)
    register_google_sync(app,studio)
    from wallace_instagram_reels_monitor import register_instagram_reels_monitor
    register_instagram_reels_monitor(app,studio)
    return app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', default=str(BASE))
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--reuse-session', action='store_true')
    args = parser.parse_args()
    root = Path(args.data_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    session_cookie_name = _session_cookie_name(root)
    runtime = root/'wallace_runtime.json'
    if not args.no_browser:
        try:
            import urllib.request
            saved = json.loads(runtime.read_text(encoding='utf-8'))
            port = int(saved['port'])
            req = urllib.request.Request(f'http://127.0.0.1:{port}/api/state', headers={'Cookie':session_cookie_name+'='+saved['token']})
            with urllib.request.urlopen(req, timeout=2) as response:
                if response.status == 200:
                    webbrowser.open(f'http://127.0.0.1:{port}/?launch='+saved['token'])
                    return
        except Exception:
            pass
    session_token = None
    if args.reuse_session:
        try:
            previous = json.loads(runtime.read_text(encoding='utf-8'))
            candidate = previous.get('token') if isinstance(previous, dict) else None
            if isinstance(candidate, str) and len(candidate) >= 32:
                session_token = candidate
        except (OSError, ValueError, TypeError):
            pass
    app = create_app(root, token=session_token, session_cookie_name=session_cookie_name)
    try:
        server = make_server('127.0.0.1', args.port, app, threaded=True)
    except SystemExit:
        server = make_server('127.0.0.1', 0, app, threaded=True)
    port = server.server_port
    closed=threading.Event()
    app.config['SHUTDOWN'] = server.shutdown
    app.config['SERVER_CLOSED'] = closed
    app.config['RESTART_COMMAND'] = [
        sys.executable,str(BASE/'desktop.py'),'--data-dir',str(root),
        '--port',str(port),'--reuse-session',
    ]
    runtime.write_text(json.dumps(dict(port=port, token=app.local_token)), encoding='utf-8')
    if not args.no_browser:
        webbrowser.open(f'http://127.0.0.1:{port}/?launch='+app.local_token)
    print(f'Wallace Studio: http://127.0.0.1:{port}/', flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        closed.set()


if __name__ == '__main__':
    main()
