import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

from wallace_editor import Editor, probe
from wallace_scene_cutter import SceneCutter


class SceneCutterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffmpeg = shutil.which('ffmpeg')
        cls.ffprobe = shutil.which('ffprobe')
        try:
            import cv2  # noqa: F401
        except Exception:
            cv2 = None
        if not cls.ffmpeg or not cls.ffprobe or cv2 is None:
            raise unittest.SkipTest('FFmpeg, ffprobe e OpenCV são necessários para os testes locais do Cortador.')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wallace-scene-test-')
        self.root = Path(self.temp.name)
        self.editor = Editor(self.root)
        self.studio = SimpleNamespace(lock=threading.RLock(), editor_transfer=None)
        self.scene = SceneCutter(None, self.editor, self.studio)
        self.movie = self.root / 'filme_teste.mp4'
        command = [self.ffmpeg, '-hide_banner', '-loglevel', 'error', '-y',
                   '-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=12:duration=6',
                   '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6',
                   '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(self.movie)]
        subprocess.run(command, check=True, capture_output=True, timeout=30)

    def tearDown(self):
        self.temp.cleanup()

    def wait_for_job(self, project_id, timeout=30):
        thread = self.scene.threads[project_id]
        thread.join(timeout)
        self.assertFalse(thread.is_alive(), 'O trabalho local não terminou no tempo esperado.')
        return self.scene._get(project_id)

    def test_full_local_flow_persists_reviews_exports_audio_and_editor_sources(self):
        import cv2

        capture = cv2.VideoCapture(str(self.movie))
        ok, frame = capture.read()
        capture.release()
        self.assertTrue(ok)
        reference = self.root / 'personagem.png'
        self.assertTrue(cv2.imwrite(str(reference), frame))

        project = self.scene.create(self.movie)
        project_id = project['id']
        project = self.scene.add_reference(project_id, reference)
        ref = project['references'][0]
        project = self.scene.set_reference_crop(project_id, ref['id'], {'x': .05, 'y': .05, 'width': .9, 'height': .9})
        self.assertAlmostEqual(project['references'][0]['crop']['width'], .9)

        self.scene.start_analysis(project_id, 'Detalhado', 'Amplo')
        self.scene.cancel(project_id)
        paused = self.wait_for_job(project_id)
        self.assertIn(paused['analysis_status'], ('Pausado', 'Concluído'))
        if paused['analysis_status'] == 'Pausado':
            self.scene.start_analysis(project_id, 'Detalhado', 'Amplo', resume=True)
            analyzed = self.wait_for_job(project_id)
        else:
            analyzed = paused
        self.assertEqual(analyzed['analysis_status'], 'Concluído', analyzed['message'])
        self.assertGreater(analyzed['sampled'], 0)
        self.assertTrue(analyzed['candidates'])
        self.assertTrue(all(0 <= item['score'] <= 1 for item in analyzed['candidates']))

        candidate = analyzed['candidates'][0]
        self.scene.update_candidate(project_id, candidate['id'], {'status': 'confirmed'})
        refined = self.wait_for_job(project_id)
        self.assertEqual(refined['refinement_status'], 'Concluído', refined.get('refinement_message'))

        manual = self.scene.add_manual(project_id, 0, 5.8)
        with self.editor.db() as db:
            row = db.execute('SELECT data FROM scene_projects WHERE id=?', (project_id,)).fetchone()
        saved = json.loads(row[0])
        saved['scene_cuts'] = [1.8, 3.9]
        self.scene._store(saved)
        split = self.scene.split_candidates(project_id, [manual['candidates'][-1]['id']], 5, False)
        self.assertGreaterEqual(split['created'], 2)
        children = [item for item in split['project']['candidates'] if item['id'] in split['ids']]
        self.assertEqual(len(children), split['created'])
        self.assertTrue(all(item['end'] - item['start'] <= 5.001 for item in children))

        output = self.root / 'Cortes' / 'filme_teste'
        exported = self.scene.start_export(project_id, split['ids'], output)
        self.assertEqual(exported['export']['status'], 'Na fila')
        completed = self.wait_for_job(project_id)
        self.assertEqual(completed['export']['status'], 'Concluído', completed['export']['message'])
        files = [Path(item['path']) for item in completed['export']['items']]
        self.assertTrue(all(path.is_file() and path.stat().st_size > 1024 for path in files))
        media = subprocess.run([self.ffprobe, '-v', 'error', '-show_entries', 'stream=codec_type',
                                '-of', 'csv=p=0', str(files[0])], check=True, capture_output=True,
                               text=True, timeout=15).stdout.splitlines()
        self.assertIn('video', media)
        self.assertIn('audio', media)

        self.scene.start_editor_transfer(project_id, split['ids'])
        transferred = self.wait_for_job(project_id)
        self.assertEqual(transferred['transfer_status'], 'Enviado ao Editor', transferred.get('transfer_message'))
        self.assertTrue(transferred['transfer']['ids'])
        clips = [self.editor.sources[item] for item in transferred['transfer']['ids']]
        self.assertTrue(all(item.get('origin_label') == 'Cortador Inteligente' for item in clips))
        self.assertEqual(len(clips), len(split['ids']))

        reopened = SceneCutter(None, Editor(self.root), SimpleNamespace(lock=threading.RLock()))
        persisted = reopened._get(project_id)
        self.assertEqual(persisted['analysis_status'], 'Concluído')
        self.assertEqual(persisted['export']['status'], 'Concluído')
        self.assertEqual(persisted['transfer_status'], 'Enviado ao Editor')
        self.assertEqual(len(persisted['candidates']), len(transferred['candidates']))

    def test_invalid_crop_and_nonexistent_files_are_rejected_cleanly(self):
        project = self.scene.create(self.movie)
        with self.assertRaises(ValueError):
            self.scene.add_reference(project['id'], self.root / 'ausente.png')
        import cv2
        capture = cv2.VideoCapture(str(self.movie))
        ok, frame = capture.read()
        capture.release()
        reference = self.root / 'reference.png'
        self.assertTrue(ok and cv2.imwrite(str(reference), frame))
        project = self.scene.add_reference(project['id'], reference)
        with self.assertRaises(ValueError):
            self.scene.set_reference_crop(project['id'], project['references'][0]['id'],
                                          {'x': float('nan'), 'y': 0, 'width': 1, 'height': 1})


if __name__ == '__main__':
    unittest.main()
