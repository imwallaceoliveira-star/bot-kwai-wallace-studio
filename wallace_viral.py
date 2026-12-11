"""Simple local shortening for the Teste Viral flow."""
from __future__ import annotations
from pathlib import Path
from math import ceil
import hashlib
import subprocess
import time
import uuid

from wallace_core import Cancelled
from wallace_editor import executable, FLAGS, probe

THRESHOLD_SECONDS = 90.0
TARGET_SECONDS = 85.0

def processing_config(value):
    """Validate the duration controls carried by one Explore basket."""
    if value is None:
        return None
    if not isinstance(value,dict):
        raise ValueError('As opções de duração da cesta são inválidas.')
    preset=value.get('preset','original')
    if preset not in ('original','instagram','custom'):
        raise ValueError('Escolha um preset de duração válido.')
    shorten=value.get('shorten',False);multiply=value.get('multiply',False)
    if not isinstance(shorten,bool) or not isinstance(multiply,bool) or shorten and multiply:
        raise ValueError('Ative somente um modo: Encurtador ou Multiplicador.')
    minimum=value.get('minimum',30);maximum=value.get('maximum',45);target=value.get('target',38)
    for name,item in (('mínima',minimum),('máxima',maximum),('alvo',target)):
        if isinstance(item,bool) or not isinstance(item,(int,float)) or not 1<=float(item)<=600:
            raise ValueError('A duração '+name+' precisa estar entre 1 e 600 segundos.')
    minimum,maximum,target=map(lambda item:round(float(item),3),(minimum,maximum,target))
    if minimum>maximum or not minimum<=target<=maximum:
        raise ValueError('A duração-alvo precisa ficar entre os limites mínimo e máximo.')
    policy=value.get('exception_policy','keep_original')
    if policy not in ('keep_original','skip','review'):
        raise ValueError('Escolha uma política de exceção válida.')
    adjust=value.get('adjust_duration',preset!='original')
    preserve_short=value.get('preserve_short',True)
    preserve_audio=value.get('preserve_audio',True)
    preserve_scenes=value.get('preserve_scenes',True)
    if any(not isinstance(item,bool) for item in (adjust,preserve_short,preserve_audio,preserve_scenes)):
        raise ValueError('As opções de preservação precisam ser ativadas ou desativadas.')
    quality=value.get('quality','studio')
    if quality not in ('studio','1080','720'):
        raise ValueError('Escolha uma qualidade de saída válida.')
    return dict(preset=preset,adjust_duration=adjust,shorten=shorten,multiply=multiply,
                minimum=minimum,maximum=maximum,target=target,preserve_short=preserve_short,
                preserve_audio=preserve_audio,preserve_scenes=preserve_scenes,
                quality=quality,exception_policy=policy)

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()

def shorten(path, cancel, library=None, video_id=None, threshold=THRESHOLD_SECONDS, target=TARGET_SECONDS, preserve_audio=True, minimum=5, preserve_scenes=True, include_metadata=False):
    path = Path(path).resolve()
    info = probe(path)
    duration = float(info['duration'])
    if duration <= threshold:
        result=(path,False,duration)
        return (*result,dict(scene_aligned=False,scene_detection='não necessário')) if include_metadata else result

    clip_start=0.0;clip_duration=float(target);scene_aligned=False;scene_detection='desativado'
    if preserve_scenes:
        try:
            from wallace_video_tools import scenes
            stat=path.stat()
            suggestion=scenes(dict(path=str(path),size=stat.st_size,modified=stat.st_mtime_ns,
                                   duration=duration,start=0),cancel,maximum=float(target),minimum=float(minimum))
            first=(suggestion.get('segments') or [])[0]
            if first and float(minimum)-.5<=float(first['duration'])<=float(target)+.5:
                clip_start=float(first['start']);clip_duration=float(first['duration'])
                scene_aligned=first.get('reason')=='Mudança de cena'
                scene_detection='mudança de cena' if scene_aligned else 'limite de duração'
        except Cancelled:
            raise
        except Exception:
            # Scene analysis is only a preference. The exception policy in the
            # caller still protects a failed encode/validation.
            scene_detection='fallback contínuo'

    output=path.with_name(path.stem+'_encurtado_'+uuid.uuid4().hex[:8]+'.mp4')
    part = output.with_suffix('.part.mp4')
    part.unlink(missing_ok=True)
    command = [
        executable('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-ss',f'{clip_start:.3f}','-i', str(path),
        '-t', f'{clip_duration:.3f}',
        '-map', '0:v:0',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21',
        *(['-map','0:a:0?','-c:a','aac','-b:a','160k'] if preserve_audio else ['-an']),
        '-movflags', '+faststart',
        str(part),
    ]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=FLAGS)
    try:
        deadline = time.monotonic() + max(180, target * 12)
        while process.poll() is None:
            if cancel.wait(.15):
                process.kill()
                process.wait(timeout=10)
                raise Cancelled()
            if time.monotonic() > deadline:
                process.kill()
                process.wait(timeout=10)
                raise ValueError('O Teste Viral demorou demais para cortar este vídeo.')
        if process.returncode:
            error = (process.stderr.read() if process.stderr else b'').decode('utf-8', errors='replace')
            raise ValueError(('Não foi possível aplicar o Teste Viral. ' + error[-240:]).strip())
        result = probe(part)
        if result['duration'] > clip_duration + 1.5 or result['duration'] < min(float(minimum), clip_duration)-1.5:
            raise ValueError('O corte do Teste Viral não passou na verificação.')
        part.replace(output)
        # O original baixado continua intacto; o resultado é um derivado novo.
        final=(output,True,float(result['duration']))
        return (*final,dict(scene_aligned=scene_aligned,scene_detection=scene_detection,clip_start=clip_start)) if include_metadata else final
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        part.unlink(missing_ok=True)


