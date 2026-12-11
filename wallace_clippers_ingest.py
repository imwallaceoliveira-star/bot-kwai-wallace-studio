"""Private, local-only media library for Clipadores.

Files are explicitly uploaded in small chunks or handed off from the existing
Explore download queue. No import action schedules, publishes or changes mLabs.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from flask import jsonify, request
from wallace_editor import probe

MAX_VIDEO=300_000_000
CHUNK_MAX=5*1024*1024
MAX_EXPLORE_ITEMS=30
_UPLOAD_LOCK=threading.RLock()
_ID=re.compile(r'^[a-f0-9]{32}$')


def _profile(editor, pid):
    if not isinstance(pid,str) or not pid:
        raise ValueError('Escolha o perfil Instagram de destino.')
    profile=editor.profile(pid)
    if (not profile or profile.get('archived') or
        profile.get('platform','instagram')!='instagram' or
        profile.get('identity_mode')!='raw_clippers'):
        raise ValueError('Selecione uma conta Instagram salva em Sem identidade.')
    return profile


def setup(editor):
    with editor.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS clippers_assets
                   (id TEXT PRIMARY KEY, profile TEXT NOT NULL, path TEXT NOT NULL,
                   origin TEXT NOT NULL, created REAL NOT NULL,
                   filename TEXT NOT NULL DEFAULT '')""")
        db.execute("""CREATE TABLE IF NOT EXISTS clippers_uploads
                   (id TEXT PRIMARY KEY, profile TEXT NOT NULL, path TEXT NOT NULL,
                   filename TEXT NOT NULL, declared_size INTEGER NOT NULL,
                   received INTEGER NOT NULL, created REAL NOT NULL)""")
        columns={col[1] for col in db.execute('PRAGMA table_info(clippers_assets)')}
        if 'filename' not in columns:
            db.execute("ALTER TABLE clippers_assets ADD COLUMN filename TEXT NOT NULL DEFAULT ''")
    root=editor.root/'clipadores_midias'
    root.mkdir(parents=True,exist_ok=True)
    return root


def assets(editor,limit=300):
    root=(editor.root/'clipadores_midias').resolve()
    with editor.db() as db:
        rows=db.execute('SELECT id,profile,path,origin,created,filename FROM clippers_assets ORDER BY created DESC LIMIT ?', (limit,)).fetchall()
    out=[]
    for asset_id,pid,raw_path,origin,created,filename in rows:
        p=Path(raw_path)
        try:
            if not p.is_file() or p.suffix.lower()!='.mp4' or not p.resolve().is_relative_to(root):
                continue
            size=p.stat().st_size
        except OSError:continue
        if 1024<=size<=MAX_VIDEO:
            out.append(dict(id=asset_id,profile=pid,filename=Path(filename).name if filename else p.name,
                            size=size,created=created,path=str(p.resolve()),origin=origin))
    return out


def _validate_video(path):
    path=Path(path)
    if not path.is_file() or not 1024<=path.stat().st_size<=MAX_VIDEO:
        raise ValueError('O vídeo deve ser um MP4 válido de até 300 MB.')
    # "MP4" extension alone is not enough: probe actual streams.
    with path.open('rb') as stream:
        if b'ftyp' not in stream.read(64):
            raise ValueError('Arquivo enviado não é um MP4 válido.')
    info=probe(path)
    if info['duration']>1800:
        raise ValueError('Limite de 30 minutos por vídeo nos Clipadores.')
    return info


def import_local(editor,pid,source,origin='explorar',name=None):
    """Copy trusted local content into a private Clipadores directory."""
    _profile(editor,pid)
    root=setup(editor)
    source=Path(source)
    if not source.is_file() or source.suffix.lower()!='.mp4':
        raise ValueError('Arquivo do Explorar indisponível ou não é MP4.')
    _validate_video(source)
    asset_id=uuid.uuid4().hex
    target=root/(asset_id+'.mp4')
    try:
        shutil.copyfile(source,target)
        _validate_video(target)
        with editor.db() as db:
            db.execute('INSERT INTO clippers_assets(id,profile,path,origin,created,filename) VALUES(?,?,?,?,?,?)',
                       (asset_id,pid,str(target.resolve()),origin,time.time(),Path(name or source.name).name[:180]))
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return asset_id


def _get_upload(db,token):
    if not isinstance(token,str) or not _ID.fullmatch(token):
        raise ValueError('Upload inválido.')
    row=db.execute('SELECT id,profile,path,filename,declared_size,received,created FROM clippers_uploads WHERE id=?',(token,)).fetchone()
    if not row:raise ValueError('Upload expirado ou inexistente.')
    return row


