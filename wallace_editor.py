"""Local batch compositor. Originals are read-only; only successful exports consume a slot."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from io import BytesIO
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
from flask import jsonify, request, send_file, Response
from wallace_core import Cancelled
from wallace_destination import destination
from wallace_template_cloner import cloned_template_overlay, clone_video_rect, normalize_template_clone, register_template_cloner

FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_RENDER_ENCODER = None
_RENDER_FFMPEG = None
_RENDER_ENCODER_LOCK = threading.Lock()

def executable(name):
    found = shutil.which(name)
    if not found and os.name == 'nt':
        found = next(iter(Path('C:/ffmpeg').glob('*/bin/' + name + '.exe')), None)
    if not found:
        raise ValueError('Instale o FFmpeg e o ffprobe para usar o editor.')
    return str(found)


def normalize_edit_options(value):
    """Validate the per-lot visual choices without changing old callers."""
    defaults = dict(cut_segments=True, remove_borders=True,
                    apply_headline=True, apply_template=True)
    if value is None:
        return defaults
    if not isinstance(value, dict):
        raise ValueError('As opções de edição do lote são inválidas.')
    aliases = {
        'cut_segments': ('cut_segments', 'cutSegments'),
        'remove_borders': ('remove_borders', 'removeBorders'),
        'apply_headline': ('apply_headline', 'applyHeadline'),
        'apply_template': ('apply_template', 'applyTemplate'),
    }
    result = dict(defaults)
    for target, keys in aliases.items():
        supplied = next((value[key] for key in keys if key in value), result[target])
        if not isinstance(supplied, bool):
            raise ValueError('As opções de edição do lote precisam ser booleanas.')
        result[target] = supplied
    return result


def _primary_instance_request(method, route, payload=None, upload=None):
    """Call the primary 8765 Studio locally, using its saved app session."""
    app_root=Path(__file__).resolve().parent
    try:
        runtime=json.loads((app_root/'wallace_runtime.json').read_text(encoding='utf-8'))
        port=int(runtime.get('port') or 0)
        token=str(runtime.get('token') or '')
    except (OSError,ValueError,TypeError) as error:
        raise ValueError('A instância 65 não está disponível agora.') from error
    if port!=8765 or not token:
        raise ValueError('Não encontrei a instância principal na porta 8765.')

    headers={'Cookie':'wallace_session='+token}
    if upload:
        path=Path(upload)
        boundary='----WallaceStudio'+uuid.uuid4().hex
        parts=[]
        for name,value in (payload or {}).items():
            parts.extend((f'--{boundary}\r\n'.encode(),
                          f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                          str(value).encode('utf-8'),b'\r\n'))
        filename=path.name.replace('"','')
        parts.extend((f'--{boundary}\r\n'.encode(),
                      f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode(),
                      b'Content-Type: image/jpeg\r\n\r\n',path.read_bytes(),b'\r\n',
                      f'--{boundary}--\r\n'.encode()))
        body=b''.join(parts)
        headers['Content-Type']='multipart/form-data; boundary='+boundary
    elif payload is not None:
        body=json.dumps(payload,ensure_ascii=False).encode('utf-8')
        headers['Content-Type']='application/json'
    else:
        body=None
    if method=='POST':
        headers['X-Wallace-App']='1'
    request=urllib.request.Request(
        f'http://127.0.0.1:{port}{route}',data=body,headers=headers,method=method,
    )
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=8) as response:
            result=json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as error:
        try:result=json.loads(error.read().decode('utf-8'))
        except (ValueError,UnicodeDecodeError):result={}
        raise ValueError(result.get('error') or f'A instância 65 recusou a transferência (HTTP {error.code}).') from error
    except (urllib.error.URLError,TimeoutError,OSError,ValueError) as error:
        raise ValueError('Não consegui acessar a instância 65. Confira se ela está aberta e tente novamente.') from error
    if not isinstance(result,dict):
        raise ValueError('A instância 65 respondeu em um formato inesperado.')
    return result


def _primary_profile_match(profile):
    result=_primary_instance_request('GET','/api/editor/catalog')
    profiles=result.get('profiles') if isinstance(result.get('profiles'),list) else []
    profile_id=str(profile.get('id') or '')
    handle=str(profile.get('handle') or '').strip().lstrip('@').casefold()
    platform=str(profile.get('platform') or 'instagram')
    for candidate in profiles:
        if not isinstance(candidate,dict):
            continue
        same_id=bool(profile_id and candidate.get('id')==profile_id)
        same_handle=(str(candidate.get('platform') or 'instagram')==platform and
                     str(candidate.get('handle') or '').strip().lstrip('@').casefold()==handle)
        if same_id or same_handle:
            return dict(id=candidate.get('id'),handle=candidate.get('handle') or '',
                        name=candidate.get('name') or '',archived=bool(candidate.get('archived')))
    return None


def _primary_data_root():
    """Resolve the 8765 data root used by the paired local Studio instance."""
    root=Path(__file__).resolve().parent
    try:
        runtime=json.loads((root/'wallace_runtime.json').read_text(encoding='utf-8'))
        if int(runtime.get('port') or 0)!=8765:
            raise ValueError
    except (OSError,ValueError,TypeError) as error:
        raise ValueError('Não consegui localizar a pasta de dados da instância 65.') from error
    if not (root/'studio_mlabs'/'queue.sqlite3').is_file():
        raise ValueError('A pasta de sessões da instância 65 não foi encontrada.')
    return root


def _chrome_user_data_dirs():
    """Read Chrome profile paths in memory only; never log cookies or browser data."""
    if os.name!='nt':
        return []
    script=("$ErrorActionPreference='Stop'; "
            "$items=@(Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
            "ForEach-Object { $_.CommandLine }); "
            "ConvertTo-Json -InputObject $items -Compress")
    try:
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
                              capture_output=True,text=True,timeout=15,creationflags=FLAGS)
    except (OSError,subprocess.SubprocessError) as error:
        raise ValueError('Não consegui conferir se as janelas Chrome desta conta estão fechadas.') from error
    if result.returncode:
        raise ValueError('Não consegui conferir se as janelas Chrome desta conta estão fechadas.')
    try:
        values=json.loads(result.stdout.strip() or '[]')
    except (TypeError,ValueError) as error:
        raise ValueError('Não consegui conferir se as janelas Chrome desta conta estão fechadas.') from error
    if isinstance(values,str):
        values=[values]
    return [value for value in values if isinstance(value,str)]


def _chrome_profile_in_use(directory):
    directory=Path(directory).resolve()
    if any((directory/name).exists() for name in ('SingletonLock','SingletonCookie','SingletonSocket','LOCK')):
        return True
    expected=os.path.normcase(str(directory))
    pattern=re.compile(r"--user-data-dir(?:=|\s+)(?:\"([^\"]+)\"|'([^']+)'|([^\s]+))",re.I)
    for command in _chrome_user_data_dirs():
        match=pattern.search(command)
        if not match:
            continue
        value=next((part for part in match.groups() if part), '')
        try:
            if os.path.normcase(str(Path(value).resolve()))==expected:
                return True
        except (OSError,ValueError):
            continue
    return False


def _stage_browser_profile(source,destination):
    """Copy one isolated Chrome profile to a temporary path, before changing 65."""
    source=Path(source).resolve()
    destination=Path(destination).resolve()
    if not source.is_dir():
        raise ValueError('Não encontrei uma sessão de navegador salva para esta conta na 66.')
    if source==destination:
        raise ValueError('A origem e o destino da sessão de navegador são iguais.')
    if _chrome_profile_in_use(source) or _chrome_profile_in_use(destination):
        raise ValueError('Feche as janelas Chrome desta conta nas instâncias 66 e 65 e tente novamente. Nenhum dado foi alterado.')
    destination.parent.mkdir(parents=True,exist_ok=True)
    staging=destination.parent/('.'+destination.name+'.transfer-'+uuid.uuid4().hex)
    try:
        shutil.copytree(source,staging)
    except OSError as error:
        shutil.rmtree(staging,ignore_errors=True)
        raise ValueError('Não consegui copiar a sessão salva do navegador. Nenhuma conta foi alterada.') from error
    if not any(staging.iterdir()):
        shutil.rmtree(staging,ignore_errors=True)
        raise ValueError('A sessão do navegador da 66 está vazia. Faça login nela antes de transferir.')
    return dict(source=source,destination=destination,staging=staging,backup=None,committed=False)


def _commit_browser_profile(plan):
    destination=plan['destination']
    staging=plan['staging']
    backup=None
    if destination.exists():
        backup_root=destination.parent/'access_backups'
        backup_root.mkdir(parents=True,exist_ok=True)
        backup=backup_root/(destination.name+'_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8])
        destination.rename(backup)
    try:
        staging.rename(destination)
    except OSError:
        if backup and backup.exists() and not destination.exists():
            backup.rename(destination)
        raise ValueError('Não consegui ativar a sessão copiada na 65. A sessão anterior foi preservada.')
    plan['backup']=backup
    plan['committed']=True
    return str(backup) if backup else ''


def _rollback_browser_profile(plan):
    staging=plan.get('staging')
    if staging and Path(staging).exists():
        shutil.rmtree(staging,ignore_errors=True)
    if not plan.get('committed'):
        return
    destination=Path(plan['destination'])
    backup=plan.get('backup')
    if destination.exists():
        shutil.rmtree(destination,ignore_errors=True)
    if backup and Path(backup).exists() and not destination.exists():
        Path(backup).rename(destination)


def _saved_browser_profile_path(mlabs,profile_id):
    account=str(mlabs.binding(profile_id) or '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',account):
        raise ValueError('O identificador da sessão deste perfil não é válido.')
    return Path(mlabs.root).resolve()/('chrome_'+account)


def _primary_profile_has_active_work(profile_id):
    mlabs_state=_primary_instance_request('GET','/api/mlabs/state')
    active_batches={str(value) for value in mlabs_state.get('running_batches',[]) if value}
    for batch in mlabs_state.get('batches',[]):
        if not isinstance(batch,dict) or str(batch.get('account') or '')!=str(profile_id):
            continue
        if str(batch.get('id') or '') in active_batches or batch.get('remote_active'):
            return True
    active_statuses={'Renderizando','Enviando à mLabs','Confirmando canal Instagram Reels',
                     'Substituindo a legenda','Publicando'}
    if any(isinstance(job,dict) and str(job.get('profile') or '')==str(profile_id)
           and job.get('status') in active_statuses
           for job in mlabs_state.get('automation_jobs',[])):
        return True
    editor_state=_primary_instance_request('GET','/api/editor/state')
    return any(isinstance(row,dict) and str(row.get('profile') or '')==str(profile_id)
               and row.get('status') in ('Na fila','Renderizando','Pausado')
               for row in editor_state.get('render_queue',[]))

def render_encoder():
    """Prefer a working NVIDIA encoder; keep a fast software fallback."""
    global _RENDER_ENCODER, _RENDER_FFMPEG
    if _RENDER_ENCODER is not None:
        return _RENDER_ENCODER
    with _RENDER_ENCODER_LOCK:
        if _RENDER_ENCODER is not None:
            return _RENDER_ENCODER
        _RENDER_ENCODER = 'libx264'
        if os.name == 'nt':
            candidates=[Path(executable('ffmpeg'))]
            # New FFmpeg builds can require a newer NVENC driver API than the
            # NVIDIA driver installed on this PC. Prefer a compatible ffmpeg-static
            # already present in Downloads before falling back to CPU encoding.
            downloads=Path.home()/'Downloads'
            if downloads.is_dir():
                candidates.extend(downloads.glob('*/node_modules/ffmpeg-static/ffmpeg.exe'))
            seen=set()
            for candidate in candidates:
                candidate=Path(candidate)
                key=str(candidate.resolve()).casefold()
                if key in seen or not candidate.is_file():
                    continue
                seen.add(key)
                command = [str(candidate), '-hide_banner', '-loglevel', 'error', '-nostdin',
                           '-f', 'lavfi', '-i', 'color=c=black:s=256x256:r=1:d=1', '-frames:v', '1', '-an',
                           '-c:v', 'h264_nvenc', '-preset', 'p2', '-f', 'null', '-']
                try:
                    result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                            timeout=10, creationflags=FLAGS)
                    if result.returncode == 0:
                        _RENDER_ENCODER = 'h264_nvenc'
                        _RENDER_FFMPEG = str(candidate.resolve())
                        break
                except (OSError, subprocess.SubprocessError):
                    pass
    return _RENDER_ENCODER

def render_ffmpeg():
    """Return the FFmpeg binary whose NVENC API passed the compatibility probe."""
    render_encoder()
    return _RENDER_FFMPEG or executable('ffmpeg')

def video_encoder_args(encoder=None):
    """Prefer the fastest NVENC preset while keeping the editor's quality target."""
    encoder = encoder or render_encoder()
    if encoder == 'h264_nvenc':
        return ['-c:v','h264_nvenc','-preset','p2','-tune','hq','-rc','vbr','-cq','21','-b:v','0']
    return ['-c:v','libx264','-preset','ultrafast','-crf','21']

def _replace_video_encoder(command, encoder):
    """Replace only the video encoder options, preserving the render graph."""
    start=command.index('-c:v')
    markers=[command.index(flag,start+1) for flag in ('-pix_fmt','-r','-movflags') if flag in command[start+1:]]
    if not markers:
        raise ValueError('Não foi possível preparar a nova tentativa de renderização.')
    end=min(markers)
    return command[:start]+video_encoder_args(encoder)+command[end:]

def _run_render_process(command, cancel, timeout_seconds, capture_stderr=False):
    """Run FFmpeg without buffering output, optionally keeping only its stderr tail."""
    stderr_tail=bytearray()
    process=subprocess.Popen(command,stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE if capture_stderr else subprocess.DEVNULL,
                             creationflags=FLAGS)
    reader=None
    if capture_stderr:
        def drain_stderr():
            try:
                while True:
                    chunk=process.stderr.read(8192)
                    if not chunk:
                        break
                    stderr_tail.extend(chunk)
                    if len(stderr_tail)>65536:
                        del stderr_tail[:-65536]
            except (OSError,ValueError):
                pass
        reader=threading.Thread(target=drain_stderr,name='wallace-ffmpeg-stderr',daemon=True)
        reader.start()
    try:
        deadline=time.monotonic()+timeout_seconds
        while process.poll() is None:
            if cancel.wait(.15):
                raise Cancelled()
            if time.monotonic()>deadline:
                raise ValueError('A renderização demorou demais; tente um vídeo menor.')
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        if reader is not None:
            reader.join(timeout=5)
            if reader.is_alive() and process.stderr:
                process.stderr.close()
                reader.join(timeout=1)
    if capture_stderr:
        return process.returncode,stderr_tail.decode('utf-8',errors='replace').strip()
    return process.returncode

def _ffmpeg_error_detail(stderr):
    """Keep a compact, useful diagnostic while bounding queue/database growth."""
    lines=[line.strip() for line in str(stderr or '').replace('\r','\n').splitlines() if line.strip()]
    if not lines:
        return 'O FFmpeg encerrou sem informar detalhes.'
    return ' | '.join(lines[-8:])[:1400]

def _render_failure_message(failure_message, attempts):
    details=[]
    for encoder,returncode,stderr in attempts:
        detail=_ffmpeg_error_detail(stderr)
        if len(detail)>680:
            detail=detail[-680:]
        details.append(f'{encoder} (código {returncode}): {detail}')
    return f"{failure_message} Diagnóstico: {'; '.join(details)}"[:1800]

def _run_render_with_fallback(command, cancel, timeout_seconds, job=None,
                              failure_message='O FFmpeg não conseguiu renderizar este arquivo. Confira o recorte e o vídeo original.'):
    """Retry an NVENC failure once with CPU encoding; retain bounded FFmpeg diagnostics."""
    try:
        encoder=command[command.index('-c:v')+1]
    except ValueError:
        encoder=''
    result,stderr=_run_render_process(command,cancel,timeout_seconds,capture_stderr=True)
    if result==0:
        return
    attempts=[(encoder or 'encoder selecionado',result,stderr)]
    if encoder=='h264_nvenc' and not cancel.is_set():
        fallback=_replace_video_encoder(command,'libx264')
        Path(str(fallback[-1])).unlink(missing_ok=True)
        if isinstance(job,dict):
            job.update(encoder='libx264',preset='ultrafast',encoder_fallback_from='h264_nvenc')
        result,stderr=_run_render_process(fallback,cancel,timeout_seconds,capture_stderr=True)
        if result==0:
            return
        attempts.append(('libx264 (CPU)',result,stderr))
    raise ValueError(_render_failure_message(failure_message,attempts))