def multiply(path, cancel, threshold=THRESHOLD_SECONDS, max_part=60.0, preserve_audio=True, minimum_part=5.0, preserve_scenes=True, include_metadata=False):
    """Divide vídeo longo em partes equilibradas de até 60s."""
    path = Path(path).resolve()
    total = float(probe(path)['duration'])
    if total <= threshold:
        result=([path],False,[total])
        return (*result,dict(scene_aligned=False,scene_detection='não necessário')) if include_metadata else result

    segments=None;scene_aligned=False;scene_detection='desativado'
    if preserve_scenes:
        try:
            from wallace_video_tools import scenes
            stat=path.stat()
            suggestion=scenes(dict(path=str(path),size=stat.st_size,modified=stat.st_mtime_ns,
                                   duration=total,start=0),cancel,maximum=float(max_part),minimum=float(minimum_part))
            segments=suggestion.get('segments') or None
            scene_aligned=any(part.get('reason')=='Mudança de cena' for part in (segments or []))
            scene_detection='mudança de cena' if scene_aligned else 'limite de duração'
        except Cancelled:
            raise
        except Exception:
            scene_detection='fallback contínuo'
    if segments:
        ranges=[(float(part['start']),float(part['duration'])) for part in segments]
    else:
        count = max(2, int(ceil(total / max_part)))
        balanced = total / count
        ranges=[(balanced*index,min(balanced,max(0.0,total-balanced*index))) for index in range(count)]
    temps, finals, durations = [], [], []
    try:
        count=len(ranges)
        for index,(start,wanted) in enumerate(ranges):
            temp = path.with_name(f'{path.stem}.viral.{index + 1:02d}.part.mp4')
            final = path.with_name(f'{path.stem}_parte{index + 1:02d}-de-{count:02d}_{uuid.uuid4().hex[:6]}.mp4')
            temp.unlink(missing_ok=True)
            temps.append(temp)
            command = [
                executable('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                '-ss', f'{start:.3f}', '-i', str(path), '-t', f'{wanted:.3f}',
                '-map', '0:v:0',
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21',
                *(['-map','0:a:0?','-c:a','aac','-b:a','160k'] if preserve_audio else ['-an']),
                '-movflags', '+faststart', str(temp),
            ]
            process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=FLAGS)
            deadline = time.monotonic() + max(180, wanted * 12)
            while process.poll() is None:
                if cancel.wait(.15):
                    process.kill(); process.wait(timeout=10); raise Cancelled()
                if time.monotonic() > deadline:
                    process.kill(); process.wait(timeout=10)
                    raise ValueError('O Multiplicador demorou demais para processar este vídeo.')
            if process.returncode:
                error = (process.stderr.read() if process.stderr else b'').decode('utf-8', errors='replace')
                raise ValueError(('Não foi possível multiplicar o vídeo. ' + error[-240:]).strip())
            actual = float(probe(temp)['duration'])
            if actual < max(3.0, wanted - 2.0) or actual > max_part + 1.5:
                raise ValueError(f'A parte {index + 1} do Multiplicador não passou na verificação.')
            finals.append(final); durations.append(actual)

        for final in finals:
            final.unlink(missing_ok=True)
        for temp, final in zip(temps, finals):
            temp.replace(final)
        # Keep the downloaded source so a later run can be reviewed or rendered again.
        result=(finals,True,durations)
        return (*result,dict(scene_aligned=scene_aligned,scene_detection=scene_detection)) if include_metadata else result
    except Exception:
        for temp in temps:
            temp.unlink(missing_ok=True)
        for final in finals:
            final.unlink(missing_ok=True)
        raise
    finally:
        for temp in temps:
            temp.unlink(missing_ok=True)
