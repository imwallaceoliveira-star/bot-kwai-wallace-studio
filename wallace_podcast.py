"""Isolated YouTube/Podcast Lab. It never participates in Prepare Lote."""
from __future__ import annotations
from contextlib import suppress
import html
import json
import math
from pathlib import Path
import re
import subprocess
import threading
import time
import uuid

import cv2
from flask import jsonify, request, send_file
from yt_dlp import YoutubeDL
from yt_dlp.utils import download_range_func

from wallace_core import Cancelled
from wallace_editor import FLAGS, executable, probe, render_encoder, render_ffmpeg

VIDEO_EXTS={'.mp4','.mkv','.webm','.mov','.m4v'}

def _video_encoder_args(quality=22):
    if render_encoder()=='h264_nvenc':
        return ['-c:v','h264_nvenc','-preset','p2','-tune','hq','-rc','vbr','-cq',str(quality),'-b:v','0']
    return ['-c:v','libx264','-preset','ultrafast','-crf',str(quality)]

def _seconds(value):
    if isinstance(value,str) and ':' in value:
        try:
            parts=[float(x) for x in value.strip().split(':')]
            if not 1<=len(parts)<=3 or any(not math.isfinite(x) or x<0 for x in parts):
                return 0.0
            n=0.0
            for part in parts:
                n=n*60+part
        except (TypeError,ValueError):
            return 0.0
    else:
        try:
            n=float(value)
        except (TypeError,ValueError):
            return 0.0
    return n if math.isfinite(n) and n>=0 else 0.0

def _safe_title(value):
    text=re.sub(r'\s+',' ',str(value or '')).strip()
    return text[:180] or 'Vídeo do YouTube'

def _youtube_url(entry):
    url=str(entry.get('webpage_url') or entry.get('url') or '')
    vid=str(entry.get('id') or '')
    if url.startswith('http'):
        return url
    return 'https://www.youtube.com/watch?v='+vid if vid else ''
def _normalize_entry(entry):
    if not isinstance(entry,dict):
        return None
    vid=str(entry.get('id') or '').strip()
    url=_youtube_url(entry)
    if not vid or not url:
        return None
    return dict(
        id=vid,
        title=_safe_title(entry.get('title')),
        uploader=str(entry.get('uploader') or entry.get('channel') or '').strip()[:120],
        url=url,
        duration=_seconds(entry.get('duration')) or None,
        views=entry.get('view_count') if isinstance(entry.get('view_count'),int) else None,
        thumbnail=str(entry.get('thumbnail') or '').strip(),
    )

def _pick_subtitle(folder,vid):
    priority=('pt-BR','pt','en')
    for extension in ('.srt','.vtt'):
        candidates=list(folder.glob(vid+'.*'+extension))
        for lang in priority:
            for path in candidates:
                if ('.'+lang+'.') in path.name:
                    return str(path)
        if candidates:
            return str(candidates[0])
    return ''

def _parse_srt_time(value):
    m=re.fullmatch(r'(?:(\d+):)?(\d+):(\d{2})[,.](\d{1,3})',value.strip())
    if not m:
        return None
    h,mn,s,ms=m.groups()
    return int(h or 0)*3600+int(mn)*60+int(s)+int(ms.ljust(3,'0'))/1000

def _format_srt_time(value):
    value=max(0.0,value)
    ms=int(round((value-int(value))*1000))
    total=int(value)
    s=total%60; total//=60
    mn=total%60; h=total//60
    if ms==1000:
        ms=0;s+=1
    return f'{h:02d}:{mn:02d}:{s:02d},{ms:03d}'
def _shift_srt(source,start,duration,target):
    raw=Path(source).read_text(encoding='utf-8',errors='replace')
    blocks=re.split(r'\r?\n\s*\r?\n',raw.strip())
    out=[];index=1;end_limit=start+duration
    for block in blocks:
        lines=[x for x in block.splitlines() if x.strip()]
        time_index=next((i for i,x in enumerate(lines) if ' --> ' in x),-1)
        if time_index<0:
            continue
        left,right=lines[time_index].split(' --> ',1)
        a=_parse_srt_time(left);b=_parse_srt_time(right.split()[0])
        if a is None or b is None or b<=start or a>=end_limit:
            continue
        text='\n'.join(lines[time_index+1:])
        text=html.unescape(re.sub(r'<[^>]+>','',text)).strip()
        if not text:
            continue
        out.append(str(index))
        out.append(_format_srt_time(max(a,start)-start)+' --> '+_format_srt_time(min(b,end_limit)-start))
        out.append(text)
        out.append('')
        index+=1
    if index==1:
        return ''
    Path(target).write_text('\n'.join(out),encoding='utf-8')
    return str(target)

def _escape_subtitle_path(path):
    value=str(Path(path).resolve()).replace('\\','/')
    value=value.replace(':','\\:')
    return value.replace("'","\\'")

def _normalized_roi(value,label):
    if value in (None,''):
        return None
    if not isinstance(value,dict):
        raise ValueError(f'Região de {label} inválida.')
    try:
        roi={key:float(value.get(key,0)) for key in ('x','y','w','h')}
    except (TypeError,ValueError):
        raise ValueError(f'Região de {label} inválida.')
    if any(not math.isfinite(n) for n in roi.values()) or roi['w']<=0 or roi['h']<=0:
        raise ValueError(f'Região de {label} inválida.')
    roi['x']=max(0.0,min(1.0,roi['x']));roi['y']=max(0.0,min(1.0,roi['y']))
    roi['w']=min(roi['w'],1.0-roi['x']);roi['h']=min(roi['h'],1.0-roi['y'])
    if roi['w']<.02 or roi['h']<.02:
        raise ValueError(f'A região de {label} ficou pequena demais.')
    return roi

