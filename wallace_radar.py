from __future__ import annotations
import json, sqlite3, threading, statistics, time
from contextlib import contextmanager
from pathlib import Path
from dataclasses import asdict
from flask import jsonify, request, Response
from wallace_core import KwaiClient, Cancelled

class Radar:
 def __init__(self,root,studio):
  self.root=Path(root);self.studio=studio;self.dbpath=self.root/'wallace_radar.sqlite3';self.lock=threading.RLock();self.videos={};self.terms=[];self.watches=[];self.status='Radar pronto.';self.busy=False
  db=sqlite3.connect(self.dbpath)
  try: db.executescript('CREATE TABLE IF NOT EXISTS watches(author TEXT PRIMARY KEY,niche TEXT,checked REAL); CREATE TABLE IF NOT EXISTS seen(author TEXT,id TEXT,PRIMARY KEY(author,id));'); db.commit()
  finally: db.close()
 @contextmanager
 def db(self):
  con=sqlite3.connect(self.dbpath)
  try:
   yield con; con.commit()
  finally: con.close()
 def load_watches(self):
  with self.db() as db:return [dict(author=a,niche=n,checked=c) for a,n,c in db.execute('SELECT author,niche,checked FROM watches')]
 def state(self):
  with self.lock:
   groups=[]
   for author in sorted(set(v.author for v in self.videos.values())):
    vs=[v for v in self.videos.values() if v.author==author];vals=[v.views for v in vs if v.views is not None];groups.append(dict(author=author,count=len(vs),median_views=statistics.median(vals) if vals else None,max_views=max(vals) if vals else None,terms=sorted(set(getattr(v,'_term','') for v in vs))))
   return dict(videos=[dict({k:x for k,x in asdict(v).items() if k not in ('media','covers')},cover=bool(v.covers),is_new=getattr(v,'_new',False),term=getattr(v,'_term','')) for v in self.videos.values()],groups=groups,terms=self.terms,watches=self.watches,status=self.status,busy=self.busy,total=len(self.videos))
 def run(self,terms,pages,mode):
  if not isinstance(terms,list) or not 1<=len(terms)<=10 or any(not isinstance(t,str) or not t.strip() or len(t)>200 for t in terms):raise ValueError('Informe de 1 a 10 termos válidos.')
  if not 1<=int(pages)<=5 or mode not in ('Palavra-chave','Perfil'):raise ValueError('Parâmetros do radar inválidos.')
  def task():
   self.busy=True;self.status='Iniciando radar…';self.terms=[]
   with self.lock:self.videos={}
   try:
    client=KwaiClient(self.studio.cancel)
    try:
     for term in terms:
      cursor=None;loaded=0;entry=dict(query=term,pages_requested=int(pages),pages_loaded=0,count=0,status='running',error='');self.terms.append(entry)
      for _ in range(int(pages)):
       self.studio.cancel.clear() if False else None;page=client.search_page(term.strip(),mode,cursor,20);loaded+=1;entry['pages_loaded']=loaded
       for v in page.videos:
        setattr(v,'_term',term);v._new=self.is_new(v);self.videos[v.id]=v;entry['count']+=1
       cursor=page.cursor
       if not page.has_more:break
      entry['status']='complete'
    finally: client.session.close()
    self.status=f'Radar concluído: {len(self.videos)} vídeos.'
   except Cancelled:self.status='Radar cancelado.'
   except Exception as e:self.status=str(e);self.terms.append(dict(query='erro',status='error',error=str(e)))
   finally:self.busy=False
  threading.Thread(target=task,daemon=True).start()
 def is_new(self,v):
  with self.db() as db:return db.execute('SELECT 1 FROM seen WHERE author=? AND id=?',(v.author,v.id)).fetchone() is None
 def watch(self,author,niche=''):
  if not isinstance(author,str) or not author.strip():raise ValueError('Autor inválido.')
  with self.db() as db:db.execute('INSERT OR REPLACE INTO watches VALUES (?,?,?)',(author.strip(),str(niche)[:100],time.time()))
  self.watches=self.load_watches()
 def clear(self):self.videos={};self.terms=[];self.status='Radar limpo.'
 def register(self,app):
  self.watches=self.load_watches()
  @app.get('/api/radar/state', endpoint='radar_state')
  def state():return jsonify(self.state())
  @app.post('/api/radar/<action>', endpoint='radar_action')
  def action(action):
   data=__import__('flask').request.get_json(silent=True) or {}
   if action=='run':self.run(data.get('terms'),data.get('pages',2),data.get('mode','Palavra-chave'))
   elif action=='watch':self.watch(data.get('author'),data.get('niche',''))
   elif action=='unwatch':
    with self.db() as db:db.execute('DELETE FROM watches WHERE author=?',(data.get('author'),))
    self.watches=self.load_watches()
   elif action=='clear':self.clear()
   elif action=='download':
    ids=data.get('ids',[])
    with self.studio.lock:self.studio.records.update({i:self.videos[i] for i in ids if i in self.videos})
    self.studio.batch(ids,data.get('base') or self.studio.settings['pasta'],data.get('name','radar'))
   else:return jsonify(error='Ação de radar não encontrada.'),404
   return jsonify(ok=True,state=self.state())
  @app.get('/api/radar/cover/<vid>', endpoint='radar_cover')
  def cover(vid):
   v=self.videos.get(vid)
   if not v or not v.covers:return ('',404)
   try:
    import base64
    raw=base64.b64decode(v.covers[0]) if isinstance(v.covers[0],str) else v.covers[0]
    return Response(raw,mimetype='image/jpeg')
   except Exception:return ('',404)

def register_radar(app,studio):
 r=Radar(studio.root,studio);r.register(app);studio.radar=r
