from __future__ import annotations
import csv,io,json,sqlite3,html
from contextlib import contextmanager
from pathlib import Path
from flask import jsonify,request,Response
class Commercial:
 def __init__(self,root):
  self.dbpath=Path(root)/'wallace_commercial.sqlite3'
  db=sqlite3.connect(self.dbpath)
  try: db.executescript('CREATE TABLE IF NOT EXISTS companies(id INTEGER PRIMARY KEY,name TEXT UNIQUE,niche TEXT,contact TEXT,email TEXT,site TEXT,notes TEXT,status TEXT); CREATE TABLE IF NOT EXISTS profiles(id INTEGER PRIMARY KEY,name TEXT UNIQUE,niche TEXT,followers TEXT,metric_date TEXT,notes TEXT);'); db.commit()
  finally: db.close()
 @contextmanager
 def db(self):
  con=sqlite3.connect(self.dbpath)
  try:
   yield con; con.commit()
  finally: con.close()
 def read(self):
  with self.db() as db:return dict(companies=[dict(zip(('id','name','niche','contact','email','site','notes','status'),r)) for r in db.execute('SELECT * FROM companies ORDER BY name')],profiles=[dict(zip(('id','name','niche','followers','metric_date','notes'),r)) for r in db.execute('SELECT * FROM profiles ORDER BY name')])
 def register(self,app):
  @app.get('/api/commercial/state', endpoint='commercial_state')
  def state():return jsonify(self.read())
  @app.post('/api/commercial/<action>', endpoint='commercial_action')
  def action(action):
   d=request.get_json(silent=True) or {}
   if action=='company':
    if not str(d.get('name','')).strip():raise ValueError('Informe o nome da empresa.')
    with self.db() as db:db.execute('INSERT OR REPLACE INTO companies VALUES (?,?,?,?,?,?,?,?)',(d.get('id'),str(d['name']).strip(),str(d.get('niche',''))[:200],str(d.get('contact',''))[:120],str(d.get('email',''))[:160],str(d.get('site',''))[:300],str(d.get('notes',''))[:1000],str(d.get('status','Novo'))[:40]))
   elif action=='profile':
    if not str(d.get('name','')).strip():raise ValueError('Informe o nome do perfil.')
    with self.db() as db:db.execute('INSERT OR REPLACE INTO profiles VALUES (?,?,?,?,?,?)',(d.get('id'),str(d['name']).strip(),str(d.get('niche',''))[:200],str(d.get('followers',''))[:40],str(d.get('metric_date',''))[:30],str(d.get('notes',''))[:1000]))
   elif action=='delete':
    table='profiles' if d.get('kind')=='profile' else 'companies'
    with self.db() as db:db.execute(f'DELETE FROM {table} WHERE id=?',(d.get('id'),))
   elif action=='import':
    raw=d.get('csv','');rows=list(csv.DictReader(io.StringIO(raw)))
    with self.db() as db:
     for r in rows:
      if r.get('nome'):db.execute('INSERT OR IGNORE INTO companies(name,niche,contact,email,site,notes,status) VALUES (?,?,?,?,?,?,?)',(r['nome'],r.get('nicho',''),r.get('contato',''),r.get('email',''),r.get('site',''),r.get('observacoes',''),'Importado'))
   elif action=='presentation':
    dname=html.escape(str(d.get('name','Wallace Studio')));body='<h1>'+dname+'</h1><p>Apresentação comercial · dados informados pelo proprietário</p>'
    for p in self.read()['profiles']:body+=f"<article><h2>{html.escape(p['name'])}</h2><p>Nicho: {html.escape(p['niche']) or 'não informado'} · Seguidores: {html.escape(p['followers']) or 'não informado'}</p><p>{html.escape(p['notes'])}</p></article>"
    return jsonify(html='<!doctype html><meta charset=utf-8><style>body{font:16px Arial;max-width:760px;margin:40px auto}article{border-top:1px solid #ddd;padding:20px 0}</style>'+body)
   else:return jsonify(error='Ação comercial não encontrada.'),404
   return jsonify(ok=True,state=self.read())
def register_commercial(app,studio):studio.commercial=Commercial(studio.root);studio.commercial.register(app)
