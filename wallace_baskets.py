"""Profile-specific selection baskets, stored locally across searches."""
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from flask import jsonify, request
from wallace_core import Video


def select_basket_videos(videos, requested):
    """Keep a selected Explore batch scoped to its IDs inside a larger profile basket."""
    if not isinstance(requested,list) or not requested or len(requested)>200 or any(not isinstance(item,str) for item in requested):
        raise ValueError('Selecione vídeos válidos da cesta.')
    ordered=list(dict.fromkeys(requested))
    by_id={video.id:video for video in videos}
    if any(item not in by_id for item in ordered):
        raise ValueError('A seleção mudou. Atualize a busca e selecione os vídeos novamente.')
    return [by_id[item] for item in ordered]

class Baskets:
    def __init__(self, root):
        self.file=Path(root)/'studio_baskets.sqlite3'
        self.lock=threading.RLock()
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS basket(profile TEXT NOT NULL,video TEXT NOT NULL,data TEXT NOT NULL,PRIMARY KEY(profile,video))')

    @contextmanager
    def db(self):
        connection=sqlite3.connect(self.file,timeout=15)
        try:
            with connection:yield connection
        finally:connection.close()

    def state(self, profiles):
        with self.lock:
            with self.db() as db:
                rows=db.execute('SELECT profile,video,data FROM basket ORDER BY rowid').fetchall()
        names={p['id']:p['handle'] for p in profiles if not p.get('archived')}
        grouped={pid:dict(profile=pid,handle=handle,videos=[]) for pid,handle in names.items()}
        for pid,vid,data in rows:
            if pid in grouped:
                video=json.loads(data)
                grouped[pid]['videos'].append(dict(id=vid,title=video.get('title',''),author=video.get('author',''),
                    cover=bool(video.get('covers')),mining_source_input=video.get('mining_source_input',''),
                    mining_album_id=video.get('mining_album_id','')))
        return [group for group in grouped.values() if group['videos']]

    def records(self, profile):
        with self.lock:
            with self.db() as db:
                return [Video(**json.loads(r[0])) for r in db.execute('SELECT data FROM basket WHERE profile=? ORDER BY rowid',(profile,))]

    def add(self, profile, videos):
        with self.lock:
            with self.db() as db:
                db.executemany('INSERT OR IGNORE INTO basket VALUES(?,?,?)',
                    [(profile,v.id,json.dumps(asdict(v),ensure_ascii=False)) for v in videos])

    def set_headlines(self, profile, headlines):
        if not isinstance(headlines,list) or not 1 <= len(headlines) <= 200:
            raise ValueError('As headlines precisam corresponder aos vídeos selecionados.')
        normalized={}
        for item in headlines:
            if not isinstance(item,dict):
                raise ValueError('Headline inválida para um dos vídeos.')
            video_id=item.get('id')
            text=item.get('text')
            if (not isinstance(video_id,str) or not video_id or video_id in normalized
                    or not isinstance(text,str) or not text.strip() or len(text)>280):
                raise ValueError('Cada vídeo precisa de uma headline única, preenchida e com até 280 caracteres.')
            normalized[video_id]=text.strip()
        with self.lock:
            with self.db() as db:
                rows=db.execute('SELECT video,data FROM basket WHERE profile=? AND video IN (%s)' %
                                ','.join('?' for _ in normalized), (profile,*normalized)).fetchall()
                if len(rows)!=len(normalized):
                    raise ValueError('Um vídeo selecionado não está na cesta deste perfil. Volte ao Explorar e selecione novamente.')
                for video_id,raw in rows:
                    data=json.loads(raw)
                    data['headline_override']=normalized[video_id]
                    db.execute('UPDATE basket SET data=? WHERE profile=? AND video=?',
                               (json.dumps(data,ensure_ascii=False),profile,video_id))

    def remove(self, profile, ids):
        with self.lock:
            with self.db() as db:
                db.executemany('DELETE FROM basket WHERE profile=? AND video=?',[(profile,i) for i in ids])

    def clear_profile(self, profile):
        with self.lock:
            with self.db() as db:
                db.execute('DELETE FROM basket WHERE profile=?',(profile,))