def probe(path):
    r = subprocess.run([executable('ffprobe'), '-v', 'error', '-protocol_whitelist', 'file,pipe',
        '-show_streams', '-show_format', '-of', 'json', str(path)], capture_output=True, timeout=30, creationflags=FLAGS)
    if r.returncode:
        raise ValueError('Não foi possível ler este vídeo.')
    data = json.loads(r.stdout)
    video = next((s for s in data['streams'] if s['codec_type'] == 'video'), None)
    if not video:
        raise ValueError('O arquivo não contém vídeo.')
    duration = float(data.get('format', {}).get('duration') or video.get('duration') or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('Duração do vídeo indisponível.')
    return dict(width=video['width'], height=video['height'], duration=duration)

FONT_DIRECTORY = Path(__file__).resolve().parent/'static'/'fonts'

def font(size, bold=False, family='arial'):
    family = str(family or 'arial').strip().casefold()
    packaged = {
        'inter': FONT_DIRECTORY/('Inter-Bold.woff' if bold else 'Inter-Regular.woff'),
        'montserrat': FONT_DIRECTORY/('Montserrat-Bold.woff' if bold else 'Montserrat-Regular.woff'),
    }
    paths = ([packaged[family]] if family in packaged else []) + [
             Path('C:/Windows/Fonts') / ('arialbd.ttf' if bold else 'arial.ttf'),
             Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if bold else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')]
    for p in paths:
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default(size=size)

def lines(text, draw, face, width):
    result = ['']
    for word in text.split():
        parts=[]; part=''
        for character in word:
            candidate=part+character
            if part and draw.textlength(candidate,font=face)>width:
                parts.append(part);part=character
            else:part=candidate
        if part:parts.append(part)
        for part in parts:
            candidate=(result[-1]+' '+part).strip()
            if draw.textlength(candidate,font=face)>width:result.append(part)
            else:result[-1]=candidate
    return result

def headline_layout(text, width=864):
    if len(text)>280:
        raise ValueError('A headline pode ter até 280 caracteres.')
    measure=ImageDraw.Draw(Image.new('RGB',(1,1)))
    for size in (48,46,44,42,40,38,36,34,32,30,28):
        face=font(size,True)
        wrapped=lines(text,measure,face,width)
        if len(wrapped)<=10:
            bounds=face.getbbox('Ag')
            height=bounds[3]-bounds[1]
            return face,wrapped,max(44,size+12),height
    raise ValueError('Reduza um pouco o texto da headline para caber no template.')


def viral_overlay(profile, headline, avatar=None):
    """Black editorial preset, kept separate from the existing classic template."""
    im = Image.new('RGBA', (1080, 1920), '#000000')
    draw = ImageDraw.Draw(im)
    logo_size = 104
    left, top = 66, 75
    draw.ellipse((left-3, top-3, left+logo_size+3, top+logo_size+3), fill='#f5af36')
    if avatar and Path(avatar).is_file():
        try:
            with Image.open(avatar) as original:
                photo = ImageOps.fit(ImageOps.exif_transpose(original).convert('RGB'),
                                     (logo_size, logo_size), method=Image.Resampling.LANCZOS)
            mask = Image.new('L', (logo_size, logo_size))
            ImageDraw.Draw(mask).ellipse((0, 0, logo_size-1, logo_size-1), fill=255)
            im.paste(photo, (left, top), mask)
        except (OSError, ValueError):
            draw.ellipse((left, top, left+logo_size, top+logo_size), fill='#424242')
    else:
        draw.ellipse((left, top, left+logo_size, top+logo_size), fill='#424242')
        initial = (profile.get('name') or 'P')[:1].upper()
        face = font(49, True)
        bounds = draw.textbbox((0, 0), initial, font=face)
        draw.text((left+(logo_size-(bounds[2]-bounds[0]))/2,
                   top+(logo_size-(bounds[3]-bounds[1]))/2-bounds[1]),
                  initial, fill='#ffffff', font=face)

    name = str(profile.get('name') or 'Seu perfil')
    handle = str(profile.get('handle') or '@seuperfil')
    name_size = round(41*visual_number(profile.get('identity_name_scale'), 100, 60, 160)/100)
    reserved = 65 if profile.get('verified') else 0
    while name_size > 19 and draw.textlength(name, font=font(name_size, True)) > 1020-196-reserved:
        name_size -= 1
    name_face = font(name_size, True)
    draw.text((196, 81), name, fill='#ffffff', font=name_face)
    if profile.get('verified'):
        x = min(1020-36, 196 + int(draw.textlength(name, font=name_face)) + 15)
        y = 84
        draw.ellipse((x, y, x+32, y+32), fill='#1597e5')
        draw.line((x+8,y+17,x+14,y+23),fill='white',width=4)
        draw.line((x+14,y+23,x+25,y+9),fill='white',width=4)
    handle_size = round(30*visual_number(profile.get('identity_handle_scale'), 100, 60, 160)/100)
    while handle_size > 16 and draw.textlength(handle,font=font(handle_size,True)) > 824:
        handle_size -= 1
    draw.text((196, 139), handle, fill='#b6b6b6', font=font(handle_size, True))

    slot_top, _ = video_slot(profile, headline, None)
    if profile.get('phrase_enabled', True) and headline.strip():
        face, wrapped, gap, _ = viral_headline_layout(headline)
        for index, line in enumerate(wrapped):
            draw.text((66, 236 + index*gap), line, fill='#ffffff', font=face)
    draw.rectangle((0, slot_top, 1079, 1919), fill=(0, 0, 0, 0))
    if profile.get('watermark', False):
        mark_face = font(32)
        w = draw.textlength(handle, font=mark_face)
        draw.text((max(35, 1020-w), 1120), handle, font=mark_face,
                  fill=(255,255,255,170), stroke_width=1, stroke_fill=(0,0,0,150))
    return im

def footer_subtitle_layout(text, size='small', width=900):
    if len(text) > 120:
        raise ValueError('O subtítulo do rodapé pode ter até 120 caracteres.')
    face = font(24 if size == 'small' else 31, True)
    measure = ImageDraw.Draw(Image.new('RGB', (1, 1)))
    wrapped = lines(text, measure, face, width)
    if len(wrapped) > 2:
        raise ValueError('Reduza o subtítulo do rodapé para caber em até duas linhas.')
    bounds = face.getbbox('Ag')
    line_height = bounds[3] - bounds[1]
    return face, wrapped, line_height + 7

def color_rgb(value, fallback='#080808', strict=False):
    value = str(value or '')
    if len(value) == 7 and value.startswith('#'):
        try:
            return tuple(int(value[i:i+2], 16) for i in (1, 3, 5))
        except ValueError:
            pass
    if strict:
        raise ValueError('Escolha uma cor válida para o template.')
    return tuple(int(fallback[i:i+2], 16) for i in (1, 3, 5))

def visual_number(value, default, minimum, maximum, strict=False):
    try:
        number = float(value)
    except (TypeError, ValueError):
        if strict:
            raise ValueError('Um ajuste visual do template está inválido.')
        number = float(default)
    if not math.isfinite(number) or not minimum <= number <= maximum:
        if strict:
            raise ValueError('Um ajuste visual do template está fora do limite permitido.')
        number = float(default)
    return int(round(number))

VIRAL_HEADER_DEFAULTS = {
    'identity_group_x':0,'identity_group_y':0,'logo_x':0,'logo_y':183,
    'logo_diameter':190,'logo_border':4,'identity_gap':14,
    'name_x':0,'name_y':0,'name_size':60,
    'headline_x':0,'headline_y':434,'headline_size':55,'headline_weight':700,
    'headline_letter_spacing':-0.5,'headline_line_height':1.25,'headline_max_width':990,
    'header_height':602,'background_mode':'solid','background_opacity':92,'font_family':'arial','headline_color':'#ffffff',
}

def viral_header_config(data=None, previous=None, strict=False):
    """Normalize the profile-scoped geometry for the shared viral-header renderer."""
    data=data if isinstance(data,dict) else {}
    previous=previous if isinstance(previous,dict) else {}
    supplied=data.get('viral_header_settings',previous.get('viral_header_settings',{}))
    if not isinstance(supplied,dict):
        if strict:raise ValueError('Os ajustes do Cabeçalho Viral precisam estar em um objeto válido.')
        supplied={}
    result=dict(VIRAL_HEADER_DEFAULTS)
    limits={
        'identity_group_x':(-400,400),'identity_group_y':(-300,300),
        'logo_x':(-300,300),'logo_y':(0,600),'logo_diameter':(40,400),'logo_border':(0,20),'identity_gap':(0,120),
        'name_x':(-400,400),'name_y':(-300,300),'name_size':(16,120),
        'headline_x':(-500,500),'headline_y':(0,580),'headline_size':(20,110),'headline_weight':(400,700),
        'headline_letter_spacing':(-4,8),'headline_line_height':(0.8,2.0),'headline_max_width':(200,1060),
        'header_height':(300,1200),'background_opacity':(0,100),
    }
    integer_fields={key for key in limits if key not in ('headline_letter_spacing','headline_line_height')}
    for key,(minimum,maximum) in limits.items():
        value=supplied.get(key,result[key])
        try:number=float(value)
        except (TypeError,ValueError):number=float('nan')
        if not math.isfinite(number) or number<minimum or number>maximum:
            if strict:raise ValueError(f'O ajuste visual “{key}” está fora do intervalo permitido.')
            number=float(result[key])
        result[key]=int(round(number)) if key in integer_fields else number
    family=str(supplied.get('font_family',result['font_family']) or 'arial').strip().casefold()
    if family not in ('arial','inter','montserrat'):
        if strict:raise ValueError('Escolha Arial, Inter ou Montserrat para o Cabeçalho Viral.')
        family='arial'
    result['font_family']=family
    mode=str(supplied.get('background_mode',result['background_mode']) or 'solid').strip().casefold()
    if mode not in ('solid','video_dark'):
        if strict:raise ValueError('Escolha fundo sólido ou vídeo escurecido no Cabeçalho Viral.')
        mode='solid'
    result['background_mode']=mode
    result['headline_color']=str(supplied.get('headline_color',result['headline_color']) or result['headline_color']).strip().lower()
    color_rgb(result['headline_color'],strict=strict)
    return result

def _tracked_width(draw, text, face, spacing=0):
    if not text:return 0
    return sum(draw.textlength(char,font=face) for char in text)+max(0,len(text)-1)*spacing

def _tracked_lines(text, draw, face, width, spacing=0):
    result=['']
    for word in str(text or '').split():
        part=''
        pieces=[]
        for character in word:
            candidate=part+character
            if part and _tracked_width(draw,candidate,face,spacing)>width:
                pieces.append(part);part=character
            else:part=candidate
        if part:pieces.append(part)
        for part in pieces:
            candidate=(result[-1]+' '+part).strip()
            if result[-1] and _tracked_width(draw,candidate,face,spacing)>width:result.append(part)
            else:result[-1]=candidate
    return result

def _draw_tracked(draw, xy, text, face, fill, spacing=0):
    x,y=xy
    for character in text:
        draw.text((round(x),round(y)),character,font=face,fill=fill,anchor='lt')
        x+=draw.textlength(character,font=face)+spacing

def viral_header_overlay(profile, headline, avatar=None):
    settings=viral_header_config(profile)
    family=settings['font_family']
    height=video_slot(profile,headline,None)[0]
    image=Image.new('RGBA',(1080,1920),(0,0,0,0))
    draw=ImageDraw.Draw(image)
    if settings['background_mode']=='solid':
        draw.rectangle((0,0,1079,height-1),fill=(0,0,0,255))
    else:
        opacity=round(255*settings['background_opacity']/100)
        draw.rectangle((0,0,1079,height-1),fill=(0,0,0,opacity))

    logo_size=settings['logo_diameter'];border=settings['logo_border'];gap=settings['identity_gap']
    name=str(profile.get('name') or 'Seu perfil').strip()
    measure=ImageDraw.Draw(Image.new('RGB',(1,1)))
    name_face=None;name_lines=[]
    name_size=settings['name_size']
    available=max(120,1040-logo_size-gap)
    while name_size>=16:
        name_face=font(name_size,True,family)
        name_lines=_tracked_lines(name,measure,name_face,available)
        if len(name_lines)<=2:break
        name_size-=2
    if not name_face or len(name_lines)>2:
        raise ValueError('Reduza o nome do perfil para caber em no máximo duas linhas no Cabeçalho Viral.')
    name_line_gap=round(name_size*1.02)
    name_text_height=max(1,len(name_lines)*name_line_gap)
    name_width=max((_tracked_width(measure,line,name_face) for line in name_lines),default=0)
    group_width=logo_size+gap+name_width
    group_left=round((1080-group_width)/2+settings['identity_group_x'])
    logo_left=round(group_left+settings['logo_x'])
    logo_top=round(settings['logo_y']+settings['identity_group_y'])
    if border:
        draw.ellipse((logo_left-border,logo_top-border,logo_left+logo_size+border-1,logo_top+logo_size+border-1),
                     outline='#f2a833',width=border)
    if avatar and Path(avatar).is_file():
        try:
            with Image.open(avatar) as original:
                photo=ImageOps.fit(ImageOps.exif_transpose(original).convert('RGB'),(logo_size,logo_size),method=Image.Resampling.LANCZOS)
            mask=Image.new('L',(logo_size,logo_size));ImageDraw.Draw(mask).ellipse((0,0,logo_size-1,logo_size-1),fill=255)
            image.paste(photo,(logo_left,logo_top),mask)
        except (OSError,ValueError):
            draw.ellipse((logo_left,logo_top,logo_left+logo_size-1,logo_top+logo_size-1),fill='#424242')
    else:
        draw.ellipse((logo_left,logo_top,logo_left+logo_size-1,logo_top+logo_size-1),fill='#424242')
        initial=name[:1].upper() or 'P';face=font(round(logo_size*.45),True,family)
        box=draw.textbbox((0,0),initial,font=face)
        draw.text((logo_left+(logo_size-(box[2]-box[0]))/2,logo_top+(logo_size-(box[3]-box[1]))/2-box[1]),initial,fill='white',font=face)

    name_x=logo_left+logo_size+gap+settings['name_x']
    name_y=logo_top+(logo_size-name_text_height)/2+settings['name_y']
    for index,line in enumerate(name_lines):
        _draw_tracked(draw,(name_x,name_y+index*name_line_gap),line,name_face,'#ffffff')

    headline_text=headline if profile.get('phrase_enabled',True) else ''
    if headline_text and str(headline_text).strip():
        size=settings['headline_size'];spacing=settings['headline_letter_spacing'];maximum=settings['headline_max_width']
        headline_face=None;headline_lines=[]
        while size>=20:
            headline_face=font(size,settings['headline_weight']>=600,family)
            headline_lines=_tracked_lines(headline_text,measure,headline_face,maximum,spacing)
            line_gap=round(size*settings['headline_line_height'])
            box=draw.textbbox((0,0),'Ag',font=headline_face)
            text_height=max(1,(len(headline_lines)-1)*line_gap+(box[3]-box[1]))
            if len(headline_lines)<=2 and settings['headline_y']+text_height+20<=height:break
            size-=1
        if not headline_face or len(headline_lines)>2 or settings['headline_y']+text_height+20>height:
            raise ValueError('Ajuste o tamanho, a posição ou a largura da headline para caber no Cabeçalho Viral.')
        center_x=540+settings['headline_x']
        for index,line in enumerate(headline_lines):
            x=center_x-_tracked_width(measure,line,headline_face,spacing)/2
            _draw_tracked(draw,(x,settings['headline_y']+index*line_gap),line,headline_face,settings['headline_color'],spacing)
    return image

FOOTER_SUBTITLE_DEFAULT = 'Assista completo no link da bio'

HEADLINE_LENGTH_PRESETS = (60, 80, 100, 120)

def _headline_limit(value, strict=False):
    if value in (None, '', 'none'):
        return None
    try:
        limit=int(value)
    except (TypeError,ValueError):
        limit=0
    if not 1<=limit<=280:
        if strict:raise ValueError('O limite da headline deve ser 60, 80, 100, 120 ou um valor personalizado de 1 a 280 caracteres.')
        return None
    return limit

def _truncate_headline(text, limit):
    text=str(text or '').strip()
    if limit is None or len(text)<=limit:return text
    shortened=text[:limit]
    if ' ' in shortened:
        shortened=shortened.rsplit(' ',1)[0]
    return shortened.rstrip(' ,;:-')

def informal_headline(text, profile_id=''):
    """Deterministic, local-only informal spelling pass; original remains in history."""
    tokens=re.findall(r'\w+|[^\w]+',str(text or '').strip().lower(),flags=re.UNICODE)
    replacements={'você':'vc','voce':'vc','vocês':'vcs','voces':'vcs','porque':'pq','porquê':'pq',
                  'que':'q','não':'nn','nao':'nn','também':'tbm','tambem':'tbm','está':'ta',
                  'esta':'ta','estão':'tao','estao':'tao','para':'pra','muito':'mto',
                  'ninguém':'ngm','ninguem':'ngm','mesmo':'msm','melhor':'mlhr'}
    output=[];word_index=0
    for token in tokens:
        if not token or not token[0].isalnum():
            output.append(token);continue
        value=replacements.get(token,token)
        digest=hashlib.sha256(f'{profile_id}\0{token}\0{word_index}'.encode('utf-8')).digest()
        if value==token and len(value)>=6 and digest[0]%3==0:
            vowels='aeiouáéíóúãõâêô'
            positions=[i for i,char in enumerate(value[1:-1],1) if char in vowels]
            if positions:value=value[:positions[0]]+value[positions[0]+1:]
            else:value=value[:2]+value[1]+value[2:]
        elif value==token and len(value)>=5 and digest[0]%5==0:
            value=value+value[-1]
        output.append(value);word_index+=1
    return re.sub(r'\s+',' ',''.join(output)).strip()

def footer_subtitle_config(data, previous=None, strict=False):
    """Normalize the optional CTA that is composited into the Reel overlay."""
    previous = previous if isinstance(previous, dict) else {}
    defaults = {
        'footer_subtitle_enabled': False,
        'footer_subtitle_text': FOOTER_SUBTITLE_DEFAULT,
        'footer_subtitle_size': 'small',
        'footer_subtitle_offset_y': 0,
        'footer_subtitle_align': 'left',
    }
    result = {}
    enabled = data.get('footer_subtitle_enabled', previous.get('footer_subtitle_enabled', defaults['footer_subtitle_enabled']))
    if not isinstance(enabled, bool):
        if strict:
            raise ValueError('Ative ou desative o subtítulo do rodapé.')
        enabled = defaults['footer_subtitle_enabled']
    result['footer_subtitle_enabled'] = enabled

    text = data.get('footer_subtitle_text', previous.get('footer_subtitle_text', defaults['footer_subtitle_text']))
    if not isinstance(text, str):
        if strict:
            raise ValueError('O subtítulo do rodapé precisa ser um texto.')
        text = defaults['footer_subtitle_text']
    text = text.strip()
    if len(text) > 120:
        if strict:
            raise ValueError('O subtítulo do rodapé pode ter até 120 caracteres.')
        text = text[:120]
    if enabled and not text:
        if strict:
            raise ValueError('Digite o subtítulo do rodapé ou desative a opção.')
        text = defaults['footer_subtitle_text']
    result['footer_subtitle_text'] = text or defaults['footer_subtitle_text']

    size = data.get('footer_subtitle_size', previous.get('footer_subtitle_size', defaults['footer_subtitle_size']))
    if size not in ('small', 'medium'):
        if strict:
            raise ValueError('Escolha um tamanho válido para o subtítulo do rodapé.')
        size = defaults['footer_subtitle_size']
    result['footer_subtitle_size'] = size

    result['footer_subtitle_offset_y'] = visual_number(
        data.get('footer_subtitle_offset_y', previous.get('footer_subtitle_offset_y', defaults['footer_subtitle_offset_y'])),
        defaults['footer_subtitle_offset_y'], 0, 100, strict=strict)

    align = data.get('footer_subtitle_align', previous.get('footer_subtitle_align', defaults['footer_subtitle_align']))
    if align not in ('left', 'center'):
        if strict:
            raise ValueError('Escolha alinhamento à esquerda ou centralizado.')
        align = defaults['footer_subtitle_align']
    result['footer_subtitle_align'] = align
    return result

def preview_profile(saved, draft):
    """Apply validated, unsaved identity fields to a copy for live previews only."""
    p = dict(saved)
    # Captions are social-post metadata. Drop legacy visual-caption values so
    # they can never enter a preview or a rendered Reel.
    p.pop('caption_overlay', None)
    if not isinstance(draft, dict):
        return p
    style = draft.get('reel_style', p.get('reel_style', 'standard'))
    p['reel_style'] = style if style in ('standard', 'viral', 'viral_header', 'original') else 'standard'
    p['viral_header_settings'] = viral_header_config(draft, p)
    p['name'] = str(draft.get('name', p.get('name', '')))[:60].strip() or p.get('name', 'Seu perfil')
    handle = str(draft.get('handle', p.get('handle', '@seuperfil')))[:60].strip()
    p['handle'] = '@' + handle.lstrip('@') if handle else p.get('handle', '@seuperfil')
    theme = draft.get('theme', p.get('theme', 'white'))
    p['theme'] = theme if theme in ('white', 'black') else p.get('theme', 'white')
    p['phrase_enabled'] = bool(draft.get('phrase_enabled', p.get('phrase_enabled', True)))
    p['verified'] = bool(draft.get('verified', p.get('verified', False)))
    p['watermark'] = bool(draft.get('watermark', p.get('watermark', True)))
    p['video_tint_strength'] = visual_number(draft.get('video_tint_strength', p.get('video_tint_strength', 6)), 6, 0, 15)
    for field in ('identity_logo_scale', 'identity_name_scale', 'identity_handle_scale', 'identity_verified_scale'):
        p[field] = visual_number(draft.get(field, p.get(field, 100)), 100, 60, 160)
    p['identity_logo_scale'] = visual_number(draft.get('identity_logo_scale', p.get('identity_logo_scale', 100)), 100, 70, 130)
    style = draft.get('background_style', p.get('background_style', 'solid'))
    p['background_style'] = style if style in ('solid', 'gradient', 'photo', 'photo_gradient') else 'solid'
    p['background_start'] = str(draft.get('background_start', p.get('background_start', '#d8b2bd')))
    p['background_end'] = str(draft.get('background_end', p.get('background_end', '#f5e8e9')))
    color_rgb(p['background_start'])
    color_rgb(p['background_end'])
    for field, default, maximum in (('background_opacity', 28, 70), ('background_blur', 18, 40), ('background_shade', 38, 80)):
        p[field] = visual_number(draft.get(field, p.get(field, default)), default, 0, maximum)
    p.update(footer_subtitle_config(draft, p))
    headlines = draft.get('headlines', p.get('headlines', []))
    if isinstance(headlines, list) and len(headlines) <= 1 and all(isinstance(value, str) and len(value) <= 280 for value in headlines):
        p['headlines'] = headlines
    return p

def gradient(size, start, end):
    width, height = size
    first, last = color_rgb(start), color_rgb(end)
    image = Image.new('RGB', size)
    draw = ImageDraw.Draw(image)
    denominator = max(1, height - 1)
    for y in range(height):
        ratio = y / denominator
        color = tuple(round(a * (1 - ratio) + b * ratio) for a, b in zip(first, last))
        draw.line((0, y, width, y), fill=color)
    return image

def _template_art_bottom(template):
    """Find the lower edge of a Canva header so video can sit right below it."""
    if not template:
        return None
    try:
        with Image.open(template) as source:
            image=ImageOps.exif_transpose(source).convert('RGBA')
            width,height=image.size
            if width<1 or height<1:
                return None

            alpha=image.getchannel('A')
            if alpha.getextrema()[0]<250:
                mask=alpha.point(lambda value:255 if value>24 else 0)
            else:
                rgb=image.convert('RGB')
                corners=[rgb.getpixel(point) for point in ((0,0),(width-1,0),(0,height-1),(width-1,height-1))]
                if any(max(abs(a-b) for a,b in zip(corners[0],corner))>24 for corner in corners[1:]):
                    return None
                background=tuple(sorted(c[channel] for c in corners)[len(corners)//2] for channel in range(3))
                difference=ImageChops.difference(rgb,Image.new('RGB',(width,height),background)).convert('L')
                mask=difference.point(lambda value:255 if value>36 else 0)

            bounds=mask.getbbox()
            if not bounds:
                return None
            return round(bounds[3]*1920/height)
    except (OSError,ValueError,TypeError):
        return None


def video_slot(profile, headline, template=None):
    style = profile.get('reel_style', 'standard')
    if style == 'original':
        return 0, 1920
    if style == 'viral':
        if profile.get('phrase_enabled', True) and headline.strip():
            _, _, _, top = viral_headline_layout(headline)
        else:
            top = 420
        return top, 1920 - top
    if style == 'viral_header':
        top = viral_header_config(profile)['header_height']
        return top, 1920 - top
    if template:
        art_bottom=_template_art_bottom(template)
        if art_bottom is None:
            # Keep the established layout for templates whose background does
            # not have a clear, flat header region to measure.
            top=550
        else:
            # Leave only a narrow breathing space under the Canva headline.
            top=max(300,min(1100,art_bottom+22))
        # Fill through the bottom edge so the old fixed Canva footer does not
        # appear as an empty strip below the rendered video.
        return top, max(1, 1920-top)
    logo_size = round(178 * visual_number(profile.get('identity_logo_scale'), 100, 70, 130) / 100)
    top = max(370, round(370 + (logo_size - 178) / 2))
    if profile.get('phrase_enabled', True) and headline.strip():
        _,wrapped,line_gap,text_height=headline_layout(headline,864)
        top=max(370,407+(len(wrapped)-1)*line_gap+text_height+18)
    return top, 1920 - top

def overlay(profile, headline, avatar=None, template=None, background=None):
    if isinstance(profile.get('template_clone'), dict):
        return cloned_template_overlay(profile, headline, avatar,
                                       asset_path=profile.get('_clone_asset_path'),
                                       clone=profile['template_clone'])
    style = profile.get('reel_style', 'standard')
    if style == 'original':
        return Image.new('RGBA', (1080, 1920), (0, 0, 0, 0))
    if style == 'viral':
        return viral_overlay(profile, headline, avatar)
    if style == 'viral_header':
        return viral_header_overlay(profile, headline, avatar)
    dark = profile['theme'] == 'black'
    bg, fg = ('#080808', '#ffffff') if dark else ('#ffffff', '#151515')
    im = Image.new('RGBA', (1080, 1920), bg)
    if template:
        with Image.open(template) as original:
            im.alpha_composite(original.convert('RGBA').resize((1080,1920),Image.Resampling.LANCZOS))
    draw = ImageDraw.Draw(im)
    slot_top, slot_height = video_slot(profile, headline, template)
    style = profile.get('background_style', 'solid')
    if not template and style in ('gradient', 'photo', 'photo_gradient'):
        size = (1080, max(1, slot_top))
        start = profile.get('background_start', '#d8b2bd' if not dark else '#21171f')
        end = profile.get('background_end', '#f5e8e9' if not dark else '#62535f')
        area = gradient(size, start, end) if style in ('gradient', 'photo_gradient') else Image.new('RGB', size, bg)
        photo_path = Path(background) if background else (Path(avatar) if avatar else None)
        if style in ('photo', 'photo_gradient') and photo_path and photo_path.is_file():
            try:
                with Image.open(photo_path) as original:
                    photo = ImageOps.fit(ImageOps.exif_transpose(original).convert('RGB'), size,
                                         method=Image.Resampling.LANCZOS, centering=(0.5, 0.36))
                blur = visual_number(profile.get('background_blur'), 18, 0, 40)
                if blur:
                    photo = photo.filter(ImageFilter.GaussianBlur(radius=blur))
                opacity = visual_number(profile.get('background_opacity'), 28, 0, 70) / 100
                area = Image.blend(area, photo, opacity)
            except (OSError, ValueError):
                pass
        shade = visual_number(profile.get('background_shade'), 38, 0, 80) / 100
        if shade:
            tint = (0, 0, 0) if dark else (255, 255, 255)
            area = Image.blend(area, Image.new('RGB', size, tint), shade)
        im.paste(area.convert('RGBA'), (0, 0))
        draw = ImageDraw.Draw(im)
    draw.rectangle((0, slot_top, 1079, slot_top + slot_height - 1), fill=(0, 0, 0, 0))
    if not template:
        logo_size = round(178 * visual_number(profile.get('identity_logo_scale'), 100, 70, 130) / 100)
        logo_left = round(197 - logo_size / 2)
        logo_top = round(283 - logo_size / 2)
        draw.ellipse((logo_left, logo_top, logo_left+logo_size, logo_top+logo_size), fill='#f2b544')
    if not template and avatar and Path(avatar).is_file():
        with Image.open(avatar) as original:
            picture = ImageOps.fit(ImageOps.exif_transpose(original).convert('RGB'), (logo_size, logo_size))
        mask = Image.new('L', (logo_size, logo_size)); ImageDraw.Draw(mask).ellipse((0, 0, logo_size-1, logo_size-1), fill=255)
        im.paste(picture, (logo_left, logo_top), mask)
    elif not template:
        fallback_face=font(round(64*logo_size/178),True)
        fallback_bounds=draw.textbbox((0,0),profile['name'][:1].upper(),font=fallback_face)
        draw.text((round(197-(fallback_bounds[2]-fallback_bounds[0])/2),round(283-(fallback_bounds[3]-fallback_bounds[1])/2-fallback_bounds[1])),profile['name'][:1].upper(),font=fallback_face,fill='#151515')
    if not template:
        name=profile['name']
        name_x=round(197+logo_size/2+31)
        header_right=978
        name_size=round(42*visual_number(profile.get('identity_name_scale'),100,60,160)/100)
        badge_size=round(36*visual_number(profile.get('identity_verified_scale'),100,60,160)/100) if profile.get('verified') else 0
        reserve_badge=badge_size+16 if badge_size else 0
        while draw.textlength(name,font=font(name_size,True))>max(1,header_right-name_x-reserve_badge) and name_size>14:
            name_size-=1
        name_face=font(name_size,True)
        name_y=round(247-(name_size-42)*.35)
        draw.text((name_x,name_y),name,font=name_face,fill=fg)
        name_bounds=draw.textbbox((name_x,name_y),name,font=name_face)
        handle=profile['handle'];handle_size=round(30*visual_number(profile.get('identity_handle_scale'),100,60,160)/100)
        while draw.textlength(handle,font=font(handle_size,True))>header_right-name_x and handle_size>14:
            handle_size-=1
        handle_face=font(handle_size,True)
        handle_y=max(299,name_bounds[3]+6)
        draw.text((name_x,handle_y),handle,font=handle_face,fill='#999999')
        if profile.get('verified'):
            badge_x=min(name_x+int(draw.textlength(name,font=name_face))+12,header_right-badge_size)
            badge_y=round((name_bounds[1]+name_bounds[3]-badge_size)/2)
            draw.ellipse((badge_x,badge_y,badge_x+badge_size,badge_y+badge_size),fill='#1597e5')
            draw.line((badge_x+int(badge_size*.24),badge_y+int(badge_size*.50),badge_x+int(badge_size*.43),badge_y+int(badge_size*.68)),fill='white',width=max(2,badge_size//9))
            draw.line((badge_x+int(badge_size*.43),badge_y+int(badge_size*.68),badge_x+int(badge_size*.77),badge_y+int(badge_size*.30)),fill='white',width=max(2,badge_size//9))
    if profile.get('phrase_enabled', True) and headline.strip():
        face,wrapped,line_gap,_=headline_layout(headline,864)
        for i, line in enumerate(wrapped):
            if style in ('gradient', 'photo', 'photo_gradient') and not template:
                edge = '#ffffff' if not dark else '#111111'
                draw.text((108, 407 + i * line_gap), line, font=face, fill=fg,
                          stroke_width=2, stroke_fill=edge)
            else:
                draw.text((108, 407 + i * line_gap), line, font=face, fill=fg)
    if profile.get('watermark', True):
        label = profile['handle']; face = font(34)
        w = draw.textlength(label, font=face)
        draw.text((max(25, 1020-w), 1120), label, font=face, fill=(255,255,255,155), stroke_width=1, stroke_fill=(0,0,0,70))
    footer = footer_subtitle_config(profile)
    if footer['footer_subtitle_enabled'] and footer['footer_subtitle_text']:
        face, wrapped, line_gap = footer_subtitle_layout(footer['footer_subtitle_text'], footer['footer_subtitle_size'])
        widths = [draw.textlength(line, font=face) for line in wrapped]
        block_width = max(widths, default=0)
        if footer['footer_subtitle_align'] == 'center':
            positions = [(1080-width)/2 for width in widths]
        else:
            # Keep the CTA block below the right-aligned @ while preserving
            # left alignment between its own wrapped lines.
            left = max(40, 1020-block_width)
            positions = [left] * len(wrapped)
        top = 1120
        if profile.get('watermark', True):
            mark_face = font(34)
            mark_box = draw.textbbox((0, 1120), profile.get('handle', ''), font=mark_face)
            top = max(top, mark_box[3] + 14)
        # Coordinates are proportions of the fixed 1080x1920 output canvas.
        # The control moves from immediately below the @ to the bottom of the
        # safe band, keeping at least ~440 px clear for Instagram's UI.
        safe_max_top = round(1920 * .72)
        top += round((safe_max_top-top) * footer['footer_subtitle_offset_y'] / 100)
        for index, line in enumerate(wrapped):
            draw.text((positions[index], top + index*line_gap), line, font=face,
                      fill=(255,255,255,238), stroke_width=2, stroke_fill=(0,0,0,190))
    return im

def crop_settings(data):
    data = data or {}
    result = {}
    for k in ('left', 'right', 'top', 'bottom'):
        try:
            n = float(data.get(k, 0))
        except (ValueError, TypeError):
            raise ValueError('Recorte inválido.')
        if not math.isfinite(n) or not 0 <= n <= 45:
            raise ValueError('Recortes devem estar entre 0 e 45%.')
        result[k] = n
    result['fit'] = data.get('fit', 'contain')
    if result['fit'] not in ('contain', 'cover'):
        raise ValueError('Enquadramento inválido.')
    for k in ('x', 'y'):
        try: n = float(data.get(k, 50))
        except (ValueError,TypeError): raise ValueError('Posição inválida.')
        if not math.isfinite(n) or not 0 <= n <= 100:
            raise ValueError('Posição inválida.')
        result[k] = n
    return result

def filters(crop, dark=False, preview=False, slot_top=550, slot_height=1080, video_tint_strength=6, output_size=(1080,1920), header_video_background=False, slot_left=0, slot_width=1080):
    l,r,t,b = [crop[k]/100 for k in ('left','right','top','bottom')]
    cut = f"crop=trunc(iw*{1-l-r}/2)*2:trunc(ih*{1-t-b}/2)*2:iw*{l}:ih*{t},setsar=1"
    if crop['fit'] == 'cover':
        fit = f"scale={slot_width}:{slot_height}:force_original_aspect_ratio=increase,crop={slot_width}:{slot_height}:(iw-ow)*{crop['x']/100}:(ih-oh)*{crop['y']/100}"
    else:
        # Keep the detected video rectangle flush below the profile headline.
        # Any unused slot area stays as the template background below the clip.
        fit = f"scale={slot_width}:{slot_height}:force_original_aspect_ratio=decrease,pad={slot_width}:{slot_height}:(ow-iw)/2:0:color={'black' if dark else 'white'}"
    strength = visual_number(video_tint_strength, 6, 0, 15) / 100
    tint = '' if strength <= 0 else f",colorbalance=rs={-0.30*strength:.4f}:gs={-0.10*strength:.4f}:bs={0.50*strength:.4f}"
    tail = ',scale=360:640' if preview else ''
    # The profile/template remains visible around an aspect-preserving clip.
    # Previously this outer pad was always black, hiding a light template.
    canvas_color='black' if dark else 'white'
    output_scale='' if preview or tuple(output_size)==(1080,1920) else f',scale={int(output_size[0])}:{int(output_size[1])}:flags=lanczos'
    if header_video_background and slot_left == 0 and slot_width == 1080:
        header_height=max(1,min(1920,int(slot_top)))
        main_tint=tint if tint else ''
        header=(f'[0:v]{cut},split=2[main_src][header_src];'
                f'[main_src]{main_tint}{"," if main_tint else ""}{fit},pad=1080:1920:0:{slot_top}:color={canvas_color}[base];'
                f'[header_src]scale=1080:{header_height}:force_original_aspect_ratio=increase,'
                f'crop=1080:{header_height}:(iw-ow)/2:(ih-oh)/2,eq=brightness=-0.62:saturation=0.78[header];'
                f'[base][header]overlay=0:0:format=auto[with_header]')
        return f'{header};[with_header][1:v]overlay=0:0:format=auto{tail}{output_scale},format=yuv420p[out]'
    return f'[0:v]{cut}{tint},{fit},pad=1080:1920:{slot_left}:{slot_top}:color={canvas_color}[base];[base][1:v]overlay=0:0:format=auto{tail}{output_scale},format=yuv420p[out]'

class Editor:
    MAX_PARALLEL_EXPORTS = 2

    def __init__(self, root, task_control=None):
        self.root = Path(root)/'studio_editor'
        self.root.mkdir(exist_ok=True)
        self.db_path = self.root/'editor.sqlite3'
        self.sources_path = self.root/'sources.json'
        self.scene_headline_catalog_path = self.root/'scene_headline_catalog.json'
        self.scene_headline_catalog_lock = threading.RLock()
        self.sources = {}
        self.jobs = []
        self.jobs_profile = ''
        self.export_busy = False
        self.export_cancel = threading.Event()
        self.export_sources = set()
        self.active_exports = {}
        self.stopping = False
        self.task_control = task_control
        self.analysis = {}
        self.lock = threading.RLock()
        self._render_job_context = threading.local()
        self._load_sources()
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS exports (profile TEXT, fingerprint TEXT, headline TEXT, path TEXT, created REAL, PRIMARY KEY(profile,fingerprint))')
            db.execute('CREATE TABLE IF NOT EXISTS render_queue (id TEXT PRIMARY KEY, profile TEXT NOT NULL, handle TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL, results TEXT NOT NULL DEFAULT "[]", created REAL NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS idx_render_queue_created ON render_queue(created DESC)')
            db.execute('CREATE INDEX IF NOT EXISTS idx_render_queue_status_created ON render_queue(status,created)')
            db.execute('CREATE TABLE IF NOT EXISTS headline_bulk_history (id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, operation_id TEXT NOT NULL UNIQUE, profile_ids TEXT NOT NULL, before_data TEXT NOT NULL, after_data TEXT NOT NULL, changed_fields TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0)')
            if self.task_control and self.task_control.tasks_paused:
                db.execute("UPDATE render_queue SET status='Pausado' WHERE status IN ('Na fila','Renderizando')")
            else:
                db.execute("UPDATE render_queue SET status='Na fila' WHERE status='Renderizando'")
        with self.lock:
            self._start_next_export_locked()
        self._export_supervisor_stop = threading.Event()
        threading.Thread(target=self._export_supervisor, daemon=True,
                         name='wallace-export-supervisor').start()

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.db_path, timeout=20)
        # SQLite's default tuples caused the editor polling endpoints to raise
        # TypeError when a caller read a selected column by name. Row supports
        # both row['column'] and the existing positional indexing used here.
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def preview_thumbnail_path(self, queue_id, source_id):
        if (not isinstance(queue_id,str) or len(queue_id)!=32 or
                any(char not in '0123456789abcdef' for char in queue_id)):
            raise ValueError('Lote inválido.')
        digest=hashlib.sha256(str(source_id).encode('utf-8')).hexdigest()[:24]
        return self.root/'preview_thumbnails'/(queue_id+'_'+digest+'.jpg')

    def cache_preview_thumbnail(self, queue_id, source_id, video_path):
        video=Path(video_path)
        if video.suffix.casefold()!='.mp4' or not video.is_file():return None
        thumbnail=self.preview_thumbnail_path(queue_id,source_id)
        if thumbnail.is_file():return thumbnail
        thumbnail.parent.mkdir(parents=True,exist_ok=True)
        temporary=thumbnail.with_suffix('.part.jpg')
        try:
            result=subprocess.run([executable('ffmpeg'),'-hide_banner','-loglevel','error','-nostdin','-y',
                '-ss','0.5','-i',str(video),'-frames:v','1',
                '-vf','scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2:black',
                str(temporary)],capture_output=True,timeout=25,creationflags=FLAGS)
            if result.returncode or not temporary.is_file():return None
            temporary.replace(thumbnail)
            return thumbnail
        except (OSError,subprocess.SubprocessError,ValueError):
            return None
        finally:
            temporary.unlink(missing_ok=True)

    def _load_sources(self):
        try:
            saved = json.loads(self.sources_path.read_text(encoding='utf-8'))
            if not isinstance(saved, list):
                return
            for source in saved:
                if not isinstance(source, dict) or not isinstance(source.get('path'), str):
                    continue
                path = Path(source['path'])
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if stat.st_size != source.get('size') or stat.st_mtime_ns != source.get('modified'):
                    continue
                sid = source.get('id')
                if isinstance(sid, str) and len(sid) == 64 and all(c in '0123456789abcdef' for c in sid):
                    self.sources[sid] = dict(source, path=str(path.resolve()))
        except (OSError, ValueError, TypeError):
            self.sources = {}

    def _save_sources_locked(self):
        temp = self.sources_path.with_suffix('.tmp')
        temp.write_text(json.dumps(list(self.sources.values()), ensure_ascii=False), encoding='utf-8')
        temp.replace(self.sources_path)

    def profiles(self):
        with self.db() as db:
            counts={row[0]:int(row[1] or 0) for row in db.execute('SELECT profile,COUNT(*) FROM exports GROUP BY profile')}
            completed={}
            for pid,fingerprint in db.execute('SELECT profile,fingerprint FROM exports ORDER BY rowid'):
                completed.setdefault(pid,[]).append(fingerprint)
            return [dict(json.loads(data),count=counts.get(pid,0),completed=completed.get(pid,[]))
                    for pid,data in db.execute('SELECT id,data FROM profiles ORDER BY rowid')]

    def profile_catalog(self):
        """Return profile metadata without the large completed-fingerprint lists."""
        with self.db() as db:
            counts={row[0]:int(row[1] or 0) for row in db.execute('SELECT profile,COUNT(*) FROM exports GROUP BY profile')}
            profiles=[]
            for pid,data in db.execute('SELECT id,data FROM profiles ORDER BY rowid'):
                try:
                    profile=json.loads(data)
                except (TypeError,ValueError):
                    continue
                if isinstance(profile,dict):
                    profile.pop('completed',None)
                    profiles.append(dict(profile,count=counts.get(pid,0)))
            return profiles

    def overview_state(self):
        """Return only the profile and render-queue fields used by Overview."""
        with self.db() as db:
            export_counts={row[0]:int(row[1] or 0) for row in db.execute(
                'SELECT profile,COUNT(*) FROM exports GROUP BY profile')}
            profiles=[]
            for pid,data in db.execute('SELECT id,data FROM profiles ORDER BY rowid'):
                try:
                    profile=json.loads(data)
                except (TypeError,ValueError):
                    continue
                if not isinstance(profile,dict):
                    continue
                profiles.append(dict(
                    id=pid,
                    name=profile.get('name') or '',
                    handle=profile.get('handle') or '',
                    count=export_counts.get(pid,0),
                    archived=bool(profile.get('archived',False)),
                ))
            rows=db.execute(
                'SELECT id,profile,handle,payload,status FROM render_queue ORDER BY created DESC LIMIT 30'
            ).fetchall()
        render_queue=[]
        for queue_id,profile,handle,payload,status in rows:
            try:
                data=json.loads(payload)
                count=len(data.get('items',[])) if isinstance(data,dict) and isinstance(data.get('items'),list) else 0
            except (TypeError,ValueError):
                count=0
            render_queue.append(dict(id=queue_id,profile=profile,handle=handle,count=count,status=status))
        return dict(profiles=profiles,render_queue=render_queue)

    def profile(self, pid):
        return next((p for p in self.profiles() if p['id'] == pid), None)

    def headline_bulk_plan(self, data):
        profile_ids=data.get('profile_ids')
        if not isinstance(profile_ids,list) or not 1<=len(profile_ids)<=500 or any(not isinstance(pid,str) for pid in profile_ids):
            raise ValueError('Selecione de 1 a 500 perfis para a operação em massa.')
        if len(set(profile_ids))!=len(profile_ids):
            raise ValueError('A seleção contém perfis repetidos.')
        transform=data.get('transform_informal',False)
        if not isinstance(transform,bool):
            raise ValueError('Escolha se a headline deve ser transformada.')
        limits=data.get('length_limits',{})
        if not isinstance(limits,dict):
            raise ValueError('Os limites individuais de headline são inválidos.')
        patch=data.get('visual_patch',{})
        if not isinstance(patch,dict):
            raise ValueError('As alterações visuais precisam estar em um objeto válido.')
        allowed={'reel_style','theme','background_start','background_end','viral_header_settings'}
        if set(patch)-allowed:
            raise ValueError('A operação contém um ajuste visual não permitido.')
        plans=[]
        for pid in profile_ids:
            saved=self.profile(pid)
            if not saved:
                raise ValueError('Um dos perfis selecionados não existe mais.')
            before={key:value for key,value in saved.items() if key not in ('count','completed')}
            after=dict(before)
            changed=[]
            original=(saved.get('headlines') or [''])[0]
            headline=original
            if transform and headline:
                headline=informal_headline(headline,pid)
            limit=_headline_limit(limits.get(pid),strict=True) if pid in limits else None
            if limit is not None:
                headline=_truncate_headline(headline,limit)
                after['headline_length_limit']=limit
                if after.get('headline_length_limit')!=before.get('headline_length_limit'):
                    changed.append('headline_length_limit')
            if (transform or limit is not None) and original:
                if not headline:
                    raise ValueError('A headline de '+str(saved.get('handle') or saved.get('name'))+' ficou vazia com o limite escolhido.')
                after['headlines']=[headline]
                if after['headlines']!=before.get('headlines'):
                    changed.append('headlines')
            if 'reel_style' in patch:
                style=patch['reel_style']
                if style not in ('standard','viral','viral_header','original'):
                    raise ValueError('Escolha um modelo visual válido.')
                after['reel_style']=style
                if after['reel_style']!=before.get('reel_style'):
                    changed.append('reel_style')
            if 'theme' in patch:
                theme=patch['theme']
                if theme not in ('white','black'):
                    raise ValueError('Escolha uma cor de tema válida.')
                after['theme']=theme
                if after['theme']!=before.get('theme'):
                    changed.append('theme')
            for key in ('background_start','background_end'):
                if key in patch:
                    value=str(patch[key]).strip().lower()
                    color_rgb(value,strict=True)
                    after[key]=value
                    if value!=before.get(key):
                        changed.append(key)
            if 'viral_header_settings' in patch:
                header_patch=patch['viral_header_settings']
                if not isinstance(header_patch,dict):
                    raise ValueError('Os ajustes do Cabeçalho Viral são inválidos.')
                normalized=viral_header_config({'viral_header_settings':{**(saved.get('viral_header_settings') or {}),**header_patch}},saved,strict=True)
                if set(header_patch)-set(VIRAL_HEADER_DEFAULTS):
                    raise ValueError('A operação contém um ajuste do Cabeçalho Viral não permitido.')
                after['viral_header_settings']=normalized
                if normalized!=before.get('viral_header_settings',VIRAL_HEADER_DEFAULTS):
                    changed.append('viral_header_settings')
            # Keep every account's identity and assets immutable in this bulk tool.
            for key in ('id','name','handle','platform','identity_mode','avatar','template','background','verified','watermark'):
                after[key]=before.get(key)
            plans.append(dict(id=pid,handle=saved.get('handle',''),name=saved.get('name',''),
                              original_headline=original,headline=headline,profile_before=before,
                              profile_after=after,changed_fields=sorted(set(changed))))
        return plans

    def apply_headline_bulk(self, data):
        plans=self.headline_bulk_plan(data)
        changed=[plan for plan in plans if plan['changed_fields']]
        if not changed:
            raise ValueError('Nenhuma alteração foi escolhida para aplicar.')
        if any(self.is_profile_rendering(plan['id']) for plan in changed):
            raise ValueError('Um dos perfis selecionados está renderizando. Aguarde esse lote terminar e tente novamente.')
        operation_id=uuid.uuid4().hex
        before_data={plan['id']:plan['profile_before'] for plan in changed}
        after_data={plan['id']:plan['profile_after'] for plan in changed}
        fields={plan['id']:plan['changed_fields'] for plan in changed}
        with self.db() as db:
            for plan in changed:
                db.execute('UPDATE profiles SET data=? WHERE id=?',
                           (json.dumps(plan['profile_after'],ensure_ascii=False),plan['id']))
            db.execute('INSERT INTO headline_bulk_history(created,operation_id,profile_ids,before_data,after_data,changed_fields,undone) VALUES(?,?,?,?,?,?,0)',
                       (time.time(),operation_id,json.dumps([plan['id'] for plan in changed]),
                        json.dumps(before_data,ensure_ascii=False),json.dumps(after_data,ensure_ascii=False),
                        json.dumps(fields,ensure_ascii=False)))
        return dict(operation_id=operation_id,updated=len(changed),plans=plans)

    def headline_bulk_history(self, limit=50):
        with self.db() as db:
            rows=db.execute('SELECT id,created,operation_id,profile_ids,changed_fields,undone FROM headline_bulk_history ORDER BY id DESC LIMIT ?',
                            (max(1,min(100,int(limit))),)).fetchall()
        result=[]
        for row in rows:
            try:
                ids=json.loads(row[3] or '[]');fields=json.loads(row[4] or '{}')
            except (TypeError,ValueError):
                ids=[];fields={}
            result.append(dict(id=row[0],created=row[1],operation_id=row[2],profile_ids=ids,
                               profile_count=len(ids),changed_fields=fields,undone=bool(row[5])))
        return result

    def undo_headline_bulk(self, history_id):
        try:history_id=int(history_id)
        except (TypeError,ValueError):raise ValueError('Versão de headlines inválida.')
        with self.lock,self.db() as db:
            row=db.execute('SELECT before_data,profile_ids,undone FROM headline_bulk_history WHERE id=?',(history_id,)).fetchone()
            if not row:raise ValueError('A versão em massa não foi encontrada.')
            if row[2]:raise ValueError('Essa versão já foi desfeita.')
            before=json.loads(row[0]);profile_ids=json.loads(row[1])
            if any(self.is_profile_rendering(pid) for pid in profile_ids):
                raise ValueError('Um dos perfis dessa versão está renderizando. Aguarde o lote terminar para desfazer.')
            for pid,old in before.items():
                current_row=db.execute('SELECT data FROM profiles WHERE id=?',(pid,)).fetchone()
                if not current_row:continue
                current=json.loads(current_row[0])
                # The restore snapshot only contains fields changed by that operation.
                operation=db.execute('SELECT changed_fields FROM headline_bulk_history WHERE id=?',(history_id,)).fetchone()
                changed_fields=json.loads(operation[0] or '{}').get(pid,[])
                for key in changed_fields:
                    if key in old:current[key]=old[key]
                    else:current.pop(key,None)
                db.execute('UPDATE profiles SET data=? WHERE id=?',(json.dumps(current,ensure_ascii=False),pid))
            db.execute('UPDATE headline_bulk_history SET undone=1 WHERE id=?',(history_id,))
        return dict(ok=True,undone=history_id,restored=len(before))

    def save(self, data):
        pid = data.get('id') or uuid.uuid4().hex
        if not isinstance(pid, str) or len(pid) != 32 or any(c not in '0123456789abcdef' for c in pid):
            raise ValueError('Perfil inválido.')
        previous = self.profile(pid)
        style = data.get('background_style', 'solid')
        if style not in ('solid', 'gradient', 'photo', 'photo_gradient'):
            raise ValueError('Escolha um estilo de fundo válido.')
        platform=str(data.get('platform',(previous or {}).get('platform','instagram')) or 'instagram').strip().lower()
        if platform not in ('instagram','facebook_page'):
            raise ValueError('Escolha Instagram ou Página do Facebook.')
        identity_mode=str(data.get('identity_mode',(previous or {}).get('identity_mode','template')) or 'template')
        if identity_mode not in ('template','raw_clippers'):
            raise ValueError('Modo de identidade inválido.')
        if identity_mode=='raw_clippers' and platform!='instagram':
            raise ValueError('Sem identidade é exclusivo de perfis Instagram para Clipadores.')
        reel_style=data.get('reel_style',(previous or {}).get('reel_style','standard'))
        if reel_style not in ('standard','viral','viral_header','original'):
            raise ValueError('Escolha um modelo de Reels válido.')
        p = dict(identity_mode=identity_mode, reel_style=reel_style, id=pid, platform=platform, name=str(data.get('name','')).strip()[:60], handle=str(data.get('handle','')).strip()[:60],
                 bio=str(data.get('bio',(previous or {}).get('bio','')) or '')[:150],
                 search_keyword=' '.join(str(data.get('search_keyword',(previous or {}).get('search_keyword','')) or '').split())[:200],
                 theme=data.get('theme','white'), headlines=data.get('headlines',[]), phrase_enabled=bool(data.get('phrase_enabled',True)), verified=bool(data.get('verified',False)), watermark=bool(data.get('watermark',True)), avatar=(previous or {}).get('avatar'),template=(previous or {}).get('template'),background=(previous or {}).get('background'),template_clone=(previous or {}).get('template_clone'),
                 identity_logo_scale=visual_number(data.get('identity_logo_scale', (previous or {}).get('identity_logo_scale',100)),100,70,130,strict=True),
                 identity_name_scale=visual_number(data.get('identity_name_scale', (previous or {}).get('identity_name_scale',100)),100,60,160,strict=True),
                 identity_handle_scale=visual_number(data.get('identity_handle_scale', (previous or {}).get('identity_handle_scale',100)),100,60,160,strict=True),
                 identity_verified_scale=visual_number(data.get('identity_verified_scale', (previous or {}).get('identity_verified_scale',100)),100,60,160,strict=True),
                 background_style=style,
                 background_start=str(data.get('background_start','#d8b2bd')),
                 background_end=str(data.get('background_end','#f5e8e9')),
                 background_opacity=visual_number(data.get('background_opacity',28),28,0,70,strict=True),
                 background_blur=visual_number(data.get('background_blur',18),18,0,40,strict=True),
                 background_shade=visual_number(data.get('background_shade',38),38,0,80,strict=True),
                 video_tint_strength=visual_number(data.get('video_tint_strength', (previous or {}).get('video_tint_strength',6)),6,0,15,strict=True))
        p['viral_header_settings']=viral_header_config(data,previous,strict=True)
        length_value=data.get('headline_length_limit',(previous or {}).get('headline_length_limit'))
        p['headline_length_limit']=_headline_limit(length_value,strict=True)
        p.update(footer_subtitle_config(data, previous, strict=True))
        color_rgb(p['background_start'], strict=True)
        color_rgb(p['background_end'], strict=True)
        p['created_at']=(previous.get('created_at') if previous else datetime.now().isoformat(timespec='seconds'))
        if not p['name'] or not p['handle'] or p['theme'] not in ('white','black'):
            raise ValueError('Preencha o nome e o identificador do perfil e escolha um tema.')
        p['handle'] = ('@' + p['handle'].lstrip('@')) if platform=='instagram' else p['handle'].strip()
        p['archived'] = bool((previous or {}).get('archived', False))
        p['folder'] = str(data.get('folder', (previous or {}).get('folder', '')))[:1000]
        if not isinstance(p['headlines'], list) or len(p['headlines']) > 1 or (p['identity_mode']!='raw_clippers' and reel_style!='original' and p['phrase_enabled'] and len(p['headlines']) != 1) or any(not isinstance(h,str) or not h.strip() or len(h)>280 for h in p['headlines']):
            raise ValueError('Salve uma headline de até 280 caracteres ou desative a headline.')
        if p['identity_mode']!='raw_clippers' and reel_style!='original':
            for h in p['headlines']:
                candidate=dict(p)
                if isinstance(candidate.get('template_clone'),dict):
                    candidate['_clone_asset_path']=str(self.root/'template_cloner'/('prepared_'+candidate['template_clone'].get('asset','')+'.png'))
                overlay(candidate, h)
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO profiles VALUES (?,?)', (pid,json.dumps(p,ensure_ascii=False)))
        return p

    def manage_profile(self, pid, action):
        # Profile management must not build the full export-history catalog.
        # profiles() expands every saved fingerprint and is unnecessary for
        # archive/restore; on a large Studio that made this small action stall.
        with self.db() as db:
            row = db.execute('SELECT data FROM profiles WHERE id=?', (pid,)).fetchone()
        if not row:
            raise ValueError('Perfil não encontrado.')
        try:
            p = json.loads(row[0])
        except (TypeError, ValueError) as error:
            raise ValueError('Os dados deste perfil estão inválidos.') from error
        if not isinstance(p, dict):
            raise ValueError('Os dados deste perfil estão inválidos.')
        if action == 'delete-profile':
            with self.db() as db:
                db.execute('DELETE FROM profiles WHERE id=?', (pid,))
                db.execute('DELETE FROM exports WHERE profile=?', (pid,))
            return None
        if action == 'duplicate-profile':
            p['id'] = uuid.uuid4().hex
            p['created_at'] = datetime.now().isoformat(timespec='seconds')
            p['name'] = p['name'][:50] + ' (cópia)'
            p['archived'] = False
            p['folder'] = ''
            for key in ('avatar', 'template', 'background'):
                if p.get(key):
                    source = self.root / p[key]
                    name = p['id'] + '_' + key + source.suffix
                    shutil.copy2(source, self.root / name)
                    p[key] = name
        else:
            p['archived'] = action == 'archive-profile'
            if p['archived']:
                p['archived_at'] = datetime.now().isoformat(timespec='seconds')
            else:
                p.pop('archived_at', None)
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO profiles VALUES (?,?)', (p['id'], json.dumps(p, ensure_ascii=False)))
        return p

    def add(self, paths, cancel, quick=False, review_target=None):
        if not quick:
            from wallace_video_tools import borders
        for path in paths:
            if cancel.is_set(): raise Cancelled()
            path = Path(path).resolve()
            if path.suffix.lower() not in ('.mp4','.mov','.mkv','.webm','.m4v') or not path.is_file():
                raise ValueError('Selecione arquivos de vídeo locais válidos.')
            info = probe(path)
            digest = hashlib.sha256()
            with path.open('rb') as f:
                while chunk := f.read(1024*1024):
                    if cancel.is_set(): raise Cancelled()
                    digest.update(chunk)
            sid = digest.hexdigest()
            source = dict(id=sid, path=str(path), name=path.name, size=path.stat().st_size, modified=path.stat().st_mtime_ns, **info)
            if isinstance(review_target,dict):
                source['review_target']=dict(review_target)
            if quick:
                source['auto_crop_top'] = 0.0
                source['auto_crop_bottom'] = 0.0
                source['auto_crop_left'] = 0.0
                source['auto_crop_right'] = 0.0
                source['auto_clean'] = 'preserved'
            else:
                try:
                    scan = borders(source, cancel)
                    crop = scan.get('crop') or {}
                    samples = int(scan.get('samples') or 0)
                    edge_samples = scan.get('edge_samples') or {}
                    frame_height = float(scan.get('frame_height') or 0)
                    # Keep a separate suggestion for burned-in text at the
                    # very edge. The normal crop remains conservative and
                    # preserves that text; a lot can explicitly opt into
                    # cutting it away before the template is applied.
                    for edge, band in (('top', scan.get('faixa_texto_topo')),
                                       ('bottom', scan.get('faixa_texto_rodape'))):
                        if frame_height > 0 and isinstance(band, dict):
                            y0=float(band.get('y0') or 0)
                            y1=float(band.get('y1') or 0)
                            amount=(y1/frame_height*100 if edge=='top' else (frame_height-y0)/frame_height*100)
                            if 0 < amount <= 45:
                                source['auto_text_crop_'+edge]=round(min(45,amount+1.0),1)
                    rect=scan.get('content_rect') or {}
                    if float(rect.get('confidence') or 0)>=.76:
                        for edge in ('top','bottom','left','right'):
                            amount=float(rect.get(edge) or 0)
                            source['auto_crop_'+edge]=round(amount,1) if 0<=amount<=45 else 0.0
                        source['auto_crop_method']='retangulo_da_cena'
                    else:
                        source['auto_crop_method']='analise_conservadora'
                        for edge in ('top', 'bottom'):
                            values = [float(v) for v in edge_samples.get(edge, [])]
                            amount = float(crop.get(edge) or 0)
                            stable = (samples >= 5 and len(values) >= 5 and min(values) >= 7
                                      and max(values) - min(values) <= 2.5 and 7 <= amount <= 30)
                            source['auto_crop_' + edge] = round(amount, 1) if stable else 0.0
                        source['auto_crop_left']=round(float(crop.get('left') or 0),1) if samples>=5 and float(crop.get('left') or 0)>=7 else 0.0
                        source['auto_crop_right']=round(float(crop.get('right') or 0),1) if samples>=5 and float(crop.get('right') or 0)>=7 else 0.0
                    source['auto_clean'] = 'applied' if any(source.get('auto_crop_'+edge) for edge in ('top','bottom','left','right')) else 'preserved'
                except Cancelled:
                    raise
                except Exception:
                    source['auto_crop_top'] = 0.0
                    source['auto_crop_bottom'] = 0.0
                    source['auto_crop_left'] = 0.0
                    source['auto_crop_right'] = 0.0
                    source['auto_clean'] = 'preserved'
            with self.lock:
                self.sources[sid] = source
                self._save_sources_locked()

    def create_clip_sources(self, source, ranges, origin_label=None):
        """Register virtual time ranges as normal Editor sources, without copying originals."""
        if not isinstance(source, dict) or not isinstance(source.get('id'), str) or not isinstance(source.get('path'), str):
            raise ValueError('Selecione um vídeo válido para criar os trechos.')
        if not isinstance(ranges, list) or not 1 <= len(ranges) <= 200:
            raise ValueError('Selecione de 1 a 200 trechos.')
        duration = float(source.get('duration') or 0)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError('A duração do vídeo não está disponível.')
        additions = []
        for index, item in enumerate(ranges):
            if not isinstance(item, dict):
                raise ValueError('Intervalo de trecho inválido.')
            start, end = round(float(item.get('start')), 3), round(float(item.get('end')), 3)
            if not all(math.isfinite(value) for value in (start, end)) or not 0 <= start < end <= duration or end - start < .1:
                raise ValueError('Intervalo de trecho inválido.')
            absolute = round(float(source.get('start', 0)) + start, 3)
            root = source.get('original_id', source['id'])
            sid = hashlib.sha256(f'{root}:{absolute:.3f}:{absolute+end-start:.3f}'.encode()).hexdigest()
            clip = dict(source, id=sid, original_id=root, start=absolute, duration=round(end-start, 3),
                        name=f"Trecho {index+1} · {start:.1f}–{end:.1f}s · {source['name']}")
            if origin_label:
                clip['origin_label'] = str(origin_label)[:100]
            additions.append(clip)
        with self.lock:
            self.sources.update({item['id']: item for item in additions})
            self._save_sources_locked()
        return [item['id'] for item in additions]

    def headline(self, p, fingerprint, offset=0):
        fixed_headline=p['headlines'][0] if p.get('phrase_enabled',True) and p.get('headlines') else ''
        return fixed_headline, False

    def render(self, p, source, crop, headline, target, cancel, preview=False, render_settings=None):
        # A post caption is metadata for the publishing destination, never a
        # visual layer. Strip legacy values defensively at the render boundary.
        p = dict(p)
        p.pop('caption_overlay', None)
        render_settings=render_settings if isinstance(render_settings,dict) else {}
        edit_options=normalize_edit_options(render_settings)
        if not edit_options['apply_headline']:
            p['phrase_enabled']=False
            p['headlines']=[]
        if not edit_options['apply_template']:
            p['identity_mode']='raw_clippers'
        output_size=(720,1280) if render_settings.get('quality')=='720' else (1080,1920)
        preserve_audio=render_settings.get('preserve_audio',True) is not False
        original = Path(source['path'])
        if not original.is_file() or original.stat().st_size != source['size'] or original.stat().st_mtime_ns != source['modified']:
            raise ValueError('O arquivo original mudou. Importe-o novamente antes de exportar.')
        if p.get('identity_mode')=='raw_clippers':
            # Sem fundo de identidade, logo, slogan, marca d'água ou texto.
            raw_crop=dict(crop or {})
            if not edit_options['remove_borders']:
                raw_crop.update(left=0,right=0,top=0,bottom=0)
            else:
                for edge in ('top','bottom','left','right'):
                    suggested=source.get('auto_text_crop_'+edge)
                    if isinstance(suggested,(int,float)) and suggested>float(raw_crop.get(edge,0) or 0):
                        raw_crop[edge]=min(45,float(suggested))
            left=float(raw_crop.get('left',0) or 0)/100
            right=float(raw_crop.get('right',0) or 0)/100
            top=float(raw_crop.get('top',0) or 0)/100
            bottom=float(raw_crop.get('bottom',0) or 0)/100
            vf_parts=[]
            if any((left,right,top,bottom)):
                vf_parts.append('crop=trunc(iw*%s/2)*2:trunc(ih*%s/2)*2:iw*%s:ih*%s' %
                                (max(.1,1-left-right),max(.1,1-top-bottom),left,top))
            vf_parts.append(f'scale={output_size[0]}:{output_size[1]}:force_original_aspect_ratio=decrease:flags=lanczos')
            vf_parts.append(f'pad={output_size[0]}:{output_size[1]}:(ow-iw)/2:(oh-ih)/2:black')
            vf_parts.append('setsar=1')
            vf=','.join(vf_parts)
            command=[render_ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-y',
                     '-ss',str(source.get('start',0)),'-i',source['path'],'-vf',vf]
            if preview:
                command+=['-frames:v','1','-update','1',str(target)]
            else:
                command+=['-t',str(source['duration']),'-map','0:v:0']
                command+=(['-map','0:a:0?','-c:a','aac','-b:a','160k'] if preserve_audio else ['-an'])
                command+=video_encoder_args()
                command+=['-pix_fmt','yuv420p','-r','30','-movflags','+faststart',str(target)]
            if preview:
                result=subprocess.run(command,capture_output=True,timeout=60,creationflags=FLAGS)
                if result.returncode:
                    raise ValueError('Não foi possível gerar a prévia do vídeo cru do Clipadores.')
            else:
                _run_render_with_fallback(command,cancel,max(180,float(source['duration'])*20),
                                          getattr(self._render_job_context,'job',None),
                                          'Não foi possível exportar o vídeo cru do Clipadores.')
            return
        # Crop values sent by the editor are authoritative. Automatic bounds
        # are seeded into a new item's crop by the UI/import flow; never force
        # them on top of an explicit manual adjustment here.
        effective_crop=dict(crop or {})
        if not edit_options['remove_borders']:
            effective_crop.update(left=0,right=0,top=0,bottom=0)
        else:
            for edge in ('top','bottom','left','right'):
                suggested=source.get('auto_text_crop_'+edge)
                if isinstance(suggested,(int,float)) and suggested>float(effective_crop.get(edge,0) or 0):
                    effective_crop[edge]=min(45,float(suggested))
        with tempfile.TemporaryDirectory(prefix='wallace-render-') as tmp:
            layer = Path(tmp)/'template.png'
            template = self.root/p['template'] if p.get('template') and p.get('reel_style', 'standard')=='standard' else None
            render_profile=dict(p)
            clone=normalize_template_clone(p.get('template_clone')) if isinstance(p.get('template_clone'),dict) else None
            if clone:
                clone_asset=self.root/'template_cloner'/('prepared_'+clone['asset']+'.png')
                render_profile['_clone_asset_path']=str(clone_asset)
                slot_left,slot_top,slot_width,slot_height=clone_video_rect(clone)
            else:
                slot_left,slot_width=0,1080
                slot_top,slot_height=video_slot(p, headline, template)
            overlay(render_profile, headline, self.root/p['avatar'] if p.get('avatar') else None, template,
                    self.root/p['background'] if p.get('background') else None).save(layer)
            command = [render_ffmpeg(), '-hide_banner','-loglevel','error','-nostdin','-y',
                       '-ss',str(source.get('start',0)),'-protocol_whitelist','file,pipe','-i',source['path'],'-i',str(layer),
                       '-filter_complex',filters(
                           effective_crop,
                           p['theme']=='black' or p.get('reel_style') in ('viral','viral_header','original'),
                           preview,slot_top,slot_height,
                           0 if p.get('reel_style') in ('viral','viral_header','original') else p.get('video_tint_strength',6),
                           output_size,
                           (not clone and p.get('reel_style')=='viral_header' and viral_header_config(p)['background_mode']=='video_dark'),
                           slot_left=slot_left,slot_width=slot_width),
                       '-map','[out]']
            if preview:
                command += ['-frames:v','1','-update','1',str(target)]
            else:
                command += ['-t',str(source['duration'])]
                command += (['-map','0:a:0?','-c:a','aac','-b:a','160k'] if preserve_audio else ['-an'])
                command += video_encoder_args()
                command += ['-r','30','-movflags','+faststart',str(target)]
            # Parada 2A: registrar os parametros realmente usados no comando,
            # sem modificar o encoder/preset escolhidos ou stdout/stderr.
            job=getattr(self._render_job_context,'job',None)
            if job is not None and not preview:
                selected_encoder = command[command.index('-c:v') + 1]
                selected_preset = command[command.index('-preset') + 1]
                job.update(encoder=selected_encoder, preset=selected_preset)
                try:
                    job_logs = self.root/'logs'
                    job_logs.mkdir(parents=True,exist_ok=True)
                    with (job_logs/(str(job['id'])+'.encoder.log')).open('a',encoding='utf-8') as log:
                        log.write(datetime.now().astimezone().isoformat()
                                  +' encoder='+selected_encoder+' preset='+selected_preset
                                  +' ffmpeg='+command[0]+'\n')
                except OSError as log_error:
                    # Falha do log nao interfere na exportacao; informar no JSON.
                    job['encoder_log_error']=str(log_error)[:200]
            job=getattr(self._render_job_context,'job',None)
            if preview:
                result,stderr=_run_render_process(command,cancel,60,capture_stderr=True)
                if result:
                    raise ValueError(_render_failure_message(
                        'Não foi possível gerar a prévia deste vídeo.',
                        [('prévia',result,stderr)]))
            else:
                _run_render_with_fallback(command,cancel,max(180,float(source['duration'])*20),job)

    def export(self, p, items, folder, cancel, sources=None, jobs=None, render_options=None, queue_id=None):
        folder.mkdir(parents=True, exist_ok=True)
        sources = sources if sources is not None else {item['id']:dict(self.sources[item['id']]) for item in items}
        if jobs is None:
            jobs = [dict(id=i['id'],name=sources[i['id']]['name'],state='Na fila',headline='',path='') for i in items]
            with self.lock:
                self.jobs = jobs
        for i, item in enumerate(items):
            job = jobs[i]
            saved_path=job.get('path') if job.get('state')=='Concluído' else None
            if isinstance(saved_path,str) and saved_path and Path(saved_path).is_file():
                if queue_id:
                    self.cache_preview_thumbnail(queue_id,item['id'],saved_path)
                continue
            if cancel.is_set():
                job.update(state='Cancelado',updated_at=time.time()); continue
            if self.task_control and self.task_control.tasks_paused:
                # A pausa devolve a vaga depois do arquivo atual. Resultados
                # concluidos ficam registrados para o proximo resume/restart.
                for pending in jobs[i:]:
                    if pending.get('state')!='Concluído':
                        pending.update(state='Pausado',updated_at=time.time())
                return
            source = sources[item['id']]
            processing=item.get('processing') if isinstance(item.get('processing'),dict) else {}
            headline, _ = self.headline(p, source['id'])
            headline = '' if p.get('identity_mode')=='raw_clippers' else item.get('headline','').strip() or headline
            prefix='clippers_raw_' if p.get('identity_mode')=='raw_clippers' else 'reel_'
            target = folder / (prefix + source['id'][:10] + '_' + uuid.uuid4().hex[:8] + '.mp4')
            part = target.with_suffix('.part.mp4')
            output_size=(720,1280) if isinstance(render_options,dict) and render_options.get('quality')=='720' else (1080,1920)
            job.update(state='Renderizando',headline=headline,updated_at=time.time(),output_quality=f'{output_size[0]}×{output_size[1]}',
                       duration_original=processing.get('duration_original',round(float(source.get('duration') or 0),2)),
                       duration_processed=processing.get('duration_processed',round(float(source.get('duration') or 0),2)),
                       duration_operation=processing.get('duration_operation','preservado'),
                       render_preset=processing.get('processing_preset',(render_options or {}).get('preset','original')),
                       scene_report=processing.get('scene_report'))
            try:
                self._render_job_context.job=job
                try:
                    # Keep compatibility with existing render overrides/callers
                    # when no per-basket render settings were supplied.
                    if render_options is None:
                        self.render(p, source, item['crop'], headline, part, cancel)
                    else:
                        self.render(p, source, item['crop'], headline, part, cancel,
                                    render_settings=render_options)
                finally:
                    self._render_job_context.job=None
                info = probe(part)
                if info['width'] != output_size[0] or info['height'] != output_size[1] or abs(info['duration']-source['duration']) > 1:
                    raise ValueError('A verificação do vídeo exportado falhou.')
                if cancel.is_set(): raise Cancelled()
                part.replace(target)
                try:
                    with self.db() as db:
                        db.execute('INSERT OR IGNORE INTO exports VALUES (?,?,?,?,?)', (p['id'],source['id'],headline,str(target),time.time()))
                except sqlite3.OperationalError as error:
                    # The MP4 has already passed ffprobe and is safely on disk.
                    # A brief SQLite lock must not turn a good render into a
                    # failed Reel or block the rest of its profile batch.
                    if 'locked' not in str(error).casefold() and 'busy' not in str(error).casefold():
                        raise
                    job.update(state='Concluído',path=str(target),updated_at=time.time(),duration_final=round(info['duration'],2),width=info['width'],height=info['height'],validated=True,
                               warning='Vídeo renderizado; o registro local está temporariamente ocupado.')
                else:
                    job.update(state='Concluído',path=str(target),updated_at=time.time(),duration_final=round(info['duration'],2),width=info['width'],height=info['height'],validated=True)
                if queue_id:
                    self.cache_preview_thumbnail(queue_id,source['id'],target)
            except Cancelled:
                job.update(state='Cancelado',updated_at=time.time())
            except Exception as e:
                job.update(state='Falhou',error=str(e)[:1800],updated_at=time.time())
            finally:
                part.unlink(missing_ok=True)

    def start_export(self, profile, items, folder, auto_schedule=None, render_options=None, review_context=None, review_edit_context=None):
        """Queue an immutable profile batch; continue automatically after the current batch."""
        with self.lock:
            sources={item['id']:dict(self.sources[item['id']]) for item in items}
            snapshot=[dict(item,crop=dict(item['crop']),processing=dict(item.get('processing') or {})) for item in items]
            payload=dict(profile=dict(profile),items=snapshot,sources=sources,folder=str(folder),
                         auto_schedule=dict(auto_schedule) if isinstance(auto_schedule,dict) else None,
                         review_context=dict(review_context) if isinstance(review_context,dict) else None,
                         review_edit_context=dict(review_edit_context) if isinstance(review_edit_context,dict) else None,
                         render_options=dict(render_options) if isinstance(render_options,dict) else None)
            queue_id=uuid.uuid4().hex
            status='Pausado' if self.task_control and self.task_control.tasks_paused else 'Na fila'
            with self.db() as db:
                db.execute('INSERT INTO render_queue(id,profile,handle,payload,status,created) VALUES(?,?,?,?,?,?)',
                    (queue_id,profile['id'],profile.get('handle',''),json.dumps(payload,ensure_ascii=False),status,time.time()))
            self._start_next_export_locked()
            return queue_id

    def queue_state(self):
        with self.db() as db:
            # Keep the general queue bounded while retaining every prepared-lot
            # review entry until its owner explicitly sends it to mLabs. Read
            # the two sets separately: SQLite does not allow ORDER BY created
            # inside that UNION unless created is part of its result columns.
            try:
                review_rows=db.execute('''SELECT id,profile,handle,payload,status,results,created
                    FROM render_queue
                    WHERE json_valid(payload)=1
                      AND json_extract(payload,'$.review_context.workflow_mode') IN ('review','radar_review')
                    ORDER BY created DESC''').fetchall()
            except sqlite3.OperationalError as error:
                # Older SQLite builds may lack JSON1; in that case all entries
                # are needed so review state cannot silently disappear.
                if 'no such function' not in str(error).casefold():
                    raise
                review_rows=[]
                legacy_json=True
            else:
                legacy_json=False
            if legacy_json:
                rows=db.execute('SELECT id,profile,handle,payload,status,results,created FROM render_queue ORDER BY created DESC').fetchall()
            else:
                recent_rows=db.execute('''SELECT id,profile,handle,payload,status,results,created
                    FROM render_queue ORDER BY created DESC LIMIT 500''').fetchall()
                by_id={row[0]:row for row in review_rows}
                by_id.update({row[0]:row for row in recent_rows})
                rows=sorted(by_id.values(),key=lambda row:row[6],reverse=True)
        out=[]
        for row in rows:
            payload=json.loads(row[3])
            results=json.loads(row[5])
            with self.lock:
                active=self.active_exports.get(row[0])
                jobs=[dict(job) for job in active['jobs']] if active else results
            review_context=payload.get('review_context') if isinstance(payload.get('review_context'),dict) else None
            review_edit_context=payload.get('review_edit_context') if isinstance(payload.get('review_edit_context'),dict) else None
            out.append(dict(id=row[0],profile=row[1],handle=row[2],count=len(payload['items']),status=row[4],
                            results=results,jobs=jobs,completed=sum(job.get('state')=='Concluído' for job in jobs),
                            failed=sum(job.get('state')=='Falhou' for job in jobs),auto_schedule=payload.get('auto_schedule'),
                            review_context=review_context,review_edit_context=review_edit_context))
        return out

    def activity_state(self):
        """Summarize real persisted/active jobs; no synthetic progress or ETA."""
        with self.db() as db:
            rows=db.execute('SELECT id,profile,handle,payload,status,results,created FROM render_queue ORDER BY created DESC LIMIT 30').fetchall()
        # The render worker can hold this lock while it commits a batch. The
        # monitor must not wait behind that work: use a bounded in-memory
        # snapshot and fall back to the persisted job results when busy.
        active_jobs={}
        if self.lock.acquire(timeout=.15):
            try:
                active_jobs={queue_id:[dict(job) for job in (entry.get('jobs') if isinstance(entry.get('jobs'),list) else [])
                                       if isinstance(job,dict)]
                             for queue_id,entry in self.active_exports.items()
                             if isinstance(entry,dict)}
            finally:
                self.lock.release()
        out=[]
        for row in rows:
            try:
                payload=json.loads(row[3] or '{}')
                count=len(payload.get('items',[])) if isinstance(payload,dict) and isinstance(payload.get('items'),list) else 0
            except (TypeError,ValueError):
                count=0
            jobs=active_jobs.get(row[0],[])
            if not jobs:
                try:
                    persisted=json.loads(row[5] or '[]')
                    jobs=[dict(job) for job in persisted if isinstance(job,dict)]
                except (TypeError,ValueError):
                    jobs=[]
            completed=sum(job.get('state')=='Concluído' for job in jobs)
            failed=sum(job.get('state')=='Falhou' for job in jobs)
            current=next((dict(index=index+1,id=job.get('id'),name=job.get('name'),
                               state=job.get('state'),
                               **{field:job[field] for field in ('encoder','preset')
                                  if isinstance(job.get(field),str) and job[field]})
                          for index,job in enumerate(jobs)
                          if job.get('state')=='Renderizando'),None)
            # No historico, refletir somente o encoder/preset do ultimo job
            # com metadados, jamais supor encoder para jobs antigos.
            encoder_job=next((j for j in reversed(jobs)
                              if isinstance(j.get('encoder'),str) and isinstance(j.get('preset'),str)),None)
            encoder_fields=({field:encoder_job[field] for field in ('encoder','preset')}
                            if encoder_job else {})
            transitions=[float(job['updated_at']) for job in jobs
                         if isinstance(job.get('updated_at'),(float,int)) and job['updated_at']>0]
            # Timestamp is the last REAL state change. For legacy completed rows
            # without timestamps it is unavailable, never the time of this GET.
            timestamp=max(transitions) if transitions else (
                float(row[6]) if row[4] in ('Na fila','Pausado') else None)
            updated_at=datetime.fromtimestamp(timestamp).astimezone().isoformat() if timestamp is not None else None
            review_context=payload.get('review_context') if isinstance(payload,dict) and isinstance(payload.get('review_context'),dict) else None
            out.append(dict(id=row[0],profile=row[1],handle=row[2],count=count,total=count,
                            status=row[4],completed=completed,failed=failed,
                            current=current,updated_at=updated_at,review_context=review_context,**encoder_fields))
        return out

    def remove_queue_item(self, queue_id):
        if not isinstance(queue_id, str) or len(queue_id) != 32 or any(c not in '0123456789abcdef' for c in queue_id):
            raise ValueError('Lote inválido.')
        with self.lock, self.db() as db:
            row = db.execute('SELECT status,payload FROM render_queue WHERE id=?', (queue_id,)).fetchone()
            if not row:
                raise ValueError('Lote não encontrado.')
            if row[0] in ('Na fila', 'Renderizando', 'Pausado'):
                raise ValueError('Aguarde o lote terminar antes de removê-lo da lista.')
            try:
                payload=json.loads(row[1] or '{}')
                review_context=payload.get('review_context') or {}
                edit_context=payload.get('review_edit_context') or {}
            except (TypeError,ValueError):review_context={};edit_context={}
            if (review_context.get('workflow_mode') in ('review','radar_review')
                    or isinstance(edit_context,dict) and bool(edit_context) and not edit_context.get('applied')):
                raise ValueError('Este lote veio do Preparar Lote e precisa continuar na revisão até ser enviado para agendamento no mLabs.')
            db.execute('DELETE FROM render_queue WHERE id=?', (queue_id,))

    def clear_finished_queue(self):
        with self.lock, self.db() as db:
            rows=db.execute("SELECT id,payload,results FROM render_queue WHERE status NOT IN ('Na fila','Renderizando','Pausado')").fetchall()
            removable=[]
            for row in rows:
                try:
                    payload=json.loads(row[1] or '{}')
                    results=json.loads(row[2] or '[]')
                    review_context=payload.get('review_context') or {}
                    edit_context=payload.get('review_edit_context') or {}
                except (TypeError,ValueError):review_context={};edit_context={};results=None
                protected=(review_context.get('workflow_mode') in ('review','radar_review')
                           or isinstance(edit_context,dict) and bool(edit_context) and not edit_context.get('applied')
                           or not isinstance(results,list)
                           or any(isinstance(item,dict) and item.get('state')=='Falhou' for item in results))
                if not protected:
                    removable.append(row[0])
            if removable:
                db.executemany('DELETE FROM render_queue WHERE id=?',[(queue_id,) for queue_id in removable])
            return len(removable)

    def retry_failed_export(self, queue_id):
        if (not isinstance(queue_id,str) or len(queue_id)!=32
                or any(char not in '0123456789abcdef' for char in queue_id)):
            raise ValueError('Lote inválido.')
        with self.lock:
            with self.db() as db:
                row=db.execute('SELECT payload,status,results FROM render_queue WHERE id=?',(queue_id,)).fetchone()
                if not row:
                    raise ValueError('Lote não encontrado. Os MP4s já concluídos continuam salvos.')
                if row[1] in ('Na fila','Renderizando','Pausado'):
                    raise ValueError('Este lote já está na fila ou em renderização.')
                try:
                    payload=json.loads(row[0] or '{}')
                    results=json.loads(row[2] or '[]')
                except (TypeError,ValueError):
                    raise ValueError('Os dados deste lote estão incompletos; nenhum arquivo foi alterado.')
                failed_ids={item.get('id') for item in results
                            if isinstance(item,dict) and item.get('state')=='Falhou' and item.get('id')}
                if not failed_ids:
                    raise ValueError('Este lote não tem renderizações com falha para tentar novamente.')
                sources=payload.get('sources') if isinstance(payload,dict) else None
                if not isinstance(sources,dict):
                    raise ValueError('Os vídeos originais deste lote não estão disponíveis para uma nova tentativa.')
                missing=[]
                for sid in failed_ids:
                    source=sources.get(sid)
                    if not isinstance(source,dict):
                        missing.append(sid)
                        continue
                    path=Path(source.get('path') or '')
                    try:
                        stat=path.stat()
                        available=(path.is_file() and stat.st_size==source.get('size')
                                   and stat.st_mtime_ns==source.get('modified'))
                    except (OSError,TypeError):
                        available=False
                    if not available:
                        missing.append(sid)
                if missing:
                    raise ValueError(f'{len(missing)} original(is) não está(ão) mais disponível(is) ou foi(foram) alterado(s). Reimporte-os antes de tentar de novo.')
                status='Pausado' if self.task_control and self.task_control.tasks_paused else 'Na fila'
                db.execute('UPDATE render_queue SET status=? WHERE id=?',(status,queue_id))
            self._start_next_export_locked()
        return dict(ok=True,queued=len(failed_ids),status=status)

    def resume_interrupted_export(self, queue_id):
        """Resume a cancelled render from its persisted per-item results.

        Completed MP4s are reused by _start_next_export_locked; only incomplete
        items are rendered again. This never hands the files to mLabs.
        """
        if (not isinstance(queue_id,str) or len(queue_id)!=32
                or any(char not in '0123456789abcdef' for char in queue_id)):
            raise ValueError('Lote inválido.')
        with self.lock:
            if self.stopping:
                raise ValueError('O Editor está parando. Tente novamente depois que o Studio terminar de reiniciar.')
            if queue_id in self.active_exports:
                raise ValueError('Este lote já está renderizando.')
            with self.db() as db:
                row=db.execute('SELECT payload,status,results FROM render_queue WHERE id=?',(queue_id,)).fetchone()
                if not row:
                    raise ValueError('Lote não encontrado.')
                if row[1]!='Cancelado':
                    raise ValueError('Só é possível retomar um lote cancelado pelo reinício.')
                try:
                    payload=json.loads(row[0] or '{}')
                    results=json.loads(row[2] or '[]')
                except (TypeError,ValueError):
                    raise ValueError('Os dados salvos deste lote estão incompletos.')
                items=payload.get('items') if isinstance(payload,dict) else None
                sources=payload.get('sources') if isinstance(payload,dict) else None
                if not isinstance(items,list) or not items or not isinstance(sources,dict):
                    raise ValueError('Os vídeos originais deste lote não estão disponíveis para retomar.')
                previous={item.get('id'):item for item in results
                          if isinstance(item,dict) and isinstance(item.get('id'),str)}
                rerender=[]
                missing=[]
                for item in items:
                    source_id=item.get('id') if isinstance(item,dict) else None
                    if not isinstance(source_id,str) or not source_id:
                        missing.append('identificador de vídeo inválido')
                        continue
                    saved=previous.get(source_id) or {}
                    saved_path=Path(str(saved.get('path') or '')) if saved.get('path') else None
                    if saved.get('state')=='Concluído' and saved_path and saved_path.is_file():
                        continue
                    source=sources.get(source_id)
                    if not isinstance(source,dict) or not isinstance(source.get('path'),str):
                        missing.append(str(source_id))
                        continue
                    original=Path(source['path'])
                    try:
                        stat=original.stat()
                        available=(original.is_file()
                                   and (source.get('size') is None or stat.st_size==source.get('size'))
                                   and (source.get('modified') is None or stat.st_mtime_ns==source.get('modified')))
                    except (OSError,TypeError,ValueError):
                        available=False
                    if not available:
                        missing.append(str(source.get('name') or source_id))
                    else:
                        rerender.append(source_id)
                if missing:
                    raise ValueError(f'{len(missing)} vídeo(s) original(is) não está(ão) disponível(is) ou foi(foram) alterado(s). Nenhuma renderização foi iniciada.')
                if not rerender:
                    db.execute("UPDATE render_queue SET status='Concluído' WHERE id=?",(queue_id,))
                    return dict(ok=True,queued=0,status='Concluído')
                status='Pausado' if self.task_control and self.task_control.tasks_paused else 'Na fila'
                db.execute('UPDATE render_queue SET status=? WHERE id=?',(status,queue_id))
            self._start_next_export_locked()
        return dict(ok=True,queued=len(rerender),status=status)

    def update_review_context(self, queue_id, schedule_status, message='', scheduled_paths=None):
        """Persist scheduling state on a prepared-lot render without changing its items."""
        with self.lock,self.db() as db:
            row=db.execute('SELECT payload,results FROM render_queue WHERE id=?',(queue_id,)).fetchone()
            if not row:raise ValueError('Lote de renderização não encontrado.')
            try:payload=json.loads(row[0] or '{}')
            except (TypeError,ValueError):payload={}
            context=payload.get('review_context') if isinstance(payload.get('review_context'),dict) else None
            if not context:raise ValueError('Este lote não veio do Preparar Lote.')
            context=dict(context,schedule_status=schedule_status)
            if message:context['message']=str(message)[:240]
            payload['review_context']=context
            try:results=json.loads(row[1] or '[]')
            except (TypeError,ValueError):results=[]
            scheduled={os.path.normcase(os.path.abspath(str(path))) for path in (scheduled_paths or [])}
            for item in results:
                if isinstance(item,dict):
                    item['origin_label']=context.get('origin_label','Veio do Preparar Lote')
                    valid=(item.get('state')=='Concluído' and item.get('validated') is True)
                    if not valid:item_status='Falha na renderização'
                    elif schedule_status=='Na fila mLabs':
                        item_status=('Na fila mLabs' if os.path.normcase(os.path.abspath(str(item.get('path') or ''))) in scheduled
                                     else 'Não enviado à mLabs')
                    else:item_status=schedule_status
                    item['schedule_status']=item_status
            db.execute('UPDATE render_queue SET payload=?,results=? WHERE id=?',
                       (json.dumps(payload,ensure_ascii=False),json.dumps(results,ensure_ascii=False),queue_id))
            active=self.active_exports.get(queue_id)
            if active:
                active['payload']=payload
                for item in active.get('jobs',[]):
                    item['origin_label']=context.get('origin_label','Veio do Preparar Lote')
                    valid=(item.get('state')=='Concluído' and item.get('validated') is True)
                    if not valid:item_status='Falha na renderização'
                    elif schedule_status=='Na fila mLabs':
                        item_status=('Na fila mLabs' if os.path.normcase(os.path.abspath(str(item.get('path') or ''))) in scheduled
                                     else 'Não enviado à mLabs')
                    else:item_status=schedule_status
                    item['schedule_status']=item_status

    def mark_review_edit_applied(self, queue_id, edit_context):
        with self.lock,self.db() as db:
            row=db.execute('SELECT payload FROM render_queue WHERE id=?',(queue_id,)).fetchone()
            if not row:return
            try:payload=json.loads(row[0] or '{}')
            except (TypeError,ValueError):payload={}
            payload['review_edit_context']=edit_context
            db.execute('UPDATE render_queue SET payload=? WHERE id=?',(json.dumps(payload,ensure_ascii=False),queue_id))
            active=self.active_exports.get(queue_id)
            if active:active['payload']=payload

    def _start_next_export_locked(self):
        if self.stopping or (self.task_control and self.task_control.tasks_paused):
            return
        while len(self.active_exports) < self.MAX_PARALLEL_EXPORTS:
            with self.db() as db:
                row=db.execute("SELECT id,payload,profile,results FROM render_queue WHERE status='Na fila' ORDER BY created,rowid LIMIT 1").fetchone()
                if not row:
                    break
                queue_id=row[0]
                payload=json.loads(row[1])
                previous_results=json.loads(row[3] or '[]')
                db.execute("UPDATE render_queue SET status='Renderizando' WHERE id=?",(queue_id,))
            profile=payload['profile']
            items=payload['items']
            sources=payload['sources']
            folder=Path(payload['folder'])
            previous_by_id={job.get('id'):job for job in previous_results if isinstance(job,dict) and job.get('id')}
            jobs=[]
            for item in items:
                previous=previous_by_id.get(item['id'])
                saved_path=previous.get('path') if previous and previous.get('state')=='Concluído' else None
                if isinstance(saved_path,str) and saved_path and Path(saved_path).is_file():
                    jobs.append(dict(previous))
                else:
                    report=item.get('processing') if isinstance(item.get('processing'),dict) else {}
                    jobs.append(dict(id=item['id'],name=sources[item['id']]['name'],state='Na fila',headline='',path='',updated_at=time.time(),
                                     duration_original=report.get('duration_original'),duration_processed=report.get('duration_processed'),
                                     duration_operation=report.get('duration_operation','preservado'),render_preset=report.get('processing_preset','original'),
                                     scene_report=report.get('scene_report')))
            cancel=threading.Event()
            self.active_exports[queue_id]=dict(profile=profile['id'],jobs=jobs,cancel=cancel,sources=set(sources),payload=payload)
            self._sync_export_compat_locked()

            def work(queue_id=queue_id, payload=payload, profile=profile, items=items,
                     folder=folder, sources=sources, jobs=jobs, cancel=cancel):
                try:
                    self.export(profile,items,folder,cancel,sources,jobs,payload.get('render_options'),queue_id)
                except Exception as error:
                    for job in jobs:
                        if job['state'] in ('Na fila','Renderizando'):
                            job.update(state='Falhou',error=str(error)[:1800],updated_at=time.time())
                finally:
                    self._finalize_export(queue_id, payload, jobs, cancel)
            threading.Thread(target=work,daemon=True,name='wallace-editor-export').start()

    def _persist_export_result(self, queue_id, status, results):
        """Keep retrying a transient SQLite/disk-full write instead of killing the render worker.

        A completed MP4 and its queue result must become durable before this
        worker releases its slot. That prevents a full disk from orphaning a
        batch as permanently "Renderizando" or losing the result needed for
        safe retry/review.
        """
        delay = 1.0
        last_log = 0.0
        serialized = json.dumps(results, ensure_ascii=False)
        while True:
            try:
                with self.db() as db:
                    cursor = db.execute(
                        'UPDATE render_queue SET status=?,results=? WHERE id=?',
                        (status, serialized, queue_id),
                    )
                    if cursor.rowcount != 1:
                        raise sqlite3.OperationalError('O lote de renderização não foi encontrado ao salvar o resultado.')
                return
            except sqlite3.Error as error:
                with self.lock:
                    active = self.active_exports.get(queue_id)
                    if active:
                        active['persistence_error'] = str(error)[:240]
                        active['persistence_pending'] = True
                now = time.monotonic()
                if now - last_log >= 60:
                    try:
                        import logging
                        logging.getLogger(__name__).error(
                            'Resultado do lote %s ainda não pôde ser salvo; o worker manterá a vaga e tentará novamente: %s',
                            queue_id, error,
                        )
                    except Exception:
                        pass
                    last_log = now
                # The current render is safe on disk; do not start more work
                # until SQLite accepts its durable result.
                time.sleep(delay)
                delay = min(delay * 1.5, 15.0)

    def _finalize_export(self, queue_id, payload, jobs, cancel):
        with self.lock:
            results = [dict(job) for job in jobs]
            review_context = payload.get('review_context') if isinstance(payload.get('review_context'), dict) else None
            if review_context:
                label = review_context.get('origin_label', 'Veio do Preparar Lote')
                for result in results:
                    result['origin_label'] = label
                    result['schedule_status'] = review_context.get(
                        'schedule_status', 'Pendente para agendar no mLabs'
                    )
            paused = (self.task_control and self.task_control.tasks_paused and not cancel.is_set()
                      and any(job.get('state') in ('Pausado', 'Na fila') for job in results))
            status = ('Pausado' if paused else
                      'Cancelado' if cancel.is_set() else
                      'Concluído' if results and all(job.get('state') == 'Concluído' for job in results)
                      else 'Concluído com falhas')

        self._persist_export_result(queue_id, status, results)
        if getattr(self, 'cleanup', None):
            try:
                self.cleanup.export_completed(payload, results)
            except Exception:
                pass

        with self.lock:
            active = self.active_exports.get(queue_id)
            if active:
                active.pop('persistence_error', None)
                active.pop('persistence_pending', None)
            self.active_exports.pop(queue_id, None)
            self._sync_export_compat_locked()
            try:
                self._start_next_export_locked()
            except Exception as error:
                # The supervisor will retry the durable queue after SQLite
                # recovers; a dispatch error must not escape this worker.
                try:
                    import logging
                    logging.getLogger(__name__).error('Falha ao iniciar o próximo lote de renderização: %s', error)
                except Exception:
                    pass

        flow_bridge = getattr(self, 'flow_bridge', None)
        if flow_bridge:
            try:
                flow_bridge.on_render_completed(dict(
                    id=queue_id, status=status, results=results,
                    review_context=review_context,
                ))
            except Exception:
                # Flow reconciliation is secondary; it cannot invalidate saved MP4s.
                pass

    def _export_supervisor(self):
        """Recover queued exports after transient DB errors without a manual kick."""
        last_log = 0.0
        while not self._export_supervisor_stop.is_set():
            if self.stopping:
                return
            try:
                with self.lock:
                    self._start_next_export_locked()
            except Exception as error:
                now = time.monotonic()
                if now - last_log >= 60:
                    try:
                        import logging
                        logging.getLogger(__name__).error('Supervisor da renderização aguardando recuperação do banco: %s', error)
                    except Exception:
                        pass
                    last_log = now
            self._export_supervisor_stop.wait(2.0)

    def _sync_export_compat_locked(self):
        """Keep the legacy single-render fields pointed at one active lot."""
        active=next(iter(self.active_exports.values()),None)
        self.export_busy=bool(self.active_exports)
        self.export_cancel=active['cancel'] if active else threading.Event()
        self.jobs=active['jobs'] if active else self.jobs
        self.jobs_profile=active['profile'] if active else ''
        self.export_sources=set().union(*(entry['sources'] for entry in self.active_exports.values())) if self.active_exports else set()

    def is_profile_rendering(self, profile_id):
        with self.lock:
            return any(entry['profile']==profile_id for entry in self.active_exports.values())

    def cancel_exports(self, queue_id=None):
        with self.lock:
            entries=([self.active_exports.get(queue_id)] if queue_id else list(self.active_exports.values()))
            for entry in entries:
                if entry:
                    entry['cancel'].set()
            return sum(bool(entry) for entry in entries)

    def pause_tasks(self):
        """Keep queued exports in the database without letting them start during a global pause."""
        with self.lock, self.db() as db:
            result = db.execute(
                "UPDATE render_queue SET status='Pausado' WHERE status='Na fila'"
            )
            return result.rowcount

    def resume_tasks(self):
        with self.lock:
            with self.db() as db:
                db.execute(
                    "UPDATE render_queue SET status='Na fila' WHERE status='Pausado'"
                )
            self._start_next_export_locked()

    def stop_for_restart(self):
        """Stop active renders but leave queued renders durable for the next startup."""
        with self.lock:
            self.stopping = True
            for entry in self.active_exports.values():
                entry['cancel'].set()
            with self.db() as db:
                queued=db.execute("SELECT id,payload FROM render_queue WHERE status='Na fila'").fetchall()
                # The editor connection returns ordinary SQLite tuples. Keep queued
                # jobs intact so startup can resume them, instead of indexing rows
                # by column name (which crashed the restart coordinator) or
                # converting the queue into cancelled work.
            return len(queued),len(self.active_exports)

    def restart_work_active(self):
        with self.lock:
            return bool(self.active_exports)

def register_editor(app, studio):
    editor = Editor(studio.root, studio)
    app.editor = editor
    register_template_cloner(app, studio)
    auto_pipeline_resume_lock = threading.Lock()

    def attach_mlabs_item_status(entries):
        """Annotate rendered paths already recorded by the local mLabs queue.

        Successful mLabs handoff may trigger local-file retention later. Keep
        the render history informative and prevent a second transfer of the
        same file after its local MP4 has been safely removed.
        """
        path_keys={}
        for entry in entries:
            path=(entry.get('_status_path') or entry.get('path')) if isinstance(entry,dict) else None
            if not isinstance(path,str) or not path:
                continue
            try:key=os.path.normcase(os.path.abspath(path))
            except (OSError,ValueError):continue
            path_keys[key]=path
        if not path_keys:
            for entry in entries:
                if isinstance(entry,dict):entry.pop('_status_path',None)
            return entries
        try:
            paths=list(path_keys.values())
            found={}
            with app.mlabs.db() as db:
                for offset in range(0,len(paths),800):
                    chunk=paths[offset:offset+800]
                    placeholders=','.join('?' for _ in chunk)
                    rows=db.execute(
                        f'SELECT path,status FROM items WHERE path IN ({placeholders}) ORDER BY rowid DESC',
                        chunk,
                    ).fetchall()
                    for row in rows:
                        try:key=os.path.normcase(os.path.abspath(row['path']))
                        except (OSError,TypeError,ValueError):continue
                        status=str(row['status'] or '').strip()
                        # Only confirmed mLabs states count as already handed
                        # off. An ambiguous result needs a manual check, while
                        # a failed attempt remains eligible for recovery.
                        if status.startswith(('Agendado na mLabs','Enviado para publicação na mLabs')):
                            found[key]=('confirmed',status)
                        elif key not in found:
                            found[key]=('review' if status.startswith('Conferir resultado') else 'other',status)
            for entry in entries:
                if not isinstance(entry,dict):
                    continue
                path=entry.get('_status_path') or entry.get('path')
                if not isinstance(path,str) or not path:
                    continue
                try:key=os.path.normcase(os.path.abspath(path))
                except (OSError,ValueError):continue
                state=found.get(key)
                if state:
                    kind,status=state
                    if kind=='confirmed':entry['mlabs_status']=status
                    elif kind=='review':entry['mlabs_review_status']=status
        except (sqlite3.Error,AttributeError):
            # Status enrichment must never make the render queue unavailable.
            pass
        finally:
            for entry in entries:
                if isinstance(entry,dict):entry.pop('_status_path',None)
        return entries

    @app.get('/api/editor/state')
    def editor_state():
        with editor.lock:
            render_queue=editor.queue_state()
            for lot in render_queue:
                attach_mlabs_item_status(lot.get('results') or [])
                attach_mlabs_item_status(lot.get('jobs') or [])
            return jsonify(profiles=editor.profiles(),sources=[{k:v for k,v in s.items() if k!='path'} for s in editor.sources.values()],jobs=editor.jobs,jobs_profile=editor.jobs_profile,export_busy=editor.export_busy,render_queue=render_queue,analysis=editor.analysis)

    @app.get('/api/editor/catalog')
    def editor_catalog():
        return jsonify(profiles=editor.profile_catalog())

    @app.get('/api/editor/scene-headlines/catalog')
    def editor_scene_headlines_catalog():
        with editor.scene_headline_catalog_lock:
            try:
                rows=json.loads(editor.scene_headline_catalog_path.read_text(encoding='utf-8'))
            except FileNotFoundError:
                rows=[]
            except (OSError,ValueError,TypeError):
                rows=[]
        if not isinstance(rows,list): rows=[]
        return jsonify(entries=[row for row in rows if isinstance(row,dict)])

    @app.post('/api/editor/scene-headlines/catalog')
    def editor_save_scene_headline_reference():
        data=request.get_json(silent=True) or {}
        if not isinstance(data,dict): raise ValueError('Dados inválidos para salvar a referência.')
        name=re.sub(r'\s+',' ',str(data.get('character') or '')).strip()[:80]
        if not name: raise ValueError('Informe o personagem antes de salvar a referência.')
        signature_sets=data.get('signatures')
        if not isinstance(signature_sets,list) or not signature_sets or len(signature_sets)>3:
            raise ValueError('A referência visual está inválida. Capture o frame novamente.')
        normalized=[]
        for values in signature_sets:
            if not isinstance(values,list) or len(values)!=144:
                raise ValueError('A assinatura do frame está inválida.')
            clean=[]
            for value in values:
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0 or value>255:
                    raise ValueError('A assinatura do frame contém valores inválidos.')
                clean.append(round(float(value),2))
            normalized.append(clean)
        preview=str(data.get('preview') or '')
        if preview and (not preview.startswith('data:image/jpeg;base64,') or len(preview)>180_000):
            raise ValueError('A prévia precisa ser uma imagem JPEG pequena. Capture o frame novamente.')
        entry={
            'id':uuid.uuid4().hex,
            'character':name,
            'series':re.sub(r'\s+',' ',str(data.get('series') or '')).strip()[:80],
            'niche':re.sub(r'\s+',' ',str(data.get('niche') or '')).strip()[:80],
            'context':re.sub(r'\s+',' ',str(data.get('context') or '')).strip()[:240],
            'signatures':normalized,
            'preview':preview,
            'created_at':datetime.now().isoformat(timespec='seconds'),
        }
        with editor.scene_headline_catalog_lock:
            try:
                rows=json.loads(editor.scene_headline_catalog_path.read_text(encoding='utf-8'))
                if not isinstance(rows,list): rows=[]
            except (FileNotFoundError,OSError,ValueError,TypeError):
                rows=[]
            if len(rows)>=300: raise ValueError('O catálogo local atingiu 300 referências. Remova algumas antes de adicionar mais.')
            rows.append(entry)
            temp=editor.scene_headline_catalog_path.with_suffix('.tmp')
            temp.write_text(json.dumps(rows,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
            os.replace(temp,editor.scene_headline_catalog_path)
        return jsonify(ok=True,entry=entry),201

    @app.post('/api/editor/scene-headlines/catalog/delete')
    def editor_delete_scene_headline_reference():
        data=request.get_json(silent=True) or {}
        reference_id=str(data.get('id') or '').strip()
        if not reference_id: raise ValueError('Referência inválida.')
        with editor.scene_headline_catalog_lock:
            try:
                rows=json.loads(editor.scene_headline_catalog_path.read_text(encoding='utf-8'))
            except (FileNotFoundError,OSError,ValueError,TypeError):
                rows=[]
            kept=[row for row in rows if isinstance(row,dict) and str(row.get('id'))!=reference_id] if isinstance(rows,list) else []
            if len(kept)==len(rows): raise ValueError('A referência selecionada não foi encontrada.')
            temp=editor.scene_headline_catalog_path.with_suffix('.tmp')
            temp.write_text(json.dumps(kept,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
            os.replace(temp,editor.scene_headline_catalog_path)
        return jsonify(ok=True,deleted=reference_id)

    @app.get('/api/editor/capabilities')
    def editor_capabilities():
        # Let a frontend build remain compatible with an older live backend.
        # Recovery controls stay hidden until the server has loaded this route.
        return jsonify(retry_failed_render=True, durable_flow_recovery=True,
                       resume_interrupted_render=True)

    @app.get('/api/editor/primary-transfer-status')
    def editor_primary_transfer_status():
        if studio.root.resolve()==Path(__file__).resolve().parent:
            return jsonify(is_primary=True,state='primary',available=False,exists=False)
        profile=editor.profile(request.args.get('profile',''))
        if not profile or profile.get('archived'):
            raise ValueError('Escolha uma conta ativa para conferir a instância 65.')
        try:
            match=_primary_profile_match(profile)
        except ValueError as error:
            return jsonify(is_primary=False,state='unavailable',available=False,exists=False,error=str(error))
        try:
            source_session=_saved_browser_profile_path(app.mlabs,profile['id'])
            session_available=source_session.is_dir() and any(source_session.iterdir())
        except (OSError,ValueError):
            session_available=False
        if match:
            return jsonify(is_primary=False,state='exists',available=True,exists=True,
                            target_handle=match['handle'],target_name=match['name'],
                            target_archived=match['archived'],browser_session_available=session_available)
        return jsonify(is_primary=False,state='ready',available=True,exists=False,
                       browser_session_available=session_available)

    @app.post('/api/editor/send-to-primary')
    def editor_send_to_primary():
        if studio.root.resolve()==Path(__file__).resolve().parent:
            raise ValueError('Esta conta já está na instância 65.')
        data=request.get_json(silent=True) or {}
        profile_id=data.get('profile')
        profile=editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha uma conta ativa antes de enviar para a instância 65.')
        if editor.is_profile_rendering(profile_id):
            raise ValueError('Aguarde a renderização desta conta terminar antes de enviá-la.')
        if any(row.get('profile')==profile_id and row.get('status') in ('Na fila','Renderizando','Pausado')
               for row in editor.queue_state()):
            raise ValueError('Esta conta tem renderizações na fila. Termine ou remova esses lotes antes de enviá-la.')
        with app.mlabs.db() as db:
            unfinished=db.execute(
                "SELECT status FROM batches WHERE account=? AND status NOT IN ('Concluído','Falhou','Cancelado','Cancelada') LIMIT 1",
                (profile_id,),
            ).fetchone()
            caption_row=db.execute('SELECT value FROM settings WHERE key=?',
                                   (app.mlabs.caption_setting_key(profile_id),)).fetchone()
            cover_row=db.execute('SELECT value FROM settings WHERE key=?',
                                 (app.mlabs.cover_setting_key(profile_id),)).fetchone()
        if unfinished:
            raise ValueError('Esta conta tem uma produção mLabs pendente. Conclua-a antes de enviá-la para a instância 65.')

        match=_primary_profile_match(profile)
        if match:
            raise ValueError(f"{match['handle'] or 'Esta conta'} já existe na instância 65. Nenhuma alteração foi enviada.")

        # Validate every file before changing either instance.
        assets=[]
        editor_root=editor.root.resolve()
        for field,action in (('avatar','avatar'),('template','template'),('background','background')):
            name=profile.get(field)
            if not name:
                continue
            path=(editor_root/str(name)).resolve()
            try:
                path.relative_to(editor_root)
            except ValueError as error:
                raise ValueError('Um arquivo visual desta conta está fora da pasta do Editor.') from error
            if not path.is_file():
                raise ValueError(f"Não encontrei o arquivo visual '{field}' desta conta. Corrija-o antes de enviar.")
            assets.append((action,path))
        cover_path=''
        if cover_row and cover_row['value']:
            cover_path=app.mlabs.validate_cover_path(cover_row['value'])
        profile_data={key:value for key,value in profile.items() if key not in ('count','completed','avatar','template','background')}

        target_created=False
        session_plan=None
        browser_session_copied=False
        try:
            source_session=_saved_browser_profile_path(app.mlabs,profile_id)
            if source_session.is_dir() and any(source_session.iterdir()):
                target_session=Path(_primary_data_root())/'studio_mlabs'/('chrome_'+profile_id)
                session_plan=_stage_browser_profile(source_session,target_session)
            _primary_instance_request('POST','/api/editor/profile',profile_data)
            target_created=True
            for action,path in assets:
                _primary_instance_request('POST','/api/editor/'+action,
                                          {'profile':profile_id,'path':str(path)})
            if caption_row:
                _primary_instance_request('POST','/api/mlabs/caption',
                                          {'profile':profile_id,'caption':caption_row['value'] or ''})
            if cover_path:
                _primary_instance_request('POST','/api/mlabs/cover',
                                          {'profile':profile_id},upload=cover_path)
            if session_plan:
                _commit_browser_profile(session_plan)
                browser_session_copied=True
            archived=editor.manage_profile(profile_id,'archive-profile')
        except Exception:
            if session_plan:
                _rollback_browser_profile(session_plan)
            if target_created:
                try:_primary_instance_request('DELETE','/api/mlabs/cover',{'profile':profile_id})
                except Exception:pass
                try:_primary_instance_request('POST','/api/mlabs/caption',
                                              {'profile':profile_id,'caption':''})
                except Exception:pass
                try:_primary_instance_request('POST','/api/editor/delete-profile',{'profile':profile_id})
                except Exception:pass
            raise
        return jsonify(ok=True,profile=archived,state='sent',target='65',
                       browser_session_copied=browser_session_copied,
                       requires_mlabs_validation=True,
                       message=('Conta e sessão salva do Chrome enviadas para a instância 65 e arquivadas aqui. '
                                'Valide o acesso mLabs na 65 antes de publicar.' if browser_session_copied else
                                'Conta enviada para a instância 65 e arquivada aqui. Não havia sessão salva na 66; entre na mLabs e nos demais sites pela 65 antes de publicar.'))

    @app.post('/api/editor/send-browser-session-to-primary')
    def editor_send_browser_session_to_primary():
        if studio.root.resolve()==Path(__file__).resolve().parent:
            raise ValueError('Esta conta já está na instância 65.')
        data=request.get_json(silent=True) or {}
        profile_id=data.get('profile')
        profile=editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha uma conta ativa para transferir a sessão salva da 66.')
        match=_primary_profile_match(profile)
        if not match:
            raise ValueError('A conta ainda não existe na 65. Use Enviar para 65 primeiro.')
        if str(match.get('id') or '')!=str(profile_id):
            raise ValueError('A conta existe na 65 com outro cadastro; não consigo associar os cookies com segurança.')
        if match.get('archived'):
            raise ValueError('A conta está arquivada na 65. Reative o cadastro antes de transferir a sessão.')
        if _primary_profile_has_active_work(profile_id):
            raise ValueError('Esta conta tem uma tarefa ativa na 65. Aguarde terminar antes de trocar os cookies salvos.')
        source_session=_saved_browser_profile_path(app.mlabs,profile_id)
        if not source_session.is_dir() or not any(source_session.iterdir()):
            raise ValueError('Não encontrei sessão salva nesta conta da 66. Faça login no Chrome dela e tente novamente.')
        target_session=Path(_primary_data_root())/'studio_mlabs'/('chrome_'+str(profile_id))
        plan=_stage_browser_profile(source_session,target_session)
        try:
            _commit_browser_profile(plan)
        except Exception:
            _rollback_browser_profile(plan)
            raise
        return jsonify(ok=True,state='session_sent',target='65',backup=bool(plan.get('backup')),
                       message='Cookies e logins salvos no Chrome desta conta foram copiados para a 65. Valide o acesso antes de publicar.')

    @app.post('/api/editor/headlines-bulk/preview')
    def editor_headlines_bulk_preview():
        data=request.get_json(silent=True) or {}
        if not isinstance(data,dict):raise ValueError('Dados da operação em massa inválidos.')
        plans=editor.headline_bulk_plan(data)
        return jsonify(plans=[{key:value for key,value in plan.items() if key in
                               ('id','handle','name','original_headline','headline','profile_before','profile_after','changed_fields')}
                              for plan in plans])

    @app.post('/api/editor/headlines-bulk/apply')
    def editor_headlines_bulk_apply():
        data=request.get_json(silent=True) or {}
        if not isinstance(data,dict):raise ValueError('Dados da operação em massa inválidos.')
        with studio.lock:
            result=editor.apply_headline_bulk(data)
        return jsonify(ok=True,operation_id=result['operation_id'],updated=result['updated'])

    @app.get('/api/editor/headlines-bulk/history')
    def editor_headlines_bulk_history():
        return jsonify(history=editor.headline_bulk_history())

    @app.post('/api/editor/headlines-bulk/undo')
    def editor_headlines_bulk_undo():
        data=request.get_json(silent=True) or {}
        with studio.lock:
            result=editor.undo_headline_bulk(data.get('id'))
        return jsonify(result)

    @app.get('/api/editor/activity')
    def editor_activity():
        render_queue=editor.activity_state()
        if editor.lock.acquire(timeout=.15):
            try:
                jobs=[dict(job) for job in editor.jobs if isinstance(job,dict)]
                jobs_profile=editor.jobs_profile
                export_busy=editor.export_busy
                analysis=dict(editor.analysis)
                active_slots=len(editor.active_exports)
            finally:
                editor.lock.release()
        else:
            # Keep status polling responsive while an export owns the editor
            # lock. Queue states are persisted and still provide a real count.
            active_slots=sum(row.get('status')=='Renderizando' for row in render_queue)
            jobs=[]
            jobs_profile=''
            export_busy=active_slots>0
            analysis={}
        return jsonify(jobs=jobs,jobs_profile=jobs_profile,export_busy=export_busy,
                       render_queue=render_queue,analysis=analysis,
                       active_slots=active_slots,capacity=editor.MAX_PARALLEL_EXPORTS)

    @app.get('/api/editor/queue/<queue_id>')
    def editor_queue_item(queue_id):
        if not isinstance(queue_id,str) or len(queue_id)!=32 or any(c not in '0123456789abcdef' for c in queue_id):
            return jsonify(error='Lote inválido.'),400
        with editor.db() as db:
            row=db.execute('SELECT id,profile,handle,status,results FROM render_queue WHERE id=?',(queue_id,)).fetchone()
        if not row:
            return jsonify(error='Lote não encontrado.'),404
        queue_id,profile_id,handle,status,raw_results=row
        try:results=json.loads(raw_results or '[]')
        except (TypeError,ValueError):results=[]
        return jsonify(id=queue_id,profile=profile_id,handle=handle,status=status,results=results)

    def preview_row(queue_id, source_id):
        if (not isinstance(queue_id,str) or len(queue_id)!=32 or any(c not in '0123456789abcdef' for c in queue_id)
                or not isinstance(source_id,str) or not 1<=len(source_id)<=128
                or any(not (c.isalnum() or c in '_-') for c in source_id)):
            return None,None,None
        with editor.db() as db:
            query=db.execute('SELECT id,profile,handle,payload,status,results,created FROM render_queue WHERE id=?',(queue_id,))
            raw=query.fetchone();row=dict(zip([column[0] for column in query.description],raw)) if raw else None
        if not row:return None,None,None
        try:
            payload=json.loads(row['payload'] or '{}')
            results=json.loads(row['results'] or '[]')
        except (TypeError,ValueError):return row,{},None
        with editor.lock:
            active=editor.active_exports.get(queue_id)
            if active:results=[dict(job) for job in active.get('jobs',[])]
        job=next((item for item in results if isinstance(item,dict) and item.get('id')==source_id),None)
        item=next((item for item in payload.get('items',[]) if isinstance(item,dict) and item.get('id')==source_id),None)
        if job is None and item is not None:
            source=(payload.get('sources') or {}).get(source_id,{})
            job=dict(id=source_id,name=source.get('name','Vídeo'),state='Pausado' if row['status']=='Pausado' else 'Na fila',path='',headline=item.get('headline',''))
        return row,payload,(job,item)

    @app.get('/api/editor/previews')
    def editor_previews():
        entries=[]
        for lot in editor.queue_state():
            if isinstance(lot.get('review_edit_context'),dict):
                continue
            with editor.db() as db:
                row=db.execute('SELECT payload,created FROM render_queue WHERE id=?',(lot['id'],)).fetchone()
            if not row:continue
            try:payload=json.loads(row[0] or '{}')
            except (TypeError,ValueError):payload={}
            render_options=payload.get('render_options') if isinstance(payload.get('render_options'),dict) else {}
            item_by_id={item.get('id'):item for item in payload.get('items',[]) if isinstance(item,dict)}
            jobs=lot.get('jobs') or lot.get('results') or []
            known={job.get('id') for job in jobs if isinstance(job,dict)}
            for source_id,item in item_by_id.items():
                if source_id not in known:
                    source=(payload.get('sources') or {}).get(source_id,{})
                    jobs.append(dict(id=source_id,name=source.get('name','Vídeo'),state='Pausado' if lot['status']=='Pausado' else 'Na fila',headline=item.get('headline',''),path=''))
            for job in jobs:
                if not isinstance(job,dict):continue
                source_id=job.get('id');item=item_by_id.get(source_id,{})
                source=(payload.get('sources') or {}).get(source_id,{})
                rendered=job.get('state')=='Concluído' and job.get('validated') is True and isinstance(job.get('path'),str) and Path(job['path']).suffix.casefold()=='.mp4'
                output_available=bool(rendered and Path(job['path']).is_file())
                thumbnail=editor.preview_thumbnail_path(lot['id'],source_id) if rendered else None
                thumbnail_available=bool(thumbnail and (thumbnail.is_file() or output_available))
                entries.append(dict(queue_id=lot['id'],profile=lot['profile'],handle=lot['handle'],batch_status=lot['status'],
                    created=row[1],id=source_id,name=job.get('name') or source.get('name') or 'Vídeo',headline=job.get('headline') or item.get('headline',''),
                    state=job.get('state','Na fila'),review_status=job.get('review_status','pending'),path=job.get('path','') if output_available else '',
                    _status_path=job.get('path',''),
                    video_url=f"/api/editor/rendered/{lot['id']}/{source_id}" if output_available else '',
                    thumbnail_url=f"/api/editor/rendered-thumb/{lot['id']}/{source_id}" if thumbnail_available else '',
                    duration_original=job.get('duration_original',source.get('duration')),duration_final=job.get('duration_final'),
                    duration_processed=job.get('duration_processed'),duration_operation=job.get('duration_operation','preservado'),
                    scene_report=job.get('scene_report'),render_quality=job.get('output_quality'),
                    width=job.get('width'),height=job.get('height'),validated=output_available,
                    output_removed=bool(rendered and not output_available),error=job.get('error',''),
                    render_options=render_options,auto_schedule=lot.get('auto_schedule'),
                    origin_label=job.get('origin_label') or ((payload.get('review_context') or {}).get('origin_label','') if isinstance(payload.get('review_context'),dict) else ''),
                    schedule_status=job.get('schedule_status') or ((payload.get('review_context') or {}).get('schedule_status','') if isinstance(payload.get('review_context'),dict) else ''),
                    schedule_message=(payload.get('review_context') or {}).get('message','') if isinstance(payload.get('review_context'),dict) else '',
                    review_plan_id=(payload.get('review_context') or {}).get('plan_id','') if isinstance(payload.get('review_context'),dict) else '',
                    review_profile_id=(payload.get('review_context') or {}).get('profile_id','') if isinstance(payload.get('review_context'),dict) else '',
                    review_flow_id=(payload.get('review_context') or {}).get('flow_id','') if isinstance(payload.get('review_context'),dict) else ''))
        entries.sort(key=lambda entry:(-float(entry.get('created') or 0),str(entry.get('handle','')).casefold(),str(entry.get('name','')).casefold()))
        attach_mlabs_item_status(entries)
        return jsonify(items=entries,active=sum(item['state'] in ('Na fila','Pausado','Renderizando') for item in entries),completed=sum(item['state']=='Concluído' and item['validated'] for item in entries))

    @app.get('/api/editor/rendered/<queue_id>/<source_id>')
    def editor_rendered_video(queue_id,source_id):
        row,payload,pair=preview_row(queue_id,source_id)
        job=pair[0] if pair else None
        if not row or not job:return jsonify(error='Vídeo não encontrado.'),404
        path=Path(job.get('path') or '')
        if job.get('state')!='Concluído' or job.get('validated') is not True or path.suffix.casefold()!='.mp4' or not path.is_file():
            return jsonify(error='Este MP4 ainda não foi validado.'),404
        return send_file(path,mimetype='video/mp4',conditional=True)

    @app.get('/api/editor/rendered-thumb/<queue_id>/<source_id>')
    def editor_rendered_thumbnail(queue_id,source_id):
        row,payload,pair=preview_row(queue_id,source_id)
        job=pair[0] if pair else None
        if not row or not job:return '',404
        path=Path(job.get('path') or '')
        if job.get('state')!='Concluído' or job.get('validated') is not True or path.suffix.casefold()!='.mp4':return '',404
        thumb=editor.preview_thumbnail_path(queue_id,source_id)
        if not thumb.is_file():
            if not path.is_file() or not editor.cache_preview_thumbnail(queue_id,source_id,path):return '',404
        return send_file(thumb,mimetype='image/jpeg',conditional=True)

    @app.post('/api/editor/previews/<queue_id>/<source_id>/review')
    def editor_preview_review(queue_id,source_id):
        data=request.get_json(silent=True) or {};status=data.get('status')
        if status not in ('approved','review_needed','pending'):return jsonify(error='Estado de revisão inválido.'),400
        row,payload,pair=preview_row(queue_id,source_id)
        job=pair[0] if pair else None
        if not row or not job:return jsonify(error='Vídeo não encontrado.'),404
        if job.get('state')!='Concluído' or job.get('validated') is not True:return jsonify(error='A revisão só fica disponível após validar o render.'),409
        with editor.lock,editor.db() as db:
            current=db.execute('SELECT results FROM render_queue WHERE id=?',(queue_id,)).fetchone()
            try:results=json.loads(current[0] or '[]')
            except (TypeError,ValueError):results=[]
            for item in results:
                if isinstance(item,dict) and item.get('id')==source_id:item['review_status']=status;item['review_updated_at']=time.time()
            active=editor.active_exports.get(queue_id)
            if active:
                for item in active.get('jobs',[]):
                    if item.get('id')==source_id:item['review_status']=status;item['review_updated_at']=time.time()
            db.execute('UPDATE render_queue SET results=? WHERE id=?',(json.dumps(results,ensure_ascii=False),queue_id))
        return jsonify(ok=True,status=status)

    @app.post('/api/editor/previews/<queue_id>/<source_id>/open')
    def editor_preview_open(queue_id,source_id):
        data=request.get_json(silent=True) or {}
        row,payload,pair=preview_row(queue_id,source_id)
        job=pair[0] if pair else None
        if not row or not job:return jsonify(error='Vídeo não encontrado.'),404
        path=Path(job.get('path') or '')
        if job.get('state')!='Concluído' or job.get('validated') is not True or not path.is_file():
            return jsonify(error='Este MP4 ainda não foi validado.'),409
        target=path.parent if data.get('target')=='folder' else path
        if hasattr(os,'startfile'):os.startfile(str(target))
        else:subprocess.Popen(['xdg-open',str(target)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return jsonify(ok=True)

    @app.get('/api/editor/analysis/<source_id>')
    def editor_analysis(source_id):
        with editor.lock:
            return jsonify(result=editor.analysis.get(source_id))

    @app.get('/api/editor/video/<sid>')
    def video(sid):
        source = editor.sources.get(sid)
        if not source: return '',404
        return send_file(source['path'], conditional=True)

    def resume_auto_pipeline(queue_id):
        """Continue an interrupted automatic pipeline from its saved renders."""
        if (not isinstance(queue_id,str) or len(queue_id)!=32
                or any(char not in '0123456789abcdef' for char in queue_id)):
            raise ValueError('Lote de renderização inválido.')
        mlabs=getattr(app,'mlabs',None)
        if not mlabs:
            raise ValueError('A fila mLabs não está disponível nesta instância.')
        with auto_pipeline_resume_lock:
            with editor.lock,editor.db() as db:
                row=db.execute('SELECT profile,handle,payload,status,results FROM render_queue WHERE id=?',(queue_id,)).fetchone()
                if not row:
                    raise ValueError('Lote de renderização não encontrado.')
                profile_id,handle,payload_json,render_status,results_json=row
                if render_status in ('Na fila','Renderizando','Pausado','Retomando fluxo mLabs'):
                    raise ValueError('A renderização ainda está ativa ou pausada. Aguarde a fila terminar antes de retomar a mLabs.')
                try:
                    payload=json.loads(payload_json or '{}')
                    results=json.loads(results_json or '[]')
                except (TypeError,ValueError):
                    raise ValueError('Não foi possível ler os resultados salvos deste lote.')
                pipeline=payload.get('auto_schedule') if isinstance(payload,dict) else None
                review_context=payload.get('review_context') if isinstance(payload,dict) else None
                if not isinstance(pipeline,dict) or not pipeline.get('id'):
                    raise ValueError('Este lote não pertence ao fluxo automático mLabs.')
                if isinstance(review_context,dict) and review_context.get('workflow_mode') in ('review','radar_review'):
                    raise ValueError('Este lote pertence à revisão do Radar e deve continuar no fluxo de revisão.')
                pipeline_id=str(pipeline.get('id'))
                current=next(iter(mlabs.auto_pipeline_state([pipeline_id])),None)
                if current and current.get('batch_ids'):
                    return dict(ok=True,existing=True,batch_ids=current['batch_ids'],
                                message='Este fluxo já está na fila mLabs; nada foi duplicado.')
                if not current or current.get('status')!='Pausado':
                    raise ValueError('O fluxo não está pausado. Atualize a fila para conferir o estado mais recente.')
                profile=editor.profile(profile_id)
                if not profile or profile.get('archived'):
                    raise ValueError('O perfil de destino está arquivado ou não existe mais.')
                valid=[]
                for item in results if isinstance(results,list) else []:
                    if not isinstance(item,dict) or item.get('state')!='Concluído' or not item.get('path'):
                        continue
                    path=Path(item['path']).resolve()
                    if path.is_file() and path.suffix.casefold()=='.mp4':
                        valid.append(item)
                if not valid:
                    raise ValueError('Não há MP4s concluídos e disponíveis para retomar este fluxo.')
                if len(valid)<len(payload.get('items',[])):
                    normalized_status='Concluído com falhas'
                else:
                    normalized_status='Concluído'
                # Reserve this saved lot while the original automatic scheduler
                # verifies mLabs availability. A retry is idempotent by pipeline ID.
                db.execute("UPDATE render_queue SET status='Retomando fluxo mLabs' WHERE id=?",(queue_id,))
                render_job=dict(id=queue_id,profile=profile_id,handle=handle,
                                status=normalized_status,results=results)
            try:
                batch_ids=mlabs.schedule_auto_pipeline(pipeline,render_job)
                with editor.lock,editor.db() as db:
                    db.execute('UPDATE render_queue SET status=? WHERE id=?',(normalized_status,queue_id))
                count=len(batch_ids or [])
                return dict(ok=True,batch_ids=batch_ids or [],queued=count,
                            message=(f'{len(valid)} Reel(s) retomaram o fluxo automático e foram encaminhados à fila mLabs.'
                                     if count else 'O fluxo foi conferido; nenhum Reel válido precisou entrar na fila mLabs.'))
            except Exception as error:
                message=str(error).split('?')[0][:240]
                with editor.lock,editor.db() as db:
                    db.execute('UPDATE render_queue SET status=? WHERE id=?',(normalized_status,queue_id))
                mlabs.update_auto_pipeline(pipeline_id,'Pausado',message)
                raise ValueError(message)

    @app.post('/api/editor/<action>')
    def editor_action(action):
        data = request.get_json(silent=True) or {}
        if not isinstance(data,dict): raise ValueError('Dados inválidos.')
        if action=='resume-auto-pipeline':
            return jsonify(resume_auto_pipeline(data.get('id')))
        with studio.lock:
            if action=='cancel-export':
                return jsonify(ok=True,cancelled=editor.cancel_exports(data.get('id')))
            if action=='retry-failed-render':
                return jsonify(editor.retry_failed_export(data.get('id')))
            if action=='resume-interrupted-render':
                return jsonify(editor.resume_interrupted_export(data.get('id')))
            if action=='remove-queue-item':
                editor.remove_queue_item(data.get('id'))
                return jsonify(ok=True)
            if action=='clear-finished-queue':
                return jsonify(ok=True, removed=editor.clear_finished_queue())
            profile_actions=('profile','duplicate-profile','archive-profile','restore-profile','delete-profile','avatar','template','background','clear-template','clear-background','identity-preview')
            if studio.busy and action not in profile_actions: raise ValueError('Aguarde ou cancele a tarefa atual.')
            if action in ('analyze-borders','analyze-scenes'):
                from wallace_video_tools import borders,scenes
                sid=data.get('id');source=editor.sources.get(sid)
                if not source:raise ValueError('Selecione um vídeo.')
                maximum=float(data.get('maximum',60));minimum=float(data.get('minimum',5));sensitivity=float(data.get('sensitivity',.3))
                kind='borders' if action=='analyze-borders' else 'scenes'
                with editor.lock:editor.analysis[sid]=dict(kind=kind,status='Analisando')
                def analyze():
                    try:
                        result=borders(source,studio.cancel) if kind=='borders' else scenes(source,studio.cancel,maximum,minimum,sensitivity)
                        with editor.lock:editor.analysis[sid]=dict(kind=kind,status='Pronto',**result)
                    except BaseException:
                        with editor.lock:editor.analysis[sid]=dict(kind=kind,status='Cancelado' if studio.cancel.is_set() else 'Falhou')
                        raise
                studio.start('Analisando bordas' if kind=='borders' else 'Encontrando cenas',analyze)
                return jsonify(ok=True)
            if action=='create-clips':
                source=editor.sources.get(data.get('id'));ranges=data.get('ranges',[])
                if not source:raise ValueError('Selecione um vídeo.')
                return jsonify(ids=editor.create_clip_sources(source,ranges))
            if action == 'profile':
                if editor.is_profile_rendering(data.get('id')):
                    raise ValueError('Aguarde a renderização antes de alterar este perfil.')
                return jsonify(profile=editor.save(data))
            if action in ('duplicate-profile','archive-profile','restore-profile','delete-profile'):
                if editor.is_profile_rendering(data.get('profile')) and action!='duplicate-profile':
                    raise ValueError('Aguarde a renderização antes de alterar este perfil.')
                pid=data.get('profile')
                result=editor.manage_profile(pid, action)
                if action=='delete-profile' and getattr(app,'baskets',None):
                    try: app.baskets.clear_profile(pid)
                    except Exception: pass
                return jsonify(profile=result)
            if action == 'import':
                paths = data.get('paths',[])
                if not isinstance(paths,list) or not 1 <= len(paths) <= 200 or any(not isinstance(p,str) for p in paths):
                    raise ValueError('Selecione entre 1 e 200 arquivos.')
                review_target=data.get('review_target')
                if review_target is not None:
                    review_target=app.onlypult_flow.validate_review_edit_target(review_target)
                studio.start('Preparando vídeos no editor',lambda:editor.add(paths,studio.cancel,review_target=review_target))
            elif action == 'downloads':
                paths = [j['info'] for j in studio.jobs.values() if j['state'] in ('Concluído','Já baixado')]
                if not paths: raise ValueError('Nenhum download concluído neste lote.')
                studio.start('Preparando vídeos no editor',lambda:editor.add(paths,studio.cancel))
            elif action == 'remove':
                with editor.lock:
                    editor.sources.pop(data.get('id'),None)
                    editor._save_sources_locked()
            elif action in ('avatar','template','background'):
                p = editor.profile(data.get('profile'))
                if not p: raise ValueError('Salve o perfil primeiro.')
                if editor.is_profile_rendering(p['id']):
                    raise ValueError('Aguarde a renderização antes de alterar este perfil.')
                path = Path(data.get('path',''))
                with Image.open(path) as im:
                    if im.width*im.height > 20_000_000: raise ValueError('Escolha uma imagem menor que 20 megapixels.')
                    if action=='template':
                        if im.format!='PNG': raise ValueError('O template deve ser um PNG.')
                        avatar=ImageOps.exif_transpose(im).convert('RGBA').resize((1080,1920),Image.Resampling.LANCZOS)
                    else:
                        size=(1080,1920) if action=='background' else (400,400)
                        avatar = ImageOps.fit(ImageOps.exif_transpose(im).convert('RGB'),size)
                name = p['id']+('_template.png' if action=='template' else '_background_'+uuid.uuid4().hex[:10]+'.jpg' if action=='background' else '.jpg'); avatar.save(editor.root/name)
                p[action]=name
                if action=='template':
                    p.pop('template_clone',None)
                p.pop('count',None);p.pop('completed',None)
                with editor.db() as db: db.execute('UPDATE profiles SET data=? WHERE id=?',(json.dumps(p),p['id']))
            elif action == 'clear-template':
                p=editor.profile(data.get('profile'))
                if not p: raise ValueError('Perfil inválido.')
                if editor.is_profile_rendering(p['id']):
                    raise ValueError('Aguarde a renderização antes de alterar este perfil.')
                p['template']=None
                p.pop('template_clone',None)
                p.pop('count',None);p.pop('completed',None)
                with editor.db() as db: db.execute('UPDATE profiles SET data=? WHERE id=?',(json.dumps(p),p['id']))
            elif action == 'clear-background':
                p=editor.profile(data.get('profile'))
                if not p: raise ValueError('Perfil inválido.')
                if editor.is_profile_rendering(p['id']):
                    raise ValueError('Aguarde a renderização antes de alterar este perfil.')
                p.pop('background',None)
                p.pop('count',None);p.pop('completed',None)
                with editor.db() as db: db.execute('UPDATE profiles SET data=? WHERE id=?',(json.dumps(p),p['id']))
            elif action == 'identity-preview':
                saved = editor.profile(data.get('id')) if data.get('id') else None
                draft = dict(
                    identity_mode='raw_clippers' if data.get('identity_mode')=='raw_clippers' else 'template',
                    reel_style=data.get('reel_style') if data.get('reel_style') in ('standard','viral','viral_header','original') else 'standard',
                    name=str(data.get('name','')).strip()[:60] or 'Seu perfil',
                    handle='@' + str(data.get('handle','')).strip().lstrip('@')[:60] if str(data.get('handle','')).strip() else '@seuperfil',
                    theme=data.get('theme','white') if data.get('theme') in ('white','black') else 'white',
                    phrase_enabled=bool(data.get('phrase_enabled',True)),
                    verified=bool(data.get('verified',False)),
                    watermark=bool(data.get('watermark',True)),
                    identity_logo_scale=visual_number(data.get('identity_logo_scale',100),100,70,130),
                    identity_name_scale=visual_number(data.get('identity_name_scale',100),100,60,160),
                    identity_handle_scale=visual_number(data.get('identity_handle_scale',100),100,60,160),
                    identity_verified_scale=visual_number(data.get('identity_verified_scale',100),100,60,160),
                    background_style=data.get('background_style') if data.get('background_style') in ('solid','gradient','photo','photo_gradient') else 'solid',
                    background_start=data.get('background_start','#d8b2bd'),
                    background_end=data.get('background_end','#f5e8e9'),
                    background_opacity=visual_number(data.get('background_opacity',28),28,0,70),
                    background_blur=visual_number(data.get('background_blur',18),18,0,40),
                    background_shade=visual_number(data.get('background_shade',38),38,0,80),
                    video_tint_strength=visual_number(data.get('video_tint_strength',6),6,0,15),
                )
                draft.update(footer_subtitle_config(data))
                draft['viral_header_settings']=viral_header_config(data,saved or {})
                if saved and isinstance(saved.get('template_clone'),dict):
                    draft['template_clone']=saved['template_clone']
                    draft['_clone_asset_path']=str(editor.root/'template_cloner'/('prepared_'+saved['template_clone'].get('asset','')+'.png'))
                headlines=data.get('headlines',[])
                headline=next((str(x).strip() for x in headlines if isinstance(x,str) and str(x).strip()),'')
                avatar_path = editor.root/saved['avatar'] if saved and saved.get('avatar') else None
                template_path = editor.root/saved['template'] if saved and saved.get('template') else None
                background_path = editor.root/saved['background'] if saved and saved.get('background') else None
                if draft['identity_mode']=='raw_clippers' or draft['reel_style']=='original':
                    image=Image.new('RGB',(1080,1920),'#141b25')
                    label='SEM IDENTIDADE - VIDEO CRU' if draft['identity_mode']=='raw_clippers' else 'VIDEO ORIGINAL - SEM SOBREPOSICOES'
                    ImageDraw.Draw(image).text((80,900),label,fill='#ffffff',font=font(36,True))
                else:
                    image=overlay(draft, headline, avatar_path, template_path, background_path).convert('RGB')
                image=image.resize((270,480), Image.Resampling.LANCZOS)
                output=BytesIO()
                image.save(output, format='JPEG', quality=88, optimize=True)
                return Response(output.getvalue(), mimetype='image/jpeg', headers={'Cache-Control':'no-store'})
            elif action in ('preview','export'):
                p = editor.profile(data.get('profile'))
                if not p: raise ValueError('Salve e escolha um perfil.')
                p.pop('caption_overlay', None)
                items = data.get('items',[])
                if not isinstance(items,list) or not 1 <= len(items) <= 200: raise ValueError('Selecione vídeos para editar.')
                for item in items:
                    if not isinstance(item,dict) or item.get('id') not in editor.sources: raise ValueError('Vídeo não encontrado.')
                    item['crop'] = crop_settings(item.get('crop'))
                    if not isinstance(item.get('headline',''),str) or len(item.get('headline',''))>280: raise ValueError('Headline inválida.')
                if len({i['id'] for i in items}) != len(items): raise ValueError('Há vídeos repetidos na seleção.')
                if action == 'preview':
                    p = preview_profile(p, data.get('profile_draft'))
                    item=items[0]; headline=editor.headline(p,item['id'])[0]
                    # Predict earlier new successes in this selection, without advancing the stored counter.
                    offset = max(0,min(199,int(data.get('offset',0))))
                    headline=editor.headline(p,item['id'],offset)[0]
                    with tempfile.TemporaryDirectory(prefix='wallace-preview-') as tmp:
                        target=Path(tmp)/'preview.jpg'
                        editor.render(p,editor.sources[item['id']],item['crop'],item.get('headline','').strip() or headline,target,threading.Event(),True)
                        return Response(target.read_bytes(),mimetype='image/jpeg')
                folder=destination(data.get('base') or studio.settings['pasta'],data.get('name') or p['handle']+'_editados')
                if data.get('to_mlabs'):
                    raise ValueError('Exporte os vídeos e use Publicação mLabs para escolher os 5 horários.')
                if p.get('identity_mode')=='raw_clippers':
                    folder=folder/'Clipadores_RAW'
                targets={}
                for item in items:
                    source=editor.sources.get(item['id'],{})
                    target=source.get('review_target')
                    if isinstance(target,dict):targets[item['id']]=dict(target)
                review_edit_context=(dict(targets=targets,applied=False) if targets else None)
                editor.start_export(p,items,folder,review_edit_context=review_edit_context)
            elif action == 'open-folder':
                path=next((j['path'] for j in reversed(editor.jobs) if j.get('path')),None)
                if not path: raise ValueError('Ainda não há exportações concluídas.')
                os.startfile(str(Path(path).parent))
            else: return jsonify(error='Ação não encontrada.'),404
        return jsonify(ok=True)
