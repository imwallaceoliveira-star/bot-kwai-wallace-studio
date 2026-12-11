"""Clipadores -> published Editor raw MP4 -> existing mLabs Instagram worker.

No uploads happen during GET/preview. POST requires explicit confirmation,
a saved Instagram profile, a linked mLabs account and a completed raw export.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from flask import jsonify, request, send_file

HANDLE=re.compile(r'^@[A-Za-z0-9._]{1,30}$')


def raw_assets(editor, limit=100):
    profiles={p['id']:p for p in editor.profiles()
              if p.get('platform','instagram')=='instagram'
              and p.get('identity_mode')=='raw_clippers'
              and not p.get('archived')}
    found=[]
    if not profiles:return profiles,found
    with editor.db() as db:
        rows=db.execute('SELECT profile,path,created FROM exports ORDER BY created DESC LIMIT 1000').fetchall()
    for profile_id,path,created in rows:
        if profile_id not in profiles or not isinstance(path,str):
            continue
        video=Path(path)
        try:
            if not video.is_file() or video.suffix.lower()!='.mp4' or not video.name.startswith('clippers_raw_'):
                continue
            size=video.stat().st_size
        except OSError:continue
        if not 1000<=size<=300_000_000:continue
        found.append(dict(id=hashlib.sha256(str(video.resolve()).encode('utf8')).hexdigest()[:24],
                          profile=profile_id,filename=video.name,size=size,
                          created=float(created),path=str(video.resolve())))
        if len(found)>=limit:break
    from wallace_clippers_ingest import assets
    existing=set(item['id'] for item in found)
    for clip in assets(editor,limit=250):
        if clip['profile'] in profiles and clip['id'] not in existing:
            found.append(clip)
    return profiles,found


def validate_request(data):
    if not isinstance(data,dict):raise ValueError('Solicitação inválida.')
    if data.get('confirm') is not True:
        raise ValueError('Confirme explicitamente a publicação antes de enviar à mLabs.')
    pid=data.get('profile')
    aid=data.get('asset')
    if not isinstance(pid,str) or not isinstance(aid,str) or len(aid) not in (24,32):
        raise ValueError('Escolha um perfil e um vídeo disponível nos Clipadores.')
    caption=data.get('caption')
    if not isinstance(caption,str) or not 1<=len(caption.strip())<=2200:
        raise ValueError('Escreva a legenda de 1 a 2.200 caracteres.')
    music=data.get('music','')
    collaborator=data.get('collaborator','')
    if not isinstance(music,str) or len(music.strip())>120 or not isinstance(collaborator,str):
        raise ValueError('Configurações avançadas inválidas.')
    music=music.strip()
    collaborator=collaborator.strip()
    if collaborator and not HANDLE.fullmatch(collaborator):
        raise ValueError('Informe um colaborador @usuario válido.')
    mode=data.get('mode')
    if mode not in ('now','scheduled'):
        raise ValueError('Escolha publicar agora ou agendar.')
    when=None
    if mode=='scheduled':
        value=data.get('when')
        if not isinstance(value,str):
            raise ValueError('Informe a data e hora do agendamento.')
        try:
            when=datetime.strptime(value,'%Y-%m-%dT%H:%M')
        except ValueError:
            raise ValueError('Data ou hora inválida.') from None
    return dict(profile=pid,asset=aid,caption=caption.strip(),
                music=music,collaborator=collaborator,mode=mode,when=when)


def register_clippers_publish(app, studio):
    from wallace_clippers_ingest import register_ingest
    from wallace_clippers_audio import register_audio_remix
    register_ingest(app,studio)
    register_audio_remix(app)
    @app.get('/api/clippers/publish/state')
    def clippers_publish_state():
        profiles,files=raw_assets(app.editor)
        mlabs=app.mlabs
        accounts={entry['id'] for entry in mlabs.accounts()}
        with mlabs.db() as db:
            ready={pid:pid in accounts and not mlabs.access_block_reason(db,pid) for pid in profiles}
        return jsonify(profiles=[
            dict(id=p['id'],handle=p.get('handle',''),name=p.get('name',''),
                 linked=ready[p['id']])
            for p in profiles.values()
        ],assets=[{key:value for key,value in file.items() if key!='path'} for file in files],
          capabilities=dict(caption=True,music='experimental',collaborator='experimental',
                            approval_required=True,live_tested=False))

    @app.get('/api/clippers/publish/video/<asset_id>')
    def clippers_publish_video(asset_id):
        if not isinstance(asset_id,str) or not re.fullmatch(r'[a-f0-9]{24}(?:[a-f0-9]{8})?',asset_id):
            return '',404
        _,assets=raw_assets(app.editor)
        item=next((f for f in assets if f['id']==asset_id),None)
        if not item:return '',404
        return send_file(item['path'],mimetype='video/mp4',conditional=True)

    @app.post('/api/clippers/publish/submit')
    def clippers_publish_submit():
        data=validate_request(request.get_json(silent=True) or {})
        profiles,files=raw_assets(app.editor)
        profile=profiles.get(data['profile'])
        if not profile:raise ValueError('Perfil Instagram sem identidade não encontrado. Salve-o no Editor.')
        asset=next((f for f in files if f['id']==data['asset'] and f['profile']==profile['id']),None)
        if not asset:raise ValueError('Vídeo indisponível. Envie um MP4 ou importe do Explorar novamente.')
        mlabs=app.mlabs
        account=mlabs.binding(profile['id'])
        if data['mode']=='scheduled':
            mlabs.ensure_calendar_fresh(profile['id'],months=3)
        with mlabs.lock,mlabs.db() as db:
            blocked=mlabs.access_block_reason(db,account)
            if blocked:raise ValueError(str(blocked))
        # Do not use per-account fixed captions: the Clipadores caption is authoritative.
        bid=mlabs.enqueue(profile,account,
            [dict(state='Concluído',path=asset['path'])],
            [data['when'].strftime('%Y-%m-%dT%H:%M')] if data['when'] else [],
            data['mode'],'free' if data['mode']=='scheduled' else 'standard',
            '',data['caption'],network='instagram',daily_limit=5)
        advanced=dict(music=data['music'],collaborator=data['collaborator'],
                      origin='clippers',asset_id=data['asset'])
        with mlabs.lock,mlabs.db() as db:
            db.execute('UPDATE batches SET advanced_json=?,status=? WHERE id=?',
                       (json.dumps(advanced,ensure_ascii=False),'Aguardando vaga',bid))
        mlabs.dispatch_waiting()
        return jsonify(ok=True,batch=bid,status='Aguardando vaga',
                       note='Lote encaminhado à mLabs; acompanhe o resultado. Música e collab exigem confirmação visual pelo worker.')