class PodcastLab:
    def __init__(self,root):
        self.root=Path(root)/'studio_podcast'
        self.downloads_dir=self.root/'downloads'
        self.outputs_dir=self.root/'outputs'
        self.root.mkdir(exist_ok=True)
        self.downloads_dir.mkdir(exist_ok=True)
        self.outputs_dir.mkdir(exist_ok=True)
        self.manifest_path=self.root/'library.json'
        self.lock=threading.RLock()
        self.results=[]
        self.library={}
        self.busy=False
        self.operation=''
        self.error=''
        self.progress=0.0
        self.suggested_ranges=[]
        self.suggestions_id=''
        self.cancel=threading.Event()
        self._load()

    def _load(self):
        try:
            data=json.loads(self.manifest_path.read_text(encoding='utf-8'))
            if isinstance(data,dict):
                self.library=data
        except Exception:
            self.library={}

    def _save(self):
        temp=self.manifest_path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.library,ensure_ascii=False,indent=2),encoding='utf-8')
        temp.replace(self.manifest_path)

    def state(self):
        with self.lock:
            library=[]
            for item in self.library.values():
                path=Path(item.get('path',''))
                if path.is_file():
                    clean=dict(item)
                    clean.pop('path',None);clean.pop('subtitle',None)
                    clean['has_subtitles']=bool(item.get('subtitle') and Path(item['subtitle']).is_file())
                    library.append(clean)
            return dict(
                results=list(self.results),
                library=sorted(library,key=lambda x:x.get('created',0),reverse=True),
                busy=self.busy,operation=self.operation,error=self.error,progress=self.progress,
                suggested_ranges=list(self.suggested_ranges),suggestions_id=self.suggestions_id,
                features=dict(webcam_composition=True,context_cuts=True),
            )

    def search(self,query,limit=15):
        query=str(query or '').strip()
        if not query:
            raise ValueError('Digite um link, canal, playlist ou termo do YouTube.')
        limit=max(1,min(int(limit or 15),25))
        is_url=query.startswith(('http://','https://'))
        target=query if is_url else f'ytsearch{limit}:{query}'
        options=dict(
            quiet=True,no_warnings=True,skip_download=True,
            extract_flat='in_playlist',playlistend=limit,ignoreerrors=True,
            socket_timeout=20,
        )
        with YoutubeDL(options) as ydl:
            info=ydl.extract_info(target,download=False)
        entries=[]
        if isinstance(info,dict) and isinstance(info.get('entries'),list):
            entries=info['entries']
        elif isinstance(info,dict):
            entries=[info]
        normalized=[]
        seen=set()
        for entry in entries:
            item=_normalize_entry(entry)
            if item and item['id'] not in seen:
                seen.add(item['id']);normalized.append(item)
            if len(normalized)>=limit:
                break
        if not normalized:
            raise ValueError('O YouTube não retornou vídeos para esta consulta.')
        with self.lock:
            self.results=normalized
            self.error=''
        return normalized

    def _find_result(self,vid):
        for item in self.results:
            if item['id']==vid:
                return item
        stored=self.library.get(vid)
        if stored:
            return stored
        return None

    def _start(self,operation,worker):
        with self.lock:
            if self.busy:
                raise ValueError('O Podcast Lab já está processando outra tarefa.')
            self.busy=True;self.operation=operation;self.error='';self.progress=0.0
            self.cancel=threading.Event()
        def run_worker():
            try:
                worker()
            except Cancelled:
                with self.lock:self.error='Operação cancelada.'
            except Exception as exc:
                with self.lock:self.error=str(exc)[:350]
            finally:
                with self.lock:
                    self.busy=False;self.operation='';self.progress=0.0
        threading.Thread(target=run_worker,daemon=True,name='wallace-podcast').start()

    def start_download(self,ids,clip_start=None,clip_end=None):
        ids=[str(x) for x in ids if str(x)]
        if not 1<=len(ids)<=20:
            raise ValueError('Selecione de 1 a 20 vídeos.')
        start=_seconds(clip_start)
        end=_seconds(clip_end)
        clip=None
        if clip_start not in (None,'') or clip_end not in (None,''):
            if end<=start:
                raise ValueError('O fim do trecho precisa ser maior que o início.')
            if end-start<2:
                raise ValueError('Escolha um trecho com pelo menos 2 segundos.')
            if end-start>600:
                raise ValueError('O trecho pode ter no máximo 10 minutos.')
            clip=(start,end)
        items=[]
        for vid in ids:
            item=self._find_result(vid)
            if not item:
                raise ValueError('Um vídeo selecionado não foi encontrado.')
            known=_seconds(item.get('duration'))
            if clip and known and clip[0]>=known:
                raise ValueError('O início do trecho está depois do fim de um vídeo selecionado.')
            items.append(dict(item))
        label='Baixando apenas o trecho do YouTube' if clip else 'Baixando do YouTube'
        self._start(label,lambda:self._download_many(items,clip))

    def _download_many(self,items,clip=None):
        total=len(items)
        for index,item in enumerate(items):
            if self.cancel.is_set():raise Cancelled()
            self._download_one(item,index,total,clip)
            with self.lock:self.progress=(index+1)/total

    def _download_one(self,item,index,total,clip=None):
        vid=item['id']
        if clip:
            start,end=clip
            known=_seconds(item.get('duration'))
            if known:
                end=min(end,known)
            if end-start<2:
                raise ValueError('O trecho escolhido ficou fora da duração deste vídeo.')
            key=f"{vid}__{int(round(start*1000))}_{int(round(end*1000))}"
        else:
            start=end=0.0
            key=vid
        existing=self.library.get(key,{})
        existing_path=Path(existing.get('path',''))
        if existing_path.is_file():
            return
        def hook(data):
            if self.cancel.is_set():
                raise Cancelled()
            if data.get('status')=='downloading':
                done=float(data.get('downloaded_bytes') or 0)
                size=float(data.get('total_bytes') or data.get('total_bytes_estimate') or 0)
                fraction=(done/size) if size else 0.0
                with self.lock:self.progress=(index+min(.95,max(0.0,fraction)))/total
        options=dict(
            quiet=True,no_warnings=True,noplaylist=True,
            outtmpl=str(self.downloads_dir/(key+'.%(ext)s')),
            format='bv*[height<=1080]+ba/b[height<=1080]/best',
            merge_output_format='mp4',socket_timeout=25,retries=2,concurrent_fragment_downloads=2,
            progress_hooks=[hook],
        )
        if clip:
            options['download_ranges']=download_range_func([],[(start,end)])
        with YoutubeDL(options) as ydl:
            info=ydl.extract_info(item['url'],download=True)
        files=[p for p in self.downloads_dir.glob(key+'.*') if p.suffix.lower() in VIDEO_EXTS]
        if not files:
            raise ValueError('O download terminou sem gerar um arquivo de vídeo.')
        path=max(files,key=lambda p:p.stat().st_mtime)
        local_duration=probe(path)['duration']
        # Subtitles are optional. Fetch them after the video so a YouTube
        # captions 429 cannot abort the selected clip download.
        subtitle_options=dict(
            quiet=True,no_warnings=True,noplaylist=True,skip_download=True,
            outtmpl=str(self.downloads_dir/(key+'.%(ext)s')),
            socket_timeout=8,retries=0,
            writesubtitles=True,writeautomaticsub=True,
            subtitleslangs=['pt-BR','pt','en'],subtitlesformat='vtt',
            postprocessors=[{'key':'FFmpegSubtitlesConvertor','format':'srt'}],
        )
        try:
            with YoutubeDL(subtitle_options) as ydl:
                ydl.extract_info(item['url'],download=True)
        except Exception:
            pass
        details=_normalize_entry(info) or item
        details.update(
            id=key,youtube_id=vid,path=str(path),subtitle=_pick_subtitle(self.downloads_dir,key),
            duration=local_duration,source_start=start if clip else 0.0,
            source_end=end if clip else local_duration,partial=bool(clip),
            created=time.time(),outputs=existing.get('outputs',[]),
        )
        with self.lock:
            self.library[key]=details
            self._save()

    def media_path(self,vid):
        item=self.library.get(vid)
        if not item:return None
        path=Path(item.get('path',''))
        return path if path.is_file() else None

    def output_path(self,vid,oid):
        item=self.library.get(vid) or {}
        for output in item.get('outputs',[]):
            if output.get('id')==oid:
                path=Path(output.get('path',''))
                return path if path.is_file() else None
        return None
    def start_smart_crop(self,vid,start,duration,captions=True,style='natural',composition='crop',
                         content_roi=None,webcam_roi=None,overlay_position='top-right'):
        item=self.library.get(str(vid))
        if not item or not Path(item.get('path','')).is_file():
            raise ValueError('Baixe o vídeo primeiro.')
        start=max(0.0,_seconds(start))
        total=probe(item['path'])['duration']
        duration=_seconds(duration) or min(60.0,total-start)
        duration=min(duration,600.0,total-start)
        if duration<2:
            raise ValueError('Escolha um trecho com pelo menos 2 segundos.')
        style=style if style in ('natural','close','open') else 'natural'
        composition=composition if composition in ('crop','webcam') else 'crop'
        content_roi=_normalized_roi(content_roi,'conteúdo')
        webcam_roi=_normalized_roi(webcam_roi,'webcam')
        if composition=='webcam' and not webcam_roi:
            raise ValueError('Marque a área da webcam ou use a detecção automática antes de renderizar.')
        overlay_position=overlay_position if overlay_position in ('top-left','top-right','bottom-left','bottom-right') else 'top-right'
        self._start('Preparando corte e composição',lambda:self._smart_crop(
            item,start,duration,bool(captions),style,composition=composition,content_roi=content_roi,
            webcam_roi=webcam_roi,overlay_position=overlay_position))

    def detect_webcam(self,vid,start=0,duration=30):
        item=self.library.get(str(vid))
        if not item or not Path(item.get('path','')).is_file():
            raise ValueError('Baixe o vídeo primeiro.')
        path=Path(item['path']);info=probe(path)
        start=max(0.0,_seconds(start));duration=min(600.0,max(2.0,_seconds(duration) or 30.0))
        total=float(info.get('duration') or duration)
        duration=min(duration,max(2.0,total-start))
        cap=cv2.VideoCapture(str(path))
        if not cap.isOpened():
            raise ValueError('Não foi possível analisar a imagem do vídeo.')
        width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0);height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        cascade=cv2.CascadeClassifier(cv2.data.haarcascades+'haarcascade_frontalface_default.xml')
        if width<100 or height<100 or cascade.empty():
            cap.release();raise ValueError('Não foi possível detectar a câmera neste vídeo. Marque o retângulo manualmente.')
        found=[]
        for rel in (0.0,duration*.2,duration*.4,duration*.6,duration*.8):
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+rel)*1000);ok,frame=cap.read()
            if not ok:continue
            sw=min(width,800);scale=sw/width
            small=cv2.resize(frame,(sw,max(1,int(height*scale))),interpolation=cv2.INTER_AREA)
            gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
            faces=cascade.detectMultiScale(gray,scaleFactor=1.12,minNeighbors=5,minSize=(24,24))
            for x,y,w,h in faces:
                # Webcam tiles are usually near a screen edge. Ignore faces in the
                # central program image and very large faces to avoid mistaking them
                # for the inset camera.
                nx=(x+w/2)/sw;ny=(y+h/2)/max(1,int(height*scale));nw=w/sw
                near_edge=nx<.36 or nx>.64 or ny<.32 or ny>.72
                if near_edge and nw<.22:
                    found.append((nx,ny,nw,h/max(1,int(height*scale))))
        cap.release()
        if not found:
            return dict(detected=False,error='Não achei uma webcam com confiança. Marque o retângulo na prévia.')
        # Keep detections near the most repeated face location; an inset often stays
        # fixed while the video inside the browser changes.
        anchor=max(found,key=lambda f:sum(1 for g in found if abs(f[0]-g[0])<.12 and abs(f[1]-g[1])<.16))
        cluster=[f for f in found if abs(f[0]-anchor[0])<.12 and abs(f[1]-anchor[1])<.16]
        nx=sum(f[0] for f in cluster)/len(cluster);ny=sum(f[1] for f in cluster)/len(cluster)
        fw=sum(f[2] for f in cluster)/len(cluster);fh=sum(f[3] for f in cluster)/len(cluster)
        rw=min(.38,max(.18,fw*4.0));rh=rw*width/height*.5625
        rh=max(rh,min(.36,max(.14,fh*2.9)))
        rw=min(.4,rh*height/width*16/9)
        rh=min(rh,rw*width/height*9/16)
        x=max(0.0,min(1-rw,nx-rw*.5));y=max(0.0,min(1-rh,ny-rh*.43))
        return dict(detected=True,roi=dict(x=x,y=y,w=rw,h=rh),confidence=round(min(.95,.52+.11*(len(cluster)-1)),2))

    def start_suggest_cuts(self,vid,max_seconds=60,min_seconds=20):
        item=self.library.get(str(vid))
        if not item or not Path(item.get('path','')).is_file():
            raise ValueError('Baixe o vídeo primeiro.')
        maximum=max(10.0,min(600.0,_seconds(max_seconds) or 60.0))
        minimum=max(2.0,min(maximum*.8,_seconds(min_seconds) or 20.0))
        def worker():
            path=Path(item['path']);total=float(item.get('duration') or probe(path)['duration'])
            pauses=[];scenes=[];sentences=[]
            subtitle=item.get('subtitle')
            if subtitle and Path(subtitle).is_file():
                caption_offset=float(item.get('source_start') or 0)
                raw=Path(subtitle).read_text(encoding='utf-8',errors='replace')
                for block in re.split(r'\r?\n\s*\r?\n',raw.strip()):
                    lines=[line.strip() for line in block.splitlines() if line.strip()]
                    time_line=next((line for line in lines if ' --> ' in line),None)
                    if not time_line:continue
                    left,right=time_line.split(' --> ',1);cue_end=_parse_srt_time(right.split()[0])
                    caption_text=html.unescape(re.sub(r'<[^>]+>',' ',' '.join(lines[lines.index(time_line)+1:]))).strip()
                    if cue_end is not None and re.search(r'[.!?…][\"”’»)\]]*$',caption_text):
                        point=cue_end-caption_offset
                        if minimum<=point<=total-2:sentences.append(point)
            ffmpeg=executable('ffmpeg')
            silence_cmd=[ffmpeg,'-hide_banner','-nostats','-i',str(path),'-vn','-af',
                         'silencedetect=noise=-32dB:d=0.32','-f','null','-']
            result=subprocess.run(silence_cmd,capture_output=True,creationflags=FLAGS,timeout=max(90,int(total*.7)))
            logs=(result.stderr or b'').decode('utf-8',errors='replace')
            for match in re.finditer(r'silence_(start|end):\s*([\d.]+)',logs):
                kind,value=match.group(1),float(match.group(2))
                if kind=='start':pending=value
                elif 'pending' in locals() and value-pending>=.32:
                    pauses.append((pending+value)/2);del pending
            if self.cancel.is_set():raise Cancelled()
            scene_cmd=[ffmpeg,'-hide_banner','-loglevel','info','-i',str(path),'-vf',
                       "select='gt(scene,0.22)',showinfo",'-an','-f','null','-']
            scene_result=subprocess.run(scene_cmd,capture_output=True,creationflags=FLAGS,timeout=max(90,int(total*.7)))
            for match in re.finditer(rb'pts_time:([\d.]+)',scene_result.stderr or b''):
                scenes.append(float(match.group(1)))
            candidates=[(t,'fala') for t in sentences if minimum<=t<=total-2]
            candidates.extend((t,'pausa') for t in pauses if minimum<=t<=total-2)
            candidates.extend((t,'cena') for t in scenes if minimum<=t<=total-2)
            candidates.sort(key=lambda x:x[0])
            boundaries=[];cursor=0.0;remaining=total
            while remaining>maximum+1 and remaining>=minimum*2 and len(boundaries)<19:
                low=cursor+minimum;high=min(cursor+maximum,total-minimum)
                options=[item for item in candidates if low<=item[0]<=high]
                target=cursor+maximum*.88
                if options:
                    preference={'fala':0,'pausa':1,'cena':2}
                    chosen=min(options,key=lambda item:(abs(item[0]-target),preference.get(item[1],3)))
                    point,kind=chosen
                else:
                    point=high;kind='limite de duração'
                boundaries.append((point,kind));cursor=point;remaining=total-cursor
            edges=[(0.0,'início')]+boundaries+[(total,'fim')]
            ranges=[]
            for i in range(len(edges)-1):
                a,reason=edges[i];b,ending=edges[i+1]
                if b-a<2:continue
                label=('Arquivo inteiro — não precisa dividir' if len(edges)==2 else
                       'Começa após uma frase' if reason=='fala' else 'Começa após pausa' if reason=='pausa' else 'Começa após mudança de cena' if reason=='cena'
                       else ('Termina no fim de uma frase' if ending=='fala' else 'Termina em uma pausa' if ending=='pausa' else 'Termina em uma mudança de cena' if ending=='cena'
                       else 'Duração máxima para manter o trecho curto'))
                ranges.append(dict(start=round(a,2),end=round(b,2),reason=label))
            with self.lock:
                self.suggested_ranges=ranges;self.suggestions_id=uuid.uuid4().hex
                if not pauses and not scenes and not sentences:
                    self.error='Não encontrei pausas, falas legendadas nem mudanças de cena. Sugestões divididas pelo limite de duração.'
        self._start('Analisando falas, pausas e mudanças de cena',worker)

    def _face_plan(self,path,start,duration,style):
        cap=cv2.VideoCapture(str(path))
        if not cap.isOpened():
            raise ValueError('Não foi possível abrir o vídeo para analisar os rostos.')
        width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        if width<100 or height<100:
            cap.release();raise ValueError('Dimensão de vídeo inválida.')
        cascade_dir=cv2.data.haarcascades
        frontal=cv2.CascadeClassifier(cascade_dir+'haarcascade_frontalface_default.xml')
        alternate=cv2.CascadeClassifier(cascade_dir+'haarcascade_frontalface_alt2.xml')
        profile=cv2.CascadeClassifier(cascade_dir+'haarcascade_profileface.xml')
        analysis_width=min(width,640)
        scale=analysis_width/width

        def detect(frame):
            small=cv2.resize(frame,(analysis_width,max(1,int(height*scale))),interpolation=cv2.INTER_AREA)
            gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
            candidates=[]
            for cascade in (frontal,alternate):
                if not cascade.empty():
                    candidates.extend(cascade.detectMultiScale(gray,scaleFactor=1.1,minNeighbors=5,minSize=(22,22)))
            if not profile.empty():
                candidates.extend(profile.detectMultiScale(gray,scaleFactor=1.1,minNeighbors=5,minSize=(22,22)))
                candidates.extend((analysis_width-x-w,y,w,h) for x,y,w,h in
                                  profile.detectMultiScale(cv2.flip(gray,1),scaleFactor=1.1,minNeighbors=5,minSize=(22,22)))
            boxes=[]
            for x,y,w,h in sorted(candidates,key=lambda r:r[2]*r[3],reverse=True):
                box=(x/scale,y/scale,w/scale,h/scale)
                duplicate=False
                for bx,by,bw,bh in boxes:
                    iw=max(0,min(x+ w,bx*scale+bw*scale)-max(x,bx*scale))
                    ih=max(0,min(y+ h,by*scale+bh*scale)-max(y,by*scale))
                    overlap=(iw*ih)/max(1,min(w*h,(bw*scale)*(bh*scale)))
                    if overlap>.34:
                        duplicate=True;break
                if not duplicate:
                    boxes.append(box)
            return boxes

        def read_sample(t):
            if self.cancel.is_set():
                cap.release();raise Cancelled()
            cap.set(cv2.CAP_PROP_POS_MSEC,(start+t)*1000)
            ok,frame=cap.read()
            return detect(frame) if ok else []

        # Sample a few points across the clip. One frame with several guests is enough
        # to keep the full group visible instead of guessing which guest is speaking.
        scene_samples=[]
        scene_times=sorted(set(round(t,3) for t in (0.0,duration*.25,duration*.5,duration*.75,duration)))
        for t in scene_times:
            scene_samples.append((round(t,3),read_sample(t)))
            if len(scene_samples[-1][1])>=2:
                break
        multi_count=sum(len(boxes)>=2 for _,boxes in scene_samples)
        detected_count=sum(bool(boxes) for _,boxes in scene_samples)
        group_scene=multi_count>=1 or detected_count/max(1,len(scene_samples))<.3
        if group_scene:
            cap.release()
            center=dict(x=width/2,y=height/2,side=min(width,height),mode='group')
            return [dict(t=0.0,**center),dict(t=round(duration,3),**center)]

        interval=2.0
        plan=[]
        smooth_x=width/2;smooth_y=height/2;smooth_side=min(width,height)*.96
        previous_x=None
        t=0.0
        while t<=duration+.001:
            boxes=read_sample(t)
            target_x=width/2;target_y=height/2;target_side=min(width,height)*.96
            if boxes:
                if previous_x is None:
                    x,y,w,h=max(boxes,key=lambda box:box[2]*box[3])
                else:
                    x,y,w,h=min(boxes,key=lambda box:abs(box[0]+box[2]/2-previous_x))
                target_x=x+w/2;target_y=y+h*1.65
                target_side=min(width,height)*{'close':.68,'natural':.78,'open':.88}[style]
                previous_x=target_x
            target_side=max(min(width,height)*.58,min(min(width,height)*.99,target_side))
            half=target_side/2
            target_x=max(half,min(width-half,target_x));target_y=max(half,min(height-half,target_y))
            smooth_x=smooth_x*.6+target_x*.4;smooth_y=smooth_y*.65+target_y*.35
            smooth_side=smooth_side*.65+target_side*.35
            plan.append(dict(t=round(t,3),x=smooth_x,y=smooth_y,side=smooth_side,mode='speaker' if boxes else 'open'))
            t+=interval
        cap.release()
        if not plan:
            raise ValueError('Não foi possível analisar este trecho.')
        return plan

    @staticmethod
    def _interpolate(plan,t):
        if t<=plan[0]['t']:
            return plan[0]
        if t>=plan[-1]['t']:
            return plan[-1]
        interval=max(.001,plan[1]['t']-plan[0]['t'])
        index=min(len(plan)-2,max(0,int((t-plan[0]['t'])/interval)))
        a=plan[index];b=plan[index+1]
        span=max(.001,b['t']-a['t'])
        f=max(0.0,min(1.0,(t-a['t'])/span))
        return dict(
            x=a['x']+(b['x']-a['x'])*f,
            y=a['y']+(b['y']-a['y'])*f,
            side=a['side']+(b['side']-a['side'])*f,
        )

    def _render_focus(self,path,start,duration,plan,target,subtitle='',progress_start=0.0,progress_span=1.0):
        group_scene=bool(plan and all(point.get('mode')=='group' for point in plan))
        if group_scene:
            info=probe(path)
            width,height=info['width'],info['height']
            side=min(width,height)
            x0=(width-side)//2;y0=(height-side)//2
            style="FontName=Arial,FontSize=22,Bold=1,Outline=2,Shadow=0,MarginV=48,Alignment=2"
            filters=(f'[0:v]crop={side}:{side}:{x0}:{y0},scale=270:270,gblur=sigma=20,'
                     f'scale=1080:1080,eq=brightness=0.04:contrast=0.88[bg];'
                     f'[0:v]scale=1080:1080:force_original_aspect_ratio=decrease[fg];'
                     f'[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1')
            if subtitle and Path(subtitle).is_file():
                filters+=f",subtitles='{_escape_subtitle_path(subtitle)}':force_style='{style}'"
            filters+=',format=yuv420p[v]'
            cmd=[render_ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-y',
                 '-ss',str(start),'-i',str(path),'-t',str(duration),
                 '-filter_complex',filters,'-map','[v]','-map','0:a:0?',
                 *_video_encoder_args(21),'-r','30','-c:a','aac','-b:a','160k',
                 '-shortest','-movflags','+faststart',str(target)]
            result=subprocess.run(cmd,capture_output=True,creationflags=FLAGS,timeout=max(120,int(duration*4)))
            if result.returncode:
                raise ValueError('Falha ao renderizar o enquadramento do grupo. '+result.stderr.decode('utf-8',errors='replace')[-500:])
            with self.lock:self.progress=progress_start+progress_span
            return 30.0
        cap=cv2.VideoCapture(str(path))
        fps=float(cap.get(cv2.CAP_PROP_FPS) or 30)
        width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        cap.set(cv2.CAP_PROP_POS_MSEC,start*1000)
        cmd=[render_ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-y',
             '-f','rawvideo','-pix_fmt','bgr24','-s','1080x1080','-r',str(fps),'-i','pipe:0',
             '-ss',str(start),'-t',str(duration),'-i',str(path),
             '-map','0:v:0','-map','1:a:0?']
        if subtitle and Path(subtitle).is_file():
            style="FontName=Arial,FontSize=22,Bold=1,Outline=2,Shadow=0,MarginV=48,Alignment=2"
            cmd += ['-vf',f"subtitles='{_escape_subtitle_path(subtitle)}':force_style='{style}'"]
        cmd += [*_video_encoder_args(23),'-c:a','aac','-b:a','160k',
                '-shortest','-movflags','+faststart',str(target)]
        process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,creationflags=FLAGS)
        frames=max(1,int(math.ceil(duration*fps)));written=0
        try:
            for i in range(frames):
                if self.cancel.is_set():raise Cancelled()
                ok,frame=cap.read()
                if not ok:break
                rel=i/fps;focus=self._interpolate(plan,rel)
                side=max(2,min(min(width,height),int(round(focus['side']))))
                half=side//2
                cx=int(round(focus['x']));cy=int(round(focus['y']))
                x1=max(0,min(width-side,cx-half));y1=max(0,min(height-side,cy-half))
                crop=frame[y1:y1+side,x1:x1+side]
                if crop.size==0:continue
                out=cv2.resize(crop,(1080,1080),interpolation=cv2.INTER_AREA if side>1080 else cv2.INTER_CUBIC)
                process.stdin.write(out.tobytes())
                written+=1
                if i%10==0:
                    with self.lock:self.progress=progress_start+progress_span*min(.92,i/frames*.92)
            if process.stdin:
                process.stdin.close()
            rc=process.wait(timeout=max(120,int(duration*4)))
            if rc or written<max(1,int(frames*.85)):
                err=(process.stderr.read() if process.stderr else b'').decode('utf-8',errors='replace')[-500:]
                raise ValueError('Falha ao renderizar o enquadramento inteligente. '+err)
        finally:
            cap.release()
            with suppress(Exception):
                if process.poll() is None:process.kill()
        return fps
    def _render_webcam(self,path,start,duration,content_roi,webcam_roi,position,target,subtitle='',progress_start=0.0,progress_span=1.0):
        info=probe(path);width,height=int(info['width']),int(info['height'])
        content=content_roi or dict(x=0.0,y=0.0,w=1.0,h=1.0)
        camera=webcam_roi
        def pixels(roi):
            x=max(0,min(width-2,int(round(roi['x']*width))))
            y=max(0,min(height-2,int(round(roi['y']*height))))
            w=max(2,min(width-x,int(round(roi['w']*width))))
            h=max(2,min(height-y,int(round(roi['h']*height))))
            return w-(w%2),h-(h%2),x-(x%2),y-(y%2)
        cw,ch,cx,cy=pixels(content);ww,wh,wx,wy=pixels(camera)
        fit=min(1080/cw,1920/ch);fgw=int(round(cw*fit));fgh=int(round(ch*fit))
        # Keep the program frame immediately below the template headline when
        # this portrait cut is placed inside the profile template.
        fgx=(1080-fgw)//2;fgy=min(40,max(0,1920-fgh))
        cam_w=min(324,max(180,int(round(fgw*.32))))
        cam_h=max(2,int(round(cam_w*wh/ww))//2*2)
        # A portrait canvas keeps the entire selected program image legible. A
        # softly blurred copy fills the sides, and the reaction camera stays visible.
        filters=(f'[0:v]split=3[bgsrc][fgsrc][camsrc];'
                 f'[bgsrc]crop={cw}:{ch}:{cx}:{cy},scale=1080:1920:force_original_aspect_ratio=increase,'
                 f'crop=1080:1920,boxblur=18:2,eq=brightness=-0.08:saturation=0.82[bg];'
                 f'[fgsrc]crop={cw}:{ch}:{cx}:{cy},scale=1080:1920:force_original_aspect_ratio=decrease[fg];'
                 f'[bg][fg]overlay=(W-w)/2:{fgy}[base];'
                 f'[camsrc]crop={ww}:{wh}:{wx}:{wy},scale={cam_w}:{cam_h},drawbox=x=0:y=0:w=iw:h=ih:color=white:t=6[cam];')
        overlays={
            'top-left':f'x={fgx+28}:y={fgy+28}','top-right':f'x={fgx+fgw-cam_w-28}:y={fgy+28}',
            'bottom-left':f'x={fgx+28}:y={fgy+fgh-cam_h-28}',
            'bottom-right':f'x={fgx+fgw-cam_w-28}:y={fgy+fgh-cam_h-28}',
        }
        filters+=f"[base][cam]overlay={overlays.get(position,overlays['top-right'])}:shortest=1,setsar=1[v0]"
        if subtitle and Path(subtitle).is_file():
            style="FontName=Arial,FontSize=38,Bold=1,Outline=3,Shadow=1,MarginV=112,Alignment=2"
            filters+=f";[v0]subtitles='{_escape_subtitle_path(subtitle)}':force_style='{style}'[v]"
            video_map='[v]'
        else:
            video_map='[v0]'
        cmd=[render_ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-y',
             '-ss',str(start),'-i',str(path),'-t',str(duration),'-filter_complex',filters,
             '-map',video_map,'-map','0:a:0?',*_video_encoder_args(22),
             '-r','30','-c:a','aac','-b:a','160k','-shortest','-movflags','+faststart',str(target)]
        process=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,creationflags=FLAGS)
        try:
            while process.poll() is None:
                if self.cancel.wait(.35):
                    with suppress(Exception):process.kill()
                    raise Cancelled()
                with self.lock:self.progress=progress_start+progress_span*.15
            stderr=(process.stderr.read() if process.stderr else b'').decode('utf-8',errors='replace')
            if process.returncode:
                raise ValueError('Falha ao montar a webcam sobre o conteúdo. '+stderr[-500:])
        finally:
            with suppress(Exception):
                if process.poll() is None:process.kill()
                if process.stderr:process.stderr.close()
        with self.lock:self.progress=progress_start+progress_span
        return dict(width=1080,height=1920)

    def _burn_captions(self,input_path,subtitle,start,duration,target):
        shifted=target.with_suffix('.shifted.srt')
        usable=_shift_srt(subtitle,start,duration,shifted)
        if not usable:
            return False
        escaped=_escape_subtitle_path(usable)
        style="FontName=Arial,FontSize=22,Bold=1,Outline=2,Shadow=0,MarginV=48,Alignment=2"
        vf=f"subtitles='{escaped}':force_style='{style}'"
        cmd=[render_ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-y',
             '-i',str(input_path),'-vf',vf,*_video_encoder_args(21),
             '-c:a','copy','-movflags','+faststart',str(target)]
        result=subprocess.run(cmd,capture_output=True,creationflags=FLAGS,timeout=max(180,int(duration*8)))
        shifted.unlink(missing_ok=True)
        if result.returncode:
            return False
        return True

    def _smart_crop(self,item,start,duration,captions,style,progress_start=0.0,progress_span=1.0,
                    composition='crop',content_roi=None,webcam_roi=None,overlay_position='top-right'):
        source=Path(item['path'])
        plan=self._face_plan(source,start,duration,style) if composition!='webcam' else []
        oid=uuid.uuid4().hex[:12]
        final=self.outputs_dir/(oid+'.mp4')
        temp=final.with_suffix('.part.mp4')
        shifted=final.with_suffix('.shifted.srt')
        try:
            usable_subtitle=''
            if captions and item.get('subtitle') and Path(item['subtitle']).is_file():
                caption_start=float(item.get('source_start') or 0)+start
                usable_subtitle=_shift_srt(item['subtitle'],caption_start,duration,shifted)
            if composition=='webcam':
                dimensions=self._render_webcam(source,start,duration,content_roi,webcam_roi,overlay_position,
                                               temp,usable_subtitle,progress_start,progress_span)
            else:
                self._render_focus(source,start,duration,plan,temp,usable_subtitle,progress_start,progress_span)
                dimensions=dict(width=1080,height=1080)
            temp.replace(final)
            caption_note='Legenda do YouTube aplicada' if usable_subtitle else ('Este vídeo não trouxe legenda neste trecho' if captions else 'Sem legenda')
            output=dict(
                id=oid,name=f"{'Tela + webcam' if composition=='webcam' else 'Smart Crop'} · {item.get('title','Vídeo')}",
                path=str(final),created=time.time(),start=round(start,3),
                duration=round(duration,3),captions=caption_note,style=style,
                composition=composition,width=dimensions['width'],height=dimensions['height'],
            )
            with self.lock:
                stored=self.library.get(item['id'])
                if not stored:return None
                stored.setdefault('outputs',[]).insert(0,output)
                stored['outputs']=stored['outputs'][:20]
                self._save();self.progress=min(1.0,progress_start+progress_span)
            return output
        finally:
            temp.unlink(missing_ok=True)
            shifted.unlink(missing_ok=True)

    def start_smart_crop_batch(self,vid,ranges,captions=True,style='natural',editor=None,profile=None,export_base='',
                               composition='crop',content_roi=None,webcam_roi=None,overlay_position='top-right'):
        item=self.library.get(str(vid))
        if not item or not Path(item.get('path','')).is_file():
            raise ValueError('Baixe o vídeo primeiro.')
        if not isinstance(ranges,list) or not 1<=len(ranges)<=20:
            raise ValueError('Escolha de 1 a 20 trechos para o lote.')
        total=_seconds(item.get('duration')) or probe(item['path'])['duration']
        clips=[]
        for row in ranges:
            if not isinstance(row,dict):raise ValueError('Confira a lista de trechos.')
            start=_seconds(row.get('start'));end=_seconds(row.get('end'))
            if end<=start or end-start<2 or end-start>600:
                raise ValueError('Cada trecho precisa ter entre 2 segundos e 10 minutos.')
            if end>total:
                raise ValueError('Um dos trechos passa da duração do vídeo baixado.')
            clips.append((start,end-start))
        style=style if style in ('natural','close','open') else 'natural'
        composition=composition if composition in ('crop','webcam') else 'crop'
        content_roi=_normalized_roi(content_roi,'conteúdo')
        webcam_roi=_normalized_roi(webcam_roi,'webcam')
        if composition=='webcam' and not webcam_roi:
            raise ValueError('Marque a área da webcam ou use a detecção automática antes de renderizar.')
        overlay_position=overlay_position if overlay_position in ('top-left','top-right','bottom-left','bottom-right') else 'top-right'

        def worker():
            outputs=[];failures=[];count=len(clips)
            for index,(start,duration) in enumerate(clips):
                if self.cancel.is_set():raise Cancelled()
                try:
                    output=self._smart_crop(item,start,duration,bool(captions),style,index/count,1/count,
                                            composition,content_roi,webcam_roi,overlay_position)
                    if output:outputs.append(output)
                except Cancelled:
                    raise
                except Exception as exc:
                    failures.append(f'Trecho {index+1}: {str(exc)[:120]}')
                with self.lock:self.progress=max(self.progress,(index+1)/count*.92)
            if not outputs:
                raise ValueError(f'Nenhum corte foi concluído. {failures[0] if failures else ""}'.strip())
            if profile and editor:
                with self.lock:
                    self.operation=f'Preparando lote para {profile.get("handle","o perfil")}'
                    self.progress=.95
                paths=[out['path'] for out in outputs]
                editor.add(paths,threading.Event(),quick=True)
                from wallace_destination import destination
                from wallace_editor import crop_settings
                source_by_path={str(Path(source['path']).resolve()):source for source in editor.sources.values()}
                items=[]
                for path in paths:
                    resolved=str(Path(path).resolve())
                    source=source_by_path.get(resolved)
                    if not source:continue
                    with editor.lock:source['podcast_fast_render']=True
                    items.append(dict(id=source['id'],crop=crop_settings(dict(left=0,right=0,top=0,bottom=0,x=50,y=50,fit='contain')),headline=''))
                if not items:
                    raise ValueError('Os cortes ficaram prontos, mas não entraram no Editor de Reels.')
                folder=destination(profile.get('folder') or export_base,profile['handle']+'_editados')
                queue_id=editor.start_export(profile,items,folder)
                with self.lock:
                    self.operation=f'Lote enviado para {profile.get("handle","o perfil")} · fila {queue_id[:8]}'
                    self.progress=1.0
            if failures:
                with self.lock:self.error=f'{len(outputs)} corte(s) pronto(s); {len(failures)} falhou/falharam. '+failures[0]

        self._start(f'Preparando lote de {len(clips)} cortes',worker)

    def remove_output(self,vid,oid):
        item=self.library.get(vid)
        if not item:return
        remaining=[]
        for output in item.get('outputs',[]):
            if output.get('id')==oid:
                Path(output.get('path','')).unlink(missing_ok=True)
            else:
                remaining.append(output)
        item['outputs']=remaining
        self._save()