def register_baskets(app, studio):
    baskets=Baskets(studio.root)
    app.baskets=baskets
    mlabs=app.mlabs
    studio.auto_pipeline_status=mlabs.update_auto_pipeline

    def follow_render_queue():
        terminal={'Na fila mLabs','Enviando à mLabs','Pausado','Falhou','Concluído','Concluído com falhas',
                  'Pendente para agendar no mLabs'}
        logger=logging.getLogger(__name__)
        last_error_at=0.0
        while True:
            try:
                render_jobs=app.editor.queue_state()
                candidates=[job for job in render_jobs
                    if job.get('status') in ('Concluído','Concluído com falhas','Cancelado')
                    and isinstance(job.get('auto_schedule'),dict)
                    and job['auto_schedule'].get('id')]
                # auto_pipeline_state() defaults to the 20 newest records, but
                # the Editor exposes more completed renders. Query their IDs
                # explicitly so older ready batches cannot remain stuck at
                # "Renderizando" after newer profiles enter the queue.
                pipeline_ids=list(dict.fromkeys(str(job['auto_schedule']['id']) for job in candidates))
                tracked={job['id']:job for job in mlabs.auto_pipeline_state(pipeline_ids)} if pipeline_ids else {}
                for render_job in render_jobs:
                    onlypult_flow=getattr(app,'onlypult_flow',None)
                    edit_context=render_job.get('review_edit_context')
                    if (onlypult_flow and isinstance(edit_context,dict) and not edit_context.get('applied')
                            and render_job.get('status') in ('Concluído','Concluído com falhas','Cancelado')):
                        try:onlypult_flow.apply_review_edit(render_job)
                        except Exception:pass
                    review_context=render_job.get('review_context')
                    if (onlypult_flow and isinstance(review_context,dict)
                            and review_context.get('workflow_mode')=='radar_review'
                            and render_job.get('status') in ('Concluído','Concluído com falhas','Cancelado')):
                        try:onlypult_flow.on_render_completed(render_job)
                        except Exception:pass
                    pipeline=render_job.get('auto_schedule')
                    if not isinstance(pipeline,dict) or render_job.get('status') not in ('Concluído','Concluído com falhas','Cancelado'):
                        continue
                    pipeline_id=str(pipeline.get('id') or '')
                    current=tracked.get(pipeline_id)
                    if not pipeline_id:
                        continue
                    restart_paused=bool(
                        current
                        and current.get('status')=='Pausado'
                        and str(current.get('message') or '').startswith('Pausado pelo reinício do Wallace Studio.')
                        and not current.get('batch_ids')
                    )
                    review_context=render_job.get('review_context')
                    review_only=(isinstance(review_context,dict)
                                 and review_context.get('workflow_mode') in ('review','radar_review'))
                    if review_only:
                        # Prepared Radar lots must stay in review until the user
                        # explicitly asks to schedule them.
                        if current and current.get('status') in terminal and not restart_paused:
                            continue
                        mlabs.update_auto_pipeline(
                            pipeline_id,'Pendente para agendar no mLabs',
                            'Renderização concluída; o lote aguarda sua revisão e confirmação na produção.'
                        )
                        continue
                    if not current:
                        # The durable render payload is sufficient to restore a
                        # missing tracking row after an older queue cleanup.
                        profile=app.editor.profile(str(pipeline.get('profile') or ''))
                        if profile and not profile.get('archived'):
                            mlabs.register_auto_pipeline(
                                pipeline_id,profile,
                                'Renderização concluída; retomando o envio seguro para a fila mLabs.',
                                network=pipeline.get('network'),daily_limit=pipeline.get('facebook_daily_limit')
                            )
                            current=next(iter(mlabs.auto_pipeline_state([pipeline_id])),None)
                    if not current or (current.get('status') in terminal and not restart_paused):
                        continue
                    try:
                        batch_ids=mlabs.schedule_auto_pipeline(pipeline,render_job)
                        studio.status=f'{len(batch_ids)} lote(s) enviados à fila mLabs automaticamente.'
                    except Exception as error:
                        message=str(error)[:240]
                        mlabs.update_auto_pipeline(pipeline_id,'Pausado',message)
                        studio.status=f'Automação de {render_job.get("handle") or "perfil"} pausada: {message}'
            except Exception:
                now=time.monotonic()
                if now-last_error_at>=30:
                    logger.exception('Falha ao reconciliar renderizações concluídas com os fluxos mLabs.')
                    last_error_at=now
            threading.Event().wait(2)

    threading.Thread(target=follow_render_queue,daemon=True,name='wallace-auto-publish-pipeline').start()

    @app.get('/api/baskets/state')
    def basket_state():
        return jsonify(baskets=baskets.state(app.editor.profiles()))

    @app.get('/api/baskets/niche-experiment')
    def niche_experiment_capability():
        return jsonify(available=True,days=3,videos_per_day=5,mode='direct_originals')

    @app.post('/api/baskets/<action>')
    def basket_action(action):
        data=request.get_json(silent=True) or {}
        if not isinstance(data,dict):raise ValueError('Dados inválidos.')
        profile=app.editor.profile(data.get('profile'))
        if not profile or profile.get('archived'):raise ValueError('Escolha um perfil ativo.')
        ids=data.get('ids',[])
        if action=='add':
            if not isinstance(ids,list) or not ids or len(ids)>200 or any(i not in studio.records for i in ids):
                raise ValueError('Selecione vídeos da busca atual.')
            baskets.add(profile['id'],[studio.records[i] for i in dict.fromkeys(ids)])
        elif action=='remove':
            if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids):raise ValueError('Seleção inválida.')
            baskets.remove(profile['id'],ids)
        elif action in ('download','prepare','viral','auto-publish'):
            requested_ids=data.get('ids',[])
            headlines=data.get('headlines')
            if headlines is not None:
                if (not isinstance(requested_ids,list) or not requested_ids or len(requested_ids)>200
                        or any(not isinstance(video_id,str) or not video_id for video_id in requested_ids)
                        or len(set(requested_ids))!=len(requested_ids)):
                    raise ValueError('A seleção de vídeos mudou. Selecione novamente no Explorar.')
                if (not isinstance(headlines,list)
                        or any(not isinstance(item,dict) or not isinstance(item.get('id'),str) for item in headlines)
                        or len(headlines)!=len(requested_ids)
                        or {item['id'] for item in headlines} != set(requested_ids)):
                    raise ValueError('Revise uma headline para cada vídeo selecionado antes de iniciar o fluxo.')
                baskets.set_headlines(profile['id'],headlines)
            videos=baskets.records(profile['id'])
            if 'ids' in data:
                videos=select_basket_videos(videos,data.get('ids'))
            if not videos:raise ValueError('A cesta deste perfil está vazia.')
            # Kwai-mined items use the persistent review flow: finish download,
            # edit and render, then wait for an explicit scheduling click.
            # Keep ordinary baskets on their established path.
            if action=='prepare' and any(getattr(video,'mining_source_input','') for video in videos):
                flow=app.onlypult_flow.prepare(
                    [{'profile':profile['id'],'ids':[video.id for video in videos],
                      'edit_options':data.get('edit_options')}],
                    delivery_mode='review')
                result=next((item for item in flow if item.get('profile')==profile['id']),None)
                if not result or not result.get('ok'):
                    raise ValueError((result or {}).get('error') or 'Não foi possível iniciar a revisão deste lote.')
                return jsonify(ok=True,review=True,flow_id=result.get('flow_id'),message=(
                    'Lote preparado para revisão. Os itens continuarão na cesta e nada será enviado à mLabs até você clicar em Agendar lote.'))
            caption=''
            render_profile=dict(profile)
            render_profile.pop('caption_overlay',None)
            if action=='auto-publish':
                account=app.mlabs.binding(profile['id'])
                with app.mlabs.db() as db:
                    caption=app.mlabs.caption_for_account(account,db)
            # A post caption belongs in mLabs description metadata; never
            # attach it to the visual render profile for prepare or viral runs.
            viral_mode=data.get('viral_mode','')
            if action=='viral' and not viral_mode:viral_mode='shorten'
            if viral_mode not in ('','shorten','multiply'):raise ValueError('Modo do Teste Viral inválido.')
            auto_schedule=None
            direct_niche=False
            if action=='auto-publish':
                delivery_mode=data.get('delivery_mode') or 'schedule'
                if delivery_mode not in ('schedule','now'):
                    raise ValueError('Escolha agendar nos horários livres ou publicar agora.')
                network=profile.get('platform','instagram')
                if network not in ('instagram','facebook_page'):
                    raise ValueError('Rede de destino inválida no perfil.')
                requested_limit=data.get('facebook_daily_limit',10)
                if isinstance(requested_limit,bool) or not isinstance(requested_limit,int):
                    raise ValueError('O limite do Facebook precisa estar entre 1 e 30 Reels por dia.')
                daily_limit=max(1,min(30,requested_limit)) if network=='facebook_page' else 5
                niche_experiment=None
                raw_experiment=data.get('niche_experiment')
                if raw_experiment is not None:
                    if network!='instagram':
                        raise ValueError('O teste de nicho está disponível somente para perfis Instagram.')
                    if len(videos)!=5:
                        raise ValueError('O teste de nicho precisa de exatamente 5 Reels diferentes.')
                    if not isinstance(raw_experiment,dict) or raw_experiment.get('days')!=3:
                        raise ValueError('O teste de nicho agenda os mesmos 5 Reels durante 3 dias consecutivos.')
                    start_day=raw_experiment.get('start_date')
                    try:
                        parsed_day=datetime.strptime(start_day,'%Y-%m-%d').date()
                    except (TypeError,ValueError):
                        raise ValueError('Escolha uma data válida para o primeiro dia do teste.')
                    if parsed_day<datetime.now().date():
                        raise ValueError('O primeiro dia do teste não pode estar no passado.')
                    times=raw_experiment.get('times')
                    if (not isinstance(times,list) or len(times)!=5 or
                            any(not isinstance(value,str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',value) for value in times) or
                            len(set(times))!=5):
                        raise ValueError('O teste precisa de 5 horários diferentes e válidos por dia.')
                    niche_experiment={'days':3,'start_date':parsed_day.isoformat(),'times':times}
                    delivery_mode='now'
                with app.mlabs.db() as db:
                    blocked=app.mlabs.access_block_reason(db,account)
                if blocked:raise ValueError(blocked)
                pipeline_id=secrets.token_hex(16)
                auto_schedule=dict(id=pipeline_id,profile=profile['id'],delivery_mode=delivery_mode,
                                   network=network,facebook_daily_limit=daily_limit,
                                    caption=caption,caption_snapshot=True,niche_experiment=niche_experiment,
                                    direct_mlabs=bool(niche_experiment))
                direct_niche=bool(niche_experiment)
                app.mlabs.register_auto_pipeline(pipeline_id,profile,
                                                 ('Baixando 5 vídeos originais para envio direto à mLabs; sem edição ou render.' if direct_niche else 'Downloads, edição e renderização em andamento.'),
                                                 network=network,daily_limit=daily_limit)
            base=profile.get('folder') or studio.settings['pasta']
            try:
                studio.enqueue_batch([v.id for v in videos],base,profile['handle'],app.editor,videos=videos,
                                     prepare_profile=(None if direct_niche else render_profile if action in ('prepare','viral','auto-publish') else None),
                                     after=lambda success:baskets.remove(profile['id'],success),transfer_profile=profile['id'],
                                     origin=('viral_'+viral_mode) if viral_mode and not direct_niche else 'manual',viral_mode=viral_mode if not direct_niche else '',
                                     profile_target=profile['handle'],search_context={},auto_schedule=auto_schedule,
                                     edit_options=None if direct_niche else data.get('edit_options'),direct_mlabs=direct_niche)
            except Exception as error:
                if auto_schedule:
                    app.mlabs.update_auto_pipeline(auto_schedule['id'],'Pausado',str(error)[:240])
                raise
        else:return jsonify(error='Ação não encontrada.'),404
        return jsonify(ok=True)
