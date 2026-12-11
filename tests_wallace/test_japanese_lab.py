import io
import json
import tempfile
import threading
import unittest
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask, jsonify
from PIL import Image

from wallace_core import Video
from wallace_japanese import JapaneseStore, MAX_ITEMS, build_schedule, prepare_video, register_japanese


def future_local(minutes=90):
    return (datetime.now() + timedelta(minutes=minutes)).replace(second=0, microsecond=0).strftime('%Y-%m-%dT%H:%M')


class FakeLibrary:
    def completed(self, _source_id):
        return None


class FakeStudio:
    def __init__(self, root, records=None):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.records = {item.id: item for item in (records or [])}
        self.context = {'network': 'Kwai'}
        self.library = FakeLibrary()
        self.jobs = {}
        self.busy = False
        self.search_busy = False
        self.tasks_paused = False
        self.pending_batches = []
        self.accepted_batches = []

    def _explore_session(self, _session_id):
        return None

    def enqueue_batch(self, ids, _base, _name, **kwargs):
        self.accepted_batches.append((list(ids), kwargs))
        # The shared queue accepts the work but leaves it waiting behind other jobs.
        return False


class FakeEditor:
    def profile(self, profile_id):
        if profile_id != 'p1':
            return None
        return {'id': 'p1', 'handle': '@japanese_test', 'platform': 'instagram', 'archived': False}


class FakeMlabs:
    def __init__(self):
        self.lock = threading.RLock()
        self.enqueue_calls = 0
        self.last_enqueue = None
        self.saved_cover = ''

    def binding(self, _profile_id):
        return 'account-1'

    @contextmanager
    def db(self):
        yield self

    def execute(self, _sql, _params=()):
        return None

    def access_block_reason(self, _db, _account):
        return None

    def _reserved_by_day(self, _db, _account):
        return {}

    def ensure_calendar_fresh(self, *_args, **_kwargs):
        return None

    def dispatch_waiting(self):
        return None

    def cover_for_account(self, _account, _db):
        return self.saved_cover

    def enqueue(self, *_args, **_kwargs):
        self.enqueue_calls += 1
        self.last_enqueue = _kwargs
        return 'mock-batch'


class JapaneseLabTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_uniform_schedule_has_48_minute_intervals_and_23h12_last_offset(self):
        start = future_local(120)
        times = build_schedule(start, 30, 24, now=datetime.now())
        self.assertEqual(len(times), 30)
        first = datetime.strptime(times[0], '%Y-%m-%dT%H:%M')
        last = datetime.strptime(times[-1], '%Y-%m-%dT%H:%M')
        self.assertEqual((last - first).total_seconds(), 23 * 3600 + 12 * 60)
        self.assertEqual((datetime.strptime(times[1], '%Y-%m-%dT%H:%M') - first).total_seconds(), 48 * 60)

    def test_store_preserves_japanese_caption_snapshot_and_deduplicates(self):
        store = JapaneseStore(self.root)
        experiment_id = store.get_or_create()
        caption = '静かな海🌙\nおやすみ #新しいアカウント'
        store.save_settings({'experiment_id': experiment_id, 'name': 'Teste Japonês', 'profile_id': '',
                             'quantity': 30, 'window_hours': 24, 'start_at': future_local(), 'caption': caption}, lambda _id: True)
        cover = store.covers_dir / 'cover.jpg'
        cover.parent.mkdir(parents=True, exist_ok=True)
        cover.write_bytes(b'cover')
        with store.db() as db:
            db.execute('UPDATE japanese_experiments SET cover_path=? WHERE id=?', (str(cover), experiment_id))
        video = Video(id='kwai-1', url='https://example.test/video', title='Reel 1', author='canal', duration=42)
        added, duplicates = store.add_videos(experiment_id, [video], {'network': 'Kwai'}, store.preferences())
        again, repeated = store.add_videos(experiment_id, [video], {'network': 'Kwai'}, store.preferences())
        self.assertEqual(len(added), 1)
        self.assertEqual(again, [])
        self.assertEqual(repeated, ['kwai-1'])
        experiment, items = store.experiment(experiment_id)
        self.assertEqual(experiment['caption'], caption)
        self.assertEqual(items[0]['caption'], caption)
        self.assertEqual(items[0]['cover_url'], f"/api/japanese/cover/{cover.name}")
        store.save_settings({'experiment_id': experiment_id, 'name': 'Teste Japonês', 'profile_id': '',
                             'quantity': 30, 'window_hours': 24, 'start_at': future_local(), 'caption': '変更🌸'}, lambda _id: True)
        _, items = store.experiment(experiment_id)
        self.assertEqual(items[0]['caption'], caption)  # saved items keep their applied text until explicitly replaced

    def test_experiment_and_preferences_survive_store_recreation(self):
        store = JapaneseStore(self.root)
        experiment_id = store.get_or_create()
        caption = '日本語の説明🌸\n#新しいアカウント'
        store.save_settings({'experiment_id': experiment_id, 'name': 'Teste persistente', 'profile_id': '',
                             'quantity': 3, 'window_hours': 8, 'start_at': future_local(), 'caption': caption}, lambda _id: True)
        with store.db() as db:
            db.execute('UPDATE japanese_preferences SET value=? WHERE key=?', (json.dumps(False), 'auto_process'))
        restarted = JapaneseStore(self.root)
        experiment, items = restarted.experiment(experiment_id)
        self.assertEqual(experiment['caption'], caption)
        self.assertEqual(experiment['name'], 'Teste persistente')
        self.assertEqual(experiment['quantity'], 3)
        self.assertFalse(restarted.preferences()['auto_process'])
        self.assertEqual(items, [])

    def test_shared_download_queue_acceptance_is_reported_even_if_waiting(self):
        records = [Video(id=f'kwai-{n}', url=f'https://example.test/{n}', title=f'Vídeo {n}', author='canal') for n in range(2)]
        studio = FakeStudio(self.root, records)
        app = self.make_app(studio)
        response = app.test_client().post('/api/japanese/import', json={
            'session_id': 'explore-1', 'ids': [item.id for item in records], 'rights_confirmed': True,
        })
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertTrue(payload['queued'])
        self.assertEqual(payload['added'], 2)
        self.assertIn('fila do Studio', payload['message'])
        self.assertEqual(len(studio.accepted_batches), 1)
        _, items = app.japanese.experiment(payload['experiment_id'])
        self.assertEqual([item['status'] for item in items], ['Processando', 'Processando'])

    def test_explore_can_transfer_and_queue_thirty_videos_without_replacing_sources(self):
        records = [Video(id=f'kwai-{n}', url=f'https://example.test/{n}', title=f'Vídeo {n}', author='canal')
                   for n in range(MAX_ITEMS)]
        studio = FakeStudio(self.root, records)
        app = self.make_app(studio)
        response = app.test_client().post('/api/japanese/import', json={
            'session_id': 'explore-30', 'ids': [item.id for item in records], 'rights_confirmed': True,
        })
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertEqual(payload['added'], MAX_ITEMS)
        self.assertTrue(payload['queued'])
        self.assertEqual(len(studio.accepted_batches[0][0]), MAX_ITEMS)
        _, items = app.japanese.experiment(payload['experiment_id'])
        self.assertEqual({item['source_url'] for item in items}, {record.url for record in records})
        self.assertTrue(all(not item['path'] for item in items))

    def test_state_exposes_existing_studio_download_progress(self):
        record = Video(id='kwai-progress', url='https://example.test/progress', title='Em download', author='canal')
        studio = FakeStudio(self.root, [record])
        app = self.make_app(studio)
        app.editor = SimpleNamespace(profile_catalog=lambda: [])
        experiment_id = app.japanese.get_or_create()
        ids, _ = app.japanese.add_videos(experiment_id, [record], {'network': 'Kwai'}, app.japanese.preferences())
        with app.japanese.db() as db:
            db.execute("UPDATE japanese_items SET status='Processando' WHERE id=?", (ids[0],))
        studio.jobs[record.id] = {'state': 'Baixando', 'done': 5 * 1024 * 1024, 'total': 10 * 1024 * 1024, 'info': 'Baixando'}
        response = app.test_client().get('/api/japanese/state')
        self.assertEqual(response.status_code, 200)
        progress = response.get_json()['items'][0]['download_progress']
        self.assertEqual(progress, {'state': 'Baixando', 'done': 5 * 1024 * 1024,
                                    'total': 10 * 1024 * 1024, 'info': 'Baixando'})

    def test_cover_can_be_copied_from_existing_mlabs_profile_setting(self):
        app = self.make_app(FakeStudio(self.root))
        app.editor = FakeEditor()
        app.mlabs = FakeMlabs()
        source = self.root / 'mlabs' / 'existing-cover.jpg'
        source.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (640, 960), (30, 80, 140)).save(source, format='JPEG')
        app.mlabs.saved_cover = str(source)
        store = app.japanese
        experiment_id = store.get_or_create()
        self.save_settings(app.test_client(), experiment_id, caption='日本語', quantity=1)
        # Save a destination profile without touching an external publisher.
        store.save_settings({'experiment_id': experiment_id, 'name': 'Teste Japonês', 'profile_id': 'p1',
                             'quantity': 1, 'window_hours': 24, 'start_at': future_local(), 'caption': '日本語'}, lambda _id: True)
        response = app.test_client().post('/api/japanese/cover/use-mlabs', json={'experiment_id': experiment_id, 'profile_id': 'p1'})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        experiment, items = store.experiment(experiment_id)
        self.assertTrue(Path(experiment['cover_path']).is_file())
        self.assertNotEqual(Path(experiment['cover_path']).resolve(), source.resolve())
        self.assertEqual(items, [])

    def test_caption_cover_replacement_and_export_keep_exact_unicode(self):
        video = Video(id='kwai-1', url='https://example.test/video', title='Reel 1', author='canal', duration=42)
        app = self.make_app(FakeStudio(self.root, [video]))
        client = app.test_client()
        store = app.japanese
        experiment_id = store.get_or_create()
        caption = '静かな海🌙\nおやすみ #新しいアカウント'
        self.save_settings(client, experiment_id, caption=caption, quantity=1)
        first_cover = self.upload_cover(client, experiment_id, (240, 400), (18, 52, 86))
        imported = client.post('/api/japanese/import', json={'session_id': 'explore', 'ids': [video.id], 'rights_confirmed': True}).get_json()
        self.assertEqual(imported['added'], 1)
        _, items = store.experiment(experiment_id)
        item_id = items[0]['id']
        local_video = self.root / 'originals' / 'reel.mp4'
        local_video.parent.mkdir(parents=True, exist_ok=True)
        local_video.write_bytes(b'simulated mp4')
        with store.db() as db:
            db.execute("UPDATE japanese_items SET path=?,status='Aprovado',validation=? WHERE id=?",
                       (str(local_video), json.dumps({'path': str(local_video), 'compatible': True}), item_id))
        self.assertEqual(items[0]['caption'], caption)
        self.assertEqual(items[0]['cover_url'], f'/api/japanese/cover/{Path(first_cover).name}')
        replacement = '新しい説明✨\n#日本語'
        self.save_settings(client, experiment_id, caption=replacement, quantity=1)
        _, unchanged = store.experiment(experiment_id)
        self.assertEqual(unchanged[0]['caption'], caption)
        individual = '個別の説明🎬\nこんにちは'
        response = client.post('/api/japanese/caption', json={'id': item_id, 'caption': individual})
        self.assertEqual(response.status_code, 200)
        response = client.post('/api/japanese/apply', json={'replace_custom': False})
        self.assertEqual(response.status_code, 200)
        _, preserved = store.experiment(experiment_id)
        self.assertEqual(preserved[0]['caption'], individual)
        self.assertEqual(preserved[0]['cover_url'], f'/api/japanese/cover/{Path(first_cover).name}')
        response = client.post('/api/japanese/apply', json={'replace_custom': True})
        self.assertEqual(response.status_code, 200)
        _, replaced = store.experiment(experiment_id)
        self.assertEqual(replaced[0]['caption'], replacement)
        second_cover = self.upload_cover(client, experiment_id, (180, 320), (171, 205, 239))
        _, replaced = store.experiment(experiment_id)
        self.assertEqual(replaced[0]['cover_url'], f'/api/japanese/cover/{Path(second_cover).name}')
        response = client.post('/api/japanese/schedule/preview', json={})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        exported = client.post('/api/japanese/export', json={'confirm': True})
        self.assertEqual(exported.status_code, 200, str(exported.get_json(silent=True)))
        try:
            package = next(store.exports_dir.glob('japones_*.zip'))
            with zipfile.ZipFile(package) as archive:
                names = set(archive.namelist())
                self.assertIn('Reel_01.mp4', names)
                self.assertIn('Capa_padrao.jpg', names)
                self.assertIn('legendas/Legenda_01.txt', names)
                self.assertIn('cronograma.csv', names)
                self.assertIn('manifesto.json', names)
                self.assertEqual(archive.read('legendas/Legenda_01.txt').decode('utf-8'), replacement)
        finally:
            exported.close()

    def test_thirty_reel_mlabs_submit_uses_japanese_thirty_per_day_queue(self):
        records = [Video(id=f'kwai-{n}', url=f'https://example.test/{n}', title=f'Reel {n}', author='canal') for n in range(MAX_ITEMS)]
        studio = FakeStudio(self.root, records)
        app = self.make_app(studio)
        app.editor = FakeEditor()
        app.mlabs = FakeMlabs()
        store = app.japanese
        experiment_id = store.get_or_create()
        store.save_settings({'experiment_id': experiment_id, 'name': 'Instagram Zero — Japonês', 'profile_id': 'p1',
                             'quantity': 30, 'window_hours': 24, 'start_at': future_local(120), 'caption': '日本語の説明'}, lambda _id: True)
        added, _ = store.add_videos(experiment_id, records, {'network': 'Kwai'}, store.preferences())
        cover_path = store.covers_dir / 'cover.jpg'
        cover_path.parent.mkdir(parents=True, exist_ok=True)
        cover_path.write_bytes(b'mock cover')
        with store.db() as db:
            db.execute("UPDATE japanese_experiments SET cover_path=? WHERE id=?", (str(cover_path), experiment_id))
        for index, item_id in enumerate(added):
            path = self.root / 'prepared' / f'{index}.mp4'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'mock video')
            with store.db() as db:
                db.execute("UPDATE japanese_items SET path=?,status='Aprovado',validation=? WHERE id=?",
                           (str(path), json.dumps({'path': str(path), 'compatible': True}), item_id))
        client = app.test_client()
        applied = client.post('/api/japanese/apply', json={})
        self.assertEqual(applied.status_code, 200)
        _, applied_items = store.experiment(experiment_id)
        self.assertEqual(sum(item['cover_applied'] and item['caption_applied'] for item in applied_items), MAX_ITEMS)
        with patch('wallace_japanese.validate_video', return_value={'compatible': True}):
            preview = client.post('/api/japanese/schedule/preview', json={})
            self.assertEqual(preview.status_code, 200, preview.get_data(as_text=True))
            times = preview.get_json()['times']
            self.assertEqual(len(times), MAX_ITEMS)
            first = datetime.strptime(times[0], '%Y-%m-%dT%H:%M')
            last = datetime.strptime(times[-1], '%Y-%m-%dT%H:%M')
            self.assertEqual((last - first).total_seconds(), 23 * 3600 + 12 * 60)
            submitted = client.post('/api/japanese/schedule/submit', json={'confirm': True})
        self.assertEqual(submitted.status_code, 200, submitted.get_data(as_text=True))
        self.assertEqual(app.mlabs.enqueue_calls, 1)
        self.assertEqual(app.mlabs.last_enqueue['schedule_variant'], 'japanese')
        self.assertEqual(app.mlabs.last_enqueue['daily_limit'], MAX_ITEMS)
        self.assertTrue(app.mlabs.last_enqueue['caption_exact'])

    def test_single_reel_reuses_existing_mlabs_queue_with_exact_caption(self):
        record = Video(id='kwai-one', url='https://example.test/one', title='Único Reel', author='canal')
        app = self.make_app(FakeStudio(self.root, [record]))
        app.editor = FakeEditor()
        app.mlabs = FakeMlabs()
        store = app.japanese
        experiment_id = store.get_or_create()
        caption = '静かな海🌙\nおやすみ #新しいアカウント'
        store.save_settings({'experiment_id': experiment_id, 'name': 'Teste Japonês', 'profile_id': 'p1',
                             'quantity': 1, 'window_hours': 24, 'start_at': future_local(120), 'caption': caption}, lambda _id: True)
        cover_path = store.covers_dir / 'cover.jpg'
        cover_path.parent.mkdir(parents=True, exist_ok=True)
        cover_path.write_bytes(b'mock cover')
        with store.db() as db:
            db.execute('UPDATE japanese_experiments SET cover_path=? WHERE id=?', (str(cover_path), experiment_id))
        added, _ = store.add_videos(experiment_id, [record], {'network': 'Kwai'}, store.preferences())
        video_path = self.root / 'prepared' / 'one.mp4'
        video_path.parent.mkdir(parents=True, exist_ok=True)
        video_path.write_bytes(b'mock video')
        with store.db() as db:
            db.execute("UPDATE japanese_items SET path=?,status='Aprovado',validation=?,scheduled_at=?,cover_applied=1,caption_applied=1,cover_snapshot=?,caption_snapshot=? WHERE id=?",
                       (str(video_path), json.dumps({'path': str(video_path), 'compatible': True}), future_local(120),
                        str(cover_path), caption, added[0]))
        with patch('wallace_japanese.validate_video', return_value={'compatible': True}):
            response = app.test_client().post('/api/japanese/schedule/submit', json={'confirm': True})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.get_json()['batch_id'], 'mock-batch')
        self.assertEqual(app.mlabs.enqueue_calls, 1)
        self.assertTrue(app.mlabs.last_enqueue['caption_exact'])
        _, items = store.experiment(experiment_id)
        self.assertEqual(items[0]['status'], 'Agendando')
        self.assertEqual(items[0]['external_batch'], 'mock-batch')

    def test_prepare_video_transcodes_copy_without_modifying_original(self):
        original = self.root / 'input.mp4'
        original.write_bytes(b'original')
        store = JapaneseStore(self.root)
        def validate(path):
            path = Path(path)
            if path == original.resolve():
                return {'path': str(path), 'compatible': False, 'audio': True, 'audio_codec': 'aac'}
            return {'path': str(path), 'compatible': True, 'audio': True, 'audio_codec': 'aac'}
        def fake_run(command, **_kwargs):
            Path(command[-1]).write_bytes(b'prepared')
            return SimpleNamespace(returncode=0)
        from unittest.mock import patch
        with patch('wallace_japanese.validate_video', side_effect=validate), \
             patch('wallace_editor.executable', return_value='ffmpeg'), \
             patch('wallace_japanese.subprocess.run', side_effect=fake_run):
            prepared, info = prepare_video(original, store, store.get_or_create(), 'item-1')
        self.assertNotEqual(prepared, str(original.resolve()))
        self.assertEqual(Path(prepared).read_bytes(), b'prepared')
        self.assertEqual(original.read_bytes(), b'original')
        self.assertTrue(info['compatible'])

    def make_app(self, studio):
        app = Flask(__name__)
        app.errorhandler(ValueError)(lambda error: (jsonify(error=str(error)), 400))
        app.errorhandler(OSError)(lambda error: (jsonify(error=str(error)), 400))
        register_japanese(app, studio)
        return app

    @staticmethod
    def save_settings(client, experiment_id, caption, quantity):
        return client.post('/api/japanese/settings', json={'experiment_id': experiment_id,
            'name': 'Teste Japonês', 'profile_id': '', 'quantity': quantity, 'window_hours': 24,
            'start_at': future_local(90), 'caption': caption})

    @staticmethod
    def upload_cover(client, experiment_id, size, color):
        from unittest.mock import patch
        image = Image.new('RGB', size, color)
        content = io.BytesIO()
        image.save(content, format='PNG')
        content.seek(0)
        response = client.post('/api/japanese/cover', data={'experiment_id': experiment_id,
            'file': (content, 'cover.png')}, content_type='multipart/form-data')
        if response.status_code != 200:
            raise AssertionError(response.get_data(as_text=True))
        return response.get_json()['cover_path']


if __name__ == '__main__':
    unittest.main()
