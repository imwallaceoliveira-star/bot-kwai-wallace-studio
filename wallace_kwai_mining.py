"""Persistent, permission-aware Kwai mining integrated with Explore and baskets."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import statistics
import threading
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from flask import jsonify, request

from wallace_core import Cancelled, KwaiClient, Video, collect_records, parse_nuxt, video_id


INITIAL_SOURCES = (
    ("noveleiros337", "@noveleiros337", "Novelas", 152),
    ("cortesdenovela889", "@cortesdenovela889", "Novelas e personagens", 418),
    ("filmeseseries981", "@filmeseseries981", "Filmes e séries", 625),
    ("cenadosfilmestv", "@cenadosfilmestv", "Filmes e séries", 1827),
    ("centralprime", "@centralprime", "Novelas", 141),
)
MAX_SOURCES = 500
MAX_PAGES = 5
CACHE_TTL_SECONDS = 15 * 60


def _clean_handle(value: str) -> str:
    value = str(value or "").strip()
    if value.startswith(("http://", "https://")):
        parsed = urlparse(value)
        match = re.match(r"/@([^/]+)", unquote(parsed.path))
        if not match:
            raise ValueError("O link não identifica um perfil Kwai.")
        value = match.group(1)
    value = value.removeprefix("@").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{2,64}", value):
        raise ValueError("Use um @perfil Kwai válido.")
    return value


def _normalize_source(value: str) -> str:
    value = str(value or "").strip()
    if not value:
        raise ValueError("Há uma fonte vazia no lote.")
    if value.startswith(("https://", "http://")) or "kwai.com/" in value:
        from wallace_core import kwai_url
        return kwai_url(value)
    return "@" + _clean_handle(value)


def _source_id(value: str) -> str:
    return hashlib.sha256(value.casefold().encode("utf-8")).hexdigest()[:32]


class KwaiMining:
    """Stores mining records in Explore's existing SQLite database."""

    def __init__(self, studio, baskets, editor):
        self.studio = studio
        self.baskets = baskets
        self.editor = editor
        self.store = studio.explore_store
        self.path = self.store.path
        self.lock = threading.RLock()
        self.controls: dict[str, dict[str, threading.Event]] = {}
        self.threads: dict[str, threading.Thread] = {}
        with self.store.lock, self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS kwai_mining_sources(
                    id TEXT PRIMARY KEY, input TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT 'unknown',
                    canonical_url TEXT NOT NULL DEFAULT '', access_status TEXT NOT NULL DEFAULT 'Pendente de validação',
                    last_updated REAL, playlist_count INTEGER, loaded_video_count INTEGER NOT NULL DEFAULT 0,
                    observed_playlist_count INTEGER, metadata TEXT NOT NULL DEFAULT '{}', active INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE IF NOT EXISTS kwai_mining_runs(
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, query TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL DEFAULT '',
                    pages INTEGER NOT NULL DEFAULT 1, concurrency INTEGER NOT NULL DEFAULT 2,
                    status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, error TEXT NOT NULL DEFAULT '',
                    force_refresh INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS kwai_mining_items(
                    run_id TEXT NOT NULL, position INTEGER NOT NULL, input TEXT NOT NULL, source_id TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
                    video_ids TEXT NOT NULL DEFAULT '[]', result TEXT NOT NULL DEFAULT '{}', updated REAL NOT NULL,
                    PRIMARY KEY(run_id,position));
                CREATE INDEX IF NOT EXISTS kwai_mining_items_run ON kwai_mining_items(run_id,position);
                CREATE TABLE IF NOT EXISTS kwai_mining_videos(
                    id TEXT PRIMARY KEY, data TEXT NOT NULL, source_id TEXT NOT NULL DEFAULT '',
                    source_input TEXT NOT NULL DEFAULT '', album_id TEXT NOT NULL DEFAULT '',
                    discovered REAL NOT NULL, last_updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS kwai_mining_albums(
                    id TEXT PRIMARY KEY, author TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, observed_video_count INTEGER NOT NULL DEFAULT 0,
                    total_video_count INTEGER, video_ids TEXT NOT NULL DEFAULT '[]',
                    evidence TEXT NOT NULL DEFAULT '{}', updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS kwai_mining_ideas(
                    id TEXT PRIMARY KEY, topic TEXT NOT NULL, status TEXT NOT NULL,
                    evidence TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS kwai_mining_cache(
                    cache_key TEXT PRIMARY KEY, expires REAL NOT NULL, result TEXT NOT NULL, updated REAL NOT NULL);
            """)
            for _seed_id, handle, category, observed in INITIAL_SOURCES:
                handle = handle.removeprefix("@")
                sid = _source_id("@" + handle)
                canonical = "https://www.kwai.com/@" + handle
                db.execute("""INSERT OR IGNORE INTO kwai_mining_sources
                    (id,input,name,category,kind,canonical_url,access_status,observed_playlist_count)
                    VALUES(?,?,?,?,?,?,?,?)""",
                    (sid, "@" + handle, handle, category, "profile", canonical,
                     "Pendente de validação", observed))
            # Worker threads do not survive an app stop. Keep the work and allow an explicit resume.
            db.execute("UPDATE kwai_mining_runs SET status='Interrompido · retomar',updated=? WHERE status IN ('Processando','Pausando')",
                       (time.time(),))
            db.execute("UPDATE kwai_mining_items SET status='Interrompido · retomar',updated=? WHERE status='Processando'",
                       (time.time(),))
            run_columns = {row[1] for row in db.execute("PRAGMA table_info(kwai_mining_runs)")}
            if "force_refresh" not in run_columns:
                db.execute("ALTER TABLE kwai_mining_runs ADD COLUMN force_refresh INTEGER NOT NULL DEFAULT 0")

    @contextmanager
    def db(self):
        con = sqlite3.connect(self.path, timeout=20)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def _run_state(self, db, run_id):
        row = db.execute("SELECT * FROM kwai_mining_runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            return None
        items = [dict(item) for item in db.execute(
            "SELECT position,input,source_id,status,kind,error,video_ids,result,updated FROM kwai_mining_items WHERE run_id=? ORDER BY position",
            (run_id,))]
        for item in items:
            item["video_ids"] = json.loads(item["video_ids"] or "[]")
            item["result"] = json.loads(item["result"] or "{}")
        counts = {status: sum(1 for item in items if item["status"] == status) for status in
                  ("Na fila", "Processando", "Concluído", "Parcial", "Falhou", "Cancelado", "Interrompido · retomar")}
        result = dict(row)
        result.update(items=items, total=len(items), progress=counts,
                      completed=counts["Concluído"] + counts["Parcial"] + counts["Falhou"] + counts["Cancelado"])
        return result

    def state(self):
        with self.store.lock, self.db() as db:
            sources = [dict(row) for row in db.execute(
                "SELECT * FROM kwai_mining_sources WHERE active=1 ORDER BY category,name")]
            for source in sources:
                source["metadata"] = json.loads(source["metadata"] or "{}")
            runs = []
            for row in db.execute("SELECT id FROM kwai_mining_runs ORDER BY created DESC LIMIT 20"):
                runs.append(self._run_state(db, row[0]))
            videos = []
            for row in db.execute("SELECT id,data,source_id,source_input,album_id,discovered FROM kwai_mining_videos ORDER BY discovered DESC LIMIT 500"):
                raw = json.loads(row["data"])
                cover = bool(raw.get("covers"))
                raw.pop("media", None)
                raw.pop("covers", None)
                raw.update(mining_source_id=row["source_id"], mining_source_input=row["source_input"],
                           mining_album_id=row["album_id"], discovered=row["discovered"], cover=cover)
                videos.append(raw)
            albums = [dict(row) for row in db.execute("SELECT * FROM kwai_mining_albums ORDER BY updated DESC LIMIT 200")]
            for album in albums:
                album["video_ids"] = json.loads(album["video_ids"] or "[]")
                album["evidence"] = json.loads(album["evidence"] or "{}")
            ideas = [dict(row) for row in db.execute("SELECT * FROM kwai_mining_ideas ORDER BY updated DESC LIMIT 100")]
            for idea in ideas:
                idea["evidence"] = json.loads(idea["evidence"] or "{}")
        profiles = []
        try:
            profiles = [p for p in self.editor.profile_catalog() if p.get("platform", "instagram") == "instagram" and not p.get("archived")]
        except Exception:
            pass
        return dict(sources=sources, runs=runs, videos=videos, albums=albums, ideas=ideas, profiles=profiles,
                    limits=dict(max_sources=MAX_SOURCES, max_pages=MAX_PAGES, max_concurrency=4))

    def _new_run(self, kind, entries, *, query="", mode="", pages=1, concurrency=2, force_refresh=False):
        if not entries or len(entries) > MAX_SOURCES:
            raise ValueError(f"Informe de 1 a {MAX_SOURCES} fontes por lote.")
        try:
            concurrency = max(1, min(4, int(concurrency)))
            pages = max(1, min(MAX_PAGES, int(pages)))
        except (TypeError, ValueError):
            raise ValueError("Concorrência ou quantidade de páginas inválida.") from None
        run_id = uuid.uuid4().hex
        now = time.time()
        prepared = []
        seen = set()
        duplicates = 0
        for value in entries:
            normalized = str(value or "").strip()
            if kind == "sources":
                if not normalized:
                    continue
                normalized = _normalize_source(normalized)
                key = normalized.casefold()
                if key in seen:
                    duplicates += 1
                    continue
                seen.add(key)
            elif not normalized or len(normalized) > 200:
                raise ValueError("Cada busca deve ter entre 1 e 200 caracteres.")
            else:
                key = normalized.casefold()
                if key in seen:
                    duplicates += 1
                    continue
                seen.add(key)
            prepared.append(normalized)
        if not prepared:
            raise ValueError("O lote só contém entradas repetidas.")
        with self.store.lock, self.db() as db:
            db.execute("INSERT INTO kwai_mining_runs(id,kind,query,mode,pages,concurrency,status,created,updated,error,force_refresh) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (run_id, kind, query, mode, pages, concurrency, "Na fila", now, now,
                        f"{duplicates} duplicada(s) ignorada(s)." if duplicates else "", int(bool(force_refresh))))
            for position, entry in enumerate(prepared):
                source_id = _source_id(entry) if kind == "sources" else ""
                if source_id:
                    db.execute("""INSERT OR IGNORE INTO kwai_mining_sources(id,input,name,kind,canonical_url,access_status)
                        VALUES(?,?,?,?,?,?)""", (source_id, entry, entry.lstrip("@"),
                        "profile" if entry.startswith("@") else "unknown",
                        "https://www.kwai.com/@" + entry[1:] if entry.startswith("@") else entry,
                        "Pendente de validação"))
                db.execute("INSERT INTO kwai_mining_items(run_id,position,input,source_id,status,kind,updated) VALUES(?,?,?,?,?,?,?)",
                           (run_id, position, entry, source_id, "Na fila", "source" if kind == "sources" else mode, now))
        self._start_worker(run_id)
        return run_id

    def start_sources(self, entries, concurrency=2, force_refresh=False):
        if isinstance(entries, str):
            entries = entries.splitlines()
        if not isinstance(entries, list) or any(not isinstance(item, str) for item in entries):
            raise ValueError("Cole uma fonte por linha.")
        return self._new_run("sources", entries, concurrency=concurrency, force_refresh=force_refresh)

    def start_search(self, query, mode="Palavra-chave", pages=2):
        if not isinstance(query, str) or not query.strip() or len(query.strip()) > 200:
            raise ValueError("Digite uma busca com até 200 caracteres.")
        if mode not in ("Palavra-chave", "Perfil"):
            raise ValueError("Escolha busca por Palavra-chave ou Perfil.")
        if mode == "Perfil":
            query = "@" + _clean_handle(query)
        return self._new_run("search", [query.strip()], query=query.strip(), mode=mode, pages=pages, concurrency=1)

    def _start_worker(self, run_id):
        with self.lock:
            thread = self.threads.get(run_id)
            if thread and thread.is_alive():
                raise ValueError("Este lote já está em execução.")
            controls = self.controls.setdefault(run_id, {"pause": threading.Event(), "cancel": threading.Event()})
            controls["pause"].clear()
            controls["cancel"].clear()
            thread = threading.Thread(target=self._work, args=(run_id,), daemon=True,
                                      name="wallace-kwai-mining-" + run_id[:8])
            self.threads[run_id] = thread
            thread.start()

    def _work(self, run_id):
        with self.store.lock, self.db() as db:
            row = db.execute("SELECT * FROM kwai_mining_runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                return
            run = dict(row)
            items = [dict(item) for item in db.execute(
                "SELECT * FROM kwai_mining_items WHERE run_id=? AND status IN ('Na fila','Interrompido · retomar') ORDER BY position",
                (run_id,))]
            db.execute("UPDATE kwai_mining_runs SET status='Processando',updated=? WHERE id=?", (time.time(), run_id))
        control = self.controls[run_id]
        futures = {}
        cursor = 0
        try:
            with ThreadPoolExecutor(max_workers=run["concurrency"], thread_name_prefix="kwai-mine") as pool:
                while cursor < len(items) or futures:
                    if control["cancel"].is_set() and not futures:
                        break
                    if control["pause"].is_set():
                        with self.store.lock, self.db() as db:
                            db.execute("UPDATE kwai_mining_runs SET status='Pausado',updated=? WHERE id=?", (time.time(), run_id))
                        time.sleep(.15)
                        continue
                    while cursor < len(items) and len(futures) < run["concurrency"] and not control["pause"].is_set() and not control["cancel"].is_set():
                        item = items[cursor]
                        cursor += 1
                        future = pool.submit(self._process_item, run, item, control["cancel"])
                        futures[future] = item
                    if not futures:
                        continue
                    done, _ = wait(tuple(futures), timeout=.2, return_when=FIRST_COMPLETED)
                    for future in done:
                        item = futures.pop(future)
                        try:
                            result = future.result()
                            self._finish_item(run_id, item, result)
                        except Cancelled as error:
                            self._finish_item(run_id, item, {"status": "Cancelado", "error": str(error)})
                        except Exception as error:
                            self._finish_item(run_id, item, {"status": "Falhou", "error": str(error)[:500]})
            with self.store.lock, self.db() as db:
                if control["cancel"].is_set():
                    db.execute("UPDATE kwai_mining_items SET status='Cancelado',updated=? WHERE run_id=? AND status='Na fila'", (time.time(), run_id))
                    status = "Cancelado"
                elif control["pause"].is_set():
                    status = "Pausado"
                else:
                    counts = dict(db.execute("SELECT status,COUNT(*) FROM kwai_mining_items WHERE run_id=? GROUP BY status", (run_id,)).fetchall())
                    status = "Concluído com falhas" if counts.get("Falhou") else "Concluído"
                db.execute("UPDATE kwai_mining_runs SET status=?,updated=? WHERE id=?", (status, time.time(), run_id))
        except Exception as error:
            with self.store.lock, self.db() as db:
                db.execute("UPDATE kwai_mining_runs SET status='Falhou',error=?,updated=? WHERE id=?", (str(error)[:500], time.time(), run_id))

    def _process_item(self, run, item, cancel):
        with self.store.lock, self.db() as db:
            db.execute("UPDATE kwai_mining_items SET status='Processando',updated=? WHERE run_id=? AND position=?",
                       (time.time(), run["id"], item["position"]))
        entry = item["input"]
        cache_key = _source_id(f'{run["kind"]}|{run["mode"]}|{run["pages"]}|{entry.casefold()}')
        if not run.get("force_refresh"):
            with self.store.lock, self.db() as db:
                cached = db.execute("SELECT result FROM kwai_mining_cache WHERE cache_key=? AND expires>?",
                                    (cache_key, time.time())).fetchone()
                if cached:
                    return json.loads(cached[0])
        client = KwaiClient(cancel)
        videos: list[Video] = []
        try:
            if run["kind"] == "search":
                query = entry.lstrip("@") if run["mode"] == "Perfil" else entry
                cursor = None
                for _ in range(run["pages"]):
                    client.check()
                    page = client.search_page(query, run["mode"], cursor, 20)
                    videos.extend(page.videos)
                    cursor = page.cursor
                    if not page.has_more:
                        break
                kind = "profile" if run["mode"] == "Perfil" else "search"
                album_id = ""
                canonical = "https://www.kwai.com/@" + query if kind == "profile" else ""
                status = "Concluído" if videos else "Parcial"
                message = "" if videos else "O Kwai não retornou itens para esta busca."
            elif entry.startswith("@"):
                handle = _clean_handle(entry)
                videos = client.discover(handle, "Perfil", limit=200)
                kind, album_id, canonical, status, message = "profile", "", "https://www.kwai.com/@" + handle, "Concluído", ""
            else:
                final_url, html_page = client.page(entry)
                state = parse_nuxt(html_page)
                records = collect_records(state, entry)
                requested_id = video_id(entry) or video_id(final_url)
                parsed = urlparse(final_url)
                query_data = parse_qs(parsed.query)
                album_id = next((value for key in ("album_id", "albumId") for value in query_data.get(key, []) if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value)), "")
                is_album_share = bool(album_id and "photo_album" in query_data.get("shareBiz", []))
                profile_match = re.fullmatch(r"/@([^/]+)/?", unquote(parsed.path))
                if not requested_id and profile_match:
                    handle = _clean_handle(profile_match.group(1))
                    album_id = ""
                    videos = client.discover(handle, "Perfil", limit=200)
                    kind = "profile"
                else:
                    videos = [video for video in records if not requested_id or video.id == requested_id]
                    if requested_id and not videos:
                        raise ValueError("A página não expôs os metadados do vídeo solicitado; o item não foi inventado.")
                    if not requested_id and not videos:
                        if album_id:
                            kind = "album"
                        else:
                            raise ValueError("O link não identificou um vídeo, perfil ou álbum público compatível.")
                    else:
                        kind = "album-video" if is_album_share else "video"
                canonical = final_url
                status = "Concluído" if videos or kind == "album" else "Parcial"
                message = "" if videos else "Álbum identificado, mas a listagem pública de vídeos não foi disponibilizada nesta página."
            client.session.close()
            persisted = []
            source_id = item.get("source_id") or _source_id(entry)
            for video in videos:
                video.mining_source_id = source_id
                video.mining_source_input = entry
                video.mining_album_id = album_id if run["kind"] == "sources" else ""
                self._save_video(video, source_id, entry, video.mining_album_id)
                persisted.append(video.id)
            if album_id and run["kind"] == "sources":
                self._save_album(album_id, videos, canonical, entry, status="Parcial · listagem total indisponível")
            if run["kind"] == "sources":
                self._update_source(source_id, entry, kind, canonical, videos, album_id, status)
            result = {"status": status, "kind": kind, "video_ids": persisted, "album_id": album_id,
                      "canonical_url": canonical, "error": message,
                      "summary": {"videos_found": len(persisted), "video_count_is_total": False if album_id else None}}
            if status in ("Concluído", "Parcial"):
                with self.store.lock, self.db() as db:
                    db.execute("INSERT OR REPLACE INTO kwai_mining_cache(cache_key,expires,result,updated) VALUES(?,?,?,?)",
                               (cache_key, time.time() + CACHE_TTL_SECONDS,
                                json.dumps(result, ensure_ascii=False), time.time()))
            return result
        finally:
            try:
                client.session.close()
            except Exception:
                pass

    def _save_video(self, video, source_id, source_input, album_id=""):
        now = time.time()
        raw = asdict(video)
        with self.store.lock, self.db() as db:
            existing = db.execute("SELECT discovered,data FROM kwai_mining_videos WHERE id=?", (video.id,)).fetchone()
            if existing:
                previous = json.loads(existing["data"] or "{}")
                for key, value in previous.items():
                    if key not in raw or raw[key] in (None, "", []):
                        raw[key] = value
            db.execute("""INSERT INTO kwai_mining_videos(id,data,source_id,source_input,album_id,discovered,last_updated)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,
                source_id=CASE WHEN kwai_mining_videos.source_id='' THEN excluded.source_id ELSE kwai_mining_videos.source_id END,
                source_input=CASE WHEN kwai_mining_videos.source_input='' THEN excluded.source_input ELSE kwai_mining_videos.source_input END,
                album_id=CASE WHEN kwai_mining_videos.album_id='' THEN excluded.album_id ELSE kwai_mining_videos.album_id END,
                last_updated=excluded.last_updated""",
                (video.id, json.dumps(raw, ensure_ascii=False), source_id, source_input, album_id,
                 existing["discovered"] if existing else now, now))

    def _save_album(self, album_id, videos, url, source, status):
        now = time.time()
        ids = []
        author = ""
        title = ""
        for video in videos:
            if video.id not in ids:
                ids.append(video.id)
            author = author or video.author
            title = title or video.title
        evidence = {"association": "URL pública Kwai com album_id e shareBiz=photo_album",
                    "source": source, "observed_video_ids": ids, "total_count_confirmed": False}
        with self.store.lock, self.db() as db:
            old = db.execute("SELECT video_ids FROM kwai_mining_albums WHERE id=?", (album_id,)).fetchone()
            if old:
                ids = list(dict.fromkeys(json.loads(old[0] or "[]") + ids))
            db.execute("""INSERT INTO kwai_mining_albums(id,author,title,url,status,observed_video_count,total_video_count,video_ids,evidence,updated)
                VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET author=COALESCE(NULLIF(excluded.author,''),kwai_mining_albums.author),
                title=COALESCE(NULLIF(excluded.title,''),kwai_mining_albums.title),url=excluded.url,status=excluded.status,
                observed_video_count=excluded.observed_video_count,total_video_count=NULL,video_ids=excluded.video_ids,
                evidence=excluded.evidence,updated=excluded.updated""",
                (album_id, author, title or "Álbum Kwai identificado", url, status, len(ids), None,
                 json.dumps(ids), json.dumps(evidence, ensure_ascii=False), now))

    def _update_source(self, source_id, entry, kind, canonical, videos, album_id, status):
        now = time.time()
        with self.store.lock, self.db() as db:
            row = db.execute("SELECT metadata FROM kwai_mining_sources WHERE id=?", (source_id,)).fetchone()
            metadata = json.loads(row[0] or "{}") if row else {}
            if album_id:
                metadata["album_id"] = album_id
            ids = {video.id for video in videos}
            old = int(db.execute("SELECT COUNT(*) FROM kwai_mining_videos WHERE source_id=?", (source_id,)).fetchone()[0] or 0)
            db.execute("""INSERT INTO kwai_mining_sources(id,input,name,kind,canonical_url,access_status,last_updated,
                loaded_video_count,metadata,active) VALUES(?,?,?,?,?,?,?,?,?,1)
                ON CONFLICT(id) DO UPDATE SET kind=excluded.kind,canonical_url=excluded.canonical_url,
                access_status=excluded.access_status,last_updated=excluded.last_updated,
                loaded_video_count=MAX(kwai_mining_sources.loaded_video_count,excluded.loaded_video_count),metadata=excluded.metadata""",
                (source_id, entry, entry.lstrip("@"), kind, canonical, status, now, max(old, len(ids)),
                 json.dumps(metadata, ensure_ascii=False)))

    def _finish_item(self, run_id, item, result):
        now = time.time()
        status = result.get("status", "Falhou")
        error = str(result.get("error") or "")[:500]
        with self.store.lock, self.db() as db:
            db.execute("UPDATE kwai_mining_items SET status=?,kind=?,error=?,video_ids=?,result=?,updated=? WHERE run_id=? AND position=?",
                       (status, result.get("kind", ""), error, json.dumps(result.get("video_ids", [])),
                        json.dumps({k:v for k,v in result.items() if k not in ("video_ids",)}, ensure_ascii=False),
                        now, run_id, item["position"]))
            db.execute("UPDATE kwai_mining_runs SET updated=? WHERE id=?", (now, run_id))
            if status == "Falhou" and item.get("source_id"):
                db.execute("UPDATE kwai_mining_sources SET access_status=?,last_updated=? WHERE id=?",
                           ("Falhou · " + error[:180], now, item["source_id"]))

    def control(self, run_id, action):
        if action not in ("pause", "resume", "cancel"):
            raise ValueError("Ação de lote inválida.")
        with self.store.lock, self.db() as db:
            row = db.execute("SELECT status FROM kwai_mining_runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                raise ValueError("Lote de mineração não encontrado.")
            status = row[0]
        if action == "pause":
            if status not in ("Processando", "Pausando"):
                raise ValueError("Só é possível pausar um lote em execução.")
            self.controls[run_id]["pause"].set()
            with self.store.lock, self.db() as db:
                db.execute("UPDATE kwai_mining_runs SET status='Pausando',updated=? WHERE id=?", (time.time(), run_id))
        elif action == "cancel":
            controls = self.controls.setdefault(run_id, {"pause": threading.Event(), "cancel": threading.Event()})
            controls["cancel"].set()
            controls["pause"].clear()
        else:
            if status not in ("Pausado", "Interrompido · retomar", "Na fila", "Cancelado", "Concluído com falhas"):
                raise ValueError("Este lote ainda está em processamento.")
            with self.lock:
                thread = self.threads.get(run_id)
                controls = self.controls.get(run_id)
                if status == "Pausado" and thread and thread.is_alive() and controls:
                    controls["pause"].clear()
                    with self.store.lock, self.db() as db:
                        db.execute("UPDATE kwai_mining_runs SET status='Processando',updated=? WHERE id=?", (time.time(), run_id))
                    return self.state()
            with self.store.lock, self.db() as db:
                if status in ("Cancelado", "Concluído com falhas"):
                    db.execute("UPDATE kwai_mining_items SET status='Na fila',error='',updated=? WHERE run_id=? AND status IN ('Falhou','Cancelado')",
                               (time.time(), run_id))
                else:
                    db.execute("UPDATE kwai_mining_items SET status='Na fila',updated=? WHERE run_id=? AND status='Interrompido · retomar'",
                               (time.time(), run_id))
                db.execute("UPDATE kwai_mining_runs SET status='Na fila',updated=?,error='' WHERE id=?", (time.time(), run_id))
            self._start_worker(run_id)
        return self.state()

    def save_source(self, data):
        if not isinstance(data, dict):
            raise ValueError("Dados da fonte inválidos.")
        raw = _normalize_source(data.get("input") or data.get("handle") or data.get("url") or "")
        sid = _source_id(raw)
        name = str(data.get("name") or raw.lstrip("@"))[:120].strip()
        category = str(data.get("category") or "Sem categoria")[:100].strip()
        with self.store.lock, self.db() as db:
            db.execute("""INSERT INTO kwai_mining_sources(id,input,name,category,kind,canonical_url,access_status,active)
                VALUES(?,?,?,?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET name=excluded.name,category=excluded.category,active=1""",
                (sid, raw, name, category, "profile" if raw.startswith("@") else "unknown",
                 "https://www.kwai.com/@" + raw[1:] if raw.startswith("@") else raw, "Pendente de validação"))
        return sid

    def source_action(self, source_id, action, data=None):
        data = data if isinstance(data, dict) else {}
        refresh_input = None
        with self.store.lock, self.db() as db:
            row = db.execute("SELECT * FROM kwai_mining_sources WHERE id=? AND active=1", (source_id,)).fetchone()
            if not row:
                raise ValueError("Fonte não encontrada.")
            if action == "remove":
                db.execute("UPDATE kwai_mining_sources SET active=0 WHERE id=?", (source_id,))
            elif action == "update":
                db.execute("UPDATE kwai_mining_sources SET name=?,category=? WHERE id=?",
                           (str(data.get("name", row["name"]))[:120], str(data.get("category", row["category"]))[:100], source_id))
            elif action == "refresh":
                refresh_input = row["input"]
            elif action == "playlists":
                album_id = json.loads(row["metadata"] or "{}").get("album_id")
                albums = [dict(item) for item in db.execute("SELECT * FROM kwai_mining_albums WHERE id=?", (album_id,))] if album_id else []
                for album in albums:
                    album["video_ids"] = json.loads(album["video_ids"] or "[]")
                    album["evidence"] = json.loads(album["evidence"] or "{}")
                return albums
            else:
                raise ValueError("Ação da fonte não reconhecida.")
        if refresh_input is not None:
            return self.start_sources([refresh_input], force_refresh=True)
        return self.state()

    def add_to_basket(self, profile_id, video_ids):
        if not isinstance(video_ids, list) or not 1 <= len(video_ids) <= 200 or any(not isinstance(item, str) for item in video_ids):
            raise ValueError("Selecione de 1 a 200 vídeos para a cesta.")
        profile = self.editor.profile(profile_id)
        if not profile or profile.get("archived") or profile.get("platform", "instagram") != "instagram":
            raise ValueError("Escolha um perfil Instagram ativo cadastrado no Studio.")
        ordered = list(dict.fromkeys(video_ids))
        with self.store.lock, self.db() as db:
            rows = db.execute("SELECT id,data,source_id,source_input,album_id FROM kwai_mining_videos WHERE id IN (%s)" % ",".join("?" for _ in ordered), ordered).fetchall()
        by_id = {row["id"]: row for row in rows}
        if any(item not in by_id for item in ordered):
            raise ValueError("A seleção mudou. Atualize a Mineração Kwai e selecione novamente.")
        videos = []
        for video_id_value in ordered:
            row = by_id[video_id_value]
            raw = json.loads(row["data"])
            raw.update(mining_source_id=row["source_id"], mining_source_input=row["source_input"], mining_album_id=row["album_id"])
            videos.append(Video(**{key: value for key, value in raw.items() if key in Video.__dataclass_fields__}))
        self.baskets.add(profile_id, videos)
        return {"ok": True, "added": len(videos), "profile": profile_id}

    def analyze_topic(self, topic, save=False, dismiss=False):
        topic = str(topic or "").strip()
        if not topic or len(topic) > 100:
            raise ValueError("Informe um tema de até 100 caracteres.")
        needle = topic.casefold()
        with self.store.lock, self.db() as db:
            rows = db.execute("SELECT id,data,source_id,source_input,album_id FROM kwai_mining_videos ORDER BY discovered DESC LIMIT 2000").fetchall()
            sources = {r["id"]: dict(r) for r in db.execute("SELECT id,input,name,category,loaded_video_count FROM kwai_mining_sources WHERE active=1")}
            matched = []
            for row in rows:
                video = json.loads(row["data"])
                text = (str(video.get("title") or "") + " " + str(video.get("author") or "")).casefold()
                if needle in text:
                    matched.append({"id": row["id"], "title": video.get("title", ""), "author": video.get("author", ""),
                                    "views": video.get("views"),
                                    "source": sources.get(row["source_id"], {}).get("input") or row["source_input"],
                                    "album_id": row["album_id"]})
            profiles = [p for p in self.editor.profile_catalog() if p.get("platform", "instagram") == "instagram" and not p.get("archived")]
            matches = []
            informative = 0
            exact = 0
            for profile in profiles:
                text = " ".join(str(profile.get(k) or "") for k in ("name", "handle", "bio"))
                heads = profile.get("headlines") if isinstance(profile.get("headlines"), list) else []
                basic = text.casefold()
                if len(re.sub(r"[^a-z0-9]", "", basic)) >= 5:
                    informative += 1
                if needle in basic:
                    matches.append({"id": profile.get("id"), "handle": profile.get("handle"), "evidence": "Nome, @ ou bio contém o tema"})
                    exact += 1
                elif any(needle in str(head).casefold() for head in heads):
                    matches.append({"id": profile.get("id"), "handle": profile.get("handle"), "evidence": "Tema encontrado em headline; requer conferência manual"})
            if not rows or not matched:
                status = "Sem informações suficientes"
            elif exact:
                status = "Nicho já atendido" if len(matches) == exact else "Nicho parcialmente atendido"
            elif matches:
                status = "Nicho parcialmente atendido"
            elif informative >= min(5, len(profiles)) and informative:
                status = "Possível novo nicho"
            else:
                status = "Sem informações suficientes"
            evidence = {"matched_video_count": len(matched), "matched_video_ids": [x["id"] for x in matched[:100]],
                        "matched_sources": sorted({x["source"] for x in matched if x["source"]}),
                        "median_views": statistics.median([x["views"] for x in matched if x["views"] is not None]) if any(x["views"] is not None for x in matched) else None,
                        "max_views": max([x["views"] for x in matched if x["views"] is not None], default=None),
                        "total_video_count_is_total": False, "profiles_checked": len(profiles),
                        "profile_matches": matches[:100], "comparison": "Correspondência literal em título/autor e nome/@/bio/headlines cadastrados.",
                        "metrics": "Não implica tendência nem demanda; dados refletem somente itens minerados no Studio."}
            idea_id = uuid.uuid4().hex
            if save or dismiss:
                db.execute("INSERT INTO kwai_mining_ideas(id,topic,status,evidence,created,updated) VALUES(?,?,?,?,?,?)",
                           (idea_id, topic, "Descartado" if dismiss else "Salvo", json.dumps(evidence, ensure_ascii=False), time.time(), time.time()))
        return dict(topic=topic, status=status, evidence=evidence, matched_videos=matched[:100], idea_id=idea_id if save or dismiss else "")

    def headlines(self, video_ids, style):
        if style not in ("direta", "nostalgica", "procura-se", "conflito"):
            raise ValueError("Escolha um formato de sugestão válido.")
        if not isinstance(video_ids, list) or not 1 <= len(video_ids) <= 100:
            raise ValueError("Selecione de 1 a 100 vídeos.")
        suggestions = []
        with self.store.lock, self.db() as db:
            for vid in dict.fromkeys(video_ids):
                row = db.execute("SELECT data FROM kwai_mining_videos WHERE id=?", (vid,)).fetchone()
                if not row:
                    continue
                video = json.loads(row[0])
                title = re.sub(r"\s+", " ", str(video.get("title") or "")).strip(" .!\n\t")
                if not title:
                    continue
                if style == "direta":
                    text = title[:120]
                elif style == "nostalgica":
                    text = "Uma cena para relembrar: " + title[:92]
                elif style == "procura-se":
                    text = "PROCURA-SE: " + title[:105]
                else:
                    text = "O conflito em cena: " + title[:98]
                suggestions.append({"video_id": vid, "text": text[:120], "source_title": title,
                                    "evidence": "Sugestão montada localmente a partir do título/descrição pública; revise antes de usar."})
        return suggestions

    def update_idea(self, idea_id, status):
        if status not in ("Salvo", "Descartado"):
            raise ValueError("Estado da ideia inválido.")
        with self.store.lock, self.db() as db:
            cur = db.execute("UPDATE kwai_mining_ideas SET status=?,updated=? WHERE id=?", (status, time.time(), idea_id))
            if not cur.rowcount:
                raise ValueError("Ideia não encontrada.")
        return self.state()

    def register(self, app):
        @app.get("/api/kwai-mining/state", endpoint="kwai_mining_state")
        def get_state():
            return jsonify(self.state())

        @app.post("/api/kwai-mining/search", endpoint="kwai_mining_search")
        def search():
            data = request.get_json(silent=True) or {}
            run_id = self.start_search(data.get("query"), data.get("mode", "Palavra-chave"), data.get("pages", 2))
            return jsonify(ok=True, run_id=run_id, state=self.state())

        @app.post("/api/kwai-mining/batch", endpoint="kwai_mining_batch")
        def batch():
            data = request.get_json(silent=True) or {}
            run_id = self.start_sources(data.get("inputs") or data.get("text") or [], data.get("concurrency", 2))
            return jsonify(ok=True, run_id=run_id, state=self.state())

        @app.post("/api/kwai-mining/run/<run_id>/<action>", endpoint="kwai_mining_run_action")
        def run_action(run_id, action):
            return jsonify(ok=True, state=self.control(run_id, action))

        @app.post("/api/kwai-mining/sources", endpoint="kwai_mining_source_save")
        def source_save():
            data = request.get_json(silent=True) or {}
            return jsonify(ok=True, id=self.save_source(data), state=self.state())

        @app.post("/api/kwai-mining/sources/<source_id>/<action>", endpoint="kwai_mining_source_action")
        def source_action(source_id, action):
            data = request.get_json(silent=True) or {}
            result = self.source_action(source_id, action, data)
            if action == "refresh":
                return jsonify(ok=True, run_id=result, state=self.state())
            return jsonify(ok=True, result=result, state=self.state())

        @app.post("/api/kwai-mining/basket", endpoint="kwai_mining_basket")
        def basket():
            data = request.get_json(silent=True) or {}
            return jsonify(self.add_to_basket(data.get("profile"), data.get("ids")))

        @app.post("/api/kwai-mining/radar", endpoint="kwai_mining_radar")
        def radar():
            data = request.get_json(silent=True) or {}
            return jsonify(self.analyze_topic(data.get("topic"), bool(data.get("save")), bool(data.get("dismiss"))))

        @app.post("/api/kwai-mining/headlines", endpoint="kwai_mining_headlines")
        def headline_suggestions():
            data = request.get_json(silent=True) or {}
            return jsonify(suggestions=self.headlines(data.get("ids"), data.get("style", "direta")))

        @app.post("/api/kwai-mining/ideas/<idea_id>", endpoint="kwai_mining_idea_update")
        def idea_update(idea_id):
            data = request.get_json(silent=True) or {}
            return jsonify(ok=True, state=self.update_idea(idea_id, data.get("status")))


def register_kwai_mining(app, studio):
    service = KwaiMining(studio, app.baskets, app.editor)
    service.register(app)
    app.kwai_mining = service
    return service
