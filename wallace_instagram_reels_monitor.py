"""Instagram Reels monitoring backed by Wallace Studio's existing stores."""
from __future__ import annotations

import json
import hashlib
from datetime import datetime, date
from flask import jsonify, request


TERMINAL_PIPELINES = {'Concluído', 'Concluído com falhas', 'Falhou', 'Pausado'}


def _auto_pipelines_readonly(mlabs, pipeline_ids):
    """Derive current pipeline status from durable rows without writing during a GET."""
    ids = list(dict.fromkeys(str(value) for value in pipeline_ids if value))
    if not ids:
        return []
    columns = ('id,profile,handle,status,message,batch_ids,skipped_count,download_failed_count,'
               'prepare_failed_count,render_failed_count,created,updated,network,daily_limit')
    # Do not wait for the publisher's process-wide lock here. The scheduler can
    # hold it while refreshing a remote calendar; monitoring is read-only and
    # must remain responsive during that work. SQLite provides the required
    # cross-thread coordination for this short read transaction.
    with mlabs.db() as db:
        rows = []
        for offset in range(0, len(ids), 400):
            part = ids[offset:offset + 400]
            marks = ','.join('?' for _ in part)
            rows.extend(db.execute(f'SELECT {columns} FROM auto_pipelines WHERE id IN ({marks})', part).fetchall())
        decoded = []
        all_batch_ids = []
        for row in rows:
            try:
                batch_ids = json.loads(row['batch_ids'] or '[]')
            except (TypeError, ValueError):
                batch_ids = []
            batch_ids = [str(value) for value in batch_ids if value] if isinstance(batch_ids, list) else []
            decoded.append((row, batch_ids))
            all_batch_ids.extend(batch_ids)
        batch_states = {}
        all_batch_ids = list(dict.fromkeys(all_batch_ids))
        for offset in range(0, len(all_batch_ids), 400):
            part = all_batch_ids[offset:offset + 400]
            marks = ','.join('?' for _ in part)
            batch_states.update({str(batch['id']):str(batch['status'] or '') for batch in db.execute(
                f'SELECT id,status FROM batches WHERE id IN ({marks})', part).fetchall()})
        out = []
        for row, batch_ids in decoded:
            status, message = row['status'], row['message']
            if batch_ids and status in ('Na fila mLabs', 'Enviando à mLabs'):
                if any(batch_id not in batch_states for batch_id in batch_ids):
                    status = 'Pausado'
                    message = 'O lote vinculado não foi encontrado no histórico local. Confira o resultado na mLabs antes de reenviar para evitar duplicidade.'
                else:
                    states = [batch_states[batch_id] for batch_id in batch_ids]
                    failed = next((value for value in states if value.startswith('Pausado') or value == 'Falhou'), None)
                    partial = any(row[name] for name in ('skipped_count', 'download_failed_count', 'prepare_failed_count', 'render_failed_count')) or any(value == 'Concluído com falhas' for value in states)
                    if failed:
                        status = 'Pausado'
                        message = failed if failed.startswith('Pausado') else 'Um lote da mLabs falhou. Confira a atividade antes de tentar novamente.'
                    elif all(value in ('Concluído', 'Concluído com falhas') for value in states):
                        if partial:
                            status = 'Concluído com falhas'
                            details = []
                            if row['download_failed_count']: details.append(f'{row["download_failed_count"]} download(s) falharam')
                            if row['prepare_failed_count']: details.append(f'{row["prepare_failed_count"]} vídeo(s) não foram preparados')
                            if row['render_failed_count']: details.append(f'{row["render_failed_count"]} Reel(s) não renderizaram')
                            if row['skipped_count']: details.append(f'{row["skipped_count"]} Reel(s) excederam o limite de tamanho')
                            message = ('; '.join(details) + '. ' if details else '') + 'Os demais seguiram no fluxo. Confira apenas os itens com falha na atividade.'
                        else:
                            status = 'Concluído'
                            message = 'Publicações e agendamentos confirmados pela mLabs.'
                    elif any(value not in ('Aguardando vaga', 'Na fila') for value in states):
                        status = 'Enviando à mLabs'
                        message = 'A mLabs está recebendo e confirmando os Reels.'
                    else:
                        status = 'Na fila mLabs'
                        message = 'Lote aguardando uma vaga de processamento da mLabs.'
            out.append(dict(id=row['id'], profile=row['profile'], handle=row['handle'], status=status,
                message=message, batch_ids=batch_ids, skipped_count=row['skipped_count'],
                download_failed_count=row['download_failed_count'], prepare_failed_count=row['prepare_failed_count'],
                render_failed_count=row['render_failed_count'], created=row['created'], updated=row['updated'],
                network=row['network'] or 'instagram', daily_limit=row['daily_limit'] or 5))
    return out