def register_podcast(app,studio):
    lab=PodcastLab(studio.root)
    app.podcast_lab=lab

    @app.get('/api/podcast/state')
    def podcast_state():
        profiles=[p for p in app.editor.profiles() if not p.get('archived')]
        return jsonify(**lab.state(),profiles=profiles)

    @app.get('/api/podcast/media/<vid>')
    def podcast_media(vid):
        path=lab.media_path(vid)
        if not path:return '',404
        return send_file(path,conditional=True)

    @app.get('/api/podcast/output/<vid>/<oid>')
    def podcast_output(vid,oid):
        path=lab.output_path(vid,oid)
        if not path:return '',404
        return send_file(path,conditional=True)

    @app.post('/api/podcast/<action>')
    def podcast_action(action):
        data=request.get_json(silent=True) or {}
        if not isinstance(data,dict):
            raise ValueError('Dados inválidos.')
        if action=='search':
            return jsonify(results=lab.search(data.get('query'),data.get('limit',15)))
        if action=='download':
            ids=data.get('ids',[])
            if not isinstance(ids,list):raise ValueError('Seleção inválida.')
            lab.start_download(ids,data.get('clip_start'),data.get('clip_end'));return jsonify(ok=True)
        if action=='detect-webcam':
            return jsonify(**lab.detect_webcam(data.get('id'),data.get('start',0),data.get('duration',30)))
        if action=='suggest-cuts':
            lab.start_suggest_cuts(data.get('id'),data.get('max_seconds',60),data.get('min_seconds',20))
            return jsonify(ok=True)
        if action=='smart-crop':
            lab.start_smart_crop(data.get('id'),data.get('start',0),data.get('duration',60),
                                 data.get('captions',True),data.get('style','natural'),
                                 data.get('composition','crop'),data.get('content_roi'),
                                 data.get('webcam_roi'),data.get('overlay_position','top-right'))
            return jsonify(ok=True)
        if action=='smart-crop-batch':
            profile=app.editor.profile(str(data.get('profile','')))
            if not profile or profile.get('archived'):
                raise ValueError('Escolha um perfil ativo do Editor de Reels.')
            lab.start_smart_crop_batch(data.get('id'),data.get('ranges'),data.get('captions',True),
                                       data.get('style','natural'),editor=app.editor,profile=profile,
                                       export_base=studio.settings.get('pasta',''),
                                       composition=data.get('composition','crop'),content_roi=data.get('content_roi'),
                                       webcam_roi=data.get('webcam_roi'),overlay_position=data.get('overlay_position','top-right'))
            return jsonify(ok=True,profile=profile.get('handle',''))
        if action=='cancel':
            lab.cancel.set();return jsonify(ok=True)
        if action=='remove-output':
            lab.remove_output(str(data.get('id','')),str(data.get('output','')))
            return jsonify(ok=True)
        if action=='to-editor':
            vid=str(data.get('id',''));oid=str(data.get('output',''))
            path=lab.output_path(vid,oid)
            if not path:raise ValueError('Corte inteligente não encontrado.')
            app.editor.add([str(path)],threading.Event())
            return jsonify(ok=True)
        return jsonify(error='Ação não encontrada.'),404
