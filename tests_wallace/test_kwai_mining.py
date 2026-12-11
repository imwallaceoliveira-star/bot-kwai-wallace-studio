import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from flask import Flask

from wallace_baskets import Baskets
from wallace_core import Video
from wallace_explore_store import ExploreStore
from wallace_kwai_mining import KwaiMining, _source_id, register_kwai_mining


class EditorStub:
    def __init__(self):
        self.profiles = [{"id": "profile-1", "name": "Novelas", "handle": "@novelas", "platform": "instagram",
                          "bio": "Cenas de novelas", "headlines": ["Duas Caras"]}]

    def profile_catalog(self):
        return self.profiles

    def profile(self, profile_id):
        return next((profile for profile in self.profiles if profile["id"] == profile_id), None)


class StudioStub:
    def __init__(self, root):
        self.root = Path(root)
        self.explore_store = ExploreStore(root)


class FakeClient:
    page_calls = 0

    def __init__(self, cancel=None):
        self.cancel = cancel
        self.session = type("Session", (), {"close": lambda _self: None})()

    def page(self, url):
        type(self).page_calls += 1
        if "bad" in url:
            raise ValueError("Fonte temporariamente indisponível.")
        page = ('<script>window.__NUXT__={"data":[{"photo_id_str":"video-123",'
                '"caption":"Cena de Duas Caras","kwai_id":"noveleiros337",'
                '"view_count":789,"main_mv_urls":[{"url":"https://cdn.example.com/video.mp4"}]}]};</script>')
        return ("https://www.kwai.com/@noveleiros337/video/video-123?album_id=album-abc&shareBiz=photo_album", page)

    def discover(self, query, mode, limit=50):
        return [Video("profile-video", "https://www.kwai.com/@" + query + "/video/profile-video", "Perfil público", query)]

    def check(self):
        if self.cancel and self.cancel.is_set():
            from wallace_core import Cancelled
            raise Cancelled("Cancelado.")


class KwaiMiningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.studio = StudioStub(self.temp.name)
        self.editor = EditorStub()
        self.baskets = Baskets(self.temp.name)
        self.service = KwaiMining(self.studio, self.baskets, self.editor)

    def tearDown(self):
        self.temp.cleanup()

    def wait_run(self, run_id):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with self.service.db() as db:
                row = db.execute("SELECT status FROM kwai_mining_runs WHERE id=?", (run_id,)).fetchone()
            if row and row[0] in ("Concluído", "Concluído com falhas", "Cancelado", "Falhou", "Pausado"):
                return row[0]
            time.sleep(.01)
        self.fail("O lote de mineração não terminou no prazo de teste.")

    def test_batch_resolves_album_link_deduplicates_and_persists_provenance(self):
        with patch("wallace_kwai_mining.KwaiClient", FakeClient):
            run_id = self.service.start_sources([
                "https://k.kwai.com/p/drCfUCZf", "https://k.kwai.com/p/drCfUCZf", ""
            ], concurrency=1)
            self.assertEqual(self.wait_run(run_id), "Concluído")
        state = self.service.state()
        run = next(item for item in state["runs"] if item["id"] == run_id)
        self.assertEqual(run["total"], 1)
        self.assertIn("1 duplicada", run["error"])
        self.assertEqual(state["videos"][0]["id"], "video-123")
        self.assertEqual(state["videos"][0]["mining_album_id"], "album-abc")
        album = state["albums"][0]
        self.assertEqual(album["id"], "album-abc")
        self.assertIsNone(album["total_video_count"])
        self.assertEqual(album["observed_video_count"], 1)
        self.assertFalse(album["evidence"]["total_count_confirmed"])

        added = self.service.add_to_basket("profile-1", ["video-123"])
        self.assertEqual(added["added"], 1)
        basket_video = self.baskets.records("profile-1")[0]
        self.assertEqual(basket_video.mining_album_id, "album-abc")
        self.assertEqual(basket_video.mining_source_input, "https://k.kwai.com/p/drCfUCZf")
        basket_state = self.baskets.state([{"id": "profile-1", "handle": "@novelas"}])
        self.assertEqual(basket_state[0]["videos"][0]["mining_album_id"], "album-abc")

        restarted = KwaiMining(self.studio, Baskets(self.temp.name), self.editor)
        after_restart = restarted.state()
        self.assertEqual(after_restart["videos"][0]["id"], "video-123")
        self.assertEqual(after_restart["albums"][0]["id"], "album-abc")

    def test_one_failed_source_does_not_stop_other_source(self):
        with patch("wallace_kwai_mining.KwaiClient", FakeClient):
            run_id = self.service.start_sources([
                "https://k.kwai.com/p/bad", "https://k.kwai.com/p/good"
            ], concurrency=1)
            self.assertEqual(self.wait_run(run_id), "Concluído com falhas")
        state = self.service.state()
        run = next(item for item in state["runs"] if item["id"] == run_id)
        self.assertEqual([item["status"] for item in run["items"]], ["Falhou", "Concluído"])
        self.assertEqual(len(state["videos"]), 1)

    def test_profile_link_is_classified_as_profile(self):
        class ProfileClient(FakeClient):
            def page(self, _url):
                return "https://www.kwai.com/@publicprofile", "<html>perfil público</html>"

        with patch("wallace_kwai_mining.KwaiClient", ProfileClient):
            run_id = self.service.start_sources(["https://k.kwai.com/p/profile"], concurrency=1)
            self.assertEqual(self.wait_run(run_id), "Concluído")
        run = next(item for item in self.service.state()["runs"] if item["id"] == run_id)
        self.assertEqual(run["items"][0]["kind"], "profile")
        self.assertEqual(run["items"][0]["video_ids"], ["profile-video"])

    def test_pause_resume_and_cancel_control_individual_batches(self):
        class GatedClient(FakeClient):
            entered = threading.Event()
            release = threading.Event()

            def page(self, url):
                type(self).entered.set()
                type(self).release.wait(3)
                return super().page(url)

        GatedClient.entered.clear()
        GatedClient.release.clear()
        with patch("wallace_kwai_mining.KwaiClient", GatedClient):
            run_id = self.service.start_sources(["https://k.kwai.com/p/pause"], concurrency=1)
            self.assertTrue(GatedClient.entered.wait(2))
            self.service.control(run_id, "pause")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                run = next(item for item in self.service.state()["runs"] if item["id"] == run_id)
                if run["status"] == "Pausado":
                    break
                time.sleep(.01)
            self.assertEqual(run["status"], "Pausado")
            GatedClient.release.set()
            time.sleep(.05)
            self.service.control(run_id, "resume")
            self.assertEqual(self.wait_run(run_id), "Concluído")

        class CancellableClient(FakeClient):
            entered = threading.Event()

            def page(self, _url):
                type(self).entered.set()
                while not self.cancel.is_set():
                    time.sleep(.005)
                self.check()

        CancellableClient.entered.clear()
        with patch("wallace_kwai_mining.KwaiClient", CancellableClient):
            cancelled_id = self.service.start_sources(["https://k.kwai.com/p/cancel"], concurrency=1)
            self.assertTrue(CancellableClient.entered.wait(2))
            self.service.control(cancelled_id, "cancel")
            self.assertEqual(self.wait_run(cancelled_id), "Cancelado")

    def test_radar_uses_literal_evidence_and_headlines_are_suggestions_only(self):
        video = Video("one", "https://www.kwai.com/@x/video/one", "Duas Caras: cena", "x", views=20)
        self.service._save_video(video, "source-1", "@x")
        result = self.service.analyze_topic("Duas Caras")
        self.assertEqual(result["status"], "Nicho parcialmente atendido")
        self.assertEqual(result["evidence"]["matched_video_count"], 1)
        suggestions = self.service.headlines(["one"], "procura-se")
        self.assertTrue(suggestions[0]["text"].startswith("PROCURA-SE:"))
        self.assertIn("Duas Caras", suggestions[0]["source_title"])
        self.assertEqual(self.editor.profiles[0]["headlines"], ["Duas Caras"])

    def test_user_observed_playlist_counts_are_not_reported_as_discovered(self):
        source = next(item for item in self.service.state()["sources"] if item["input"] == "@noveleiros337")
        self.assertEqual(source["observed_playlist_count"], 152)
        self.assertIsNone(source["playlist_count"])
        self.assertEqual(source["access_status"], "Pendente de validação")

    def test_http_routes_run_a_batch_and_return_persisted_state(self):
        app = Flask(__name__)
        app.editor = self.editor
        app.baskets = self.baskets
        service = register_kwai_mining(app, self.studio)
        client = app.test_client()
        with patch("wallace_kwai_mining.KwaiClient", FakeClient):
            response = client.post("/api/kwai-mining/batch", json={
                "inputs": ["https://k.kwai.com/p/example"], "concurrency": 1
            })
            self.assertEqual(response.status_code, 200)
            run_id = response.json["run_id"]
            self.assertEqual(self.wait_run(run_id), "Concluído")
        state_response = client.get("/api/kwai-mining/state")
        self.assertEqual(state_response.status_code, 200)
        payload = state_response.get_json()
        self.assertEqual(payload["videos"][0]["id"], "video-123")
        self.assertEqual(payload["albums"][0]["id"], "album-abc")
        self.assertEqual(service.state()["videos"][0]["id"], "video-123")

    def test_interrupted_run_can_be_resumed_after_service_recreation(self):
        run_id = uuid.uuid4().hex
        now = time.time()
        source = "https://k.kwai.com/p/recover"
        source_id = _source_id(source)
        with self.service.db() as db:
            db.execute("INSERT INTO kwai_mining_sources(id,input,name,kind,canonical_url) VALUES(?,?,?,?,?)",
                       (source_id, source, source, "unknown", source))
            db.execute("INSERT INTO kwai_mining_runs(id,kind,concurrency,status,created,updated) VALUES(?,?,?,?,?,?)",
                       (run_id, "sources", 1, "Processando", now, now))
            db.execute("INSERT INTO kwai_mining_items(run_id,position,input,source_id,status,kind,updated) VALUES(?,?,?,?,?,?,?)",
                       (run_id, 0, source, source_id, "Processando", "source", now))
        resumed = KwaiMining(self.studio, self.baskets, self.editor)
        recovered = next(item for item in resumed.state()["runs"] if item["id"] == run_id)
        self.assertEqual(recovered["status"], "Interrompido · retomar")
        self.assertEqual(recovered["items"][0]["status"], "Interrompido · retomar")
        with patch("wallace_kwai_mining.KwaiClient", FakeClient):
            resumed.control(run_id, "resume")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                current = next(item for item in resumed.state()["runs"] if item["id"] == run_id)
                if current["status"] == "Concluído":
                    break
                time.sleep(.01)
            self.assertEqual(current["status"], "Concluído")

    def test_cache_expires_by_policy_and_manual_refresh_bypasses_it(self):
        FakeClient.page_calls = 0
        source = "https://k.kwai.com/p/cache-check"
        with patch("wallace_kwai_mining.KwaiClient", FakeClient):
            first = self.service.start_sources([source], concurrency=1)
            self.assertEqual(self.wait_run(first), "Concluído")
            second = self.service.start_sources([source], concurrency=1)
            self.assertEqual(self.wait_run(second), "Concluído")
            self.assertEqual(FakeClient.page_calls, 1)
            with self.service.db() as db:
                db.execute("UPDATE kwai_mining_cache SET expires=0")
            expired = self.service.start_sources([source], concurrency=1)
            self.assertEqual(self.wait_run(expired), "Concluído")
            self.assertEqual(FakeClient.page_calls, 2)
            source_id = _source_id(source)
            refreshed = self.service.source_action(source_id, "refresh")
            self.assertEqual(self.wait_run(refreshed), "Concluído")
            self.assertEqual(FakeClient.page_calls, 3)


if __name__ == "__main__":
    unittest.main()
