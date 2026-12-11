"""Automatic retention for files created by Wallace Studio itself."""
import json
import hashlib
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

RETENTION_SECONDS=3600
LOW_DISK_THRESHOLD_BYTES=10*1024**3
LOW_DISK_RETENTION_SECONDS=120

class Cleanup:
    def __init__(self, root, editor, mlabs):
        self.root=Path(root)
        self.editor=editor
        self.mlabs=mlabs
        self.file=self.root/'studio_cleanup.sqlite3'
        self.lock=threading.RLock()
        self._fingerprint_cache={}
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY,kind TEXT NOT NULL,size INTEGER NOT NULL,modified INTEGER NOT NULL,eligible REAL,accepted REAL)')

    @contextmanager
    def db(self):
        connection=sqlite3.connect(self.file,timeout=20)
        try:
            with connection:yield connection
        finally:connection.close()

    def track(self, path, kind):
        path=Path(path).resolve()
        if kind not in ('original','viral','edit') or path.suffix.lower()!='.mp4':return
        try:stat=path.stat()
        except OSError:return
        if not path.is_file():return
        with self.lock,self.db() as db:
            db.execute('INSERT OR IGNORE INTO files(path,kind,size,modified) VALUES(?,?,?,?)',
                       (str(path),kind,stat.st_size,stat.st_mtime_ns))
            # A source reused by a new download/flow is live again. Reset any
            # old retention clock so low-disk cleanup cannot remove it before
            # its newly queued mLabs item has been accepted.
            if kind in ('original','viral'):
                db.execute('UPDATE files SET eligible=NULL,accepted=NULL WHERE path=?',(str(path),))
        for key in [key for key in self._fingerprint_cache if key[0]==str(path)]:
            self._fingerprint_cache.pop(key,None)

    def _fingerprint(self, path, stat):
        """Hash an unchanged file once so cleanup can match it to mLabs' upload."""
        key=(str(path),stat.st_size,stat.st_mtime_ns)
        cached=self._fingerprint_cache.get(key)
        if cached:return cached
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(1024*1024),b''):
                digest.update(block)
        value=digest.hexdigest()
        if len(self._fingerprint_cache)>=4096:
            self._fingerprint_cache.clear()
        self._fingerprint_cache[key]=value
        return value

    def mark_source_eligible(self, path):
        """Start retention for an original whose derived clip replaced it."""
        path=str(Path(path).resolve())
        with self.lock,self.db() as db:
            db.execute("UPDATE files SET eligible=COALESCE(eligible,?) WHERE path=? AND kind='original'",
                       (time.time(),path))

    def edit_requeued(self, paths):
        with self.lock,self.db() as db:
            db.executemany("UPDATE files SET accepted=NULL,eligible=NULL WHERE path=? AND kind='edit'",
                           [(str(Path(path).resolve()),) for path in paths])

    def export_completed(self, payload, results):
        sources=payload['sources']
        with self.lock,self.db() as db:
            for job in results:
                if job['state']!='Concluído':continue
                source=sources.get(job['id'])
                if source:
                    db.execute("UPDATE files SET eligible=? WHERE path=? AND kind IN ('original','viral') AND eligible IS NULL",
                               (time.time(),str(Path(source['path']).resolve())))
                path=Path(job.get('path','')).resolve()
                if path.is_file():
                    stat=path.stat()
                    db.execute('INSERT OR IGNORE INTO files(path,kind,size,modified,eligible,accepted) VALUES(?,?,?,?,?,?)',
                               (str(path),'edit',stat.st_size,stat.st_mtime_ns,None,None))

    def _render_needed(self, path):
        with self.editor.db() as db:
            rows=db.execute("SELECT payload FROM render_queue WHERE status IN ('Na fila','Renderizando','Pausado')").fetchall()
        return any(path==str(Path(source['path']).resolve()) for row in rows
                   for source in json.loads(row[0])['sources'].values())

    def _backfill_completed_sources(self):
        """Track old Studio downloads whose successful renders predate retention tracking."""
        downloads=(self.root/'downloads').resolve()
        with self.editor.db() as db:
            fingerprints={row[0] for row in db.execute('SELECT DISTINCT fingerprint FROM exports')}
        if not fingerprints:return
        with self.editor.lock:
            sources=[dict(source) for source_id,source in self.editor.sources.items() if source_id in fingerprints]
        now=time.time()
        for source in sources:
            try:
                path=Path(source['path']).resolve()
                path.relative_to(downloads)
                if path.suffix.casefold()!='.mp4' or not path.is_file():continue
                if not ('.wsclip_' in path.name.casefold() or '_encurtado_' in path.name.casefold()
                        or re.search(r'_parte\d+-de-\d+_',path.name,re.I)):
                    continue
                stat=path.stat()
                with self.db() as db:
                    db.execute("INSERT OR IGNORE INTO files(path,kind,size,modified,eligible) VALUES(?,?,?,?,?)",
                               (str(path),'original',stat.st_size,stat.st_mtime_ns,now))
                    db.execute("UPDATE files SET eligible=COALESCE(eligible,?) WHERE path=? AND kind IN ('original','viral')",
                               (now,str(path)))
            except (KeyError,OSError,ValueError,sqlite3.Error):
                continue

    def _edit_due(self, path, accepted, stored_due):
        with self.mlabs.db() as db:
            rows=db.execute('SELECT i.status FROM items i JOIN batches b ON b.id=i.batch WHERE i.path=?',(path,)).fetchall()
        # Never infer an upload from an old retention timestamp. A local edit
        # is eligible only while mLabs has a matching, confirmed item record.
        if not rows:return None
        for row in rows:
            if not (row['status'].startswith('Agendado na mLabs') or row['status'].startswith('Enviado para publicação na mLabs')):
                return None
        # mLabs now has the uploaded copy as soon as it confirms the schedule.
        # Keep only the local file until that confirmation is recorded.
        return accepted

    def _remove_empty_download_folders(self, path):
        downloads=(self.root/'downloads').resolve()
        current=Path(path).parent.resolve()
        removed=[]
        try:
            current.relative_to(downloads)
        except ValueError:
            return removed
        while current!=downloads:
            try:
                current.rmdir()
            except OSError:
                break
            removed.append(str(current))
            current=current.parent
        return removed

    def _remove_empty_profile_folders(self):
        downloads=self.root/'downloads'
        if not downloads.is_dir():return []
        removed=[]
        for folder in downloads.iterdir():
            if not folder.is_dir() or not (folder.name.startswith('@') or folder.name.endswith('_editados')):
                continue
            # A retry also clears folders that became empty after an earlier
            # sweep but still contained an unrelated temporary file then.
            for current,dirs,files in os.walk(folder,topdown=False):
                path=Path(current)
                if path==folder:continue
                try:path.rmdir();removed.append(str(path))
                except OSError:pass
            try:folder.rmdir();removed.append(str(folder))
            except OSError:pass
        return removed

    def sweep(self):
        """Delete only exact, unchanged files owned by this Studio after their safe point."""
        removed_files=[]
        with self.lock:
            self._backfill_completed_sources()
            with self.db() as db:
                rows=db.execute('SELECT path,kind,size,modified,eligible,accepted FROM files').fetchall()
            # Keep every local MP4 referenced by an item that is not yet
            # confirmed in mLabs. This includes retries and uncertain results.
            # If the queue cannot be read, skip deletion for this sweep.
            try:
                with self.mlabs.db() as db:
                    queue_paths=db.execute('''SELECT path,fingerprint,status,batch
                        FROM items''').fetchall()
                    pending_mlabs=set()
                    accepted_fingerprints={}
                    failed_batches=set()
                    batch_directories={}
                    for row in queue_paths:
                        if not row['path']:
                            continue
                        key=str(Path(row['path']).resolve())
                        batch_id=str(row['batch'] or '')
                        if batch_id:
                            batch_directories.setdefault(batch_id,set()).add(str(Path(key).parent))
                        status=str(row['status'] or '')
                        if status.startswith('Agendado na mLabs') or status.startswith('Enviado para publicação na mLabs'):
                            fingerprint=str(row['fingerprint'] or '')
                            if fingerprint:
                                accepted_fingerprints.setdefault(key,set()).add(fingerprint)
                        else:
                            pending_mlabs.add(key)
                            if batch_id:
                                failed_batches.add(batch_id)
                    blocked_cleanup_dirs={
                        directory
                        for batch_id in failed_batches
                        for directory in batch_directories.get(batch_id,set())
                    }
                queue_readable=True
            except (OSError,sqlite3.Error):
                pending_mlabs=set();accepted_fingerprints={};blocked_cleanup_dirs=set();queue_readable=False
            now=time.time()
            try:low_disk=shutil.disk_usage(self.root).free<LOW_DISK_THRESHOLD_BYTES
            except OSError:low_disk=False
            source_retention=LOW_DISK_RETENTION_SECONDS if low_disk else RETENTION_SECONDS
            rows.sort(key=lambda row:(row[4] if row[4] is not None else float('inf'),row[5] if row[5] is not None else float('inf')))
            # Treat each output folder atomically: if any tracked MP4 in it is
            # still pending, failed, uncertain, changed, or used by a render,
            # keep every sibling file so the batch can be reviewed/retried.
            for path,kind,size,modified,eligible,accepted in rows:
                try:
                    target=Path(path)
                    folder=str(target.parent.resolve())
                    resolved=str(target.resolve())
                    if resolved in pending_mlabs or self._render_needed(path):
                        blocked_cleanup_dirs.add(folder)
                        continue
                    if not target.is_file():
                        continue
                    stat=target.stat()
                    if stat.st_size!=size or stat.st_mtime_ns!=modified:
                        blocked_cleanup_dirs.add(folder)
                        continue
                    expected=accepted_fingerprints.get(resolved,set())
                    if expected:
                        if self._fingerprint(target,stat) not in expected:
                            blocked_cleanup_dirs.add(folder)
                    elif kind=='edit' or (kind in ('original','viral') and eligible is None):
                        blocked_cleanup_dirs.add(folder)
                except Exception:
                    blocked_cleanup_dirs.add(str(Path(path).parent.resolve()))
            for path,kind,size,modified,eligible,accepted in rows:
                try:
                    target=Path(path)
                    if (not queue_readable or str(target.resolve()) in pending_mlabs
                            or str(target.parent.resolve()) in blocked_cleanup_dirs):
                        continue
                    if not target.is_file():
                        with self.db() as db:db.execute('DELETE FROM files WHERE path=?',(path,))
                        continue
                    stat=target.stat()
                    if stat.st_size!=size or stat.st_mtime_ns!=modified:continue
                    if self._render_needed(path):continue
                    current_fingerprint=''
                    expected_fingerprints=accepted_fingerprints.get(str(target.resolve()),set())
                    if expected_fingerprints:
                        try:current_fingerprint=self._fingerprint(target,stat)
                        except OSError:continue
                    confirmed_current_upload=bool(current_fingerprint and current_fingerprint in expected_fingerprints)
                    if kind in ('original','viral'):
                        if eligible is None:
                            if not confirmed_current_upload:continue
                            eligible=now
                            with self.db() as db:db.execute('UPDATE files SET eligible=? WHERE path=?',(eligible,path))
                        if not confirmed_current_upload and now<eligible+source_retention:continue
                    else:
                        if not confirmed_current_upload:continue
                        if accepted is None:
                            accepted=now
                            with self.db() as db:db.execute('UPDATE files SET accepted=? WHERE path=?',(accepted,path))
                        if accepted is None:continue
                        due=self._edit_due(path,accepted,eligible)
                        if due is None:continue
                        if eligible!=due:
                            with self.db() as db:db.execute('UPDATE files SET eligible=? WHERE path=?',(due,path))
                        if now<due:continue
                    target.unlink()
                    with self.db() as db:db.execute('DELETE FROM files WHERE path=?',(path,))
                    removed_files.append(path)
                    self._remove_empty_download_folders(path)
                except (OSError,ValueError,KeyError,sqlite3.Error):
                    continue
        if removed_files:
            removed={str(Path(path).resolve()) for path in removed_files}
            with self.editor.lock:
                for sid,source in list(self.editor.sources.items()):
                    if str(Path(source['path']).resolve()) in removed:self.editor.sources.pop(sid,None)
        self._remove_empty_profile_folders()
        return removed_files

def register_cleanup(app, studio):
    cleanup=Cleanup(studio.root,app.editor,app.mlabs)
    app.cleanup=studio.cleanup=app.editor.cleanup=cleanup
    def worker():
        while True:
            try:cleanup.sweep()
            except Exception:pass
            threading.Event().wait(15)
    threading.Thread(target=worker,daemon=True,name='wallace-file-cleanup').start()
