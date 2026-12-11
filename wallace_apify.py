"""Optional metered provider. Token is supplied by the user and stays in process memory."""
from datetime import datetime
import time
import requests
from wallace_core import Video, SearchPage, Cancelled

def payload(network,query,mode,limit):
    if network == 'Instagram':
        data=dict(resultsType='posts',resultsLimit=limit)
        if mode=='Perfil': data['directUrls']=['https://www.instagram.com/'+query.strip().lstrip('@')+'/']
        else: data.update(search=query.strip().lstrip('#'),searchType='hashtag',searchLimit=1)
        return 'apify~instagram-scraper',data
    data=dict(resultsPerPage=limit,shouldDownloadVideos=True,shouldDownloadCovers=False,shouldDownloadAvatars=False)
    if mode=='Perfil': data['profiles']=[query.strip().lstrip('@')]
    else: data.update(searchQueries=[query.strip()],searchSection='/video')
    return 'clockworks~tiktok-scraper',data

def parse(item,network):
    if item.get('error'): return None
    if network=='Instagram':
        if item.get('type') not in ('Video','Reel') and not item.get('videoUrl'): return None
        stamp=item.get('timestamp'); published=None
        if stamp:
            try: published=datetime.fromisoformat(stamp.replace('Z','+00:00')).timestamp()
            except (ValueError,TypeError): pass
        return Video(id='instagram_'+str(item.get('id') or item.get('shortCode')),url=item.get('url') or 'https://www.instagram.com/p/'+str(item.get('shortCode'))+'/',
            title=item.get('caption') or 'Vídeo',author=item.get('ownerUsername') or '',views=item.get('videoPlayCount',item.get('videoViewCount')),
            likes=item.get('likesCount'),comments=item.get('commentsCount'),shares=item.get('sharesCount'),published=published,
            duration=item.get('videoDuration'),covers=[item['displayUrl']] if item.get('displayUrl') else [],media=[item['videoUrl']] if item.get('videoUrl') else [],source='Instagram · Apify')
    if item.get('isSlideshow'): return None
    video=item.get('videoMeta') or {}; author=item.get('authorMeta') or {}
    if not item.get('id') or not item.get('webVideoUrl'): return None
    urls=item.get('mediaUrls') or []
    if item.get('videoUrl'): urls=[item['videoUrl']]+urls
    return Video(id='tiktok_'+str(item['id']),url=item['webVideoUrl'],title=item.get('text') or 'Vídeo',author=author.get('name') or '',
        views=item.get('playCount'),likes=item.get('diggCount'),comments=item.get('commentCount'),shares=item.get('shareCount'),
        published=item.get('createTime'),duration=video.get('duration'),covers=[video['coverUrl']] if video.get('coverUrl') else [],media=urls,source='TikTok · Apify')

def search(network,query,mode,config,cancel,cursor=None,count=20):
    if cancel.is_set(): raise Cancelled()
    session=requests.Session(); session.headers['Authorization']='Bearer '+config['token']
    base='https://api.apify.com/v2/'
    def call(method,path,**kwargs):
        try:
            r=session.request(method,base+path,timeout=(10,35),allow_redirects=False,**kwargs)
            if not r.ok:
                raise ValueError(f'Apify respondeu HTTP {r.status_code}. Confira a chave, o saldo e o limite de gasto no painel do provedor.')
            return r.json()
        except requests.RequestException:
            raise ValueError('Sem resposta da Apify. Confira as execuções no painel antes de repetir a consulta.') from None
    run=None
    try:
        if cursor:
            dataset,offset=cursor['dataset'],int(cursor['offset'])
        else:
            actor,data=payload(network,query,mode,config['limit'])
            run=call('POST','acts/'+actor+'/runs',params={'timeout':180,'maxTotalChargeUsd':config['budget'],'waitForFinish':0},json=data)['data']
            deadline=time.monotonic()+210
            while run['status'] in ('READY','RUNNING'):
                if cancel.wait(2): raise Cancelled()
                if time.monotonic()>deadline: raise ValueError('A consulta demorou demais. Confira o painel da Apify.')
                run=call('GET','actor-runs/'+run['id'])['data']
            if run['status']!='SUCCEEDED': raise ValueError('A coleta na Apify terminou com status '+run['status']+'. Confira a execução e o orçamento no painel.')
            dataset,offset=run['defaultDatasetId'],0
        videos=[]
        # Skip non-video posts while keeping the provider cursor aligned to dataset rows.
        more=True
        while len(videos)<count and more:
            if cancel.is_set(): raise Cancelled()
            rows=call('GET','datasets/'+dataset+'/items',params={'offset':offset,'limit':count,'clean':'true','format':'json'})
            offset+=len(rows); more=len(rows)==count
            for item in rows:
                v=parse(item,network)
                if v: videos.append(v)
        return SearchPage(videos,dict(dataset=dataset,offset=offset) if more else None,more,network+' · Apify')
    finally:
        if run and run.get('status') in ('READY','RUNNING'):
            try: call('POST','actor-runs/'+run['id']+'/abort')
            except Exception: pass
        session.close()
