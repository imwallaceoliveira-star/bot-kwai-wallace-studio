import tempfile
import unittest
import json
import threading
from concurrent.futures import Future
from types import SimpleNamespace
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
from wallace_mlabs import CalendarSyncCancelled,Mlabs
from wallace_mlabs_sync import SyncCancelled,read_schedule_api
from wallace_web import create_app
from wallace_multibatch import playable_candidates

class MlabsTests(unittest.TestCase):
    def test_multi_profile_does_not_plan_cards_without_mp4(self):
        class Candidate:
            def __init__(self,media):self.media=media
        with self.assertRaisesRegex(ValueError,'nenhum tinha MP4'):
            playable_candidates([Candidate([]),Candidate([])],10)
        valid=Candidate(['https://example.test/video.mp4'])
        self.assertEqual(playable_candidates([Candidate([]),valid],10),[valid])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.bridge=Mlabs(self.root)
        self.videos=[self.root/f'export-{i}.mp4' for i in range(5)]
        for i,video in enumerate(self.videos):video.write_bytes(f'video-{i}'.encode())
        self.profile={'id':'p','handle':'@perfil'}
        self.jobs=[{'state':'Concluído','path':str(video)} for video in self.videos]
        self.times=[(datetime.now()+timedelta(days=1,hours=i)).strftime('%Y-%m-%dT%H:%M') for i in range(5)]
    def tearDown(self):self.temp.cleanup()
    def test_mlabs_expiry_is_saved_and_enforced_per_profile(self):
        other={'id':'q','handle':'@outra'}
        self.bridge.profile_provider=lambda:[self.profile,other]
        yesterday=(datetime.now().date()-timedelta(days=1)).isoformat()
        next_month=(datetime.now().date()+timedelta(days=30)).isoformat()
        self.bridge.save_access_expiry('p',yesterday)
        self.bridge.save_access_expiry('q',next_month)
        with self.bridge.db() as db:
            state=self.bridge.access_status_by_handle(db,[self.profile,other])
            self.assertIn('expirou',self.bridge.access_block_reason(db,'p').lower())
            self.assertEqual(self.bridge.access_block_reason(db,'q'),'')
        self.assertEqual(state['@perfil']['expires_on'],yesterday)
        self.assertEqual(state['@outra']['expires_on'],next_month)

    def test_calendar_auto_sync_compatibility_paths_are_inert(self):
        profiles=[{'id':'stale','handle':'@stale'}]
        expected=self.bridge.sync_all_snapshot()
        with patch.object(self.bridge,'start_sync_all') as start:
            self.assertEqual(self.bridge.maybe_start_calendar_auto_sync(profiles),expected)
            self.assertFalse(self.bridge.start_calendar_auto_sync())
        start.assert_not_called()
        self.assertIsNone(self.bridge.calendar_auto_sync_thread)

    def test_calendar_sync_worker_is_resolved_from_code_not_data_directory(self):
        payload={'ok':True,'account':'acct','synced_at':'2026-10-23T12:00:00','months':[],'days':{}}
        with patch('wallace_mlabs.subprocess.run',return_value=SimpleNamespace(
            returncode=0,stdout=json.dumps(payload),stderr='')) as run:
            result=self.bridge._sync_calendar_account('acct',months=2)

        command=run.call_args.args[0]
        installed_worker=Path(__import__('wallace_mlabs').__file__).resolve().with_name('wallace_mlabs_sync.py')
        self.assertEqual(Path(command[1]),installed_worker)
        self.assertEqual(command[command.index('--root')+1],str(self.root))
        self.assertEqual(command[command.index('--months')+1],'2')
        self.assertTrue(result['ok'])

    def test_manual_sync_all_uses_one_worker(self):
        executor_created=threading.Event()
        sync_finished=threading.Event()
        worker_counts=[]

        class InlineExecutor:
            def __init__(self,max_workers,thread_name_prefix=None):
                worker_counts.append(max_workers)
                executor_created.set()
            def __enter__(self):return self
            def __exit__(self,*_args):sync_finished.set()
            def submit(self,fn,profile):
                future=Future()
                try:future.set_result(fn(profile))
                except Exception as error:future.set_exception(error)
                return future

        profiles=[{'id':f'p{i}','handle':f'@p{i}'} for i in range(3)]
        with patch('wallace_mlabs.ThreadPoolExecutor',InlineExecutor), \
             patch.object(self.bridge,'sync_calendar',return_value={'ok':True}):
            self.bridge.start_sync_all(profiles=profiles)
            self.assertTrue(executor_created.wait(timeout=2))
            self.assertTrue(sync_finished.wait(timeout=2))
        self.assertEqual(worker_counts,[3])

    def test_stop_manual_sync_all_keeps_unchecked_profiles_pending(self):
        app=create_app(self.root,token='calendar-stop-test')
        profile=app.editor.save(dict(name='Perfil de teste',handle='perfil_teste',theme='white',headlines=['Teste']))
        client=app.test_client();client.get('/?launch=calendar-stop-test')
        entered=threading.Event();finished=threading.Event();marker_seen=threading.Event()
        def blocked_sync(_profile_id,months=3,cancel_event=None,cancel_file=None):
            entered.set()
            while cancel_event and not cancel_event.wait(.02):
                pass
            if cancel_file and Path(cancel_file).exists():
                marker_seen.set()
            finished.set()
            raise CalendarSyncCancelled()
        with patch.object(app.mlabs,'sync_calendar',side_effect=blocked_sync):
            started=client.post('/api/mlabs/sync-calendar-all',json={'months':3},headers={'X-Wallace-App':'1'})
            self.assertEqual(started.status_code,200,started.json)
            self.assertTrue(entered.wait(timeout=2))
            stopped=client.post('/api/mlabs/stop-sync-calendar-all',json={},headers={'X-Wallace-App':'1'})
            self.assertEqual(stopped.status_code,200,stopped.json)
            self.assertTrue(stopped.json['sync_all']['cancel_requested'])
            self.assertTrue(finished.wait(timeout=2))
            deadline=datetime.now()+timedelta(seconds=2)
            while app.mlabs.sync_all_snapshot()['running'] and datetime.now()<deadline:
                threading.Event().wait(.01)
        state=app.mlabs.sync_all_snapshot()
        self.assertTrue(marker_seen.is_set())
        self.assertFalse(state['running'])
        self.assertTrue(state['cancelled'])
        self.assertEqual(state['completed'],0)
        self.assertEqual(state['remaining'],1)
        self.assertEqual(state['failed'],0)

    def test_calendar_worker_checks_stop_signal_after_current_request(self):
        with tempfile.TemporaryDirectory() as directory:
            marker=Path(directory)/'stop.flag'
            class Response:
                pass
            class Page:
                def goto(self,*_args,**_kwargs):
                    marker.touch()
                    return Response()
            def check_cancelled():
                if marker.exists():
                    raise SyncCancelled()
            with self.assertRaises(SyncCancelled):
                read_schedule_api(Page(),3,cancel_check=check_cancelled)

    def test_stale_calendar_and_recent_errors_wait_for_manual_sync(self):
        self.bridge.profile_provider=lambda:[self.profile]
        with self.bridge.db() as db:
            db.execute(
                'INSERT INTO external_sync(account,synced_at,start_day,end_day,months,status,error) VALUES(?,?,?,?,?,?,?)',
                ('p',datetime.now().isoformat(timespec='seconds'),'','','[]','error','sessão expirada'),
            )
        with patch.object(self.bridge,'start_sync_all') as start:
            result=self.bridge.maybe_start_calendar_auto_sync()
        self.assertFalse(result['running'])
        start.assert_not_called()

    def test_completed_scheduled_batch_marks_calendar_stale_for_manual_refresh(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs[:1],self.times[:1],mode='scheduled')
        synced=datetime.now().isoformat(timespec='seconds')
        with self.bridge.db() as db:
            item=db.execute('SELECT id FROM items WHERE batch=?',(bid,)).fetchone()
            db.execute("UPDATE items SET status='Agendado na mLabs' WHERE id=?",(item['id'],))
            db.execute(
                'INSERT INTO external_sync(account,synced_at,start_day,end_day,months,status,error) VALUES(?,?,?,?,?,?,?)',
                ('account',synced,'2026-10-21','2027-01-21','[]','ok',''),
            )
            db.execute('INSERT INTO runtime(batch,pid,account) VALUES(?,?,?)',(bid,999999,'account'))
        with patch('wallace_mlabs.alive',return_value=False):
            with self.bridge.db() as db:self.bridge.cleanup_runtime(db)
        with self.bridge.db() as db:
            row=db.execute('SELECT synced_at,status,error FROM external_sync WHERE account=?',('account',)).fetchone()
            self.assertEqual(row['status'],'stale')
            self.assertEqual(row['synced_at'],synced)
            self.assertIn('novos agendamentos',row['error'])
        self.bridge.profile_provider=lambda:[self.profile]
        with patch.object(self.bridge,'start_sync_all') as start:
            self.bridge.maybe_start_calendar_auto_sync()
        start.assert_not_called()

    def test_activity_access_status_includes_profile_for_guided_recovery(self):
        profile={'id':'fb-profile','handle':'@pagina','platform':'facebook_page'}
        self.bridge.profile_provider=lambda:[profile]
        with self.bridge.db() as db:
            self.bridge.mark_access(db,'fb-profile','login_required','A Página do Facebook precisa de novo login.')
        state=self.bridge.activity_state()
        access=state['access_status']['@pagina']
        self.assertEqual(access['profile_id'],'fb-profile')
        self.assertEqual(access['platform'],'facebook_page')
        self.assertEqual(access['status'],'login_required')

    def test_publish_preferences_are_saved_and_scoped_to_profile_and_network(self):
        app=create_app(self.root,token='schedule-preferences-test')
        profile=app.editor.save(dict(name='Meu perfil',handle='meuperfil',theme='white',headlines=['Frase']))
        client=app.test_client();client.get('/?launch=schedule-preferences-test')
        headers={'X-Wallace-App':'1'}
        empty=client.get(f"/api/mlabs/publish-preferences?profile={profile['id']}&network=instagram")
        self.assertEqual(empty.status_code,200)
        self.assertFalse(empty.json['saved'])
        payload=dict(profile=profile['id'],network='instagram',mode='daynight',
                     times=['08:30','10:30','13:00','16:00','20:00'],
                     daynight_times=['08:00']*5+['21:00']*5,
                     five_slot_times=['09:00','11:00','14:00','17:00','20:00'],
                     facebook_times=['09:00']*30,daily_limit=10)
        saved=client.post('/api/mlabs/publish-preferences',json=payload,headers=headers)
        self.assertEqual(saved.status_code,200,saved.json)
        loaded=client.get(f"/api/mlabs/publish-preferences?profile={profile['id']}&network=instagram")
        self.assertTrue(loaded.json['saved'])
        self.assertEqual(loaded.json['mode'],'daynight')
        self.assertEqual(loaded.json['times'],payload['times'])
        payload['mode']='five_slots'
        saved_five_slots=client.post('/api/mlabs/publish-preferences',json=payload,headers=headers)
        self.assertEqual(saved_five_slots.status_code,200,saved_five_slots.json)
        loaded_five_slots=client.get(f"/api/mlabs/publish-preferences?profile={profile['id']}&network=instagram")
        self.assertEqual(loaded_five_slots.json['mode'],'five_slots')
        self.assertEqual(loaded_five_slots.json['five_slot_times'],payload['five_slot_times'])
        payload['mode']='free';payload['daily_limit']=40
        saved_custom=client.post('/api/mlabs/publish-preferences',json=payload,headers=headers)
        self.assertEqual(saved_custom.status_code,200,saved_custom.json)
        loaded_custom=client.get(f"/api/mlabs/publish-preferences?profile={profile['id']}&network=instagram")
        self.assertEqual(loaded_custom.json['mode'],'free')
        self.assertEqual(loaded_custom.json['daily_limit'],40)
        other_network=client.get(f"/api/mlabs/publish-preferences?profile={profile['id']}&network=facebook_page")
        self.assertFalse(other_network.json['saved'])
        payload['mode']='now'
        invalid=client.post('/api/mlabs/publish-preferences',json=payload,headers=headers)
        self.assertEqual(invalid.status_code,400)

    def test_five_slot_schedule_sends_five_reels_at_each_of_five_times_per_day(self):
        app=create_app(self.root,token='five-slots-test')
        profile=app.editor.save(dict(name='Meu perfil',handle='meuperfil',theme='white',headlines=['Frase']))
        paths=[]
        for index in range(30):
            path=self.root/f'five-slot-{index}.mp4';path.write_bytes(f'video-{index}'.encode());paths.append(str(path))
        start=(datetime.now()+timedelta(days=2)).date().isoformat()
        day2=(datetime.strptime(start,'%Y-%m-%d').date()+timedelta(days=1)).isoformat()
        pattern=[f'{start}T{time}' for time in ['09:00','11:00','14:00','17:00','20:00'] for _ in range(5)]
        client=app.test_client();client.get('/?launch=five-slots-test')
        self.assertTrue(client.get('/api/mlabs/features').json['publisher_features']['five_slot_schedule'])
        with patch.object(app.mlabs,'ensure_calendar_fresh'),patch.object(app.mlabs,'dispatch_waiting'):
            response=client.post('/api/mlabs/send',json={
                'profile':profile['id'],'paths':paths,'mode':'scheduled','publish_at':pattern,
                'schedule_variant':'five_slots',
            },headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.json)
        with app.mlabs.db() as db:
            batch=db.execute('SELECT id,schedule_variant,daily_limit,publish_at FROM batches').fetchone()
            self.assertEqual((batch['schedule_variant'],batch['daily_limit']),('five_slots',25))
            slots=json.loads(batch['publish_at'])
        self.assertEqual(len(slots),30)
        self.assertEqual(slots[:25],pattern)
        self.assertEqual(slots[25:],[f'{day2}T{time}' for time in ['09:00']*5])

    def test_custom_distribution_accepts_goal_over_25_but_schedules_no_more_than_25_per_day(self):
        app=create_app(self.root,token='custom-distribution-test')
        profile=app.editor.save(dict(name='Meu perfil',handle='meuperfil',theme='white',headlines=['Frase']))
        paths=[]
        for index in range(30):
            path=self.root/f'custom-distribution-{index}.mp4';path.write_bytes(f'video-{index}'.encode());paths.append(str(path))
        start=(datetime.now()+timedelta(days=2)).date().isoformat()
        day2=(datetime.strptime(start,'%Y-%m-%d').date()+timedelta(days=1)).isoformat()
        first_times=[f'{hour:02d}:{minute:02d}' for hour,minute in ((9+i//2,0 if i%2==0 else 30) for i in range(25))]
        slots=[f'{start}T{time}' for time in first_times]+[f'{day2}T{time}' for time in ['09:00','09:30','10:00','10:30','11:00']]
        client=app.test_client();client.get('/?launch=custom-distribution-test')
        with patch.object(app.mlabs,'ensure_calendar_fresh'),patch.object(app.mlabs,'dispatch_waiting'):
            response=client.post('/api/mlabs/send',json={
                'profile':profile['id'],'paths':paths,'mode':'scheduled','publish_at':slots,
                'schedule_variant':'free','daily_limit':40,
            },headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.json)
        with app.mlabs.db() as db:
            batch=db.execute('SELECT id,schedule_variant,daily_limit,publish_at FROM batches').fetchone()
            self.assertEqual((batch['schedule_variant'],batch['daily_limit']),('free',25))
            saved_slots=json.loads(batch['publish_at'])
        self.assertEqual(len(saved_slots),30)
        self.assertEqual(sum(value.startswith(start) for value in saved_slots),25)
        self.assertEqual(sum(value.startswith(day2) for value in saved_slots),5)

    def test_stale_subscription_expired_status_is_allowed_through_expiry_day(self):
        with self.bridge.db() as db:
            db.execute(
                "INSERT INTO access_state(account,status,message,expires_on) VALUES(?, 'expired', ?, ?)",
                ('account','Acesso mLabs expirado · reconexão necessária.','2026-10-19'),
            )
            self.assertEqual(self.bridge.access_block_reason(db,'account',today=datetime(2026,10,19).date()),'')
            blocked=self.bridge.access_block_reason(db,'account',today=datetime(2026,10,20).date())
        self.assertIn('expirou em 19/10/2026',blocked)

    def test_social_network_expiry_still_blocks_even_with_future_subscription_date(self):
        with self.bridge.db() as db:
            db.execute(
                "INSERT INTO access_state(account,status,message,expires_on) VALUES(?, 'expired', ?, ?)",
                ('account','Redes sociais conectadas expiradas na mLabs · reconecte a conta.','2026-10-19'),
            )
            blocked=self.bridge.access_block_reason(db,'account',today=datetime(2026,10,17).date())
        self.assertIn('Redes sociais conectadas expiradas',blocked)

    def test_scheduling_can_start_when_old_expired_flag_has_future_subscription_date(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs,self.times)
        expiry=(datetime.now().date()+timedelta(days=2)).isoformat()
        with self.bridge.db() as db:
            db.execute(
                "INSERT INTO access_state(account,status,message,expires_on) VALUES(?, 'expired', ?, ?)",
                ('account','Acesso mLabs expirado · reconexão necessária.',expiry),
            )
        with patch('wallace_mlabs.subprocess.Popen',return_value=SimpleNamespace(pid=12345)) as launch:
            self.bridge.start(bid)
            launch.assert_called_once()
        with self.bridge.db() as db:
            batch=db.execute('SELECT status FROM batches WHERE id=?',(bid,)).fetchone()
            runtime=db.execute('SELECT pid FROM runtime WHERE batch=?',(bid,)).fetchone()
        self.assertEqual(batch['status'],'Abrindo navegador')
        self.assertEqual(runtime['pid'],12345)

    def test_mlabs_expiry_rejects_invalid_dates_and_can_be_cleared(self):
        self.bridge.profile_provider=lambda:[self.profile]
        with self.assertRaisesRegex(ValueError,'data de validade'):
            self.bridge.save_access_expiry('p','2026-02-30')
        self.bridge.save_access_expiry('p','2026-10-18')
        self.bridge.save_access_expiry('p','')
        with self.bridge.db() as db:
            state=self.bridge.access_status_by_handle(db,[self.profile])
        self.assertEqual(state['@perfil']['expires_on'],'')

    def test_auto_pipeline_skips_oversized_reel_and_keeps_other_items(self):
        oversized=self.root/'large.mp4'
        with oversized.open('wb') as stream:stream.truncate(301_000_000)
        self.bridge.profile_provider=lambda:[self.profile]
        with self.bridge.db() as db:
            db.execute('INSERT INTO links(profile,account) VALUES(?,?)',('p','account'))
        pipeline={'id':'size-filter','profile':'p','delivery_mode':'schedule','schedule_variant':'standard','max_size_mb':300}
        self.bridge.register_auto_pipeline('size-filter',self.profile)
        render={'status':'Concluído','results':[{'state':'Concluído','path':str(oversized)},{'state':'Concluído','path':str(self.videos[0])}]}
        with patch.object(self.bridge,'ensure_calendar_fresh'),patch.object(self.bridge,'dispatch_waiting'):
            ids=self.bridge.schedule_auto_pipeline(pipeline,render)
        with self.bridge.db() as db:
            items=db.execute('SELECT path FROM items WHERE batch=?',(ids[0],)).fetchall()
            skipped=db.execute('SELECT skipped_count FROM auto_pipelines WHERE id=?',('size-filter',)).fetchone()[0]
        self.assertEqual([row['path'] for row in items],[str(self.videos[0])])
        self.assertEqual(skipped,1)
    def test_global_pause_resume_only_releases_batches_it_paused(self):
        with self.bridge.db() as db:
            db.execute("INSERT INTO controls(batch,command) VALUES('manual-batch','pause')")
        entries=[{'batch':'global-batch','account':'a'},{'batch':'manual-batch','account':'b'}]
        with patch.object(self.bridge,'running_entries',return_value=entries):
            self.bridge.set_tasks_paused(True)
        recovered=Mlabs(self.root)
        self.assertEqual(recovered.global_paused_batches,{'global-batch'})
        recovered.set_tasks_paused(False)
        with recovered.db() as db:
            controls={row['batch']:row['command'] for row in db.execute('SELECT batch,command FROM controls')}
        self.assertNotIn('global-batch',controls)
        self.assertEqual(controls.get('manual-batch'),'pause')
    def test_dead_mlabs_worker_pauses_batch_and_preserves_uncertain_and_pending_reels(self):
        bid='dead-worker-batch'
        with self.bridge.db() as db:
            db.execute(
                "INSERT INTO batches(id,account,handle,status) VALUES(?,?,?,?)",
                (bid,'account','@perfil','Confirmando canal Instagram Reels'),
            )
            db.executemany(
                "INSERT INTO items(id,batch,path,fingerprint,status) VALUES(?,?,?,?,?)",
                [
                    ('uncertain',bid,'uncertain.mp4','hash-1','Enviando confirmação'),
                    ('pending',bid,'pending.mp4','hash-2','Na fila'),
                    ('sent',bid,'sent.mp4','hash-3','Agendado na mLabs'),
                ],
            )
            db.execute('INSERT INTO runtime(batch,pid,account) VALUES(?,?,?)',(bid,987654,'account'))
        self.bridge.processes[bid]=object()
        with patch('wallace_mlabs.alive',return_value=False):
            with self.bridge.db() as db:self.bridge.cleanup_runtime(db)
        with self.bridge.db() as db:
            batch_status=db.execute('SELECT status FROM batches WHERE id=?',(bid,)).fetchone()[0]
            item_statuses={row['id']:row['status'] for row in db.execute('SELECT id,status FROM items WHERE batch=?',(bid,))}
            runtime_count=db.execute('SELECT count(*) FROM runtime WHERE batch=?',(bid,)).fetchone()[0]
        self.assertIn('Pausado:',batch_status)
        self.assertIn('confira o resultado',batch_status)
        self.assertEqual(item_statuses,{
            'uncertain':'Conferir resultado',
            'pending':'Na fila',
            'sent':'Agendado na mLabs',
        })
        self.assertEqual(runtime_count,0)
        self.assertNotIn(bid,self.bridge.processes)
    def test_variable_batch_size_and_repeat(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs[:4],self.times)
        with self.bridge.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM items WHERE batch=?',(bid,)).fetchone()[0],4)
        repeated=self.bridge.enqueue(self.profile,'account',self.jobs,self.times)
        with self.bridge.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM batches').fetchone()[0],2)
            self.assertEqual(db.execute('SELECT count(*) FROM items WHERE batch=?',(repeated,)).fetchone()[0],5)
        self.bridge.enqueue(self.profile,'other-account',self.jobs,self.times)
    def test_exact_caption_is_opt_in_and_persisted_for_worker(self):
        caption='静かな海🌙\nおやすみ #新しいアカウント'
        bid=self.bridge.enqueue(self.profile,'account',self.jobs[:1],self.times[:1],caption=caption,caption_exact=True)
        with self.bridge.db() as db:
            row=db.execute('SELECT caption,caption_exact FROM batches WHERE id=?',(bid,)).fetchone()
        self.assertEqual(row['caption'],caption)
        self.assertEqual(row['caption_exact'],1)
        ordinary=self.bridge.enqueue(self.profile,'account',self.jobs[1:2],self.times[1:2],caption='normal')
        with self.bridge.db() as db:
            self.assertEqual(db.execute('SELECT caption_exact FROM batches WHERE id=?',(ordinary,)).fetchone()[0],0)
    def test_japanese_schedule_respects_instagram_daily_cap(self):
        start=(datetime.now()+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
        slots=[(start+timedelta(minutes=48*index)).strftime('%Y-%m-%dT%H:%M') for index in range(30)]
        videos=[]
        for index in range(30):
            path=self.root/f'japanese-{index}.mp4'
            path.write_bytes(b'video')
            videos.append({'state':'Concluído','path':str(path)})
        with self.assertRaisesRegex(ValueError,'excede o limite de 25'):
            self.bridge.enqueue(self.profile,'account',videos,slots,mode='scheduled',
                                schedule_variant='japanese',network='instagram',daily_limit=30)
    def test_waiting_batch_starts_only_when_account_and_slot_are_free(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs,None,mode='now')
        other=self.bridge.enqueue(self.profile,'other-account',self.jobs,None,mode='now')
        with self.bridge.db() as db:db.execute("UPDATE batches SET status='Aguardando vaga' WHERE id IN (?,?)",(bid,other))
        self.assertEqual(self.bridge.max_parallel,4)
        full_capacity=[{'account':f'busy-account-{index}'} for index in range(4)]
        with patch.object(self.bridge,'start') as start,patch.object(self.bridge,'running_entries',return_value=full_capacity):
            self.bridge.dispatch_waiting()
            start.assert_not_called()
        with patch.object(self.bridge,'start') as start,patch.object(self.bridge,'running_entries',return_value=[{'account':'account'}]):
            self.bridge.dispatch_waiting()
            start.assert_called_once_with(other)
        with patch.object(self.bridge,'start') as start,patch.object(self.bridge,'running_entries',return_value=[]):
            self.bridge.dispatch_waiting()
            self.assertEqual(start.call_count,2)
            self.assertEqual({call.args[0] for call in start.call_args_list},{bid,other})
    def test_expired_social_access_pauses_queued_batch_without_launching_or_consuming_items(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs,None,mode='now')
        with self.bridge.db() as db:
            db.execute("UPDATE batches SET status='Aguardando vaga' WHERE id=?",(bid,))
            db.execute(
                "INSERT INTO access_state(account,status,message) VALUES(?, 'expired', ?)",
                ('account','Redes sociais conectadas expiradas na mLabs · reconecte a conta.'),
            )
        with patch('wallace_mlabs.subprocess.Popen') as launch:
            with self.assertRaisesRegex(ValueError,'Redes sociais conectadas expiradas'):
                self.bridge.start(bid)
            launch.assert_not_called()
        with self.bridge.db() as db:
            status=db.execute('SELECT status FROM batches WHERE id=?',(bid,)).fetchone()[0]
            item_statuses=[row[0] for row in db.execute('SELECT status FROM items WHERE batch=?',(bid,))]
        self.assertTrue(status.startswith('Pausado: Redes sociais conectadas expiradas'))
        self.assertEqual(item_statuses,['Na fila']*len(self.jobs))
    def test_expired_ten_reels_reschedule_only_pending_five_per_day(self):
        ten=[self.root/f'part-{i}.mp4' for i in range(10)]
        for path in ten:path.write_bytes(b'video')
        jobs=[dict(state='Concluído',path=str(path)) for path in ten]
        bid=self.bridge.enqueue(self.profile,'account',jobs,self.times)
        with self.bridge.db() as db:
            original=json.loads(db.execute('SELECT publish_at FROM batches WHERE id=?',(bid,)).fetchone()[0])
            old=[(datetime.now()-timedelta(days=2-i//5)).replace(hour=9+i%5,minute=0).strftime('%Y-%m-%dT%H:%M') for i in range(10)]
            db.execute('UPDATE batches SET publish_at=? WHERE id=?',(json.dumps(old),bid))
            first_two=[row[0] for row in db.execute('SELECT id FROM items WHERE batch=? ORDER BY rowid LIMIT 2',(bid,))]
            db.executemany("UPDATE items SET status='Agendado na mLabs' WHERE id=?",[(item,) for item in first_two])
            self.bridge.refresh_expired_schedule(db,bid)
            updated=json.loads(db.execute('SELECT publish_at FROM batches WHERE id=?',(bid,)).fetchone()[0])
        self.assertEqual(updated[:2],old[:2])
        self.assertEqual(len({slot[:10] for slot in updated[2:7]}),1)
        self.assertEqual(len({slot[:10] for slot in updated[7:]}),1)
        self.assertNotEqual(updated[2][:10],updated[7][:10])
        self.assertTrue(all(datetime.strptime(slot,'%Y-%m-%dT%H:%M')>datetime.now() for slot in updated[2:]))
        self.assertEqual([slot[11:] for slot in updated[2:]],[slot[11:] for slot in old[2:]])
        self.assertEqual(len(original),10)
    def test_resume_route_updates_expired_schedule_before_dispatch(self):
        app=create_app(self.root,token='resume-test')
        with app.editor.db() as db:
            db.execute('INSERT INTO profiles VALUES(?,?)',('p',json.dumps({'id':'p','handle':'@perfil'})))
        bid=app.mlabs.enqueue(self.profile,'p',self.jobs,self.times)
        past=(datetime.now()-timedelta(days=1)).strftime('%Y-%m-%dT09:00')
        with app.mlabs.db() as db:
            db.execute("UPDATE batches SET status='Pausado: horário expirou',publish_at=? WHERE id=?",
                       (json.dumps([past]*5),bid))
        client=app.test_client();client.get('/?launch=resume-test')
        with patch.object(app.mlabs,'ensure_calendar_fresh'), patch.object(app.mlabs,'start') as start:
            response=client.post('/api/mlabs/start',json={'batch':bid},headers={'X-Wallace-App':'1'})
            self.assertEqual(response.status_code,200,response.text)
            with app.mlabs.db() as db:
                row=db.execute('SELECT status,publish_at FROM batches WHERE id=?',(bid,)).fetchone()
            self.assertEqual(row['status'],'Aguardando vaga')
            self.assertGreater(datetime.strptime(json.loads(row['publish_at'])[0],'%Y-%m-%dT%H:%M'),datetime.now())
            start.assert_called_with(bid)
    def test_recovery_and_uncertainty_blocks_resume(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs,self.times)
        with self.bridge.db() as db:db.execute("UPDATE items SET status='Enviando'")
        recovered=Mlabs(self.root)
        with recovered.db() as db:self.assertEqual(db.execute('SELECT status FROM items').fetchone()[0],'Conferir resultado')
        with patch('wallace_mlabs.subprocess.Popen') as launch:
            with self.assertRaises(ValueError):recovered.start(bid)
            launch.assert_not_called()
    def test_accounts_never_expose_secrets(self):
        script=self.root/'bot.py';script.touch()
        (self.root/'accounts.json').write_text('{"accounts":[{"name":"Profile","email":"private","senha":"secret"}]}')
        with patch('wallace_mlabs.SCRIPT',script):
            record=self.bridge.accounts()[0]
            self.assertEqual(set(record),{'id','name'})
            self.assertNotIn('secret',str(record));self.assertNotIn('private',str(record))
    def test_editor_profile_owns_its_browser_session(self):
        bridge=Mlabs(self.root,lambda:[{'id':'p','handle':'@perfil'},{'id':'archived','handle':'@old','archived':True}])
        self.assertEqual(bridge.accounts(),[{'id':'p','name':'@perfil'}])
        self.assertEqual(bridge.binding('p'),'p')
        with self.assertRaises(ValueError):bridge.binding('archived')
    def test_invalid_schedule_is_not_queued(self):
        with self.assertRaises(ValueError):self.bridge.enqueue(self.profile,'account',self.jobs,[])
        with self.assertRaises(ValueError):self.bridge.enqueue(self.profile,'account',self.jobs,['2000-01-01T12:00']*5)
        with self.bridge.db() as db:self.assertEqual(db.execute('SELECT count(*) FROM batches').fetchone()[0],0)
    def test_publish_now_requires_no_date_or_time(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs,None,mode='now')
        with self.bridge.db() as db:
            row=db.execute('SELECT publish_mode,publish_at FROM batches WHERE id=?',(bid,)).fetchone()
            self.assertEqual(row['publish_mode'],'now')
            self.assertEqual(json.loads(row['publish_at']),[None]*5)
    def test_test_reels_batch_persists_mode_and_option_for_any_count(self):
        videos=[]
        for index in range(12):
            path=self.root/f'test-reel-{index}.mp4';path.write_bytes(f'test-{index}'.encode());videos.append(str(path))
        jobs=[dict(state='Concluído',path=path) for path in videos]
        bid=self.bridge.enqueue(self.profile,'account',jobs,[],mode='now',test_reels=True,test_reels_option='Automatico')
        with self.bridge.db() as db:
            row=db.execute('SELECT publish_mode,test_reels,test_reels_option,publish_at FROM batches WHERE id=?',(bid,)).fetchone()
            self.assertEqual((row['publish_mode'],row['test_reels'],row['test_reels_option']),('now',1,'Automatico'))
            self.assertEqual(len(json.loads(row['publish_at'])),12)
            self.assertIsNone(self.bridge.resumable_batch(db,'account',videos,'now','standard',test_reels=False))
            self.assertEqual(self.bridge.resumable_batch(db,'account',videos,'now','standard',test_reels=True,test_reels_option='Automatico'),bid)
    def test_test_reels_route_requires_manual_eligibility_and_skips_calendar(self):
        app=create_app(self.root,token='test-reels-test')
        profile=app.editor.save(dict(name='Meu perfil',handle='meuperfil',theme='white',headlines=['Frase']))
        paths=[]
        for index in range(7):
            path=self.root/f'reel-test-{index}.mp4';path.write_bytes(f'video-{index}'.encode());paths.append(str(path))
        client=app.test_client();client.get('/?launch=test-reels-test')
        headers={'X-Wallace-App':'1'}
        denied=client.post('/api/mlabs/send',json={
            'profile':profile['id'],'paths':paths,'mode':'test_reels','test_reels_option':'Manual',
        },headers=headers)
        self.assertEqual(denied.status_code,400)
        self.assertIn('Confirme primeiro',denied.json['error'])
        saved=client.post('/api/mlabs/test-reels-availability',json={'profile':profile['id'],'available':True},headers=headers)
        self.assertEqual(saved.status_code,200,saved.json)
        self.assertTrue(client.get(f"/api/mlabs/test-reels?profile={profile['id']}").json['available'])
        with patch.object(app.mlabs,'ensure_calendar_fresh') as sync,patch.object(app.mlabs,'dispatch_waiting'):
            response=client.post('/api/mlabs/send',json={
                'profile':profile['id'],'paths':paths,'mode':'test_reels','test_reels_option':'Automatico',
            },headers=headers)
        self.assertEqual(response.status_code,200,response.json)
        sync.assert_not_called()
        with app.mlabs.db() as db:
            batch=db.execute('SELECT publish_mode,test_reels,test_reels_option FROM batches').fetchone()
            self.assertEqual((batch['publish_mode'],batch['test_reels'],batch['test_reels_option']),('now',1,'Automatico'))
            self.assertEqual(db.execute('SELECT count(*) FROM items').fetchone()[0],7)
    def test_publication_screen_uses_editor_profiles_and_exact_folder(self):
        app=create_app(self.root,token='mlabs-test')
        with app.editor.db() as db:
            db.execute('INSERT INTO profiles VALUES(?,?)',('p',json.dumps({'id':'p','handle':'@perfil'})))
        client=app.test_client();client.get('/?launch=mlabs-test')
        accounts=client.get('/api/mlabs/state').json['accounts']
        self.assertEqual(accounts,[{'id':'p','name':'@perfil'}])
        response=client.post('/api/mlabs/scan',json={'folder':str(self.root)},headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.json['paths']),5)
    def test_free_distribution_can_publish_all_selected_reels_now(self):
        app=create_app(self.root,token='free-now-test')
        profile=app.editor.save(dict(name='Meu perfil',handle='meuperfil',theme='white',headlines=['Frase']))
        paths=[]
        for index in range(10):
            path=self.root/f'free-{index}.mp4';path.write_bytes(f'video-{index}'.encode());paths.append(str(path))
        client=app.test_client();client.get('/?launch=free-now-test')
        with patch.object(app.mlabs,'ensure_calendar_fresh') as sync,patch.object(app.mlabs,'dispatch_waiting'):
            response=client.post('/api/mlabs/send',json={
                'profile':profile['id'],'paths':paths,'mode':'now','publish_at':[],
                'schedule_variant':'free','now_count':len(paths),
            },headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.json)
        sync.assert_not_called()
        with app.mlabs.db() as db:
            batch=db.execute('SELECT id,publish_mode,schedule_variant FROM batches').fetchone()
            self.assertEqual((batch['publish_mode'],batch['schedule_variant']),('now','free'))
            self.assertEqual(db.execute('SELECT count(*) FROM items WHERE batch=?',(batch['id'],)).fetchone()[0],10)
    def test_single_raw_identity_profile_can_send_one_video_directly_to_mlabs(self):
        app=create_app(self.root,token='raw-mlabs-test')
        profile=app.editor.save(dict(
            name='Perfil sem template',handle='@perfilcru',platform='instagram',
            identity_mode='raw_clippers',phrase_enabled=False,headlines=[],watermark=False,
        ))
        video=self.root/'direct-raw.mp4';video.write_bytes(b'raw-video')
        client=app.test_client();client.get('/?launch=raw-mlabs-test')
        with patch.object(app.mlabs,'dispatch_waiting') as dispatch:
            response=client.post('/api/mlabs/send',json={
                'profile':profile['id'],'paths':[str(video)],'mode':'now',
            },headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.get_json())
        dispatch.assert_called_once()
        with app.mlabs.db() as db:
            batch=db.execute('SELECT account,handle,publish_mode FROM batches').fetchone()
            items=db.execute('SELECT path FROM items').fetchall()
        self.assertEqual((batch['account'],batch['handle'],batch['publish_mode']),
                         (profile['id'],'@perfilcru','now'))
        self.assertEqual([item['path'] for item in items],[str(video)])
    def test_immediate_publish_queues_while_studio_task_is_busy_then_dispatches(self):
        app=create_app(self.root,token='immediate-queue-while-busy')
        profile=app.editor.save(dict(name='Meu perfil',handle='meuperfil',theme='white',headlines=['Frase']))
        video=self.root/'publish-while-busy.mp4';video.write_bytes(b'video')
        client=app.test_client();client.get('/?launch=immediate-queue-while-busy')
        app.studio.busy=True
        with patch.object(app.mlabs,'start') as start:
            response=client.post('/api/mlabs/send',json={
                'profile':profile['id'],'paths':[str(video)],'mode':'now',
            },headers={'X-Wallace-App':'1'})
            self.assertEqual(response.status_code,200,response.json)
            start.assert_not_called()
            with app.mlabs.db() as db:
                batch=db.execute('SELECT id,status FROM batches').fetchone()
            self.assertEqual(batch['status'],'Aguardando vaga')

            app.studio.busy=False
            app.mlabs.dispatch_waiting()
            start.assert_called_once_with(batch['id'])
    def test_free_distribution_splits_any_chosen_now_count_from_scheduled_remainder(self):
        app=create_app(self.root,token='free-mixed-test')
        profile=app.editor.save(dict(name='Meu perfil',handle='meuperfil',theme='white',headlines=['Frase']))
        paths=[]
        for index in range(13):
            path=self.root/f'mixed-{index}.mp4';path.write_bytes(f'video-{index}'.encode());paths.append(str(path))
        publish_at=[(datetime.now()+timedelta(days=1,minutes=20+index*5)).strftime('%Y-%m-%dT%H:%M') for index in range(3)]
        client=app.test_client();client.get('/?launch=free-mixed-test')
        with patch.object(app.mlabs,'ensure_calendar_fresh'),patch.object(app.mlabs,'dispatch_waiting'):
            response=client.post('/api/mlabs/send',json={
                'profile':profile['id'],'paths':paths,'mode':'mixed','publish_at':publish_at,
                'schedule_variant':'free','now_count':10,
            },headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.json)
        with app.mlabs.db() as db:
            batches=db.execute('SELECT id,publish_mode,schedule_variant FROM batches ORDER BY rowid').fetchall()
            self.assertEqual([(row['publish_mode'],row['schedule_variant']) for row in batches],[('now','standard'),('scheduled','free')])
            counts=[db.execute('SELECT count(*) FROM items WHERE batch=?',(row['id'],)).fetchone()[0] for row in batches]
            self.assertEqual(counts,[10,3])
    def test_open_account_uses_saved_automation_chrome_session(self):
        app=create_app(self.root,token='open-test')
        profile=app.editor.save(dict(name='Meu perfil',handle='meuperfil',theme='white',headlines=['Frase']))
        browser=self.root/'chrome.exe';browser.touch()
        client=app.test_client();client.get('/?launch=open-test')
        with patch('wallace_mlabs.CHROME_CANDIDATES',(browser,)),patch('wallace_mlabs.subprocess.Popen') as launch:
            response=client.post('/api/mlabs/open-account',json={'profile':profile['id']},headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.text)
        args=launch.call_args.args[0]
        self.assertEqual(args[0],str(browser))
        self.assertIn('--user-data-dir='+str(self.root/'studio_mlabs'/('chrome_'+profile['id'])),args)
        self.assertEqual(args.count('--new-window'),1)
        self.assertEqual(args[-3:],[
            'https://publish.mlabs.io/',
            'https://login.live.com/',
            'https://www.instagram.com/',
        ])
        launch.assert_called_once()
    def test_auto_pipeline_rechecks_sending_batches_and_handles_missing_history(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs,None,mode='now')
        self.bridge.register_auto_pipeline('pipe',self.profile)
        self.bridge.update_auto_pipeline('pipe','Na fila mLabs','Aguardando.',[bid])
        with self.bridge.db() as db:db.execute("UPDATE batches SET status='Enviando lote' WHERE id=?",(bid,))
        state=next(row for row in self.bridge.auto_pipeline_state() if row['id']=='pipe')
        self.assertEqual(state['status'],'Enviando à mLabs')
        with self.bridge.db() as db:db.execute("UPDATE batches SET status='Concluído' WHERE id=?",(bid,))
        state=next(row for row in self.bridge.auto_pipeline_state() if row['id']=='pipe')
        self.assertEqual(state['status'],'Concluído')
        self.bridge.register_auto_pipeline('missing',self.profile)
        self.bridge.update_auto_pipeline('missing','Enviando à mLabs','Validando.',['deleted-batch'])
        state=next(row for row in self.bridge.auto_pipeline_state() if row['id']=='missing')
        self.assertEqual(state['status'],'Pausado')
        self.assertIn('Confira o resultado na mLabs',state['message'])

    def test_delete_and_clear_keep_batches_linked_to_active_auto_pipeline(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs,self.times,automation_id='pipe')
        self.bridge.register_auto_pipeline('pipe',self.profile)
        self.bridge.update_auto_pipeline('pipe','Na fila mLabs','Aguardando.',[bid])
        with self.bridge.db() as db:
            with self.assertRaisesRegex(ValueError,'fluxo automático'):
                self.bridge.delete_batch(db,bid)
            self.assertEqual(self.bridge.clear_activities(db),0)
            self.assertIsNotNone(db.execute('SELECT id FROM batches WHERE id=?',(bid,)).fetchone())

    def test_clear_can_remove_batches_after_auto_pipeline_finishes(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs,self.times,automation_id='pipe')
        self.bridge.register_auto_pipeline('pipe',self.profile)
        self.bridge.update_auto_pipeline('pipe','Concluído','Agendamentos confirmados.',[bid])
        with self.bridge.db() as db:
            self.assertEqual(self.bridge.clear_activities(db),1)
            self.assertIsNone(db.execute('SELECT id FROM batches WHERE id=?',(bid,)).fetchone())

    def test_multi_profile_plan_finishes_with_attention_when_linked_history_is_missing(self):
        app=create_app(self.root,token='multi-status-test')
        service=app.multi_batch
        pipeline='pipeline-missing'
        app.mlabs.register_auto_pipeline(pipeline,{'id':'p','handle':'@perfil'})
        app.mlabs.update_auto_pipeline(pipeline,'Na fila mLabs','Aguardando.',['deleted-batch'])
        config={'started':True,'days':1,'cadence':'standard'}
        row={'profile':'p','handle':'@perfil','query':'teste','status':'Pronto','included':True,
             'pipeline_id':pipeline,'selected_ids':[],'candidates':[],'planned_slots':[],'planned_days':[]}
        with service.db() as db:
            db.execute('INSERT INTO plans VALUES(?,?,?,?,?,?,?)',
                ('a'*32,'Processando downloads e edição',json.dumps(config),json.dumps([row]),'',
                 datetime.now().isoformat(timespec='seconds'),datetime.now().isoformat(timespec='seconds')))
        state=service.state('a'*32)
        self.assertEqual(state['status'],'Concluído com falhas')
        self.assertEqual(state['rows'][0]['pipeline_status'],'Pausado')

    def test_multi_profile_plan_uses_saved_terminal_status_when_pipeline_is_outside_recent_window(self):
        app=create_app(self.root,token='multi-status-window-test')
        service=app.multi_batch
        config={'started':True,'days':1,'cadence':'standard'}
        row={'profile':'p','handle':'@perfil','query':'teste','status':'Pronto','included':True,
             'pipeline_id':'older-pipeline','pipeline_status':'Pausado','selected_ids':[],
             'candidates':[],'planned_slots':[],'planned_days':[]}
        with service.db() as db:
            db.execute('INSERT INTO plans VALUES(?,?,?,?,?,?,?)',
                ('b'*32,'Processando downloads e edição',json.dumps(config),json.dumps([row]),'',
                 datetime.now().isoformat(timespec='seconds'),datetime.now().isoformat(timespec='seconds')))
        with patch.object(app.mlabs,'auto_pipeline_state',return_value=[]):
            state=service.state('b'*32)
        self.assertEqual(state['status'],'Concluído com falhas')
        self.assertEqual(state['rows'][0]['pipeline_status'],'Pausado')

    def test_multi_profile_plan_reads_its_pipeline_after_twenty_newer_jobs(self):
        app=create_app(self.root,token='multi-history-test')
        service=app.multi_batch
        app.mlabs.register_auto_pipeline('older-pipeline',{'id':'p','handle':'@perfil'})
        app.mlabs.update_auto_pipeline('older-pipeline','Concluído','Confirmado pela mLabs.')
        for index in range(25):
            app.mlabs.register_auto_pipeline(f'newer-{index}',{'id':'p','handle':'@perfil'})
        config={'started':True,'days':1,'cadence':'standard'}
        row={'profile':'p','handle':'@perfil','query':'teste','status':'Pronto','included':True,
             'pipeline_id':'older-pipeline','selected_ids':['video-1'],'candidates':[],
             'planned_slots':[],'planned_days':[]}
        now=datetime.now().isoformat(timespec='seconds')
        with service.db() as db:
            db.execute('INSERT INTO plans VALUES(?,?,?,?,?,?,?)',
                ('c'*32,'Processando downloads e edição',json.dumps(config),json.dumps([row]),'',now,now))
        state=service.state('c'*32)
        self.assertEqual(state['status'],'Concluído')
        self.assertEqual(state['rows'][0]['pipeline_message'],'Confirmado pela mLabs.')
        history=service.list_plans()
        self.assertEqual(history[0]['videos'],1)
        self.assertEqual(history[0]['handles'],['@perfil'])
        client=app.test_client()
        client.set_cookie('wallace_session','multi-history-test')
        response=client.get('/api/multi-batch')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json['plans'][0]['id'],'c'*32)

    def test_interrupted_plan_does_not_keep_planning_after_restart(self):
        app=create_app(self.root,token='multi-restart-test')
        service=app.multi_batch
        now=datetime.now().isoformat(timespec='seconds')
        row={'profile':'p','handle':'@perfil','query':'teste','status':'Buscando vídeos',
             'selected_ids':[],'candidates':[],'planned_slots':[],'planned_days':[]}
        with service.db() as db:
            db.execute('INSERT INTO plans VALUES(?,?,?,?,?,?,?)',
                ('d'*32,'Planejando',json.dumps({'started':False}),json.dumps([row]),'',now,now))
        restarted=create_app(self.root,token='multi-restart-test-2').multi_batch
        state=restarted.state('d'*32)
        self.assertEqual(state['status'],'Falhou')
        self.assertIn('reinício',state['rows'][0]['message'])

    def test_restart_pauses_profile_not_yet_enqueued(self):
        app=create_app(self.root,token='multi-enqueue-test')
        service=app.multi_batch
        now=datetime.now().isoformat(timespec='seconds')
        row={'profile':'p','handle':'@perfil','query':'teste','status':'Pronto','included':True,
             'pipeline_status':'Iniciando','selected_ids':['video-1'],'candidates':[],
             'planned_slots':[],'planned_days':[]}
        with service.db() as db:
            db.execute('INSERT INTO plans VALUES(?,?,?,?,?,?,?)',
                ('e'*32,'Processando downloads e edição',json.dumps({'started':True}),json.dumps([row]),'',now,now))
        restarted=create_app(self.root,token='multi-enqueue-test-2').multi_batch
        state=restarted.state('e'*32)
        self.assertEqual(state['status'],'Concluído com falhas')
        self.assertEqual(state['rows'][0]['pipeline_status'],'Pausado')
        self.assertIn('antes de colocar',state['rows'][0]['pipeline_message'])

    def test_running_worker_is_preserved(self):
        bid=self.bridge.enqueue(self.profile,'account',self.jobs,self.times)
        with self.bridge.db() as db:
            db.execute("UPDATE batches SET status='Enviando lote'")
            db.execute('INSERT INTO runtime VALUES(?,?,?)',(bid,123,'account'))
        with patch('wallace_mlabs.alive',return_value=True):
            recovered=Mlabs(self.root)
            with recovered.db() as db:self.assertEqual(db.execute('SELECT status FROM batches').fetchone()[0],'Enviando lote')
            with self.assertRaises(ValueError):recovered.start(bid)
