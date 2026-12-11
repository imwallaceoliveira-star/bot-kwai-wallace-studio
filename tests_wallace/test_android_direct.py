import tempfile
import unittest
import shlex
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask
from wallace_android_direct import AndroidInstagramPublisher, register_android_direct


PROFILE_ID = 'a' * 32
DEVICE = {
    'serial': 'R58MTEST', 'status': 'device', 'model': 'SM-G781B', 'android': '13',
    'instagram_installed': True, 'instagram_version': '400.0.0', 'transport': 'USB',
}


class FakeEditor:
    def profile_catalog(self):
        return [dict(id=PROFILE_ID, platform='instagram', name='Perfil teste',
                     handle='@perfil_teste', headlines=['Headline de teste'])]


class FakeApp:
    editor = FakeEditor()


class FakeStudio:
    def __init__(self, root):
        self.root = root
        self.settings = {'pasta': str(root)}
        self.editor = FakeEditor()


class AndroidDirectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.publisher = AndroidInstagramPublisher(FakeApp(), FakeStudio(root))
        self.video = root / 'reel teste.mp4'
        self.video.write_bytes(b'video-de-teste')
        self.payload = dict(profile_id=PROFILE_ID, serial=DEVICE['serial'],
                            video_path=str(self.video), headline='Headline de teste',
                            caption='Legenda de teste', campaign_day=1)

    def test_campaign_saves_21_local_captions(self):
        captions = [f'Legenda {number}' for number in range(1, 22)]
        saved = self.publisher.save_campaign({'captions': captions})
        self.assertEqual(saved['captions'], captions)
        self.assertEqual(self.publisher._read_store()['campaign']['reels_per_day'], 10)

    def test_campaign_rejects_more_than_21_days(self):
        with self.assertRaisesRegex(ValueError, 'até 21'):
            self.publisher.save_campaign({'captions': ['texto'] * 22})

    def test_media_id_quotes_filename_filter_for_android_shell(self):
        filename = 'WS_123_reel teste.mp4'
        query_output = "Row: 0 _id=42, _display_name='WS_123_reel teste.mp4'"
        with (
            patch.object(self.publisher, '_shell', return_value=query_output) as shell,
            patch('wallace_android_direct.time.sleep'),
        ):
            self.assertEqual(self.publisher._media_id(DEVICE['serial'], filename), '42')

        where = f"_display_name='{filename}'"
        self.assertEqual(shell.call_args.args[1][-1], shlex.quote(where))

    def test_prepare_transfers_video_and_runs_automatic_instagram_flow(self):
        shell_calls = []

        def shell(_serial, args, timeout=20):
            shell_calls.append(args)
            if args[:2] == ['df', '-k']:
                return 'Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/fuse 100000 1000 99000 2% /storage/emulated'
            if args[:2] == ['am', 'start']:
                return 'Status: ok\n'
            return ''

        with (
            patch.object(self.publisher, '_devices', return_value=('ADB 1.0', [DEVICE], '')),
            patch.object(self.publisher, '_shell', side_effect=shell),
            patch.object(self.publisher, '_run', return_value='') as run,
            patch.object(self.publisher, '_media_id', return_value='42'),
            patch.object(self.publisher, '_publish_from_instagram', return_value=True) as publish,
        ):
            result = self.publisher.prepare(self.payload)

        record = result['record']
        self.assertEqual(record['status'], 'Publicado')
        self.assertEqual(record['profile_handle'], '@perfil_teste')
        self.assertEqual(self.publisher._read_store()['records'][0]['video_name'], self.video.name)
        self.assertTrue(any(call[:2] == ['am', 'start'] for call in shell_calls))
        share_call = next(call for call in shell_calls if call[:2] == ['am', 'start'])
        self.assertIn('video/mp4', share_call)
        command = run.call_args.args[0]
        self.assertEqual(command[0], 'push')
        self.assertFalse(any('input' in call or 'tap' in call for call in shell_calls))
        publish.assert_called_once_with(DEVICE['serial'], 'Legenda de teste')
        with self.assertRaisesRegex(ValueError, 'já foi preparado'):
            self.publisher.prepare(self.payload)

    def test_instagram_flow_advances_then_shares_only_with_exact_caption(self):
        next_screen = '''<hierarchy><node text="Novo reel"/><node class="android.widget.Button" text="Avançar" clickable="true" bounds="[10,20][110,60]"/></hierarchy>'''
        compose_screen = '''<hierarchy><node text="Novo reel"/><node class="android.widget.EditText" text="Legenda de teste" bounds="[0,0][200,100]"/><node class="android.widget.Button" text="Compartilhar" clickable="true" bounds="[200,300][300,350]"/></hierarchy>'''
        success_screen = '''<hierarchy><node text="Seu Reel foi compartilhado"/></hierarchy>'''
        shell_calls = []
        with (
            patch.object(self.publisher, '_ui_dump', side_effect=[next_screen, compose_screen, success_screen]),
            patch.object(self.publisher, '_shell', side_effect=lambda _serial, args, timeout=20: shell_calls.append(args) or ''),
            patch('wallace_android_direct.time.sleep'),
        ):
            published = self.publisher._publish_from_instagram(DEVICE['serial'], 'Legenda de teste')

        self.assertTrue(published)
        self.assertEqual(shell_calls, [
            ['input', 'tap', '60', '40'],
            ['input', 'tap', '250', '325'],
        ])

    def test_instagram_feed_reels_tab_is_not_mistaken_for_reel_composer(self):
        feed = '''<hierarchy><node text="Início"/><node text="Reels"/><node text="Pesquisar"/><node text="Perfil"/></hierarchy>'''
        self.assertFalse(self.publisher._is_reel_screen(feed))
        self.assertTrue(self.publisher._is_instagram_main_screen(feed))

    def test_instagram_share_is_confirmed_by_stable_return_to_main_navigation(self):
        composer = '''<hierarchy><node text="Novo reel"/><node class="android.widget.EditText" text="Legenda de teste"/><node class="android.widget.Button" text="Compartilhar" clickable="true" bounds="[200,300][300,350]"/></hierarchy>'''
        feed = '''<hierarchy><node text="Início"/><node text="Reels"/><node text="Pesquisar"/><node text="Perfil"/></hierarchy>'''
        shell_calls = []
        with (
            patch.object(self.publisher, '_ui_dump', side_effect=[composer, feed, feed]),
            patch.object(self.publisher, '_shell', side_effect=lambda _serial, args, timeout=20: shell_calls.append(args) or ''),
            patch('wallace_android_direct.time.sleep'),
        ):
            published = self.publisher._publish_from_instagram(DEVICE['serial'], 'Legenda de teste')

        self.assertTrue(published)
        self.assertEqual(shell_calls, [['input', 'tap', '250', '325']])

    def test_instagram_flow_replaces_manual_caption_entry_with_checked_automatic_input(self):
        empty_caption = '''<hierarchy><node text="Novo reel"/><node class="android.widget.EditText" text="" bounds="[10,100][290,180]"/><node class="android.widget.Button" text="Compartilhar" clickable="true" bounds="[200,300][300,350]"/></hierarchy>'''
        caption_ready = '''<hierarchy><node text="Novo reel"/><node class="android.widget.EditText" text="Legenda de teste" bounds="[10,100][290,180]"/><node class="android.widget.Button" text="Compartilhar" clickable="true" bounds="[200,300][300,350]"/></hierarchy>'''
        success_screen = '''<hierarchy><node text="Seu Reel foi compartilhado"/></hierarchy>'''
        shell_calls = []
        with (
            patch.object(self.publisher, '_ui_dump', side_effect=[empty_caption, caption_ready, caption_ready, success_screen]),
            patch.object(self.publisher, '_shell', side_effect=lambda _serial, args, timeout=20: shell_calls.append(args) or ''),
            patch('wallace_android_direct.time.sleep'),
        ):
            published = self.publisher._publish_from_instagram(DEVICE['serial'], 'Legenda de teste')

        self.assertTrue(published)
        self.assertIn(['input', 'tap', '150', '140'], shell_calls)
        self.assertIn(['input', 'text', 'Legenda'], shell_calls)
        self.assertIn(['input', 'text', "'%s'"], shell_calls)
        self.assertIn(['input', 'tap', '250', '325'], shell_calls)

    def test_caption_input_keeps_percent_sequences_and_unicode_as_separate_text(self):
        steps = self.publisher._caption_input_steps('Café 100% seguro %s ☕')
        text_values = [step[-1] for step in steps if step[:2] == ['input', 'text']]
        self.assertIn("'Café'", text_values)
        self.assertIn("'%'", text_values)
        self.assertIn('s', text_values)
        self.assertEqual(text_values.count("'%s'"), 4)

    def test_instagram_flow_never_shares_when_caption_is_not_exact(self):
        wrong_caption = '''<hierarchy><node text="Novo reel"/><node class="android.widget.EditText" text="Legenda diferente" bounds="[10,100][290,180]"/><node class="android.widget.Button" text="Compartilhar" clickable="true" bounds="[200,300][300,350]"/></hierarchy>'''
        shell_calls = []
        with (
            patch.object(self.publisher, '_ui_dump', return_value=wrong_caption),
            patch.object(self.publisher, '_shell', side_effect=lambda _serial, args, timeout=20: shell_calls.append(args) or ''),
            patch('wallace_android_direct.time.sleep'),
        ):
            with self.assertRaisesRegex(ValueError, 'contém outro texto'):
                self.publisher._publish_from_instagram(DEVICE['serial'], 'Legenda de teste')

        self.assertFalse(any(call[:2] == ['input', 'tap'] for call in shell_calls))

    def test_instagram_flow_never_shares_from_a_non_reel_composer(self):
        other_composer = '''<hierarchy><node text="Novo post"/><node class="android.widget.EditText" text="Legenda de teste"/><node class="android.widget.Button" text="Compartilhar" clickable="true" bounds="[200,300][300,350]"/></hierarchy>'''
        shell_calls = []
        with (
            patch.object(self.publisher, '_ui_dump', return_value=other_composer),
            patch.object(self.publisher, '_shell', side_effect=lambda _serial, args, timeout=20: shell_calls.append(args) or ''),
            patch('wallace_android_direct.time.sleep'),
        ):
            with self.assertRaisesRegex(ValueError, 'Instagram abriu um Reel'):
                self.publisher._publish_from_instagram(DEVICE['serial'], 'Legenda de teste')

        self.assertFalse(any(call[:2] == ['input', 'tap'] for call in shell_calls))

    def test_instagram_flow_never_guesses_between_duplicate_share_buttons(self):
        ambiguous = '''<hierarchy><node text="Novo reel"/><node class="android.widget.EditText" text="Legenda de teste"/><node class="android.widget.Button" text="Compartilhar" clickable="true" bounds="[10,20][110,60]"/><node class="android.widget.Button" text="Compartilhar" clickable="true" bounds="[200,300][300,350]"/></hierarchy>'''
        shell_calls = []
        with (
            patch.object(self.publisher, '_ui_dump', return_value=ambiguous),
            patch.object(self.publisher, '_shell', side_effect=lambda _serial, args, timeout=20: shell_calls.append(args) or ''),
            patch('wallace_android_direct.time.sleep'),
        ):
            with self.assertRaisesRegex(ValueError, 'não encontrei um único botão'):
                self.publisher._publish_from_instagram(DEVICE['serial'], 'Legenda de teste')

        self.assertFalse(any(call[:2] == ['input', 'tap'] for call in shell_calls))

    def test_mov_uses_quicktime_mime_when_opening_instagram_share(self):
        mov = Path(self.temp.name) / 'reel teste.mov'
        mov.write_bytes(b'video-de-teste-mov')
        shell_calls = []

        def shell(_serial, args, timeout=20):
            shell_calls.append(args)
            if args[:2] == ['df', '-k']:
                return 'Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/fuse 100000 1000 99000 2% /storage/emulated'
            if args[:2] == ['am', 'start']:
                return 'Status: ok\n'
            return ''

        with (
            patch.object(self.publisher, '_devices', return_value=('ADB 1.0', [DEVICE], '')),
            patch.object(self.publisher, '_shell', side_effect=shell),
            patch.object(self.publisher, '_run', return_value=''),
            patch.object(self.publisher, '_media_id', return_value='43'),
            patch.object(self.publisher, '_publish_from_instagram', return_value=True),
        ):
            self.publisher.prepare({**self.payload, 'video_path': str(mov)})

        share_call = next(call for call in shell_calls if call[:2] == ['am', 'start'])
        self.assertIn('video/quicktime', share_call)

    def test_manual_result_records_completion_and_prevents_duplicate(self):
        self.publisher._write_store({
            'campaign': {'captions': [''] * 21},
            'records': [{'id': 'record-1', 'profile_id': PROFILE_ID,
                         'video_sha256': self.publisher._sha256(self.video),
                         'status': 'Aguardando conferência'}],
        })
        with self.assertRaisesRegex(ValueError, 'já foi preparado'):
            with patch.object(self.publisher, '_devices', return_value=('ADB 1.0', [DEVICE], '')):
                self.publisher.prepare(self.payload)
        updated = self.publisher.mark_result({'id': 'record-1', 'result': 'publicado'})
        self.assertEqual(updated['record']['status'], 'Publicado')
        self.assertTrue(updated['record']['completed'])

    def test_video_picker_uses_the_local_file_picker_without_starting_a_studio_job(self):
        app = Flask(__name__)
        studio = FakeStudio(Path(self.temp.name))
        register_android_direct(app, studio)
        result = SimpleNamespace(returncode=0, stdout='["C:/Videos/reel.mp4"]')
        with patch('wallace_android_direct.subprocess.run', return_value=result) as run:
            response = app.test_client().post('/api/direct-instagram/choose-video', json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['paths'], ['C:/Videos/reel.mp4'])
        args = run.call_args.args[0]
        self.assertEqual(args[-1], 'instagram_video')


if __name__ == '__main__':
    unittest.main()
