"""Onlypult LAB bridge: durable baskets, existing render pipeline, read-only render handoff.

This module does not publish, open browser windows or bypass mLabs.
"""
import json
import re
import hashlib
import secrets
import sqlite3
import threading
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit

from flask import jsonify, request, send_file
from wallace_core import Video

_DOMAINS = (
    "kwai.com", "kwai-video.com", "kwaiapp.com", "kwai.cn",
    "dailymotion.com", "dai.ly", "instagram.com", "youtube.com",
    "youtu.be", "youtube-nocookie.com", "tiktok.com",
)
_ACTIVE = {"Aguardando download", "Baixando e preparando", "Renderizando", "Na fila de render"}
_DIRECT_ACTIVE = {"Pronto para mLabs", "Enviando à mLabs", "Na fila mLabs", "Conferir resultado"}
_TERMINAL = {"Concluído", "Concluído com falhas", "Falhou", "Cancelado"}
_EDITOR_ACTIVE = {"Na fila", "Renderizando", "Pausado"}
_DOWNLOAD_FLOW = {"Aguardando download", "Baixando e preparando"}
_FLOW_START_GRACE_SECONDS = 45
_MAX_PER_PROFILE = 200
_REVIEW_PENDING = "Pendente para agendar no mLabs"
_REVIEW_MODE = "radar_review"


def _allowed_url(url):
    if not isinstance(url, str) or len(url) > 2048:
        return False
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").casefold().strip(".")
        return parsed.scheme == "https" and (
            any(host == d or host.endswith("." + d) for d in _DOMAINS)
        ) and not parsed.username and not parsed.password
    except ValueError:
        return False


def _video_from_draft(draft):
    if not isinstance(draft, dict):
        raise ValueError("Vídeo inválido.")
    video_id = draft.get("id")
    url = draft.get("url")
    if not isinstance(video_id, str) or not (1 <= len(video_id) <= 256):
        raise ValueError("Um vídeo está sem ID válido.")
    if not _allowed_url(url):
        raise ValueError("Link de origem não reconhecido. Faça uma nova busca antes de produzir.")
    network = str(draft.get("network") or "Kwai").strip().casefold()
    if network not in ("kwai", "instagram", "dailymotion", "youtube shorts", "youtube"):
        raise ValueError("Rede não suportada pelo fluxo.")
    def number(name):
        value = draft.get(name)
        if value is None or isinstance(value, bool):
            return None
        return value if isinstance(value, (int, float)) and 0 <= value < 1e12 else None

    # Validate the requested segment before the ordinary downloader runs.
    cut_start=draft.get("clipStart")
    cut_length=draft.get("clipLength")
    cut_source_id=draft.get("clipSourceId")
    if any(x is not None for x in (cut_start,cut_length,cut_source_id)):
        import math
        original_duration=draft.get("sourceDuration")
        if (not isinstance(cut_start,(int,float)) or isinstance(cut_start,bool) or
            not isinstance(cut_length,(int,float)) or isinstance(cut_length,bool) or
            not isinstance(original_duration,(int,float)) or isinstance(original_duration,bool) or
            not all(math.isfinite(x) for x in (cut_start,cut_length,original_duration)) or
            not (0<=cut_start<=1800) or not (10<=cut_length<=58) or
            not (60<original_duration<=3600) or cut_start+cut_length>original_duration+0.1 or
            not isinstance(cut_source_id,str) or not (1<=len(cut_source_id)<=128) or
            video_id!=cut_source_id+'__wsclip_'+str(int(cut_start))):
            raise ValueError("Plano de recorte invalido. Refaca a busca.")
    return Video(
        id=video_id, url=url, title=str(draft.get("title") or "Vídeo")[:500],
        author=str(draft.get("author") or "")[:200],
        views=number("views"), likes=number("likes"),
        comments=number("comments"), shares=number("shares"),
        published=number("published"), velocity=number("velocity"),
        duration=number("duration"),
        source="YouTube Shorts" if network.startswith("youtube") else network,
        # A public source URL will be resolved by the EXISTING downloader.
        media=[], covers=[], needs_resolve=True,
        clip_start=float(cut_start) if cut_start is not None else None,
        clip_length=float(cut_length) if cut_length is not None else None,
        clip_source_id=cut_source_id or '',
    )


