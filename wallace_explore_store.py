"""Durable metadata and query history for Explore collections."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from wallace_core import Video


_VIDEO_FIELDS = set(Video.__dataclass_fields__)


class ExploreStore:
    """Stores public search metadata separately from downloads and render data."""

    def __init__(self, root: str | Path):
        self.path = Path(root) / "studio_explore.sqlite3"
        self.lock = threading.RLock()
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS collections(
                session_id TEXT PRIMARY KEY, context TEXT, cursor TEXT, more INTEGER NOT NULL DEFAULT 0,
                pages INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT '', updated REAL NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS collection_videos(
                session_id TEXT NOT NULL, video_id TEXT NOT NULL, data TEXT NOT NULL,
                position INTEGER NOT NULL, first_seen REAL NOT NULL,
                PRIMARY KEY(session_id,video_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS collection_video_queries(
                session_id TEXT NOT NULL, video_id TEXT NOT NULL, query TEXT NOT NULL,
                PRIMARY KEY(session_id,video_id,query))""")
            db.execute("""CREATE TABLE IF NOT EXISTS search_runs(
                id TEXT PRIMARY KEY, session_id TEXT NOT NULL, query TEXT NOT NULL,
                mode TEXT NOT NULL, network TEXT NOT NULL, requested INTEGER NOT NULL,
                executed INTEGER NOT NULL DEFAULT 0, result_count INTEGER NOT NULL DEFAULT 0,
                unique_added INTEGER NOT NULL DEFAULT 0, duplicates INTEGER NOT NULL DEFAULT 0,
                failures INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
                started REAL NOT NULL, completed REAL, error TEXT NOT NULL DEFAULT '')""")
            db.execute("CREATE INDEX IF NOT EXISTS search_runs_session ON search_runs(session_id,started DESC)")

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=20)
        try:
            connection.row_factory = sqlite3.Row
            with connection:
                yield connection
        finally:
            connection.close()

    def load(self, session_id: str):
        with self.lock, self.db() as db:
            row = db.execute("SELECT * FROM collections WHERE session_id=?", (session_id,)).fetchone()
            if row is None:
                return None
            videos = []
            for video_row in db.execute(
                "SELECT data FROM collection_videos WHERE session_id=? ORDER BY position", (session_id,)
            ):
                try:
                    raw = json.loads(video_row["data"])
                    videos.append(Video(**{key: value for key, value in raw.items() if key in _VIDEO_FIELDS}))
                except (TypeError, ValueError, json.JSONDecodeError):
                    continue
            history = [dict(item) for item in db.execute(
                "SELECT id,query,mode,network,requested,executed,result_count,unique_added,duplicates,failures,status,started,completed,error "
                "FROM search_runs WHERE session_id=? ORDER BY started DESC LIMIT 100", (session_id,)
            )]
            query_rows = db.execute(
                "SELECT video_id,query FROM collection_video_queries WHERE session_id=? ORDER BY query", (session_id,)
            ).fetchall()
        queries: dict[str, list[str]] = {}
        for item in query_rows:
            queries.setdefault(item["video_id"], []).append(item["query"])
        return dict(
            records={video.id: video for video in videos},
            current=[video.id for video in videos],
            context=json.loads(row["context"]) if row["context"] else None,
            cursor=json.loads(row["cursor"]) if row["cursor"] else None,
            more=bool(row["more"]), pages=int(row["pages"]), source=row["source"],
            history=history, video_queries=queries,
        )

    def save_collection(self, session_id: str, session: dict):
        now = time.time()
        current_ids=list(dict.fromkeys(session.get("current") or []))
        current_set=set(current_ids)
        with self.lock, self.db() as db:
            db.execute("""INSERT INTO collections(session_id,context,cursor,more,pages,source,updated)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET
                context=excluded.context,cursor=excluded.cursor,more=excluded.more,
                pages=excluded.pages,source=excluded.source,updated=excluded.updated""",
                (session_id, json.dumps(session.get("context"), ensure_ascii=False) if session.get("context") else None,
                 json.dumps(session.get("cursor"), ensure_ascii=False) if session.get("cursor") is not None else None,
                 int(bool(session.get("more"))), int(session.get("pages") or 0), str(session.get("source") or ""), now))
            old_ids=[row[0] for row in db.execute("SELECT video_id FROM collection_videos WHERE session_id=?",(session_id,))
                     if row[0] not in current_set]
            if old_ids:
                db.executemany("DELETE FROM collection_videos WHERE session_id=? AND video_id=?",
                               [(session_id,video_id) for video_id in old_ids])
                db.executemany("DELETE FROM collection_video_queries WHERE session_id=? AND video_id=?",
                               [(session_id,video_id) for video_id in old_ids])
            for position, video_id in enumerate(current_ids):
                video = session.get("records", {}).get(video_id)
                if video is None:
                    continue
                data = json.dumps(video.__dict__, ensure_ascii=False, separators=(",", ":"))
                db.execute("""INSERT INTO collection_videos(session_id,video_id,data,position,first_seen)
                    VALUES(?,?,?,?,?) ON CONFLICT(session_id,video_id) DO UPDATE SET
                    data=excluded.data,position=excluded.position""",
                    (session_id, video_id, data, position, now))

    def attach_query(self, session_id: str, video_ids: list[str], query: str):
        if not video_ids or not query:
            return
        with self.lock, self.db() as db:
            db.executemany("INSERT OR IGNORE INTO collection_video_queries(session_id,video_id,query) VALUES(?,?,?)",
                           [(session_id, video_id, query) for video_id in dict.fromkeys(video_ids)])

    def start_run(self, run_id: str, session_id: str, query: str, mode: str, network: str, requested: int):
        with self.lock, self.db() as db:
            db.execute("INSERT INTO search_runs(id,session_id,query,mode,network,requested,status,started) VALUES(?,?,?,?,?,?,?,?)",
                       (run_id, session_id, query, mode, network, requested, "Buscando", time.time()))

    def update_run(self, run_id: str, *, executed: int, result_count: int, unique_added: int,
                   duplicates: int, failures: int = 0, status: str = "Buscando", error: str = "", done: bool = False):
        with self.lock, self.db() as db:
            db.execute("""UPDATE search_runs SET executed=?,result_count=?,unique_added=?,duplicates=?,
                failures=?,status=?,error=?,completed=? WHERE id=?""",
                (executed, result_count, unique_added, duplicates, failures, status, error[:500],
                 time.time() if done else None, run_id))

    def history(self, session_id: str, limit: int = 100):
        with self.lock, self.db() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,query,mode,network,requested,executed,result_count,unique_added,duplicates,failures,status,started,completed,error "
                "FROM search_runs WHERE session_id=? ORDER BY started DESC LIMIT ?", (session_id, max(1, min(100, limit)))
            )]

    def queries(self, session_id: str):
        with self.lock, self.db() as db:
            rows = db.execute("SELECT video_id,query FROM collection_video_queries WHERE session_id=? ORDER BY query", (session_id,)).fetchall()
        output: dict[str, list[str]] = {}
        for row in rows:
            output.setdefault(row["video_id"], []).append(row["query"])
        return output
