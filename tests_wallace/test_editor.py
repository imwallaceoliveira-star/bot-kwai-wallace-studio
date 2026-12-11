import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from io import BytesIO
from PIL import Image, ImageChops
from wallace_editor import (Editor, crop_settings, executable, overlay, probe,
                            _stage_browser_profile, _commit_browser_profile,
                            _rollback_browser_profile)
from wallace_core import Cancelled
from wallace_web import create_app
from wallace_apify import payload, parse, search

class EditorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.editor=Editor(self.root)
        self.profile=self.editor.save(dict(name='Meu perfil',handle='meuperfil',theme='white',headlines=['Primeira frase']))
        self.cancel=threading.Event()
    def tearDown(self): self.tmp.cleanup()
    def fake_render(self,p,source,crop,headline,target,cancel,preview=False):
        if source.get('fail'): raise ValueError('Falha simulada')
        Path(target).write_bytes(b'video')
    def item(self,sid):
        self.editor.sources[sid]=dict(id=sid,name=sid+'.mp4',duration=1)
        return dict(id=sid,crop=crop_settings({}))
    def test_counter_persists_at_ten_reexport_and_failure(self):
        items=[self.item(str(i)) for i in range(11)]
        with patch.object(self.editor,'render',side_effect=self.fake_render),patch('wallace_editor.probe',return_value=dict(width=1080,height=1920,duration=1)):
            self.editor.export(self.profile,items[:6],self.root/'out',self.cancel)
            self.assertEqual(Editor(self.root).profile(self.profile['id'])['count'],6)
            self.editor.export(self.profile,items[6:10],self.root/'out',self.cancel)
            self.assertEqual(self.editor.headline(self.profile,'10'),('Primeira frase',False))
            self.editor.sources['10']['fail']=True
            self.editor.export(self.profile,[items[10]],self.root/'out',self.cancel)
            self.assertEqual(self.editor.profile(self.profile['id'])['count'],10)
            self.editor.sources['10']['fail']=False
            self.editor.export(self.profile,[items[10],items[0]],self.root/'out',self.cancel)
            self.assertEqual(self.editor.profile(self.profile['id'])['count'],11)
            self.assertEqual(self.editor.jobs[1]['headline'],'Primeira frase')
            other=self.editor.save(dict(name='Outro',handle='outro',theme='black',headlines=['Outra frase']))
            self.assertEqual(self.editor.headline(other,'0'),('Outra frase',False))
    def test_cancel_does_not_count(self):
        item=self.item('cancel'); self.cancel.set()
        self.editor.export(self.profile,[item],self.root/'out',self.cancel)
        self.assertEqual(self.editor.profile(self.profile['id'])['count'],0)
        self.assertEqual(self.editor.jobs[0]['state'],'Cancelado')

    def test_global_pause_preserves_queued_exports_until_resume(self):
        item=self.item('queued')
        with patch.object(self.editor,'_start_next_export_locked'):
            queue_id=self.editor.start_export(self.profile,[item],self.root/'out')
            self.assertEqual(self.editor.pause_tasks(),1)
            self.assertEqual(self.editor.queue_state()[0]['status'],'Pausado')
            self.editor.resume_tasks()
            self.assertEqual(self.editor.queue_state()[0]['status'],'Na fila')
        self.assertTrue(queue_id)
    def test_restart_preserves_queued_exports_for_startup(self):
        item=self.item('restart-queued')
        with patch.object(self.editor,'_start_next_export_locked'):
            queue_id=self.editor.start_export(self.profile,[item],self.root/'out')
            self.assertEqual(self.editor.queue_state()[0]['status'],'Na fila')
            queued,active=self.editor.stop_for_restart()
        self.assertEqual((queued,active),(1,0))
        row=self.editor.queue_state()[0]
        self.assertEqual(row['id'],queue_id)
        self.assertEqual(row['status'],'Na fila')
        with self.editor.db() as db:
            saved=db.execute('SELECT payload FROM render_queue WHERE id=?',(queue_id,)).fetchone()
        self.assertIn('restart-queued',saved[0])
    def test_editor_activity_and_queue_detail_support_named_sqlite_rows(self):
        app=create_app(self.root,'testtoken')
        client=app.test_client()
        client.get('/?launch=testtoken')
        queue_id='a'*32
        payload=json.dumps({'items':[{'id':'sample-video'}]})
        with app.editor.db() as db:
            db.execute(
                'INSERT INTO render_queue(id,profile,handle,payload,status,results,created) VALUES(?,?,?,?,?,?,?)',
                (queue_id,self.profile['id'],'@meuperfil',payload,'Concluído','[]',1.0),
            )
            saved=db.execute('SELECT id FROM render_queue WHERE id=?',(queue_id,)).fetchone()
            self.assertEqual(saved['id'],queue_id)

        activity=client.get('/api/editor/activity')
        self.assertEqual(activity.status_code,200,activity.get_data(as_text=True))
        row=next(item for item in activity.json['render_queue'] if item['id']==queue_id)
        self.assertEqual(row['status'],'Concluído')
        self.assertEqual(row['count'],1)

        detail=client.get(f'/api/editor/queue/{queue_id}')
        self.assertEqual(detail.status_code,200,detail.get_data(as_text=True))
        self.assertEqual(detail.json['id'],queue_id)
        self.assertEqual(detail.json['handle'],'@meuperfil')
    def test_export_runs_beside_studio_work_with_snapshot(self):
        app=create_app(self.root,'testtoken')
        client=app.test_client(); client.get('/?launch=testtoken')
        editor=app.editor
        item=dict(id='next',crop=crop_settings({}),headline='')
        editor.sources['next']=dict(id='next',name='next.mp4',duration=1)
        entered=threading.Event(); release=threading.Event(); seen=[]
        def render(profile,source,crop,headline,target,cancel,preview=False):
            entered.set()
            self.assertTrue(release.wait(5))
            seen.append((profile['id'],source['name']))
            Path(target).write_bytes(b'video')
        with patch.object(editor,'render',side_effect=render),patch('wallace_editor.probe',return_value=dict(width=1080,height=1920,duration=1)):
            response=client.post('/api/editor/export',json=dict(profile=self.profile['id'],items=[item],base=str(self.root),name='out'),headers={'X-Wallace-App':'1'})
            self.assertEqual(response.status_code,200,response.text)
            self.assertTrue(entered.wait(5))
            self.assertFalse(app.studio.busy)
            state=client.get('/api/editor/state').json
            self.assertTrue(state['export_busy'])
            self.assertEqual(state['jobs_profile'],self.profile['id'])
            editor.sources['next']['name']='changed.mp4'
            finished=threading.Event()
            app.studio.start('Preparando próximo lote',finished.set)
            self.assertTrue(finished.wait(5))
            release.set()
            for _ in range(100):
                if not editor.export_busy:break
                threading.Event().wait(.01)
            self.assertFalse(editor.export_busy)
            self.assertEqual(seen,[(self.profile['id'],'next.mp4')])
            self.assertEqual(editor.jobs[0]['state'],'Concluído')
    def test_render_queue_runs_two_profiles_in_parallel_with_isolated_snapshots(self):
        first=self.item('first')
        second=self.item('second')
        third=self.item('third')
        other=self.editor.save(dict(name='Outro',handle='outro',theme='black',headlines=['Outra frase']))
        third_profile=self.editor.save(dict(name='Terceiro',handle='terceiro',theme='white',headlines=['Terceira frase']))
        two_entered=threading.Event();release=threading.Event();seen=[];state_lock=threading.Lock();running=0;peak=0
        def render(profile,source,crop,headline,target,cancel,preview=False):
            nonlocal running,peak
            with state_lock:
                running+=1;peak=max(peak,running)
                if running>=2:two_entered.set()
            try:
                if source['id'] in ('first','second'):
                    self.assertTrue(release.wait(5))
                with state_lock:seen.append((profile['id'],source['name']))
                Path(target).write_bytes(b'video')
            finally:
                with state_lock:running-=1
        with patch.object(self.editor,'render',side_effect=render),patch('wallace_editor.probe',return_value=dict(width=1080,height=1920,duration=1)):
            self.editor.start_export(self.profile,[first],self.root/'first-out')
            self.editor.start_export(other,[second],self.root/'second-out')
            self.editor.start_export(third_profile,[third],self.root/'third-out')
            self.assertTrue(two_entered.wait(5),'Dois lotes deveriam renderizar simultaneamente')
            self.editor.sources['second']['name']='renamed.mp4'
            active=[q for q in self.editor.queue_state() if q['status']=='Renderizando']
            waiting=[q for q in self.editor.queue_state() if q['status']=='Na fila']
            self.assertEqual(len(active),2)
            self.assertEqual(len(waiting),1)
            self.assertEqual({j['state'] for q in active for j in q['jobs']},{'Renderizando'})
            self.assertTrue(all(q['completed']==0 for q in active))
            release.set()
            for _ in range(200):
                if not self.editor.export_busy and all(q['status']=='Concluído' for q in self.editor.queue_state()):break
                threading.Event().wait(.01)
            with self.editor.lock:pass
            self.assertEqual(set(seen),{(self.profile['id'],'first.mp4'),(other['id'],'second.mp4'),(third_profile['id'],'third.mp4')})
            self.assertEqual(peak,2)
            self.assertTrue(all(q['status']=='Concluído' for q in self.editor.queue_state()))
    def test_invalid_crop_and_headline(self):
        for n in (float('nan'),float('inf'),-1,46):
            with self.assertRaises(ValueError): crop_settings({'top':n})
        with self.assertRaises(ValueError): self.editor.save(dict(name='N',handle='h',headlines=['X'*281],theme='white'))

    def test_headline_bulk_persists_undoes_without_identity_loss_and_exports_mp4(self):
        app=create_app(self.root,'headline-bulk-test')
        client=app.test_client();client.get('/?launch=headline-bulk-test')
        editor=app.editor
        first=editor.save({**editor.profile(self.profile['id']),
                           'headlines':['Você não acredita porque isso está muito melhor']})
        second=editor.save(dict(name='Segundo perfil',handle='segundo',theme='black',
                                headlines=['Ninguém acredita que você está vendo essa história agora'],
                                reel_style='viral_header',verified=True,watermark=False,
                                viral_header_settings={'headline_color':'#00ff00','headline_size':49}))
        identity_avatar=editor.root/'identidade-primeiro-perfil.png'
        Image.new('RGB',(120,120),(224,92,48)).save(identity_avatar)
        with editor.db() as db:
            stored=json.loads(db.execute('SELECT data FROM profiles WHERE id=?',(first['id'],)).fetchone()[0])
            stored['avatar']=identity_avatar.name
            db.execute('UPDATE profiles SET data=? WHERE id=?',(json.dumps(stored,ensure_ascii=False),first['id']))
        first=editor.profile(first['id'])
        identity_keys=('id','name','handle','platform','identity_mode','avatar','template',
                       'background','verified','watermark','identity_logo_scale',
                       'identity_name_scale','identity_handle_scale','identity_verified_scale')
        identity_before={profile['id']:{key:profile.get(key) for key in identity_keys}
                         for profile in (first,second)}
        request={
            'profile_ids':[first['id'],second['id']],
            'transform_informal':True,
            'length_limits':{first['id']:60,second['id']:80},
            'visual_patch':{
                'reel_style':'viral_header','theme':'black',
                'background_start':'#101010','background_end':'#242424',
                'viral_header_settings':{'font_family':'inter','headline_size':64,
                                         'headline_color':'#ff0000','headline_x':12,
                                         'headline_y':420},
            },
        }
        preview=client.post('/api/editor/headlines-bulk/preview',json=request,
                            headers={'X-Wallace-App':'1'})
        self.assertEqual(preview.status_code,200,preview.json)
        self.assertEqual(len(preview.json['plans']),2)
        self.assertNotEqual(preview.json['plans'][0]['headline'],preview.json['plans'][0]['original_headline'])
        self.assertEqual(preview.json['plans'][0]['profile_after']['headline_length_limit'],60)
        self.assertEqual(preview.json['plans'][1]['profile_after']['viral_header_settings']['headline_size'],64)

        applied=client.post('/api/editor/headlines-bulk/apply',json=request,
                            headers={'X-Wallace-App':'1'})
        self.assertEqual(applied.status_code,200,applied.json)
        self.assertEqual(applied.json['updated'],2)
        reloaded=Editor(self.root)
        updated={profile['id']:reloaded.profile(profile['id']) for profile in (first,second)}
        self.assertNotEqual(updated[first['id']]['headlines'],first['headlines'])
        self.assertEqual(updated[first['id']]['headline_length_limit'],60)
        self.assertEqual(updated[second['id']]['headline_length_limit'],80)
        self.assertEqual(updated[second['id']]['viral_header_settings']['headline_color'],'#ff0000')
        for pid,profile in updated.items():
            self.assertEqual({key:profile.get(key) for key in identity_keys},identity_before[pid])
        self.assertEqual(len(client.get('/api/editor/headlines-bulk/history').json['history']),1)

        # The saved bulk profile is consumed by the real export path, not only the preview UI.
        source=self.root/'headline-bulk-source.mp4'
        subprocess.run([executable('ffmpeg'),'-v','error','-y','-f','lavfi','-i',
                        'color=c=blue:s=320x568:r=24:d=0.6','-c:v','libx264','-pix_fmt','yuv420p',
                        str(source)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        reloaded.add([str(source)],threading.Event(),quick=True)
        source_id=next(iter(reloaded.sources))
        export_item={'id':source_id,'crop':crop_settings({})}
        reloaded.export(updated[first['id']],[export_item],self.root/'headline-bulk-output',threading.Event())
        self.assertEqual(reloaded.jobs[0]['state'],'Concluído',reloaded.jobs[0])
        output=Path(reloaded.jobs[0]['path'])
        self.assertTrue(output.is_file())
        self.assertEqual(probe(output)['height'],1920)
        self.assertEqual(reloaded.jobs[0]['headline'],updated[first['id']]['headlines'][0])

        # Undo only the bulk-edited fields, retaining an identity edit made afterwards.
        identity_edit=dict(updated[second['id']],name='Nome atualizado fora da operação')
        editor.save(identity_edit)
        history_id=client.get('/api/editor/headlines-bulk/history').json['history'][0]['id']
        undone=client.post('/api/editor/headlines-bulk/undo',json={'id':history_id},
                           headers={'X-Wallace-App':'1'})
        self.assertEqual(undone.status_code,200,undone.json)
        restored=editor.profile(second['id'])
        self.assertEqual(restored['headlines'],second['headlines'])
        self.assertEqual(restored['viral_header_settings'],second['viral_header_settings'])
        self.assertEqual(restored['name'],'Nome atualizado fora da operação')
        self.assertIsNone(restored['headline_length_limit'])
        self.assertTrue(client.get('/api/editor/headlines-bulk/history').json['history'][0]['undone'])

    def test_real_render_audio_dimensions_crop_and_untouched_original(self):
        source=self.root/'source.mp4'
        subprocess.run([executable('ffmpeg'),'-v','error','-y','-f','lavfi','-i','testsrc2=size=320x240:rate=30','-f','lavfi','-i','sine=frequency=440:sample_rate=44100','-t','0.5','-c:v','libx264','-c:a','aac',str(source)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        digest=hashlib.sha256(source.read_bytes()).hexdigest()
        self.editor.add([str(source)],self.cancel)
        item=dict(id=digest,crop=crop_settings(dict(left=10,top=15,fit='cover',x=20)))
        self.editor.export(self.profile,[item],self.root/'out',self.cancel)
        self.assertEqual(self.editor.jobs[0]['state'],'Concluído',self.editor.jobs)
        result=Path(self.editor.jobs[0]['path']); self.assertEqual(probe(result)['height'],1920)
        streams=json.loads(subprocess.check_output([executable('ffprobe'),'-v','error','-show_streams','-of','json',str(result)],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)))['streams']
        self.assertTrue(any(s['codec_type']=='audio' for s in streams))
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),digest)
        self.profile['theme']='black'
        self.editor.render(self.profile,self.editor.sources[digest],item['crop'],'Primeira frase',self.root/'preview.jpg',self.cancel,True)
        from PIL import Image
        with Image.open(self.root/'preview.jpg') as im:
            self.assertEqual(im.size,(360,640)); self.assertLess(sum(im.getpixel((2,2))),60)
    def test_editor_auth_and_provider_token_not_returned(self):
        app=create_app(self.root,'testtoken'); client=app.test_client()
        self.assertEqual(client.get('/api/editor/state').status_code,403)
        client.get('/?launch=testtoken')
        r=client.post('/api/provider',json={'token':'secret-test-token','budget':.2,'limit':30},headers={'X-Wallace-App':'1'})
        self.assertEqual(r.status_code,400)
        self.assertNotIn('secret-test-token',client.get('/api/state').text)
        self.assertEqual(client.post('/api/editor/profile',json={}).status_code,403)

class FooterSubtitleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.editor=Editor(self.root)
        self.profile=self.editor.save(dict(name='Perfil teste',handle='perfilteste',theme='black',headlines=['Headline que permanece']))

    def tearDown(self): self.tmp.cleanup()

    def make_video(self):
        source=self.root/'vertical.mp4'
        subprocess.run([executable('ffmpeg'),'-v','error','-y','-f','lavfi','-i','color=c=black:s=320x568:r=24:d=0.8','-f','lavfi','-i','sine=frequency=440:sample_rate=44100','-shortest','-c:v','libx264','-c:a','aac',str(source)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.editor.add([str(source)],threading.Event())
        return source,next(iter(self.editor.sources))

    def assert_bright_text(self, image, box, threshold=175):
        from PIL import ImageOps
        crop=ImageOps.grayscale(image.crop(box))
        mask=crop.point(lambda pixel:255 if pixel>threshold else 0)
        self.assertIsNotNone(mask.getbbox())
        return mask.getbbox()

    def test_defaults_persist_and_old_profiles_keep_subtitle_disabled(self):
        self.assertFalse(self.profile['footer_subtitle_enabled'])
        self.assertEqual(self.profile['footer_subtitle_text'],'Assista completo no link da bio')
        self.assertEqual(self.profile['footer_subtitle_size'],'small')
        self.assertEqual(self.profile['footer_subtitle_offset_y'],0)
        self.assertEqual(self.profile['footer_subtitle_align'],'left')
        legacy=dict(self.profile); legacy.pop('footer_subtitle_enabled');legacy.pop('footer_subtitle_text');legacy.pop('footer_subtitle_size');legacy.pop('footer_subtitle_offset_y');legacy.pop('footer_subtitle_align')
        self.assertIsNone(ImageChops.difference(overlay(legacy,'Headline que permanece'),overlay(self.profile,'Headline que permanece')).getbbox())
        updated=self.editor.save({**self.profile,'footer_subtitle_enabled':True,'footer_subtitle_text':'Episódio completo no link da bio','footer_subtitle_size':'medium','footer_subtitle_offset_y':45,'footer_subtitle_align':'center'})
        reloaded=Editor(self.root).profile(updated['id'])
        self.assertEqual((reloaded['footer_subtitle_enabled'],reloaded['footer_subtitle_text'],reloaded['footer_subtitle_size'],reloaded['footer_subtitle_offset_y'],reloaded['footer_subtitle_align']),(True,'Episódio completo no link da bio','medium',45,'center'))

    def test_footer_settings_validation(self):
        for overrides in (
            {'footer_subtitle_size':'large'},
            {'footer_subtitle_align':'right'},
            {'footer_subtitle_offset_y':101},
            {'footer_subtitle_text':'x'*121},
            {'footer_subtitle_enabled':True,'footer_subtitle_text':''},
        ):
            with self.subTest(overrides=overrides),self.assertRaises(ValueError):
                self.editor.save({**self.profile,**overrides})

    def test_live_preview_uses_unsaved_footer_settings_and_same_composition(self):
        app=create_app(self.root,'previewtoken');client=app.test_client();client.get('/?launch=previewtoken')
        editor=app.editor
        profile=editor.save(dict(name='Perfil teste',handle='perfilteste',theme='black',headlines=['Headline que permanece']))
        source=self.root/'preview.mp4'
        subprocess.run([executable('ffmpeg'),'-v','error','-y','-f','lavfi','-i','color=c=black:s=320x568:r=24:d=0.8','-c:v','libx264',str(source)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        stat=source.stat();sid='preview-source'
        editor.sources[sid]=dict(id=sid,name=source.name,path=str(source),size=stat.st_size,modified=stat.st_mtime_ns,duration=.8,start=0)
        draft={**profile,'footer_subtitle_enabled':True,'footer_subtitle_text':'Assista completo no link da bio','footer_subtitle_size':'small','footer_subtitle_offset_y':0,'footer_subtitle_align':'left'}
        request_body={'profile':profile['id'],'profile_draft':draft,'items':[{'id':sid,'crop':crop_settings({'fit':'cover'}),'headline':''}]}
        response=client.post('/api/editor/preview',json=request_body,headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.get_json(silent=True))
        with Image.open(BytesIO(response.data)) as preview:
            self.assertEqual(preview.size,(360,640))
            first_box=self.assert_bright_text(preview,(0,388,360,505))
        request_body['profile_draft']={**draft,'footer_subtitle_text':'Episódio completo no link da bio','footer_subtitle_size':'medium','footer_subtitle_offset_y':100,'footer_subtitle_align':'center'}
        changed=client.post('/api/editor/preview',json=request_body,headers={'X-Wallace-App':'1'})
        self.assertEqual(changed.status_code,200,changed.get_json(silent=True))
        with Image.open(BytesIO(changed.data)) as preview:
            changed_box=self.assert_bright_text(preview,(0,388,360,505))
            self.assertGreater(changed_box[1],first_box[1]+45)

    def test_final_mp4_contains_subtitle_and_keeps_existing_overlays_and_audio(self):
        source,sid=self.make_video()
        profile=self.editor.save({**self.profile,'footer_subtitle_enabled':True,'footer_subtitle_text':'Assista completo no link da bio','footer_subtitle_size':'small','footer_subtitle_offset_y':0,'footer_subtitle_align':'left'})
        original_hash=hashlib.sha256(source.read_bytes()).hexdigest()
        item={'id':sid,'crop':crop_settings({'fit':'cover'}),'headline':''}
        preview_path=self.root/'preview.jpg'
        self.editor.render(profile,self.editor.sources[sid],item['crop'],'Headline que permanece',preview_path,threading.Event(),True)
        self.editor.export(profile,[item],self.root/'exportado',threading.Event())
        self.assertEqual(self.editor.jobs[0]['state'],'Concluído',self.editor.jobs[0])
        result=Path(self.editor.jobs[0]['path'])
        streams=json.loads(subprocess.check_output([executable('ffprobe'),'-v','error','-show_streams','-of','json',str(result)],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)))['streams']
        self.assertTrue(any(stream['codec_type']=='audio' for stream in streams))
        self.assertEqual((probe(result)['width'],probe(result)['height']),(1080,1920))
        frame=self.root/'render-frame.png'
        subprocess.run([executable('ffmpeg'),'-v','error','-y','-ss','0.2','-i',str(result),'-frames:v','1','-update','1',str(frame)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        with Image.open(preview_path) as editor_preview,Image.open(frame) as rendered:
            self.assert_bright_text(rendered,(0,1170,1080,1500))
            self.assert_bright_text(rendered,(70,390,1010,540))
            self.assert_bright_text(rendered,(700,1100,1070,1170),threshold=100)
            preview_box=self.assert_bright_text(editor_preview,(0,388,360,505))
            final_box=self.assert_bright_text(rendered.resize((360,640),Image.Resampling.LANCZOS),(0,388,360,505))
            self.assertLessEqual(max(abs(a-b) for a,b in zip(preview_box,final_box)),3)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),original_hash)

    def test_primary_transfer_status_detects_exact_profile_without_duplicates(self):
        app=create_app(self.root,'transfer-status-test');client=app.test_client();client.get('/?launch=transfer-status-test')
        with patch('wallace_editor._primary_instance_request',return_value={'profiles':[]}) as request_primary:
            response=client.get('/api/editor/primary-transfer-status?profile='+self.profile['id'])
            self.assertEqual(response.status_code,200,response.get_json())
            self.assertEqual(response.get_json()['state'],'ready')
            request_primary.assert_called_once_with('GET','/api/editor/catalog')
        primary_copy={**self.profile,'archived':False}
        with patch('wallace_editor._primary_instance_request',return_value={'profiles':[primary_copy]}):
            response=client.get('/api/editor/primary-transfer-status?profile='+self.profile['id'])
        self.assertEqual(response.get_json()['state'],'exists')
        self.assertEqual(response.get_json()['target_handle'],self.profile['handle'])

    def test_send_to_primary_archives_only_after_successful_copy(self):
        app=create_app(self.root,'transfer-send-test');client=app.test_client();client.get('/?launch=transfer-send-test')
        calls=[]
        def primary(method,route,payload=None,upload=None):
            calls.append((method,route,payload,upload))
            if route=='/api/editor/catalog':return {'profiles':[]}
            return {'ok':True}
        with patch('wallace_editor._primary_instance_request',side_effect=primary):
            response=client.post('/api/editor/send-to-primary',json={'profile':self.profile['id']},headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertTrue(response.get_json()['requires_mlabs_validation'])
        self.assertTrue(app.editor.profile(self.profile['id'])['archived'])
        profile_write=next(call for call in calls if call[1]=='/api/editor/profile')
        self.assertEqual(profile_write[2]['handle'],self.profile['handle'])
        self.assertEqual(profile_write[2]['bio'],self.profile['bio'])

    def test_send_to_primary_does_not_archive_or_duplicate_existing_profile(self):
        app=create_app(self.root,'transfer-duplicate-test');client=app.test_client();client.get('/?launch=transfer-duplicate-test')
        with patch('wallace_editor._primary_instance_request',return_value={'profiles':[self.profile.copy()]}) as primary:
            response=client.post('/api/editor/send-to-primary',json={'profile':self.profile['id']},headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,400,response.get_json())
        self.assertFalse(app.editor.profile(self.profile['id'])['archived'])
        self.assertEqual(primary.call_count,1)

    def test_browser_profile_copy_keeps_backup_and_activates_cookies(self):
        source=self.root/'source'/'chrome_profile';destination=self.root/'primary'/'studio_mlabs'/'chrome_profile'
        source.mkdir(parents=True);destination.mkdir(parents=True)
        (source/'Local State').write_text('source profile',encoding='utf-8')
        cookies=source/'Default'/'Network'/'Cookies';cookies.parent.mkdir(parents=True);cookies.write_bytes(b'session-cookie-test')
        (destination/'Local State').write_text('previous profile',encoding='utf-8')
        with patch('wallace_editor._chrome_profile_in_use',return_value=False):
            plan=_stage_browser_profile(source,destination)
            backup=_commit_browser_profile(plan)
        self.assertEqual((destination/'Default'/'Network'/'Cookies').read_bytes(),b'session-cookie-test')
        self.assertTrue(backup)
        self.assertTrue((Path(backup)/'Local State').is_file())
        self.assertEqual((Path(backup)/'Local State').read_text(encoding='utf-8'),'previous profile')

    def test_browser_profile_copy_refuses_open_chrome_session(self):
        source=self.root/'source'/'chrome_profile';destination=self.root/'primary'/'studio_mlabs'/'chrome_profile'
        source.mkdir(parents=True);(source/'Local State').write_text('source',encoding='utf-8')
        command=f'chrome.exe --user-data-dir="{source}"'
        with patch('wallace_editor._chrome_user_data_dirs',return_value=[command]):
            with self.assertRaisesRegex(ValueError,'Feche as janelas Chrome'):
                _stage_browser_profile(source,destination)
        self.assertFalse(destination.exists())

    def test_profile_transfer_includes_saved_browser_session_before_archiving(self):
        app=create_app(self.root,'transfer-profile-session-test');client=app.test_client();client.get('/?launch=transfer-profile-session-test')
        source=Path(app.mlabs.root)/('chrome_'+self.profile['id']);source.mkdir(parents=True)
        (source/'Local State').write_text('saved browser state',encoding='utf-8')
        (source/'Default'/'Network').mkdir(parents=True)
        (source/'Default'/'Network'/'Cookies').write_bytes(b'cookie database')
        primary_root=self.root/'primary';target=primary_root/'studio_mlabs'/('chrome_'+self.profile['id'])
        calls=[]
        def primary(method,route,payload=None,upload=None):
            calls.append((method,route,payload,upload))
            if route=='/api/editor/catalog':return {'profiles':[]}
            return {'ok':True}
        with patch('wallace_editor._primary_instance_request',side_effect=primary), \
             patch('wallace_editor._primary_data_root',return_value=primary_root), \
             patch('wallace_editor._chrome_profile_in_use',return_value=False):
            response=client.post('/api/editor/send-to-primary',json={'profile':self.profile['id']},headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertTrue(response.get_json()['browser_session_copied'])
        self.assertEqual((target/'Default'/'Network'/'Cookies').read_bytes(),b'cookie database')
        self.assertTrue(app.editor.profile(self.profile['id'])['archived'])
        self.assertTrue(source.is_dir())

    def test_existing_primary_profile_can_receive_browser_session(self):
        app=create_app(self.root,'transfer-session-test');client=app.test_client();client.get('/?launch=transfer-session-test')
        source=Path(app.mlabs.root)/('chrome_'+self.profile['id'])
        source.mkdir(parents=True)
        (source/'Local State').write_text('saved browser state',encoding='utf-8')
        (source/'Default'/'Network').mkdir(parents=True)
        (source/'Default'/'Network'/'Cookies').write_bytes(b'opaque cookie db')
        primary_root=self.root/'primary';target=primary_root/'studio_mlabs'/('chrome_'+self.profile['id'])
        calls=[]
        def primary(method,route,payload=None,upload=None):
            calls.append((method,route))
            if route=='/api/editor/catalog':return {'profiles':[self.profile.copy()]}
            return {'ok':True}
        with patch('wallace_editor._primary_profile_match',return_value={**self.profile,'archived':False}), \
             patch('wallace_editor._primary_profile_has_active_work',return_value=False), \
             patch('wallace_editor._primary_data_root',return_value=primary_root), \
             patch('wallace_editor._chrome_profile_in_use',return_value=False), \
             patch('wallace_editor._primary_instance_request',side_effect=primary):
            response=client.post('/api/editor/send-browser-session-to-primary',json={'profile':self.profile['id']},headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertEqual((target/'Default'/'Network'/'Cookies').read_bytes(),b'opaque cookie db')
        self.assertEqual(response.get_json()['state'],'session_sent')

    def test_existing_primary_session_is_not_replaced_while_profile_has_work(self):
        app=create_app(self.root,'transfer-session-busy-test');client=app.test_client();client.get('/?launch=transfer-session-busy-test')
        source=Path(app.mlabs.root)/('chrome_'+self.profile['id']);source.mkdir(parents=True)
        (source/'Local State').write_text('saved browser state',encoding='utf-8')
        with patch('wallace_editor._primary_profile_match',return_value={**self.profile,'archived':False}), \
             patch('wallace_editor._primary_profile_has_active_work',return_value=True):
            response=client.post('/api/editor/send-browser-session-to-primary',json={'profile':self.profile['id']},headers={'X-Wallace-App':'1'})
        self.assertEqual(response.status_code,400,response.get_json())
        self.assertTrue(source.is_dir())

class ProviderTests(unittest.TestCase):
    def test_query_mapping_and_missing_metrics(self):
        _,p=payload('Instagram','novelas','Palavra-chave',40)
        self.assertEqual(p['searchType'],'hashtag'); self.assertEqual(p['resultsLimit'],40)
        v=parse(dict(id='123',type='Video',url='https://www.instagram.com/reel/abc/',videoUrl='https://example.com/video.mp4'),'Instagram')
        self.assertIsNone(v.views); self.assertEqual(v.id,'instagram_123')
        _,p=payload('TikTok','novela','Palavra-chave',30)
        self.assertEqual(p['searchQueries'],['novela'])
    def test_apify_budget_cursor_and_cancellation(self):
        class Reply:
            ok=True
            def __init__(self,data): self.data=data
            def json(self): return self.data
        class Session:
            def __init__(self): self.headers={}; self.calls=[]
            def request(self,method,url,**kw):
                self.calls.append((method,url,kw))
                if '/runs' in url: return Reply({'data':{'id':'r1','status':'SUCCEEDED','defaultDatasetId':'d1'}})
                return Reply([dict(id='1',webVideoUrl='https://www.tiktok.com/@a/video/1',videoMeta={'duration':20},authorMeta={'name':'a'})])
            def close(self): pass
        session=Session()
        with patch('wallace_apify.requests.Session',return_value=session):
            page=search('TikTok','novela','Palavra-chave',dict(token='test',limit=60,budget=.2),threading.Event())
        self.assertEqual(session.calls[0][2]['params']['maxTotalChargeUsd'],.2)
        self.assertEqual(len(page.videos),1)
        self.assertFalse(page.has_more)

if __name__=='__main__': unittest.main()