class OnlypultFlow:
    def __init__(self, app, studio):
        self.app, self.studio = app, studio
        self.path = Path(studio.root) / "studio_onlypult_flow.sqlite3"
        self.lock = threading.RLock()
        self.review_schedule_lock = threading.RLock()
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS flows(
                id TEXT PRIMARY KEY,profile TEXT NOT NULL,handle TEXT NOT NULL,
                count INTEGER NOT NULL,created REAL NOT NULL,status TEXT NOT NULL,
                render_queue_id TEXT NOT NULL DEFAULT '',error TEXT NOT NULL DEFAULT '',
                selection_hash TEXT NOT NULL DEFAULT ''
            )""")
            columns={row[1] for row in db.execute("PRAGMA table_info(flows)")}
            if "selection_hash" not in columns:
                db.execute("ALTER TABLE flows ADD COLUMN selection_hash TEXT NOT NULL DEFAULT ''")
            # New flows retain explicit source-video -> Editor-source mappings.
            # Do not attempt to guess mappings for older batches.
            db.execute("""CREATE TABLE IF NOT EXISTS flow_items(
                flow_id TEXT NOT NULL,
                profile TEXT NOT NULL,
                video_id TEXT NOT NULL,
                source_ids TEXT NOT NULL DEFAULT '[]',
                rendered INTEGER NOT NULL DEFAULT 0,
                updated REAL NOT NULL DEFAULT 0,
                PRIMARY KEY(flow_id,video_id)
            )""")

    def db(self):
        from contextlib import closing
        return self._connection()

    def _connection(self):
        class Context:
            def __init__(self, path):
                self.path = path
            def __enter__(self):
                self.connection = sqlite3.connect(self.path, timeout=15)
                self.connection.row_factory = sqlite3.Row
                self.connection.__enter__()
                return self.connection
            def __exit__(self, *args):
                try:
                    return self.connection.__exit__(*args)
                finally:
                    self.connection.close()
        return Context(self.path)

    def _write(self, flow_id, status=None, queue=None, error=None):
        parts, params = [], []
        for column, value in (("status", status), ("render_queue_id", queue), ("error", error)):
            if value is not None:
                parts.append(column+"=?");params.append(value)
        if not parts:
            return
        with self.lock, self.db() as db:
            db.execute("UPDATE flows SET "+",".join(parts)+" WHERE id=?", (*params, flow_id))

    def _review_context(self, queue_id):
        if not isinstance(queue_id,str) or len(queue_id)!=32 or any(c not in "0123456789abcdef" for c in queue_id):
            return None
        with self.app.editor.db() as db:
            row=db.execute("SELECT payload FROM render_queue WHERE id=?",(queue_id,)).fetchone()
        if not row:return None
        try:payload=json.loads(row[0] or "{}")
        except (TypeError,ValueError):return None
        context=payload.get("review_context") if isinstance(payload,dict) else None
        return context if isinstance(context,dict) and context.get("workflow_mode")==_REVIEW_MODE else None

    def _queue_for(self, record):
        if record["render_queue_id"]:
            return record["render_queue_id"]
        # Existing Editor.start_export creates its render_queue record before Studio's
        # download callback runs. Associate by profile and creation timestamp.
        with self.app.editor.db() as db:
            rows = db.execute(
                "SELECT id,created FROM render_queue WHERE profile=? AND created>=? ORDER BY created DESC LIMIT 4",
                (record["profile"], record["created"] - 2),
            ).fetchall()
        return rows[0][0] if rows else ""

    @staticmethod
    def _profile_key(value):
        if not isinstance(value, str):
            return ""
        return value.strip().strip("/").removeprefix("@").casefold()

    def _profile_has_live_download(self, profile_id, handle):
        """Check the real Studio download queue instead of trusting old flow rows."""
        studio = self.studio
        lock = getattr(studio, "lock", None)
        if lock is None:
            return False
        profile_keys = {self._profile_key(profile_id), self._profile_key(handle)} - {""}
        with lock:
            active = {self._profile_key(x) for x in (getattr(studio, "active_download_profiles", set()) or set())}
            pending = list(getattr(studio, "pending_batches", []) or [])
            is_downloading = bool(getattr(studio, "busy", False)) and getattr(studio, "operation", "") == "Baixando vídeos"
        if active & profile_keys:
            return True
        for batch in pending:
            if not isinstance(batch, dict):
                continue
            queued = {self._profile_key(x) for x in (batch.get("download_profiles") or [])}
            queued.add(self._profile_key(batch.get("profile_target")))
            if profile_keys & queued:
                return True
        # If a download is running without a known account, block conservatively.
        return is_downloading and not active

    def _editor_queue_for_profile(self, profile_id):
        with self.app.editor.db() as db:
            row = db.execute(
                "SELECT id,status FROM render_queue WHERE profile=? AND status IN (?,?,?) ORDER BY created DESC LIMIT 1",
                (profile_id, *_EDITOR_ACTIVE),
            ).fetchone()
        if row:
            return row[0], row[1]
        return "", ""

    def _release_unstarted_flow(self, flow_id):
        """Cancel a proven pre-download orphan so the exact basket can be retried.

        Only the stale state written by _render_state when the download worker has
        disappeared qualifies. A render queue, imported source, rendered item, or
        any other failure keeps the duplicate guard in place for manual review.
        """
        with self.lock, self.db() as db:
            row = db.execute(
                "SELECT * FROM flows WHERE id=?", (flow_id,)
            ).fetchone()
            if (not row or row["status"] != "Conferir render" or row["render_queue_id"]
                    or not str(row["error"] or "").startswith(
                        "Não há download ativo para este fluxo")):
                return False
            if time.time() - float(row["created"] or 0) <= _FLOW_START_GRACE_SECONDS:
                return False
            items = db.execute(
                "SELECT source_ids,rendered FROM flow_items WHERE flow_id=?", (flow_id,)
            ).fetchall()
            if not items or any(
                int(item["rendered"] or 0) != 0 or
                (str(item["source_ids"] or "[]").strip() not in ("", "[]"))
                for item in items
            ):
                return False

        # A queue may have been created just before its ID was saved on the flow.
        if (self._queue_for(row)
                or self._profile_has_live_download(row["profile"], row["handle"])):
            return False
        live_queue_id, live_queue_status = self._editor_queue_for_profile(row["profile"])
        if live_queue_id and live_queue_status in _EDITOR_ACTIVE:
            return False

        with self.lock, self.db() as db:
            changed = db.execute(
                "UPDATE flows SET status='Cancelado',error=? WHERE id=? AND status='Conferir render' "
                "AND render_queue_id='' AND error LIKE ?",
                ("Fluxo interrompido antes do download; liberado para nova tentativa.",
                 flow_id, "Não há download ativo para este fluxo%"),
            ).rowcount
        return bool(changed)

    def _render_state(self, record):
        # Direct mLabs batches have no Editor queue by design. Their persisted
        # flow status is already the source of truth and must not be converted
        # into a missing-render warning.
        if record.get("status") in _DIRECT_ACTIVE:
            return {"status": record.get("status"), "paths": [], "completed": 0,
                    "failed": 0, "error": record.get("error", "")}
        flow_status = record["status"]
        queue_id = record["render_queue_id"]
        if flow_status in _DOWNLOAD_FLOW:
            active = self._profile_has_live_download(record["profile"], record.get("handle", ""))
            live_queue_id, live_queue_status = self._editor_queue_for_profile(record["profile"])
            # Keep a just-created flow protected while enqueue_batch hands it to
            # the existing worker. After that, the live Studio queue is the source
            # of truth; a persisted status alone must never block the profile.
            if active or time.time() - float(record["created"] or 0) <= _FLOW_START_GRACE_SECONDS:
                return {"status": flow_status, "paths": [], "completed": 0, "failed": 0}
            if live_queue_id:
                return {"status": live_queue_status, "paths": [], "completed": 0, "failed": 0}
            message = "Não há download ativo para este fluxo; confira os itens no Editor antes de reenviar."
            self._write(record["id"], status="Conferir render", error=message)
            return {"status": "Conferir render", "paths": [], "completed": 0, "failed": 0, "error": message}
        if (not queue_id and flow_status in ("Conferir render", "Na fila de render", "Renderizando")
                and time.time() - float(record["created"] or 0) <= 600):
            # Recover the short window where the Editor created its queue but
            # the callback had not yet persisted its ID on the flow record.
            queue_id = self._queue_for(record)
            if queue_id:
                self._write(record["id"], status="Na fila de render", queue=queue_id, error="")
        if not queue_id:
            if flow_status in _ACTIVE:
                if time.time() - float(record["created"] or 0) <= _FLOW_START_GRACE_SECONDS:
                    return {"status": flow_status, "paths": [], "completed": 0, "failed": 0}
                message = "A fila de render deste fluxo não foi encontrada; confira o Editor antes de reenviar."
                self._write(record["id"], status="Conferir render", error=message)
                return {"status": "Conferir render", "paths": [], "completed": 0, "failed": 0, "error": message}
            return {"status": flow_status, "paths": [], "completed": 0, "failed": 0}
        with self.app.editor.db() as db:
            row = db.execute("SELECT status,results,payload FROM render_queue WHERE id=?", (queue_id,)).fetchone()
        if not row:
            active_exports = getattr(self.app.editor, "active_exports", {}) or {}
            editor_lock = getattr(self.app.editor, "lock", None)
            if editor_lock:
                with editor_lock:
                    worker_active = queue_id in active_exports
            else:
                worker_active = queue_id in active_exports
            if worker_active:
                return {"status": flow_status, "paths": [], "completed": 0, "failed": 0}
            message = "A fila de render deste fluxo não existe mais; confira o Editor antes de reenviar."
            self._write(record["id"], status="Conferir render", error=message)
            return {"status": "Conferir render", "paths": [], "completed": 0, "failed": 0, "error": message}
        try:
            jobs = json.loads(row[1] or "[]")
        except (ValueError, TypeError):
            jobs = []
        try:
            payload=json.loads(row[2] or "{}")
        except (ValueError,TypeError):
            payload={}
        review=payload.get("review_context") if isinstance(payload,dict) else None
        if isinstance(review,dict) and review.get("workflow_mode")==_REVIEW_MODE and review.get("flow_id")==record["id"]:
            if row[0] in ("Concluído","Concluído com falhas","Cancelado"):
                self.on_render_completed(dict(id=queue_id,status=row[0],results=jobs,review_context=review))
                review=self._review_context(queue_id) or review
            paths = [str(Path(j["path"]).resolve()) for j in jobs if isinstance(j, dict)
                     and j.get("state") == "Concluído" and j.get("validated") is True
                     and isinstance(j.get("path"), str) and Path(j["path"]).is_file()
                     and Path(j["path"]).suffix.lower() == ".mp4"]
            failed=sum(1 for j in jobs if isinstance(j,dict) and j.get("state")!="Concluído")
            review_status=review.get("schedule_status") or row[0]
            if row[0] in _EDITOR_ACTIVE:
                review_status=row[0]
            return {"status":review_status,"paths":paths,"completed":len(paths),"failed":failed,
                    "error":review.get("message",""),"review_mode":True}
        paths = [str(Path(j["path"]).resolve()) for j in jobs if isinstance(j, dict)
                 and j.get("state") == "Concluído" and isinstance(j.get("path"), str)
                 and Path(j["path"]).is_file() and Path(j["path"]).suffix.lower() == ".mp4"]
        failed = sum(1 for j in jobs if isinstance(j, dict) and j.get("state") == "Falhou")
        status = row[0]
        if status in _EDITOR_ACTIVE:
            return {"status": status, "paths": paths, "completed": len(paths), "failed": failed}
        if status in _TERMINAL:
            self._write(record["id"], status=status)
        elif status != flow_status:
            self._write(record["id"], status="Conferir render",
                        error="A fila de render terminou sem um estado final reconhecido; confira o Editor.")
            status = "Conferir render"
        return {"status": status, "paths": paths, "completed": len(paths), "failed": failed}

    def _associate_sources(self, flow_id, profile_id, successful_ids):
        """Save exact source identities after Editor import and queue submission.

        This must run before Studio swaps its in-memory download job collection.
        Import succeeded does NOT imply successful rendering.
        """
        successes = set(successful_ids)
        with self.studio.lock:
            downloads = {
                vid: [str(Path(x).resolve()) for x in
                      (self.studio.jobs.get(vid, {}).get("outputs") or [])]
                for vid in successes
            }
        with self.app.editor.lock:
            source_to_id = {
                str(Path(src["path"]).resolve()): sid
                for sid, src in self.app.editor.sources.items()
                if isinstance(src, dict) and isinstance(src.get("path"), str)
            }
        with self.lock, self.db() as db:
            for vid, paths in downloads.items():
                matched = list(dict.fromkeys(source_to_id[path] for path in paths
                                             if path in source_to_id))
                if not matched:
                    continue
                db.execute(
                    "UPDATE flow_items SET source_ids=?,updated=? WHERE flow_id=? AND profile=? AND video_id=?",
                    (json.dumps(matched), time.time(), flow_id, profile_id, vid)
                )

    def _completed_items(self, record, *, persist=False, cleanup=False):
        """Verify final MP4 output by *exact Editor source ID*.

        Only flow_items created by the new scheme qualify. Never infer completion
        from queue-wide counts, a successful download, or old historical flows.
        State reads are deliberately side-effect free; only a render-completion
        callback may persist completion and clean verified items from a basket.
        """
        with self.lock, self.db() as db:
            rows = db.execute(
                "SELECT video_id,source_ids,rendered FROM flow_items WHERE flow_id=? AND profile=?",
                (record["id"], record["profile"])
            ).fetchall()
        if not rows:
            return {"completed_video_ids": [], "completed_paths": [], "tracked_video_count": 0}

        all_sources=set()
        decoded=[]
        for item in rows:
            try:
                sources=json.loads(item["source_ids"] or "[]")
            except (TypeError,ValueError):
                sources=[]
            if not isinstance(sources,list):
                sources=[]
            sources=[x for x in sources if isinstance(x,str) and x]
            decoded.append((item["video_id"],sources,bool(item["rendered"])))
            all_sources.update(sources)

        by_source={}
        if all_sources:
            # Render exports are persisted even if the Editor queue is cleared.
            with self.app.editor.db() as db:
                for source in all_sources:
                    rows_for_source=db.execute(
                        "SELECT path FROM exports WHERE profile=? AND fingerprint=? AND created>=? ORDER BY created DESC LIMIT 5",
                        (record["profile"],source,record["created"]-60)
                    ).fetchall()
                    for row in rows_for_source:
                        path=Path(row[0])
                        if path.suffix.casefold()==".mp4" and path.is_file():
                            by_source[source]=str(path.resolve())
                            break
        finished=[]
        new_finished=[]
        ready_paths=[]
        for vid,sources,was_done in decoded:
            paths=[by_source[src] for src in sources if src in by_source]
            if sources and len(paths)==len(sources):
                finished.append(vid)
                if not was_done:
                    new_finished.append(vid)
            if paths and len(paths)==len(sources):
                ready_paths.extend(paths)
        if new_finished and persist:
            with self.lock, self.db() as db:
                db.executemany(
                    "UPDATE flow_items SET rendered=1,updated=? WHERE flow_id=? AND video_id=?",
                    [(time.time(),record["id"],vid) for vid in new_finished]
                )
            # Only a worker completion may clean a basket. A missing queue does
            # not tell us whether the historical flow was waiting for review.
            if cleanup and record.get("render_queue_id") and not self._is_review_flow(record.get("render_queue_id")):
                self.app.baskets.remove(record["profile"],new_finished)
        return {
            "completed_video_ids": finished,
            "completed_paths": list(dict.fromkeys(ready_paths)),
            "tracked_video_count": len(decoded),
        }

    def _is_review_flow(self, queue_id):
        context=self._review_context(queue_id)
        return bool(context and context.get("flow_id"))

    def state(self):
        with self.lock, self.db() as db:
            rows = db.execute("SELECT * FROM flows ORDER BY created DESC LIMIT 120").fetchall()
        result = []
        for item in rows:
            record = dict(item)
            try:
                record.update(self._render_state(record))
            except (OSError, ValueError, sqlite3.Error):
                record["paths"] = []
                record["completed"] = 0
                record["failed"] = 0
            try:
                verified=self._completed_items(record)
                # The export ledger is the safe fallback if the Editor queue
                # has already been cleared or the in-memory results are gone.
                saved_paths=verified.pop("completed_paths")
                record.update(verified)
                current=record.get("paths") or []
                if saved_paths:
                    record["paths"]=list(dict.fromkeys([*current,*saved_paths]))
                    record["completed"]=len(record["paths"])
                    error_text=record.get("error") if isinstance(record.get("error"),str) else ""
                    if not record.get("render_queue_id") or error_text.startswith("A fila de render"):
                        done=len(record.get("completed_video_ids") or [])
                        total=int(record.get("count") or record.get("tracked_video_count") or 0)
                        recovered_status="Concluído" if total and done>=total else "Concluído com falhas"
                        missing=max(0,total-done)
                        message=(f"Fila do Editor ausente; {done} vídeo(s) recuperados do histórico de MP4s."
                                 if not missing else
                                 f"Fila do Editor ausente; {done} vídeo(s) recuperados e {missing} sem MP4 confirmado. "
                                 "Os arquivos recuperados estão disponíveis para produção; os demais precisam de nova renderização.")
                        self._write(record["id"],status=recovered_status,error=message)
                        record["status"]=recovered_status
                        record["error"]=message
                        record["failed"]=missing
            except (OSError, ValueError, sqlite3.Error) as exc:
                record["cleanup_error"]=str(exc)[:180]
                record["completed_video_ids"]=[]
                record["tracked_video_count"]=0
            result.append(record)
        return result

    def activity_state(self):
        """Return compact, current basket-flow activity for the Studio overview.

        The full flow state also resolves completed MP4 paths for the conveyor
        gallery. The overview only needs active statuses, so avoid scanning old
        history and touching media files on every dashboard refresh.
        """
        active_statuses = tuple(sorted(_ACTIVE | _DIRECT_ACTIVE))
        with self.lock, self.db() as db:
            rows = db.execute(
                "SELECT id,profile,handle,count,created,status,render_queue_id,error "
                "FROM flows WHERE status IN (" + ",".join("?" for _ in active_statuses) + ") "
                "ORDER BY created DESC LIMIT 120",
                active_statuses,
            ).fetchall()

        result = []
        for item in rows:
            record = dict(item)
            try:
                record.update(self._render_state(record))
            except (OSError, ValueError, sqlite3.Error) as exc:
                record["status"] = "Conferir render"
                record["error"] = str(exc)[:180]
                record["completed"] = 0
                record["failed"] = 0
            if record.get("status") not in _ACTIVE | _DIRECT_ACTIVE | _EDITOR_ACTIVE:
                continue
            # Never expose render paths, media URLs, or private queue payloads.
            result.append({key: record.get(key) for key in (
                "id", "profile", "handle", "count", "created", "status",
                "completed", "failed", "error",
            ) if record.get(key) is not None})
        return result

    def import_baskets(self, entries):
        if not isinstance(entries, list) or not entries:
            raise ValueError("Escolha ao menos uma cesta.")
        checked, errors = [], []
        seen_profiles = set()
        for basket in entries:
            if not isinstance(basket, dict):
                raise ValueError("Cesta inválida.")
            profile = self.app.editor.profile(basket.get("profile"))
            if not profile or profile.get("archived"):
                raise ValueError("Uma das contas não está ativa.")
            if profile["id"] in seen_profiles:
                raise ValueError("Cada perfil pode aparecer uma única vez no lote.")
            seen_profiles.add(profile["id"])
            items = basket.get("videos")
            if not isinstance(items, list) or not (1 <= len(items) <= _MAX_PER_PROFILE):
                raise ValueError("Cada cesta deve ter de 1 a 200 vídeos.")
            converted = []
            for raw in items:
                vid = raw.get("id") if isinstance(raw, dict) else None
                # Prefer real Studio records, which preserve direct media URLs.
                original = self.studio.records.get(vid) if isinstance(vid, str) else None
                if original is not None and _allowed_url(original.url):
                    converted.append(original)
                else:
                    converted.append(_video_from_draft(raw))
            checked.append((profile, converted))
        with self.lock:
            for profile, records in checked:
                current = self.app.baskets.records(profile["id"])
                existing = {v.id for v in current}
                if len(existing | {v.id for v in records}) > _MAX_PER_PROFILE:
                    raise ValueError("A cesta excede 200 vídeos para " + profile["handle"])
            for profile, records in checked:
                self.app.baskets.add(profile["id"], records)
        return [{"profile": p["id"], "handle": p["handle"], "count": len(v)} for p, v in checked]

    def on_render_completed(self, render_job):
        context=render_job.get("review_context") if isinstance(render_job,dict) else None
        queue_id=str(render_job.get("id") or "")
        if not queue_id or render_job.get("status") not in _TERMINAL:
            return
        review_mode=(isinstance(context,dict) and context.get("workflow_mode")==_REVIEW_MODE)
        flow_id=str(context.get("flow_id") or "") if review_mode else ""
        if review_mode and (not flow_id or context.get("schedule_status") in (
                _REVIEW_PENDING,"Agendando no mLabs","Na fila mLabs","Concluído com falhas")):
            return
        with self.review_schedule_lock:
            with self.lock,self.db() as db:
                if review_mode:
                    flow=db.execute("SELECT * FROM flows WHERE id=?",(flow_id,)).fetchone()
                else:
                    flow=db.execute("SELECT * FROM flows WHERE render_queue_id=? ORDER BY created DESC LIMIT 1",(queue_id,)).fetchone()
            if not flow or (flow["render_queue_id"] and flow["render_queue_id"]!=queue_id):
                return
            flow=dict(flow)
            verified=self._completed_items(flow,persist=True,cleanup=not review_mode)
            results=render_job.get("results") if isinstance(render_job.get("results"),list) else []
            valid=[]
            for item in results:
                if not isinstance(item,dict) or item.get("state")!="Concluído" or item.get("validated") is not True:
                    continue
                path=Path(item.get("path") or "")
                if path.suffix.casefold()==".mp4" and path.is_file():valid.append(item)
            failed=max(0,len(results)-len(valid))
            if not review_mode:
                total=int(flow.get("count") or verified.get("tracked_video_count") or len(results))
                completed=len(verified.get("completed_video_ids") or [])
                failed=max(failed,total-completed)
                status="Concluído" if total and completed>=total and failed==0 else "Concluído com falhas"
                message=(f"Renderização concluída: {completed} de {total} vídeo(s) confirmados."
                         if status=="Concluído" else
                         f"Renderização concluída: {completed} de {total} vídeo(s) confirmados; {failed} precisam de nova tentativa.")
                self._write(flow["id"],status=status,queue=queue_id,error=message)
                return
            status=_REVIEW_PENDING if valid else "Concluído com falhas"
            message=(f"Renderização concluída: {len(valid)} Reel(s) aguardam seu agendamento no mLabs."
                     if valid else "A renderização terminou sem MP4 validado. Confira os erros no Preview em Lote.")
            if valid and failed:message+=f" {failed} item(ns) tiveram falha e continuam identificados na revisão."
            self.app.editor.update_review_context(queue_id,status,message)
            self._write(flow_id,status=status,queue=queue_id,error=message)

    def validate_review_edit_target(self, target):
        if not isinstance(target,dict):raise ValueError("O vínculo para editar este Reel é inválido.")
        queue_id=str(target.get("queue_id") or "")
        source_id=str(target.get("source_id") or "")
        flow_id=str(target.get("flow_id") or "")
        profile_id=str(target.get("profile_id") or "")
        if (len(queue_id)!=32 or any(c not in "0123456789abcdef" for c in queue_id)
                or not 1<=len(source_id)<=128 or any(not (c.isalnum() or c in "_-") for c in source_id)
                or len(flow_id)!=24 or any(c not in "0123456789abcdef" for c in flow_id)):
            raise ValueError("O Reel selecionado não pode ser vinculado para edição.")
        render=next((job for job in self.app.editor.queue_state() if job.get("id")==queue_id),None)
        context=render.get("review_context") if render else None
        if (not isinstance(context,dict) or context.get("workflow_mode")!=_REVIEW_MODE
                or context.get("flow_id")!=flow_id or context.get("profile_id")!=profile_id
                or context.get("schedule_status")!=_REVIEW_PENDING):
            raise ValueError("Este Reel não está mais aguardando revisão antes do agendamento.")
        pair=next((item for item in render.get("results",[]) if isinstance(item,dict) and item.get("id")==source_id),None)
        path=Path(pair.get("path") or "") if pair else Path()
        if not pair or pair.get("state")!="Concluído" or pair.get("validated") is not True or not path.is_file():
            raise ValueError("O MP4 deste Reel não está mais disponível para editar.")
        return dict(queue_id=queue_id,source_id=source_id,flow_id=flow_id,profile_id=profile_id)

    def apply_review_edit(self, render_job):
        context=render_job.get("review_edit_context") if isinstance(render_job,dict) else None
        if not isinstance(context,dict) or context.get("applied"):
            return
        targets=context.get("targets") if isinstance(context.get("targets"),dict) else {}
        results=render_job.get("results") if isinstance(render_job.get("results"),list) else []
        applied=0
        with self.review_schedule_lock:
            for rendered in results:
                target=targets.get(rendered.get("id")) if isinstance(rendered,dict) else None
                if not isinstance(target,dict) or rendered.get("state")!="Concluído" or rendered.get("validated") is not True:
                    continue
                queue_id=str(target.get("queue_id") or "")
                source_id=str(target.get("source_id") or "")
                flow_id=str(target.get("flow_id") or "")
                new_path=Path(rendered.get("path") or "")
                if new_path.suffix.casefold()!=".mp4" or not new_path.is_file():continue
                with self.app.editor.lock,self.app.editor.db() as db:
                    original=db.execute("SELECT payload,results FROM render_queue WHERE id=?",(queue_id,)).fetchone()
                    if not original:continue
                    try:payload=json.loads(original[0] or "{}");stored=json.loads(original[1] or "[]")
                    except (TypeError,ValueError):continue
                    review=payload.get("review_context") if isinstance(payload.get("review_context"),dict) else None
                    if (not review or review.get("workflow_mode")!=_REVIEW_MODE or review.get("flow_id")!=flow_id
                            or review.get("schedule_status")!=_REVIEW_PENDING):continue
                    previous=next((item for item in stored if isinstance(item,dict) and item.get("id")==source_id),None)
                    if not previous:continue
                    replacement=dict(previous)
                    for key in ("path","validated","duration_final","duration_processed","duration_operation","width","height",
                                "output_quality","render_preset","render_quality","scene_report","render_options","processing_warning"):
                        if key in rendered:replacement[key]=rendered[key]
                    replacement.update(state="Concluído",review_status="pending",schedule_status=_REVIEW_PENDING,
                                       edited_from_queue_id=render_job.get("id"))
                    replacement.pop("review_updated_at",None)
                    stored=[replacement if isinstance(item,dict) and item.get("id")==source_id else item for item in stored]
                    db.execute("UPDATE render_queue SET results=? WHERE id=?",(json.dumps(stored,ensure_ascii=False),queue_id))
                try:self.app.editor.cache_preview_thumbnail(queue_id,source_id,new_path)
                except Exception:pass
                message="Edição concluída. O MP4 atualizado voltou para a revisão e ainda não foi enviado à mLabs."
                self.app.editor.update_review_context(queue_id,_REVIEW_PENDING,message)
                self._write(flow_id,status=_REVIEW_PENDING,queue=queue_id,error=message)
                applied+=1
        self.app.editor.mark_review_edit_applied(render_job.get("id"),dict(context,applied=True,applied_count=applied))

    def schedule_for_review(self, flow_id):
        if not isinstance(flow_id,str) or len(flow_id)!=24 or any(c not in "0123456789abcdef" for c in flow_id):
            raise ValueError("Lote de revisão inválido.")
        with self.review_schedule_lock:
            with self.lock,self.db() as db:
                flow=db.execute("SELECT * FROM flows WHERE id=?",(flow_id,)).fetchone()
            if not flow:raise ValueError("Este lote de revisão não foi encontrado.")
            queue_id=str(flow["render_queue_id"] or "")
            render=next((job for job in self.app.editor.queue_state() if job.get("id")==queue_id),None)
            context=render.get("review_context") if render else None
            if (not isinstance(context,dict) or context.get("workflow_mode")!=_REVIEW_MODE
                    or context.get("flow_id")!=flow_id or context.get("profile_id")!=flow["profile"]):
                raise ValueError("O render deste lote não foi localizado na revisão. Atualize o Preview em Lote.")
            current=context.get("schedule_status")
            if current=="Na fila mLabs":
                return dict(ok=True,status=current,message=context.get("message") or "O lote já está na fila mLabs.")
            request=context.get("schedule_request") if isinstance(context.get("schedule_request"),dict) else None
            if not isinstance(request,dict) or not request.get("id"):
                raise ValueError("A configuração de agendamento deste lote não foi encontrada.")
            if current=="Agendando no mLabs":
                tracked=next(iter(self.app.mlabs.auto_pipeline_state([request["id"]])),None)
                if tracked and tracked.get("status") in ("Na fila mLabs","Enviando à mLabs","Concluído","Concluído com falhas"):
                    message=tracked.get("message") or "Lote encontrado na fila mLabs."
                    self.app.editor.update_review_context(queue_id,"Na fila mLabs",message)
                    self._write(flow_id,status="Na fila mLabs",error=message)
                    return dict(ok=True,status="Na fila mLabs",message=message)
            if render.get("status") not in ("Concluído","Concluído com falhas"):
                raise ValueError("A renderização ainda não terminou.")
            results=render.get("results") if isinstance(render.get("results"),list) else []
            valid=[]
            for item in results:
                if not isinstance(item,dict) or item.get("state")!="Concluído" or item.get("validated") is not True:continue
                path=Path(item.get("path") or "")
                if path.suffix.casefold()==".mp4" and path.is_file():valid.append(item)
            if not valid:raise ValueError("Não há MP4 validado para agendar. Os itens continuam guardados na revisão.")
            message="Agendamento solicitado por você; conferindo as vagas reais na mLabs."
            self.app.editor.update_review_context(queue_id,"Agendando no mLabs",message)
            self._write(flow_id,status="Agendando no mLabs",error=message)
            try:
                profile=self.app.editor.profile(str(flow["profile"]))
                if not profile or profile.get("archived"):
                    raise ValueError("O perfil de destino não está mais ativo no Editor.")
                self.app.mlabs.register_auto_pipeline(
                    request["id"],profile,
                    "Agendamento solicitado por você; conferindo as vagas reais na mLabs.",
                    network=request["network"],daily_limit=request["facebook_daily_limit"]
                )
                batch_ids=self.app.mlabs.schedule_auto_pipeline(request,render)
                if not batch_ids:raise ValueError("A mLabs não recebeu nenhum Reel válido. Confira os alertas da revisão.")
            except Exception as exc:
                message=str(exc).split("?")[0][:240]
                self.app.editor.update_review_context(queue_id,_REVIEW_PENDING,message)
                self._write(flow_id,status=_REVIEW_PENDING,error=message)
                raise ValueError(message)
            with self.app.mlabs.db() as db:
                scheduled={str(row["path"]) for row in db.execute(
                    "SELECT i.path FROM items i JOIN batches b ON b.id=i.batch WHERE b.automation_id=?",(request["id"],)
                ).fetchall()}
            status="Na fila mLabs" if scheduled else "Concluído com falhas"
            message="Enviado para a fila de agendamento da mLabs." if scheduled else "Nenhum Reel entrou na fila da mLabs; confira os alertas."
            self.app.editor.update_review_context(queue_id,status,message,scheduled_paths=scheduled)
            self._write(flow_id,status=status,error=message)
            return dict(ok=bool(scheduled),status=status,message=message,scheduled=len(scheduled))

    def prepare(self, selections, delivery_mode="none", facebook_daily_limit=10, facebook_publish_time="09:00",
                schedule_variant="standard", instagram_daily_limit=5, instagram_times=None, direct_mlabs=False):
        if delivery_mode not in ("none","now","schedule","review"):
            raise ValueError("Modo de publicação inválido.")
        if direct_mlabs and delivery_mode not in ("now", "schedule"):
            raise ValueError("O envio direto para a mLabs exige publicar agora ou agendar.")
        if not isinstance(facebook_publish_time,str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",facebook_publish_time):
            raise ValueError("Escolha um único horário do Facebook no formato HH:MM.")
        if delivery_mode!="none":
            try:
                normalized_instagram_limit,normalized_instagram_times=self.app.mlabs.normalize_auto_schedule(
                    schedule_variant,instagram_daily_limit,instagram_times
                )
            except (AttributeError,ValueError) as exc:
                raise ValueError(str(exc) or "Distribuição do Instagram inválida.")
        else:
            normalized_instagram_limit,normalized_instagram_times=5,["09:00"]
        if not isinstance(selections, list) or not selections:
            raise ValueError("Selecione ao menos uma cesta.")
        profiles = [entry.get("profile") for entry in selections if isinstance(entry,dict)]
        if len(profiles)!=len(selections) or any(not isinstance(pid,str) for pid in profiles) or len(set(profiles))!=len(profiles):
            raise ValueError("As contas selecionadas devem ser diferentes.")
        if self.studio.tasks_paused:
            raise ValueError("As tarefas estão pausadas; retome antes de preparar.")
        results = []
        for entry in selections:
            pid = entry["profile"]
            viral_mode=entry.get("viral_mode","")
            if viral_mode not in ("","shorten","multiply"):
                results.append({"profile":pid,"ok":False,"error":"Modo do Teste viral inválido."})
                continue
            try:
                from wallace_viral import processing_config
                viral_config=processing_config(entry.get("viral_config"))
            except ValueError as exc:
                results.append({"profile":pid,"ok":False,"error":str(exc)})
                continue
            try:
                from wallace_editor import normalize_edit_options
                edit_options=normalize_edit_options(entry.get('edit_options'))
            except ValueError as exc:
                results.append({"profile":pid,"ok":False,"error":str(exc)})
                continue
            if viral_config:
                viral_mode="shorten" if viral_config["shorten"] else "multiply" if viral_config["multiply"] else ""
            profile = self.app.editor.profile(pid)
            if not profile or profile.get("archived"):
                results.append({"profile": pid, "ok": False, "error": "Perfil inativo."})
                continue
            requested=entry.get("ids")
            if not isinstance(requested,list) or not (1<=len(requested)<=200) or len(set(requested))!=len(requested) or any(not isinstance(x,str) for x in requested):
                results.append({"profile":pid,"ok":False,"error":"Escolha IDs válidos e diferentes nesta cesta."})
                continue
            available={v.id:v for v in self.app.baskets.records(pid)}
            if any(vid not in available for vid in requested):
                results.append({"profile":pid,"ok":False,"error":"A seleção mudou no backend; sincronize novamente a cesta."})
                continue
            records=[available[vid] for vid in requested]
            # The direct mLabs route reuses the existing, per-profile
            # render-to-mLabs auto-pipeline. Never call send() from here.
            auto_schedule=None
            review_schedule=None
            mlabs = getattr(self.app, "mlabs", None)
            account = mlabs.binding(pid) if mlabs else None
            if mlabs:
                with mlabs.db() as mlabs_db:
                    caption=mlabs.caption_for_account(account,mlabs_db)
            else:
                # Lightweight isolated callers can prepare the legacy queue
                # without constructing the mLabs adapter. Real delivery modes
                # still fail below with a clear integration error.
                caption=""
            # Captions are post metadata only; never pass them into visual rendering.
            render_profile=dict(profile)
            render_profile.pop("caption_overlay",None)
            if delivery_mode!="none":
                try:
                    if not mlabs:
                        raise ValueError("A integração mLabs não está disponível nesta instância.")
                    network=profile.get("platform","instagram")
                    if network not in ("instagram","facebook_page"):
                        raise ValueError("Rede de destino inválida no perfil.")
                    if isinstance(facebook_daily_limit,bool) or not isinstance(facebook_daily_limit,int):
                        raise ValueError("O limite do Facebook precisa estar entre 1 e 30 Reels por dia.")
                    daily_limit=max(1,min(30,facebook_daily_limit)) if network=="facebook_page" else normalized_instagram_limit
                    with self.app.mlabs.db() as mlabs_db:
                        blocked=self.app.mlabs.access_block_reason(mlabs_db,account) if delivery_mode!="review" else None
                    if blocked:raise ValueError(str(blocked))
                    schedule_request=dict(
                        id=secrets.token_hex(16),profile=pid,
                        delivery_mode="schedule" if delivery_mode=="review" else delivery_mode,
                        schedule_variant=schedule_variant if network=="instagram" else "standard",
                        instagram_daily_limit=normalized_instagram_limit,instagram_times=normalized_instagram_times,
                        network=network,facebook_daily_limit=daily_limit,
                        facebook_publish_time=facebook_publish_time,
                        caption=caption,
                        caption_snapshot=True,
                    )
                    if delivery_mode=="review":review_schedule=schedule_request
                    else:auto_schedule=schedule_request
                except Exception as exc:
                    results.append({"profile":pid,"ok":False,"error":str(exc)[:220]})
                    continue
            # Keep legacy manual fingerprints readable, while separating a
            # new explicit delivery intention (rendered vs direct) so a later
            # authorized publication is not mistaken for a retry. Repeating
            # the same mode still resolves to the same idempotency key.
            fingerprint_payload = ([pid, *requested] if delivery_mode == "none" and not direct_mlabs
                                   else [pid, *requested, delivery_mode,
                                         "direct_mlabs" if direct_mlabs else "rendered",
                                         schedule_variant, normalized_instagram_limit,
                                         normalized_instagram_times, facebook_daily_limit,
                                         facebook_publish_time])
            fingerprint=hashlib.sha256(json.dumps(fingerprint_payload,separators=(",",":"),ensure_ascii=False).encode("utf8")).hexdigest()
            with self.lock,self.db() as db:
                duplicate=db.execute("""SELECT id,status FROM flows WHERE profile=? AND selection_hash=?
                    AND status NOT IN ('Falhou','Cancelado') ORDER BY created DESC LIMIT 1""",
                    (pid,fingerprint)).fetchone()
            if duplicate and self._release_unstarted_flow(duplicate["id"]):
                duplicate = None
            if duplicate:
                results.append({"profile":pid,"ok":False,"error":"Esta mesma seleção já foi enviada. Consulte a Esteira antes de repetir."})
                continue
            flow_id = secrets.token_hex(12)
            created = time.time()
            with self.lock, self.db() as db:
                db.execute("INSERT INTO flows(id,profile,handle,count,created,status,selection_hash) VALUES(?,?,?,?,?,?,?)",
                           (flow_id, pid, profile["handle"], len(records), created, "Aguardando download", fingerprint))
                db.executemany(
                    "INSERT INTO flow_items(flow_id,profile,video_id) VALUES(?,?,?)",
                    [(flow_id,pid,item.id) for item in records]
                )

            review_context=(dict(workflow_mode=_REVIEW_MODE,flow_id=flow_id,profile_id=pid,
                                 origin_label="Veio do Preparar Lote",schedule_status="Renderizando",
                                 message="Downloads, edição e renderização em andamento. Depois, o lote ficará aguardando seu agendamento.",
                                 schedule_request=review_schedule)
                            if review_schedule else None)

            def callback(success_ids, fid=flow_id, profile_id=pid, direct_mode=bool(direct_mlabs)):
                try:
                    if direct_mode:
                        if success_ids:
                            self._associate_sources(fid, profile_id, success_ids)
                            direct_status = "Na fila mLabs"
                            direct_error = "Vídeos originais enviados; renderização pulada."
                            pipeline_id = (auto_schedule or {}).get("id") if isinstance(auto_schedule, dict) else ""
                            try:
                                if pipeline_id and getattr(self.app, "mlabs", None):
                                    pipeline_state = self.app.mlabs.auto_pipeline_state([pipeline_id])
                                    if pipeline_state and pipeline_state[0].get("status") in ("Conferir resultado", "Concluído com falhas", "Pausado"):
                                        direct_status = "Conferir resultado"
                                        direct_error = pipeline_state[0].get("message") or direct_error
                            except Exception:
                                # The durable pipeline state remains the source
                                # of truth; do not turn an unknown result into
                                # an automatic retry.
                                direct_status = "Conferir resultado"
                                direct_error = "Envio direto concluído com resultado incerto; confira a mLabs."
                            self._write(fid, status=direct_status, error=direct_error)
                        else:
                            self._write(fid, status="Falhou", error="Nenhum download concluído.")
                        return
                    with self.lock, self.db() as db:
                        row = db.execute("SELECT * FROM flows WHERE id=?", (fid,)).fetchone()
                    queue_id = self._queue_for(row)
                    if queue_id:
                        self._write(fid, status="Na fila de render", queue=queue_id)
                    elif not success_ids:
                        self._write(fid, status="Falhou", error="Nenhum download concluído.")
                    else:
                        self._write(fid, status="Conferir render", error="Confira os itens do Editor.")
                    # Do NOT remove from baskets here. These are only
                    # completed downloads, not verified renders.
                    if success_ids:
                        self._associate_sources(fid, profile_id, success_ids)
                    # The renderer can finish a very short clip before this
                    # download callback has saved the queue/source mapping.
                    # Reconcile that terminal result now that both links are
                    # durable; the normal render callback remains authoritative
                    # for jobs that are still running.
                    if queue_id:
                        with self.app.editor.db() as db:
                            rendered=db.execute(
                                "SELECT status,results,payload FROM render_queue WHERE id=?",
                                (queue_id,),
                            ).fetchone()
                        if rendered and rendered[0] in _TERMINAL:
                            try:
                                render_results=json.loads(rendered[1] or "[]")
                            except (TypeError,ValueError):
                                render_results=[]
                            try:
                                render_payload=json.loads(rendered[2] or "{}")
                            except (TypeError,ValueError):
                                render_payload={}
                            render_context=(render_payload.get("review_context")
                                            if isinstance(render_payload,dict)
                                            and isinstance(render_payload.get("review_context"),dict)
                                            else None)
                            self.on_render_completed(dict(
                                id=queue_id,status=rendered[0],results=render_results,
                                review_context=render_context,
                            ))
                except Exception as exc:
                    self._write(fid, status="Conferir render", error=str(exc)[:250])

            # The review path must stay completely outside the mLabs pipeline
            # until the user clicks the explicit scheduling action.
            pipeline=auto_schedule
            try:
                base = profile.get("folder") or self.studio.settings["pasta"]
                if pipeline:
                    self.app.mlabs.register_auto_pipeline(
                        pipeline["id"],profile,
                        "Downloads e renderização para revisão antes de agendar." if review_context else
                        ("Download do MP4 original para envio direto à mLabs (sem renderização)." if direct_mlabs else
                         "Downloads e renderização para publicação mLabs."),
                        network=pipeline["network"],daily_limit=pipeline["facebook_daily_limit"]
                    )
                self.studio.enqueue_batch(
                    [v.id for v in records], base, profile["handle"], self.app.editor,
                    videos=records, prepare_profile=render_profile, after=callback,
                    transfer_profile=pid, origin=("viral_"+viral_mode) if viral_mode else ("preparar_lote" if review_context else "onlypult_lab" if not auto_schedule else "cestas_ml_abs"),
                    profile_target=profile["handle"], search_context={},
                    download_profiles=[profile["handle"]],
                    auto_schedule=auto_schedule,
                    review_context=review_context,
                    edit_options=edit_options,
                    direct_mlabs=bool(direct_mlabs),
                    viral_test=bool(viral_mode),viral_mode=viral_mode,viral_config=viral_config,
                )
                self._write(flow_id, status="Baixando e preparando")
                results.append({"profile": pid, "handle": profile["handle"], "ok": True, "flow_id": flow_id,
                                "destination":"review" if review_context else "mlabs" if auto_schedule else "esteira"})
            except Exception as error:
                if pipeline:
                    try:
                        self.app.mlabs.update_auto_pipeline(pipeline["id"],"Pausado",str(error)[:220])
                    except Exception:
                        pass
                self._write(flow_id, status="Falhou", error=str(error)[:250])
                results.append({"profile": pid, "handle": profile["handle"], "ok": False, "error": str(error)[:250]})
        return results

    def video(self, flow_id, index):
        rows = self.state()
        entry = next((r for r in rows if r["id"] == flow_id), None)
        paths = entry["paths"] if entry else []
        if index < 0 or index >= len(paths):
            raise ValueError("Vídeo não disponível para prévia.")
        return send_file(paths[index], mimetype="video/mp4", conditional=True)


def register_onlypult_flow(app, studio):
    bridge = OnlypultFlow(app, studio)
    app.onlypult_flow = bridge
    # Let render completion persist the flow outcome immediately. The UI's
    # polling endpoint must not be responsible for advancing or cleaning a lot.
    app.editor.flow_bridge = bridge

    @app.get("/api/onlypult-flow/capabilities")
    def onlypult_flow_capabilities():
        return jsonify(direct_mlabs=True, verified_render_cleanup=True, clip_segments=True, review_queue=True, version=5)

    @app.get("/api/onlypult-flow/state")
    def onlypult_flow_state():
        return jsonify(flows=bridge.state())

    @app.post("/api/onlypult-flow/import")
    def onlypult_flow_import():
        data = request.get_json(silent=True) or {}
        return jsonify(ok=True, baskets=bridge.import_baskets(data.get("baskets")))

    @app.post("/api/onlypult-flow/prepare")
    def onlypult_flow_prepare():
        data = request.get_json(silent=True) or {}
        return jsonify(flows=bridge.prepare(
            data.get("selections"),data.get("delivery_mode") or "none",
            data.get("facebook_daily_limit",10),
            data.get("facebook_publish_time","09:00"),
            data.get("schedule_variant","standard"),
            data.get("instagram_daily_limit",5),
            data.get("instagram_times"),
            bool(data.get("direct_mlabs", False)),
        ))

    @app.post("/api/onlypult-flow/<flow_id>/schedule")
    def onlypult_flow_schedule_review(flow_id):
        return jsonify(bridge.schedule_for_review(flow_id))

    @app.get("/api/onlypult-flow/video/<flow_id>/<int:index>")
    def onlypult_flow_video(flow_id, index):
        return bridge.video(flow_id, index)

    def upload_folder(profile_id):
        profile = app.editor.profile(profile_id)
        if not profile or profile.get("archived"):
            raise ValueError("Escolha uma conta ativa.")
        safe_id = hashlib.sha256(profile_id.encode("utf8")).hexdigest()[:20]
        folder = Path(studio.root) / "onlypult_lab_uploads" / safe_id
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    @app.post("/api/onlypult-flow/upload")
    def onlypult_flow_upload():
        profile_id = str(request.form.get("profile") or "")
        folder = upload_folder(profile_id)
        part = request.files.get("file")
        if not part or not str(part.filename or "").lower().endswith(".mp4"):
            raise ValueError("Selecione um arquivo MP4.")
        temp = folder / (secrets.token_hex(12) + ".part")
        digest = hashlib.sha256()
        size = 0
        head = b""
        try:
            with temp.open("wb") as output:
                while True:
                    chunk = part.stream.read(1024*1024)
                    if not chunk:
                        break
                    if not head:
                        head = chunk[:64]
                    size += len(chunk)
                    if size > 300*1024*1024:
                        raise ValueError("O limite por vídeo é 300 MB.")
                    digest.update(chunk)
                    output.write(chunk)
            if size < 16 or b"ftyp" not in head:
                raise ValueError("Este arquivo não parece ser um MP4 válido.")
            filename = digest.hexdigest()+".mp4"
            path = folder / filename
            if path.is_file():
                temp.unlink(missing_ok=True)
            else:
                temp.replace(path)
            return jsonify(ok=True, path=str(path), size=size,
                           preview="/api/onlypult-flow/uploaded-video/"+profile_id+"/"+filename)
        finally:
            temp.unlink(missing_ok=True)

    @app.get("/api/onlypult-flow/editor-video")
    def onlypult_flow_editor_video():
        raw_path = request.args.get("path", "")
        if not isinstance(raw_path,str) or not raw_path.lower().endswith(".mp4"):
            raise ValueError("Arquivo inválido.")
        requested = Path(raw_path).resolve()
        valid = False
        with app.editor.db() as db:
            rows = db.execute("SELECT results FROM render_queue ORDER BY created DESC LIMIT 500").fetchall()
        for row in rows:
            try:
                jobs = json.loads(row[0] or "[]")
            except (ValueError, TypeError):
                continue
            if any(isinstance(job,dict) and job.get("state") == "Concluído" and
                   isinstance(job.get("path"),str) and Path(job["path"]).resolve()==requested
                   for job in jobs):
                valid = True
                break
        if not valid or not requested.is_file():
            raise ValueError("O arquivo não consta como render concluído no Editor.")
        return send_file(str(requested),mimetype="video/mp4",conditional=True)

    @app.get("/api/onlypult-flow/uploaded-video/<profile_id>/<filename>")
    def onlypult_flow_uploaded_video(profile_id, filename):
        if not isinstance(filename,str) or len(filename)!=68 or not filename.endswith(".mp4") or any(c not in "0123456789abcdef" for c in filename[:-4]):
            raise ValueError("Arquivo inválido.")
        folder = upload_folder(profile_id)
        path = folder / filename
        if not path.is_file():
            raise ValueError("MP4 não encontrado.")
        return send_file(path, mimetype="video/mp4", conditional=True)
