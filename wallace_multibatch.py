"""Multi-profile search, review and automatic publishing pipeline."""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from flask import jsonify, request

from wallace_core import KwaiClient, Video


def playable_candidates(videos, target):
    selected=[video for video in videos if video.media][:target]
    if not selected:
        raise ValueError('A busca mostrou vídeos, mas nenhum tinha MP4 disponível para baixar. Tente uma palavra-chave mais específica.')
    return selected


class MultiBatch:
    def __init__(self, app, studio):
        self.app = app
        self.studio = studio
        self.mlabs = app.mlabs
        self.file = Path(studio.root) / 'studio_multi_batches.sqlite3'
        self.lock = threading.RLock()
        self.cancellations: dict[str, threading.Event] = {}
        self.workers: dict[str, threading.Thread] = {}
        with self.db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS plans(
                id TEXT PRIMARY KEY,status TEXT NOT NULL,config TEXT NOT NULL,rows TEXT NOT NULL,
                error TEXT NOT NULL DEFAULT '',created TEXT NOT NULL,updated TEXT NOT NULL)''')
            # Search workers live only in this process. A restart cannot resume
            # an unfinished search; expose that fact instead of showing a spinner forever.
            pending=db.execute("SELECT id,rows FROM plans WHERE status='Planejando'").fetchall()
            for record in pending:
                rows=json.loads(record['rows'])
                for row in rows:
                    if row.get('status') not in ('Pronto','Falhou'):
                        row.update(status='Falhou',error='A busca foi interrompida pelo reinício do Studio. Crie um novo plano.',
                                   message='A busca foi interrompida pelo reinício do Studio.')
                db.execute("UPDATE plans SET status='Falhou',rows=?,error=?,updated=? WHERE id=?",(
                    json.dumps(rows,ensure_ascii=False),'A busca foi interrompida pelo reinício do Studio.',
                    datetime.now().isoformat(timespec='seconds'),record['id']))
            started=db.execute("SELECT id,rows FROM plans WHERE status IN ('Processando downloads e edição','Agendando')").fetchall()
            for record in started:
                rows=json.loads(record['rows'])
                changed=False
                for row in rows:
                    if row.get('included') and not row.get('pipeline_id'):
                        row['pipeline_status']='Pausado'
                        row['pipeline_message']='O Studio reiniciou antes de colocar este perfil na fila. Confira os lotes existentes antes de tentar novamente.'
                        changed=True
                if changed:
                    db.execute('UPDATE plans SET rows=?,updated=? WHERE id=?',(
                        json.dumps(rows,ensure_ascii=False),datetime.now().isoformat(timespec='seconds'),record['id']))

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.file, timeout=20)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _clean_text(value, maximum=200):
        return value.strip() if isinstance(value, str) and len(value.strip()) <= maximum else ''

    def _save(self, plan_id, status=None, config=None, rows=None, error=None):
        with self.lock, self.db() as db:
            current = db.execute('SELECT * FROM plans WHERE id=?', (plan_id,)).fetchone()
            if not current:
                return
            db.execute('UPDATE plans SET status=?,config=?,rows=?,error=?,updated=? WHERE id=?', (
                status if status is not None else current['status'],
                json.dumps(config, ensure_ascii=False) if config is not None else current['config'],
                json.dumps(rows, ensure_ascii=False) if rows is not None else current['rows'],
                error if error is not None else current['error'],
                datetime.now().isoformat(timespec='seconds'), plan_id,
            ))

    def _read(self, plan_id):
        with self.db() as db:
            row = db.execute('SELECT * FROM plans WHERE id=?', (plan_id,)).fetchone()
        if not row:
            raise ValueError('Este lote não foi encontrado.')
        return dict(id=row['id'], status=row['status'], config=json.loads(row['config']),
                    rows=json.loads(row['rows']), error=row['error'], created=row['created'], updated=row['updated'])

    def list_plans(self, limit=30):
        """Return durable plan summaries; never expose candidate media or account data."""
        with self.db() as db:
            records=db.execute(
                'SELECT id,status,config,rows,created,updated FROM plans ORDER BY created DESC LIMIT ?',
                (max(1,min(int(limit),100)),),
            ).fetchall()
        summaries=[]
        for record in records:
            live=self.state(record['id']) if json.loads(record['config']).get('started') and record['status'] not in ('Concluído','Concluído com falhas','Falhou') else None
            rows=live['rows'] if live else json.loads(record['rows'])
            config=json.loads(record['config'])
            summaries.append(dict(
                id=record['id'],status=live['status'] if live else record['status'],created=record['created'],updated=record['updated'],
                started=bool(config.get('started')),profiles=len(rows),
                videos=sum(len(row.get('selected_ids') or []) for row in rows if row.get('included',True)),
                handles=[row.get('handle') or row.get('name') or '' for row in rows],
            ))
        return summaries

    def _profile_by_id(self, profile_id):
        return next((p for p in self.app.editor.profiles() if p.get('id') == profile_id and not p.get('archived')), None)

    def _search(self, query, cancel, results_limit=50):
        client = KwaiClient(cancel)
        found = {}
        cursor = None
        try:
            for _ in range(max(1,min(5,(results_limit+19)//20))):
                client.check()
                page = client.search_page(query, 'Palavra-chave', cursor, 20)
                for video in page.videos:
                    found.setdefault(video.id, video)
                if not page.has_more or len(found) >= results_limit or page.cursor == cursor:
                    break
                cursor = page.cursor
        finally:
            client.session.close()
        return sorted(found.values(), key=lambda v: (v.views is not None, v.views or -1, v.published or 0), reverse=True)[:results_limit]

    @staticmethod
    def filter_candidates(videos, config, timestamp=None):
        # Only observed source metadata. Missing duration/views/date are excluded
        # only when the corresponding filter is explicitly enabled.
        import time
        now=time.time() if timestamp is None else timestamp
        max_duration=config.get('max_duration_seconds',0)
        min_views=config.get('min_views',0)
        age_days=config.get('age_days',0)
        cutoff=now-age_days*86400 if age_days else None
        chosen=[]
        for video in videos:
            duration=video.duration
            if max_duration and (duration is None or duration<=0 or duration>max_duration):
                continue
            if min_views and (video.views is None or video.views<min_views):
                continue
            if cutoff is not None and (video.published is None or video.published<cutoff or video.published>now+300):
                continue
            chosen.append(video)
        sort_key=config.get('sort','views')
        if sort_key=='published':
            key=lambda v:(v.published is not None,v.published or -1,v.views or -1)
        elif sort_key=='likes':
            key=lambda v:(v.likes is not None,v.likes or -1,v.views or -1)
        else:
            key=lambda v:(v.views is not None,v.views or -1,v.published or -1)
        return sorted(chosen,key=key,reverse=True)

    def _schedule_preview(self, account, count, config):
        daily_limit = 10 if config['cadence'] == 'daynight' else 5
        tomorrow = (datetime.now() + timedelta(days=1)).date().isoformat()
        if config['cadence'] == 'daynight':
            template = [f'{tomorrow}T09:00'] * 5 + [f'{tomorrow}T21:00'] * 5
        else:
            template = [f'{tomorrow}T09:00'] * 5
        with self.mlabs.db() as db:
            reserved = self.mlabs._reserved_by_day(db, account)
        slots = self.mlabs._expand_schedule(count, template, 'scheduled', reserved, daily_limit)
        return slots

    def _build_row(self, plan_id, row_index, row, config, cancel):
        try:
            profile = self._profile_by_id(row['profile'])
            if not profile:
                raise ValueError('Este perfil não está mais ativo no Editor.')
            account = self.mlabs.binding(profile['id'])
            with self.mlabs.db() as db:
                blocked = self.mlabs.access_block_reason(db, account)
            if blocked:
                raise ValueError(blocked)
            self._update_row(plan_id, row_index, status='Verificando agenda da mLabs', message='Usando a sincronização recente ou atualizando a agenda real.')
            self.mlabs.ensure_calendar_fresh(profile['id'], months=3)
            cancel.wait(0)
            if cancel.is_set():
                raise ValueError('Busca cancelada.')
            self._update_row(plan_id, row_index, status='Buscando vídeos', message=f"Buscando até {config['results_limit']} resultados com filtros reais.")
            videos = self._search(row['query'], cancel, config['results_limit'])
            if not videos:
                raise ValueError('Nenhum vídeo público encontrado para este termo.')
            matching = self.filter_candidates(videos, config)
            if not matching:
                raise ValueError(f"Nenhum dos {len(videos)} vídeos encontrados atende aos filtros de duração, views e data. Amplie os filtros.")
            # Keyword results can include cards without a playable MP4. Those
            # used to pass planning, then fail every download and pause the profile.
            target = config['days'] * (10 if config['cadence'] == 'daynight' else 5)
            selected = playable_candidates(matching, target)
            slots = self._schedule_preview(account, len(selected), config)
            value = dict(
                status='Pronto', message=f'{len(selected)} vídeo(s) com MP4 escolhidos entre {len(matching)} compatíveis de {len(videos)} resultados.',
                found=len(videos), matched=len(matching), selected_ids=[v.id for v in selected],
                candidates=[asdict(v) for v in selected], planned_slots=slots,
                planned_days=list(dict.fromkeys(value[:10] for value in slots)),
                handle=profile.get('handle') or row.get('handle') or '', name=profile.get('name') or '',
                account=account,
            )
            self._update_row(plan_id, row_index, **value)
        except Exception as error:
            self._update_row(plan_id, row_index, status='Falhou', message=str(error).split('?')[0][:260], error=str(error).split('?')[0][:260])

    def _update_row(self, plan_id, row_index, **changes):
        with self.lock:
            plan = self._read(plan_id)
            rows = plan['rows']
            rows[row_index].update(changes)
            done = all(item.get('status') in ('Pronto', 'Falhou') for item in rows)
            ready = sum(item.get('status') == 'Pronto' for item in rows)
            status = ('Pronto' if ready == len(rows) else 'Pronto com falhas') if done and ready else ('Falhou' if done else 'Planejando')
            error = f'{len(rows)-ready} perfil(is) não ficaram prontos.' if done and ready < len(rows) else ''
            self._save(plan_id, status=status, rows=rows, error=error)

    def create(self, data):
        if self.studio.tasks_paused:
            raise ValueError('As tarefas estão pausadas. Retome o fluxo antes de iniciar uma nova busca multi-perfil.')
        entries = data.get('rows')
        days = data.get('days', 2)
        cadence = data.get('cadence', 'standard')
        max_size_mb = data.get('max_size_mb', 300)
        max_duration_seconds=data.get('max_duration_seconds',0)
        min_views=data.get('min_views',0)
        age_days=data.get('age_days',0)
        results_limit=data.get('results_limit',50)
        sort=data.get('sort','views')
        if not isinstance(entries, list) or not entries:
            raise ValueError('Adicione ao menos um perfil ao lote.')
        if isinstance(days, bool) or not isinstance(days, int) or days not in (1, 2, 3):
            raise ValueError('Escolha de 1 a 3 dias para preencher.')
        if cadence not in ('standard', 'daynight'):
            raise ValueError('Escolha uma frequência válida.')
        if isinstance(max_size_mb, bool) or not isinstance(max_size_mb, int) or not 1 <= max_size_mb <= 300:
            raise ValueError('Escolha um tamanho máximo entre 1 e 300 MB.')
        if type(max_duration_seconds) is not int or not 0<=max_duration_seconds<=1800:
            raise ValueError('Duração máxima inválida (0 ou 1–1800 segundos).')
        if type(min_views) is not int or not 0<=min_views<=100000000000:
            raise ValueError('Views mínimas inválidas.')
        if type(age_days) is not int or age_days not in (0,1,7,30):
            raise ValueError('Período de publicação inválido.')
        if type(results_limit) is not int or results_limit not in (20,50,100):
            raise ValueError('Quantidade de resultados inválida.')
        if sort not in ('views','published','likes'):
            raise ValueError('Ordenação inválida.')
        profiles = {p['id']: p for p in self.app.editor.profiles() if not p.get('archived')}
        rows = []
        seen_profiles, seen_accounts = set(), set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError('Confira cada perfil e sua palavra-chave.')
            profile_id = self._clean_text(entry.get('profile'), 100)
            query = self._clean_text(entry.get('query'), 200)
            profile = profiles.get(profile_id)
            if not profile or not query:
                raise ValueError('Cada linha precisa de um perfil ativo e uma palavra-chave.')
            if profile_id in seen_profiles:
                raise ValueError('Cada perfil pode aparecer uma única vez neste lote.')
            seen_profiles.add(profile_id)
            try:
                account = self.mlabs.binding(profile_id)
            except ValueError:
                account = ''
            if account and account in seen_accounts:
                raise ValueError('Dois perfis escolhidos usam a mesma conta mLabs. Escolha contas diferentes para não misturar agendas.')
            if account:
                seen_accounts.add(account)
            rows.append(dict(profile=profile_id, handle=profile.get('handle') or '', name=profile.get('name') or '',
                             query=query, status='Aguardando agenda', message='', error='', found=0,
                             selected_ids=[], candidates=[], planned_slots=[], planned_days=[], include=True))
        plan_id = secrets.token_hex(16)
        config = dict(days=days, cadence=cadence, max_size_mb=max_size_mb,
                      results_limit=results_limit,max_duration_seconds=max_duration_seconds,
                      min_views=min_views,age_days=age_days,sort=sort,
                      network='Kwai', mode='Palavra-chave', started=False)
        now = datetime.now().isoformat(timespec='seconds')
        with self.lock, self.db() as db:
            db.execute('INSERT INTO plans VALUES(?,?,?,?,?,?,?)',
                       (plan_id, 'Planejando', json.dumps(config), json.dumps(rows, ensure_ascii=False), '', now, now))
            cancel = threading.Event()
            self.cancellations[plan_id] = cancel
        def run():
            try:
                workers = min(3, len(rows))
                with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='studio-multi-search') as pool:
                    futures = [pool.submit(self._build_row, plan_id, index, row, config, cancel) for index, row in enumerate(rows)]
                    for future in as_completed(futures):
                        try:
                            future.result()
                        except Exception:
                            pass
            finally:
                with self.lock:
                    self.workers.pop(plan_id, None)
                    self.cancellations.pop(plan_id, None)
        worker=threading.Thread(target=run, daemon=True, name='studio-multi-plan')
        with self.lock:
            self.workers[plan_id]=worker
        worker.start()
        return plan_id

    def stop_for_restart(self):
        with self.lock:
            for cancel in self.cancellations.values():
                cancel.set()
            return len(self.workers)

    def restart_work_active(self):
        with self.lock:
            return any(worker.is_alive() for worker in self.workers.values())

    def state(self, plan_id):
        plan = self._read(plan_id)
        config = plan['config']
        if config.get('started'):
            ids = {row.get('pipeline_id') for row in plan['rows'] if row.get('pipeline_id')}
            jobs = {job['id']: job for job in self.mlabs.auto_pipeline_state(ids)}
            rows = plan['rows']
            for row in rows:
                job = jobs.get(row.get('pipeline_id'))
                if job:
                    row['pipeline_status'] = job['status']
                    row['pipeline_message'] = job['message']
                elif row.get('included') and row.get('pipeline_id'):
                    row['pipeline_status'] = 'Pausado'
                    row['pipeline_message'] = 'O trabalho não foi encontrado no histórico local. Confira a mLabs antes de reenviar.'
            active = [
                jobs.get(row.get('pipeline_id')) or {'status': row.get('pipeline_status')}
                for row in rows if row.get('included')
            ]
            active = [job for job in active if job and job.get('status')]
            terminal = {'Concluído', 'Concluído com falhas', 'Pausado', 'Falhou'}
            if active and all(job['status'] in terminal for job in active):
                if all(job['status'] == 'Concluído' for job in active):
                    status = 'Concluído'
                elif any(job['status'] in ('Concluído', 'Concluído com falhas') for job in active):
                    status = 'Concluído com falhas'
                else:
                    status = 'Concluído com falhas'
                self._save(plan_id, status=status, rows=rows)
                plan['status'] = status
            else:
                scheduled_states = ('Na fila mLabs', 'Enviando à mLabs', 'Concluído', 'Concluído com falhas')
                all_scheduled = bool(active) and all(job['status'] in scheduled_states for job in active)
                plan['status'] = 'Agendando' if all_scheduled else 'Processando downloads e edição'
                self._save(plan_id, status=plan['status'], rows=rows)
            plan['rows'] = rows
        # Media URLs and local download paths are intentionally excluded from this response.
        safe_rows = []
        for row in plan['rows']:
            safe = {key: value for key, value in row.items() if key not in ('account', 'candidates')}
            safe['candidates'] = [dict(id=v['id'], title=v.get('title') or 'Vídeo sem título', author=v.get('author') or '',
                                       views=v.get('views'), duration=v.get('duration'), published=v.get('published'),
                                       cover=bool(v.get('covers')),headline_override=v.get('headline_override') or '') for v in row.get('candidates', [])]
            safe_rows.append(safe)
        plan['rows'] = safe_rows
        return plan

    @staticmethod
    def _apply_headlines(rows, config, data):
        if not isinstance(data, dict) or type(data.get('enabled')) is not bool:
            raise ValueError('Confira a opção de headlines por vídeo antes de continuar.')
        enabled=data['enabled']
        ready_rows=[row for row in rows if row.get('status')=='Pronto']
        expected={(str(row.get('profile') or ''),str(candidate.get('id') or '')) for row in ready_rows for candidate in row.get('candidates',[])}
        supplied=data.get('items',[])
        if not isinstance(supplied,list):
            raise ValueError('A lista de headlines do lote é inválida.')
        headlines={}
        for item in supplied:
            if not isinstance(item,dict):
                raise ValueError('Confira as headlines individuais deste lote.')
            profile_id=item.get('profile')
            video_id=item.get('id')
            text=item.get('text')
            if not isinstance(profile_id,str) or not isinstance(video_id,str):
                raise ValueError('Uma headline aponta para um vídeo fora deste lote ou está duplicada.')
            key=(profile_id,video_id)
            if key not in expected or key in headlines:
                raise ValueError('Uma headline aponta para um vídeo fora deste lote ou está duplicada.')
            if not isinstance(text,str) or not text.strip() or len(text.strip())>280:
                raise ValueError('Cada headline deve ter de 1 a 280 caracteres.')
            headlines[key]=text.strip()
        if enabled and set(headlines)!=expected:
            raise ValueError('Preencha uma headline para cada vídeo selecionado antes de iniciar.')
        if enabled and len({text.casefold() for text in headlines.values()})!=len(headlines):
            raise ValueError('Há headlines repetidas. Diferencie cada vídeo antes de iniciar.')
        for row in rows:
            if row.get('status')!='Pronto':
                continue
            for candidate in row.get('candidates',[]):
                candidate['headline_override']=headlines.get((str(row.get('profile') or ''),str(candidate.get('id') or '')),'') if enabled else ''
        config['headlines_enabled']=enabled

    def save_headlines(self, plan_id, data):
        with self.lock:
            plan=self._read(plan_id)
            if plan['config'].get('started') or plan['status'] not in ('Pronto','Pronto com falhas'):
                raise ValueError('As headlines só podem ser ajustadas antes de iniciar o lote.')
            config=dict(plan['config'])
            rows=plan['rows']
            self._apply_headlines(rows,config,data)
            self._save(plan_id,config=config,rows=rows)
        return self.state(plan_id)

    def start(self, plan_id, include_profiles, headline_data=None, edit_options=None):
        if not isinstance(include_profiles, list) or not include_profiles or any(not isinstance(pid, str) for pid in include_profiles):
            raise ValueError('Marque ao menos um perfil pronto para iniciar o lote.')
        # Claim the plan before doing any enqueue work. The browser can retry a
        # POST after a slow response, and two requests could otherwise both
        # observe started=False and enqueue duplicate downloads/publications.
        # Use the same lock as save_headlines so its edits cannot race this claim.
        with self.lock:
            plan = self._read(plan_id)
            if plan['config'].get('started'):
                already_started = True
            else:
                already_started = False
                if self.studio.tasks_paused:
                    raise ValueError('As tarefas estão pausadas. Retome o fluxo antes de iniciar o lote multi-perfil.')
                if plan['status'] not in ('Pronto', 'Pronto com falhas'):
                    raise ValueError('A busca e a conferência das agendas ainda não terminaram.')
                wanted = set(include_profiles)
                ready = [row for row in plan['rows'] if row.get('status') == 'Pronto']
                if wanted - {row['profile'] for row in ready}:
                    raise ValueError('Um dos perfis selecionados não está pronto para este lote.')
                if self.studio.search_busy or (self.studio.busy and self.studio.operation != 'Baixando vídeos'):
                    raise ValueError('O Studio está em outra tarefa. Aguarde ela terminar; o lote não foi iniciado.')
                if headline_data is not None:
                    self._apply_headlines(plan['rows'],plan['config'],headline_data)
                config = dict(plan['config'], started=True, started_at=datetime.now().isoformat(timespec='seconds'))
                rows = plan['rows']
                by_profile = {row['profile']: row for row in rows}
                for profile_id in wanted:
                    by_profile[profile_id]['included'] = True
                    by_profile[profile_id]['pipeline_status'] = 'Iniciando'
                    by_profile[profile_id]['pipeline_message'] = 'Preparando a entrada deste perfil na fila de downloads.'
                for row in rows:
                    if row.get('status') == 'Pronto' and row['profile'] not in wanted:
                        row['included'] = False
                # Persist the idempotency flag and selected profiles atomically
                # before registering any external pipeline or download task.
                self._save(plan_id, status='Processando downloads e edição', config=config, rows=rows)
        if already_started:
            return self.state(plan_id)
        try:
            from wallace_editor import normalize_edit_options
            normalized_edit_options = normalize_edit_options(edit_options)
        except ValueError as exc:
            raise ValueError(str(exc))
        errors = []
        for row in rows:
            if not row.get('included'):
                continue
            profile = self._profile_by_id(row['profile'])
            pipeline_id = row.get('pipeline_id') or secrets.token_hex(16)
            row['pipeline_id'] = pipeline_id
            self._save(plan_id, rows=rows)
            try:
                if not profile:
                    raise ValueError('O perfil foi arquivado antes do início.')
                account = self.mlabs.binding(profile['id'])
                with self.mlabs.db() as db:
                    blocked = self.mlabs.access_block_reason(db, account)
                if blocked:
                    raise ValueError(blocked)
                videos = [Video(**value) for value in row.get('candidates', [])]
                if not videos:
                    raise ValueError('Nenhum vídeo foi selecionado para este perfil.')
                self.mlabs.register_auto_pipeline(pipeline_id, profile, f'Busca “{row["query"]}” · {len(videos)} vídeos · lote multi-perfil.')
                variant = 'daynight' if config['cadence'] == 'daynight' else 'standard'
                auto_schedule = dict(id=pipeline_id, profile=profile['id'], delivery_mode='schedule',
                                     schedule_variant=variant, days=config['days'],
                                     caption='', max_size_mb=config.get('max_size_mb', 300))
                folder = profile.get('folder') or self.studio.settings['pasta']
                self.studio.enqueue_batch(
                    [video.id for video in videos], folder, profile['handle'], self.app.editor,
                    videos=videos, prepare_profile=profile, transfer_profile=profile['id'],
                    origin='multi_profile', profile_target=profile.get('handle') or '',
                    search_context=dict(query=profile.get('handle') or '', mode='Perfil', network='Kwai'),
                    auto_schedule=auto_schedule, download_profiles=['destination:' + profile['id']],
                    edit_options=normalized_edit_options,
                )
                row['pipeline_message'] = 'Na fila de downloads, edição e renderização.'
            except Exception as error:
                message = str(error).split('?')[0][:240]
                row['pipeline_status'] = 'Pausado'
                row['pipeline_message'] = message
                self.mlabs.register_auto_pipeline(pipeline_id, profile or {'id': row['profile'], 'handle': row.get('handle','')}, message)
                self.mlabs.update_auto_pipeline(pipeline_id, 'Pausado', message)
                errors.append(f'@{row.get("handle") or row["profile"]}: {message}')
        self._save(plan_id, rows=rows, error='\n'.join(errors))
        return self.state(plan_id)


def register_multi_batch(app, studio):
    service = MultiBatch(app, studio)
    app.multi_batch = service

    @app.get('/api/multi-batch/health')
    def multi_batch_health():
        return jsonify(available=True)

    @app.get('/api/multi-batch')
    def list_multi_batches():
        return jsonify(plans=service.list_plans())

    @app.post('/api/multi-batch/plan')
    def plan_multi_batch():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        return jsonify(id=service.create(data))

    @app.get('/api/multi-batch/<plan_id>')
    def get_multi_batch(plan_id):
        return jsonify(service.state(plan_id))

    @app.post('/api/multi-batch/<plan_id>/headlines')
    def save_multi_batch_headlines(plan_id):
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        return jsonify(service.save_headlines(plan_id,data))

    @app.post('/api/multi-batch/<plan_id>/start')
    def start_multi_batch(plan_id):
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        return jsonify(service.start(plan_id, data.get('profiles'),data.get('headlines'),data.get('edit_options')))
