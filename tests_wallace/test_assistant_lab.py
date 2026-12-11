import os
import sqlite3
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from wallace_core import SearchPage, Video
from wallace_web import create_app
from backend.assistant.planner import build_plan, parse_objective


class AssistantLabTests(unittest.TestCase):
    def create_client(self, root):
        app = create_app(root, token='assistant-test-session')
        client = app.test_client()
        client.get('/?launch=assistant-test-session')
        profile = app.editor.save(dict(name='Perfil Teste', handle='perfilteste', theme='white',
                                       phrase_enabled=False, headlines=[]))
        return app, client, profile

    def mission_payload(self, profile):
        return {'profile': profile['id'], 'objective': 'Deixa @perfilteste abastecido com 5 reels',
                'query_terms': ['personagem teste', '#personagemteste'], 'goal_count': 5,
                'daily_limit': '5', 'publish_time': '09:00'}

    def test_operational_flag_and_isolated_schema(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'ASSISTANT_LAB_ENABLED': 'true'}):
            app, client, profile = self.create_client(directory)
            database = Path(directory) / 'assistant_lab.db'
            self.assertTrue(database.is_file())
            self.assertTrue(app.config['ASSISTANT_LAB_ENABLED'])
            config = client.get('/api/assistant-lab/config')
            self.assertEqual(config.status_code, 200)
            self.assertEqual(config.get_json(), {'enabled': True, 'storage_ready': True, 'phase': 'operational', 'version': '1.0-beta'})
            state = client.get('/api/assistant-lab/state').get_json()
            self.assertEqual(state['profiles'][0]['id'], profile['id'])
            self.assertIn('viral_test', state['capabilities'])
            connection = sqlite3.connect(database)
            try:
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertEqual(tables - {'sqlite_sequence'}, {'assistant_meta','missions','mission_events','search_runs','candidates','recipes'})
                self.assertEqual(connection.execute('PRAGMA user_version').fetchone()[0], 2)
                self.assertEqual(connection.execute("SELECT value FROM assistant_meta WHERE key='phase'").fetchone()[0], '1')
            finally:
                connection.close()

    def test_feature_flag_off_hides_lab_and_creates_no_database(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'ASSISTANT_LAB_ENABLED': 'false'}):
            app = create_app(directory, token='assistant-test-session')
            client = app.test_client()
            client.get('/?launch=assistant-test-session')
            self.assertFalse(app.config['ASSISTANT_LAB_ENABLED'])
            self.assertFalse((Path(directory) / 'assistant_lab.db').exists())
            self.assertEqual(client.get('/api/assistant-lab/config').get_json(), {
                'enabled': False, 'storage_ready': False, 'phase': '0', 'version': '0.1-beta'
            })

    def test_lab_routes_use_existing_local_authentication(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'ASSISTANT_LAB_ENABLED': 'true'}):
            app = create_app(directory, token='assistant-test-session')
            client = app.test_client()
            self.assertEqual(client.get('/api/assistant-lab/config').status_code, 403)
            self.assertEqual(client.get('/api/assistant-lab/state').status_code, 403)

    def test_planner_resolves_profile_count_and_schedule_capacity(self):
        profile = {'id':'p1','name':'Perfil Teste','handle':'@perfilteste'}
        parsed = parse_objective('Deixa @perfilteste abastecido com 5 reels até domingo', [profile], today=date(2026, 9, 30))
        plan = build_plan(parsed, ['termo um'], reserved={'2026-10-01': 5}, daily_limit=5,
                          start_day='2026-10-01', requested_count=None)
        self.assertEqual(parsed['profile']['id'], 'p1')
        self.assertEqual(parsed['requested_count'], 5)
        self.assertEqual(parsed['until'], '2026-10-04')
        self.assertEqual(plan['free_by_day'][0]['date'], '2026-10-02')
        self.assertEqual(plan['requested_count'], 5)

    def test_mission_recipe_and_restart_persist_without_external_actions(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'ASSISTANT_LAB_ENABLED': 'true'}):
            app, client, profile = self.create_client(directory)
            payload = self.mission_payload(profile)
            plan_response = client.post('/api/assistant-lab/plan', json=payload, headers={'X-Wallace-App':'1'})
            self.assertEqual(plan_response.status_code, 200, plan_response.get_json())
            self.assertEqual(plan_response.get_json()['plan']['requested_count'], 5)
            created = client.post('/api/assistant-lab/missions', json=payload, headers={'X-Wallace-App':'1'})
            self.assertEqual(created.status_code, 200, created.get_json())
            mission = created.get_json()['mission']
            self.assertEqual(mission['state'], 'PLANNED')
            self.assertIn('nenhuma busca', mission['events'][0]['message'].lower())
            recipe = client.post('/api/assistant-lab/recipes', json={**payload, 'name':'Minha receita','viral_mode':'shorten'}, headers={'X-Wallace-App':'1'})
            self.assertEqual(recipe.status_code, 200, recipe.get_json())
            self.assertEqual(recipe.get_json()['recipe']['config']['viral_mode'], 'shorten')
            reopened = create_app(directory, token='assistant-test-session')
            reopened_client = reopened.test_client()
            reopened_client.get('/?launch=assistant-test-session')
            state = reopened_client.get('/api/assistant-lab/state').get_json()
            self.assertEqual(state['missions'][0]['id'], mission['id'])
            self.assertEqual(state['missions'][0]['state'], 'PLANNED')
            self.assertEqual(state['recipes'][0]['config']['viral_mode'], 'shorten')

    def test_search_collects_deduplicated_candidates_and_waits_for_review(self):
        class FakeKwaiClient:
            def __init__(self, cancel): self.session = type('Session', (), {'close': lambda self: None})()
            def search_page(self, query, mode, cursor, limit):
                return SearchPage([video], 1, False, None)

        video = Video('video-1', 'https://www.kwai.com/@tester/video/video-1', 'Cena personagem teste', 'tester',
                      views=15000, media=['https://cdn.example.com/clip.mp4'], covers=['https://cdn.example.com/cover.jpg'])
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'ASSISTANT_LAB_ENABLED': 'true'}):
            app, client, profile = self.create_client(directory)
            created = client.post('/api/assistant-lab/missions', json=self.mission_payload(profile), headers={'X-Wallace-App':'1'}).get_json()['mission']
            with patch('wallace_core.KwaiClient', FakeKwaiClient):
                response = client.post(f"/api/assistant-lab/missions/{created['id']}/search", json={'append':False}, headers={'X-Wallace-App':'1'})
                self.assertEqual(response.status_code, 200, response.get_json())
                deadline = time.monotonic() + 4
                current = None
                while time.monotonic() < deadline:
                    current = client.get(f"/api/assistant-lab/missions/{created['id']}").get_json()['mission']
                    if current['state'] != 'SEARCHING': break
                    time.sleep(.02)
            self.assertEqual(current['state'], 'WAITING_REVIEW')
            self.assertEqual(len(current['candidates']), 1)
            self.assertEqual(current['candidates'][0]['views'], 15000)
            self.assertEqual(current['progress']['found'], 1)
            self.assertEqual(client.get('/api/assistant-lab/state').status_code, 200)


if __name__ == '__main__':
    unittest.main()
