import hashlib
import json
import sqlite3
import tempfile
import time
from contextlib import contextmanager
import unittest
from pathlib import Path
from types import SimpleNamespace

from wallace_core import Video
from wallace_mlabs import Mlabs
from wallace_onlypult_flow import OnlypultFlow


class OnlypultViralModeTests(unittest.TestCase):
    def test_releases_same_selection_when_backend_restart_left_it_before_download(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = {"id": "profile-1", "handle": "@perfil", "folder": str(root)}
            video = Video(id="video-1", url="https://k.kwai.com/p/video-1", title="Teste")
            editor_db = root / "editor.sqlite3"
            db = sqlite3.connect(editor_db)
            try:
                db.execute("CREATE TABLE render_queue(id TEXT,profile TEXT,created REAL,status TEXT,results TEXT)")
                db.commit()
            finally:
                db.close()
            @contextmanager
            def editor_connection():
                connection = sqlite3.connect(editor_db)
                try:
                    yield connection
                    connection.commit()
                finally:
                    connection.close()
            editor = SimpleNamespace(
                profile=lambda profile_id: profile if profile_id == "profile-1" else None,
                db=editor_connection,
            )
            baskets = SimpleNamespace(records=lambda profile_id: [video])
            app = SimpleNamespace(editor=editor, baskets=baskets)
            calls = []
            studio = SimpleNamespace(
                root=root, settings={"pasta": str(root)}, tasks_paused=False,
                enqueue_batch=lambda *args, **kwargs: calls.append(kwargs),
            )
            flow = OnlypultFlow(app, studio)
            flow._profile_has_active_flow = lambda profile_id, handle: False
            fingerprint = hashlib.sha256(
                json.dumps(["profile-1", "video-1"], separators=(",", ":"), ensure_ascii=False)
                .encode("utf8")
            ).hexdigest()
            with flow.db() as db:
                db.execute(
                    "INSERT INTO flows(id,profile,handle,count,created,status,error,selection_hash) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    ("orphan", "profile-1", "@perfil", 1, time.time() - 3600,
                     "Conferir render",
                     "Não há download ativo para este fluxo; confira os itens no Editor antes de reenviar.",
                     fingerprint),
                )
                db.execute(
                    "INSERT INTO flow_items(flow_id,profile,video_id) VALUES(?,?,?)",
                    ("orphan", "profile-1", "video-1"),
                )

            result = flow.prepare([{"profile": "profile-1", "ids": ["video-1"]}])

            self.assertTrue(result[0]["ok"], result)
            self.assertEqual(len(calls), 1)
            with flow.db() as db:
                self.assertEqual(db.execute("SELECT status FROM flows WHERE id='orphan'").fetchone()[0],
                                 "Cancelado")

    def test_does_not_release_duplicate_with_imported_or_rendered_items(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app = SimpleNamespace(editor=SimpleNamespace(db=lambda: None))
            studio = SimpleNamespace(root=root)
            flow = OnlypultFlow(app, studio)
            with flow.db() as db:
                db.execute(
                    "INSERT INTO flows(id,profile,handle,count,created,status,error,selection_hash) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    ("review", "profile-1", "@perfil", 1, time.time() - 3600,
                     "Conferir render",
                     "Não há download ativo para este fluxo; confira os itens no Editor antes de reenviar.",
                     "hash"),
                )
                db.execute(
                    "INSERT INTO flow_items(flow_id,profile,video_id,source_ids,rendered) VALUES(?,?,?,?,?)",
                    ("review", "profile-1", "video-1", '["editor-source-1"]', 1),
                )

            self.assertFalse(flow._release_unstarted_flow("review"))
            with flow.db() as db:
                self.assertEqual(db.execute("SELECT status FROM flows WHERE id='review'").fetchone()[0],
                                 "Conferir render")

    def test_explore_schedule_options_are_copied_into_the_render_pipeline(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            profile={"id":"profile-1","handle":"@perfil","folder":str(root),"platform":"instagram"}
            video=Video(id="video-1",url="https://k.kwai.com/p/video-1",title="Teste")
            mlabs=Mlabs(root)
            mlabs.profile_provider=lambda:[profile]
            editor=SimpleNamespace(profile=lambda profile_id:profile if profile_id==profile["id"] else None)
            baskets=SimpleNamespace(records=lambda profile_id:[video])
            app=SimpleNamespace(editor=editor,baskets=baskets,mlabs=mlabs)
            calls=[]
            studio=SimpleNamespace(root=root,settings={"pasta":str(root)},tasks_paused=False,
                                   enqueue_batch=lambda *args,**kwargs:calls.append((args,kwargs)))
            flow=OnlypultFlow(app,studio)
            flow._profile_has_active_flow=lambda profile_id,handle:False

            result=flow.prepare([{"profile":"profile-1","ids":["video-1"]}],
                                delivery_mode="schedule",schedule_variant="five_slots",
                                instagram_daily_limit=25,
                                instagram_times=["09:00","11:00","14:00","17:00","20:00"])

            self.assertTrue(result[0]["ok"],result)
            pipeline=calls[0][1]["auto_schedule"]
            self.assertEqual(pipeline["schedule_variant"],"five_slots")
            self.assertEqual(pipeline["instagram_daily_limit"],25)
            self.assertEqual(pipeline["instagram_times"],["09:00","11:00","14:00","17:00","20:00"])

    def test_selected_viral_mode_is_passed_to_download_render_pipeline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = {"id": "profile-1", "handle": "@perfil", "folder": str(root)}
            video = Video(id="video-1", url="https://k.kwai.com/p/video-1", title="Teste")
            calls = []
            editor = SimpleNamespace(profile=lambda profile_id: profile)
            baskets = SimpleNamespace(records=lambda profile_id: [video])
            app = SimpleNamespace(editor=editor, baskets=baskets)
            studio = SimpleNamespace(root=root, settings={"pasta": str(root)}, tasks_paused=False)
            studio.enqueue_batch = lambda *args, **kwargs: calls.append((args, kwargs))

            flow = OnlypultFlow(app, studio)
            flow._profile_has_active_flow = lambda profile_id, handle: False

            result = flow.prepare([{
                "profile": "profile-1",
                "ids": ["video-1"],
                "viral_mode": "multiply",
            }])

            self.assertTrue(result[0]["ok"])
            self.assertEqual(calls[0][1]["viral_mode"], "multiply")
            self.assertTrue(calls[0][1]["viral_test"])
            self.assertEqual(calls[0][1]["origin"], "viral_multiply")

    def test_invalid_viral_mode_is_rejected_before_queueing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            editor = SimpleNamespace(profile=lambda profile_id: {"id": profile_id, "handle": "@perfil"})
            app = SimpleNamespace(editor=editor)
            calls = []
            studio = SimpleNamespace(
                root=root,
                tasks_paused=False,
                enqueue_batch=lambda *args, **kwargs: calls.append(kwargs),
            )
            flow = OnlypultFlow(app, studio)

            result = flow.prepare([{
                "profile": "profile-1",
                "ids": ["video-1"],
                "viral_mode": "unexpected",
            }])

            self.assertFalse(result[0]["ok"])
            self.assertIn("Teste viral", result[0]["error"])
            self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
