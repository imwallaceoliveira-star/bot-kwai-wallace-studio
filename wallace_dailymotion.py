"""Independent, public Dailymotion adapter. Does not change Kwai collection/downloads."""
import hashlib
from pathlib import Path
import re
import tempfile
import uuid
from urllib.parse import urlsplit,quote
import requests
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError
from wallace_core import Video,SearchPage,Cancelled
from wallace_editor import executable,probe

FIELDS='id,title,duration,views_total,created_time,thumbnail_url,owner.username'

def video_id(url):
    parts=urlsplit(url)
    if parts.scheme not in ('http','https'): return None
    host=(parts.hostname or '').lower()
    pattern=r'/video/([a-zA-Z0-9]+)' if host in ('www.dailymotion.com','dailymotion.com') else r'/([a-zA-Z0-9]+)' if host=='dai.ly' else None
    match=re.fullmatch(pattern,parts.path.rstrip('/')) if pattern else None
    return match[1] if match else None

def links(text):
    return list(dict.fromkeys(u.rstrip('.,);]') for u in re.findall(r'https?://[^\s<>"\']+',text) if video_id(u.rstrip('.,);]'))))

def record(item):
    vid=item.get('id')
    if not isinstance(vid,str) or not re.fullmatch('[a-zA-Z0-9]+',vid): raise ValueError('O Dailymotion retornou um identificador inválido.')
    def metric(key):
        v=item.get(key)
        return v if isinstance(v,(float,int)) and v>=0 else None
    return Video(id='dailymotion_'+vid,url='https://www.dailymotion.com/video/'+vid,title=item.get('title') or 'Vídeo',author=item.get('owner.username') or '',duration=metric('duration'),views=metric('views_total'),published=metric('created_time'),covers=[item['thumbnail_url']] if item.get('thumbnail_url') else [],source='Dailymotion · API pública')

def get(path,params,cancel):
    if cancel.is_set(): raise Cancelled()
    try:
        r=requests.get('https://api.dailymotion.com/'+path,params=params,timeout=(10,20),allow_redirects=False)
        if r.status_code==429: raise ValueError('Dailymotion limitou as consultas. Aguarde antes de buscar novamente.')
        if not r.ok: raise ValueError('Dailymotion não liberou esta consulta (HTTP '+str(r.status_code)+').')
        data=r.json()
    except requests.RequestException:
        raise ValueError('Não foi possível consultar o Dailymotion. Tente novamente mais tarde.') from None
    if cancel.is_set(): raise Cancelled()
    return data

def search(query,mode,cancel,cursor=None,count=20):
    page=int(cursor or 1)
    params=dict(fields=FIELDS,limit=count,page=page)
    if mode=='Perfil':
        username=query.strip().lstrip('@')
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',username): raise ValueError('Digite o identificador do canal Dailymotion, sem URL.')
        path='user/'+quote(username,safe='')+'/videos'
        params['sort']='recent'
    else:
        path='videos';params['search']=query.strip();params['sort']='relevance'
    data=get(path,params,cancel)
    videos=[record(i) for i in data.get('list',[])]
    more=bool(data.get('has_more')) and bool(videos)
    return SearchPage(videos,str(page+1) if more else None,more,'Dailymotion · API pública')

def resolve(url,cancel):
    vid=video_id(url)
    if not vid: raise ValueError('Link Dailymotion inválido.')
    return record(get('video/'+vid,dict(fields=FIELDS),cancel))

class Quiet:
    def debug(self,*args): pass
    def warning(self,*args): pass
    def error(self,*args): pass

def download(video,folder,library,cancel,progress):
    folder=Path(folder).resolve()
    if cancel.is_set(): raise Cancelled()
    old=library.completed(video.id)
    if old and old.parent==folder: return old,'Já baixado'
    folder.mkdir(parents=True,exist_ok=True)
    target=folder/(video.id+'.mp4')
    if target.exists(): target=folder/(video.id+'_'+uuid.uuid4().hex[:8]+'.mp4')
    def hook(data):
        if cancel.is_set(): raise Cancelled()
        done=data.get('downloaded_bytes') or 0;total=data.get('total_bytes') or data.get('total_bytes_estimate') or 0
        if max(done,total)>1024**3: raise ValueError('O vídeo ultrapassa o limite de 1 GB.')
        progress(done,total)
    with tempfile.TemporaryDirectory(prefix='.wallace-dm-',dir=folder) as tmp:
        options=dict(quiet=True,no_warnings=True,logger=Quiet(),noplaylist=True,format='bestvideo[ext=mp4]+bestaudio/best[ext=mp4]/best',merge_output_format='mp4',outtmpl=str(Path(tmp)/'video.%(ext)s'),
                     ffmpeg_location=str(Path(executable('ffmpeg')).parent),socket_timeout=20,retries=1,fragment_retries=1,concurrent_fragment_downloads=2,skip_unavailable_fragments=False,
                     max_filesize=1024**3,progress_hooks=[hook],postprocessor_hooks=[hook],postprocessors=[dict(key='FFmpegVideoRemuxer',preferedformat='mp4')])
        try:
            with YoutubeDL(options) as ydl: info=ydl.extract_info(video.url,download=True)
        except DownloadError:
            if cancel.is_set(): raise Cancelled()
            raise ValueError('Dailymotion não liberou o download deste vídeo. Ele pode estar restrito ou indisponível.') from None
        if cancel.is_set(): raise Cancelled()
        file=Path(tmp)/'video.mp4'
        if not file.is_file(): raise ValueError('O download não produziu um MP4 completo.')
        metadata=probe(file)
        if info.get('duration') and abs(metadata['duration']-info['duration'])>2: raise ValueError('Download incompleto: duração diferente da informada.')
        with file.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
        size=file.stat().st_size
        if size>1024**3: raise ValueError('O vídeo ultrapassa o limite de 1 GB.')
        file.replace(target);library.mark(video.id,target,size,digest)
        return target,'Concluído'
