import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from wallace_onlypult_flow import OnlypultFlow


class FakeEditor:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / "editor.sqlite3"
        self.lock = threading.RLock()
        self.active_exports = {}
        db = sqlite3.connect(self.path)
        try:
            db.execute(
                "CREATE TABLE render_queue (id TEXT PRIMARY KEY, profile TEXT, "
                "created REAL, status TEXT, results TEXT)"
            )
            db.commit()
        finally:
            db.close()

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path)
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()


class FakeStudio:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.active_download_profiles = set()
        self.pending_batches = []
        self.busy = False
        self.operation = ""


class OnlypultFlowGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.editor = FakeEditor(root)
        app = SimpleNamespace(editor=self.editor)
        self.studio = FakeStudio(root)
        self.flow = OnlypultFlow(app, self.studio)

    def tearDown(self):
        self.temp.cleanup()

    def add_flow(self, status, queue_id="", age_seconds=3600):
        with self.flow.db() as db:
            db.execute(
                "INSERT INTO flows (id,profile,handle,count,created,status,render_queue_id) "
                "VALUES (?,?,?,?,?,?,?)",
                ("flow-" + str(time.time_ns()), "profile-1", "@perfil", 1,
                 time.time() - age_seconds, status, queue_id),
            )

    def test_missing_render_queue_marks_flow_for_review_and_does_not_block(self):
        self.add_flow("Na fila de render", "queue-does-not-exist")

        self.assertFalse(self.flow._profile_has_active_flow("profile-1", "@perfil"))
        with self.flow.db() as db:
            status, error = db.execute(
                "SELECT status,error FROM flows ORDER BY created DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(status, "Conferir render")
        self.assertIn("fila de render", error)

    def test_real_editor_queue_still_blocks_profile(self):
        with self.editor.db() as db:
            db.execute(
                "INSERT INTO render_queue VALUES (?,?,?,?,?)",
                ("live-queue", "profile-1", time.time(), "Renderizando", "[]"),
            )

        self.assertTrue(self.flow._profile_has_active_flow("profile-1", "@perfil"))

    def test_real_download_queue_still_blocks_matching_profile(self):
        self.studio.active_download_profiles = {"perfil"}

        self.assertTrue(self.flow._profile_has_active_flow("profile-1", "@perfil"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
