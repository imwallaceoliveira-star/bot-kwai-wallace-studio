"""Offline tests for the opt-in Facebook Reels collector."""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from flask import Flask

from wallace_facebook_collector import facebook_reel_url, prepare_import, register_facebook_collector


class FacebookCollectorTests(unittest.TestCase):
    def test_supported_reel_links(self):
        for url in (
            "https://www.facebook.com/reel/12345678901/?mibextid=abc",
            "https://www.facebook.com/page/videos/12345678901/",
            "https://m.facebook.com/watch/?v=12345678901",
        ):
            self.assertEqual(facebook_reel_url(url),
                             ("https://www.facebook.com/reel/12345678901", "12345678901"))

    def test_reject_untrusted_or_not_reels(self):
        for url in (
            "http://www.facebook.com/reel/123456789",
            "https://facebook.com.evil.invalid/reel/123456789",
            "https://www.facebook.com/ladroespillados/reels/",
            "https://example.com/reel/123456789",
            "https://www.facebook.com/reel/not-a-number",
            "file:///C:/private/reel/123456789",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                facebook_reel_url(url)

    def test_import_deduplicates_and_does_not_trust_external_cover(self):
        page, videos, rejected = prepare_import({
            "pageName": "Ladroes pillados",
            "reels": [
                {"url": "https://www.facebook.com/reel/12345678901", "views": 16000,
                 "coverUrl": "http://localhost:8765/api/private", "title": "Reel 1"},
                {"url": "https://www.facebook.com/reel/12345678901?share=true"},
                {"url": "https://evil.invalid/reel/333333333", "title": "invalid"},
            ],
        })
        self.assertEqual(page, "Ladroes pillados")
        self.assertEqual(len(videos), 1)
        self.assertEqual(rejected, 1)
        self.assertEqual(videos[0].id, "facebook_12345678901")
        self.assertEqual(videos[0].views, 16000)
        self.assertEqual(videos[0].covers, [])
        self.assertTrue(videos[0].needs_resolve)

    def test_limits(self):
        for count in (0, 101):
            with self.subTest(count=count), self.assertRaises(ValueError):
                prepare_import({"reels": [{"url": "https://www.facebook.com/reel/12345678901"}] * count})

    def test_route_only_imports_never_downloads(self):
        studio = SimpleNamespace(
            lock=threading.RLock(), shutting_down=False, records={}, current=[],
            context=None, cursor=None, more=False, pages=0, covers={},
            source="", status="", state_revision=0, library=Mock(),
        )
        app = Flask(__name__)
        register_facebook_collector(app, studio)
        result = app.test_client().post("/api/facebook-collector/import",
            json={"pageName":"pagina teste", "reels":[{"url":"https://facebook.com/reel/12345678901"}]})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["imported"], 1)
        self.assertEqual(studio.context["network"], "Facebook")
        self.assertEqual(studio.current, ["facebook_12345678901"])
        self.assertEqual(studio.state_revision, 1)
        studio.library.save.assert_called_once()

    def test_offline_download_adapter_produces_valid_mp4(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from wallace_facebook_download import download_facebook_reel

        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def download(self, urls):
                self.opts["progress_hooks"][0]({"downloaded_bytes": 1024, "total_bytes": 1024})
                Path(self.opts["outtmpl"].replace("%(ext)s", "mp4")).write_bytes(
                    b"\x00\x00\x00\x18ftypisom" + b"\x00" * 1012)

        library = Mock()
        library.completed.return_value = None
        reel = SimpleNamespace(id="facebook_12345678901", url="https://facebook.com/reel/12345678901")
        with tempfile.TemporaryDirectory() as tmp, patch("wallace_facebook_download.YoutubeDL", FakeYDL):
            output, state = download_facebook_reel(reel, tmp, library, threading.Event())
            self.assertEqual(state, "Concluído")
            self.assertEqual(Path(output).stat().st_size, 1024)
            library.mark.assert_called_once()


if __name__ == "__main__":
    unittest.main()
