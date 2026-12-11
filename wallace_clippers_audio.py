"""Clipadores: replace one local MP4 video's soundtrack with another's.

This is basic audio editing, not Meta/Instagram music-catalog linking.
Original MP4 files remain untouched. No publication or mLabs action is made.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

from flask import jsonify, request

from wallace_editor import executable, probe, FLAGS
from wallace_clippers_ingest import MAX_VIDEO, _validate_video, setup

AUDIO_LOCK=threading.Lock()
ID=re.compile(r'^[a-f0-9]{24}(?:[a-f0-9]{8})?$')
DURATION_MODES=('shortest','loop')



def _has_audio(path:Path)->bool:
    checked=subprocess.run([
        executable('ffprobe'),'-v','error',
        '-protocol_whitelist','file,pipe',
        '-select_streams','a:0','-show_entries','stream=index',
        '-of','csv=p=0',str(path)
    ],capture_output=True,timeout=30,creationflags=FLAGS)
    return checked.returncode==0 and bool(checked.stdout.strip())


def audio_details(path:Path)->dict:
    # The *audio stream*, not the reference video's container duration,
    # decides the trimming point. Never guess when the soundtrack is shorter.
    result=subprocess.run([
        executable('ffprobe'),'-v','error',
        '-protocol_whitelist','file,pipe','-select_streams','a:0',
        '-show_entries','stream=duration,codec_name','-of','json',str(path)
    ],capture_output=True,timeout=30,creationflags=FLAGS)
    if result.returncode:
        raise ValueError('Não foi possível ler a trilha de áudio de referência.')
    try:
        streams=json.loads(result.stdout).get('streams',[])
    except (ValueError,TypeError) as error:
        raise ValueError('Não foi possível ler os detalhes do áudio.') from error
    if not streams:
        raise ValueError('O vídeo escolhido como referência não contém áudio.')
    try:
        duration=float(streams[0].get('duration') or 0)
    except (ValueError,TypeError,IndexError,KeyError) as error:
        raise ValueError('Duração da trilha de áudio indisponível. Escolha outro MP4.') from error
    if not math.isfinite(duration) or not 0<duration<=1800:
        raise ValueError('Duração da trilha de áudio indisponível ou fora do limite.')
    return {'duration':duration,'codec':str(streams[0].get('codec_name') or '').lower()}


def build_remix(editor,profile_id,video_id,audio_id,duration_mode='shortest'):
    """Return a new Clipadores asset id, or raise a user-friendly ValueError."""
    from wallace_clippers_publish import raw_assets

    if not isinstance(profile_id,str) or not isinstance(video_id,str) or not isinstance(audio_id,str):
        raise ValueError('Selecione um perfil, vídeo principal e vídeo com áudio.')
    if not ID.fullmatch(video_id) or not ID.fullmatch(audio_id):
        raise ValueError('Um dos vídeos selecionados é inválido.')
    if not isinstance(duration_mode,str) or duration_mode not in DURATION_MODES:
        raise ValueError('Escolha cortar no mais curto ou repetir o áudio.')
    if video_id==audio_id:
        raise ValueError('Selecione dois vídeos diferentes para trocar o áudio.')

    profiles,all_files=raw_assets(editor)
    if profile_id not in profiles:
        raise ValueError('Escolha um perfil Instagram Sem identidade ativo.')

    by_id={x['id']:x for x in all_files if x.get('profile')==profile_id}
    video=by_id.get(video_id)
    soundtrack=by_id.get(audio_id)
    if not video or not soundtrack:
        raise ValueError('Vídeo ou fonte de áudio indisponível neste perfil.')
    principal=Path(video['path'])
    source=Path(soundtrack['path'])
    if principal.resolve()==source.resolve():
        raise ValueError('Selecione dois arquivos diferentes.')
    target_info=_validate_video(principal)
    _validate_video(source)
    source_audio=audio_details(source)
    reference_duration=source_audio['duration']

    duration=float(target_info['duration'])
    if not math.isfinite(duration) or duration<=0 or duration>1800:
        raise ValueError('Duração do vídeo principal fora do limite permitido.')
    output_duration=min(duration,reference_duration) if duration_mode=='shortest' else duration

    if not AUDIO_LOCK.acquire(blocking=False):
        raise ValueError('Uma troca de áudio já está em andamento. Aguarde a conclusão.')

    dest=None
    working=None
    try:
        root=setup(editor)
        identifier=uuid.uuid4().hex
        dest=root/(identifier+'.mp4')
        working=root/(identifier+'.working.mp4')
        # Mute the primary track by mapping video ONLY from input 0.
        # In 'shortest', never loop or stretch the reference audio. Cut both
        # to the shortest *actual* stream duration. 'loop' is opt-in only.
        args=[
            executable('ffmpeg'),'-hide_banner','-loglevel','error',
            '-nostdin','-y','-i',str(principal),
        ]
        if duration_mode=='loop':
            args.extend(['-stream_loop','-1'])
        # Preserve the audio bitstream unchanged for AAC source in shortest
        # mode; avoid needless AAC re-encoding. Other codecs need conversion.
        audio_copied=(duration_mode=='shortest' and source_audio['codec']=='aac')
        args.extend(['-i',str(source),'-map','0:v:0','-map','1:a:0','-c:v','copy'])
        if audio_copied:
            args.extend(['-c:a','copy'])
        else:
            args.extend(['-c:a','aac','-b:a','192k','-ac','2','-ar','44100'])
        args.extend(['-t',format(output_duration,'.3f'),
                     '-map_metadata','-1','-map_chapters','-1',
                     '-movflags','+faststart','-f','mp4',str(working)])
        try:
            done=subprocess.run(args,capture_output=True,timeout=360,creationflags=FLAGS)
        except subprocess.TimeoutExpired:
            raise ValueError('A troca de áudio excedeu o tempo limite. Tente um vídeo mais curto.') from None
        if done.returncode:
            raise ValueError('Não foi possível combinar os áudios destes vídeos.') from None
        _validate_video(working)
        if not _has_audio(working):
            raise ValueError('O MP4 gerado ficou sem trilha de áudio.')
        working.replace(dest)
        new_filename=Path(video.get('filename') or 'reel').stem[:85]+'_audio_substituido.mp4'
        with editor.db() as db:
            db.execute(
                """INSERT INTO clippers_assets
                   (id,profile,path,origin,created,filename)
                   VALUES(?,?,?,?,?,?)""",
                (identifier,profile_id,str(dest.resolve()),'audio_swap',time.time(),new_filename)
            )
        return dict(id=identifier,filename=new_filename,
                    source_filename=Path(soundtrack.get('filename') or '').name,
                     video_duration=duration,source_audio_duration=reference_duration,
                     final_duration=output_duration,duration_mode=duration_mode,
                     audio_copied=audio_copied,
                     video_trimmed=(duration_mode=='shortest' and reference_duration+0.05<duration),
                     audio_trimmed=reference_duration>duration+0.05,
                     audio_looped=(duration_mode=='loop' and reference_duration+0.05<duration))
    except Exception:
        if dest is not None:
            dest.unlink(missing_ok=True)
        raise
    finally:
        if working is not None:
            working.unlink(missing_ok=True)
        AUDIO_LOCK.release()


def register_audio_remix(app):
    @app.post('/api/clippers/publish/audio/remix')
    def clippers_audio_remix():
        body=request.get_json(silent=True) or {}
        if not isinstance(body,dict):
            raise ValueError('Solicitação inválida.')
        asset=build_remix(app.editor,
                          body.get('profile'),
                          body.get('video'),
                          body.get('audio_source'),
                          body.get('duration_mode','shortest'))
        return jsonify(ok=True,asset=asset,
                       message='MP4 novo gerado; áudio original do vídeo principal substituído. Não foi publicado.')
