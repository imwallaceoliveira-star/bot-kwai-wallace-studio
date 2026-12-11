import tempfile
import unittest
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from wallace_web import create_app


class PerformanceTests(unittest.TestCase):
    def test_extension_captures_all_active_editor_profiles_and_history(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, token='performance-test')
            first = app.editor.save(dict(name='Perfil Um', handle='@perfil_um', theme='white', headlines=['Frase']))
            second = app.editor.save(dict(name='Perfil Dois', handle='@perfil_dois', theme='white', headlines=['Frase']))
            client = app.test_client()
            client.get('/?launch=performance-test')
            extension_headers = {'Origin': 'chrome-extension://test-extension'}

            first_capture = client.post('/api/extension/instagram/performance', headers=extension_headers, json={
                'profileId': first['id'], 'handle': 'perfil_um', 'followers': 1200, 'following': 90,
                'postsCount': 25, 'reelsCount': 2, 'status': 'ok',
                'reels': [
                    {'shortcode': 'Abc123xyz', 'caption': 'Reel de teste', 'views': 900, 'likes': 20, 'comments': 3},
                    {'shortcode': 'Def456uvw', 'caption': 'Segundo Reel', 'views': 300, 'likes': 10, 'comments': 1},
                    {'shortcode': 'Abc123xyz', 'caption': 'Duplicado ignorado', 'views': 9999},
                ],
            })
            self.assertEqual(first_capture.status_code, 200, first_capture.get_data(as_text=True))
            self.assertEqual(first_capture.json['savedReels'], 2)
            self.assertEqual(first_capture.json['totalViews'], 1200)

            client.post('/api/extension/instagram/performance', headers=extension_headers, json={
                'profileId': first['id'], 'handle': 'perfil_um', 'followers': 1350, 'following': 91,
                'postsCount': 27, 'reelsCount': 1, 'status': 'ok',
                'reels': [{'shortcode': 'Ghi789rst', 'caption': 'Reel novo', 'views': 2400}],
            })
            client.post('/api/extension/instagram/performance', headers=extension_headers, json={
                'profileId': second['id'], 'handle': 'perfil_dois', 'followers': 500, 'postsCount': 9,
                'reelsCount': 0, 'status': 'ok', 'reels': [],
            })

            state = client.get('/api/performance/state').json
            self.assertEqual(state['totalProfiles'], 2)
            self.assertEqual(state['syncedProfiles'], 2)
            by_handle = {profile['handle']: profile for profile in state['profiles']}
            self.assertEqual(by_handle['perfil_um']['latest']['followers'], 1350)
            self.assertEqual(by_handle['perfil_um']['previous']['followers'], 1200)
            self.assertEqual(by_handle['perfil_um']['reels'][0]['shortcode'], 'Ghi789rst')
            self.assertEqual(state['topReels'][0]['views'], 2400)

    def test_extension_cannot_save_another_profiles_handle(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, token='performance-test')
            profile = app.editor.save(dict(name='Perfil Um', handle='@perfil_um', theme='white', headlines=['Frase']))
            client = app.test_client()
            response = client.post('/api/extension/instagram/performance',
                headers={'Origin': 'chrome-extension://test-extension'},
                json={'profileId': profile['id'], 'handle': 'outro_perfil', 'followers': 100, 'status': 'ok'})
            self.assertEqual(response.status_code, 400)

    def test_mlabs_report_is_saved_locally_without_replacing_extension_history(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, token='performance-test')
            profile = app.editor.save(dict(name='Perfil Um', handle='@perfil_um', theme='white', headlines=['Frase']))
            client = app.test_client()
            client.get('/?launch=performance-test')
            client.post('/api/extension/instagram/performance', headers={'Origin': 'chrome-extension://test-extension'}, json={
                'profileId': profile['id'], 'handle': 'perfil_um', 'followers': 1500, 'reelsCount': 1,
                'status': 'ok', 'reels': [{'shortcode': 'Abc123xyz', 'views': 500, 'likes': 20, 'comments': 4}],
            })
            report = {
                'source': 'mlabs-analytics', 'handle': 'perfil_um',
                'period': {'start': '2026-10-05', 'end': '2026-10-11'},
                'syncedAt': '2026-10-12T10:00:00-03:00',
                'widgets': {'summary-widget': [{'name': 'reach', 'value': 2500}]},
            }
            app.performance.save_mlabs_report(profile, report)

            state = client.get('/api/performance/state').json
            saved = state['profiles'][0]
            self.assertEqual(saved['latest']['followers'], 1500)
            self.assertEqual(saved['reels'][0]['views'], 500)
            self.assertEqual(saved['mlabsReport']['widgets']['summary-widget'][0]['value'], 2500)
            self.assertEqual(saved['mlabsReport']['handle'], 'perfil_um')

    def test_mlabs_sync_uses_the_selected_studio_profile_and_date_range(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, token='performance-test')
            Path(directory, 'wallace_mlabs_sync.py').touch()
            profile = app.editor.save(dict(name='Perfil Um', handle='@perfil_um', theme='white', headlines=['Frase']))
            client = app.test_client()
            client.get('/?launch=performance-test')
            report = {
                'ok': True, 'source': 'mlabs-analytics', 'handle': 'perfil_um',
                'period': {'start': '2026-10-05', 'end': '2026-10-11'},
                'syncedAt': '2026-10-12T10:00:00-03:00', 'widgets': {'summary-widget': []},
            }
            with patch('wallace_performance.subprocess.run', return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(report), stderr='')) as run:
                response = client.post('/api/performance/capture', headers={'X-Wallace-App': '1'}, json={
                    'mode': 'mlabs', 'profileId': profile['id'],
                    'startDate': '2026-10-05', 'endDate': '2026-10-11',
                })

            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            command = run.call_args.args[0]
            self.assertIn('--analytics', command)
            self.assertEqual(command[command.index('--profile-handle') + 1], 'perfil_um')
            self.assertEqual(command[command.index('--start-date') + 1], '2026-10-05')
            self.assertEqual(command[command.index('--end-date') + 1], '2026-10-11')
            self.assertEqual(client.get('/api/performance/state').json['profiles'][0]['mlabsReport']['period']['end'], '2026-10-11')


if __name__ == '__main__':
    unittest.main()
