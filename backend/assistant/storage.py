"""Persistent storage owned by Assistant LAB; never shares Studio tables."""

import sqlite3
from pathlib import Path


SCHEMA_VERSION = 2


def connect_assistant_database(path):
    connection = sqlite3.connect(Path(path), timeout=8, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 8000")
    return connection


def initialize_assistant_database(path):
    """Create/migrate isolated mission storage without modifying Studio data."""
    database = Path(path)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = connect_assistant_database(database)
    try:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS assistant_meta (
            key TEXT PRIMARY KEY, value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS missions (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            handle TEXT NOT NULL,
            objective TEXT NOT NULL,
            state TEXT NOT NULL,
            config_json TEXT NOT NULL,
            progress_json TEXT NOT NULL DEFAULT '{}',
            next_action TEXT NOT NULL DEFAULT '',
            last_error TEXT NOT NULL DEFAULT '',
            search_run_id TEXT NOT NULL DEFAULT '',
            render_queue_id TEXT NOT NULL DEFAULT '',
            publish_batch_ids_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mission_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mission_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            message TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            FOREIGN KEY(mission_id) REFERENCES missions(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS mission_events_recent ON mission_events(mission_id,id DESC);
        CREATE TABLE IF NOT EXISTS search_runs (
            id TEXT PRIMARY KEY,
            mission_id TEXT NOT NULL,
            state TEXT NOT NULL,
            queries_json TEXT NOT NULL,
            progress_json TEXT NOT NULL DEFAULT '{}',
            error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(mission_id) REFERENCES missions(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS candidates (
            search_run_id TEXT NOT NULL,
            video_id TEXT NOT NULL,
            video_json TEXT NOT NULL,
            views INTEGER,
            relevance REAL NOT NULL DEFAULT 0,
            approved INTEGER NOT NULL DEFAULT 0,
            rejected_reason TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(search_run_id,video_id),
            FOREIGN KEY(search_run_id) REFERENCES search_runs(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS recipes (
            profile_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            config_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """)
        connection.execute(
            "INSERT OR IGNORE INTO assistant_meta (key, value) VALUES (?, ?)",
            ("phase", "1"),
        )
        connection.execute("INSERT OR REPLACE INTO assistant_meta(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.commit()
    finally:
        connection.close()
    return database