def _parse_time(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, (float, int)):
        try:
            return datetime.fromtimestamp(value)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).replace(tzinfo=None)
    except ValueError:
        try:
            return datetime.fromtimestamp(float(value))
        except (ValueError, OverflowError, OSError):
            return None


def _relative(value, now=None):
    parsed = _parse_time(value)
    if not parsed:
        return 'Sem atividade registrada'
    now = now or datetime.now()
    seconds = max(0, int((now - parsed).total_seconds()))
    if seconds < 60:
        return 'Agora'
    if seconds < 3600:
        return f'Há {max(1, seconds // 60)} min'
    if seconds < 86400:
        return f'Há {max(1, seconds // 3600)} h'
    days = max(1, seconds // 86400)
    return f'Há {days} dia' + ('' if days == 1 else 's')


def _reels_access(access):
    status = str((access or {}).get('status') or 'unknown').lower()
    expiry = str((access or {}).get('expires_on') or '')
    if status in ('expired', 'reconnect', 'error', 'invalid'):
        normalized = 'expired'
    elif expiry:
        try:
            days = (date.fromisoformat(expiry) - date.today()).days
            normalized = 'expired' if days < 0 else 'soon' if days <= 3 else 'valid'
        except ValueError:
            normalized = 'unknown'
    elif status in ('active', 'valid', 'ok'):
        normalized = 'valid'
    else:
        normalized = 'unknown'
    message = str((access or {}).get('message') or '')
    if expiry and not message:
        message = f'Acesso válido até {expiry}'
    if not message:
        message = 'Acesso ainda não verificado.' if normalized == 'unknown' else 'Acesso mLabs disponível.'
    return dict(status=normalized, note=message,
                lastCheckedAt=str((access or {}).get('updated_at') or (access or {}).get('last_ok_at') or ''))


def _pipeline_view(pipeline, render_by_id, batch_meta, ignored):
    pipeline_id = str(pipeline.get('id') or '')
    queue = render_by_id.get(pipeline_id)
    status_text = str(pipeline.get('status') or '')
    message = str(pipeline.get('message') or '')
    context = (queue or {}).get('review_context') or {}
    is_review = context.get('workflow_mode') in ('review', 'radar_review')
    origin = 'preparar_lote' if is_review else 'explorar'
    if status_text in ('Baixando e preparando', 'Baixando'):
        stage, status = 'download', 'downloading'
    elif status_text in ('Preparando', 'Editando'):
        stage, status = 'edit', 'preparing'
    elif status_text in ('Renderizando',):
        stage, status = 'render', 'rendering'
    elif status_text == 'Pendente para agendar no mLabs':
        stage, status = ('review', 'ready_review') if is_review else ('mlabs', 'awaiting_schedule')
    elif status_text == 'Na fila mLabs':
        stage, status = 'mlabs', 'queued'
    elif status_text == 'Enviando à mLabs':
        stage, status = 'mlabs', 'sending_mlabs'
    elif status_text == 'Conferir render':
        stage, status = 'review', 'needs_check'
    elif status_text == 'Concluído':
        stage, status = 'mlabs', 'scheduled_confirmed'
    elif status_text == 'Concluído com falhas':
        stage, status = 'mlabs', 'needs_check'
    elif status_text == 'Falhou':
        stage, status = 'mlabs', 'error'
    elif status_text == 'Pausado':
        stage, status = ('review', 'paused') if is_review else ('mlabs', 'paused')
    else:
        stage, status = 'download', 'queued'

    updated = pipeline.get('updated') or pipeline.get('created') or ''
    last_activity = _relative(updated)
    reel_count = 0
    names = []
    render_completed = 0
    render_failed = 0
    if queue:
        reel_count = int(queue.get('count') or 0)
        jobs = queue.get('jobs') or queue.get('results') or []
        names = [str(item.get('name') or '') for item in jobs if isinstance(item, dict) and item.get('name')][:30]
        render_completed = int(queue.get('completed') or sum(str(item.get('state') or '') == 'Concluído' for item in jobs if isinstance(item, dict)))
        render_failed = int(queue.get('failed') or sum(str(item.get('state') or '') == 'Falhou' for item in jobs if isinstance(item, dict)))
    batches = [batch_meta.get(str(batch_id)) for batch_id in pipeline.get('batch_ids') or []]
    batches = [item for item in batches if item]
    if batches:
        batch_reels = sum(int(item.get('item_count') or 0) for item in batches)
        reel_count = max(reel_count, batch_reels)
    if not reel_count:
        reel_count = sum(int(pipeline.get(field) or 0) for field in
                         ('skipped_count', 'download_failed_count', 'prepare_failed_count', 'render_failed_count'))
    next_schedule = None
    slots = []
    confirmed_reels = 0
    published_reels = 0
    for batch in batches:
        slots.extend(batch.get('slots') or [])
        confirmed_reels += int(batch.get('confirmed_reels') or 0)
        published_reels += int(batch.get('published_reels') or 0)
    if status_text == 'Concluído' and published_reels and not any(slot.get('confirmed') for slot in slots):
        stage, status = 'mlabs', 'published'
    elif status_text == 'Concluído' and not confirmed_reels:
        stage, status = 'mlabs', 'needs_check'
        message = 'O processo terminou, mas não há confirmação por Reel no registro local. Confira a atividade da mLabs antes de considerar o lote concluído.'
    failed = (int(pipeline.get('download_failed_count') or 0) + int(pipeline.get('prepare_failed_count') or 0)
              + int(pipeline.get('render_failed_count') or 0) + render_failed)
    if stage == 'review':
        completed = render_completed
        stage_progress = render_completed
    elif stage == 'mlabs':
        # A Reel counts as complete only after render completion or an explicit
        # mLabs item result. A planned slot is never treated as completion.
        completed = max(render_completed, confirmed_reels)
        stage_progress = confirmed_reels
    else:
        completed = 0
        stage_progress = 0
    completed = max(0, min(reel_count, completed)) if reel_count else 0
    stage_progress = max(0, min(reel_count, stage_progress)) if reel_count else 0
    future_slots = sorted((slot for slot in slots if slot.get('at') and slot.get('publish_mode') == 'scheduled'
                           and slot['at'][:10] >= date.today().isoformat()), key=lambda slot: slot['at'])
    if future_slots:
        first = future_slots[0]
        next_schedule = dict(at=first['at'], confirmation='mlabs_confirmed' if first.get('confirmed') else 'studio_forecast')

    error = None
    if status in ('error', 'needs_check', 'paused'):
        error = dict(code='PIPELINE_' + status.upper(), message=message or status_text or 'O lote precisa de conferência.',
                     recommendedAction='Confira o resultado na atividade do Studio antes de retomar.')
    return dict(id='pipeline:' + pipeline_id, profileId=str(pipeline.get('profile') or ''),
                lotId=pipeline_id[:12], origin=origin, stage=stage, status=status,
                totalReels=reel_count, completedReels=completed,
                stageTotal=reel_count, stageCompleted=stage_progress,
                lastActivity=last_activity, updatedAt=updated or '', nextSchedule=next_schedule,
                confirmedReels=confirmed_reels, publishedReels=published_reels,
                error=error, ignoredInBatch=('pipeline:' + pipeline_id) in ignored,
                videoNames=names, previewOnly=False, message=message,
                failureCount=failed, createdAt=pipeline.get('created') or '')


def register_instagram_reels_monitor(app, studio):
    # The ignore marker lives beside existing mLabs workflow state. It does not
    # change the pipeline, render queue, batches, files, or external schedules.
    with app.mlabs.db() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS instagram_reels_monitor_ignored(
            execution_id TEXT PRIMARY KEY, ignored_at TEXT NOT NULL)''')

    def snapshot():
        now = datetime.now()
        profiles = app.editor.profile_catalog()
        profile_by_id = {str(p.get('id')): p for p in profiles if p.get('id')}
        recent_ids = []
        with app.mlabs.db() as db:
            recent_ids = [row[0] for row in db.execute(
                "SELECT id FROM auto_pipelines ORDER BY CASE WHEN status IN ('Concluído','Concluído com falhas','Falhou') THEN 1 ELSE 0 END, updated DESC LIMIT 2000"
            ).fetchall()]
            ignored = {row[0] for row in db.execute('SELECT execution_id FROM instagram_reels_monitor_ignored').fetchall()}
        pipelines = _auto_pipelines_readonly(app.mlabs, recent_ids) if recent_ids else []
        pipeline_ids = {str(p.get('id') or '') for p in pipelines}

        render_queue = app.editor.queue_state()
        render_by_pipeline = {}
        render_by_id = {}
        for job in render_queue:
            render_by_id[str(job.get('id') or '')] = job
            context = job.get('auto_schedule')
            if isinstance(context, dict) and context.get('id'):
                render_by_pipeline[str(context['id'])] = job
            review_context = job.get('review_context')
            schedule_request = review_context.get('schedule_request') if isinstance(review_context, dict) else None
            if isinstance(schedule_request, dict) and schedule_request.get('id'):
                render_by_pipeline.setdefault(str(schedule_request['id']), job)

        batch_ids = list(dict.fromkeys(str(batch_id) for p in pipelines for batch_id in (p.get('batch_ids') or [])))
        batch_meta = {}
        if batch_ids:
            with app.mlabs.db() as db:
                item_rows_by_batch = {}
                for offset in range(0, len(batch_ids), 400):
                    part = batch_ids[offset:offset + 400]
                    marks = ','.join('?' for _ in part)
                    for item in db.execute(
                        f'SELECT batch,status FROM items WHERE batch IN ({marks}) ORDER BY rowid', part
                    ).fetchall():
                        item_rows_by_batch.setdefault(str(item['batch']), []).append(str(item['status'] or ''))
                for offset in range(0, len(batch_ids), 400):
                    part = batch_ids[offset:offset + 400]
                    marks = ','.join('?' for _ in part)
                    # The item statuses above already contain every item for
                    # these batches. Avoid a correlated COUNT over `items` for
                    # each batch: the local history is large and `items.batch`
                    # is not indexed in older databases, making the old query
                    # scan the full item table thousands of times.
                    rows = db.execute(f'''SELECT b.id,b.status,b.publish_at,b.publish_mode
                        FROM batches b WHERE b.id IN ({marks})''', part).fetchall()
                    for row in rows:
                        try:
                            publish_slots = json.loads(row['publish_at'] or '[]')
                        except (TypeError, ValueError):
                            publish_slots = []
                        item_statuses = item_rows_by_batch.get(str(row['id']), [])
                        scheduled_count = sum(value.startswith('Agendado na mLabs') for value in item_statuses)
                        published_count = sum(value.startswith('Enviado para publicação na mLabs') for value in item_statuses)
                        slots = []
                        for index, value in enumerate(publish_slots if isinstance(publish_slots, list) else []):
                            if not isinstance(value, str) or len(value) < 10:
                                continue
                            item_status = item_statuses[index] if index < len(item_statuses) else ''
                            slots.append(dict(at=value, publish_mode=row['publish_mode'] or 'scheduled',
                                confirmed=item_status.startswith('Agendado na mLabs'),
                                published=item_status.startswith('Enviado para publicação na mLabs')))
                        batch_meta[str(row['id'])] = dict(status=row['status'] or '',
                            item_count=len(item_statuses),
                            publish_mode=row['publish_mode'] or '', slots=slots,
                            confirmed_reels=scheduled_count + published_count, published_reels=published_count)

        execution_rows = []
        last_by_profile = {}
        linked_review_pipeline_ids = set()
        flows_by_queue = {}
        flow_rows = []
        bridge = getattr(app, 'onlypult_flow', None)
        if bridge:
            # Monitoring must not queue behind a preparation worker's Python
            # lock. This endpoint only reads committed rows; SQLite coordinates
            # the short read transaction with writers without blocking the
            # complete flow operation or holding a process-wide lock.
            with bridge.db() as db:
                flow_rows = [dict(row) for row in db.execute(
                    'SELECT id,profile,handle,count,created,status,render_queue_id,error FROM flows ORDER BY created DESC LIMIT 2000'
                ).fetchall()]
            for flow in flow_rows:
                queue = render_by_id.get(str(flow.get('render_queue_id') or ''))
                context = (queue or {}).get('review_context') or {}
                request_data = context.get('schedule_request') if isinstance(context, dict) else None
                if isinstance(request_data, dict) and request_data.get('id'):
                    linked_review_pipeline_ids.add(str(request_data['id']))
                if flow.get('render_queue_id'):
                    flows_by_queue[str(flow['render_queue_id'])] = flow
        for pipeline in pipelines:
            if str(pipeline.get('id') or '') in linked_review_pipeline_ids:
                continue
            execution = _pipeline_view(pipeline, render_by_pipeline, batch_meta, ignored)
            pid = execution['profileId']
            if not pid or pid not in profile_by_id:
                continue
            execution_rows.append(execution)
            parsed = _parse_time(execution.get('updatedAt'))
            if parsed and (pid not in last_by_profile or parsed > last_by_profile[pid]):
                last_by_profile[pid] = parsed

        pipeline_by_id = {str(item.get('id') or ''): item for item in pipelines}
        for flow in flow_rows:
            pid = str(flow.get('profile') or '')
            if not pid or pid not in profile_by_id:
                continue
            flow_id = str(flow.get('id') or '')
            queue_id = str(flow.get('render_queue_id') or '')
            queue = render_by_id.get(queue_id)
            context = (queue or {}).get('review_context') or {}
            schedule_request = context.get('schedule_request') if isinstance(context, dict) else None
            linked_pipeline = pipeline_by_id.get(str(schedule_request.get('id') or '')) if isinstance(schedule_request, dict) else None
            if linked_pipeline:
                execution = _pipeline_view(linked_pipeline, render_by_pipeline, batch_meta, ignored)
                execution['id'] = 'flow:' + flow_id
                execution['origin'] = 'preparar_lote'
                execution['lotId'] = flow_id[:12]
                execution['videoNames'] = [str(item.get('name') or '') for item in ((queue or {}).get('jobs') or (queue or {}).get('results') or []) if isinstance(item, dict) and item.get('name')][:30]
                execution['message'] = str(flow.get('error') or execution.get('message') or '')
            else:
                raw_status = str(flow.get('status') or '')
                if raw_status in ('Aguardando download', 'Baixando e preparando'):
                    stage, status = 'download', 'downloading'
                elif raw_status in ('Na fila de render', 'Renderizando'):
                    stage, status = 'render', 'queued' if raw_status == 'Na fila de render' else 'rendering'
                elif raw_status == 'Conferir render':
                    stage, status = 'review', 'needs_check'
                elif raw_status == 'Pendente para agendar no mLabs':
                    stage, status = 'review', 'awaiting_schedule'
                elif raw_status == 'Agendando no mLabs':
                    stage, status = 'mlabs', 'sending_mlabs'
                elif raw_status == 'Na fila mLabs':
                    stage, status = 'mlabs', 'queued'
                elif raw_status == 'Concluído':
                    stage, status = 'review', 'ready_review'
                elif raw_status == 'Concluído com falhas':
                    stage, status = 'review', 'needs_check'
                elif raw_status == 'Falhou':
                    stage, status = 'review', 'error'
                else:
                    stage, status = 'download', 'queued'
                jobs = (queue or {}).get('jobs') or (queue or {}).get('results') or []
                total = len(jobs) or int(flow.get('count') or 0)
                completed = sum(str(item.get('state') or '') == 'Concluído' and item.get('validated') is True for item in jobs if isinstance(item, dict))
                failed = sum(str(item.get('state') or '') == 'Falhou' for item in jobs if isinstance(item, dict))
                updated = float(flow.get('created') or 0)
                error = dict(code='PREPARE_FLOW_' + status.upper(), message=str(flow.get('error') or raw_status),
                    recommendedAction='Confira o lote no Preview em Lote antes de tentar novamente.') if status in ('needs_check', 'error', 'paused') else None
                execution = dict(id='flow:' + flow_id, profileId=pid, lotId=flow_id[:12], origin='preparar_lote',
                    stage=stage, status=status, totalReels=total, completedReels=completed, stageTotal=total,
                    stageCompleted=completed, lastActivity=_relative(updated), updatedAt=datetime.fromtimestamp(updated).isoformat(timespec='seconds') if updated else '',
                    nextSchedule=None, confirmedReels=0, publishedReels=0, error=error,
                    ignoredInBatch=('flow:' + flow_id) in ignored,
                    videoNames=[str(item.get('name') or '') for item in jobs if isinstance(item, dict) and item.get('name')][:30],
                    previewOnly=False, message=str(flow.get('error') or ''), failureCount=failed, createdAt=updated)
            execution_rows.append(execution)
            parsed = _parse_time(execution.get('updatedAt'))
            if parsed and (pid not in last_by_profile or parsed > last_by_profile[pid]):
                last_by_profile[pid] = parsed

        # Completed or active renders without an auto-publish pipeline still
        # appear, using their persisted render_queue payload and results.
        tracked_flow_queues = set(flows_by_queue)
        for job in render_queue:
            if isinstance(job.get('auto_schedule'), dict) and str(job['auto_schedule'].get('id') or '') in pipeline_ids:
                continue
            if str(job.get('id') or '') in tracked_flow_queues:
                continue
            pid = str(job.get('profile') or '')
            if pid not in profile_by_id:
                continue
            context = job.get('review_context') or {}
            origin = 'preparar_lote' if context.get('workflow_mode') in ('review', 'radar_review') else 'explorar'
            raw_status = str(job.get('status') or '')
            states = [str(item.get('state') or '') for item in (job.get('jobs') or job.get('results') or []) if isinstance(item, dict)]
            total = max(int(job.get('count') or 0), len(states))
            complete = sum(value == 'Concluído' for value in states)
            failed = sum(value == 'Falhou' for value in states)
            if raw_status == 'Renderizando':
                status, stage = 'rendering', 'render'
            elif raw_status == 'Pausado':
                status, stage = 'paused', 'render'
            elif raw_status in ('Concluído', 'Concluído com falhas'):
                status, stage = ('needs_check' if failed or raw_status != 'Concluído' else 'ready_review'), 'review'
            elif raw_status == 'Cancelado':
                status, stage = 'paused', 'render'
            else:
                status, stage = 'queued', 'render'
            execution_id = 'render:' + str(job.get('id') or '')
            updated = job.get('updatedAt') or job.get('created') or ''
            error = dict(code='RENDER_REVIEW_REQUIRED', message=f'{failed} vídeo(s) falharam na renderização.' if failed else 'O render precisa ser conferido.',
                         recommendedAction='Abra a Renderização ou Preview em Lote para revisar.') if status == 'needs_check' else None
            execution_rows.append(dict(id=execution_id, profileId=pid, lotId=str(job.get('id') or '')[:12], origin=origin,
                stage=stage, status=status, totalReels=total, completedReels=complete, stageTotal=total,
                stageCompleted=complete, lastActivity=_relative(updated), updatedAt=str(updated), nextSchedule=None,
                error=error, ignoredInBatch=execution_id in ignored,
                videoNames=[str(item.get('name') or '') for item in (job.get('jobs') or job.get('results') or []) if isinstance(item, dict) and item.get('name')][:30],
                previewOnly=False, message='', failureCount=failed, createdAt=''))

        # Current baskets are persisted by profile. They are shown as a real
        # Explore-stage collection only when the collection is not empty.
        basket_groups = app.baskets.state(profiles) if getattr(app, 'baskets', None) else []
        for group in basket_groups:
            pid = str(group.get('profile') or '')
            videos = group.get('videos') or []
            if pid not in profile_by_id or not videos:
                continue
            execution_id = 'basket:' + pid
            execution_rows.append(dict(id=execution_id, profileId=pid, lotId='cesta', origin='explorar', stage='explore',
                status='queued', totalReels=len(videos), completedReels=0, stageTotal=len(videos), stageCompleted=0,
                lastActivity='Cesta salva', updatedAt='', nextSchedule=None, error=None,
                ignoredInBatch=execution_id in ignored,
                videoNames=[str(item.get('title') or item.get('id') or '') for item in videos][:30],
                previewOnly=False, message='Vídeos salvos na cesta; nenhum download foi iniciado por esta tela.', failureCount=0, createdAt=''))

        access_by_handle = app.mlabs.activity_state()['access_status']
        access_normalized = {str(handle).casefold(): value for handle, value in access_by_handle.items()}
        latest_export = {}
        with app.editor.db() as db:
            for profile_id, created in db.execute(
                    'SELECT profile,MAX(created) FROM exports GROUP BY profile').fetchall():
                latest_export[str(profile_id)] = float(created or 0)

        profile_rows = []
        attention = []
        for profile in profiles:
            pid = str(profile.get('id') or '')
            if not pid:
                continue
            handle = str(profile.get('handle') or '')
            access = _reels_access(access_by_handle.get(handle) or access_normalized.get(handle.casefold(), {}))
            related = [row for row in execution_rows if row['profileId'] == pid]
            parsed_activity = last_by_profile.get(pid)
            export_time = latest_export.get(pid, 0)
            if export_time:
                export_dt = datetime.fromtimestamp(export_time)
                if not parsed_activity or export_dt > parsed_activity:
                    parsed_activity = export_dt
            if not parsed_activity:
                parsed_activity = _parse_time(profile.get('created_at'))
            inactive_days = max(0, (now - parsed_activity).days) if parsed_activity else 0
            last_activity = _relative(parsed_activity)
            archived_at = profile.get('archived_at') or ('Arquivado' if profile.get('archived') else None)
            tone_options = ['blue', 'violet', 'coral', 'mint', 'gold']
            tone = tone_options[int(hashlib.sha1(pid.encode('utf-8')).hexdigest()[:4], 16) % len(tone_options)]
            execution_for_profile = sorted(related, key=lambda row: _parse_time(row.get('updatedAt')) or datetime.min, reverse=True)
            workflow = 'preparar_lote' if any(row.get('origin') == 'preparar_lote' for row in related) else 'automatic'
            profile_rows.append(dict(id=pid, handle=handle or pid, displayName=str(profile.get('name') or handle or pid),
                initials=''.join(part[:1] for part in str(profile.get('name') or handle or pid).replace('@','').split()[:2]).upper(),
                tone=tone, workflow=workflow, archivedAt=archived_at, lastActivity=last_activity,
                inactiveDays=inactive_days, mlabs=access))

            if profile.get('archived'):
                continue
            expired = access['status'] == 'expired'
            if expired:
                attention.append(dict(id='access:' + pid, kind='mlabs_access',
                    title=f'O acesso mLabs de {handle or pid} precisa ser revisto', description=access['note'],
                    lastActivity=access['lastCheckedAt'] or last_activity,
                    executionId=execution_for_profile[0]['id'] if execution_for_profile else None,
                    profileId=pid, externalWait=False, recommendedAction='fix_access'))
            for execution in execution_for_profile[:3]:
                if execution.get('ignoredInBatch'):
                    continue
                if execution.get('status') in ('error', 'needs_check', 'paused'):
                    kind = 'needs_review' if execution.get('status') == 'needs_check' else 'execution_error'
                    attention.append(dict(id='execution:' + execution['id'], kind=kind,
                        title=f'{handle or pid}: {execution.get("error", {}).get("message") or execution.get("message") or "lote pausado"}',
                        description=execution.get('error', {}).get('recommendedAction') or execution.get('message') or 'Confira esta execução antes de retomar.',
                        lastActivity=execution.get('lastActivity') or last_activity, executionId=execution['id'],
                        profileId=pid, externalWait=False, recommendedAction='review_result' if kind == 'needs_review' else 'inspect'))
                elif execution.get('status') in ('downloading', 'preparing', 'rendering', 'sending_mlabs'):
                    updated = _parse_time(execution.get('updatedAt'))
                    if updated and (now - updated).total_seconds() > 1800:
                        attention.append(dict(id='stalled:' + execution['id'], kind='stalled',
                            title=f'{handle or pid}: sem atualização há mais de 30 minutos',
                            description=execution.get('message') or 'O monitor não recebeu atividade recente; confira o worker e o arquivo atual.',
                            lastActivity=execution.get('lastActivity') or 'Sem atualização', executionId=execution['id'],
                            profileId=pid, externalWait=False, recommendedAction='inspect'))

        # If account profile state predates archived_at, keep the legacy marker
        # visible without inventing a date.
        data_root = str(getattr(app.studio, 'root', '') or '')
        return dict(source='backend', instance=dict(
            id=str(request.environ.get('SERVER_PORT') or ''),
            environment=f'Wallace Studio · porta {request.environ.get("SERVER_PORT") or "local"}',
            dataRootFingerprint=hashlib.sha256(data_root.encode('utf-8')).hexdigest()[:12] if data_root else '',
            backendConnected=True, persistence='persistent'),
            automationPaused=bool(studio.tasks_paused), lastUpdated=datetime.now().isoformat(timespec='seconds'),
            profiles=profile_rows, executions=execution_rows, attention=attention)

    @app.get('/api/instagram-reels/state')
    def instagram_reels_state():
        return jsonify(snapshot())

    @app.post('/api/instagram-reels/ignore')
    def instagram_reels_ignore():
        data = request.get_json(silent=True) or {}
        execution_id = data.get('execution_id') if isinstance(data, dict) else None
        if not isinstance(execution_id, str) or not 3 <= len(execution_id) <= 300:
            raise ValueError('Selecione uma execução válida para ignorar no monitor.')
        known = False
        if execution_id.startswith('pipeline:'):
            with app.mlabs.db() as db:
                known = bool(db.execute('SELECT 1 FROM auto_pipelines WHERE id=?', (execution_id[9:],)).fetchone())
        elif execution_id.startswith('render:'):
            with app.editor.db() as db:
                known = bool(db.execute('SELECT 1 FROM render_queue WHERE id=?', (execution_id[7:],)).fetchone())
        elif execution_id.startswith('flow:') and getattr(app, 'onlypult_flow', None):
            with app.onlypult_flow.lock, app.onlypult_flow.db() as db:
                known = bool(db.execute('SELECT 1 FROM flows WHERE id=?', (execution_id[5:],)).fetchone())
        elif execution_id.startswith('basket:'):
            known = bool(getattr(app, 'baskets', None) and app.baskets.records(execution_id[7:]))
        if not known:
            raise ValueError('A execução não foi encontrada. Atualize o monitor e tente novamente.')
        with app.mlabs.db() as db:
            db.execute('INSERT OR IGNORE INTO instagram_reels_monitor_ignored(execution_id,ignored_at) VALUES(?,?)',
                       (execution_id, datetime.now().isoformat(timespec='seconds')))
        return jsonify(ok=True, snapshot=snapshot())

    @app.post('/api/instagram-reels/unignore')
    def instagram_reels_unignore():
        data = request.get_json(silent=True) or {}
        execution_id = data.get('execution_id') if isinstance(data, dict) else None
        if not isinstance(execution_id, str) or not 3 <= len(execution_id) <= 300:
            raise ValueError('Selecione uma execução válida para mostrar novamente.')
        with app.mlabs.db() as db:
            db.execute('DELETE FROM instagram_reels_monitor_ignored WHERE execution_id=?', (execution_id,))
        return jsonify(ok=True, snapshot=snapshot())

    @app.post('/api/instagram-reels/archive')
    def instagram_reels_archive():
        data = request.get_json(silent=True) or {}
        ids = data.get('profile_ids') if isinstance(data, dict) else None
        if not isinstance(ids, list) or not 1 <= len(ids) <= 500 or any(not isinstance(pid, str) for pid in ids):
            raise ValueError('Selecione de 1 a 500 perfis para arquivar.')
        if len(set(ids)) != len(ids):
            raise ValueError('A lista contém perfis repetidos.')
        editor = app.editor
        now_text = datetime.now().isoformat(timespec='seconds')
        changed = []
        with editor.db() as db:
            initial_rows = {row[0]: row[1] for row in db.execute(
                f"SELECT id,data FROM profiles WHERE id IN ({','.join('?' for _ in ids)})", ids).fetchall()}
        if len(initial_rows) != len(ids):
            raise ValueError('Um ou mais perfis não existem mais. Atualize o monitor antes de arquivar.')
        try:
            profile_data = {pid: json.loads(initial_rows[pid]) for pid in ids}
        except (TypeError, ValueError):
            raise ValueError('Os dados de um perfil estão inválidos; nada foi arquivado.')
        if any(not isinstance(profile_data[pid], dict) for pid in ids):
            raise ValueError('Os dados de um perfil estão inválidos; nada foi arquivado.')
        handles_by_id = {pid: str(profile_data[pid].get('handle') or pid) for pid in ids}
        handles = [handles_by_id[pid] for pid in ids]
        active_pipeline_profiles = set()
        active_batches = set()
        with app.mlabs.db() as db_ml:
            active_pipeline_profiles = {str(row[0]) for row in db_ml.execute(
                f"SELECT profile FROM auto_pipelines WHERE profile IN ({','.join('?' for _ in ids)}) "
                "AND status NOT IN ('Concluído','Concluído com falhas','Falhou')", ids
            ).fetchall()}
            active_batches = {str(row[0]) for row in db_ml.execute(
                f"SELECT handle FROM batches WHERE handle IN ({','.join('?' for _ in handles)}) "
                "AND status NOT IN ('Concluído','Concluído com falhas','Falhou') "
                "AND status NOT LIKE 'Pausado%'", handles
            ).fetchall()}
        active_flow_profiles = set()
        bridge = getattr(app, 'onlypult_flow', None)
        if bridge:
            with bridge.db() as db_flow:
                active_flow_profiles = {str(row[0]) for row in db_flow.execute(
                    f"SELECT profile FROM flows WHERE profile IN ({','.join('?' for _ in ids)}) "
                    "AND status IN ('Aguardando download','Baixando e preparando','Na fila de render',"
                    "'Renderizando','Pendente para agendar no mLabs','Agendando no mLabs','Na fila mLabs')", ids
                ).fetchall()}

        with studio.lock, editor.lock, editor.db() as db:
            rows = {row[0]: row[1] for row in db.execute(
                f"SELECT id,data FROM profiles WHERE id IN ({','.join('?' for _ in ids)})", ids).fetchall()}
            if len(rows) != len(ids):
                raise ValueError('Um ou mais perfis não existem mais. Atualize o monitor antes de arquivar.')
            busy = [pid for pid in ids if editor.is_profile_rendering(pid)]
            for row in db.execute(
                f"SELECT profile,status,payload FROM render_queue WHERE profile IN ({','.join('?' for _ in ids)})", ids
            ).fetchall():
                status = str(row[1] or '')
                if status in ('Na fila', 'Renderizando', 'Pausado') and row[0] not in busy:
                    busy.append(row[0])
                    continue
                try:
                    context = json.loads(row[2] or '{}').get('review_context') or {}
                except (TypeError, ValueError, AttributeError):
                    context = {}
                if context.get('schedule_status') in (
                    'Pendente para agendar no mLabs', 'Agendando no mLabs', 'Na fila mLabs'
                ) and row[0] not in busy:
                    busy.append(row[0])
            busy.extend(pid for pid in ids if pid in active_pipeline_profiles and pid not in busy)
            busy.extend(pid for pid in ids if handles_by_id[pid] in active_batches and pid not in busy)
            busy.extend(pid for pid in ids if pid in active_flow_profiles and pid not in busy)
            if busy:
                busy_handles = [handles_by_id[pid] for pid in busy]
                raise ValueError('Não arquivei porque estes perfis ainda têm download, render ou agendamento em andamento: '
                                 + ', '.join(busy_handles[:8]) + '. A fila permaneceu intacta.')
            for pid in ids:
                try:
                    profile = json.loads(rows[pid])
                except (TypeError, ValueError):
                    raise ValueError('Os dados de um perfil estão inválidos; nada foi arquivado.')
                if not isinstance(profile, dict):
                    raise ValueError('Os dados de um perfil estão inválidos; nada foi arquivado.')
                if profile.get('archived'):
                    continue
                profile['archived'] = True
                profile['archived_at'] = now_text
                db.execute('UPDATE profiles SET data=? WHERE id=?', (json.dumps(profile, ensure_ascii=False), pid))
                changed.append(pid)
        return jsonify(ok=True, archived=changed, snapshot=snapshot())

    @app.post('/api/instagram-reels/unarchive')
    def instagram_reels_unarchive():
        data = request.get_json(silent=True) or {}
        profile_id = data.get('profile_id') if isinstance(data, dict) else None
        if not isinstance(profile_id, str) or not profile_id:
            raise ValueError('Selecione um perfil arquivado.')
        with studio.lock, app.editor.lock:
            app.editor.manage_profile(profile_id, 'restore-profile')
        return jsonify(ok=True, snapshot=snapshot())
