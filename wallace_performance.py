"""Local Instagram performance snapshots collected from visible profile pages."""
from __future__ import annotations

import re
import json
import subprocess
import sys
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from flask import jsonify, request


_HANDLE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
_SHORTCODE = re.compile(r"^[A-Za-z0-9_-]{3,100}$")


def _count(value, *, required=False):
    if value is None or value == "":
        if required:
            raise ValueError("Número de desempenho inválido.")
        return None
    if isinstance(value, bool):
        raise ValueError("Número de desempenho inválido.")
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Número de desempenho inválido.") from None
    if number < 0 or number > 10_000_000_000:
        raise ValueError("Número de desempenho fora do limite.")
    return number


def _handle(value):
    if not isinstance(value, str):
        return ""
    value = value.strip().lstrip("@").lower()
    return value if _HANDLE.fullmatch(value) else ""


class Performance:
    def __init__(self, root):
        self.path = Path(root) / "studio_performance.sqlite3"
        self.root = Path(root)
        self.mlabs_sync_lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS captures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id TEXT NOT NULL,
                handle TEXT NOT NULL,
                display_name TEXT NOT NULL DEFAULT '',
                followers INTEGER,
                following INTEGER,
                posts_count INTEGER,
                reels_count INTEGER,
                total_views INTEGER,
                source TEXT NOT NULL DEFAULT 'extension',
                status TEXT NOT NULL DEFAULT 'ok',
                captured_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                mlabs_report_json TEXT
            )""")
            capture_columns={row['name'] for row in db.execute("PRAGMA table_info(captures)")}
            if 'mlabs_report_json' not in capture_columns:
                db.execute("ALTER TABLE captures ADD COLUMN mlabs_report_json TEXT")
            db.execute("""CREATE INDEX IF NOT EXISTS captures_profile_time
                ON captures(profile_id, captured_at DESC)""")
            db.execute("""CREATE TABLE IF NOT EXISTS reels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                capture_id INTEGER NOT NULL REFERENCES captures(id) ON DELETE CASCADE,
                shortcode TEXT NOT NULL,
                caption TEXT,
                views INTEGER,
                likes INTEGER,
                comments INTEGER,
                published_at TEXT,
                UNIQUE(capture_id, shortcode)
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS reels_capture_views ON reels(capture_id, views DESC)")

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def capture(self, data, editor):
        if not isinstance(data, dict):
            raise ValueError("Dados de desempenho inválidos.")
        profile_id = data.get("profileId")
        if not isinstance(profile_id, str) or not re.fullmatch(r"[0-9a-f]{32}", profile_id):
            raise ValueError("Perfil do Studio inválido.")
        profile = editor.profile(profile_id)
        if not profile:
            raise ValueError("Este perfil não está cadastrado no Studio.")
        handle = _handle(data.get("handle"))
        expected = _handle(profile.get("handle"))
        if not handle or handle != expected:
            raise ValueError("O @perfil recebido não corresponde ao perfil do Studio.")

        status = data.get("status", "ok")
        if status not in ("ok", "missing", "needs_attention"):
            raise ValueError("Status da captura inválido.")
        followers = _count(data.get("followers"))
        following = _count(data.get("following"))
        posts_count = _count(data.get("postsCount"))
        supplied_reels = data.get("reels", [])
        if not isinstance(supplied_reels, list) or len(supplied_reels) > 60:
            raise ValueError("A captura aceita até 60 Reels por perfil.")

        reels = []
        seen = set()
        for value in supplied_reels:
            if not isinstance(value, dict):
                continue
            shortcode = value.get("shortcode")
            if not isinstance(shortcode, str) or not _SHORTCODE.fullmatch(shortcode.strip()):
                continue
            shortcode = shortcode.strip()
            if shortcode in seen:
                continue
            seen.add(shortcode)
            reels.append({
                "shortcode": shortcode,
                "caption": value.get("caption", "")[:1000] if isinstance(value.get("caption"), str) else None,
                "views": _count(value.get("views")),
                "likes": _count(value.get("likes")),
                "comments": _count(value.get("comments")),
                "published_at": value.get("publishedAt", "")[:40] if isinstance(value.get("publishedAt"), str) else None,
            })

        visible_reels = [reel for reel in reels if reel["views"] is not None]
        reels_count = _count(data.get("reelsCount"))
        if reels_count is None:
            reels_count = len(reels)
        total_views = sum(reel["views"] for reel in visible_reels) if visible_reels else None
        display_name = profile.get("name") or f"@{handle}"
        with self.db() as db:
            cursor = db.execute(
                """INSERT INTO captures(profile_id,handle,display_name,followers,following,posts_count,reels_count,total_views,source,status)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (profile_id, handle, str(display_name)[:120], followers, following, posts_count,
                 reels_count, total_views, "instagram-extension", status),
            )
            capture_id = cursor.lastrowid
            if reels:
                db.executemany(
                    """INSERT INTO reels(capture_id,shortcode,caption,views,likes,comments,published_at)
                       VALUES(?,?,?,?,?,?,?)""",
                    [(capture_id, r["shortcode"], r["caption"], r["views"], r["likes"], r["comments"], r["published_at"]) for r in reels],
                )
        return {"ok": True, "captureId": capture_id, "savedReels": len(reels), "totalViews": total_views}

    def save_mlabs_report(self, profile, report):
        if not isinstance(report,dict) or report.get('source')!='mlabs-analytics':
            raise ValueError('A mLabs não retornou um relatório válido.')
        handle=_handle(profile.get('handle'))
        if not handle or _handle(report.get('handle'))!=handle:
            raise ValueError('O relatório mLabs não corresponde ao perfil selecionado no Studio.')
        encoded=json.dumps(report,ensure_ascii=False,separators=(',',':'))
        if len(encoded.encode('utf-8'))>5_000_000:
            raise ValueError('O relatório da mLabs excedeu o tamanho seguro para salvar localmente.')
        with self.db() as db:
            cursor=db.execute(
                '''INSERT INTO captures(profile_id,handle,display_name,source,status,mlabs_report_json)
                   VALUES(?,?,?,?,?,?)''',
                (profile['id'],handle,str(profile.get('name') or f'@{handle}')[:120],
                 'mlabs-analytics','ok',encoded),
            )
        return {'ok':True,'captureId':cursor.lastrowid,'reportAt':None,'period':report.get('period')}

    def sync_mlabs_report(self,data,editor,mlabs):
        if not isinstance(data,dict):
            raise ValueError('Pedido de relatório inválido.')
        profile_id=data.get('profileId')
        if not isinstance(profile_id,str) or not re.fullmatch(r'[0-9a-f]{32}',profile_id):
            raise ValueError('Perfil do Studio inválido.')
        profile=editor.profile(profile_id)
        if not profile or profile.get('archived'):
            raise ValueError('Escolha um perfil ativo do Studio.')
        handle=_handle(profile.get('handle'))
        if not handle:
            raise ValueError('O perfil selecionado não tem um @ válido.')
        try:
            account=mlabs.binding(profile_id)
        except ValueError as error:
            raise ValueError(str(error)) from None
        if hasattr(mlabs,'account_running'):
            with mlabs.lock,mlabs.db() as db:
                if mlabs.account_running(db,account):
                    raise ValueError('Esta conta mLabs está publicando. Aguarde o envio terminar para ler os Insights.')

        start_raw=data.get('startDate')
        end_raw=data.get('endDate')
        try:
            start=date.fromisoformat(start_raw)
            end=date.fromisoformat(end_raw)
        except (TypeError,ValueError):
            raise ValueError('Escolha datas válidas para o relatório mLabs.') from None
        if start.isoformat()!=start_raw or end.isoformat()!=end_raw or end<start or (end-start).days>365:
            raise ValueError('Escolha um período válido de até 366 dias.')

        worker=self.root/'wallace_mlabs_sync.py'
        if not worker.is_file():
            raise ValueError('O sincronizador da mLabs não foi encontrado.')
        if not self.mlabs_sync_lock.acquire(blocking=False):
            raise ValueError('Já existe uma leitura de relatório mLabs em andamento.')
        try:
            result=subprocess.run(
                [sys.executable,str(worker),'--root',str(self.root),'--account',account,
                 '--analytics','--profile-handle',handle,'--start-date',start.isoformat(),
                 '--end-date',end.isoformat()],
                capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=180,
            )
            output='\n'.join(line for line in result.stdout.splitlines() if line.strip())
            payload=None
            if output:
                try:payload=json.loads(output.splitlines()[-1])
                except (TypeError,ValueError):payload=None
            if result.returncode!=0 or not isinstance(payload,dict) or payload.get('ok') is not True:
                worker_error=(payload or {}).get('error')
                # Never return raw process output: it could include request or
                # browser details. The worker's user-facing message is safe.
                if not isinstance(worker_error,str) or not worker_error.strip():
                    worker_error='Não foi possível ler o relatório mLabs. Confira o acesso e tente novamente.'
                raise ValueError(worker_error[:300])
            saved=self.save_mlabs_report(profile,payload)
            with self.db() as db:
                row=db.execute('SELECT captured_at FROM captures WHERE id=?',(saved['captureId'],)).fetchone()
            saved['reportAt']=row['captured_at'] if row else None
            return saved
        except subprocess.TimeoutExpired:
            raise ValueError('A leitura do Analytics da mLabs demorou demais. Tente novamente.') from None
        finally:
            self.mlabs_sync_lock.release()

    @staticmethod
    def _history_rows(db, profile_id, limit, before_at=None, before_id=None):
        query = """SELECT id,profile_id,handle,display_name,followers,following,posts_count,
                          reels_count,total_views,source,status,captured_at
                   FROM captures
                   WHERE profile_id=?
                     AND source!='mlabs-analytics'
                     AND captured_at >= strftime('%Y-%m-%dT%H:%M:%fZ','now','-90 days')"""
        params = [profile_id]
        if before_at is not None and before_id is not None:
            query += " AND (captured_at < ? OR (captured_at = ? AND id < ?))"
            params.extend((before_at, before_at, before_id))
        query += " ORDER BY captured_at DESC,id DESC LIMIT ?"
        params.append(limit + 1)
        rows = [dict(row) for row in db.execute(query, params).fetchall()]
        has_more = len(rows) > limit
        rows = rows[:limit]
        return rows, has_more

    def state(self, editor, history_profile_id=None, history_cursor_at=None, history_cursor_id=None, history_limit=30):
        profiles = [p for p in editor.profiles() if not p.get("archived")]
        profiles = [p for p in profiles if _handle(p.get("handle"))]
        profiles.sort(key=lambda p: _handle(p.get("handle")))
        ids = [p["id"] for p in profiles]
        if history_profile_id is not None:
            if history_profile_id not in ids:
                raise ValueError("Perfil ativo não encontrado para carregar o histórico.")
            with self.db() as db:
                items, has_more = self._history_rows(db, history_profile_id, history_limit, history_cursor_at, history_cursor_id)
            return {"historyPage": {
                "profileId": history_profile_id,
                "items": items,
                "hasMore": has_more,
                "nextCursor": {"capturedAt": items[-1]["captured_at"], "id": items[-1]["id"]} if has_more and items else None,
            }}
        if not ids:
            return {"profiles": [], "topReels": [], "totalProfiles": 0, "syncedProfiles": 0, "mlabsAnalyticsAvailable": True}
        with self.db() as db:
            by_profile = {}
            history_by_profile = {}
            for profile_id in ids:
                rows = db.execute(
                    "SELECT * FROM captures WHERE profile_id=? AND source!='mlabs-analytics' ORDER BY captured_at DESC,id DESC LIMIT 2",
                    (profile_id,),
                ).fetchall()
                by_profile[profile_id] = [dict(row) for row in rows]
                history_rows, has_more = self._history_rows(db, profile_id, history_limit)
                history_by_profile[profile_id] = {
                    "items": history_rows,
                    "hasMore": has_more,
                    "nextCursor": {"capturedAt": history_rows[-1]["captured_at"], "id": history_rows[-1]["id"]} if has_more and history_rows else None,
                }
            mlabs_by_profile={}
            for profile_id in ids:
                row=db.execute(
                    '''SELECT mlabs_report_json,captured_at FROM captures
                       WHERE profile_id=? AND source='mlabs-analytics' AND mlabs_report_json IS NOT NULL
                       ORDER BY captured_at DESC,id DESC LIMIT 1''',(profile_id,),
                ).fetchone()
                if row:
                    try:report=json.loads(row['mlabs_report_json'])
                    except (TypeError,ValueError):report=None
                    mlabs_by_profile[profile_id]={'report':report,'capturedAt':row['captured_at']}
            capture_ids = [history[0]["id"] for history in by_profile.values() if history]
            reels_by_capture = {}
            if capture_ids:
                reel_slots = ",".join("?" for _ in capture_ids)
                reel_rows = db.execute(
                    f"SELECT * FROM reels WHERE capture_id IN ({reel_slots}) ORDER BY views DESC, id DESC",
                    capture_ids,
                ).fetchall()
                for row in reel_rows:
                    reels_by_capture.setdefault(row["capture_id"], []).append(dict(row))

        output = []
        top_reels = []
        for profile in profiles:
            handle = _handle(profile.get("handle"))
            history = by_profile.get(profile["id"], [])
            latest = history[0] if history else None
            previous = history[1] if len(history) > 1 else None
            reels = reels_by_capture.get(latest["id"], []) if latest else []
            for reel in reels:
                if reel["views"] is not None:
                    top_reels.append({**reel, "handle": handle, "profileName": profile.get("name") or handle})
            output.append({
                "id": profile["id"], "name": profile.get("name") or f"@{handle}", "handle": handle,
                "archived": False, "latest": latest, "previous": previous,
                "reels": reels[:30],
                "history": history_by_profile.get(profile["id"], {}).get("items", []),
                "historyHasMore": history_by_profile.get(profile["id"], {}).get("hasMore", False),
                "historyCursor": history_by_profile.get(profile["id"], {}).get("nextCursor"),
                "mlabsReport": mlabs_by_profile.get(profile['id'],{}).get('report'),
                "mlabsReportAt": mlabs_by_profile.get(profile['id'],{}).get('capturedAt'),
            })
        top_reels.sort(key=lambda item: item["views"] or 0, reverse=True)
        return {
            "profiles": output,
            "topReels": top_reels[:20],
            "totalProfiles": len(output),
            "syncedProfiles": sum(1 for profile in output if profile["latest"] and profile["latest"]["status"] == "ok"),
            "mlabsAnalyticsAvailable": True,
        }

    def overview_state(self, profiles):
        """Return only the latest follower snapshot needed for Overview."""
        active=[p for p in profiles if isinstance(p,dict) and not p.get('archived') and p.get('id')]
        if not active:
            return {'profiles':[]}
        with self.db() as db:
            output=[]
            for profile in active:
                row=db.execute(
                    "SELECT followers,status FROM captures WHERE profile_id=? AND source!='mlabs-analytics' ORDER BY captured_at DESC,id DESC LIMIT 1",
                    (str(profile['id']),),
                ).fetchone()
                output.append(dict(
                    handle=profile.get('handle') or '',
                    latest=dict(followers=row['followers'],status=row['status'] or '') if row else None,
                ))
        return {'profiles':output}


def register_performance(app, studio):
    service = Performance(studio.root)
    app.performance = service

    @app.get("/api/performance/state")
    def performance_state():
        history_profile_id = request.args.get("history_profile_id")
        try:
            history_cursor_at = request.args.get("history_cursor_at")
            history_cursor_raw = request.args.get("history_cursor_id")
            history_cursor_id = int(history_cursor_raw) if history_cursor_raw else None
            history_limit = int(request.args.get("history_limit", "30"))
        except (TypeError, ValueError):
            return jsonify({"error": "Parâmetros de paginação do histórico inválidos."}), 400
        if ((history_cursor_at is None) != (history_cursor_id is None)
                or (history_cursor_at is not None and (len(history_cursor_at) > 40 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z", history_cursor_at)))
                or (history_cursor_id is not None and history_cursor_id < 1)
                or history_limit < 1 or history_limit > 100):
            return jsonify({"error": "Parâmetros de paginação do histórico inválidos."}), 400
        try:
            return jsonify(service.state(
                app.editor,
                history_profile_id=history_profile_id,
                history_cursor_at=history_cursor_at,
                history_cursor_id=history_cursor_id,
                history_limit=history_limit,
            ))
        except ValueError as error:
            return jsonify({"error": str(error)}), 404

    @app.post("/api/performance/capture")
    def performance_capture():
        data = request.get_json(silent=True) or {}
        try:
            if data.get('mode')=='mlabs':
                return jsonify(service.sync_mlabs_report(data,app.editor,app.mlabs))
            return jsonify(service.capture(data, app.editor))
        except ValueError as error:
            return jsonify({'error':str(error)}),400

    @app.post("/api/extension/instagram/performance")
    def performance_extension_capture():
        data = request.get_json(silent=True) or {}
        return jsonify(service.capture(data, app.editor))
