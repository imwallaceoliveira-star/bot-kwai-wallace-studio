"""Operational Assistant LAB service built on the Studio's existing engines."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, datetime, timedelta
from io import BytesIO
import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from flask import jsonify, request, send_file

from wallace_core import Cancelled, KwaiClient, Video
from wallace_dailymotion import search as dailymotion_search
from wallace_editor import crop_settings
from wallace_covers import fetch_cover

from .planner import build_plan, parse_objective
from .storage import connect_assistant_database, initialize_assistant_database


TERMINAL_STATES = {"DONE", "CANCELLED"}
PUBLIC_STATES = {
    "PLANNED", "SEARCHING", "WAITING_REVIEW", "QUEUED_DOWNLOAD", "DOWNLOADING",
    "READY_TO_RENDER", "RENDERING", "WAITING_FINAL_APPROVAL", "PUBLISHING", "PAUSED",
    "PARTIAL", "DONE", "FAILED", "CANCELLED",
}


def _json(value, fallback):
    try:
        result = json.loads(value)
        return result if isinstance(result, type(fallback)) else fallback
    except (TypeError, ValueError):
        return fallback


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _split_terms(value):
    if isinstance(value, list):
        values = value
    elif isinstance(value, str):
        values = re.split(r"[\n,;]+", value)
    else:
        values = []
    return list(dict.fromkeys(str(item).strip() for item in values if str(item).strip()))


class AssistantService:
    def __init__(self, app, data_dir):
        self.app = app
        self.path = Path(data_dir) / "assistant_lab.db"
        initialize_assistant_database(self.path)
        self.lock = threading.RLock()
        self.search_cancels: dict[str, threading.Event] = {}
        self._recover_interrupted()

    @contextmanager
    def db(self):
        connection = connect_assistant_database(self.path)
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _recover_interrupted(self):
        with self.db() as db:
            rows = db.execute("SELECT id,state,progress_json FROM missions WHERE state IN ('SEARCHING','DOWNLOADING','QUEUED_DOWNLOAD','RENDERING')").fetchall()
            for row in rows:
                progress = _json(row["progress_json"], {})
                progress["recovered_after_restart"] = True
                progress["notice"] = "O Studio reiniciou durante esta etapa. Os itens concluídos foram preservados; retome apenas o que ficou pendente."
                db.execute("UPDATE missions SET state='PARTIAL',progress_json=?,next_action='Retomar a etapa pendente',last_error=?,updated_at=? WHERE id=?",
                           (json.dumps(progress, ensure_ascii=False), progress["notice"], _now(), row["id"]))
                self._event(db, row["id"], "MISSION_RECOVERED", progress["notice"])

    @staticmethod
    def _event(db, mission_id, kind, message, payload=None):
        db.execute("INSERT INTO mission_events(mission_id,kind,message,payload_json,created_at) VALUES(?,?,?,?,?)",
                   (mission_id, kind, str(message)[:800], json.dumps(payload or {}, ensure_ascii=False), _now()))

    def _row(self, mission_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM missions WHERE id=?", (mission_id,)).fetchone()
        if not row:
            raise ValueError("Missão não encontrada.")
        return row

    def _update(self, mission_id, *, state=None, config=None, progress=None, next_action=None, last_error=None,
                search_run_id=None, render_queue_id=None, publish_batch_ids=None, event=None):
        now = _now()
        with self.db() as db:
            row = db.execute("SELECT * FROM missions WHERE id=?", (mission_id,)).fetchone()
            if not row:
                raise ValueError("Missão não encontrada.")
            fields = {"updated_at": now}
            if state is not None:
                if state not in PUBLIC_STATES:
                    raise ValueError("Estado de missão inválido.")
                fields["state"] = state
            if config is not None:
                fields["config_json"] = json.dumps(config, ensure_ascii=False)
            if progress is not None:
                fields["progress_json"] = json.dumps(progress, ensure_ascii=False)
            if next_action is not None:
                fields["next_action"] = str(next_action)[:300]
            if last_error is not None:
                fields["last_error"] = str(last_error)[:800]
            if search_run_id is not None:
                fields["search_run_id"] = str(search_run_id)
            if render_queue_id is not None:
                fields["render_queue_id"] = str(render_queue_id)
            if publish_batch_ids is not None:
                fields["publish_batch_ids_json"] = json.dumps(list(publish_batch_ids), ensure_ascii=False)
            assignments = ",".join(f"{key}=?" for key in fields)
            db.execute(f"UPDATE missions SET {assignments} WHERE id=?", (*fields.values(), mission_id))
            if event:
                self._event(db, mission_id, event[0], event[1], event[2] if len(event) > 2 else None)

    def _mission_data(self, row, include_candidates=False):
        config = _json(row["config_json"], {})
        progress = _json(row["progress_json"], {})
        result = {
            "id": row["id"], "profile_id": row["profile_id"], "handle": row["handle"],
            "objective": row["objective"], "state": row["state"], "config": config,
            "progress": progress, "next_action": row["next_action"], "last_error": row["last_error"],
            "search_run_id": row["search_run_id"], "render_queue_id": row["render_queue_id"],
            "publish_batch_ids": _json(row["publish_batch_ids_json"], []),
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        }
        if include_candidates:
            result["candidates"] = self._candidate_rows(row["id"])
            result["events"] = self._event_rows(row["id"])
            result["renders"] = self._render_results(row)
        return result

    def _event_rows(self, mission_id, limit=40):
        with self.db() as db:
            rows = db.execute("SELECT kind,message,payload_json,created_at FROM mission_events WHERE mission_id=? ORDER BY id DESC LIMIT ?", (mission_id, limit)).fetchall()
        return [dict(kind=row[0], message=row[1], payload=_json(row[2], {}), created_at=row[3]) for row in reversed(rows)]

    def _candidate_rows(self, mission_id):
        with self.db() as db:
            rows = db.execute("""WITH ranked AS (
                    SELECT c.search_run_id,c.video_id,c.video_json,c.views,c.relevance,c.rejected_reason,
                           ROW_NUMBER() OVER(PARTITION BY c.video_id ORDER BY r.created_at DESC) AS rank,
                           MAX(c.approved) OVER(PARTITION BY c.video_id) AS any_approved
                    FROM candidates c JOIN search_runs r ON r.id=c.search_run_id WHERE r.mission_id=?
                ) SELECT search_run_id,video_id,video_json,views,relevance,any_approved AS approved,rejected_reason
                  FROM ranked WHERE rank=1 ORDER BY COALESCE(views,-1) DESC,relevance DESC""", (mission_id,)).fetchall()
        result = []
        for row in rows:
            video = _json(row["video_json"], {})
            result.append({
                "id": row["video_id"], "search_run_id": row["search_run_id"],
                "title": str(video.get("title") or "Vídeo")[:300],
                "author": str(video.get("author") or "")[:120], "views": row["views"],
                "duration": video.get("duration"), "published": video.get("published"),
                "source": video.get("source") or "Kwai", "relevance": row["relevance"],
                "approved": bool(row["approved"]), "rejected_reason": row["rejected_reason"],
                "cover_url": f"/api/assistant-lab/candidates/{row['search_run_id']}/{row['video_id']}/cover",
                "url": video.get("url", ""),
            })
        return result

    def _video_payloads(self, mission_id, ids):
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        with self.db() as db:
            rows = db.execute(f"""WITH ranked AS (
                    SELECT c.video_json,c.video_id,ROW_NUMBER() OVER(PARTITION BY c.video_id ORDER BY r.created_at DESC) AS rank
                    FROM candidates c JOIN search_runs r ON r.id=c.search_run_id
                    WHERE r.mission_id=? AND c.video_id IN ({placeholders})
                ) SELECT video_json,video_id FROM ranked WHERE rank=1""", [mission_id, *ids]).fetchall()
        by_id = {row["video_id"]: _json(row["video_json"], {}) for row in rows}
        return [by_id[item] for item in ids if item in by_id]

    def _render_results(self, row):
        queue_id = row["render_queue_id"]
        progress = _json(row["progress_json"], {})
        merged = {str(item.get("id")): dict(item) for item in progress.get("render_results", []) if item.get("id")}
        if queue_id:
            for item in self.app.editor.queue_state():
                if item["id"] == queue_id:
                    merged.update({str(value.get("id")): dict(value) for value in item.get("results") or [] if value.get("id")})
                    break
        return list(merged.values())

    def _candidate_progress(self, mission_id):
        with self.db() as db:
            counts = db.execute("""SELECT COUNT(DISTINCT c.video_id),COUNT(DISTINCT CASE WHEN approved=1 THEN c.video_id END),COUNT(DISTINCT CASE WHEN rejected_reason<>'' THEN c.video_id END)
                FROM candidates c JOIN search_runs r ON r.id=c.search_run_id WHERE r.mission_id=?""", (mission_id,)).fetchone()
        return {"found": int(counts[0] or 0), "approved": int(counts[1] or 0), "rejected": int(counts[2] or 0)}

    def _reconcile(self, row):
        mission_id = row["id"]
        state = row["state"]
        if state == "PAUSED":
            return self._row(mission_id)
        progress = _json(row["progress_json"], {})
        if state == "SEARCHING" and row["search_run_id"]:
            with self.db() as db:
                search_row = db.execute("SELECT progress_json FROM search_runs WHERE id=?", (row["search_run_id"],)).fetchone()
            if search_row:
                live = _json(search_row[0], {})
                progress.update({key: value for key, value in live.items() if key in ("queries", "completed_queries", "pages", "scanned", "found", "partial", "current_query", "failures", "pending_queries", "search_cursors")})
                progress.update(self._candidate_progress(mission_id))
                self._update(mission_id, progress=progress)
        elif state in ("DOWNLOADING", "QUEUED_DOWNLOAD"):
            ids = progress.get("candidate_ids") or []
            if ids:
                with self.app.studio.lock:
                    jobs = [dict(self.app.studio.jobs.get(video_id) or {}) for video_id in ids]
                    pending = any(item.get("origin") == f"assistant:{mission_id}" for item in self.app.studio.pending_batches)
                    current = bool(self.app.studio.busy and self.app.studio.operation == "Baixando vídeos" and any(job.get("state") for job in jobs))
                if pending and not current:
                    if state != "QUEUED_DOWNLOAD":
                        self._update(mission_id, state="QUEUED_DOWNLOAD", next_action="Aguardar sua vez na fila de downloads.")
                    return self._row(mission_id)
                if jobs and all(job.get("state") in ("Concluído", "Já baixado", "Falhou", "Cancelado") for job in jobs):
                    self._finish_download(mission_id, ids)
                    return self._row(mission_id)
        elif state == "RENDERING" and row["render_queue_id"]:
            for item in self.app.editor.queue_state():
                if item["id"] != row["render_queue_id"]:
                    continue
                if item["status"] in ("Concluído", "Concluído com falhas", "Cancelado"):
                    merged = {str(value.get("id")): dict(value) for value in progress.get("render_results", []) if value.get("id")}
                    merged.update({str(value.get("id")): dict(value) for value in item.get("results") or [] if value.get("id")})
                    progress["render_results"] = list(merged.values())
                    expected = set((progress.get("source_map") or {}).values())
                    by_id = {str(value.get("id")): value for value in progress["render_results"]}
                    complete = bool(expected) and expected.issubset(by_id) and all(by_id[key].get("state") == "Concluído" for key in expected)
                    failed = any(value.get("state") == "Falhou" for value in progress["render_results"])
                    if complete:
                        self._update(mission_id, state="WAITING_FINAL_APPROVAL", progress=progress, next_action="Revise os vídeos renderizados e confirme o agendamento.", last_error="", event=("RENDER_FINISHED", "Os vídeos foram renderizados e aguardam sua revisão."))
                    else:
                        message = "A renderização terminou com itens que precisam de revisão." if failed else "A renderização foi interrompida antes de concluir todos os vídeos."
                        self._update(mission_id, state="PARTIAL", progress=progress, next_action="Tente novamente somente os renders que falharam.", last_error=message, event=("RENDER_PARTIAL", message))
                break
        elif state == "PUBLISHING" and row["publish_batch_ids_json"]:
            self._reconcile_publish(mission_id, row, progress)
        return self._row(mission_id)

    def _finish_download(self, mission_id, ids):
        with self.app.studio.lock:
            jobs = {video_id: dict(self.app.studio.jobs.get(video_id) or {}) for video_id in ids}
        done = {video_id: job for video_id, job in jobs.items() if job.get("state") in ("Concluído", "Já baixado")}
        outputs = []
        for video_id, job in done.items():
            for path in job.get("outputs") or ([job.get("info")] if job.get("info") else []):
                if path and Path(path).is_file():
                    outputs.append({"candidate_id": video_id, "path": str(Path(path).resolve())})
        with self.app.editor.lock:
            sources_by_path = {str(Path(source["path"]).resolve()): source for source in self.app.editor.sources.values() if source.get("path")}
        source_map = {entry["candidate_id"]: sources_by_path[entry["path"]]["id"] for entry in outputs if entry["path"] in sources_by_path}
        failures = [{"id": video_id, "state": job.get("state"), "error": job.get("info", "")} for video_id, job in jobs.items() if video_id not in done]
        progress = _json(self._row(mission_id)["progress_json"], {})
        merged_map = dict(progress.get("source_map") or {})
        merged_map.update(source_map)
        merged_outputs = {item.get("candidate_id"): item for item in (progress.get("download_outputs") or []) if item.get("candidate_id")}
        merged_outputs.update({item.get("candidate_id"): item for item in outputs if item.get("candidate_id")})
        previous_failures = {item.get("id"): item for item in (progress.get("download_failures") or []) if item.get("id")}
        previous_failures.update({item.get("id"): item for item in failures if item.get("id")})
        for video_id in done:
            previous_failures.pop(video_id, None)
        progress.update(download_outputs=list(merged_outputs.values()), source_map=merged_map,
                        download_failures=list(previous_failures.values()), downloaded=len(merged_outputs), imported=len(merged_map))
        if previous_failures:
            self._update(mission_id, state="PARTIAL", progress=progress, next_action="Tentar novamente somente os downloads que falharam.", last_error=f"{len(previous_failures)} item(ns) falharam; os demais seguem disponíveis.", event=("DOWNLOAD_PARTIAL", "O lote terminou com falhas isoladas.", {"failed": len(previous_failures), "downloaded": len(outputs)}))
        elif not outputs:
            self._update(mission_id, state="FAILED", progress=progress, next_action="Revise os vídeos aprovados e tente o download novamente.", last_error="Nenhum arquivo foi baixado.", event=("DOWNLOAD_FAILED", "Nenhum arquivo foi baixado."))
        else:
            self._update(mission_id, state="READY_TO_RENDER", progress=progress, next_action="Confira a prévia e inicie a renderização.", last_error="", event=("DOWNLOAD_FINISHED", f"{len(outputs)} vídeo(s) baixados e enviados ao Editor."))

    def _reconcile_publish(self, mission_id, row, progress):
        batch_ids = _json(row["publish_batch_ids_json"], [])
        if not batch_ids:
            return
        with self.app.mlabs.db() as db:
            placeholders = ",".join("?" for _ in batch_ids)
            batches = db.execute(f"SELECT id,status FROM batches WHERE id IN ({placeholders})", batch_ids).fetchall()
            item_states = [str(result[0] or "") for result in db.execute(f"SELECT i.status FROM items i WHERE i.batch IN ({placeholders})", batch_ids).fetchall()]
        if not batches:
            return
        if any(str(batch["status"]).startswith("Pausado") or batch["status"] == "Falhou" for batch in batches) or any(value.startswith("Falhou:") for value in item_states):
            self._update(mission_id, state="PARTIAL", progress=progress, next_action="Abra a atividade mLabs e tente novamente somente os itens que falharam.", last_error="A mLabs reportou pelo menos uma falha no lote.", event=("PUBLISH_PARTIAL", "A mLabs terminou com itens que precisam de atenção."))
        elif item_states and all(value.startswith(("Agendado na mLabs", "Enviado para publicação na mLabs")) for value in item_states):
            self._update(mission_id, state="DONE", progress=dict(progress, confirmed_posts=len(item_states)), next_action="Missão concluída; publicações confirmadas pela mLabs.", last_error="", event=("MISSION_DONE", f"{len(item_states)} publicação(ões) confirmadas pela mLabs."))

    def profiles(self):
        return [dict(id=profile["id"], name=profile.get("name") or profile.get("handle") or "Perfil", handle=profile.get("handle", ""), archived=False,
                     has_template=bool(profile.get("template")), has_cover=False, phrase_enabled=profile.get("phrase_enabled", True))
                for profile in self.app.editor.profiles() if not profile.get("archived")]

    def state(self):
        missions = []
        with self.db() as db:
            rows = db.execute("SELECT * FROM missions ORDER BY created_at DESC LIMIT 30").fetchall()
        for row in rows:
            missions.append(self._mission_data(self._reconcile(row)))
        try:
            publishing = bool(self.app.mlabs.state().get("running"))
        except Exception:
            publishing = False
        return {"enabled": True, "storage_ready": True, "phase": "operational", "version": "1.0-beta",
            "profiles": self.profiles(), "missions": missions, "recipes": self.recipes(),
            "queue": {"downloads": bool(self.app.studio.busy), "render": bool(self.app.editor.export_busy),
                          "publishing": publishing, "download_limit": 3},
                "capabilities": {"search": ["Kwai", "Dailymotion"], "instagram_search": False,
                                 "viral_test": True, "editor_render": True, "mlabs_schedule": True}}

    def recipes(self):
        with self.db() as db:
            rows = db.execute("SELECT profile_id,name,config_json,created_at,updated_at FROM recipes ORDER BY updated_at DESC").fetchall()
        return [dict(profile_id=row[0], name=row[1], config=_json(row[2], {}), created_at=row[3], updated_at=row[4]) for row in rows]

    def plan(self, data):
        profiles = self.app.editor.profiles()
        profile_id = str(data.get("profile") or "")
        objective = str(data.get("objective") or "").strip()
        parsed = parse_objective(objective, profiles, profile_id)
        profile_id = parsed["profile"]["id"]
        terms = _split_terms(data.get("query_terms"))
        recipe = self.recipe(profile_id)
        if not terms and recipe:
            terms = recipe.get("query_terms", [])
        if not terms:
            terms = [parsed["profile"].get("name") or parsed["profile"].get("handle")]
        reserved = {}
        calendar_verified = False
        calendar_note = "A conta mLabs ainda não está vinculada; vincule-a antes de agendar."
        try:
            account = self.app.mlabs.binding(profile_id)
            with self.app.mlabs.db() as db:
                reserved = self.app.mlabs._reserved_by_day(db, account)
            calendar_verified = self.app.mlabs.calendar_fresh(account)
            calendar_note = ("Agenda mLabs sincronizada recentemente; será reconferida antes do agendamento."
                             if calendar_verified else "Estimativa local; a agenda será sincronizada e confirmada na mLabs antes do agendamento.")
        except Exception:
            pass
        plan = build_plan(parsed, terms, reserved=reserved, daily_limit=data.get("daily_limit", 5),
                          start_day=data.get("start_day") or None, publish_time=data.get("publish_time") or "09:00",
                          requested_count=data.get("goal_count") or None)
        viral_mode = str(data.get("viral_mode") or (recipe or {}).get("viral_mode") or "")
        if viral_mode not in ("", "shorten", "multiply"):
            raise ValueError("Escolha um Teste viral válido.")
        plan["viral_mode"] = viral_mode
        plan["calendar_verified"] = calendar_verified
        plan["calendar_note"] = calendar_note
        plan["source_supported"] = plan["source"] in ("Kwai", "Dailymotion")
        if not plan["source_supported"]:
            plan["source_note"] = "A busca pelo Instagram continua disponível pela extensão; nesta missão, a coleta automática usa Kwai ou Dailymotion."
        return plan

    def recipe(self, profile_id):
        with self.db() as db:
            row = db.execute("SELECT config_json FROM recipes WHERE profile_id=?", (profile_id,)).fetchone()
        return _json(row[0], {}) if row else None

    def save_recipe(self, data):
        profile_id = str(data.get("profile") or "")
        profile = self.app.editor.profile(profile_id)
        if not profile or profile.get("archived"):
            raise ValueError("Escolha um perfil ativo do Editor.")
        terms = _split_terms(data.get("query_terms"))
        if len(terms) > 20 or any(len(term) > 120 for term in terms):
            raise ValueError("Use até 20 termos de até 120 caracteres.")
        name = str(data.get("name") or profile.get("name") or profile.get("handle") or "Receita").strip()[:80]
        viral_mode = str(data.get("viral_mode") or "")
        if viral_mode not in ("", "shorten", "multiply"):
            raise ValueError("Escolha um Teste viral válido.")
        config = {"query_terms": terms, "daily_limit": 10 if str(data.get("daily_limit")) in ("10", "daynight", "5+5") else 5,
                  "publish_time": str(data.get("publish_time") or "09:00"), "viral_mode": viral_mode}
        now = _now()
        with self.db() as db:
            db.execute("""INSERT INTO recipes(profile_id,name,config_json,created_at,updated_at) VALUES(?,?,?,?,?)
                ON CONFLICT(profile_id) DO UPDATE SET name=excluded.name,config_json=excluded.config_json,updated_at=excluded.updated_at""",
                (profile_id, name, json.dumps(config, ensure_ascii=False), now, now))
        return dict(profile_id=profile_id, name=name, config=config)

    def create_mission(self, data):
        plan = self.plan(data)
        if not plan["source_supported"]:
            raise ValueError(plan.get("source_note") or "Fonte não disponível para busca automática.")
        mission_id = uuid.uuid4().hex
        now = _now()
        config = dict(plan)
        progress = {"found": 0, "approved": 0, "rejected": 0, "downloaded": 0, "rendered": 0,
                    "search_queries": [], "query_results": [], "candidate_ids": [], "download_outputs": [],
                    "source_map": {}, "render_results": [], "download_failures": []}
        with self.db() as db:
            db.execute("""INSERT INTO missions(id,profile_id,handle,objective,state,config_json,progress_json,next_action,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)""", (mission_id, plan["profile"]["id"], plan["profile"]["handle"],
                plan["objective"], "PLANNED", json.dumps(config, ensure_ascii=False), json.dumps(progress, ensure_ascii=False),
                "Inicie a busca para encontrar candidatos e revisar os mais visualizados entre os resultados.", now, now))
            self._event(db, mission_id, "MISSION_CREATED", "Plano criado; nenhuma busca, download ou publicação foi iniciada.", {"goal": plan["requested_count"]})
        return self._mission_data(self._row(mission_id), include_candidates=True)

    def start_search(self, mission_id, append=False, extra_terms=None):
        row = self._row(mission_id)
        if row["state"] not in ("PLANNED", "PARTIAL", "WAITING_REVIEW", "PAUSED", "FAILED"):
            raise ValueError("Esta missão não está pronta para iniciar outra busca.")
        config = _json(row["config_json"], {})
        if config.get("source") not in ("Kwai", "Dailymotion"):
            raise ValueError("Fonte de busca indisponível nesta missão.")
        run_id = uuid.uuid4().hex
        terms = config.get("query_terms") or [row["handle"]]
        now = _now()
        prior_progress = _json(row["progress_json"], {}) if append else {}
        if append:
            prior_queries = list(prior_progress.get("search_queries") or [])
            pending = list(prior_progress.get("pending_queries") or [])
            existing = {str(value).casefold() for value in prior_queries}
            terms = list(dict.fromkeys(pending + [term for term in _split_terms(extra_terms) if term.casefold() not in existing and term not in pending]))
            if not terms:
                raise ValueError("Informe novos termos para buscar mais vídeos.")
        progress = {"queries": len(terms), "completed_queries": 0, "pages": 0, "scanned": 0, "found": 0,
                    "partial": False, "current_query": "", "failures": [], "search_queries": list(prior_progress.get("search_queries") or []),
                    "query_results": list(prior_progress.get("query_results") or []), "approved": int(prior_progress.get("approved") or 0),
                    "rejected": int(prior_progress.get("rejected") or 0), "downloaded": int(prior_progress.get("downloaded") or 0),
                    "candidate_ids": list(prior_progress.get("candidate_ids") or []), "download_outputs": list(prior_progress.get("download_outputs") or []),
                    "source_map": dict(prior_progress.get("source_map") or {}), "render_results": list(prior_progress.get("render_results") or []),
                    "download_failures": list(prior_progress.get("download_failures") or []),
                    "pending_queries": [], "search_cursors": dict(prior_progress.get("search_cursors") or {})}
        cancel = threading.Event()
        with self.lock:
            self.search_cancels[mission_id] = cancel
        with self.db() as db:
            db.execute("INSERT INTO search_runs(id,mission_id,state,queries_json,progress_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                       (run_id, mission_id, "SEARCHING", json.dumps(terms, ensure_ascii=False), json.dumps(progress, ensure_ascii=False), now, now))
            self._event(db, mission_id, "SEARCH_STARTED", f"Busca iniciada com {len(terms)} termo(s).", {"run_id": run_id})
        self._update(mission_id, state="SEARCHING", progress=progress, next_action="Acompanhar a busca e depois revisar os candidatos.", last_error="", search_run_id=run_id)
        threading.Thread(target=self._search_worker, args=(mission_id, run_id, list(terms), cancel, dict(progress.get("search_cursors") or {}), append), daemon=True, name=f"assistant-search-{mission_id[:8]}").start()
        return self._mission_data(self._row(mission_id), include_candidates=True)

    def _search_worker(self, mission_id, run_id, terms, cancel, initial_cursors=None, append=False):
        from wallace_core import KwaiClient
        config = _json(self._row(mission_id)["config_json"], {})
        network = config.get("source", "Kwai")
        found = {}
        before = _json(self._row(mission_id)["progress_json"], {}) if append else {}
        pages = int(before.get("pages") or 0)
        scanned = int(before.get("scanned") or 0)
        completed = []
        failures = []
        partial = False
        cursors = dict(initial_cursors or {})
        pending = []
        client = KwaiClient(cancel) if network == "Kwai" else None
        try:
            for term in terms:
                if cancel.is_set():
                    raise Cancelled()
                cursor = cursors.get(term)
                term_seen = 0
                has_more = False
                error = ""
                page_limit = 12
                for page_number in range(page_limit):
                    if cancel.is_set():
                        raise Cancelled()
                    try:
                        mode = "Perfil" if str(term).startswith("@") else "Palavra-chave"
                        if network == "Kwai":
                            page = client.search_page(term, mode, cursor, 50)
                        else:
                            page = dailymotion_search(term, mode, cancel, cursor, 20)
                        videos = page.videos
                        has_more = bool(page.has_more)
                        next_cursor = page.cursor
                        scanned += len(videos)
                        pages += 1
                        for video in videos:
                            if getattr(video, "id", ""):
                                found.setdefault(video.id, video)
                        with self.db() as db:
                            for video in videos:
                                if not getattr(video, "id", ""):
                                    continue
                                payload = asdict(video)
                                views = int(video.views) if isinstance(video.views, int) else None
                                db.execute("INSERT OR IGNORE INTO candidates(search_run_id,video_id,video_json,views,relevance) VALUES(?,?,?,?,?)",
                                           (run_id, str(video.id), json.dumps(payload, ensure_ascii=False), views, self._relevance(video, terms)))
                        if not has_more or next_cursor is None or next_cursor == cursor:
                            cursors.pop(term, None)
                            break
                        cursor = next_cursor
                        cursors[term] = cursor
                        term_seen += len(videos)
                        if len(found) >= 500:
                            partial = has_more
                            break
                        if page_number == page_limit - 1:
                            partial = True
                            pending.append(term)
                        self._update_search_progress(mission_id, run_id, terms, completed, pages, scanned, found, partial, failures, term, pending, cursors)
                    except Cancelled:
                        raise
                    except Exception as exc:
                        error = str(exc).split("?")[0][:250]
                        partial = True
                        pending.append(term)
                        if cursor is not None:
                            cursors[term] = cursor
                        break
                completed.append(term)
                if has_more and term not in pending:
                    pending.append(term)
                    partial = True
                if error:
                    failures.append({"term": term, "error": error})
                self._update_search_progress(mission_id, run_id, terms, completed, pages, scanned, found, partial, failures, term, pending, cursors)
            ordered = sorted(found.values(), key=lambda video: (video.views or 0, self._relevance(video, terms)), reverse=True)
            with self.db() as db:
                state = "PARTIAL" if partial or failures else "READY_FOR_REVIEW"
                final_progress = {"queries": len(terms), "completed_queries": len(completed), "pages": pages, "scanned": scanned,
                                  "found": len(ordered), "partial": bool(partial or failures), "current_query": "",
                                  "failures": failures, "pending_queries": list(dict.fromkeys(pending)), "search_cursors": cursors,
                                  "search_queries": list(dict.fromkeys((before.get("search_queries") or []) + [term for term in terms if term not in pending])),
                                  "query_results": self._query_result_stats(terms, ordered), "approved": self._candidate_progress(mission_id)["approved"],
                                  "rejected": self._candidate_progress(mission_id)["rejected"], "downloaded": int(before.get("downloaded") or 0), "candidate_ids": list(before.get("candidate_ids") or []),
                                  "download_outputs": list(before.get("download_outputs") or []), "source_map": dict(before.get("source_map") or {}),
                                  "render_results": list(before.get("render_results") or []), "download_failures": list(before.get("download_failures") or [])}
                db.execute("UPDATE search_runs SET state=?,progress_json=?,error=?,updated_at=? WHERE id=?",
                           (state, json.dumps(final_progress, ensure_ascii=False), "" if not failures else "; ".join(item["error"] for item in failures)[:700], _now(), run_id))
                self._event(db, mission_id, "SEARCH_FINISHED" if state == "READY_FOR_REVIEW" else "SEARCH_PARTIAL",
                            f"Busca concluída: {len(ordered)} candidatos em {scanned} itens verificados." + (" A busca ficou parcial." if state == "PARTIAL" else ""),
                            {"run_id": run_id, "found": len(ordered), "scanned": scanned, "partial": final_progress["partial"]})
            old = _json(self._row(mission_id)["progress_json"], {})
            # Preserve previous run's approvals and downloaded/rendered progress on a search-more pass.
            final_progress["approved"] = int(self._candidate_progress(mission_id)["approved"])
            final_progress["rejected"] = int(self._candidate_progress(mission_id)["rejected"])
            final_progress["candidate_ids"] = list(old.get("candidate_ids") or [])
            final_progress["download_outputs"] = list(old.get("download_outputs") or [])
            final_progress["source_map"] = dict(old.get("source_map") or {})
            final_progress["render_results"] = list(old.get("render_results") or [])
            final_progress["download_failures"] = list(old.get("download_failures") or [])
            mission_state = "PARTIAL" if final_progress["partial"] else "WAITING_REVIEW"
            self._update(mission_id, state=mission_state, progress=final_progress,
                         next_action="A busca está parcial; amplie os termos ou revise os candidatos atuais." if final_progress["partial"] else "Revise os candidatos, aprove os que servem e baixe a seleção.",
                         last_error="; ".join(item["error"] for item in failures)[:800], search_run_id=run_id)
        except Cancelled:
            with self.db() as db:
                progress = _json(db.execute("SELECT progress_json FROM search_runs WHERE id=?", (run_id,)).fetchone()[0], {})
                progress["partial"] = True
                db.execute("UPDATE search_runs SET state='CANCELLED',progress_json=?,updated_at=? WHERE id=?", (json.dumps(progress, ensure_ascii=False), _now(), run_id))
            current = self._row(mission_id)
            if current["state"] == "SEARCHING":
                self._update(mission_id, state="PARTIAL", next_action="Retome a busca para completar os termos pendentes.", event=("SEARCH_CANCELLED", "Busca cancelada; resultados já encontrados foram preservados."))
        except Exception as exc:
            self._update(mission_id, state="FAILED", last_error=str(exc)[:800], next_action="Tente iniciar a busca novamente.", event=("SEARCH_FAILED", str(exc)[:300]))
        finally:
            if client:
                client.session.close()
            with self.lock:
                self.search_cancels.pop(mission_id, None)

    @staticmethod
    def _relevance(video, terms):
        text = f"{getattr(video, 'title', '')} {getattr(video, 'author', '')}".casefold()
        return round(sum(1.0 for term in terms if term.casefold() in text), 3)

    @staticmethod
    def _query_result_stats(terms, videos):
        return [{"query": term, "found": sum(1 for video in videos if term.casefold() in (str(video.title) + " " + str(video.author)).casefold())} for term in terms]

    def _update_search_progress(self, mission_id, run_id, terms, completed, pages, scanned, found, partial, failures, current, pending=None, cursors=None):
        progress = {"queries": len(terms), "completed_queries": len(completed), "pages": pages, "scanned": scanned,
                    "found": len(found), "partial": bool(partial), "current_query": current, "failures": failures,
                    "pending_queries": list(dict.fromkeys(pending or [])), "search_cursors": dict(cursors or {})}
        with self.db() as db:
            db.execute("UPDATE search_runs SET progress_json=?,updated_at=? WHERE id=?", (json.dumps(progress, ensure_ascii=False), _now(), run_id))
        mission = self._row(mission_id)
        if mission["state"] == "SEARCHING":
            live = _json(mission["progress_json"], {})
            live.update(progress)
            self._update(mission_id, progress=live)

    def approve_candidates(self, mission_id, data):
        row = self._row(mission_id)
        if row["state"] not in ("WAITING_REVIEW", "PARTIAL", "READY_TO_RENDER", "FAILED"):
            raise ValueError("Aguarde a busca terminar para revisar os candidatos.")
        ids = data.get("ids", [])
        if not isinstance(ids, list) or len(ids) > 500:
            raise ValueError("Seleção de candidatos inválida.")
        ids = list(dict.fromkeys(str(item) for item in ids))
        if not ids:
            raise ValueError("Selecione pelo menos um candidato.")
        with self.db() as db:
            runs = [item[0] for item in db.execute("SELECT id FROM search_runs WHERE mission_id=?", (mission_id,)).fetchall()]
            if not runs:
                raise ValueError("Esta missão ainda não tem resultados de busca.")
            run_marks = ",".join("?" for _ in runs)
            marks = ",".join("?" for _ in ids)
            rows = db.execute(f"SELECT video_id FROM candidates WHERE search_run_id IN ({run_marks}) AND video_id IN ({marks})", [*runs, *ids]).fetchall()
            valid = {r[0] for r in rows}
            if valid != set(ids):
                raise ValueError("Alguns candidatos não pertencem a esta missão. Atualize a tela e tente novamente.")
            db.execute(f"UPDATE candidates SET approved=0 WHERE search_run_id IN ({run_marks})", runs)
            db.execute(f"UPDATE candidates SET approved=1,rejected_reason='' WHERE search_run_id IN ({run_marks}) AND video_id IN ({marks})", [*runs, *ids])
            self._event(db, mission_id, "CANDIDATES_APPROVED", f"{len(ids)} candidato(s) aprovado(s) por você.", {"ids": ids})
        progress = _json(row["progress_json"], {})
        counts = self._candidate_progress(mission_id)
        progress.update(counts)
        return self._update(mission_id, progress=progress, next_action="Baixe os candidatos aprovados para enviá-los ao Editor.")

    def reject_candidates(self, mission_id, data):
        ids = data.get("ids", [])
        reason = str(data.get("reason") or "Rejeitado pelo usuário")[:120]
        if not isinstance(ids, list) or not ids or len(ids) > 500:
            raise ValueError("Escolha os candidatos para rejeitar.")
        with self.db() as db:
            runs = [item[0] for item in db.execute("SELECT id FROM search_runs WHERE mission_id=?", (mission_id,)).fetchall()]
            marks = ",".join("?" for _ in runs)
            id_marks = ",".join("?" for _ in ids)
            db.execute(f"UPDATE candidates SET approved=0,rejected_reason=? WHERE search_run_id IN ({marks}) AND video_id IN ({id_marks})", [reason, *runs, *ids])
            self._event(db, mission_id, "CANDIDATES_REJECTED", f"{len(ids)} candidato(s) rejeitado(s).", {"reason": reason})
        row = self._row(mission_id)
        progress = _json(row["progress_json"], {})
        progress.update(self._candidate_progress(mission_id))
        self._update(mission_id, progress=progress, next_action="Continue a revisão ou aprove os candidatos que quer baixar.")

    def download_approved(self, mission_id, data):
        row = self._row(mission_id)
        progress = _json(row["progress_json"], {})
        approved = [candidate["id"] for candidate in self._candidate_rows(mission_id) if candidate["approved"]]
        if data.get("retry"):
            failures = {item["id"] for item in progress.get("download_failures", [])}
            ids = [item for item in approved if item in failures]
            if not ids:
                raise ValueError("Não há downloads falhos entre os candidatos aprovados.")
        else:
            ids = approved
        if not ids:
            raise ValueError("Aprove pelo menos um vídeo antes de baixar.")
        profile_id = row["profile_id"]
        profile = self.app.editor.profile(profile_id)
        if not profile or profile.get("archived"):
            raise ValueError("O perfil escolhido não está mais ativo no Editor.")
        payloads = self._video_payloads(mission_id, ids)
        videos = [Video(**payload) for payload in payloads]
        if not videos:
            raise ValueError("Os vídeos aprovados não estão mais disponíveis. Faça uma nova busca.")
        config = _json(row["config_json"], {})
        progress["candidate_ids"] = list(dict.fromkeys(list(progress.get("candidate_ids") or []) + ids))
        viral_mode = str(data.get("viral_mode") or config.get("viral_mode") or "")
        if viral_mode not in ("", "shorten", "multiply"):
            raise ValueError("Escolha um Teste viral válido.")
        progress["download_failures"] = []
        self._update(mission_id, state="DOWNLOADING", progress=progress, next_action="Baixar e importar os vídeos aprovados no Editor.", last_error="", event=("DOWNLOAD_QUEUED", f"{len(ids)} download(s) encaminhado(s) à fila do Studio."))
        callback = lambda successful: self._finish_download(mission_id, ids)
        try:
            started = self.app.studio.enqueue_batch(
                ids, self.app.studio.settings["pasta"], profile.get("handle", "assistant"),
                editor=self.app.editor, videos=videos, transfer_profile=profile_id, origin=f"assistant:{mission_id}",
                search_context={"query": ", ".join(config.get("query_terms", [])), "mode": "Palavra-chave", "network": config.get("source", "Kwai")},
                profile_target=profile.get("handle", ""), after=callback, viral_mode=viral_mode,
            )
        except Exception as exc:
            self._update(mission_id, state="PARTIAL", progress=progress, next_action="Aguarde o Studio ficar disponível e tente o download novamente.", last_error=str(exc), event=("DOWNLOAD_REJECTED", str(exc)[:300]))
            raise
        if not started:
            self._update(mission_id, state="QUEUED_DOWNLOAD", next_action="Aguardar a tarefa atual e baixar quando sua vez chegar.")
        return self._mission_data(self._reconcile(self._row(mission_id)), include_candidates=True)

    def render_preview(self, mission_id, data):
        row = self._row(mission_id)
        progress = _json(row["progress_json"], {})
        candidate_id = str(data.get("candidate_id") or "")
        source_id = progress.get("source_map", {}).get(candidate_id)
        if not source_id or source_id not in self.app.editor.sources:
            raise ValueError("Este vídeo ainda não foi importado para o Editor.")
        profile = self.app.editor.profile(row["profile_id"])
        if not profile:
            raise ValueError("Perfil do Editor não encontrado.")
        source = self.app.editor.sources[source_id]
        crop = crop_settings(data.get("crop") or {"top": source.get("auto_crop_top", 0), "bottom": source.get("auto_crop_bottom", 0), "fit": data.get("fit", "cover"), "x": 50, "y": 50})
        headline = str(data.get("headline") or "").strip()
        if len(headline) > 280:
            raise ValueError("A headline deve ter no máximo 280 caracteres.")
        if not headline:
            headline = self.app.editor.headline(profile, source_id)[0]
        import tempfile
        with tempfile.TemporaryDirectory(prefix="assistant-preview-") as tmp:
            target = Path(tmp) / "preview.jpg"
            self.app.editor.render(profile, source, crop, headline, target, threading.Event(), True)
            return send_file(BytesIO(target.read_bytes()), mimetype="image/jpeg", max_age=0)

    def start_render(self, mission_id, data):
        row = self._row(mission_id)
        if row["state"] not in ("READY_TO_RENDER", "PARTIAL", "WAITING_REVIEW"):
            raise ValueError("Conclua os downloads antes de renderizar.")
        profile = self.app.editor.profile(row["profile_id"])
        if not profile or profile.get("archived"):
            raise ValueError("O perfil do Editor não está ativo.")
        progress = _json(row["progress_json"], {})
        source_map = progress.get("source_map", {})
        requested = data.get("candidate_ids")
        if data.get("retry_failed"):
            failed_source_ids = {str(item.get("id")) for item in self._render_results(row) if item.get("state") == "Falhou"}
            candidate_ids = [candidate_id for candidate_id, source_id in source_map.items() if source_id in failed_source_ids]
        else:
            candidate_ids = list(dict.fromkeys(str(item) for item in requested)) if isinstance(requested, list) and requested else list(source_map)
        if not candidate_ids:
            raise ValueError("Nenhum arquivo está pronto no Editor.")
        from wallace_editor import crop_settings as normalize_crop
        headline = str(data.get("headline") or "").strip()
        if len(headline) > 280:
            raise ValueError("A headline deve ter no máximo 280 caracteres.")
        items = []
        for candidate_id in candidate_ids:
            source_id = source_map.get(candidate_id)
            source = self.app.editor.sources.get(source_id or "")
            if not source:
                continue
            crop = normalize_crop({"top": source.get("auto_crop_top", 0), "bottom": source.get("auto_crop_bottom", 0),
                                   "fit": data.get("fit", "cover"), "x": 50, "y": 50})
            items.append({"id": source_id, "crop": crop, "headline": headline})
        if not items:
            raise ValueError("Os arquivos escolhidos não estão mais no Editor.")
        folder = Path(self.app.editor.root) / "assistant" / mission_id
        queue_id = self.app.editor.start_export(profile, items, folder)
        progress["render_source_ids"] = [item["id"] for item in items]
        progress["render_candidate_ids"] = candidate_ids
        progress["render_results"] = self._render_results(row)
        self._update(mission_id, state="RENDERING", progress=progress, render_queue_id=queue_id,
                     next_action="Acompanhar a renderização e revisar os vídeos antes de agendar.", last_error="",
                     event=("RENDER_STARTED", f"Renderização iniciada para {len(items)} vídeo(s).", {"queue_id": queue_id}))
        return self._mission_data(self._row(mission_id), include_candidates=True)

    def publish(self, mission_id, data):
        row = self._row(mission_id)
        if row["state"] != "WAITING_FINAL_APPROVAL":
            raise ValueError("Revise os vídeos renderizados antes de confirmar o agendamento.")
        if data.get("confirm") is not True:
            raise ValueError("Confirme o envio para a mLabs para continuar.")
        profile = self.app.editor.profile(row["profile_id"])
        if not profile or profile.get("archived"):
            raise ValueError("O perfil escolhido não está mais ativo.")
        progress = _json(row["progress_json"], {})
        render_results = self._render_results(row)
        succeeded = [item for item in render_results if item.get("state") == "Concluído" and item.get("path") and Path(item["path"]).is_file()]
        selected = data.get("render_ids")
        if isinstance(selected, list) and selected:
            selected_set = set(str(item) for item in selected)
            succeeded = [item for item in succeeded if item.get("id") in selected_set]
        if not succeeded:
            raise ValueError("Não há renders concluídos para enviar.")
        mode = str(data.get("mode") or "schedule")
        if mode not in ("schedule", "now", "now_and_schedule"):
            raise ValueError("Escolha agendar ou publicar agora.")
        if mode == "now" and len(succeeded) > 5:
            raise ValueError("A mLabs aceita até 5 vídeos para publicação imediata. Escolha '5 agora + restante agendado'.")
        start_day = str(data.get("start_day") or _json(row["config_json"], {}).get("start_day") or (date.today() + timedelta(days=1)).isoformat())
        publish_time = str(data.get("publish_time") or _json(row["config_json"], {}).get("publish_time") or "09:00")
        try:
            datetime.strptime(start_day + "T" + publish_time, "%Y-%m-%dT%H:%M")
        except ValueError:
            raise ValueError("Escolha data e horário válidos.") from None
        if mode == "now_and_schedule" and start_day <= date.today().isoformat():
            start_day = (date.today() + timedelta(days=1)).isoformat()
        schedule_variant = "daynight" if data.get("schedule_variant") == "daynight" else "standard"
        schedule_times = [f"{start_day}T{publish_time}"]
        if schedule_variant == "daynight":
            schedule_times = [f"{start_day}T{value}" for value in ("09:00", "10:00", "11:00", "12:00", "13:00", "17:00", "18:00", "19:00", "20:00", "21:00")]
        # Recheck the real calendar/access only after the user explicitly confirms.
        self.app.mlabs.ensure_calendar_fresh(profile["id"], months=3)
        account = self.app.mlabs.binding(profile["id"])
        batch_ids = []
        with self.app.mlabs.db() as db:
            blocked = self.app.mlabs.access_block_reason(db, account)
            if blocked:
                raise ValueError(blocked)
            cover = self.app.mlabs.cover_for_account(account, db)
            caption = str(data.get("caption") or "").strip()[:2200]
            if not caption:
                caption = self.app.mlabs.caption_for_account(account, db)
        paths = [str(Path(item["path"]).resolve()) for item in succeeded]
        if mode == "now_and_schedule":
            immediate, future = paths[:5], paths[5:]
            if immediate:
                batch_ids.append(self.app.mlabs.enqueue(profile, account, [dict(state="Concluído", path=path) for path in immediate], [], "now", "standard", cover, caption))
            if future:
                batch_ids.append(self.app.mlabs.enqueue(profile, account, [dict(state="Concluído", path=path) for path in future], schedule_times, "scheduled", schedule_variant, cover, caption))
        else:
            batch_ids.append(self.app.mlabs.enqueue(profile, account, [dict(state="Concluído", path=path) for path in paths], schedule_times, "scheduled" if mode == "schedule" else "now", schedule_variant if mode == "schedule" else "standard", cover, caption))
        with self.app.mlabs.lock, self.app.mlabs.db() as db:
            for batch_id in batch_ids:
                db.execute("UPDATE batches SET status='Aguardando vaga' WHERE id=?", (batch_id,))
        self.app.mlabs.dispatch_waiting()
        progress["published_paths"] = paths
        progress["delivery_mode"] = mode
        self._update(mission_id, state="PUBLISHING", progress=progress, publish_batch_ids=batch_ids,
                     next_action="Acompanhar as confirmações da mLabs.", last_error="",
                     event=("PUBLISH_CONFIRMED", "Você confirmou o envio dos renders selecionados à mLabs.", {"batch_ids": batch_ids, "mode": mode, "count": len(paths)}))
        return self._mission_data(self._row(mission_id), include_candidates=True)

    def action(self, mission_id, action, data):
        if action == "search":
            return self.start_search(mission_id, bool(data.get("append")), data.get("extra_terms"))
        if action == "approve":
            self.approve_candidates(mission_id, data)
        elif action == "reject":
            self.reject_candidates(mission_id, data)
        elif action == "download":
            return self.download_approved(mission_id, data)
        elif action == "render":
            return self.start_render(mission_id, data)
        elif action == "publish":
            return self.publish(mission_id, data)
        elif action == "pause":
            row = self._row(mission_id)
            if row["state"] in ("DOWNLOADING", "QUEUED_DOWNLOAD", "RENDERING", "PUBLISHING"):
                raise ValueError("Esta etapa já está na fila do módulo responsável e não pode ser pausada por aqui. Você pode continuar usando as outras áreas do Studio.")
            cancel = self.search_cancels.get(mission_id)
            if cancel and row["state"] == "SEARCHING":
                cancel.set()
            progress = _json(row["progress_json"], {})
            progress["paused_from"] = row["state"]
            self._update(mission_id, state="PAUSED", progress=progress, next_action="Retome a missão quando quiser.", event=("MISSION_PAUSED", "Missão pausada pelo usuário."))
        elif action == "resume":
            row = self._row(mission_id)
            if row["state"] != "PAUSED":
                raise ValueError("Esta missão não está pausada.")
            progress = _json(row["progress_json"], {})
            progress.pop("paused_from", "PARTIAL")
            next_state = "PARTIAL" if progress.get("pending_queries") else "WAITING_REVIEW" if self._candidate_rows(mission_id) else "PLANNED"
            self._update(mission_id, state=next_state, progress=progress, next_action="Revise os candidatos ou retome a busca.", event=("MISSION_RESUMED", "Missão retomada."))
        elif action == "cancel":
            row = self._row(mission_id)
            if row["state"] in ("DOWNLOADING", "QUEUED_DOWNLOAD", "RENDERING", "PUBLISHING"):
                raise ValueError("Esta etapa já está na fila de outro módulo e não pode ser cancelada por aqui. Confira o resultado antes de agir.")
            cancel = self.search_cancels.get(mission_id)
            if cancel:
                cancel.set()
            self._update(mission_id, state="CANCELLED", next_action="Missão cancelada.", event=("MISSION_CANCELLED", "Missão cancelada pelo usuário."))
        elif action == "retry-download":
            return self.download_approved(mission_id, dict(data, retry=True))
        elif action == "save-recipe":
            recipe = self.save_recipe(dict(data, profile=self._row(mission_id)["profile_id"]))
            row = self._row(mission_id)
            self._update(mission_id, event=("RECIPE_SAVED", f"Receita {recipe['name']} salva para {row['handle']}."))
        elif action == "delete":
            row = self._row(mission_id)
            if row["state"] in ("SEARCHING", "DOWNLOADING", "QUEUED_DOWNLOAD", "RENDERING", "PUBLISHING"):
                raise ValueError("Pause ou aguarde a atividade antes de remover a missão.")
            with self.db() as db:
                db.execute("DELETE FROM missions WHERE id=?", (mission_id,))
            return {"ok": True}
        else:
            raise ValueError("Ação do Assistente não reconhecida.")
        return self._mission_data(self._reconcile(self._row(mission_id)), include_candidates=True)


def register_assistant_lab(app, data_dir):
    """Add mission APIs only after the feature flag and isolated store are ready."""
    from .feature_flag import assistant_lab_enabled

    enabled = assistant_lab_enabled()
    app.config["ASSISTANT_LAB_ENABLED"] = enabled
    app.config["ASSISTANT_LAB_STORAGE_READY"] = False
    service = None
    if enabled:
        try:
            service = AssistantService(app, data_dir)
            app.config["ASSISTANT_LAB_STORAGE_READY"] = True
        except (OSError, RuntimeError, sqlite3.Error):
            service = None
    app.assistant = service

    @app.get("/api/assistant-lab/config")
    def assistant_lab_config():
        return jsonify(enabled=bool(app.config["ASSISTANT_LAB_ENABLED"]), storage_ready=bool(app.config["ASSISTANT_LAB_STORAGE_READY"]),
                       phase="operational" if service else "0", version="1.0-beta" if service else "0.1-beta")

    @app.get("/api/assistant-lab/state")
    def assistant_state():
        if not service:
            raise ValueError("Assistente LAB indisponível; confira a feature flag e a pasta de dados.")
        return jsonify(service.state())

    @app.post("/api/assistant-lab/plan")
    def assistant_plan():
        if not service:
            raise ValueError("Assistente LAB indisponível.")
        return jsonify(plan=service.plan(request.get_json(silent=True) or {}))

    @app.post("/api/assistant-lab/missions")
    def assistant_create_mission():
        if not service:
            raise ValueError("Assistente LAB indisponível.")
        return jsonify(mission=service.create_mission(request.get_json(silent=True) or {}))

    @app.get("/api/assistant-lab/missions/<mission_id>")
    def assistant_mission(mission_id):
        if not service:
            raise ValueError("Assistente LAB indisponível.")
        row = service._reconcile(service._row(mission_id))
        return jsonify(mission=service._mission_data(row, include_candidates=True))

    @app.post("/api/assistant-lab/missions/<mission_id>/<action>")
    def assistant_mission_action(mission_id, action):
        if not service:
            raise ValueError("Assistente LAB indisponível.")
        result = service.action(mission_id, action, request.get_json(silent=True) or {})
        return jsonify(result if result.get("ok") is True else {"mission": result})

    @app.post("/api/assistant-lab/missions/<mission_id>/preview")
    def assistant_preview(mission_id):
        if not service:
            raise ValueError("Assistente LAB indisponível.")
        return service.render_preview(mission_id, request.get_json(silent=True) or {})

    @app.post("/api/assistant-lab/recipes")
    def assistant_save_recipe():
        if not service:
            raise ValueError("Assistente LAB indisponível.")
        return jsonify(recipe=service.save_recipe(request.get_json(silent=True) or {}))

    @app.get("/api/assistant-lab/missions/<mission_id>/output/<int:index>")
    def assistant_render_output(mission_id, index):
        if not service:
            raise ValueError("Assistente LAB indisponível.")
        row = service._row(mission_id)
        results = service._render_results(row)
        completed = [item for item in results if item.get("state") == "Concluído" and item.get("path")]
        if not 0 <= index < len(completed):
            return "", 404
        path = Path(completed[index]["path"]).resolve()
        root = (Path(app.editor.root) / "assistant" / mission_id).resolve()
        if path.parent != root or not path.is_file() or path.suffix.lower() != ".mp4":
            return "", 404
        return send_file(path, mimetype="video/mp4", conditional=True, max_age=0)

    @app.get("/api/assistant-lab/candidates/<run_id>/<video_id>/cover")
    def assistant_candidate_cover(run_id, video_id):
        if not service:
            raise ValueError("Assistente LAB indisponível.")
        with service.db() as db:
            row = db.execute("SELECT video_json FROM candidates WHERE search_run_id=? AND video_id=?", (run_id, video_id)).fetchone()
        if not row:
            return "", 404
        video = _json(row["video_json"], {})
        urls = tuple(video.get("covers") or [])
        if not urls:
            return "", 404
        picture = fetch_cover(urls, threading.Event(), size=(420, 560))
        if picture is None:
            return "", 404
        output = BytesIO()
        picture.save(output, format="JPEG", quality=88)
        return send_file(BytesIO(output.getvalue()), mimetype="image/jpeg", max_age=0)

    return service
