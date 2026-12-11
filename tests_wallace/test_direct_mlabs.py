import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from wallace_core import Video
from wallace_web import Studio


class DirectMlabsBatchTests(unittest.TestCase):
    def test_direct_batch_skips_editor_and_ffmpeg(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            studio = Studio(root)
            source = root / "original.mp4"
            source.write_bytes(b"fake-mp4-for-isolated-test")
            events = []

            def fake_download(video, folder, library, cancel, progress, resolver=None):
                events.append("download")
                return str(source), "Concluído"

            class FakeMlabs:
                def update_auto_pipeline(self, pipeline_id, status, message, **kwargs):
                    events.append(("status", status))

                def schedule_auto_pipeline(self, pipeline, render_job):
                    events.append(("schedule", render_job["status"], len(render_job["results"])))
                    return ["isolated-batch"]

            studio.app = SimpleNamespace(mlabs=FakeMlabs())
            editor = SimpleNamespace(
                add=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Editor não deve ser chamado")),
                start_export=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("render não deve iniciar")),
            )
            pipeline = {"id": "pipeline-1", "profile": "profile-1", "delivery_mode": "schedule"}
            done = []

            with patch("wallace_web.download", fake_download):
                studio.batch(
                    ["video-1"], str(root), "@perfil", editor=editor,
                    videos=[Video(id="video-1", url="https://k.kwai.com/p/video-1", title="Teste")],
                    auto_schedule=pipeline, after=done.append, direct_mlabs=True,
                )
                deadline = time.time() + 5
                while studio.busy and time.time() < deadline:
                    time.sleep(0.02)

            self.assertFalse(studio.busy)
            self.assertEqual(done, [["video-1"]])
            self.assertIn("download", events)
            self.assertIn(("schedule", "Concluído", 1), events)
            self.assertNotIn("render", events)
            self.assertEqual(studio.jobs["video-1"]["render_status"], "skipped")
            self.assertEqual(studio.jobs["video-1"]["render_reason"], "direct_mlabs")


if __name__ == "__main__":
    unittest.main()
