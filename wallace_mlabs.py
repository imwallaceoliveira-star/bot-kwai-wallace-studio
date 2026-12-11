"""Local, durable handoff of explicit editor batches. No signup/renewal flows."""
import hashlib
import json
import sqlite3
import subprocess
import sys
import threading
import uuid
import os
import secrets
import shutil
import re
import time
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeoutError, as_completed
from datetime import datetime, timedelta
from contextlib import contextmanager
from pathlib import Path
from flask import jsonify, request, send_file
from wallace_caption_bulk import parse_caption_blocks

_legacy_script_name='MLabInstallerBase_NAOREMOVER_lvb.py'
_legacy_script_candidates=(
    Path.home()/'Downloads/mlabs_scheduler_gui'/_legacy_script_name,
    Path.home()/'Downloads'/_legacy_script_name,
)
SCRIPT=next((path for path in _legacy_script_candidates if path.is_file()),_legacy_script_candidates[0])
CALENDAR_FRESH_SECONDS = 30 * 60
CALENDAR_ERROR_BACKOFF_SECONDS = 5 * 60
CALENDAR_AUTO_ERROR_BACKOFF_SECONDS = 30 * 60
CALENDAR_AUTO_CHECK_SECONDS = 60
CALENDAR_AUTO_MAX_WORKERS = 1
MAX_PLANNED_REELS_PER_DAY = 1_000_000
MAX_INSTAGRAM_REELS_PER_DAY = 25
CHROME_CANDIDATES=(Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe'),
                   Path(r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe'))

def sync_is_fresh(meta, now=None):
    """Use one freshness rule for Calendar and Overview schedule claims."""
    if not meta or meta.get('status')!='ok' or not meta.get('synced_at'):
        return False
    try:
        synced=datetime.fromisoformat(str(meta['synced_at']))
        current=datetime.now(synced.tzinfo) if synced.tzinfo else (now or datetime.now())
        age=(current-synced).total_seconds()
    except (TypeError,ValueError,OverflowError):
        return False
    return 0<=age<=CALENDAR_FRESH_SECONDS

def alive(pid):
    if not pid:return False
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=kernel.OpenProcess(0x1000,False,int(pid))
        if not handle:return False
        code=wintypes.DWORD()
        try:return bool(kernel.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value==259
        finally:kernel.CloseHandle(handle)
    try:os.kill(int(pid),0);return True
    except OSError:return False

class CalendarSyncCancelled(Exception):
    """Raised when the user stops a manual calendar sync-all operation."""

class Mlabs:
    def __init__(self, root, profile_provider=None, task_control=None):
        self.root = Path(root) / 'studio_mlabs'
        self.root.mkdir(exist_ok=True)
        self.file = self.root / 'queue.sqlite3'
        self.lock = threading.RLock()
        self.global_paused_batches = set()
        self.calendar_sync_accounts = set()
        self.calendar_sync_futures = {}
        # Calendar is read by both the Calendar and Overview surfaces. A very
        # short cache prevents those simultaneous reads from rebuilding the
        # same 4k-batch/32k-item view twice while sync workers are running.
        self._calendar_state_cache = None
        self._calendar_state_cache_at = 0.0
        self.sync_all_cancel_event = None
        self.sync_all_cancel_file = None
        self.sync_all_state = dict(running=False,total=0,completed=0,succeeded=0,failed=0,active_profiles=[],errors=[],automatic=False)
        self.calendar_auto_sync_last_check = 0.0
        self.calendar_auto_sync_stop = threading.Event()
        self.calendar_auto_sync_thread = None
        self.processes = {}
        self.stopping = False
        # Distinct mLabs accounts have separate Chrome profiles and per-account
        # worker locks. Keep the existing four-account capacity; the queue still
        # prevents two workers from opening the same account at once.
        self.max_parallel = 4
        self.profile_provider = profile_provider
        self.task_control = task_control
        with self.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS links(profile TEXT PRIMARY KEY,account TEXT);
            CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY,account TEXT,handle TEXT,caption TEXT,status TEXT);
            CREATE TABLE IF NOT EXISTS items(id TEXT PRIMARY KEY,batch TEXT,path TEXT,fingerprint TEXT,status TEXT);
            CREATE TABLE IF NOT EXISTS controls(batch TEXT PRIMARY KEY,command TEXT);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS caption_bulk_operations(
                id TEXT PRIMARY KEY,mode TEXT NOT NULL,kind TEXT NOT NULL DEFAULT 'apply',
                created_at TEXT NOT NULL,undone_at TEXT NOT NULL DEFAULT '',undo_of TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE IF NOT EXISTS caption_bulk_versions(
                id INTEGER PRIMARY KEY AUTOINCREMENT,operation_id TEXT NOT NULL,profile TEXT NOT NULL,
                handle TEXT NOT NULL DEFAULT '',name TEXT NOT NULL DEFAULT '',old_effective TEXT NOT NULL DEFAULT '',
                old_present INTEGER NOT NULL DEFAULT 0,old_value TEXT NOT NULL DEFAULT '',
                new_present INTEGER NOT NULL DEFAULT 0,new_value TEXT NOT NULL DEFAULT '',
                changed_at TEXT NOT NULL,action TEXT NOT NULL DEFAULT 'apply');
            CREATE INDEX IF NOT EXISTS idx_caption_bulk_versions_profile ON caption_bulk_versions(profile,id DESC);
            CREATE TABLE IF NOT EXISTS caption_bulk_batch_versions(
                id INTEGER PRIMARY KEY AUTOINCREMENT,operation_id TEXT NOT NULL,batch_id TEXT NOT NULL,
                profile TEXT NOT NULL,handle TEXT NOT NULL DEFAULT '',old_caption TEXT NOT NULL DEFAULT '',
                new_caption TEXT NOT NULL DEFAULT '',changed_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_caption_bulk_batch_versions_batch ON caption_bulk_batch_versions(batch_id,id DESC);
            CREATE TABLE IF NOT EXISTS external_schedule(account TEXT,day TEXT,count INTEGER NOT NULL DEFAULT 0,times TEXT,synced_at TEXT,PRIMARY KEY(account,day));
            CREATE TABLE IF NOT EXISTS external_sync(account TEXT PRIMARY KEY,synced_at TEXT,start_day TEXT,end_day TEXT,months TEXT,status TEXT,error TEXT);
            CREATE TABLE IF NOT EXISTS access_state(account TEXT PRIMARY KEY,status TEXT NOT NULL DEFAULT 'unknown',updated_at TEXT,message TEXT,expires_on TEXT,last_ok_at TEXT);
            CREATE TABLE IF NOT EXISTS legacy_schedule(account TEXT,day TEXT,count INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(account,day));''')

            db.execute('''CREATE TABLE IF NOT EXISTS auto_pipelines(
                id TEXT PRIMARY KEY,profile TEXT NOT NULL,handle TEXT NOT NULL,status TEXT NOT NULL,
                message TEXT NOT NULL DEFAULT '',batch_ids TEXT NOT NULL DEFAULT '[]',created TEXT NOT NULL,updated TEXT NOT NULL)''')
            pipeline_cols={r['name'] for r in db.execute('PRAGMA table_info(auto_pipelines)')}
            for name in ('skipped_count','download_failed_count','prepare_failed_count','render_failed_count'):
                if name not in pipeline_cols:
                    db.execute(f'ALTER TABLE auto_pipelines ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0')
            if 'network' not in pipeline_cols:
                db.execute("ALTER TABLE auto_pipelines ADD COLUMN network TEXT NOT NULL DEFAULT 'instagram'")
            if 'daily_limit' not in pipeline_cols:
                db.execute('ALTER TABLE auto_pipelines ADD COLUMN daily_limit INTEGER NOT NULL DEFAULT 5')

            runtime_cols={r['name'] for r in db.execute('PRAGMA table_info(runtime)')}
            if runtime_cols and runtime_cols != {'batch','pid','account'}:
                db.execute('DROP TABLE runtime')
            db.execute('CREATE TABLE IF NOT EXISTS runtime(batch TEXT PRIMARY KEY,pid INTEGER NOT NULL,account TEXT NOT NULL)')
            if 'publish_at' not in {r['name'] for r in db.execute('PRAGMA table_info(batches)')}:
                db.execute('ALTER TABLE batches ADD COLUMN publish_at TEXT')
            if 'publish_mode' not in {r['name'] for r in db.execute('PRAGMA table_info(batches)')}:
                db.execute("ALTER TABLE batches ADD COLUMN publish_mode TEXT NOT NULL DEFAULT 'scheduled'")
            batch_cols={r['name'] for r in db.execute('PRAGMA table_info(batches)')}
            if 'cover_path' not in batch_cols:
                db.execute('ALTER TABLE batches ADD COLUMN cover_path TEXT NOT NULL DEFAULT \'\'')
            if 'schedule_variant' not in batch_cols:
                db.execute("ALTER TABLE batches ADD COLUMN schedule_variant TEXT NOT NULL DEFAULT 'standard'")
            if 'automation_id' not in batch_cols:
                db.execute("ALTER TABLE batches ADD COLUMN automation_id TEXT NOT NULL DEFAULT ''")
            if 'test_reels' not in batch_cols:
                db.execute("ALTER TABLE batches ADD COLUMN test_reels INTEGER NOT NULL DEFAULT 0")
            if 'test_reels_option' not in batch_cols:
                db.execute("ALTER TABLE batches ADD COLUMN test_reels_option TEXT NOT NULL DEFAULT 'Manual'")
            if 'network' not in batch_cols:
                db.execute("ALTER TABLE batches ADD COLUMN network TEXT NOT NULL DEFAULT 'instagram'")
            if 'daily_limit' not in batch_cols:
                db.execute('ALTER TABLE batches ADD COLUMN daily_limit INTEGER NOT NULL DEFAULT 5')
            if 'advanced_json' not in batch_cols:
                db.execute("ALTER TABLE batches ADD COLUMN advanced_json TEXT NOT NULL DEFAULT '{}'")
            if 'caption_exact' not in batch_cols:
                db.execute('ALTER TABLE batches ADD COLUMN caption_exact INTEGER NOT NULL DEFAULT 0')
            db.execute('CREATE INDEX IF NOT EXISTS idx_batches_automation_id ON batches(automation_id)')
            db.execute('CREATE INDEX IF NOT EXISTS idx_items_path ON items(path)')
            db.execute('''CREATE TABLE IF NOT EXISTS colab_remote_tasks(batch TEXT PRIMARY KEY,status TEXT NOT NULL DEFAULT 'queued',worker_id TEXT NOT NULL DEFAULT '',lease_token TEXT NOT NULL DEFAULT '',created TEXT NOT NULL,updated TEXT NOT NULL,error TEXT NOT NULL DEFAULT '')''')
            pause_row=db.execute("SELECT value FROM settings WHERE key='global_pause_batches'").fetchone()
            if pause_row:
                try:
                    stored=json.loads(pause_row['value'])
                    if isinstance(stored,list):self.global_paused_batches.update(item for item in stored if isinstance(item,str))
                except (TypeError,ValueError):pass
            self.cleanup_runtime(db)
            if not self.running_entries(db):
                db.execute("UPDATE items SET status='Conferir resultado' WHERE status IN ('Enviando','Enviando confirmação')")
                db.execute("UPDATE batches SET status='Pausado' WHERE status NOT IN ('Concluído','Concluído com falhas','Falhou','Aguardando vaga') AND status NOT LIKE 'Pausado%'")

    def cleanup_runtime(self, db):
        rows=db.execute('SELECT batch,pid FROM runtime').fetchall()
        for row in rows:
            if not alive(row['pid']):
                # Enviando is written before upload and before the final
                # scheduling click; Enviando confirmação is already uncertain.
                # Preserve the former in the queue and move the latter to
                # manual review so a dead worker can never cause duplicates.
                db.execute(
                    "UPDATE items SET status='Conferir resultado' WHERE batch=? AND status IN ('Enviando','Enviando confirmação')",
                    (row['batch'],),
                )
                db.execute('DELETE FROM runtime WHERE batch=?',(row['batch'],))
                self.processes.pop(row['batch'],None)
                batch=db.execute('SELECT status FROM batches WHERE id=?',(row['batch'],)).fetchone()
                if not batch or str(batch['status'] or '').startswith('Pausado'):
                    continue
                pending=db.execute(
                    "SELECT count(*) FROM items WHERE batch=? AND status='Na fila'",(row['batch'],)
                ).fetchone()[0]
                review=db.execute(
                    "SELECT count(*) FROM items WHERE batch=? AND status='Conferir resultado'",(row['batch'],)
                ).fetchone()[0]
                failed=db.execute(
                    "SELECT count(*) FROM items WHERE batch=? AND status LIKE 'Falhou:%'",(row['batch'],)
                ).fetchone()[0]
                if pending or review:
                    db.execute(
                        'UPDATE batches SET status=? WHERE id=?',
                        ('Pausado: o worker da mLabs encerrou; confira o resultado antes de retomar.',row['batch']),
                    )
                else:
                    db.execute(
                        'UPDATE batches SET status=? WHERE id=?',
                        ('Concluído com falhas' if failed else 'Concluído',row['batch']),
                    )
                batch_meta=db.execute(
                    'SELECT account,publish_mode FROM batches WHERE id=?',(row['batch'],)
                ).fetchone()
                scheduled=db.execute(
                    "SELECT 1 FROM items WHERE batch=? AND (status LIKE 'Agendado na mLabs%' OR (status LIKE 'Agendado na mLabs%conferido por você%' AND ?='scheduled')) LIMIT 1",
                    (row['batch'],batch_meta['publish_mode'] if batch_meta else ''),
                ).fetchone()
                if batch_meta and scheduled:
                    self.mark_calendar_stale(db,batch_meta['account'])

    def running_entries(self, db):
        self.cleanup_runtime(db)
        return [dict(r) for r in db.execute('SELECT batch,pid,account FROM runtime ORDER BY rowid').fetchall()]

    def running(self, db):
        return bool(self.running_entries(db))

    def running_count(self, db):
        return len(self.running_entries(db))

    @staticmethod
    def mark_calendar_stale(db, account):
        """Keep the cached agenda visible but force an automatic refresh after a new schedule."""
        if not account:
            return
        row=db.execute('SELECT account FROM external_sync WHERE account=?',(account,)).fetchone()
        if row:
            db.execute(
                "UPDATE external_sync SET status='stale',error='Há novos agendamentos no Studio; atualização automática pendente.' WHERE account=?",
                (account,),
            )
        else:
            db.execute(
                "INSERT INTO external_sync(account,synced_at,start_day,end_day,months,status,error) VALUES(?,?,?,?,?,?,?)",
                (account,'','','','[]','stale','Há novos agendamentos no Studio; atualização automática pendente.'),
            )

    def account_running(self, db, account):
        return any(r['account']==account for r in self.running_entries(db))

    def refresh_expired_schedule(self, db, bid):
        """Revalidate pending slots against the latest real mLabs occupancy."""
        batch=db.execute('SELECT account,publish_at,publish_mode,schedule_variant,network,daily_limit FROM batches WHERE id=?',(bid,)).fetchone()
        if not batch:raise ValueError('Lote inválido.')
        if batch['publish_mode']=='now':return None

        rows=db.execute('SELECT status FROM items WHERE batch=? ORDER BY rowid',(bid,)).fetchall()
        slots=json.loads(batch['publish_at'] or '[]')
        if len(slots)!=len(rows):raise ValueError('Grade de horários incompleta.')
        pending=[index for index,row in enumerate(rows) if row['status']=='Na fila']
        if not pending:return None

        minimum=datetime.now()+timedelta(minutes=15)
        try:
            times=[datetime.strptime(slots[index],'%Y-%m-%dT%H:%M') for index in pending]
        except (TypeError,ValueError):
            raise ValueError('Horário pendente inválido.')

        capacity=self._reserved_by_day(db,batch['account'],exclude_bid=bid)

        # When the real mLabs calendar covers a day, it already includes items
        # previously sent by this same batch. Outside that coverage, preserve
        # those already-sent local items manually.
        meta=db.execute(
            'SELECT status,start_day,end_day FROM external_sync WHERE account=?',
            (batch['account'],),
        ).fetchone()
        for index,row in enumerate(rows):
            if row['status']=='Na fila' or not slots[index]:
                continue
            key=slots[index][:10]
            covered=bool(
                meta and meta['status']=='ok' and meta['start_day'] and meta['end_day']
                and meta['start_day']<=key<=meta['end_day']
            )
            if not covered:
                capacity[key]=capacity.get(key,0)+1

        assigned={}
        needs_reflow=any(value<minimum for value in times)
        for value in times:
            key=value.strftime('%Y-%m-%d')
            assigned[key]=assigned.get(key,0)+1
        network=batch['network'] or 'instagram'
        if batch['schedule_variant'] in ('free','japanese'):
            maximum=30 if network=='facebook_page' else MAX_INSTAGRAM_REELS_PER_DAY
            daily_limit=max(1,min(maximum,int(batch['daily_limit'] or 5)))
        elif batch['schedule_variant']=='custom':
            maximum=30 if network=='facebook_page' else MAX_INSTAGRAM_REELS_PER_DAY
            daily_limit=max(1,min(maximum,int(batch['daily_limit'] or 5)))
        else:
            daily_limit=(max(1,min(30,int(batch['daily_limit'] or (30 if batch['schedule_variant']=='japanese' else 10))))
                         if network=='facebook_page'
                         else 25 if batch['schedule_variant']=='five_slots' else 10 if batch['schedule_variant']=='daynight' else 5)
        if not needs_reflow:
            needs_reflow=any(capacity.get(day,0)+count>daily_limit for day,count in assigned.items())
        if not needs_reflow:
            return None

        if batch['schedule_variant'] in ('free','japanese'):
            today=(datetime.now()+timedelta(days=1)).date()
            groups=[]
            for index in pending:
                value=datetime.strptime(slots[index],'%Y-%m-%dT%H:%M')
                key=value.strftime('%Y-%m-%d')
                if groups and groups[-1][0]==key:
                    groups[-1][1].append((index,value))
                else:
                    groups.append((key,[(index,value)]))
            cursor=today
            for original_day,group in groups:
                target=max(datetime.strptime(original_day,'%Y-%m-%d').date(),cursor)
                for _ in range(366):
                    key=target.isoformat()
                    if capacity.get(key,0)+len(group)<=daily_limit:
                        break
                    target+=timedelta(days=1)
                else:
                    raise ValueError('Não encontrei espaço livre na agenda dos próximos 12 meses.')
                for index,value in group:
                    slots[index]=datetime.combine(target,value.time()).strftime('%Y-%m-%dT%H:%M')
                capacity[target.isoformat()]=capacity.get(target.isoformat(),0)+len(group)
                cursor=target+timedelta(days=1)
            db.execute('UPDATE batches SET publish_at=? WHERE id=?',(json.dumps(slots),bid))
            return slots[pending[0]]

        requested_start=min(value.date() for value in times)
        day=max((datetime.now()+timedelta(days=1)).date(),requested_start)
        offset=0
        while offset<len(pending):
            group=pending[offset:offset+daily_limit]
            group_size=len(group)
            for _ in range(366):
                key=day.isoformat()
                if capacity.get(key,0)+group_size<=daily_limit:
                    break
                day+=timedelta(days=1)
            else:
                raise ValueError('Não encontrei espaço livre na agenda dos próximos 12 meses.')

            for group_pos,index in enumerate(group):
                slots[index]=datetime.combine(
                    day,times[offset+group_pos].time()
                ).strftime('%Y-%m-%dT%H:%M')
            capacity[day.isoformat()]=capacity.get(day.isoformat(),0)+group_size
            day+=timedelta(days=1)
            offset+=group_size

        db.execute('UPDATE batches SET publish_at=? WHERE id=?',(json.dumps(slots),bid))
        return slots[pending[0]]

    def expire_colab_leases(self, db, now=None):
        """Turn abandoned remote work into review instead of silently retrying it."""
        now=now or datetime.now()
        for stale in db.execute("SELECT batch,status,updated FROM colab_remote_tasks WHERE status IN ('claimed','prepared') AND lease_token!=''").fetchall():
            try:age=now-datetime.fromisoformat(stale['updated'])
            except (TypeError,ValueError):age=timedelta(days=2)
            limit=timedelta(hours=1) if stale['status']=='claimed' else timedelta(days=1)
            if age<=limit:continue
            if stale['status']=='claimed':
                db.execute("UPDATE items SET status='Conferir resultado' WHERE batch=?",(stale['batch'],))
                db.execute("UPDATE batches SET status='Confira resultado no Colab' WHERE id=?",(stale['batch'],))
                db.execute("UPDATE colab_remote_tasks SET status='review',lease_token='',updated=?,error='Worker expirou; confira o resultado antes de tentar novamente.' WHERE batch=?",(now.isoformat(timespec='seconds'),stale['batch']))
            else:
                db.execute("UPDATE colab_remote_tasks SET lease_token='',updated=? WHERE batch=?",(now.isoformat(timespec='seconds'),stale['batch']))

    def dispatch_waiting(self):
        """Fill free publication slots with explicitly queued, untouched batches."""
        with self.lock:
            if self.stopping or (self.task_control and self.task_control.tasks_paused):
                return
            with self.db() as db:
                self.expire_colab_leases(db)
                entries=self.running_entries(db)
                occupied={r['account'] for r in entries}
                occupied.update(r['account'] for r in db.execute("SELECT DISTINCT b.account FROM colab_remote_tasks t JOIN batches b ON b.id=t.batch WHERE t.status IN ('claimed','prepared') AND t.lease_token!=''").fetchall())
                available=max(0,self.max_parallel-len(occupied))
                candidates=db.execute("SELECT id,account,publish_at,publish_mode FROM batches WHERE status='Aguardando vaga' AND id NOT IN (SELECT batch FROM colab_remote_tasks) ORDER BY rowid").fetchall()
            for row in candidates:
                if available<=0:break
                # Immediate publishing uses a browser too. Keep it queued while
                # another Studio task owns the local browser/automation slot,
                # instead of rejecting the user's request before it is saved.
                if row['publish_mode']=='now' and self.task_control and getattr(self.task_control,'busy',False):
                    continue
                if row['account'] in occupied:continue
                with self.db() as db:
                    pending=db.execute("SELECT count(*) FROM items WHERE batch=? AND status='Na fila'",(row['id'],)).fetchone()[0]
                if not pending:continue
                if row['publish_mode']=='scheduled':
                    try:
                        # Reuse the dates already selected for this saved batch.
                        # Do not start a second mLabs browser just to refresh its calendar.
                        with self.db() as db:self.refresh_expired_schedule(db,row['id'])
                    except (TypeError,ValueError):continue
                try:self.start(row['id'])
                except (ValueError,OSError):continue
                occupied.add(row['account']);available-=1

    def set_tasks_paused(self, paused):
        """Pause active workers at their next verified browser checkpoint."""
        with self.lock, self.db() as db:
            if paused:
                for entry in self.running_entries(db):
                    row=db.execute('SELECT command FROM controls WHERE batch=?',(entry['batch'],)).fetchone()
                    if not row:
                        db.execute('INSERT INTO controls(batch,command) VALUES(?,?)',(entry['batch'],'pause'))
                        self.global_paused_batches.add(entry['batch'])
            else:
                for batch_id in self.global_paused_batches:
                    db.execute("DELETE FROM controls WHERE batch=? AND command='pause'",(batch_id,))
                self.global_paused_batches.clear()
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('global_pause_batches',?)",
                       (json.dumps(sorted(self.global_paused_batches)),))
        if not paused:
            self.dispatch_waiting()

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.file, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:yield conn
        finally:conn.close()

    def accounts(self, profiles=None):
        if self.profile_provider:
            profiles=profiles if profiles is not None else self.profile_provider()
            return [dict(id=p['id'],name=p['handle']) for p in profiles if not p.get('archived')]
        if not SCRIPT.exists():
            return []
        data = json.loads((SCRIPT.parent/'accounts.json').read_text(encoding='utf-8-sig'))
        records = data.get('accounts', []) if isinstance(data, dict) else data
        # Only display names and opaque identifiers cross the local API.
        return [dict(id=hashlib.sha256((a.get('name','')+'\0'+a.get('email','')).encode()).hexdigest(), name=a.get('name','Conta')) for a in records]

    def binding(self, profile):
        if self.profile_provider:
            if profile not in {a['id'] for a in self.accounts()}:
                raise ValueError('Escolha um perfil ativo no Editor.')
            return profile
        with self.db() as db:
            row=db.execute('SELECT account FROM links WHERE profile=?',(profile,)).fetchone()
        if not row or row['account'] not in {a['id'] for a in self.accounts()}:
            raise ValueError('Escolha e salve a conta mLabs deste perfil.')
        return row['account']

    def mark_access(self, db, account, status, message='', expires_on='', success=False):
        now=datetime.now().isoformat(timespec='seconds')
        prior=db.execute('SELECT last_ok_at,expires_on FROM access_state WHERE account=?',(account,)).fetchone()
        last_ok=now if success else (prior['last_ok_at'] if prior else '')
        # A successful login check has no subscription date of its own; keep
        # the date the user recorded. Replacing the mLabs session must clear it.
        expiry=expires_on or ('' if status=='reconnect' else (prior['expires_on'] if prior else ''))
        db.execute(
            '''INSERT INTO access_state(account,status,updated_at,message,expires_on,last_ok_at)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(account) DO UPDATE SET
                 status=excluded.status,updated_at=excluded.updated_at,message=excluded.message,
                 expires_on=excluded.expires_on,last_ok_at=excluded.last_ok_at''',
            (account,status,now,message,expiry,last_ok),
        )

    def access_status_by_handle(self, db, profiles=None, include_archived=False):
        out={}
        profiles=profiles if profiles is not None else (self.profile_provider() if self.profile_provider else [])
        active=[p for p in profiles if (include_archived or not p.get('archived')) and p.get('id')]
        accounts=[p['id'] for p in active]
        if not accounts:return out
        slots=','.join('?' for _ in accounts)
        saved={row['account']:dict(row) for row in db.execute(
            f'SELECT * FROM access_state WHERE account IN ({slots})',accounts
        ).fetchall()}
        successful={row['account'] for row in db.execute(
            f'''SELECT DISTINCT b.account FROM items i JOIN batches b ON b.id=i.batch
                WHERE b.account IN ({slots})
                  AND (i.status LIKE 'Agendado na mLabs%' OR i.status LIKE 'Enviado para publicação na mLabs%')''',accounts
        ).fetchall()}
        for profile in active:
            account=profile['id'];handle=profile.get('handle') or ''
            row=saved.get(account)
            if row:
                out[handle]={**row,'profile_id':account,'platform':profile.get('platform') or 'instagram'}
            else:
                success=account in successful
                out[handle]=dict(
                    account=account,
                    profile_id=account,
                    platform=profile.get('platform') or 'instagram',
                    status='active' if success else 'unknown',
                    updated_at='',
                    message='Acesso já publicou/agendou pelo Studio.' if success else 'Acesso ainda não verificado.',
                    expires_on='',
                    last_ok_at='',
                )
        return out

    def save_access_expiry(self, profile_id, expires_on):
        """Store the mLabs subscription expiry against one Studio profile only."""
        account=self.binding(profile_id)
        value=str(expires_on or '').strip()
        if value:
            try:
                parsed=datetime.strptime(value,'%Y-%m-%d')
            except ValueError:
                raise ValueError('Informe uma data de validade válida.')
            if parsed.strftime('%Y-%m-%d')!=value:
                raise ValueError('Informe uma data de validade válida.')
        now=datetime.now().isoformat(timespec='seconds')
        with self.lock,self.db() as db:
            prior=db.execute(
                'SELECT status,message,last_ok_at FROM access_state WHERE account=?',(account,)
            ).fetchone()
            status=prior['status'] if prior else 'unknown'
            message=prior['message'] if prior else 'Validade registrada manualmente para este perfil.'
            last_ok=prior['last_ok_at'] if prior else ''
            db.execute(
                '''INSERT INTO access_state(account,status,updated_at,message,expires_on,last_ok_at)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(account) DO UPDATE SET
                     updated_at=excluded.updated_at,expires_on=excluded.expires_on''',
                (account,status,now,message,value,last_ok),
            )
        return dict(ok=True,profile=profile_id,expires_on=value,updated_at=now)

    def access_block_reason(self, db, account, today=None):
        row=db.execute('SELECT status,message,expires_on FROM access_state WHERE account=?',(account,)).fetchone()
        if not row:return ''
        today=today or datetime.now().date()
        expiry=None
        if row['expires_on']:
            try:
                expiry=datetime.strptime(row['expires_on'],'%Y-%m-%d').date()
            except (TypeError,ValueError):
                expiry=None
            if expiry and expiry<today:
                return f'A validade mLabs deste perfil expirou em {expiry.strftime("%d/%m/%Y")}. Confira a renovação na mLabs antes de continuar.'
        if row['status']=='expired':
            message=str(row['message'] or '')
            social_networks_expired=('redes sociais' in message.casefold() and 'expirad' in message.casefold())
            # The subscription date is valid through the stated day. Older worker runs
            # may have stored "expired" immediately after seeing an upcoming expiry notice.
            if expiry and expiry>=today and not social_networks_expired:
                return ''
            return row['message'] or 'Acesso mLabs expirado · troque o acesso antes de continuar.'
        if row['status']=='reconnect':
            return 'Troque o acesso mLabs e valide a nova sessão antes de continuar.'
        if row['status']=='login_required':
            return row['message'] or 'Faça login novamente na mLabs antes de continuar.'
        return ''

    def open_review(self, profile_id):
        """Open the same saved Chrome profile used by this mLabs account."""
        account=self.binding(profile_id)
        browser=next((path for path in CHROME_CANDIDATES if path.is_file()),None)
        if browser is None:
            found=shutil.which('chrome')
            browser=Path(found) if found else None
        if browser is None:raise ValueError('Google Chrome não foi encontrado neste computador.')
        directory=self.root/('chrome_'+account)
        if directory.resolve().parent!=self.root.resolve():raise ValueError('Perfil do navegador inválido.')
        directory.mkdir(parents=True,exist_ok=True)
        # Open all three login pages in tabs of this account's existing Chrome profile.
        # One launch keeps mLabs, Outlook and Instagram isolated per Studio account.
        subprocess.Popen([str(browser),'--new-window','--no-first-run',
                          '--user-data-dir='+str(directory),
                          'https://publish.mlabs.io/',
                          'https://login.live.com/',
                          'https://www.instagram.com/'],
                         cwd=self.root,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return dict(opened=True)

    def rotate_access(self, profile_id):
        """Start a fresh saved Chrome session for this profile without deleting the old one."""
        account=self.binding(profile_id)
        with self.lock,self.db() as db:
            if self.account_running(db,account):
                raise ValueError('Pare a automação desta conta antes de trocar o acesso mLabs.')
            stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
            source=self.root/('chrome_'+account)
            if source.exists():
                backups=self.root/'access_backups'
                backups.mkdir(exist_ok=True)
                target=backups/(source.name+'_'+stamp)
                try:
                    source.rename(target)
                except OSError:
                    raise ValueError('Feche a janela da mLabs desta conta e tente trocar o acesso novamente.')
            for name in ('validated_'+account+'.txt','signature_'+account+'.txt'):
                (self.root/name).unlink(missing_ok=True)

            # Preserve future posts already committed through the old access.
            # They still occupy the Instagram calendar after we start a fresh mLabs session.
            today=datetime.now().date().isoformat()
            existing_legacy={
                row['day']:int(row['count'] or 0)
                for row in db.execute('SELECT day,count FROM legacy_schedule WHERE account=?',(account,)).fetchall()
                if row['day']>=today
            }
            external_rows=db.execute(
                'SELECT day,count FROM external_schedule WHERE account=? AND day>=?',
                (account,today),
            ).fetchall()
            snapshot={row['day']:int(row['count'] or 0) for row in external_rows if int(row['count'] or 0)>0}
            if not snapshot:
                confirmed={}
                rows=db.execute("SELECT id,publish_at FROM batches WHERE account=? AND publish_mode='scheduled'",(account,)).fetchall()
                for batch in rows:
                    try:slots=json.loads(batch['publish_at'] or '[]')
                    except (TypeError,ValueError):continue
                    items=db.execute('SELECT status FROM items WHERE batch=? ORDER BY rowid',(batch['id'],)).fetchall()
                    for index,value in enumerate(slots if isinstance(slots,list) else []):
                        if not isinstance(value,str) or len(value)<10 or value[:10]<today:continue
                        low=str(items[index]['status'] if index<len(items) else '').lower()
                        if 'agendado na mlabs' in low or 'conferido por você' in low:
                            confirmed[value[:10]]=confirmed.get(value[:10],0)+1
                for day,count in confirmed.items():
                    snapshot[day]=max(0,count-existing_legacy.get(day,0))
            for day,count in snapshot.items():
                if count<=0:continue
                total=existing_legacy.get(day,0)+count
                db.execute('INSERT OR REPLACE INTO legacy_schedule(account,day,count) VALUES(?,?,?)',(account,day,total))

            db.execute('DELETE FROM external_schedule WHERE account=?',(account,))
            db.execute('DELETE FROM external_sync WHERE account=?',(account,))
            db.execute(
                '''UPDATE batches SET status='Pausado: aguardando novo acesso mLabs'
                   WHERE account=? AND id IN (
                     SELECT DISTINCT batch FROM items WHERE status='Na fila'
                   )''',(account,)
            )
            self.mark_access(
                db,account,'reconnect',
                'Novo acesso solicitado. Faça login em um acesso mLabs válido e conecte o Instagram deste perfil.',
                expires_on='',
            )
        opened=self.open_review(profile_id)
        return dict(ok=True,account=account,opened=bool(opened.get('opened')),backup=True)

    def verify_access(self, profile_id, months=3):
        """Validate login/calendar after a manual access switch and recalculate pending slots."""
        account=self.binding(profile_id)
        result=self.sync_calendar(profile_id,months)
        with self.lock,self.db() as db:
            self.mark_access(
                db,account,'connected',
                'Login e calendário da mLabs verificados. Pronto para retomar os Reels pendentes.',
                expires_on='',
            )
            pending=db.execute(
                '''SELECT DISTINCT b.id FROM batches b JOIN items i ON i.batch=b.id
                   WHERE b.account=? AND i.status='Na fila' ORDER BY b.rowid''',(account,)
            ).fetchall()
            recalculated=[]
            for row in pending:
                try:
                    next_slot=self.refresh_expired_schedule(db,row['id'])
                    if next_slot:recalculated.append(next_slot)
                except ValueError:
                    continue
                db.execute(
                    """UPDATE batches SET status='Pausado: acesso atualizado · retomar pendentes'
                       WHERE id=? AND status LIKE 'Pausado:%'""",(row['id'],)
                )
        result.update(ok=True,status='connected',recalculated=len(recalculated))
        return result

    def sync_calendar(self, profile_id, months=3, cancel_event=None, cancel_file=None):
        """Read the real mLabs calendar for the linked account using its saved browser session."""
        if cancel_event and cancel_event.is_set():
            raise CalendarSyncCancelled()
        account=self.binding(profile_id)
        with self.lock,self.db() as db:
            if self.account_running(db,account):
                raise ValueError('Esta conta mLabs está publicando. A sincronização aguardará o envio terminar.')
            future=self.calendar_sync_futures.get(account)
            owner=future is None
            if owner:
                future=Future()
                self.calendar_sync_futures[account]=future
                self.calendar_sync_accounts.add(account)
        if not owner:
            while True:
                if cancel_event and cancel_event.is_set():
                    raise CalendarSyncCancelled()
                try:
                    return future.result(timeout=.25 if cancel_event else 100)
                except FutureTimeoutError:
                    if not cancel_event:
                        raise ValueError('A sincronização da agenda mLabs demorou demais.')
        try:
            result=self._sync_calendar_account(account,months,cancel_file=cancel_file)
            future.set_result(result)
            return result
        except Exception as error:
            future.set_exception(error)
            raise
        finally:
            with self.lock:
                self.calendar_sync_accounts.discard(account)
                if self.calendar_sync_futures.get(account) is future:
                    self.calendar_sync_futures.pop(account,None)

    def _sync_calendar_account(self, account, months=3, cancel_file=None):
        # The worker is part of the installed Studio code, while self.root is
        # the selected data directory. In isolated instances (for example the
        # 8766 test profile) those paths are intentionally different.
        worker=Path(__file__).resolve().with_name('wallace_mlabs_sync.py')
        if not worker.is_file():
            raise ValueError('Sincronizador da agenda mLabs não foi encontrado.')
        command=[
            sys.executable,str(worker),
            '--root',str(self.root.parent),
            '--account',account,
            '--months',str(max(1,min(6,int(months or 3)))),
        ]
        if cancel_file:
            command.extend(['--cancel-file',str(cancel_file)])
        try:
            result=subprocess.run(
                command,capture_output=True,text=True,encoding='utf-8',
                errors='replace',timeout=90,
                env={**os.environ,'PYTHONIOENCODING':'utf-8'},
            )
        except subprocess.TimeoutExpired:
            error='A sincronização da agenda mLabs demorou demais.'
            with self.lock,self.db() as db:
                db.execute(
                    'INSERT OR REPLACE INTO external_sync(account,synced_at,start_day,end_day,months,status,error) VALUES(?,?,?,?,?,?,?)',
                    (account,datetime.now().isoformat(timespec='seconds'),'','','[]','error',error),
                )
                self._calendar_state_cache=None
                self._calendar_state_cache_at=0.0
            raise ValueError(error)
        payload=None
        output_lines=(result.stdout or '').splitlines()
        error_lines=(result.stderr or '').splitlines()
        for line in reversed(output_lines+error_lines):
            line=line.strip()
            if not line:continue
            try:
                candidate=json.loads(line)
            except Exception:
                continue
            if isinstance(candidate,dict):
                payload=candidate
                break
        if payload and payload.get('cancelled'):
            raise CalendarSyncCancelled()
        if result.returncode or not payload or not payload.get('ok'):
            error=(payload or {}).get('error') or (result.stderr or '').strip()[-400:] or 'Não foi possível ler a agenda real da mLabs.'
            with self.lock,self.db() as db:
                db.execute(
                    'INSERT OR REPLACE INTO external_sync(account,synced_at,start_day,end_day,months,status,error) VALUES(?,?,?,?,?,?,?)',
                    (account,datetime.now().isoformat(timespec='seconds'),'','','[]','error',error),
                )
                if 'sessão' in error.lower() or 'login' in error.lower():
                    current=db.execute('SELECT status FROM access_state WHERE account=?',(account,)).fetchone()
                    if not current or current['status']!='expired':
                        self.mark_access(db,account,'login_required',error)
                self._calendar_state_cache=None
                self._calendar_state_cache_at=0.0
            raise ValueError(error)
        synced_at=payload.get('synced_at') or datetime.now().isoformat(timespec='seconds')
        days=payload.get('days') if isinstance(payload.get('days'),dict) else {}
        with self.lock,self.db() as db:
            db.execute('DELETE FROM external_schedule WHERE account=?',(account,))
            rows=[]
            for day,info in days.items():
                if not isinstance(day,str) or len(day)!=10:
                    continue
                count=max(0,int((info or {}).get('count',0)))
                times=(info or {}).get('times',[])
                rows.append((account,day,count,json.dumps(times if isinstance(times,list) else []),synced_at))
            if rows:
                db.executemany(
                    'INSERT OR REPLACE INTO external_schedule(account,day,count,times,synced_at) VALUES(?,?,?,?,?)',
                    rows,
                )
            db.execute(
                'INSERT OR REPLACE INTO external_sync(account,synced_at,start_day,end_day,months,status,error) VALUES(?,?,?,?,?,?,?)',
                (
                    account,synced_at,payload.get('start_day',''),payload.get('end_day',''),
                    json.dumps(payload.get('months',[]),ensure_ascii=False),'ok','',
                ),
            )
            current=db.execute('SELECT status FROM access_state WHERE account=?',(account,)).fetchone()
            if not current or current['status'] in ('unknown','login_required','reconnect'):
                self.mark_access(
                    db,account,'connected',
                    'Login e calendário da mLabs verificados.',
                )
            self._calendar_state_cache=None
            self._calendar_state_cache_at=0.0
        return dict(
            ok=True,
            account=account,
            synced_at=synced_at,
            start_day=payload.get('start_day',''),
            end_day=payload.get('end_day',''),
            months=payload.get('months',[]),
            days=len(days),
        )

    def sync_all_snapshot(self):
        with self.lock:
            state=dict(self.sync_all_state)
            state['active_profiles']=[dict(item) for item in state.get('active_profiles',[])]
            state['errors']=[dict(item) for item in state.get('errors',[])]
            return state

    def stop_sync_all(self):
        """Request a cooperative stop, allowing active browser contexts to close cleanly."""
        with self.lock:
            if not self.sync_all_state.get('running'):
                return self.sync_all_snapshot()
            event=self.sync_all_cancel_event
            marker=self.sync_all_cancel_file
            self.sync_all_state['cancel_requested']=True
            if marker:
                try:
                    marker.touch(exist_ok=True)
                except OSError as error:
                    self.sync_all_state['cancel_error']=str(error)
                    self.sync_all_state['cancel_requested']=False
                    raise ValueError('O Studio não conseguiu gravar o sinal para parar a sincronização.') from error
            if event:
                event.set()
            return self.sync_all_snapshot()

    def maybe_start_calendar_auto_sync(self, profiles=None):
        """Compatibility endpoint: calendar sync is deliberately manual-only."""
        return self.sync_all_snapshot()

    def start_calendar_auto_sync(self):
        """Legacy no-op; users start a sync from the Calendar screen."""
        self.stop_calendar_auto_sync()
        return False

    def stop_calendar_auto_sync(self):
        self.calendar_auto_sync_stop.set()

    def start_sync_all(self, months=3, profiles=None, automatic=False):
        profiles=[p for p in (profiles if profiles is not None else (self.profile_provider() if self.profile_provider else [])) if not p.get('archived')]
        if not profiles:
            raise ValueError('Não há perfis ativos para sincronizar.')
        with self.lock:
            if self.sync_all_state.get('running'):
                raise ValueError('A sincronização de todos os perfis já está em andamento.')
            if self.calendar_sync_accounts:
                raise ValueError('Aguarde a sincronização individual atual terminar.')
            cancel_event=threading.Event()
            cancel_file=self.root/('calendar-sync-cancel-'+uuid.uuid4().hex+'.flag')
            self.sync_all_state=dict(
                running=True,total=len(profiles),completed=0,succeeded=0,failed=0,
                active_profiles=[],errors=[],automatic=bool(automatic),
                cancel_requested=False,cancelled=False,remaining=0,
            )
            self.sync_all_cancel_event=cancel_event
            self.sync_all_cancel_file=cancel_file
        months=max(1,min(6,int(months or 3)))

        def sync_one(profile):
            profile_id=profile['id']
            handle=profile.get('handle') or profile.get('name') or 'Perfil'
            if cancel_event.is_set():
                return dict(handle=handle,ok=False,cancelled=True)
            with self.lock:
                self.sync_all_state['active_profiles'].append(dict(handle=handle,waiting=False))
            try:
                while True:
                    if cancel_event.is_set():
                        raise CalendarSyncCancelled()
                    try:
                        return dict(handle=handle,ok=True,result=self.sync_calendar(
                            profile_id,months,cancel_event=cancel_event,cancel_file=cancel_file,
                        ))
                    except CalendarSyncCancelled:
                        return dict(handle=handle,ok=False,cancelled=True)
                    except ValueError as error:
                        if 'está publicando' not in str(error).lower():
                            raise
                        with self.lock:
                            for item in self.sync_all_state['active_profiles']:
                                if item['handle']==handle:
                                    item['waiting']=True
                        cancel_event.wait(3)
                        if cancel_event.is_set():
                            raise CalendarSyncCancelled()
            except CalendarSyncCancelled:
                return dict(handle=handle,ok=False,cancelled=True)
            except Exception as error:
                return dict(handle=handle,ok=False,error=str(error).split('?')[0][:300])
            finally:
                with self.lock:
                    self.sync_all_state['active_profiles']=[
                        item for item in self.sync_all_state['active_profiles'] if item['handle']!=handle
                    ]

        def run():
            # Automatic refreshes run one headless Chrome profile at a time to
            # avoid a CPU/RAM spike while the Studio is rendering or publishing.
            # Keep the faster parallel pool for an explicit manual full sync.
            workers=min(CALENDAR_AUTO_MAX_WORKERS if automatic else 6,len(profiles))
            try:
                with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='mlabs-calendar-sync') as pool:
                    futures=[pool.submit(sync_one,profile) for profile in profiles]
                    for future in as_completed(futures):
                        result=future.result()
                        with self.lock:
                            if result.get('cancelled'):
                                continue
                            self.sync_all_state['completed']+=1
                            if result['ok']:
                                self.sync_all_state['succeeded']+=1
                            else:
                                self.sync_all_state['failed']+=1
                                if len(self.sync_all_state['errors'])<20:
                                    self.sync_all_state['errors'].append(dict(handle=result['handle'],error=result['error']))
            finally:
                with self.lock:
                    cancelled=bool(self.sync_all_state.get('cancel_requested') and self.sync_all_state['completed']<self.sync_all_state['total'])
                    self.sync_all_state['cancelled']=cancelled
                    self.sync_all_state['remaining']=max(0,self.sync_all_state['total']-self.sync_all_state['completed']) if cancelled else 0
                    self.sync_all_state['running']=False
                    self.sync_all_state['active_profiles']=[]
                    self.sync_all_cancel_event=None
                    self.sync_all_cancel_file=None
                    try:
                        cancel_file.unlink(missing_ok=True)
                    except OSError:
                        pass

        threading.Thread(target=run,daemon=True,name='wallace-mlabs-sync-all').start()
        return self.sync_all_snapshot()

    def sync_status_by_handle(self, db, profiles=None):
        out={}
        if self.profile_provider:
            profiles=profiles if profiles is not None else self.profile_provider()
            active=[p for p in profiles if not p.get('archived') and p.get('id')]
            accounts=[p['id'] for p in active]
            if accounts:
                slots=','.join('?' for _ in accounts)
                rows={row['account']:dict(row) for row in db.execute(
                    f'SELECT * FROM external_sync WHERE account IN ({slots})',accounts
                ).fetchall()}
                for profile in active:
                    meta=rows.get(profile['id'])
                    if meta:out[profile.get('handle') or '']=meta
            return out
        for row in db.execute('SELECT profile,account FROM links').fetchall():
            meta=db.execute('SELECT * FROM external_sync WHERE account=?',(row['account'],)).fetchone()
            if meta:
                out[row['profile']]=dict(meta)
        return out

    def availability_by_handle(self, db, profiles=None):
        """Return occupancy per profile using real mLabs as source of truth when synced."""
        if self.profile_provider:
            profiles=profiles if profiles is not None else self.profile_provider()
            active=[p for p in profiles if not p.get('archived') and p.get('id')]
            by_account={p['id']:p.get('handle') or '' for p in active}
            accounts=list(by_account)
            usage={handle:{} for handle in by_account.values()}
            if not accounts:return usage
            slots=','.join('?' for _ in accounts)
            local_all={account:{} for account in accounts}
            local_pending={account:{} for account in accounts}
            batches=db.execute(
                f'''SELECT b.id,b.account,b.status,b.publish_at,i.status AS item_status
                    FROM batches b LEFT JOIN items i ON i.batch=b.id
                    WHERE b.account IN ({slots}) AND b.publish_mode='scheduled'
                    ORDER BY b.rowid,i.rowid''',accounts
            ).fetchall()
            current_id=None;current=None;item_statuses=[]
            def add_batch(batch,statuses):
                if not batch or str(batch['status'] or '').lower()=='falhou':return
                try:scheduled=json.loads(batch['publish_at'] or '[]')
                except (TypeError,ValueError):return
                if not isinstance(scheduled,list):return
                account=batch['account']
                for index,value in enumerate(scheduled):
                    if not isinstance(value,str) or len(value)<10:continue
                    item_status=str(statuses[index] if index<len(statuses) else batch['status'] or '')
                    low=item_status.lower()
                    if low=='falhou':continue
                    day=value[:10]
                    local_all[account][day]=local_all[account].get(day,0)+1
                    if 'agendado na mlabs' not in low and 'conferido por você' not in low:
                        local_pending[account][day]=local_pending[account].get(day,0)+1
            for row in batches:
                if current_id is not None and row['id']!=current_id:
                    add_batch(current,item_statuses)
                    item_statuses=[]
                if row['id']!=current_id:
                    current_id=row['id'];current=row
                if row['item_status'] is not None:item_statuses.append(row['item_status'])
            add_batch(current,item_statuses)

            sync={row['account']:dict(row) for row in db.execute(
                f'SELECT account,status,start_day,end_day FROM external_sync WHERE account IN ({slots})',accounts
            ).fetchall()}
            external={account:{} for account in accounts}
            for row in db.execute(
                f'SELECT account,day,count FROM external_schedule WHERE account IN ({slots}) AND count>0',accounts
            ).fetchall():
                external[row['account']][row['day']]=int(row['count'] or 0)
            today=datetime.now().date().isoformat()
            legacy={account:{} for account in accounts}
            for row in db.execute(
                f'SELECT account,day,count FROM legacy_schedule WHERE account IN ({slots}) AND day>=?',(*accounts,today)
            ).fetchall():
                legacy[row['account']][row['day']]=int(row['count'] or 0)

            for account,handle in by_account.items():
                meta=sync.get(account)
                counts=dict(local_all[account])
                if meta and meta.get('status')=='ok':
                    start_day=meta.get('start_day') or '';end_day=meta.get('end_day') or ''
                    for day in set(local_all[account])|set(external[account]):
                        if start_day and end_day and start_day<=day<=end_day:
                            total=external[account].get(day,0)+local_pending[account].get(day,0)
                            if total:counts[day]=total
                            else:counts.pop(day,None)
                    for day,count in legacy[account].items():
                        if start_day and end_day and start_day<=day<=end_day:
                            counts[day]=counts.get(day,0)+count
                usage[handle]={day:count for day,count in counts.items() if day>=today and count>0}
            return usage

        usage={}
        batches=db.execute(
            "SELECT id,handle,status,publish_at FROM batches WHERE publish_mode='scheduled'"
        ).fetchall()
        for batch in batches:
            if str(batch['status']).lower()=='falhou':
                continue
            handle=batch['handle'] or ''
            try:
                slots=json.loads(batch['publish_at'] or '[]')
            except (TypeError,ValueError):
                continue
            items=db.execute('SELECT status FROM items WHERE batch=? ORDER BY rowid',(batch['id'],)).fetchall()
            for index,value in enumerate(slots if isinstance(slots,list) else []):
                if not isinstance(value,str) or len(value)<10:
                    continue
                if index<len(items) and str(items[index]['status']).lower()=='falhou':
                    continue
                day=value[:10]
                days=usage.setdefault(handle,{})
                days[day]=days.get(day,0)+1
        return usage

    def calendar_fresh(self, account, max_age_seconds=CALENDAR_FRESH_SECONDS):
        with self.db() as db:
            row=db.execute('SELECT synced_at,status FROM external_sync WHERE account=?',(account,)).fetchone()
        if not row or row['status']!='ok' or not row['synced_at']:
            return False
        try:
            synced=datetime.fromisoformat(row['synced_at'])
        except (TypeError,ValueError):
            return False
        return (datetime.now()-synced).total_seconds() <= max_age_seconds

    def ensure_calendar_fresh(self, profile_id, max_age_seconds=CALENDAR_FRESH_SECONDS, months=3, minutes=None):
        """Keep one source of truth for calendar freshness across UI, queue and GO."""
        if minutes is not None:
            max_age_seconds=max(60,int(minutes)*60)
        account=self.binding(profile_id)
        if self.calendar_fresh(account,max_age_seconds):
            return dict(ok=True,fresh=True,account=account,skipped=True)
        with self.db() as db:
            previous=db.execute('SELECT synced_at,status,error FROM external_sync WHERE account=?',(account,)).fetchone()
        if previous and previous['status']=='error' and previous['synced_at']:
            try:
                age=(datetime.now()-datetime.fromisoformat(previous['synced_at'])).total_seconds()
            except (TypeError,ValueError):
                age=CALENDAR_ERROR_BACKOFF_SECONDS
            if 0<=age<CALENDAR_ERROR_BACKOFF_SECONDS:
                raise ValueError(previous['error'] or 'A última conferência da mLabs falhou. Tente sincronizar novamente em alguns minutos.')
        result=self.sync_calendar(profile_id,months)
        result['fresh']=True
        return result

    def external_calendar_by_handle(self, db):
        out=[]
        if not self.profile_provider:
            return out
        for profile in self.profile_provider():
            if profile.get('archived'):
                continue
            account=profile.get('id')
            handle=profile.get('handle') or ''
            meta=db.execute('SELECT status,start_day,end_day FROM external_sync WHERE account=?',(account,)).fetchone()
            if not meta or meta['status']!='ok' or not meta['start_day'] or not meta['end_day']:
                continue
            for row in db.execute(
                'SELECT day,count,times,synced_at FROM external_schedule WHERE account=? ORDER BY day',
                (account,),
            ).fetchall():
                if not meta['start_day']<=row['day']<=meta['end_day']:
                    continue
                try:
                    times=json.loads(row['times'] or '[]')
                except (TypeError,ValueError):
                    times=[]
                out.append(dict(
                    handle=handle,
                    day=row['day'],
                    count=int(row['count'] or 0),
                    times=times if isinstance(times,list) else [],
                    synced_at=row['synced_at'] or '',
                ))
        return out

    def state(self):
        profiles=[p for p in (self.profile_provider() if self.profile_provider else []) if not p.get('archived')]
        # Reads call running_entries(), which also reconciles stale worker rows.
        # Serialize that cleanup with this instance's normal queue writes.
        with self.lock,self.db() as db:
            batches=[dict(r) for r in db.execute('SELECT * FROM batches ORDER BY rowid DESC LIMIT 20')]
            remote_map={r['batch']:r for r in db.execute('SELECT batch,status,lease_token FROM colab_remote_tasks').fetchall()}
            batch_ids=[b['id'] for b in batches]
            item_map={bid:[] for bid in batch_ids}
            if batch_ids:
                slots=','.join('?' for _ in batch_ids)
                for row in db.execute(
                    f'SELECT batch,id,path,status FROM items WHERE batch IN ({slots}) ORDER BY rowid',batch_ids
                ).fetchall():
                    item_map.setdefault(row['batch'],[]).append(dict(id=row['id'],name=Path(row['path']).name,status=row['status']))
            for batch in batches:
                remote=remote_map.get(batch['id'])
                batch['remote_executor']=bool(remote)
                batch['remote_active']=bool(remote and remote['lease_token'])
                batch['remote_status']=remote['status'] if remote else ''
                batch['items']=item_map.get(batch['id'],[])
            links=dict(db.execute('SELECT profile,account FROM links').fetchall())
            entries=self.running_entries(db)
            remote_active=db.execute("SELECT t.batch,b.account FROM colab_remote_tasks t JOIN batches b ON b.id=t.batch WHERE t.status IN ('claimed','prepared') AND t.lease_token!=''").fetchall()
            running_batches=[r['batch'] for r in entries]+[r['batch'] for r in remote_active if r['batch'] not in {x['batch'] for x in entries}]
            running_count=len(running_batches)
            schedule_usage=self.availability_by_handle(db,profiles)
            schedule_sync=self.sync_status_by_handle(db,profiles)
            access_status=self.access_status_by_handle(db,profiles)
            cover_row=db.execute("SELECT value FROM settings WHERE key='default_cover_path'").fetchone()
            caption_row=db.execute("SELECT value FROM settings WHERE key='default_caption'").fetchone()
            cover_path=''
            if cover_row and cover_row['value']:
                try:cover_path=self.validate_cover_path(cover_row['value'])
                except ValueError:db.execute("DELETE FROM settings WHERE key='default_cover_path'")
        return dict(
            accounts=self.accounts(profiles),
            links=links,
            batches=batches,
            running=bool(entries),
            running_count=running_count,
            running_batches=running_batches,
            max_parallel=self.max_parallel,
            schedule_usage=schedule_usage,
            schedule_sync=schedule_sync,
            access_status=access_status,
            automation_jobs=self.auto_pipeline_state(),
            default_caption=caption_row['value'] if caption_row else '',
            cover_path=cover_path,
            cover_url=f"/api/mlabs/cover/{Path(cover_path).name}" if cover_path else '',
            publisher_features=dict(cover_caption=True,caption_per_profile=True,daynight_schedule=True,five_slot_schedule=True,free_distribution=True,test_reels=True),
        )

    def activity_state(self):
        """Small status snapshot for the app-wide notification badge."""
        with self.lock,self.db() as db:
            batches=[dict(row) for row in db.execute(
                'SELECT id,handle,status FROM batches ORDER BY rowid DESC LIMIT 20'
            ).fetchall()]
            ids=[row['id'] for row in batches]
            item_map={bid:[] for bid in ids}
            if ids:
                slots=','.join('?' for _ in ids)
                for row in db.execute(
                    f'SELECT batch,status FROM items WHERE batch IN ({slots}) ORDER BY rowid',ids
                ).fetchall():
                    item_map.setdefault(row['batch'],[]).append(dict(status=row['status'] or ''))
            running=[row['batch'] for row in self.running_entries(db)]
            access_status=self.access_status_by_handle(db)
        for batch in batches:batch['items']=item_map.get(batch['id'],[])
        return dict(batches=batches,running_batches=running,access_status=access_status)

    def overview_state(self, profiles):
        """Build compact activity and the same verified future schedule used by Calendar."""
        active_profiles=[p for p in profiles if isinstance(p,dict) and not p.get('archived')]
        handle_by_account={str(p.get('id') or ''):str(p.get('handle') or '') for p in active_profiles}
        handle_by_account.pop('',None)
        account_by_handle={handle.casefold():account for account,handle in handle_by_account.items() if handle}
        today=datetime.now().date()
        today_key=today.isoformat()
        days=[(today+timedelta(days=offset)).isoformat() for offset in range(7)]
        tomorrow=days[1] if len(days)>1 else ''
        now=datetime.now()

        with self.lock,self.db() as db:
            batches=[dict(row) for row in db.execute(
                'SELECT id,handle,status,publish_at,publish_mode FROM batches ORDER BY rowid DESC LIMIT 20'
            ).fetchall()]
            batch_ids=[row['id'] for row in batches]
            item_map={bid:[] for bid in batch_ids}
            if batch_ids:
                slots=','.join('?' for _ in batch_ids)
                for row in db.execute(
                    f'SELECT batch,id,status FROM items WHERE batch IN ({slots}) ORDER BY rowid',batch_ids
                ).fetchall():
                    item_map.setdefault(row['batch'],[]).append(dict(id=row['id'],status=row['status'] or ''))
            running_batches=[row['batch'] for row in self.running_entries(db)]
            access_status=self.access_status_by_handle(db,active_profiles)

            sync_by_account={}
            if handle_by_account:
                account_ids=list(handle_by_account)
                slots=','.join('?' for _ in account_ids)
                sync_by_account={row['account']:dict(row) for row in db.execute(
                    f'SELECT account,status,synced_at,start_day,end_day,error FROM external_sync WHERE account IN ({slots})',
                    account_ids,
                ).fetchall()}
                expiry_by_account={row['account']:str(row['expires_on'] or '') for row in db.execute(
                    f'SELECT account,expires_on FROM access_state WHERE account IN ({slots})',
                    account_ids,
                ).fetchall()}
                external_rows=db.execute(
                    f'SELECT account,day FROM external_schedule WHERE count>0 AND day>=? AND account IN ({slots})',
                    [today_key,*account_ids],
                ).fetchall()
            else:
                expiry_by_account={}
                external_rows=[]

            scheduled=db.execute(
                'SELECT id,account,handle,status,publish_at FROM batches WHERE publish_mode=\'scheduled\' AND publish_at IS NOT NULL',
            ).fetchall()
            scheduled_ids=[row['id'] for row in scheduled]
            scheduled_items={bid:[] for bid in scheduled_ids}
            if scheduled_ids:
                slots=','.join('?' for _ in scheduled_ids)
                for row in db.execute(
                    f'SELECT batch,status FROM items WHERE batch IN ({slots}) ORDER BY rowid',scheduled_ids
                ).fetchall():
                    scheduled_items.setdefault(row['batch'],[]).append(row['status'] or '')

        confirmed=set()
        reserved=set()
        for row in external_rows:
            account=str(row['account'] or '')
            day=str(row['day'] or '')
            meta=sync_by_account.get(account,{})
            handle=handle_by_account.get(account,'')
            if not handle or day<today_key or meta.get('status')!='ok':
                continue
            if meta.get('start_day') and meta.get('end_day') and meta['start_day']<=day<=meta['end_day']:
                confirmed.add((day,handle))
                reserved.add((day,handle))

        for row in scheduled:
            try:
                publish_at=json.loads(row['publish_at'] or '[]')
            except (TypeError,ValueError):
                continue
            if not isinstance(publish_at,list) or str(row['status'] or '').strip().casefold() in ('falhou','cancelado','cancelada'):
                continue
            handle=str(row['handle'] or handle_by_account.get(str(row['account'] or ''),'') or '')
            if not handle:
                continue
            statuses=scheduled_items.get(row['id'],[])
            for index,slot in enumerate(publish_at):
                if not isinstance(slot,str) or len(slot)<10:
                    continue
                day=slot[:10]
                if day<today_key:
                    continue
                status=str(statuses[index] if index<len(statuses) else row['status'] or '').casefold()
                if status.strip() in ('falhou','cancelado','cancelada'):
                    continue
                reserved.add((day,handle))
                if 'agendado na mlabs' in status or 'conferido por você' in status:
                    confirmed.add((day,handle))

        schedule_sync={}
        for account,handle in handle_by_account.items():
            meta=sync_by_account.get(account,{})
            synced_at=str(meta.get('synced_at') or '')
            fresh=sync_is_fresh(meta,now)
            schedule_sync[handle]=dict(
                status=meta.get('status') or 'unknown',synced_at=synced_at,
                start_day=meta.get('start_day') or '',end_day=meta.get('end_day') or '',
                fresh=fresh,
                covers_tomorrow=bool(fresh and meta.get('start_day') and meta.get('end_day') and meta['start_day']<=tomorrow<=meta['end_day']),
                error=meta.get('error') or '',
            )

        return {
            'activity':{
                'batches':[dict(id=row['id'],handle=row['handle'] or '',status=row['status'] or '',items=item_map.get(row['id'],[])) for row in batches],
                'running_batches':running_batches,
                'access_status':access_status,
            },
            'calendar':{
                'profiles':[dict(
                    id=p.get('id') or '',name=p.get('name') or p.get('handle') or '',handle=p.get('handle') or '',
                    expires_on=expiry_by_account.get(str(p.get('id') or ''),''),
                ) for p in active_profiles],
                'confirmed_days':[dict(day=day,handle=handle) for day,handle in sorted(confirmed)],
                'reserved_days':[dict(day=day,handle=handle) for day,handle in sorted(reserved)],
                'schedule_sync':schedule_sync,
                'sync_all':self.sync_all_snapshot(),
                'replenishment_day':tomorrow,
            },
        }

    def validate_cover_path(self, value):
        if not value:
            return ''
        candidate=Path(str(value)).resolve()
        cover_dir=(self.root/'covers').resolve()
        if candidate.parent!=cover_dir or candidate.suffix.lower() not in ('.jpg','.jpeg') or not candidate.is_file():
            raise ValueError('A capa selecionada não está mais disponível. Escolha o PNG novamente.')
        return str(candidate)

    def cover_setting_key(self, account):
        digest=hashlib.sha256(str(account).encode('utf-8')).hexdigest()
        return f'profile_cover_{digest}'

    def caption_setting_key(self, account):
        digest=hashlib.sha256(str(account).encode('utf-8')).hexdigest()
        return f'profile_caption_{digest}'

    def schedule_preferences_key(self, account, network):
        digest=hashlib.sha256(f'{account}\0{network}'.encode('utf-8')).hexdigest()
        return f'profile_schedule_preferences_{digest}'

    def test_reels_setting_key(self, account):
        digest=hashlib.sha256(str(account).encode('utf-8')).hexdigest()
        return f'test_reels_available_{digest}'

    def test_reels_available(self, account, db=None):
        if db is None:
            with self.db() as conn:
                return self.test_reels_available(account,conn)
        row=db.execute('SELECT value FROM settings WHERE key=?',(self.test_reels_setting_key(account),)).fetchone()
        return bool(row and row['value']=='1')

    def caption_for_account(self, account, db=None):
        """Return the fixed caption for one account, with the old shared setting as fallback."""
        if db is None:
            with self.db() as conn:
                return self.caption_for_account(account,conn)
        row=db.execute('SELECT value FROM settings WHERE key=?',(self.caption_setting_key(account),)).fetchone()
        if row:
            return row['value'] or ''
        legacy=db.execute("SELECT value FROM settings WHERE key='default_caption'").fetchone()
        return legacy['value'] if legacy else ''

    def cover_for_account(self, account, db=None):
        """Return the fixed cover for one Studio account, then legacy shared fallback."""
        if db is None:
            with self.db() as conn:
                return self.cover_for_account(account,conn)
        key=self.cover_setting_key(account)
        row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        if row:
            value=row['value'] or ''
            if not value:
                return ''
            try:
                return self.validate_cover_path(value)
            except ValueError:
                db.execute('DELETE FROM settings WHERE key=?',(key,))
                return ''
        legacy=db.execute("SELECT value FROM settings WHERE key='default_cover_path'").fetchone()
        if not legacy or not legacy['value']:
            return ''
        try:
            return self.validate_cover_path(legacy['value'])
        except ValueError:
            db.execute("DELETE FROM settings WHERE key='default_cover_path'")
            return ''

    def calendar_state(self):
        """Calendar view: local Studio batches plus only in-range mLabs sync data."""
        with self.lock:
            if (self._calendar_state_cache is not None and
                    time.monotonic() - self._calendar_state_cache_at < 0.8):
                return self._calendar_state_cache
        profiles=[]
        handle_by_account={}
        network_by_account={}
        if self.profile_provider:
            for p in self.profile_provider():
                if p.get('archived'):continue
                handle=p.get('handle') or ''
                pid=p['id']
                network=p.get('platform') if p.get('platform') in ('instagram','facebook_page') else 'instagram'
                profiles.append(dict(id=pid,name=p.get('name') or handle or 'Perfil',handle=handle,created_at=p.get('created_at') or '',platform=network))
                handle_by_account[pid]=handle
                network_by_account[pid]=network

        with self.lock,self.db() as db:
            batches=[dict(r) for r in db.execute(
                'SELECT id,handle,status,publish_at,publish_mode,network FROM batches ORDER BY rowid DESC LIMIT 500'
            )]
            # Keep every local reservation that is still in the future even if it
            # is older than the recent activity window above. Overview uses the
            # complete future schedule, so Calendar must not silently drop these.
            today=datetime.now().date().isoformat()
            recent_ids={row['id'] for row in batches}
            for row in db.execute(
                "SELECT id,handle,status,publish_at,publish_mode,network FROM batches WHERE publish_mode='scheduled' AND publish_at IS NOT NULL ORDER BY rowid DESC"
            ).fetchall():
                if row['id'] in recent_ids:
                    continue
                try:
                    slots=json.loads(row['publish_at'] or '[]')
                except (TypeError,ValueError):
                    continue
                if isinstance(slots,list) and any(isinstance(slot,str) and len(slot)>=10 and slot[:10]>=today for slot in slots):
                    batches.append(dict(row))
                    recent_ids.add(row['id'])
            batch_ids=[b['id'] for b in batches]
            item_map={bid:[] for bid in batch_ids}
            if batch_ids:
                slots=','.join('?' for _ in batch_ids)
                for row in db.execute(
                    f'SELECT batch,id,status FROM items WHERE batch IN ({slots}) ORDER BY rowid',batch_ids
                ).fetchall():
                    item_map.setdefault(row['batch'],[]).append(dict(id=row['id'],status=row['status']))
            for batch in batches:batch['items']=item_map.get(batch['id'],[])
            entries=self.running_entries(db)
            running_batches=[r['batch'] for r in entries]
            access_status=self.access_status_by_handle(db,[
                dict(id=profile['id'],handle=profile['handle'],platform=profile['platform'])
                for profile in profiles
            ])
            external=[]
            for row in db.execute(
                "SELECT e.account,e.day,e.count,e.times,e.synced_at "
                "FROM external_schedule e JOIN external_sync s ON s.account=e.account "
                "WHERE e.count>0 AND s.status='ok' AND s.start_day!='' AND s.end_day!='' "
                "AND s.start_day<=e.day AND e.day<=s.end_day ORDER BY e.day,e.account"
            ).fetchall():
                handle=handle_by_account.get(row['account'])
                if not handle:continue
                try:times=json.loads(row['times'] or '[]')
                except (TypeError,ValueError):times=[]
                external.append(dict(
                    account=row['account'],
                    handle=handle,
                    network=network_by_account.get(row['account'],'instagram'),
                    day=row['day'],
                    count=int(row['count'] or 0),
                    times=times if isinstance(times,list) else [],
                    synced_at=row['synced_at'] or '',
                ))
            account_ids=list(handle_by_account)
            if account_ids:
                slots=','.join('?' for _ in account_ids)
                sync_by_account={row['account']:dict(row) for row in db.execute(
                    f'SELECT account,status,synced_at,start_day,end_day,error FROM external_sync WHERE account IN ({slots})',
                    account_ids,
                ).fetchall()}
            else:
                sync_by_account={}

        now=datetime.now()
        today_key=now.date().isoformat()
        tomorrow=(now.date()+timedelta(days=1)).isoformat()
        confirmed=set()
        reserved=set()
        for row in external:
            account=str(row.get('account') or '')
            day=str(row.get('day') or '')
            meta=sync_by_account.get(account,{})
            handle=str(row.get('handle') or '')
            if not handle or day<today_key or meta.get('status')!='ok':
                continue
            if meta.get('start_day') and meta.get('end_day') and meta['start_day']<=day<=meta['end_day']:
                confirmed.add((day,handle))
                reserved.add((day,handle))

        for batch in batches:
            if batch.get('publish_mode')!='scheduled' or not batch.get('publish_at'):
                continue
            if str(batch.get('status') or '').strip().casefold() in ('falhou','cancelado','cancelada'):
                continue
            handle=str(batch.get('handle') or '')
            if not handle:
                continue
            try:
                publish_at=json.loads(batch.get('publish_at') or '[]')
            except (TypeError,ValueError):
                continue
            if not isinstance(publish_at,list):
                continue
            statuses=[str(item.get('status') or '') for item in batch.get('items',[])]
            for index,slot in enumerate(publish_at):
                if not isinstance(slot,str) or len(slot)<10:
                    continue
                day=slot[:10]
                if day<today_key:
                    continue
                status=(statuses[index] if index<len(statuses) else str(batch.get('status') or '')).casefold()
                if status.strip() in ('falhou','cancelado','cancelada'):
                    continue
                reserved.add((day,handle))
                if 'agendado na mlabs' in status or 'conferido por você' in status:
                    confirmed.add((day,handle))

        schedule_sync={}
        for profile in profiles:
            account=str(profile.get('id') or '')
            handle=str(profile.get('handle') or '')
            meta=sync_by_account.get(account,{})
            fresh=sync_is_fresh(meta,now)
            schedule_sync[handle]=dict(
                status=meta.get('status') or 'unknown',
                synced_at=str(meta.get('synced_at') or ''),
                start_day=meta.get('start_day') or '',
                end_day=meta.get('end_day') or '',
                fresh=fresh,
                covers_tomorrow=bool(fresh and meta.get('start_day') and meta.get('end_day') and meta['start_day']<=tomorrow<=meta['end_day']),
                error=meta.get('error') or '',
            )

        result=dict(
            profiles=profiles,
            batches=batches,
            running_batches=running_batches,
            running_count=len(entries),
            max_parallel=self.max_parallel,
            external_schedule=[{key:value for key,value in row.items() if key!='account'} for row in external],
            schedule_sync=schedule_sync,
            access_status=access_status,
            confirmed_days=[dict(day=day,handle=handle) for day,handle in sorted(confirmed)],
            reserved_days=[dict(day=day,handle=handle) for day,handle in sorted(reserved)],
            sync_all=self.sync_all_snapshot(),
        )
        with self.lock:
            self._calendar_state_cache=result
            self._calendar_state_cache_at=time.monotonic()
        return result

    def _reserved_by_day(self, db, account, exclude_bid=None):
        """Merge actual mLabs occupancy with local items that are not on mLabs yet."""
        local_all={}
        local_pending={}
        rows=db.execute(
            "SELECT id,status,publish_at FROM batches WHERE account=? AND publish_mode='scheduled'",
            (account,),
        ).fetchall()
        for batch in rows:
            if exclude_bid and batch['id']==exclude_bid:
                continue
            if str(batch['status']).lower()=='falhou':
                continue
            try:
                slots=json.loads(batch['publish_at'] or '[]')
            except (TypeError,ValueError):
                continue
            items=db.execute(
                'SELECT status FROM items WHERE batch=? ORDER BY rowid',
                (batch['id'],),
            ).fetchall()
            for index,value in enumerate(slots if isinstance(slots,list) else []):
                if not isinstance(value,str) or len(value)<10:
                    continue
                item_status=str(items[index]['status'] if index<len(items) else batch['status'])
                low=item_status.lower()
                if low=='falhou':
                    continue
                day=value[:10]
                local_all[day]=local_all.get(day,0)+1
                confirmed=('agendado na mlabs' in low) or ('conferido por você' in low)
                if not confirmed:
                    local_pending[day]=local_pending.get(day,0)+1

        counts=dict(local_all)
        meta=db.execute(
            'SELECT status,start_day,end_day FROM external_sync WHERE account=?',
            (account,),
        ).fetchone()
        if not meta or meta['status']!='ok':
            return counts

        start_day=meta['start_day'] or ''
        end_day=meta['end_day'] or ''
        external={
            row['day']:int(row['count'] or 0)
            for row in db.execute(
                'SELECT day,count FROM external_schedule WHERE account=?',
                (account,),
            ).fetchall()
        }
        for day in set(local_all)|set(external):
            if start_day and end_day and start_day<=day<=end_day:
                # Within the scanned range, real mLabs replaces already-sent local
                # records. Only unsent local reservations are added on top.
                counts[day]=external.get(day,0)+local_pending.get(day,0)

        # After switching mLabs access, posts already committed by the previous
        # access still occupy the Instagram calendar even if the new workspace
        # cannot see them. Keep that frozen occupancy until those dates pass.
        today=datetime.now().date().isoformat()
        for row in db.execute(
            'SELECT day,count FROM legacy_schedule WHERE account=? AND day>=?',
            (account,today),
        ).fetchall():
            day=row['day']
            if start_day and end_day and start_day<=day<=end_day:
                counts[day]=counts.get(day,0)+int(row['count'] or 0)
        return counts

    def _expand_schedule(self, count, publish_at, mode, reserved=None, daily_limit=5, schedule_variant='standard', network='instagram'):
        """Expand a daily template while respecting its configured daily capacity."""
        if count < 1:
            raise ValueError('Selecione pelo menos 1 vídeo.')
        if mode == 'now':
            return [None] * count
        if mode != 'scheduled':
            raise ValueError('Modo de publicação inválido.')
        if not isinstance(publish_at, list) or not publish_at:
            raise ValueError('Defina os horários de publicação.')

        if schedule_variant in ('free','japanese'):
            if len(publish_at)!=count:
                raise ValueError('A distribuição livre precisa de um horário para cada Reel agendado.')
            maximum=30 if network=='facebook_page' else MAX_INSTAGRAM_REELS_PER_DAY
            daily_limit=max(1,min(maximum,int(daily_limit or 5)))
            capacity=dict(reserved or {})
            expanded=[]
            minimum=datetime.now()+timedelta(minutes=15)
            for value in publish_at:
                try:
                    when=datetime.strptime(value,'%Y-%m-%dT%H:%M')
                except (TypeError,ValueError):
                    raise ValueError('Data ou horário inválido.')
                if when<minimum:
                    raise ValueError('Escolha horários com pelo menos 15 minutos de antecedência.')
                key=when.strftime('%Y-%m-%d')
                capacity[key]=capacity.get(key,0)+1
                if capacity[key]>daily_limit:
                    raise ValueError(f'A data {key} excede o limite de {daily_limit} Reels. Sincronize a agenda ou escolha outra distribuição.')
                expanded.append(when.strftime('%Y-%m-%dT%H:%M'))
            return expanded

        parsed=[]
        daily_limit=max(1,min(30,int(daily_limit or 5)))
        for value in publish_at[:daily_limit]:
            try:
                parsed.append(datetime.strptime(value,'%Y-%m-%dT%H:%M'))
            except (TypeError,ValueError):
                raise ValueError('Data ou horário inválido.')
        if not parsed:
            raise ValueError('Defina os horários de publicação.')
        while len(parsed)<daily_limit:
            parsed.append(parsed[-1])

        capacity=dict(reserved or {})
        cursor=parsed[0].date()
        expanded=[]
        index=0

        while index<count:
            group_size=min(daily_limit,count-index)
            chosen=None
            for _ in range(366):
                key=cursor.isoformat()
                if capacity.get(key,0)+group_size<=daily_limit:
                    chosen=cursor
                    break
                cursor+=timedelta(days=1)
            if chosen is None:
                raise ValueError('Não encontrei um dia livre na agenda dos próximos 12 meses.')

            key=chosen.isoformat()
            for slot in range(group_size):
                when=datetime.combine(chosen,parsed[slot].time())
                expanded.append(when.strftime('%Y-%m-%dT%H:%M'))
            capacity[key]=capacity.get(key,0)+group_size
            index+=group_size
            cursor=chosen+timedelta(days=1)

        minimum=datetime.now()+timedelta(minutes=15)
        for value in expanded:
            try:
                when=datetime.strptime(value,'%Y-%m-%dT%H:%M')
            except (TypeError,ValueError):
                raise ValueError('Data ou horário inválido.')
            if when<minimum:
                raise ValueError('Escolha horários com pelo menos 15 minutos de antecedência.')
        return expanded

    def enqueue(self, profile, account, jobs, publish_at, mode='scheduled', schedule_variant='standard', cover_path='', caption='', automation_id='', test_reels=False, test_reels_option='Manual', network=None, daily_limit=None, caption_exact=False):
        completed=[j for j in jobs if j['state']=='Concluído' and j.get('path')]
        if not jobs or len(completed)!=len(jobs):
            raise ValueError('Selecione apenas vídeos prontos.')
        if test_reels and mode!='now':
            raise ValueError('Reels de teste só podem ser enviados para publicação imediata.')
        option=str(test_reels_option or 'Manual').strip()
        if option.casefold().startswith('auto'):
            option='Automatico'
        elif option.casefold()=='manual':
            option='Manual'
        else:
            raise ValueError('Escolha Manual ou Automático para os Reels de teste.')

        count=len(completed)
        network=network or profile.get('platform','instagram')
        if network not in ('instagram','facebook_page'):
            raise ValueError('Rede de destino inválida.')
        if network=='facebook_page' and test_reels:
            raise ValueError('Reels de teste está disponível apenas para perfis Instagram confirmados.')
        bid=uuid.uuid4().hex
        with self.lock, self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            reserved=self._reserved_by_day(db,account)
            if schedule_variant in ('free','japanese','custom') and network=='instagram':
                daily_limit=max(1,min(MAX_INSTAGRAM_REELS_PER_DAY,int(daily_limit or MAX_INSTAGRAM_REELS_PER_DAY)))
            elif schedule_variant in ('free','japanese','custom'):
                daily_limit=max(1,min(30,int(daily_limit or 5)))
            else:
                daily_limit=(max(1,min(30,int(daily_limit or (30 if schedule_variant=='japanese' else 10))))
                             if network=='facebook_page'
                             else 25 if schedule_variant=='five_slots' else 10 if schedule_variant=='daynight' else 5)
            expanded_publish_at=self._expand_schedule(count,publish_at,mode,reserved,daily_limit,schedule_variant,network)
            db.execute(
                'INSERT INTO batches(id,account,handle,caption,status,publish_at,publish_mode,cover_path,schedule_variant,automation_id,test_reels,test_reels_option,network,daily_limit,caption_exact) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (bid,account,profile['handle'],caption,'Na fila',json.dumps(expanded_publish_at),mode,cover_path,schedule_variant,automation_id or '',int(bool(test_reels)),option,network,daily_limit,int(bool(caption_exact)))
            )

            for j in completed:
                path=Path(j['path']).resolve()
                h=hashlib.sha256()
                with path.open('rb') as f:
                    for block in iter(lambda:f.read(1024*1024),b''):
                        h.update(block)
                fingerprint=h.hexdigest()

                db.execute(
                    'INSERT INTO items VALUES(?,?,?,?,?)',
                    (uuid.uuid4().hex,bid,str(path),fingerprint,'Na fila')
                )

        return bid

    def register_auto_pipeline(self, pipeline_id, profile, message='Aguardando downloads.', network=None, daily_limit=None):
        now=datetime.now().isoformat(timespec='seconds')
        network=network or profile.get('platform','instagram')
        limit=max(1,min(30,int(daily_limit or (10 if network=='facebook_page' else 5))))
        with self.lock,self.db() as db:
            db.execute('''INSERT OR IGNORE INTO auto_pipelines(id,profile,handle,status,message,created,updated,network,daily_limit)
                          VALUES(?,?,?,?,?,?,?,?,?)''',
                       (pipeline_id,profile['id'],profile.get('handle',''),'Baixando e preparando',message,now,now,network,limit))

    def update_auto_pipeline(self, pipeline_id, status, message, batch_ids=None, failure_counts=None):
        now=datetime.now().isoformat(timespec='seconds')
        with self.lock,self.db() as db:
            assignments=['status=?','message=?','updated=?']
            values=[status,message,now]
            if batch_ids is not None:
                assignments.append('batch_ids=?')
                values.append(json.dumps(list(batch_ids)))
            allowed={'download_failed_count','prepare_failed_count','render_failed_count','skipped_count'}
            if isinstance(failure_counts,dict):
                for name,value in failure_counts.items():
                    if name in allowed:
                        assignments.append(f'{name}=?')
                        values.append(max(0,int(value or 0)))
            values.append(pipeline_id)
            db.execute(f'UPDATE auto_pipelines SET {", ".join(assignments)} WHERE id=?',values)

    def auto_pipeline_state(self, pipeline_ids=None):
        """Refresh every active pipeline from its durable mLabs batches."""
        with self.lock,self.db() as db:
            if pipeline_ids is None:
                rows=db.execute('SELECT id,profile,handle,status,message,batch_ids,skipped_count,download_failed_count,prepare_failed_count,render_failed_count,created,updated,network,daily_limit FROM auto_pipelines ORDER BY created DESC LIMIT 20').fetchall()
            else:
                ids=list(dict.fromkeys(str(value) for value in pipeline_ids if value))
                if not ids:
                    return []
                placeholders=','.join('?' for _ in ids)
                rows=db.execute(
                    f'SELECT id,profile,handle,status,message,batch_ids,skipped_count,download_failed_count,prepare_failed_count,render_failed_count,created,updated,network,daily_limit FROM auto_pipelines WHERE id IN ({placeholders})',ids
                ).fetchall()
            out=[]
            for row in rows:
                batch_ids=json.loads(row['batch_ids'] or '[]')
                status=row['status'];message=row['message']
                if batch_ids and status in ('Na fila mLabs','Enviando à mLabs'):
                    placeholders=','.join('?' for _ in batch_ids)
                    batches=db.execute(
                        f'SELECT id,status FROM batches WHERE id IN ({placeholders})',batch_ids
                    ).fetchall()
                    if len(batches)!=len(batch_ids):
                        status='Pausado'
                        message='O lote vinculado não foi encontrado no histórico local. Confira o resultado na mLabs antes de reenviar para evitar duplicidade.'
                    else:
                        states=[str(batch['status'] or '') for batch in batches]
                        failed=next((value for value in states if value.startswith('Pausado') or value=='Falhou'),None)
                        partial=any(row[name] for name in ('skipped_count','download_failed_count','prepare_failed_count','render_failed_count')) or any(value=='Concluído com falhas' for value in states)
                        if failed:
                            status='Pausado'
                            message=failed if failed.startswith('Pausado') else 'Um lote da mLabs falhou. Confira a atividade antes de tentar novamente.'
                        elif all(value in ('Concluído','Concluído com falhas') for value in states):
                            if partial:
                                status='Concluído com falhas'
                                details=[]
                                if row['download_failed_count']:details.append(f'{row["download_failed_count"]} download(s) falharam')
                                if row['prepare_failed_count']:details.append(f'{row["prepare_failed_count"]} vídeo(s) não foram preparados')
                                if row['render_failed_count']:details.append(f'{row["render_failed_count"]} Reel(s) não renderizaram')
                                if row['skipped_count']:details.append(f'{row["skipped_count"]} Reel(s) excederam o limite de tamanho')
                                message=('; '.join(details)+'. ' if details else '')+'Os demais seguiram no fluxo. Confira apenas os itens com falha na atividade.'
                            else:
                                status='Concluído'
                                message='Publicações e agendamentos confirmados pela mLabs.'
                        elif any(value not in ('Aguardando vaga','Na fila') for value in states):
                            status='Enviando à mLabs'
                            message='A mLabs está recebendo e confirmando os Reels.'
                        else:
                            status='Na fila mLabs'
                            message='Lote aguardando uma vaga de processamento da mLabs.'
                    if status!=row['status'] or message!=row['message']:
                        now=datetime.now().isoformat(timespec='seconds')
                        db.execute('UPDATE auto_pipelines SET status=?,message=?,updated=? WHERE id=?',
                                   (status,message,now,row['id']))
                out.append(dict(id=row['id'],profile=row['profile'],handle=row['handle'],status=status,message=message,
                                batch_ids=batch_ids,skipped_count=row['skipped_count'],
                                download_failed_count=row['download_failed_count'],prepare_failed_count=row['prepare_failed_count'],
                                render_failed_count=row['render_failed_count'],created=row['created'],updated=row['updated'],
                                network=row['network'] or 'instagram',daily_limit=row['daily_limit'] or 5))
        return out

    def _auto_pipeline_batches(self, pipeline_id):
        with self.db() as db:
            return [dict(r) for r in db.execute(
                'SELECT id,status,publish_mode FROM batches WHERE automation_id=? ORDER BY rowid',(pipeline_id,)
            ).fetchall()]

    def normalize_auto_schedule(self, schedule_variant='standard', daily_limit=10, times=None):
        """Validate and normalize the daily Instagram cadence used by an auto pipeline."""
        if schedule_variant not in ('standard','daynight','five_slots','custom'):
            raise ValueError('Escolha uma distribuição de agendamento válida para o Instagram.')
        defaults={
            'standard':['09:00'],
            'daynight':['09:00','21:00'],
            'five_slots':['09:00','11:00','14:00','17:00','20:00'],
            'custom':['09:00','11:00','14:00','17:00','20:00'],
        }
        expected={'standard':1,'daynight':2,'five_slots':5}.get(schedule_variant)
        values=defaults[schedule_variant] if times is None else times
        if not isinstance(values,list) or any(
            not isinstance(value,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',value)
            for value in values
        ):
            raise ValueError('Confira os horários de publicação do Instagram.')
        if expected is not None:
            if len(values)!=expected:
                raise ValueError('Informe todos os horários definidos para essa distribuição.')
            values=list(values)
        elif not 1<=len(values)<=5:
            raise ValueError('A distribuição personalizada precisa de 1 a 5 horários.')
        if schedule_variant=='standard':
            limit=5
        elif schedule_variant=='daynight':
            limit=10
        elif schedule_variant=='five_slots':
            limit=25
        else:
            if isinstance(daily_limit,bool) or not isinstance(daily_limit,int) or not 1<=daily_limit<=MAX_INSTAGRAM_REELS_PER_DAY:
                raise ValueError(f'O limite personalizado do Instagram precisa ficar entre 1 e {MAX_INSTAGRAM_REELS_PER_DAY} Reels por dia.')
            limit=daily_limit
        return limit,values

    def _enqueue_auto_pipeline_batches(self, profile, account, paths, cover_path, caption, pipeline_id, delivery_mode='schedule', schedule_variant='standard', network='instagram', daily_limit=5, facebook_publish_time='09:00', instagram_times=None, experiment_schedule=None):
        """Create the requested mLabs batches as one durable, idempotent operation."""
        prepared=[]
        for path in paths:
            target=Path(path).resolve()
            digest=hashlib.sha256()
            with target.open('rb') as source:
                for block in iter(lambda:source.read(1024*1024),b''):
                    digest.update(block)
            prepared.append(dict(path=str(target),fingerprint=digest.hexdigest(),state='Concluído'))

        if delivery_mode not in ('schedule','now'):
            raise ValueError('Modo de publicação automática inválido.')
        if network not in ('instagram','facebook_page'):
            raise ValueError('Rede de destino inválida na automação.')
        if experiment_schedule is not None:
            if network!='instagram' or len(prepared)!=5 or delivery_mode!='now' or not isinstance(experiment_schedule,list) or len(experiment_schedule)!=10:
                raise ValueError('O teste direto exige 5 Reels Instagram, publicação imediata e 10 horários futuros explícitos.')
            prepared=prepared*3
            schedule_variant='free'
            daily_limit=5
        elif network=='instagram':
            daily_limit,instagram_times=self.normalize_auto_schedule(schedule_variant,daily_limit,instagram_times)
        else:
            schedule_variant='standard'
            daily_limit=max(1,min(30,int(daily_limit or 10)))
        if not isinstance(facebook_publish_time,str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',facebook_publish_time):
            raise ValueError('Escolha um horário de publicação do Facebook entre 00:00 e 23:59.')
        immediate=prepared[:5] if delivery_mode=='now' else []
        future=prepared[5:] if delivery_mode=='now' else prepared
        with self.lock,self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            existing=[r['id'] for r in db.execute(
                'SELECT id FROM batches WHERE automation_id=? ORDER BY rowid',(pipeline_id,)
            ).fetchall()]
            if existing:
                return existing

            future_slots=[]
            if future:
                reserved=self._reserved_by_day(db,account)
                tomorrow=(datetime.now()+timedelta(days=1)).date().isoformat()
                if experiment_schedule is not None:
                    daily_slots=list(experiment_schedule)
                elif network=='facebook_page':
                    # Todas as publicações de cada dia devem usar o MESMO horário
                    # escolhido para esta Página; nunca distribuir entre 09h e 22h.
                    daily_slots=[f'{tomorrow}T{facebook_publish_time}']*daily_limit
                else:
                    if schedule_variant=='daynight':
                        daily_times=[instagram_times[0]]*5+[instagram_times[1]]*5
                    elif schedule_variant=='five_slots':
                        daily_times=[time for time in instagram_times for _ in range(5)]
                    elif schedule_variant=='custom':
                        daily_times=[instagram_times[index%len(instagram_times)] for index in range(daily_limit)]
                    else:
                        daily_times=[instagram_times[0]]*5
                    daily_slots=[f'{tomorrow}T{time}' for time in daily_times]
                future_slots=self._expand_schedule(
                    len(future),daily_slots,'scheduled',reserved,daily_limit,schedule_variant,network
                )

            batch_ids=[]
            specs=[]
            if immediate:specs.append((immediate,[None]*len(immediate),'now','standard'))
            if future:specs.append((future,future_slots,'scheduled',schedule_variant))
            for jobs,slots,mode,batch_variant in specs:
                bid=uuid.uuid4().hex
                db.execute(
                    '''INSERT INTO batches(
                       id,account,handle,caption,status,publish_at,publish_mode,
                       cover_path,schedule_variant,automation_id,network,daily_limit
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (bid,account,profile['handle'],caption,'Aguardando vaga',json.dumps(slots),mode,
                     cover_path,batch_variant,pipeline_id,network,daily_limit),
                )
                db.executemany(
                    'INSERT INTO items VALUES(?,?,?,?,?)',
                    [(uuid.uuid4().hex,bid,item['path'],item['fingerprint'],'Na fila') for item in jobs],
                )
                batch_ids.append(bid)
            return batch_ids

    def schedule_auto_pipeline(self, pipeline, render_job):
        """Queue rendered Explore videos according to the user's chosen delivery mode."""
        pipeline_id=str(pipeline.get('id') or '')
        if not pipeline_id:
            raise ValueError('Identificador da automação ausente.')
        existing=self._auto_pipeline_batches(pipeline_id)
        if existing:
            batch_ids=[r['id'] for r in existing]
            self.update_auto_pipeline(pipeline_id,'Na fila mLabs','Lote mLabs já criado; retomando o acompanhamento.',batch_ids)
            return batch_ids
        if render_job.get('status')=='Cancelado':
            raise ValueError('A renderização foi cancelada; confira a atividade antes de retomar.')
        if render_job.get('status') not in ('Concluído','Concluído com falhas'):
            raise ValueError('A renderização ainda não terminou; o fluxo continuará quando finalizar.')
        results=render_job.get('results') if isinstance(render_job.get('results'),list) else []
        download_failed=int(pipeline.get('download_failed_count') or 0)
        prepare_failed=int(pipeline.get('prepare_failed_count') or 0)
        # Older queued payloads stored partial download/import failures as a
        # blocking reason. Keep them visible, but do not discard good renders.
        if pipeline.get('blocked_reason') and not (download_failed or prepare_failed):
            match=re.search(r'(\d+) download\(s\) e (\d+) importa',str(pipeline['blocked_reason']),re.I)
            if match:
                download_failed,prepare_failed=map(int,match.groups())
            else:
                prepare_failed=1
        valid_results=[]
        direct_niche=bool(pipeline.get('niche_experiment')) and bool(pipeline.get('direct_mlabs'))
        if pipeline.get('niche_experiment') and not direct_niche:
            raise ValueError('O teste de nicho exige envio direto dos vídeos originais; edição e renderização estão desativadas para este fluxo.')
        render_failed=0 if results or direct_niche else 1
        for item in results:
            if not isinstance(item,dict) or item.get('state')!='Concluído' or not item.get('path'):
                render_failed+=1
                continue
            try:
                path=Path(item['path']).resolve()
                if not path.is_file() or path.suffix.lower()!='.mp4':
                    render_failed+=1
                    continue
                valid_results.append(path)
            except (OSError,TypeError,ValueError):
                render_failed+=1

        profile_id=str(pipeline.get('profile') or '')
        profile=next((p for p in (self.profile_provider() if self.profile_provider else [])
                      if p.get('id')==profile_id and not p.get('archived')),None)
        if not profile:
            raise ValueError('O perfil de destino não está mais ativo no Editor.')
        account=self.binding(profile_id)
        with self.db() as db:
            blocked=self.access_block_reason(db,account)
            cover_path=self.cover_for_account(account,db)
            fixed_caption=self.caption_for_account(account,db)
        if blocked:
            raise ValueError(blocked)
        paths=[str(path) for path in valid_results]
        niche_experiment=pipeline.get('niche_experiment')
        if niche_experiment and len(paths)!=5:
            self.update_auto_pipeline(
                pipeline_id,'Concluído com falhas',
                f'O teste de nicho exige os 5 vídeos originais válidos; {len(paths)} de 5 foram baixados. Nenhum envio foi criado.',
                failure_counts=dict(download_failed_count=download_failed,prepare_failed_count=prepare_failed,
                                    render_failed_count=render_failed,skipped_count=0),
            )
            return []
        network=pipeline.get('network') or profile.get('platform','instagram')
        if network not in ('instagram','facebook_page'):
            raise ValueError('Rede de destino inválida na automação.')
        network_limit=100 if network=='facebook_page' else 300
        maximum_mb=pipeline.get('max_size_mb',network_limit)
        if isinstance(maximum_mb,bool) or not isinstance(maximum_mb,int) or not 1 <= maximum_mb <= 300:
            maximum_mb=network_limit
        maximum_mb=min(maximum_mb,network_limit)
        allowed_bytes=maximum_mb*1_000_000
        oversized=[]
        allowed=[]
        for path in paths:
            try:
                (oversized if Path(path).stat().st_size>allowed_bytes else allowed).append(path)
            except OSError:
                render_failed+=1
        paths=allowed
        failures=dict(download_failed_count=download_failed,prepare_failed_count=prepare_failed,
                      render_failed_count=render_failed,skipped_count=len(oversized))
        if not paths:
            details=[]
            if download_failed:details.append(f'{download_failed} download(s) falharam')
            if prepare_failed:details.append(f'{prepare_failed} vídeo(s) não foram preparados')
            if render_failed:details.append(f'{render_failed} Reel(s) não renderizaram')
            if oversized:details.append(f'{len(oversized)} Reel(s) excederam {maximum_mb} MB')
            message=('Nenhum vídeo válido para enviar. '+('; '.join(details)+'. ' if details else '')+
                     'Confira os itens com falha na atividade; os outros perfis continuam normalmente.')
            self.update_auto_pipeline(pipeline_id,'Concluído com falhas',
                message,failure_counts=failures)
            return []
        delivery_mode=pipeline.get('delivery_mode') or 'schedule'
        if delivery_mode not in ('schedule','now'):
            raise ValueError('Modo de publicação automática inválido.')
        experiment_schedule=None
        if niche_experiment:
            if network!='instagram':
                raise ValueError('O teste de nicho está disponível somente para perfis Instagram.')
            try:
                start_day=datetime.strptime(str(niche_experiment.get('start_date') or ''),'%Y-%m-%d').date()
                times=niche_experiment.get('times')
                if not isinstance(times,list) or len(times)!=5 or len(set(times))!=5 or any(not isinstance(t,str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',t) for t in times):
                    raise ValueError
                # The first 5 go out immediately; these slots are for the same
                # 5 originals on the following two days. Move the pair forward
                # if download/validation finishes too late for the chosen date.
                minimum=datetime.now()+timedelta(minutes=15)
                while any(datetime.combine(start_day+timedelta(days=day),datetime.strptime(slot,'%H:%M').time())<minimum for day in range(2) for slot in times):
                    start_day+=timedelta(days=1)
                experiment_schedule=[(start_day+timedelta(days=day)).strftime('%Y-%m-%d')+'T'+slot for day in range(2) for slot in times]
            except (AttributeError,TypeError,ValueError):
                raise ValueError('A configuração do teste de nicho está inválida; nenhum Reel foi agendado.')
            schedule_variant='free'
            daily_limit=5
            instagram_times=times
        elif network=='facebook_page':
            schedule_variant='standard'
            daily_limit=max(1,min(30,int(pipeline.get('facebook_daily_limit') or 10)))
            instagram_times=[]
        else:
            schedule_variant=pipeline.get('schedule_variant') or 'daynight'
            daily_limit,instagram_times=self.normalize_auto_schedule(
                schedule_variant,pipeline.get('instagram_daily_limit',10),pipeline.get('instagram_times')
            )
        if delivery_mode=='schedule' or len(paths)>5 or niche_experiment:
            self.update_auto_pipeline(pipeline_id,'Verificando agenda','Conferindo os próximos dias livres na mLabs.')
            self.ensure_calendar_fresh(profile_id,months=3)
        if niche_experiment:
            # Reserve two complete days at the requested five time slots. If
            # either date is already occupied, move the entire experiment pair
            # forward, preserving the same daily times and the immediate first 5.
            with self.db() as db:
                reserved=self._reserved_by_day(db,account)
            minimum=datetime.now()+timedelta(minutes=15)
            start_day=datetime.strptime(experiment_schedule[0][:10],'%Y-%m-%d').date()
            for _ in range(366):
                candidate=[(start_day+timedelta(days=day)).isoformat() for day in range(2)]
                if all(reserved.get(day,0)==0 for day in candidate) and all(
                    datetime.combine(start_day+timedelta(days=day),datetime.strptime(slot,'%H:%M').time())>=minimum
                    for day in range(2) for slot in times
                ):
                    break
                start_day+=timedelta(days=1)
            else:
                raise ValueError('Não encontrei dois dias consecutivos livres para o teste de nicho.')
            experiment_schedule=[(start_day+timedelta(days=day)).strftime('%Y-%m-%d')+'T'+slot for day in range(2) for slot in times]
        # Explore and prepared-lot flows render this same profile-specific
        # caption into the video. Use their captured value for the mLabs post,
        # even when it is intentionally empty or the profile changes later.
        caption=(str(pipeline.get('caption') or '').strip()
                 if pipeline.get('caption_snapshot') is True
                 else fixed_caption or str(pipeline.get('caption') or '').strip())

        # A retry after a restart either finds the complete set or creates the
        # requested batches in one transaction.
        batch_ids=self._enqueue_auto_pipeline_batches(
            profile,account,paths,cover_path,caption,pipeline_id,delivery_mode,schedule_variant,network,daily_limit,
            pipeline.get('facebook_publish_time') or '09:00',instagram_times,experiment_schedule
        )
        instagram_summary={
            'standard':f"até 5 por dia às {instagram_times[0]}",
            'daynight':f"até 5 às {instagram_times[0]} e 5 às {instagram_times[1] if len(instagram_times)>1 else '21:00'} por dia",
            'five_slots':'até 5 em cada horário ('+', '.join(instagram_times)+') por dia',
            'custom':f"até {daily_limit} por dia, distribuídos entre "+', '.join(instagram_times),
        }
        distribution_summary=(
            f"até {daily_limit} por dia, todos às {pipeline.get('facebook_publish_time') or '09:00'}"
            if network=='facebook_page' else instagram_summary[schedule_variant]
        )
        distribution_message=(
            f'Teste de nicho direto: 5 originais para publicação imediata e os mesmos 5 agendados nos 2 dias seguintes ({experiment_schedule[0][:10]} e {experiment_schedule[-1][:10]}), sem edição ou render.'
            if experiment_schedule else
            'Todos os Reels agendados nos próximos dias livres, '+distribution_summary+'.'
            if delivery_mode=='schedule' else
            'Até 5 Reel(s) para publicar agora; o restante será agendado nos próximos dias livres, '+distribution_summary+'.'
        )
        pipeline_message=(
            (f'{download_failed} download(s), {prepare_failed} preparação(ões) e {render_failed} renderização(ões) falharam; '
             if download_failed or prepare_failed or render_failed else '')+
            (f'{len(oversized)} Reel(s) acima de {maximum_mb} MB descartados; ' if oversized else '')+
            distribution_message
        )
        self.update_auto_pipeline(
            pipeline_id,'Na fila mLabs',pipeline_message,batch_ids,failure_counts=failures,
        )
        cleanup=getattr(self,'cleanup',None)
        if cleanup:cleanup.edit_requeued(paths)
        self.dispatch_waiting()
        return batch_ids

    def resumable_batch(self, db, account, paths, mode=None, schedule_variant=None, cover_path=None, caption=None, publish_at=None, test_reels=False, test_reels_option='Manual', network='instagram'):
        """Return the newest existing queued batch containing exactly these files and, optionally, the same mode."""
        wanted={str(Path(p).resolve()) for p in paths}
        if not wanted:
            return None

        rows=db.execute(
            "SELECT id,status,publish_mode,schedule_variant,cover_path,caption,test_reels,test_reels_option,network FROM batches WHERE account=? AND status IN ('Na fila','Aguardando vaga','Aguardando Worker Colab') ORDER BY rowid DESC",
            (account,),
        ).fetchall()

        for row in rows:
            if (row['network'] or 'instagram')!=network:
                continue
            if mode and row['publish_mode']!=mode:
                continue
            if bool(row['test_reels'])!=bool(test_reels):
                continue
            if test_reels and (row['test_reels_option'] or 'Manual')!=test_reels_option:
                continue
            if schedule_variant is not None and (row['schedule_variant'] or 'standard')!=schedule_variant:
                continue
            if cover_path is not None and str(Path(row['cover_path'] or '').resolve())!=str(Path(cover_path or '').resolve()):
                continue
            if caption is not None and (row['caption'] or '')!=caption:
                continue
            if publish_at is not None:
                try:existing_schedule=json.loads(db.execute('SELECT publish_at FROM batches WHERE id=?',(row['id'],)).fetchone()['publish_at'] or '[]')
                except (TypeError,ValueError):continue
                if existing_schedule!=publish_at:continue
            items=db.execute(
                "SELECT path,status FROM items WHERE batch=? ORDER BY rowid",
                (row['id'],),
            ).fetchall()

            if len(items)!=len(wanted):
                continue

            if {str(Path(i['path']).resolve()) for i in items} != wanted:
                continue

            if all(i['status']=='Na fila' for i in items):
                return row['id']

        return None

    def start(self, bid):
        with self.lock, self.db() as db:
            if self.stopping:
                raise ValueError('A fila mLabs está pausada para o reinício do Wallace Studio.')
            if self.task_control and self.task_control.tasks_paused:
                raise ValueError('As tarefas estão pausadas. Retome o fluxo antes de iniciar um envio mLabs.')
            db.execute('BEGIN IMMEDIATE')
            self.cleanup_runtime(db)

            batch=db.execute('SELECT account FROM batches WHERE id=?',(bid,)).fetchone()
            if not batch:
                raise ValueError('Lote inválido.')

            blocked=self.access_block_reason(db,batch['account'])
            if blocked:
                db.execute(
                    "UPDATE batches SET status=? WHERE id=? AND status NOT LIKE 'Pausado:%'",
                    ('Pausado: '+blocked,bid),
                )
                db.commit()
                raise ValueError(blocked)

            if db.execute('SELECT 1 FROM colab_remote_tasks WHERE batch=?',(bid,)).fetchone():
                raise ValueError('Este lote está destinado ao Worker Colab e não pode iniciar um navegador local.')

            if db.execute('SELECT 1 FROM runtime WHERE batch=?',(bid,)).fetchone():
                raise ValueError('Este lote já está em execução.')

            if batch['account'] in self.calendar_sync_accounts:
                raise ValueError('A agenda desta conta está sendo sincronizada. O envio aguardará a sincronização terminar.')

            if self.running_count(db) >= self.max_parallel:
                raise ValueError(f'Já existem {self.max_parallel} contas rodando simultaneamente.')

            if self.account_running(db,batch['account']):
                raise ValueError('Esta conta mLabs já está rodando em outra janela.')

            if not db.execute("SELECT 1 FROM items WHERE batch=? AND status='Na fila'",(bid,)).fetchone():
                raise ValueError('Não há vídeos pendentes.')

            db.execute('DELETE FROM controls WHERE batch=?',(bid,))
            db.execute("UPDATE batches SET status='Abrindo navegador' WHERE id=?",(bid,))

            python=Path(sys.executable)
            # Keep the worker on the same interactive desktop, but use the GUI
            # Python executable so starting it never flashes a console window.
            # This does not hide the headed Chrome window that Playwright opens.
            if os.name=='nt' and python.name.lower()=='python.exe':
                gui_python=python.with_name('pythonw.exe')
                if gui_python.is_file():python=gui_python
            worker_script=Path(__file__).with_name('wallace_mlabs_worker.py')
            log_dir=self.root/'worker_logs'
            log_dir.mkdir(parents=True,exist_ok=True)
            log_file=open(log_dir/f'{bid}.log','a',encoding='utf-8')
            try:
                process=subprocess.Popen(
                    [str(python),'-u',str(worker_script),str(self.root),bid,str(SCRIPT)],
                    cwd=self.root,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    creationflags=0,
                )
            finally:
                log_file.close()
            self.processes[bid]=process
            db.execute(
                'INSERT OR REPLACE INTO runtime(batch,pid,account) VALUES(?,?,?)',
                (bid,process.pid,batch['account']),
            )

    def stop_for_restart(self):
        """Pause queued mLabs work and ask active browser workers to stop at a safe checkpoint."""
        with self.lock, self.db() as db:
            self.stopping=True
            self.calendar_auto_sync_stop.set()
            running={entry['batch'] for entry in self.running_entries(db)}
            for bid in running:
                db.execute('INSERT OR REPLACE INTO controls(batch,command) VALUES(?,?)',(bid,'stop'))
            queued=db.execute("SELECT id FROM batches WHERE status NOT IN ('Concluído','Concluído com falhas','Falhou') AND status NOT LIKE 'Pausado%' ").fetchall()
            paused=0
            for row in queued:
                if row['id'] in running:
                    continue
                db.execute("UPDATE batches SET status='Pausado pelo reinício do Wallace Studio' WHERE id=?",(row['id'],))
                paused+=1
            db.execute("UPDATE auto_pipelines SET status='Pausado',message='Pausado pelo reinício do Wallace Studio. Confira a atividade na mLabs antes de retomar.',updated=? WHERE status NOT IN ('Concluído','Concluído com falhas','Falhou','Pausado')",
                       (datetime.now().isoformat(timespec='seconds'),))
            return dict(active=len(running),queued=paused)

    def restart_work_active(self):
        with self.lock, self.db() as db:
            return bool(self.running_entries(db))

    def force_stop_workers_for_restart(self):
        """Last-resort process stop after a grace period; item uncertainty stays durable for review."""
        with self.lock:
            processes=list(self.processes.values())
        stopped=0
        for process in processes:
            if process.poll() is None:
                try:
                    process.terminate()
                    process.wait(timeout=3)
                    stopped+=1
                except Exception:
                    try:
                        process.kill()
                        process.wait(timeout=3)
                        stopped+=1
                    except Exception:
                        pass
        return stopped


    def delete_batch(self, db, bid):
        """Remove one non-running activity from local history. Never deletes source video files."""
        self.cleanup_runtime(db)
        if db.execute('SELECT 1 FROM runtime WHERE batch=?',(bid,)).fetchone():
            raise ValueError('Pare este lote antes de excluir a atividade.')
        remote=db.execute('SELECT status,lease_token FROM colab_remote_tasks WHERE batch=?',(bid,)).fetchone()
        if remote and remote['lease_token']:
            raise ValueError('Aguarde o Worker Colab encerrar esta tarefa antes de excluir.')
        row=db.execute('SELECT automation_id FROM batches WHERE id=?',(bid,)).fetchone()
        if not row:
            raise ValueError('Atividade não encontrada.')
        if row['automation_id'] and self._auto_batch_is_protected(db,row['automation_id']):
            raise ValueError('Este lote ainda pertence a um fluxo automático ativo ou pausado. Retome ou confira o fluxo antes de excluir a atividade.')
        db.execute('DELETE FROM colab_remote_tasks WHERE batch=?',(bid,))
        db.execute('DELETE FROM controls WHERE batch=?',(bid,))
        db.execute('DELETE FROM items WHERE batch=?',(bid,))
        db.execute('DELETE FROM batches WHERE id=?',(bid,))

    @staticmethod
    def _auto_batch_is_protected(db, automation_id):
        row=db.execute('SELECT status FROM auto_pipelines WHERE id=?',(automation_id,)).fetchone()
        if not row:
            return True
        return row['status'] not in ('Concluído','Concluído com falhas','Falhou')

    def clear_activities(self, db):
        """
        Clear every activity that is NOT currently running.
        Source MP4 files are untouched.
        """
        self.cleanup_runtime(db)
        running={r['batch'] for r in self.running_entries(db)}
        running.update(r['batch'] for r in db.execute("SELECT batch FROM colab_remote_tasks WHERE status IN ('claimed','prepared') AND lease_token!=''").fetchall())
        rows=db.execute('SELECT id,automation_id FROM batches').fetchall()
        removable=[r['id'] for r in rows if r['id'] not in running and
                   (not r['automation_id'] or not self._auto_batch_is_protected(db,r['automation_id']))]
        for bid in removable:
            db.execute('DELETE FROM colab_remote_tasks WHERE batch=?',(bid,))
            db.execute('DELETE FROM controls WHERE batch=?',(bid,))
            db.execute('DELETE FROM items WHERE batch=?',(bid,))
            db.execute('DELETE FROM batches WHERE id=?',(bid,))
        return len(removable)


def register_mlabs(app, studio):
    bridge=Mlabs(studio.root,app.editor.profile_catalog,studio)
    app.mlabs=bridge
    def fill_slots():
        while True:
            try:bridge.dispatch_waiting()
            except Exception:pass
            threading.Event().wait(4)
    threading.Thread(target=fill_slots,daemon=True,name='wallace-mlabs-queue').start()

    @app.get('/api/mlabs/state')
    def mlabs_state():return jsonify(bridge.state())

    @app.get('/api/mlabs/activity')
    def mlabs_activity():return jsonify(bridge.activity_state())

    def caption_profiles():
        return {
            profile['id']: profile for profile in app.editor.profile_catalog()
            if isinstance(profile,dict) and isinstance(profile.get('id'),str)
            and not profile.get('archived')
        }

    def caption_pending_batches(db, account, batch_ids=None):
        """Return only wholly queued batches that cannot already be publishing."""
        parameters=[account]
        query='''SELECT b.id,b.account,b.handle,b.caption,b.status,COUNT(i.id) AS item_count,
                        SUM(CASE WHEN COALESCE(i.status,'')!='Na fila' THEN 1 ELSE 0 END) AS progressed
                 FROM batches b LEFT JOIN items i ON i.batch=b.id
                 WHERE b.account=? AND b.status IN ('Na fila','Aguardando vaga','Aguardando Worker Colab')'''
        if batch_ids is not None:
            if not batch_ids:
                return []
            query+=' AND b.id IN ('+','.join('?' for _ in batch_ids)+')'
            parameters.extend(batch_ids)
        query+=' GROUP BY b.id ORDER BY b.rowid'
        result=[]
        for row in db.execute(query,parameters).fetchall():
            if int(row['item_count'] or 0)<1 or int(row['progressed'] or 0)>0:
                continue
            if db.execute('SELECT 1 FROM runtime WHERE batch=?',(row['id'],)).fetchone():
                continue
            remote=db.execute('SELECT status,lease_token FROM colab_remote_tasks WHERE batch=?',(row['id'],)).fetchone()
            if remote and (remote['status'] in ('claimed','prepared') or bool(remote['lease_token'])):
                continue
            result.append(dict(
                id=row['id'],account=row['account'],handle=row['handle'] or '',
                caption=row['caption'] or '',status=row['status'],item_count=int(row['item_count'] or 0),
            ))
        return result

    @app.get('/api/mlabs/captions-bulk')
    def mlabs_captions_bulk_state():
        catalog=caption_profiles()
        result_profiles=[]
        pending=[]
        with bridge.lock,bridge.db() as db:
            for profile_id,profile in catalog.items():
                try:
                    account=bridge.binding(profile_id)
                except ValueError:
                    result_profiles.append(dict(
                        id=profile_id,name=profile.get('name') or '',handle=profile.get('handle') or '',
                        linked=False,caption='',source='none',caption_present=False,days_in_use=None,
                        pending_count=0,recent_captions=[],
                    ))
                    continue
                key=bridge.caption_setting_key(account)
                setting=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
                caption=bridge.caption_for_account(account,db)
                source='profile' if setting else ('default' if caption else 'none')
                versions=db.execute(
                    '''SELECT id,new_present,new_value,changed_at FROM caption_bulk_versions
                       WHERE profile=? ORDER BY id DESC LIMIT 5''',(profile_id,)
                ).fetchall()
                days_in_use=None
                if versions:
                    latest=versions[0]
                    matches=(bool(latest['new_present'])==bool(setting) and
                             (not setting or str(latest['new_value'])==str(setting['value'] or '')))
                    if matches:
                        try:
                            changed=datetime.fromisoformat(latest['changed_at'])
                            days_in_use=max(0,(datetime.now()-changed.replace(tzinfo=None)).days)
                        except (TypeError,ValueError,OverflowError):
                            pass
                result_profiles.append(dict(
                    id=profile_id,name=profile.get('name') or '',handle=profile.get('handle') or '',
                    linked=True,caption=caption,source=source,caption_present=bool(setting),
                    days_in_use=days_in_use,
                    recent_captions=[dict(id=row['id'],caption=row['new_value'],changed_at=row['changed_at']) for row in versions],
                    pending_count=0,
                ))
                batches=caption_pending_batches(db,account)
                for batch in batches:
                    batch['profile_id']=profile_id
                    pending.append(batch)
                result_profiles[-1]['pending_count']=len(batches)
        return jsonify(profiles=result_profiles,pending_batches=pending)

    @app.post('/api/mlabs/captions-bulk/identify')
    def mlabs_captions_bulk_identify():
        data=request.get_json(silent=True) or {}
        text=data.get('text')
        if not isinstance(text,str):
            raise ValueError('Cole um bloco de texto válido para identificar as legendas.')
        if len(text)>10_000_000:
            raise ValueError('O texto passou de 10 milhões de caracteres. Divida em lotes menores.')
        profiles=list(caption_profiles().values())
        parsed=parse_caption_blocks(text,profiles)
        return jsonify(**parsed)

    @app.get('/api/mlabs/captions-bulk/history')
    def mlabs_captions_bulk_history():
        try:
            limit=max(1,min(500,int(request.args.get('limit','100'))))
        except (TypeError,ValueError):
            limit=100
        with bridge.lock,bridge.db() as db:
            operations=db.execute(
                'SELECT * FROM caption_bulk_operations ORDER BY created_at DESC,rowid DESC LIMIT ?',(limit,)
            ).fetchall()
            history=[]
            for operation in operations:
                versions=db.execute(
                    'SELECT * FROM caption_bulk_versions WHERE operation_id=? ORDER BY id',(operation['id'],)
                ).fetchall()
                batches=db.execute(
                    'SELECT * FROM caption_bulk_batch_versions WHERE operation_id=? ORDER BY id',(operation['id'],)
                ).fetchall()
                try:summary=json.loads(operation['summary'] or '{}')
                except (TypeError,ValueError):summary={}
                history.append(dict(
                    id=operation['id'],mode=operation['mode'],kind=operation['kind'],
                    created_at=operation['created_at'],undone=bool(operation['undone_at']),
                    undo_of=operation['undo_of'],summary=summary,
                    versions=[dict(
                        id=row['id'],profile_id=row['profile'],handle=row['handle'],name=row['name'],
                        old_effective=row['old_effective'],old_present=bool(row['old_present']),
                        old_value=row['old_value'],new_present=bool(row['new_present']),
                        new_value=row['new_value'],changed_at=row['changed_at'],action=row['action'],
                    ) for row in versions],
                    batch_versions=[dict(
                        id=row['id'],batch_id=row['batch_id'],profile_id=row['profile'],
                        handle=row['handle'],old_caption=row['old_caption'],new_caption=row['new_caption'],
                        changed_at=row['changed_at'],
                    ) for row in batches],
                ))
        return jsonify(history=history)

    @app.post('/api/mlabs/captions-bulk/validate')
    def mlabs_captions_bulk_validate():
        data=request.get_json(silent=True) or {}
        updates=data.get('profiles')
        if not isinstance(updates,list) or len(updates)>10000:
            raise ValueError('A lista de legendas para validar é inválida.')
        catalog=caption_profiles()
        results=[]
        with bridge.lock,bridge.db() as db:
            for update in updates:
                if not isinstance(update,dict) or not isinstance(update.get('profile_id'),str) or not isinstance(update.get('caption'),str):
                    results.append(dict(profile_id='',errors=['Perfil ou legenda inválidos.'],warnings=[]))
                    continue
                profile_id=update['profile_id']
                caption=update['caption']
                errors=[]
                warnings=[]
                profile=catalog.get(profile_id)
                if not profile:
                    errors.append('Perfil removido ou arquivado.')
                elif not caption.strip():
                    errors.append('A legenda está vazia.')
                elif len(caption)>2200:
                    errors.append(f'A legenda tem {len(caption)} caracteres; o limite do Instagram é 2.200.')
                else:
                    try:
                        account=bridge.binding(profile_id)
                    except ValueError as error:
                        errors.append(str(error))
                    else:
                        current=bridge.caption_for_account(account,db)
                        if current==caption:
                            warnings.append('Essa legenda já está configurada neste perfil.')
                        used=db.execute(
                            '''SELECT 1 FROM caption_bulk_versions WHERE profile=?
                               AND (new_value=? OR old_effective=?) LIMIT 1''',
                            (profile_id,caption,caption),
                        ).fetchone()
                        if used and current!=caption:
                            warnings.append('Essa legenda já foi usada anteriormente neste perfil.')
                results.append(dict(profile_id=profile_id,errors=errors,warnings=warnings))
        return jsonify(results=results)

    @app.post('/api/mlabs/captions-bulk/apply')
    def mlabs_captions_bulk_apply():
        data=request.get_json(silent=True) or {}
        mode=data.get('mode')
        if mode not in ('default','default_and_pending','selected_pending'):
            raise ValueError('Escolha como aplicar as legendas deste lote.')
        updates=data.get('profiles')
        if not isinstance(updates,list) or not 1<=len(updates)<=10000:
            raise ValueError('Selecione ao menos um perfil identificado para aplicar.')
        by_profile={}
        for update in updates:
            if not isinstance(update,dict) or not isinstance(update.get('profile_id'),str):
                raise ValueError('Um dos perfis selecionados é inválido.')
            profile_id=update['profile_id']
            if profile_id in by_profile:
                raise ValueError('O lote contém mais de uma legenda para o mesmo perfil. Resolva a duplicidade primeiro.')
            caption=update.get('caption')
            if not isinstance(caption,str) or not caption.strip():
                raise ValueError('As legendas selecionadas não podem estar vazias.')
            if len(caption)>2200:
                raise ValueError('Uma legenda passou do limite de 2.200 caracteres do Instagram.')
            by_profile[profile_id]=caption
        batch_ids=data.get('batch_ids',[])
        if not isinstance(batch_ids,list) or any(not isinstance(item,str) for item in batch_ids):
            raise ValueError('A seleção de itens pendentes é inválida.')
        if len(batch_ids)>10000 or len(set(batch_ids))!=len(batch_ids):
            raise ValueError('A seleção de itens pendentes contém itens repetidos ou passou do limite seguro.')
        if mode=='selected_pending' and not batch_ids:
            raise ValueError('Selecione ao menos um item pendente para atualizar.')
        if mode!='selected_pending' and batch_ids:
            raise ValueError('Os itens selecionados só se aplicam ao modo “apenas itens pendentes”.')

        catalog=caption_profiles()
        unknown=set(by_profile)-set(catalog)
        if unknown:
            raise ValueError('Um perfil foi removido ou arquivado. Identifique o lote novamente.')
        accounts={}
        account_errors={}
        for profile_id in by_profile:
            try:accounts[profile_id]=bridge.binding(profile_id)
            except ValueError as error:account_errors[profile_id]=str(error)
        account_profiles={}
        for profile_id,account in accounts.items():
            account_profiles.setdefault(account,[]).append(profile_id)
        if any(len(profile_ids)>1 for profile_ids in account_profiles.values()):
            raise ValueError('Mais de um perfil do Studio aponta para a mesma conta mLabs. Corrija esse vínculo antes de aplicar legendas em lote.')
        profile_batch_ids={profile_id:[] for profile_id in by_profile}
        if mode=='selected_pending':
            with bridge.db() as db:
                for batch_id in batch_ids:
                    row=db.execute('SELECT id,account FROM batches WHERE id=?',(batch_id,)).fetchone()
                    if not row:
                        raise ValueError('Um dos itens pendentes não existe mais. Atualize a lista e selecione novamente.')
                    owner=next((profile_id for profile_id,account in accounts.items() if account==row['account']),None)
                    if owner is None:
                        raise ValueError('Selecione no lote o perfil dono de cada item pendente.')
                    profile_batch_ids[owner].append(batch_id)

        operation_id=uuid.uuid4().hex
        now=datetime.now().isoformat(timespec='seconds')
        profile_versions=[]
        batch_versions=[]
        profile_results=[]
        errors=[]
        with bridge.lock,bridge.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for index,(profile_id,caption) in enumerate(by_profile.items()):
                profile=catalog[profile_id]
                savepoint=f'caption_profile_{index}'
                if profile_id in account_errors:
                    errors.append(dict(profile_id=profile_id,handle=profile.get('handle') or '',error=account_errors[profile_id]))
                    continue
                account=accounts[profile_id]
                db.execute(f'SAVEPOINT {savepoint}')
                try:
                    key=bridge.caption_setting_key(account)
                    old_row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
                    old_present=bool(old_row)
                    old_value=(old_row['value'] or '') if old_row else ''
                    old_effective=bridge.caption_for_account(account,db)
                    profile_changed=False
                    if mode in ('default','default_and_pending') and (not old_present or old_value!=caption):
                        db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(key,caption))
                        profile_changed=True
                        profile_versions.append(dict(
                            profile_id=profile_id,handle=profile.get('handle') or '',name=profile.get('name') or '',
                            old_effective=old_effective,old_present=old_present,old_value=old_value,
                            new_present=True,new_value=caption,action='apply',
                        ))
                    changed_batches=[]
                    if mode=='default_and_pending':
                        candidates=caption_pending_batches(db,account)
                    elif mode=='selected_pending':
                        requested=profile_batch_ids.get(profile_id,[])
                        candidates=caption_pending_batches(db,account,requested)
                        found={row['id'] for row in candidates}
                        if found!=set(requested):
                            raise ValueError('Um item selecionado já iniciou o envio ou saiu da fila segura. Atualize e revise o lote.')
                    else:
                        candidates=[]
                    for batch in candidates:
                        if batch['caption']==caption:
                            continue
                        changed=db.execute(
                            'UPDATE batches SET caption=? WHERE id=? AND account=? AND status=? AND caption=?',
                            (caption,batch['id'],account,batch['status'],batch['caption']),
                        ).rowcount
                        if changed!=1:
                            raise ValueError('A fila mudou enquanto o lote era aplicado; nenhum item deste perfil foi alterado.')
                        changed_batches.append(batch)
                    for batch in changed_batches:
                        batch_versions.append(dict(
                            batch_id=batch['id'],profile_id=profile_id,handle=profile.get('handle') or batch['handle'],
                            old_caption=batch['caption'],new_caption=caption,
                        ))
                    db.execute(f'RELEASE SAVEPOINT {savepoint}')
                    profile_results.append(dict(
                        profile_id=profile_id,handle=profile.get('handle') or '',
                        updated_default=profile_changed,updated_batches=len(changed_batches),
                        unchanged=not profile_changed and not changed_batches,
                    ))
                except Exception as error:
                    db.execute(f'ROLLBACK TO SAVEPOINT {savepoint}')
                    db.execute(f'RELEASE SAVEPOINT {savepoint}')
                    # Remove snapshots collected before this profile failed.
                    profile_versions=[row for row in profile_versions if row['profile_id']!=profile_id]
                    batch_versions=[row for row in batch_versions if row['profile_id']!=profile_id]
                    errors.append(dict(profile_id=profile_id,handle=profile.get('handle') or '',error=str(error)))
            if profile_versions or batch_versions:
                summary=dict(
                    updated_profiles=len({row['profile_id'] for row in profile_versions}),
                    updated_batches=len(batch_versions),errors=len(errors),
                )
                db.execute(
                    '''INSERT INTO caption_bulk_operations(id,mode,kind,created_at,summary)
                       VALUES(?,?,'apply',?,?)''',
                    (operation_id,mode,now,json.dumps(summary,ensure_ascii=False)),
                )
                for row in profile_versions:
                    db.execute(
                        '''INSERT INTO caption_bulk_versions(
                           operation_id,profile,handle,name,old_effective,old_present,old_value,
                           new_present,new_value,changed_at,action) VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                        (operation_id,row['profile_id'],row['handle'],row['name'],row['old_effective'],
                         int(row['old_present']),row['old_value'],int(row['new_present']),row['new_value'],now,row['action']),
                    )
                for row in batch_versions:
                    db.execute(
                        '''INSERT INTO caption_bulk_batch_versions(
                           operation_id,batch_id,profile,handle,old_caption,new_caption,changed_at)
                           VALUES(?,?,?,?,?,?,?)''',
                        (operation_id,row['batch_id'],row['profile_id'],row['handle'],row['old_caption'],row['new_caption'],now),
                    )
            else:
                operation_id=''
            summary=dict(
                operation_id=operation_id or None,mode=mode,
                updated_profiles=len({row['profile_id'] for row in profile_versions}),
                updated_batches=len(batch_versions),errors=len(errors),
            )
        return jsonify(ok=not errors,**summary,profiles=profile_results,profile_errors=errors)

    @app.post('/api/mlabs/captions-bulk/undo')
    def mlabs_captions_bulk_undo():
        data=request.get_json(silent=True) or {}
        operation_id=data.get('id')
        if not isinstance(operation_id,str) or not operation_id:
            raise ValueError('Escolha uma atualização do histórico para desfazer.')
        undo_id=uuid.uuid4().hex
        now=datetime.now().isoformat(timespec='seconds')
        with bridge.lock,bridge.db() as db:
            db.execute('BEGIN IMMEDIATE')
            operation=db.execute('SELECT * FROM caption_bulk_operations WHERE id=?',(operation_id,)).fetchone()
            if not operation or operation['kind']=='undo':
                raise ValueError('Essa atualização não pode ser desfeita.')
            if operation['undone_at']:
                return jsonify(error='Essa atualização já foi desfeita.'),409
            versions=db.execute('SELECT * FROM caption_bulk_versions WHERE operation_id=? ORDER BY id',(operation_id,)).fetchall()
            batch_versions=db.execute('SELECT * FROM caption_bulk_batch_versions WHERE operation_id=? ORDER BY id',(operation_id,)).fetchall()
            conflicts=[]
            profile_accounts={}
            for version in versions:
                profile_id=version['profile']
                profile=app.editor.profile(profile_id)
                if not profile or profile.get('archived'):
                    conflicts.append(f'Perfil {version["handle"] or profile_id} foi removido ou arquivado.')
                    continue
                try:account=bridge.binding(profile_id)
                except ValueError:
                    conflicts.append(f'Perfil {version["handle"] or profile_id} não está mais conectado.')
                    continue
                profile_accounts[profile_id]=account
                key=bridge.caption_setting_key(account)
                current=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
                latest=db.execute('SELECT MAX(id) FROM caption_bulk_versions WHERE profile=?',(profile_id,)).fetchone()[0]
                if latest!=version['id'] or bool(current)!=bool(version['new_present']) or (
                    current and str(current['value'] or '')!=str(version['new_value'] or '')
                ):
                    conflicts.append(f'A legenda padrão de {version["handle"] or profile_id} mudou depois da atualização.')
            for version in batch_versions:
                current=db.execute('SELECT account,caption FROM batches WHERE id=?',(version['batch_id'],)).fetchone()
                latest=db.execute('SELECT MAX(id) FROM caption_bulk_batch_versions WHERE batch_id=?',(version['batch_id'],)).fetchone()[0]
                if latest!=version['id'] or not current or current['caption']!=version['new_caption']:
                    conflicts.append(f'Um item da fila de @{version["handle"]} mudou depois da atualização.')
                    continue
                safe=caption_pending_batches(db,current['account'],[version['batch_id']])
                if not safe:
                    conflicts.append(f'Um item de @{version["handle"]} já iniciou o envio e não pode ser desfeito com segurança.')
            if conflicts:
                return jsonify(error='Não desfiz para proteger alterações mais recentes.',conflicts=conflicts),409
            undo_profile_versions=[]
            for version in versions:
                account=profile_accounts[version['profile']]
                key=bridge.caption_setting_key(account)
                current=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
                old_effective=bridge.caption_for_account(account,db)
                if version['old_present']:
                    db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(key,version['old_value']))
                else:
                    db.execute('DELETE FROM settings WHERE key=?',(key,))
                undo_profile_versions.append(dict(
                    profile=version['profile'],handle=version['handle'],name=version['name'],
                    old_effective=old_effective,old_present=bool(current),
                    old_value=current['value'] if current else '',new_present=bool(version['old_present']),
                    new_value=version['old_value'],
                ))
            undo_batch_versions=[]
            for version in batch_versions:
                row=db.execute('SELECT account,status,caption FROM batches WHERE id=?',(version['batch_id'],)).fetchone()
                db.execute('UPDATE batches SET caption=? WHERE id=? AND caption=?',
                           (version['old_caption'],version['batch_id'],version['new_caption']))
                undo_batch_versions.append(dict(
                    batch_id=version['batch_id'],profile=version['profile'],handle=version['handle'],
                    old_caption=row['caption'],new_caption=version['old_caption'],
                ))
            summary=dict(updated_profiles=len(undo_profile_versions),updated_batches=len(undo_batch_versions),errors=0)
            db.execute(
                '''INSERT INTO caption_bulk_operations(id,mode,kind,created_at,undo_of,summary)
                   VALUES(?,?,'undo',?,?,?)''',
                (undo_id,operation['mode'],now,operation_id,json.dumps(summary,ensure_ascii=False)),
            )
            for row in undo_profile_versions:
                db.execute(
                    '''INSERT INTO caption_bulk_versions(
                       operation_id,profile,handle,name,old_effective,old_present,old_value,
                       new_present,new_value,changed_at,action) VALUES(?,?,?,?,?,?,?,?,?,?, 'undo')''',
                    (undo_id,row['profile'],row['handle'],row['name'],row['old_effective'],
                     int(row['old_present']),row['old_value'],int(row['new_present']),row['new_value'],now),
                )
            for row in undo_batch_versions:
                db.execute(
                    '''INSERT INTO caption_bulk_batch_versions(
                       operation_id,batch_id,profile,handle,old_caption,new_caption,changed_at)
                       VALUES(?,?,?,?,?,?,?)''',
                    (undo_id,row['batch_id'],row['profile'],row['handle'],row['old_caption'],row['new_caption'],now),
                )
            db.execute('UPDATE caption_bulk_operations SET undone_at=? WHERE id=?',(now,operation_id))
        return jsonify(ok=True,operation_id=undo_id,undo_of=operation_id,**summary)

    @app.post('/api/mlabs/captions-bulk/restore')
    def mlabs_captions_bulk_restore():
        data=request.get_json(silent=True) or {}
        try:version_id=int(data.get('version_id'))
        except (TypeError,ValueError):raise ValueError('Escolha uma versão do histórico para restaurar.')
        now=datetime.now().isoformat(timespec='seconds')
        operation_id=uuid.uuid4().hex
        with bridge.lock,bridge.db() as db:
            db.execute('BEGIN IMMEDIATE')
            version=db.execute('SELECT * FROM caption_bulk_versions WHERE id=?',(version_id,)).fetchone()
            if not version or version['action']=='undo':
                raise ValueError('A versão escolhida não está disponível para restauração.')
            profile=app.editor.profile(version['profile'])
            if not profile or profile.get('archived'):
                raise ValueError('O perfil desta versão foi removido ou arquivado.')
            account=bridge.binding(version['profile'])
            key=bridge.caption_setting_key(account)
            current=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
            current_effective=bridge.caption_for_account(account,db)
            restored=version['old_effective']
            if not restored.strip():
                raise ValueError('A versão antiga não tem uma legenda válida para restaurar.')
            if len(restored)>2200:
                raise ValueError('Essa versão antiga passou do limite atual de 2.200 caracteres.')
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(key,restored))
            summary=dict(updated_profiles=1,updated_batches=0,errors=0)
            db.execute(
                '''INSERT INTO caption_bulk_operations(id,mode,kind,created_at,summary)
                   VALUES(?,'default','restore',?,?)''',
                (operation_id,now,json.dumps(summary,ensure_ascii=False)),
            )
            db.execute(
                '''INSERT INTO caption_bulk_versions(
                   operation_id,profile,handle,name,old_effective,old_present,old_value,
                   new_present,new_value,changed_at,action) VALUES(?,?,?,?,?,?,?,?,?,?, 'restore')''',
                (operation_id,version['profile'],version['handle'],version['name'],current_effective,
                 int(bool(current)),current['value'] if current else '',1,restored,now),
            )
        return jsonify(ok=True,operation_id=operation_id,**summary,profile_id=version['profile'])

    def require_colab_app_header():
        if request.headers.get('X-Wallace-App') != '1': return jsonify(error='Requisição inválida.'),403
        return None

    def worker_lease(batch_id):
        supplied=request.headers.get('X-Wallace-Worker-Lease','')
        if not supplied:return None
        with bridge.db() as db: row=db.execute('SELECT lease_token FROM colab_remote_tasks WHERE batch=?',(batch_id,)).fetchone()
        if not row or not row['lease_token'] or not secrets.compare_digest(supplied,row['lease_token']):return None
        return supplied

    @app.post('/api/colab/task/<batch_id>/heartbeat')
    def colab_task_heartbeat(batch_id):
        denied=require_colab_app_header()
        if denied:return denied
        if not re.fullmatch(r'[A-Za-z0-9_-]{4,64}',batch_id):return jsonify(error='Tarefa inválida.'),400
        if not worker_lease(batch_id):return jsonify(error='Worker não autorizado para esta tarefa.'),403
        with bridge.db() as db:
            changed=db.execute("UPDATE colab_remote_tasks SET updated=? WHERE batch=? AND status IN ('claimed','prepared') AND lease_token!=''",(datetime.now().isoformat(timespec='seconds'),batch_id)).rowcount
        return (jsonify(ok=True),200) if changed else (jsonify(error='Lease encerrada.'),409)

    @app.post('/api/colab/get_task')
    def colab_get_task():
        denied=require_colab_app_header()
        if denied:return denied
        worker_id=str((request.get_json(silent=True) or {}).get('worker_id') or '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{4,64}',worker_id):return jsonify(error='Identificador de worker inválido.'),400
        with bridge.lock,bridge.db() as db:
            db.execute('BEGIN IMMEDIATE')
            bridge.expire_colab_leases(db)
            busy={r['account'] for r in db.execute("SELECT DISTINCT b.account FROM colab_remote_tasks t JOIN batches b ON b.id=t.batch WHERE t.status IN ('claimed','prepared') AND t.lease_token!=''").fetchall()}
            busy.update(r['account'] for r in bridge.running_entries(db))
            rows=db.execute("SELECT t.batch,b.account,b.handle,b.caption,b.publish_at,b.publish_mode,b.schedule_variant,b.cover_path,b.test_reels,b.test_reels_option FROM colab_remote_tasks t JOIN batches b ON b.id=t.batch WHERE t.status='queued' AND b.status='Aguardando Worker Colab' ORDER BY t.created,t.batch").fetchall()
            if len(busy)>=bridge.max_parallel:return jsonify(task=None)
            for b in rows:
                if b['account'] in busy:continue
                items=db.execute("SELECT id,path,fingerprint FROM items WHERE batch=? AND status='Na fila' ORDER BY rowid",(b['batch'],)).fetchall()
                if len(items)!=1:
                    db.execute("UPDATE colab_remote_tasks SET status='failed',updated=?,error='O lote precisa conter exatamente um vídeo.' WHERE batch=?",(datetime.now().isoformat(timespec='seconds'),b['batch']))
                    db.execute("UPDATE batches SET status='Falhou no Colab' WHERE id=?",(b['batch'],));continue
                item=items[0];path=Path(item['path']).resolve()
                if not path.is_file() or path.suffix.lower()!='.mp4' or path.stat().st_size>300_000_000:
                    db.execute("UPDATE colab_remote_tasks SET status='failed',updated=?,error='Arquivo MP4 ausente ou acima de 300 MB.' WHERE batch=?",(datetime.now().isoformat(timespec='seconds'),b['batch']))
                    db.execute("UPDATE batches SET status='Falhou no Colab' WHERE id=?",(b['batch'],));continue
                token=secrets.token_urlsafe(32);now=datetime.now().isoformat(timespec='seconds')
                db.execute("UPDATE colab_remote_tasks SET status='claimed',worker_id=?,lease_token=?,updated=?,error='' WHERE batch=? AND status='queued'",(worker_id,token,now,b['batch']))
                db.execute("UPDATE batches SET status='Executando no Colab' WHERE id=?",(b['batch'],))
                busy.add(b['account'])
                try:times=json.loads(b['publish_at'] or '[]')
                except (TypeError,ValueError):times=[]
                cover=Path(b['cover_path']).resolve() if b['cover_path'] else None
                return jsonify(task={'batch_id':b['batch'],'account_id':b['account'],'handle':b['handle'],'caption':b['caption'] or '', 'publish_mode':b['publish_mode'],'publish_at':times if isinstance(times,list) else [],'schedule_variant':b['schedule_variant'] or 'standard','test_reels':bool(b['test_reels']),'test_reels_option':b['test_reels_option'] or 'Manual','item_id':item['id'],'video_name':path.name,'video_size':path.stat().st_size,'video_sha256':item['fingerprint'],'has_cover':bool(cover and cover.is_file()),'cover_name':cover.name if cover and cover.is_file() else '', 'lease_token':token})
        return jsonify(task=None)

    @app.get('/api/colab/task/<batch_id>/asset/<asset_id>')
    def colab_task_asset(batch_id,asset_id):
        denied=require_colab_app_header()
        if denied:return denied
        if not re.fullmatch(r'[A-Za-z0-9_-]{4,64}',batch_id):return jsonify(error='Tarefa inválida.'),400
        if not worker_lease(batch_id):return jsonify(error='Worker não autorizado para esta tarefa.'),403
        with bridge.db() as db:
            if asset_id=='cover':
                row=db.execute('SELECT cover_path FROM batches WHERE id=?',(batch_id,)).fetchone();path=Path(row['cover_path']).resolve() if row and row['cover_path'] else None
            else:
                row=db.execute('SELECT path FROM items WHERE id=? AND batch=?',(asset_id,batch_id)).fetchone();path=Path(row['path']).resolve() if row else None
        allowed=('.jpg','.jpeg','.png') if asset_id=='cover' else ('.mp4',)
        if not path or not path.is_file() or path.suffix.lower() not in allowed:return jsonify(error='Arquivo da tarefa não encontrado.'),404
        if path.stat().st_size>300_000_000:return jsonify(error='Arquivo excede o limite de 300 MB.'),413
        return send_file(path,as_attachment=True,download_name=path.name,mimetype='application/octet-stream',max_age=0)

    @app.post('/api/colab/task/<batch_id>/status')
    def colab_task_status(batch_id):
        denied=require_colab_app_header()
        if denied:return denied
        if not re.fullmatch(r'[A-Za-z0-9_-]{4,64}',batch_id):return jsonify(error='Tarefa inválida.'),400
        if not worker_lease(batch_id):return jsonify(error='Worker não autorizado para esta tarefa.'),403
        data=request.get_json(silent=True) or {};state=data.get('status')
        if state not in ('prepared','published','scheduled','failed','review'):return jsonify(error='Estado de tarefa inválido.'),400
        message=str(data.get('message') or '')[:220];now=datetime.now().isoformat(timespec='seconds')
        with bridge.lock,bridge.db() as db:
            row=db.execute('SELECT status FROM colab_remote_tasks WHERE batch=?',(batch_id,)).fetchone()
            if not row:return jsonify(error='Tarefa remota não encontrada.'),404
            if state in ('published','scheduled') and row['status']!='prepared':return jsonify(error='Prepare a tarefa e confirme antes da ação final.'),409
            if state=='prepared':
                db.execute("UPDATE items SET status='Preparado no Colab' WHERE batch=? AND status IN ('Na fila','PREPARADO')",(batch_id,));db.execute("UPDATE batches SET status='Preparado no Colab' WHERE id=?",(batch_id,));next_status='prepared';lease='' if data.get('release') else request.headers.get('X-Wallace-Worker-Lease','')
            elif state=='published':
                db.execute("UPDATE items SET status='Enviado para publicação na mLabs' WHERE batch=?",(batch_id,));db.execute("UPDATE batches SET status='Concluído' WHERE id=?",(batch_id,));next_status='published';lease=''
            elif state=='scheduled':
                db.execute("UPDATE items SET status='Agendado na mLabs' WHERE batch=?",(batch_id,));db.execute("UPDATE batches SET status='Concluído' WHERE id=?",(batch_id,));next_status='scheduled';lease=''
            elif state=='review':
                db.execute("UPDATE items SET status='Conferir resultado' WHERE batch=?",(batch_id,));db.execute("UPDATE batches SET status='Confira resultado no Colab' WHERE id=?",(batch_id,));next_status='review';lease=''
            else:
                db.execute('UPDATE items SET status=? WHERE batch=?',('Falhou no Colab'+(': '+message if message else ''),batch_id));db.execute("UPDATE batches SET status='Falhou no Colab' WHERE id=?",(batch_id,));next_status='failed';lease=''
            db.execute('UPDATE colab_remote_tasks SET status=?,lease_token=?,updated=?,error=? WHERE batch=?',(next_status,lease,now,message,batch_id))
            if state=='scheduled':
                batch_account=db.execute('SELECT account FROM batches WHERE id=?',(batch_id,)).fetchone()
                if batch_account:bridge.mark_calendar_stale(db,batch_account['account'])
        return jsonify(ok=True,status=next_status)


    @app.get('/api/mlabs/features')
    def mlabs_features():
        return jsonify(publisher_features=dict(cover_caption=True,caption_per_profile=True,daynight_schedule=True,five_slot_schedule=True,free_distribution=True,test_reels=True))

    @app.get('/api/mlabs/calendar')
    def mlabs_calendar():return jsonify(bridge.calendar_state())

    @app.post('/api/mlabs/auto-sync-stale')
    def mlabs_auto_sync_stale():
        profiles=[p for p in (bridge.profile_provider() if bridge.profile_provider else []) if not p.get('archived')]
        return jsonify(sync_all=bridge.maybe_start_calendar_auto_sync(profiles))

    @app.get('/api/mlabs/cover/<filename>')
    def mlabs_cover_image(filename):
        if not re.fullmatch(r'cover_[a-f0-9]{32}\.jpg',filename):
            raise ValueError('Arquivo de capa inválido.')
        path=(bridge.root/'covers'/filename).resolve()
        if path.parent!=(bridge.root/'covers').resolve() or not path.is_file():
            raise ValueError('Arquivo de capa não encontrado.')
        return send_file(path,mimetype='image/jpeg',max_age=0)

    @app.get('/api/mlabs/cover')
    def mlabs_account_cover():
        profile_id=request.args.get('profile','')
        profile=app.editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha um perfil ativo para consultar a capa fixa.')
        account=bridge.binding(profile_id)
        key=bridge.cover_setting_key(account)
        with bridge.db() as db:
            row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
            path=bridge.cover_for_account(account,db)
        source=('profile' if row and path else 'none' if row else 'default' if path else 'none')
        return jsonify(
            profile=profile_id,
            cover_path=path,
            cover_url=f'/api/mlabs/cover/{Path(path).name}' if path else '',
            source=source,
        )

    @app.post('/api/mlabs/cover')
    def mlabs_upload_cover():
        profile_id=request.form.get('profile','')
        profile=app.editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha um perfil ativo antes de definir a capa fixa.')
        account=bridge.binding(profile_id)
        uploaded=request.files.get('file')
        if not uploaded or not uploaded.filename:
            raise ValueError('Escolha uma imagem PNG ou JPEG para a capa.')
        suffix=Path(uploaded.filename).suffix.lower()
        if suffix not in ('.png','.jpg','.jpeg'):
            raise ValueError('A capa precisa estar em PNG ou JPEG.')
        raw=uploaded.stream.read(24*1024*1024+1)
        if not raw or len(raw)>24*1024*1024:
            raise ValueError('A imagem está vazia ou excede 24 MB.')
        try:
            from PIL import Image
            import io
            with Image.open(io.BytesIO(raw)) as source:
                if source.format not in ('PNG','JPEG'):
                    raise ValueError('Escolha uma imagem PNG ou JPEG válida.')
                source.load()
                image=source.convert('RGBA') if 'A' in source.getbands() else source.convert('RGB')
            if image.mode=='RGBA':
                background=Image.new('RGB',image.size,(255,255,255))
                background.paste(image,mask=image.getchannel('A'))
                image=background
            image.thumbnail((1080,1920),Image.Resampling.LANCZOS)
            output=io.BytesIO()
            quality=92
            while True:
                output.seek(0);output.truncate(0)
                image.save(output,format='JPEG',quality=quality,optimize=True,progressive=True)
                if output.tell()<=7_800_000:
                    break
                if quality>62:
                    quality-=8
                else:
                    image=image.resize((max(1,int(image.width*.88)),max(1,int(image.height*.88))),Image.Resampling.LANCZOS)
                    quality=78
                if image.width<320 or image.height<320:
                    raise ValueError('Não foi possível reduzir a capa para o limite aceito pela mLabs.')
            cover_dir=bridge.root/'covers'
            cover_dir.mkdir(parents=True,exist_ok=True)
            path=cover_dir/f'cover_{uuid.uuid4().hex}.jpg'
            path.write_bytes(output.getvalue())
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError('Não consegui abrir essa imagem. Envie um PNG ou JPEG válido.') from exc
        with bridge.lock,bridge.db() as db:
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                       (bridge.cover_setting_key(account),str(path.resolve())))
            bridge.cleanup_runtime(db)
            updated=db.execute(
                """UPDATE batches SET cover_path=? WHERE account=?
                   AND status NOT IN ('Concluído','Falhou')
                   AND id NOT IN (SELECT batch FROM runtime)""",
                (str(path.resolve()),account),
            ).rowcount
        return jsonify(profile=profile_id,cover_path=str(path.resolve()),cover_url=f'/api/mlabs/cover/{path.name}',converted=True,updated_batches=updated)

    @app.delete('/api/mlabs/cover')
    def mlabs_clear_cover():
        data=request.get_json(silent=True) or {}
        profile_id=str(data.get('profile') or '')
        profile=app.editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha um perfil ativo para remover a capa fixa.')
        account=bridge.binding(profile_id)
        with bridge.lock,bridge.db() as db:
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                       (bridge.cover_setting_key(account),''))
            bridge.cleanup_runtime(db)
            updated=db.execute(
                """UPDATE batches SET cover_path='' WHERE account=?
                   AND status NOT IN ('Concluído','Falhou')
                   AND id NOT IN (SELECT batch FROM runtime)""",
                (account,),
            ).rowcount
        return jsonify(ok=True,profile=profile_id,updated_batches=updated)

    @app.get('/api/mlabs/caption')
    def mlabs_account_caption():
        profile_id=request.args.get('profile','')
        profile=app.editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha um perfil ativo para consultar a legenda fixa.')
        account=bridge.binding(profile_id)
        key=bridge.caption_setting_key(account)
        with bridge.db() as db:
            row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
            caption=bridge.caption_for_account(account,db)
        source='profile' if row else 'default' if caption else 'none'
        return jsonify(profile=profile_id,caption=caption,source=source)

    @app.get('/api/mlabs/publish-preferences')
    def mlabs_publish_preferences():
        profile_id=request.args.get('profile','')
        network=request.args.get('network','instagram')
        profile=app.editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha um perfil ativo para consultar o padrão de publicação.')
        if network not in ('instagram','facebook_page'):
            raise ValueError('Escolha Instagram ou Página do Facebook.')
        account=bridge.binding(profile_id)
        key=bridge.schedule_preferences_key(account,network)
        with bridge.db() as db:
            row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        if not row:
            return jsonify(profile=profile_id,network=network,saved=False)
        try:
            value=json.loads(row['value'])
        except (TypeError,ValueError):
            value={}
        if not isinstance(value,dict):value={}
        return jsonify(profile=profile_id,network=network,saved=True,**value)

    @app.post('/api/mlabs/publish-preferences')
    def mlabs_save_publish_preferences():
        data=request.get_json(silent=True) or {}
        profile_id=str(data.get('profile') or '')
        network=str(data.get('network') or 'instagram')
        profile=app.editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha um perfil ativo antes de salvar o padrão de publicação.')
        if network not in ('instagram','facebook_page'):
            raise ValueError('Escolha Instagram ou Página do Facebook.')
        modes=('same','spread','daynight','five_slots','free') if network=='instagram' else ('same','spread','free')
        mode=data.get('mode')
        if mode not in modes:
            raise ValueError('Escolha um modo de agendamento válido antes de salvar.')
        def valid_times(name,count):
            values=data.get(name)
            if not isinstance(values,list) or len(values)!=count or any(
                not isinstance(item,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',item)
                for item in values
            ):
                raise ValueError('Confira os horários antes de salvar o padrão deste perfil.')
            return values
        times=valid_times('times',5)
        daynight_times=valid_times('daynight_times',10)
        five_slot_times=(valid_times('five_slot_times',5) if 'five_slot_times' in data
                         else ['09:00','11:00','14:00','17:00','20:00'])
        facebook_times=valid_times('facebook_times',30)
        try:
            daily_limit=int(data.get('daily_limit',10))
        except (TypeError,ValueError):
            raise ValueError(f'O limite diário precisa estar entre 1 e {MAX_PLANNED_REELS_PER_DAY:,}.')
        maximum_daily_limit=MAX_PLANNED_REELS_PER_DAY if network=='instagram' and mode=='free' else 30
        if not 1<=daily_limit<=maximum_daily_limit:
            raise ValueError(f'O limite diário precisa estar entre 1 e {maximum_daily_limit:,}.')
        value=dict(mode=mode,times=times,daynight_times=daynight_times,five_slot_times=five_slot_times,
                   facebook_times=facebook_times,daily_limit=daily_limit)
        account=bridge.binding(profile_id)
        with bridge.lock,bridge.db() as db:
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(
                bridge.schedule_preferences_key(account,network),json.dumps(value,ensure_ascii=False),
            ))
        return jsonify(ok=True,profile=profile_id,network=network,saved=True,**value)

    @app.get('/api/mlabs/test-reels')
    def mlabs_test_reels_state():
        profile_id=request.args.get('profile','')
        profile=app.editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha um perfil ativo para consultar Reels de teste.')
        account=bridge.binding(profile_id)
        with bridge.db() as db:
            available=bridge.test_reels_available(account,db)
        return jsonify(profile=profile_id,available=available)

    @app.post('/api/mlabs/caption')
    def mlabs_save_account_caption():
        data=request.get_json(silent=True) or {}
        profile_id=str(data.get('profile') or '')
        profile=app.editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha um perfil ativo antes de salvar a legenda fixa.')
        caption=data.get('caption','')
        if not isinstance(caption,str):
            raise ValueError('Digite uma legenda válida.')
        caption=caption.strip()
        if len(caption)>2200:
            raise ValueError('A legenda pode ter no máximo 2.200 caracteres.')
        account=bridge.binding(profile_id)
        with bridge.lock,bridge.db() as db:
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                       (bridge.caption_setting_key(account),caption))
            bridge.cleanup_runtime(db)
            updated=db.execute(
                """UPDATE batches SET caption=? WHERE account=?
                   AND status NOT IN ('Concluído','Falhou')
                   AND id NOT IN (SELECT batch FROM runtime)""",
                (caption,account),
            ).rowcount
        return jsonify(ok=True,profile=profile_id,caption=caption,source='profile',updated_batches=updated)

    @app.post('/api/mlabs/<action>')
    def mlabs_action(action):
        data=request.get_json(silent=True) or {}
        if action=='save-caption':
            caption=str(data.get('caption') or '').strip()
            if len(caption)>2200:raise ValueError('A legenda pode ter no máximo 2.200 caracteres.')
            with bridge.db() as db:
                if caption:db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('default_caption',?)",(caption,))
                else:db.execute("DELETE FROM settings WHERE key='default_caption'")
            return jsonify(ok=True)
        if action=='sync-calendar-all':
            return jsonify(sync_all=bridge.start_sync_all(data.get('months',3)))
        if action=='stop-sync-calendar-all':
            return jsonify(sync_all=bridge.stop_sync_all())
        if action=='sync-calendar':
            with bridge.lock:
                if bridge.sync_all_state.get('running'):
                    raise ValueError('Aguarde a sincronização de todos os perfis terminar.')
            profile=app.editor.profile(data.get('profile'))
            if not profile or profile.get('archived'):raise ValueError('Escolha um perfil ativo.')
            return jsonify(bridge.sync_calendar(profile['id'],data.get('months',3)))
        if action=='reset-access':
            profile=app.editor.profile(data.get('profile'))
            if not profile or profile.get('archived'):raise ValueError('Escolha um perfil ativo.')
            return jsonify(bridge.rotate_access(profile['id']))
        if action=='verify-access':
            profile=app.editor.profile(data.get('profile'))
            if not profile or profile.get('archived'):raise ValueError('Escolha um perfil ativo.')
            return jsonify(bridge.verify_access(profile['id'],data.get('months',3)))
        if action=='set-expiry':
            profile=app.editor.profile(data.get('profile'))
            if not profile or profile.get('archived'):raise ValueError('Escolha um perfil ativo.')
            expires_on=data.get('expires_on','')
            if not isinstance(expires_on,str):raise ValueError('Informe uma data de validade válida.')
            return jsonify(bridge.save_access_expiry(profile['id'],expires_on))
        if action=='test-reels-availability':
            profile=app.editor.profile(data.get('profile'))
            if not profile or profile.get('archived'):
                raise ValueError('Escolha um perfil ativo para registrar a disponibilidade de Reels de teste.')
            available=data.get('available')
            if not isinstance(available,bool):
                raise ValueError('Informe se Reels de teste está disponível nesta conta.')
            account=bridge.binding(profile['id'])
            with bridge.db() as db:
                key=bridge.test_reels_setting_key(account)
                if available:
                    db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(key,'1'))
                else:
                    db.execute('DELETE FROM settings WHERE key=?',(key,))
            return jsonify(profile=profile['id'],available=available)
        if action=='send':
            pre_profile=app.editor.profile(data.get('profile'))
            pre_paths=data.get('paths',[])
            pre_mode=data.get('mode','scheduled')
            pre_variant=data.get('schedule_variant')
            needs_calendar=(pre_mode not in ('now','test_reels') or
                            (pre_mode!='test_reels' and pre_variant!='free' and isinstance(pre_paths,list) and len(pre_paths)>5))
            if data.get('executor','windows')!='colab' and pre_profile and not pre_profile.get('archived') and needs_calendar:
                # Local execution can refresh mLabs here; Colab tasks must not open a Windows browser.
                bridge.ensure_calendar_fresh(pre_profile['id'],max_age_seconds=CALENDAR_FRESH_SECONDS,months=3)
        elif action=='start':
            # Resuming an already-created batch must not open a second calendar
            # browser or require a fresh date scan. Its saved schedule is reused
            # below; expired slots are adjusted from the persisted calendar data.
            pass
        dispatch=False
        open_profile=None
        with bridge.lock, bridge.db() as db:
            if action=='scan':
                folder=Path(data.get('folder',''))
                if not folder.is_dir():raise ValueError('Escolha uma pasta existente.')
                paths=sorted(str(p.resolve()) for p in folder.iterdir() if p.is_file() and p.suffix.lower()=='.mp4')
                if not paths:raise ValueError('A pasta não contém vídeos MP4.')
                return jsonify(paths=paths)
            if action=='link':
                if not app.editor.profile(data.get('profile')):raise ValueError('Salve o perfil primeiro.')
                if data.get('account') not in {a['id'] for a in bridge.accounts()}:raise ValueError('Conta inválida.')
                db.execute('INSERT OR REPLACE INTO links VALUES(?,?)',(data['profile'],data['account']))
            elif action=='open-account':
                profile=app.editor.profile(data.get('profile'))
                if not profile or profile.get('archived'):raise ValueError('Escolha um perfil ativo.')
                open_profile=profile['id']
            elif action=='send':
                executor=data.get('executor','windows')
                if executor not in ('windows','colab'):raise ValueError('Escolha Windows ou Worker Colab.')
                requested_mode=data.get('mode','scheduled')
                raw_now_count=data.get('now_count',0)
                profile=app.editor.profile(data.get('profile'))
                if not profile or profile.get('archived'):raise ValueError('Escolha um perfil ativo.')
                account=bridge.binding(profile['id'])
                blocked=bridge.access_block_reason(db,account)
                if blocked:raise ValueError(blocked)
                paths=data.get('paths',[])
                if not isinstance(paths,list) or not paths or len(set(paths))!=len(paths):raise ValueError('Escolha 1 ou mais vídeos diferentes.')
                if executor=='colab' and len(paths)!=1:raise ValueError('O Worker Colab aceita um vídeo por lote; envie cada vídeo em uma tarefa separada.')
                if any(not isinstance(p,str) or not Path(p).is_file() or Path(p).suffix.lower()!='.mp4' for p in paths):raise ValueError('Escolha arquivos MP4 existentes.')
                publish_at=data.get('publish_at')
                requested_variant=data.get('schedule_variant')
                schedule_variant=(requested_variant if requested_variant in ('daynight','five_slots','free') and (requested_mode in ('scheduled','mixed') or requested_variant=='free') else 'standard')
                network=profile.get('platform','instagram')
                if network not in ('instagram','facebook_page'):
                    network='instagram'
                raw_daily_limit=data.get('daily_limit',10 if network=='facebook_page' else 5)
                if isinstance(raw_daily_limit,bool) or not isinstance(raw_daily_limit,int):
                    raise ValueError(f'Informe um limite diário entre 1 e {MAX_PLANNED_REELS_PER_DAY:,}.')
                if network=='facebook_page':
                    daily_limit=max(1,min(30,raw_daily_limit))
                elif schedule_variant=='free':
                    daily_limit=max(1,min(MAX_INSTAGRAM_REELS_PER_DAY,raw_daily_limit))
                else:
                    daily_limit=25 if schedule_variant=='five_slots' else 10 if schedule_variant=='daynight' else 5
                if network=='facebook_page' and requested_mode=='test_reels':
                    raise ValueError('Reels de teste está disponível apenas para perfis Instagram confirmados.')
                caption=str(data.get('caption') or '').strip()
                if len(caption)>2200:
                    raise ValueError('A nova legenda pode ter no máximo 2.200 caracteres.')
                if not caption:
                    caption=bridge.caption_for_account(account,db)
                cover_path=bridge.cover_for_account(account,db)
                if schedule_variant=='daynight' and (not isinstance(publish_at,list) or len(publish_at)<10):
                    raise ValueError('Configure os 5 horários do dia e os 5 da noite.')
                if schedule_variant=='five_slots' and (not isinstance(publish_at,list) or len(publish_at)<min(len(paths),25)):
                    raise ValueError('Configure os cinco horários com até cinco Reels em cada um.')
                if schedule_variant=='five_slots' and network!='instagram':
                    raise ValueError('A distribuição de cinco horários está disponível somente para perfis Instagram.')
                bids=[]

                if requested_mode=='test_reels':
                    if not bridge.test_reels_available(account,db):
                        raise ValueError('Confirme primeiro que Reels de teste está disponível nesta conta da mLabs.')
                    option=str(data.get('test_reels_option') or 'Manual').strip()
                    if option.casefold().startswith('auto'):
                        option='Automatico'
                    elif option.casefold()=='manual':
                        option='Manual'
                    else:
                        raise ValueError('Escolha Manual ou Automático para Reels de teste.')
                    existing=bridge.resumable_batch(
                        db,account,paths,'now','standard',cover_path,caption,
                        test_reels=True,test_reels_option=option,
                    )
                    bid=existing or bridge.enqueue(
                        profile,account,[dict(state='Concluído',path=p) for p in paths],[],
                        'now','standard',cover_path,caption,test_reels=True,test_reels_option=option,
                    )
                    bids.append(bid)
                elif requested_mode=='mixed':
                    if schedule_variant!='free':
                        raise ValueError('A publicação mista exige a distribuição livre.')
                    if not isinstance(raw_now_count,int) or isinstance(raw_now_count,bool) or raw_now_count<1 or raw_now_count>=len(paths):
                        raise ValueError('Escolha quantos Reels publicar agora e distribua ao menos um Reel restante.')
                    if not isinstance(publish_at,list) or len(publish_at)!=len(paths)-raw_now_count:
                        raise ValueError('Distribua todos os Reels restantes antes de continuar.')
                    now_paths=paths[:raw_now_count]
                    later_paths=paths[raw_now_count:]
                    existing_now=bridge.resumable_batch(db,account,now_paths,'now','standard',cover_path,caption,network=network)
                    bid_now=existing_now or bridge.enqueue(
                        profile,account,[dict(state='Concluído',path=p) for p in now_paths],[],'now','standard',cover_path,caption,network=network,daily_limit=daily_limit
                    )
                    bids.append(bid_now)
                    existing_later=bridge.resumable_batch(db,account,later_paths,'scheduled','free',cover_path,caption,publish_at,network=network)
                    bid_later=existing_later or bridge.enqueue(
                        profile,account,[dict(state='Concluído',path=p) for p in later_paths],publish_at,'scheduled','free',cover_path,caption,network=network,daily_limit=daily_limit
                    )
                    bids.append(bid_later)
                elif requested_mode=='now' and len(paths)>5 and schedule_variant!='free':
                    now_paths=paths[:5]
                    later_paths=paths[5:]
                    later_publish_at=publish_at if isinstance(publish_at,list) and publish_at else None
                    if not later_publish_at:
                        first_day=(datetime.now()+timedelta(days=1)).date().isoformat()
                        later_publish_at=[f'{first_day}T09:00']*daily_limit

                    existing_now=bridge.resumable_batch(db,account,now_paths,'now','standard',cover_path,caption,network=network)
                    bid_now=existing_now or bridge.enqueue(
                        profile,account,[dict(state='Concluído',path=p) for p in now_paths],[],'now','standard',cover_path,caption,network=network,daily_limit=daily_limit
                    )
                    bids.append(bid_now)

                    existing_later=bridge.resumable_batch(db,account,later_paths,'scheduled','standard',cover_path,caption,later_publish_at,network=network)
                    bid_later=existing_later or bridge.enqueue(
                        profile,account,[dict(state='Concluído',path=p) for p in later_paths],later_publish_at,'scheduled','standard',cover_path,caption,network=network,daily_limit=daily_limit
                    )
                    bids.append(bid_later)
                else:
                    if requested_mode not in ('now','scheduled'):
                        raise ValueError('Modo de publicação inválido.')
                    expected_schedule=publish_at if schedule_variant=='free' else None
                    existing=bridge.resumable_batch(db,account,paths,requested_mode,schedule_variant,cover_path,caption,expected_schedule,network=network)
                    bid=existing or bridge.enqueue(
                        profile,account,[dict(state='Concluído',path=p) for p in paths],publish_at,requested_mode,schedule_variant,cover_path,caption,network=network,daily_limit=daily_limit
                    )
                    bids.append(bid)

                for bid in bids:
                    if executor=='colab':
                        now=datetime.now().isoformat(timespec='seconds')
                        db.execute("INSERT OR IGNORE INTO colab_remote_tasks(batch,status,created,updated) VALUES(?,'queued',?,?)",(bid,now,now))
                        db.execute("UPDATE batches SET status='Aguardando Worker Colab' WHERE id=?",(bid,))
                    else:
                        db.execute('DELETE FROM colab_remote_tasks WHERE batch=?',(bid,))
                        db.execute("UPDATE batches SET status='Aguardando vaga' WHERE id=?",(bid,))
                dispatch=executor=='windows'
                if getattr(app,'cleanup',None):app.cleanup.edit_requeued(paths)
            elif action=='start':
                bid=data.get('batch')
                row=db.execute('SELECT id,account FROM batches WHERE id=?',(bid,)).fetchone()
                if not row:raise ValueError('Lote inválido.')
                if db.execute('SELECT 1 FROM colab_remote_tasks WHERE batch=?',(bid,)).fetchone():raise ValueError('Este lote aguarda o Worker Colab; inicie o notebook para consumi-lo.')
                blocked=bridge.access_block_reason(db,row['account'])
                if blocked:raise ValueError(blocked)
                bridge.refresh_expired_schedule(db,bid)
                db.execute("UPDATE batches SET status='Aguardando vaga' WHERE id=?",(bid,))
                dispatch=True
            elif action in ('continue','stop'):
                bid=data.get('batch')
                row=db.execute('SELECT status FROM batches WHERE id=?',(bid,)).fetchone()
                if not row:raise ValueError('Lote inválido.')
                if action=='continue' and not row['status'].startswith('Confira'):raise ValueError('O lote não está aguardando confirmação.')
                db.execute('INSERT OR REPLACE INTO controls VALUES(?,?)',(bid,action))
            elif action=='delete':
                bridge.delete_batch(db,data.get('batch'))
            elif action=='clear':
                removed=bridge.clear_activities(db)
                return jsonify(ok=True,removed=removed)
            elif action=='resolve':
                result=data.get('result')
                item=data.get('item')
                if result=='retry_failed':
                    row=db.execute("SELECT b.id AS batch FROM items i JOIN batches b ON b.id=i.batch WHERE i.id=? AND i.status LIKE 'Falhou:%'",(item,)).fetchone()
                    if row and db.execute('SELECT 1 FROM runtime WHERE batch=?',(row['batch'],)).fetchone():
                        raise ValueError('Aguarde o encerramento deste lote.')
                    if not row:raise ValueError('Falha recuperável não encontrada. Atualize a tela e tente novamente.')
                    db.execute("UPDATE items SET status='Na fila' WHERE id=? AND status LIKE 'Falhou:%'",(item,))
                    db.execute("UPDATE batches SET status='Aguardando vaga' WHERE id=?",(row['batch'],))
                    dispatch=True
                    row=None
                else:
                    row=db.execute('SELECT b.id AS batch,b.account,b.publish_mode FROM items i JOIN batches b ON b.id=i.batch WHERE i.id=? AND i.status=?',(item,'Conferir resultado')).fetchone()
                if row and db.execute('SELECT 1 FROM runtime WHERE batch=?',(row['batch'],)).fetchone():
                    raise ValueError('Aguarde o encerramento deste lote.')
                if result!='retry_failed':
                    if not row:raise ValueError('Vídeo pendente de conferência não encontrado.')
                    accepted='Enviado para publicação na mLabs (conferido por você)' if row['publish_mode']=='now' else 'Agendado na mLabs (conferido por você)'
                    status={'accepted':accepted,'retry':'Na fila'}.get(result)
                    if not status:raise ValueError('Resultado inválido.')
                    db.execute("UPDATE items SET status=? WHERE id=? AND status='Conferir resultado'",(status,item))
                    if result=='accepted' and row['publish_mode']=='scheduled':
                        bridge.mark_calendar_stale(db,row['account'])
            else:raise ValueError('Ação inválida.')
        if dispatch:bridge.dispatch_waiting()
        if open_profile:return jsonify(bridge.open_review(open_profile))
        return jsonify(ok=True)
