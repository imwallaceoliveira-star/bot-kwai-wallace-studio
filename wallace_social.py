"""Public social links through yt-dlp; no browser cookies or private sessions are read."""
import re
from urllib.parse import urlsplit
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError
from wallace_core import Video, SearchPage, Cancelled

class Quiet:
    def debug(self,*args): pass
    def warning(self,*args): pass
    def error(self,*args): pass

def platform(url):
    host = (urlsplit(url).hostname or '').lower()
    for domain,name in [('instagram.com','Instagram'),('tiktok.com','TikTok')]:
        if host == domain or host.endswith('.'+domain): return name
    return None

def social_links(text):
    return list(dict.fromkeys(u.rstrip('.,);]') for u in re.findall(r'https?://[^\s<>"\']+',text) if platform(u)))

def record(info, url=None):
    link=info.get('webpage_url') or url
    name=platform(link or '')
    if not name or not info.get('id'): raise ValueError('A plataforma não retornou um vídeo válido.')
    formats=[f for f in info.get('formats',[]) if f.get('ext')=='mp4' and f.get('vcodec')!='none' and f.get('acodec') not in ('none',None) and f.get('protocol') in ('https','http')]
    formats.sort(key=lambda f:(f.get('height') or 0,f.get('tbr') or 0),reverse=True)
    media=[f['url'] for f in formats if f.get('url')]
    # Some Instagram responses expose a single direct MP4, without format metadata.
    if info.get('url') and info.get('ext')=='mp4' and info.get('protocol') in ('https','http',None): media.append(info['url'])
    return Video(id=name.lower()+'_'+str(info['id']),url=link,title=info.get('title') or info.get('description') or 'Vídeo',
        author=info.get('uploader_id') or info.get('uploader') or '',views=info.get('view_count'),likes=info.get('like_count'),
        comments=info.get('comment_count'),shares=info.get('repost_count'),published=info.get('timestamp'),
        duration=info.get('duration'),covers=[info['thumbnail']] if info.get('thumbnail') else [],media=media,source=name)

def extract(url,cancel,**options):
    if cancel.is_set(): raise Cancelled()
    def check(_):
        if cancel.is_set(): raise Cancelled()
    try:
        with YoutubeDL(dict(quiet=True,no_warnings=True,logger=Quiet(),socket_timeout=15,retries=1,extractor_retries=1,
                            skip_download=True,noplaylist=True,progress_hooks=[check],**options)) as ydl:
            result=ydl.extract_info(url,download=False)
        if cancel.is_set(): raise Cancelled()
        return result
    except DownloadError:
        raise ValueError('A plataforma não liberou este conteúdo para acesso público. Pode exigir login ou estar limitando consultas. Abra o link na rede ou importe um arquivo local no editor.') from None

def resolve(url,cancel):
    if not platform(url): raise ValueError('Link social inválido.')
    info=extract(url,cancel)
    if info.get('entries'):
        info=next((i for i in info['entries'] if i and (i.get('formats') or i.get('url'))),None)
        if not info: raise ValueError('Nenhum vídeo público neste link.')
    return record(info,url)

def profile_search(query,cancel,cursor=None,count=20):
    username=query.strip().lstrip('@')
    if not re.fullmatch(r'[\w.]{1,64}',username): raise ValueError('Digite somente o @ do perfil do TikTok.')
    start=int(cursor or 0)
    info=extract('https://www.tiktok.com/@'+username,cancel,playliststart=start+1,playlistend=start+count+1,extract_flat=False)
    entries=[i for i in (info or {}).get('entries',[]) if i]
    videos=[]
    for entry in entries[:count]:
        if cancel.is_set(): raise Cancelled()
        videos.append(record(entry))
    if not videos: raise ValueError('O TikTok não retornou vídeos públicos para este perfil. A coleta por @ é experimental e pode ser bloqueada.')
    more=len(entries)>count
    return SearchPage(videos,str(start+count) if more else None,more,'TikTok · coleta pública experimental')
