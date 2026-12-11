import json
import tempfile
import unittest
from datetime import datetime, timedelta

from wallace_web import create_app


class OverviewSummaryTests(unittest.TestCase):
    def test_summary_is_compact_and_includes_next_seven_day_signals(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, token='overview-test')
            profile = app.editor.save(dict(
                name='Perfil de teste', handle='@perfil_teste', theme='white', headlines=['Teste'],
            ))
            expiry_day = (datetime.now().date() + timedelta(days=2)).isoformat()
            app.mlabs.save_access_expiry(profile['id'], expiry_day)
            client = app.test_client()
            client.get('/?launch=overview-test')

            queue_id = 'a' * 32
            with app.editor.db() as db:
                db.execute(
                    'INSERT INTO render_queue(id,profile,handle,payload,status,results,created) VALUES(?,?,?,?,?,?,?)',
                    (queue_id, profile['id'], profile['handle'],
                     json.dumps({'items': [{'id': 'one'}, {'id': 'two'}], 'sources': {'private': 'x' * 100_000}}),
                     'Renderizando', json.dumps([{'state': 'Concluído', 'path': 'x' * 100_000}]), 1),
                )

            tomorrow = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')
            outside_window = (datetime.now() + timedelta(days=20)).strftime('%Y-%m-%d')
            batch_id = 'b' * 32
            with app.mlabs.db() as db:
                db.execute(
                    'INSERT INTO external_schedule(account,day,count,times,synced_at) VALUES(?,?,?,?,?)',
                    (profile['id'], tomorrow, 2, '["09:00","12:00"]', 'now'),
                )
                db.execute(
                    'INSERT INTO external_schedule(account,day,count,times,synced_at) VALUES(?,?,?,?,?)',
                    (profile['id'], outside_window, 1, '["09:00"]', 'now'),
                )
                db.execute(
                    "INSERT INTO batches(id,account,handle,caption,status,publish_at,publish_mode) VALUES(?,?,?,?,?,?,?)",
                    (batch_id, profile['id'], profile['handle'], '', 'Concluído',
                     json.dumps([f'{tomorrow}T09:00', f'{tomorrow}T12:00']), 'scheduled'),
                )
                db.execute(
                    'INSERT INTO items(id,batch,path,fingerprint,status) VALUES(?,?,?,?,?)',
                    ('c' * 32, batch_id, r'C:\private\video.mp4', 'fingerprint', 'Agendado na mLabs'),
                )
                db.execute(
                    'INSERT INTO items(id,batch,path,fingerprint,status) VALUES(?,?,?,?,?)',
                    ('d' * 32, batch_id, r'C:\private\video2.mp4', 'fingerprint2', 'Na fila'),
                )
            with app.performance.db() as db:
                db.execute(
                    'INSERT INTO captures(profile_id,handle,display_name,followers,status) VALUES(?,?,?,?,?)',
                    (profile['id'], 'perfil_teste', 'Perfil de teste', 12500, 'ok'),
                )

            response = client.get('/api/overview/state')
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            summary = response.get_json()
            self.assertEqual(summary['editor']['profiles'][0]['count'], 0)
            self.assertEqual(summary['editor']['render_queue'][0]['count'], 2)
            self.assertEqual(summary['editor']['render_queue'][0]['status'], 'Renderizando')
            self.assertEqual(summary['mlabs']['batches'][0]['items'][0]['status'], 'Agendado na mLabs')
            self.assertEqual(summary['performance']['profiles'][0]['latest']['followers'], 12500)
            self.assertEqual(summary['calendar']['profiles'][0]['expires_on'], expiry_day)
            self.assertEqual(summary['calendar']['confirmed_days'], [
                {'day': tomorrow, 'handle': '@perfil_teste'},
            ])
            self.assertNotIn('external_schedule', summary['calendar'])
            self.assertNotIn('results', summary['editor']['render_queue'][0])
            self.assertNotIn('path', summary['mlabs']['batches'][0]['items'][0])
            self.assertLess(len(response.data), 10_000)

    def test_summary_reports_active_basket_production_without_media_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, token='overview-production-test')
            profile = app.editor.save(dict(
                name='Perfil de produção', handle='@perfil_producao', theme='white', headlines=['Teste'],
            ))
            with app.onlypult_flow.db() as db:
                db.execute(
                    'INSERT INTO flows(id,profile,handle,count,created,status,render_queue_id,error) VALUES(?,?,?,?,?,?,?,?)',
                    ('active-basket-flow', profile['id'], profile['handle'], 10,
                     datetime.now().timestamp(), 'Aguardando download', '', ''),
                )
                db.execute(
                    'INSERT INTO flows(id,profile,handle,count,created,status,render_queue_id,error) VALUES(?,?,?,?,?,?,?,?)',
                    ('finished-basket-flow', profile['id'], profile['handle'], 10,
                     datetime.now().timestamp() - 3600, 'Concluído', '', ''),
                )

            client = app.test_client()
            client.get('/?launch=overview-production-test')
            response = client.get('/api/overview/state')

            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            flows = response.get_json()['production_flows']
            self.assertEqual(len(flows), 1)
            self.assertEqual(flows[0]['id'], 'active-basket-flow')
            self.assertEqual(flows[0]['status'], 'Aguardando download')
            self.assertEqual(flows[0]['count'], 10)
            self.assertNotIn('path', flows[0])
            self.assertNotIn('render_queue_id', flows[0])

    def test_calendar_and_overview_share_verified_future_schedule(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, token='overview-calendar-test')
            valid = app.editor.save(dict(
                name='Agenda válida', handle='@agenda_valida', theme='white', headlines=['Teste'],
            ))
            failed = app.editor.save(dict(
                name='Agenda falha', handle='@agenda_falha', theme='white', headlines=['Teste'],
            ))
            client = app.test_client()
            client.get('/?launch=overview-calendar-test')

            today = datetime.now().date()
            confirmed_day = (today + timedelta(days=20)).isoformat()
            local_pending_day = (today + timedelta(days=25)).isoformat()
            local_cancelled_day = (today + timedelta(days=26)).isoformat()
            stale_day = (today + timedelta(days=5)).isoformat()
            synced_at = datetime.now().isoformat()
            with app.mlabs.db() as db:
                for profile, status, last_sync in (
                    (valid, 'ok', synced_at),
                    (failed, 'error', synced_at),
                ):
                    db.execute(
                        'INSERT INTO external_sync(account,synced_at,start_day,end_day,months,status,error) VALUES(?,?,?,?,?,?,?)',
                        (profile['id'], last_sync, today.isoformat(), (today + timedelta(days=30)).isoformat(), 3,
                         status, '' if status == 'ok' else 'Falha simulada'),
                    )
                db.execute(
                    'INSERT INTO external_schedule(account,day,count,times,synced_at) VALUES(?,?,?,?,?)',
                    (valid['id'], confirmed_day, 2, '["09:00","12:00"]', synced_at),
                )
                db.execute(
                    'INSERT INTO external_schedule(account,day,count,times,synced_at) VALUES(?,?,?,?,?)',
                    (failed['id'], stale_day, 1, '["10:00"]', synced_at),
                )
                for batch_id, profile, publish_day, batch_status, item_status in (
                    ('a' * 32, valid, local_pending_day, 'Aguardando vaga', 'Na fila'),
                    ('b' * 32, valid, local_cancelled_day, 'Cancelado', 'Cancelado'),
                ):
                    db.execute(
                        'INSERT INTO batches(id,account,handle,caption,status,publish_at,publish_mode) VALUES(?,?,?,?,?,?,?)',
                        (batch_id, profile['id'], profile['handle'], '', batch_status,
                         json.dumps([f'{publish_day}T15:00']), 'scheduled'),
                    )
                    db.execute(
                        'INSERT INTO items(id,batch,path,fingerprint,status) VALUES(?,?,?,?,?)',
                        (batch_id[0] * 32, batch_id, r'C:\private\video.mp4', batch_id, item_status),
                    )

            overview_response = client.get('/api/overview/state')
            calendar_response = client.get('/api/mlabs/calendar')
            self.assertEqual(overview_response.status_code, 200, overview_response.get_data(as_text=True))
            self.assertEqual(calendar_response.status_code, 200, calendar_response.get_data(as_text=True))
            overview = overview_response.get_json()['calendar']
            calendar = calendar_response.get_json()

            self.assertTrue(overview['schedule_sync']['@agenda_valida']['fresh'])
            self.assertTrue(calendar['schedule_sync']['@agenda_valida']['fresh'])
            self.assertFalse(overview['schedule_sync']['@agenda_falha']['fresh'])
            self.assertFalse(calendar['schedule_sync']['@agenda_falha']['fresh'])
            self.assertEqual(
                {(entry['day'], entry['handle']) for entry in overview['confirmed_days']},
                {(confirmed_day, '@agenda_valida')},
            )
            self.assertEqual(
                {(entry['day'], entry['handle']) for entry in overview['reserved_days']},
                {(confirmed_day, '@agenda_valida'), (local_pending_day, '@agenda_valida')},
            )
            self.assertEqual(
                {(entry['day'], entry['handle']) for entry in calendar['external_schedule']},
                {(confirmed_day, '@agenda_valida')},
            )
            self.assertEqual(
                {(entry['day'], entry['handle']) for entry in calendar['reserved_days']},
                {(entry['day'], entry['handle']) for entry in overview['reserved_days']},
            )


if __name__ == '__main__':
    unittest.main()