def register_ingest(app,studio):
    editor=app.editor
    root=setup(editor)
    tmp=root/'temporarios'
    tmp.mkdir(exist_ok=True)

    @app.post('/api/clippers/publish/upload/init')
    def clippers_upload_init():
        data=request.get_json(silent=True) or {}
        if not isinstance(data,dict):raise ValueError('Dados inválidos.')
        pid=data.get('profile')
        _profile(editor,pid)
        filename=data.get('filename')
        size=data.get('size')
        if not isinstance(filename,str) or not filename.lower().endswith('.mp4') or len(filename)>240:
            raise ValueError('Selecione um arquivo MP4.')
        if isinstance(size,bool) or not isinstance(size,int) or not 1024<=size<=MAX_VIDEO:
            raise ValueError('O MP4 deve ter entre 1 KB e 300 MB.')
        token=uuid.uuid4().hex
        path=tmp/(token+'.part')
        with _UPLOAD_LOCK:
            with editor.db() as db:
                db.execute('INSERT INTO clippers_uploads VALUES(?,?,?,?,?,?,?)',
                           (token,pid,str(path),Path(filename).name,size,0,time.time()))
            path.touch(exist_ok=False)
        return jsonify(ok=True,token=token,chunk_size=CHUNK_MAX)

    @app.post('/api/clippers/publish/upload/<token>/chunk')
    def clippers_upload_chunk(token):
        with _UPLOAD_LOCK:
            with editor.db() as db:
                _,_,path,_,total,received,created=_get_upload(db,token)
                if time.time()-created>3600:
                    raise ValueError('Upload expirado. Selecione o arquivo novamente.')
                offset=request.headers.get('X-Chunk-Offset','')
                if not offset.isdecimal() or int(offset)!=received:
                    raise ValueError('Parte fora de sequência. Reenvie o arquivo.')
                data=request.get_data(cache=False,as_text=False)
                if not 1<=len(data)<=CHUNK_MAX or received+len(data)>total:
                    raise ValueError('Parte do vídeo inválida ou acima do tamanho permitido.')
                with open(path,'ab') as stream:
                    stream.write(data)
                db.execute('UPDATE clippers_uploads SET received=? WHERE id=?',(received+len(data),token))
        return jsonify(ok=True,received=received+len(data),total=total)

    @app.post('/api/clippers/publish/upload/<token>/finish')
    def clippers_upload_finish(token):
        with _UPLOAD_LOCK:
            with editor.db() as db:
                _,pid,path,filename,total,received,_=_get_upload(db,token)
                _profile(editor,pid)
                if received!=total or not Path(path).is_file() or Path(path).stat().st_size!=total:
                    raise ValueError('O upload ainda não terminou.')
                _validate_video(path)
                asset_id=uuid.uuid4().hex
                dest=root/(asset_id+'.mp4')
                Path(path).replace(dest)
                db.execute('INSERT INTO clippers_assets(id,profile,path,origin,created,filename) VALUES(?,?,?,?,?,?)',
                           (asset_id,pid,str(dest.resolve()),'upload',time.time(),Path(filename).name[:180]))
                db.execute('DELETE FROM clippers_uploads WHERE id=?',(token,))
        return jsonify(ok=True,asset_id=asset_id)

    @app.post('/api/clippers/publish/upload/<token>/cancel')
    def clippers_upload_cancel(token):
        with _UPLOAD_LOCK:
            with editor.db() as db:
                _,_,path,_,_,_,_=_get_upload(db,token)
                db.execute('DELETE FROM clippers_uploads WHERE id=?',(token,))
            Path(path).unlink(missing_ok=True)
        return jsonify(ok=True)

    @app.post('/api/clippers/publish/from-explore')
    def from_explore():
        data=request.get_json(silent=True) or {}
        if not isinstance(data,dict):raise ValueError('Dados inválidos.')
        pid=data.get('profile')
        _profile(editor,pid)
        ids=data.get('ids')
        if not isinstance(ids,list) or not 1<=len(ids)<=MAX_EXPLORE_ITEMS or any(not isinstance(i,str) or len(i)>180 for i in ids):
            raise ValueError('Selecione de 1 a 30 vídeos do Explorar.')
        ids=list(dict.fromkeys(ids))
        sid=data.get('session_id')
        with studio.lock:
            session=studio.explore_sessions.get(sid) if isinstance(sid,str) else None
            found={}
            if session:
                found.update(session.get('records') or {})
            found.update(studio.records)
            if any(item not in found for item in ids):
                raise ValueError('Um vídeo não está mais disponível no Explorar. Atualize os resultados.')
            videos=[found[item] for item in ids]
            # Selected videos must be server-owned, never submitted as arbitrary URLs.
            source_context=dict((session or {}).get('context') or studio.context or {})
        job_id=uuid.uuid4().hex[:12]
        dest=editor.root/'clipadores_downloads'
        # This callback only imports local downloaded media, never publishes.
        def received(successes):
            with studio.lock:
                jobs={k:dict(v) for k,v in studio.jobs.items()}
            for vid in successes:
                for path in jobs.get(vid,{}).get('outputs') or []:
                    try:import_local(editor,pid,path,'explorar')
                    except Exception:continue

        started=studio.enqueue_batch(
            ids,str(dest),job_id,videos=videos,
            after=received,origin='clipadores',
            search_context=source_context,
            download_profiles=['clippers_'+pid],
        )
        return jsonify(ok=True,started=bool(started),received=len(ids),
                       message='Baixando os vídeos selecionados para Clipadores. Atualize a seção após a fila terminar.')
