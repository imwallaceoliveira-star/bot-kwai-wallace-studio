import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from wallace_core import Video, SearchPage, KwaiClient
from wallace_web import BASE, _session_cookie_name, create_app
from test_core import Response


class WebTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app(self.temp.name, token='test-session')
        self.client = self.app.test_client()
        self.client.get('/?launch=test-session')
        self.v = Video('123', 'https://www.kwai.com/@tester/video/123', 'Receita de teste', 'tester', views=900,
                       media=['https://cdn.example.com/123.mp4'], covers=['https://cdn.example.com/123.webp'])

    def tearDown(self):
        self.wait()
        self.temp.cleanup()

    def post(self, path, data=None):
        return self.client.post('/api/'+path, json=data or {}, headers={'X-Wallace-App':'1'})

    def wait(self):
        deadline = time.monotonic()+5
        while (self.app.studio.busy or self.app.studio.search_busy) and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertFalse(self.app.studio.busy)
        self.assertFalse(self.app.studio.search_busy)

    def seed(self):
        self.app.studio.records[self.v.id] = self.v
        self.app.studio.current = [self.v.id]

    def test_local_auth_and_cross_origin(self):
        self.assertEqual(self.app.test_client().get('/api/state').status_code,403)
        self.assertEqual(self.client.get('/api/state').status_code,200)
        self.assertEqual(self.client.post('/api/library',json={}).status_code,403)
        self.assertEqual(self.client.post('/api/library',json={},headers={'X-Wallace-App':'1','Origin':'https://example.com'}).status_code,403)
        self.assertEqual(self.client.get('/api/state',headers={'Host':'evil.example'}).status_code,403)

    def test_local_instances_keep_separate_auth_cookies(self):
        self.assertEqual(_session_cookie_name(BASE), 'wallace_session')
        isolated_dir = Path(self.temp.name) / 'isolated-instance'
        primary = create_app(self.temp.name, token='primary-session', session_cookie_name='wallace_session')
        isolated = create_app(isolated_dir, token='isolated-session',
                              session_cookie_name=_session_cookie_name(isolated_dir))
        self.assertNotEqual(primary.config['WALLACE_SESSION_COOKIE'], isolated.config['WALLACE_SESSION_COOKIE'])

        primary_client = primary.test_client(use_cookies=False)
        isolated_client = isolated.test_client(use_cookies=False)
        primary_cookie = primary_client.get('/?launch=primary-session').headers['Set-Cookie'].split(';', 1)[0]
        isolated_cookie = isolated_client.get('/?launch=isolated-session').headers['Set-Cookie'].split(';', 1)[0]
        both_cookies = {'Cookie': f'{primary_cookie}; {isolated_cookie}'}

        self.assertEqual(primary_client.get('/api/state', headers=both_cookies).status_code, 200)
        self.assertEqual(isolated_client.get('/api/state', headers=both_cookies).status_code, 200)
        self.assertEqual(primary_client.get('/api/state', headers={'Cookie': isolated_cookie}).status_code, 403)
        self.assertEqual(isolated_client.get('/api/state', headers={'Cookie': primary_cookie}).status_code, 403)

    def test_profile_assembly_routes_are_removed(self):
        self.assertEqual(self.client.get('/api/account-assembly/state?profile=removed').status_code,404)
        self.assertEqual(self.client.post('/api/account-assembly/stop',json={'profile':'removed'},
                                          headers={'X-Wallace-App':'1'}).status_code,404)

    def test_search_pagination_dedup_and_failed_search_preserves_context(self):
        other = Video('456','https://www.kwai.com/@tester/video/456')
        initial=[self.v]+[Video(str(i),'https://www.kwai.com/@tester/video/'+str(i)) for i in range(1000,1049)]
        with patch.object(KwaiClient,'search_page',side_effect=[SearchPage(initial[:20],20,True,'test'),SearchPage(initial[20:40],40,True,'test'),SearchPage(initial[40:],50,True,'test'),SearchPage([self.v,other],52,False,'test'),ValueError('Temporariamente indisponível')]) as search:
            self.assertEqual(self.post('search',{'query':'receitas','mode':'Palavra-chave'}).status_code,200)
            self.wait()
            self.assertEqual(self.post('more').status_code,200)
            self.wait()
            self.assertEqual(self.app.studio.current,[v.id for v in initial]+['456'])
            self.assertEqual(self.app.studio.library.load(),[])
            self.assertEqual(search.call_args.args[:3],('receitas','Palavra-chave',50))
            self.assertEqual(search.call_args_list[2].args[3],10)
            self.post('search',{'query':'outro','mode':'Palavra-chave'})
            self.wait()
            self.assertEqual(self.app.studio.current,[v.id for v in initial]+['456'])
            self.assertEqual(self.app.studio.library.load(),[])
            self.assertEqual(self.app.studio.context['query'],'receitas')
            self.assertIn('indisponível',self.app.studio.error)

    def test_download_subfolder_and_retry_same_folder(self):
        self.seed()
        body=b'\x00\x00\x00\x18ftypisom'+b'0'*150
        with patch.object(KwaiClient,'get',return_value=Response(body)):
            self.assertEqual(self.post('download',{'ids':['123'],'base':self.temp.name,'name':'@tester'}).status_code,200)
            self.wait()
            target=Path(self.temp.name)/'@tester'/'kwai_123.mp4'
            self.assertEqual(target.read_bytes(),body)
            self.assertEqual(self.app.studio.jobs['123']['state'],'Concluído')
            self.app.studio.jobs['123']['state']='Falhou'
            self.post('retry');self.wait()
            self.assertEqual(self.app.studio.jobs['123']['state'],'Já baixado')
            self.assertEqual(self.app.studio.batch_folder,str(target.parent))
            self.post('download',{'ids':['123'],'base':self.temp.name,'name':'outro nicho'});self.wait()
            self.assertEqual((Path(self.temp.name)/'outro nicho'/'kwai_123.mp4').read_bytes(),body)

    def test_search_partial_keeps_results_and_cursor_for_retry(self):
        with patch.object(KwaiClient,'search_page',side_effect=[SearchPage([self.v],20,True,'test'),ValueError('Falha temporária')]):
            self.post('search',{'query':'receitas'});self.wait()
        self.assertEqual(self.app.studio.current,['123'])
        self.assertEqual(self.app.studio.cursor,20)
        self.assertTrue(self.app.studio.more)
        self.assertIn('parcial',self.app.studio.status)

    def test_search_repeated_pages_are_bounded(self):
        with patch.object(KwaiClient,'search_page',side_effect=[SearchPage([self.v],i*20,True,'test') for i in range(1,6)]) as search:
            self.post('search',{'query':'receitas'});self.wait()
        self.assertEqual(search.call_count,5)
        self.assertEqual(self.app.studio.current,['123'])

    def test_explore_tabs_keep_results_and_pagination_independent(self):
        segunda=Video('456','https://www.kwai.com/@tester/video/456','Humor curto','humorista')
        terceira=Video('789','https://www.kwai.com/@tester/video/789','Novela','novelista')
        call_count={'receitas':0}
        def page_for(query, mode, cursor, count):
            if query=='receitas':
                call_count['receitas']+=1
                if call_count['receitas']<=5:
                    return SearchPage([self.v] if call_count['receitas']==1 else [],call_count['receitas']*20,True,'test')
                return SearchPage([terceira],120,False,'test')
            return SearchPage([segunda],20,False,'test')
        with patch.object(KwaiClient,'search_page',side_effect=page_for):
            self.assertEqual(self.post('explore/search',{'session_id':'tab-recipes','query':'receitas','mode':'Palavra-chave'}).status_code,200)
            self.assertEqual(self.post('explore/search',{'session_id':'tab-humor','query':'humor','mode':'Palavra-chave'}).status_code,200)
            deadline=time.monotonic()+5
            while any(self.app.studio.explore_sessions.get(key,{}).get('busy') for key in ('tab-recipes','tab-humor')) and time.monotonic()<deadline:
                time.sleep(.01)
            first=self.client.get('/api/explore/session/tab-recipes').get_json()
            second=self.client.get('/api/explore/session/tab-humor').get_json()
            self.assertEqual([v['id'] for v in first['videos']],['123'])
            self.assertEqual([v['id'] for v in second['videos']],['456'])
            self.assertTrue(first['more']);self.assertFalse(second['more'])
            self.assertEqual(self.app.studio.context,None)
            self.assertEqual(self.app.studio.current,[])
            self.assertEqual(set(self.app.studio.records),{'123','456'})
            self.assertEqual(self.post('explore/more',{'session_id':'tab-recipes'}).status_code,200)
            deadline=time.monotonic()+5
            while self.app.studio.explore_sessions['tab-recipes']['busy'] and time.monotonic()<deadline:
                time.sleep(.01)
            first=self.client.get('/api/explore/session/tab-recipes').get_json()
            second=self.client.get('/api/explore/session/tab-humor').get_json()
            self.assertEqual([v['id'] for v in first['videos']],['123','789'])
            self.assertEqual(first['context']['query'],'receitas')
            self.assertEqual([v['id'] for v in second['videos']],['456'])
            self.assertEqual(second['context']['query'],'humor')

    def test_explore_accumulates_keywords_deduplicates_and_restores_from_disk(self):
        second=Video('456','https://www.kwai.com/@tester/video/456','Receita nova','tester')
        with patch.object(KwaiClient,'search_page',side_effect=[
            SearchPage([self.v,second],None,False,'test'),
            SearchPage([self.v],None,False,'test'),
        ]):
            self.assertEqual(self.post('explore/search',{'session_id':'collection-a','query':'bolo','mode':'Palavra-chave','operations':1}).status_code,200)
            deadline=time.monotonic()+5
            while self.app.studio.explore_sessions['collection-a']['busy'] and time.monotonic()<deadline:time.sleep(.01)
            self.assertEqual(self.post('explore/search',{'session_id':'collection-a','query':'receita','mode':'Palavra-chave','accumulate':True,'operations':1}).status_code,200)
            deadline=time.monotonic()+5
            while self.app.studio.explore_sessions['collection-a']['busy'] and time.monotonic()<deadline:time.sleep(.01)
        state=self.client.get('/api/explore/session/collection-a').get_json()
        self.assertEqual([item['id'] for item in state['videos']],['123','456'])
        self.assertEqual(state['videos'][0]['search_queries'],['bolo','receita'])
        self.assertEqual([row['query'] for row in state['history']],['receita','bolo'])
        self.assertEqual(state['history'][0]['duplicates'],1)
        restored=create_app(self.temp.name,token='test-session').test_client()
        restored.get('/?launch=test-session')
        saved=restored.get('/api/explore/session/collection-a').get_json()
        self.assertEqual([item['id'] for item in saved['videos']],['123','456'])
        self.assertEqual(saved['videos'][0]['search_queries'],['bolo','receita'])
        self.assertEqual(len(saved['history']),2)

    def test_explore_explicit_replacement_removes_only_old_collection_items(self):
        second=Video('456','https://www.kwai.com/@tester/video/456','Outro','tester')
        with patch.object(KwaiClient,'search_page',side_effect=[SearchPage([self.v],None,False,'test'),SearchPage([second],None,False,'test')]):
            for query in ('bolo','outro'):
                self.assertEqual(self.post('explore/search',{'session_id':'replace-a','query':query,'mode':'Palavra-chave','operations':1}).status_code,200)
                deadline=time.monotonic()+5
                while self.app.studio.explore_sessions['replace-a']['busy'] and time.monotonic()<deadline:time.sleep(.01)
        restored=create_app(self.temp.name,token='test-session').test_client();restored.get('/?launch=test-session')
        saved=restored.get('/api/explore/session/replace-a').get_json()
        self.assertEqual([item['id'] for item in saved['videos']],['456'])
        self.assertEqual(len(saved['history']),2)

    def test_batch_preview_lists_only_validated_render_and_persists_review(self):
        queue_id='a'*32;source_id='source_123';render=Path(self.temp.name)/'reel.mp4';render.write_bytes(b'fake mp4 bytes')
        payload={'items':[{'id':source_id,'crop':{},'headline':'Teste'}],
                 'sources':{source_id:{'name':'reel original.mp4','duration':38}},'render_options':{'preset':'instagram','quality':'720'}}
        results=[{'id':source_id,'name':'reel original.mp4','state':'Concluído','path':str(render),'validated':True,
                  'duration_original':75,'duration_processed':38,'duration_final':38,'width':720,'height':1280,
                  'duration_operation':'encurtado','review_status':'pending'}]
        with self.app.editor.db() as db:
            db.execute('INSERT INTO render_queue(id,profile,handle,payload,status,results,created) VALUES(?,?,?,?,?,?,?)',
                       (queue_id,'profile-1','@tester',json.dumps(payload),'Concluído',json.dumps(results),time.time()))
        response=self.client.get('/api/editor/previews')
        self.assertEqual(response.status_code,200)
        item=response.get_json()['items'][0]
        self.assertEqual(item['duration_original'],75)
        self.assertEqual(item['duration_processed'],38)
        self.assertTrue(item['validated'])
        self.assertEqual(self.client.get(item['video_url']).data,b'fake mp4 bytes')
        reviewed=self.post(f"editor/previews/{queue_id}/{source_id}/review",{'status':'approved'})
        self.assertEqual(reviewed.status_code,200,reviewed.json)
        refreshed=self.client.get('/api/editor/previews').get_json()['items'][0]
        self.assertEqual(refreshed['review_status'],'approved')

    def test_batch_preview_serves_cached_thumbnail_after_mlabs_cleanup(self):
        queue_id='b'*32;source_id='source_removed';render=Path(self.temp.name)/'removed.mp4';render.write_bytes(b'fake mp4 bytes')
        thumb=self.app.editor.preview_thumbnail_path(queue_id,source_id);thumb.parent.mkdir(parents=True,exist_ok=True);thumb.write_bytes(b'cached preview')
        render.unlink()
        payload={'items':[{'id':source_id,'crop':{},'headline':'Teste'}],
                 'sources':{source_id:{'name':'reel original.mp4','duration':38}},'render_options':{}}
        results=[{'id':source_id,'name':'reel original.mp4','state':'Concluído','path':str(render),'validated':True,
                  'duration_final':38,'review_status':'pending'}]
        with self.app.editor.db() as db:
            db.execute('INSERT INTO render_queue(id,profile,handle,payload,status,results,created) VALUES(?,?,?,?,?,?,?)',
                       (queue_id,'profile-1','@tester',json.dumps(payload),'Concluído',json.dumps(results),time.time()))
        item=self.client.get('/api/editor/previews').get_json()['items'][0]
        self.assertTrue(item['output_removed'])
        self.assertFalse(item['validated'])
        self.assertEqual(item['video_url'],'')
        thumbnail=self.client.get(item['thumbnail_url'])
        try:
            self.assertEqual(thumbnail.status_code,200)
            self.assertEqual(thumbnail.data,b'cached preview')
        finally:
            # Close the file-backed Flask response before tearDown removes its temp directory.
            thumbnail.close()

    def test_video_from_another_explore_tab_remains_downloadable(self):
        with patch.object(KwaiClient,'search_page',return_value=SearchPage([self.v],None,False,'test')):
            self.assertEqual(self.post('explore/search',{'session_id':'tab-download','query':'receitas','mode':'Palavra-chave'}).status_code,200)
            deadline=time.monotonic()+5
            while self.app.studio.explore_sessions.get('tab-download',{}).get('busy') and time.monotonic()<deadline:
                time.sleep(.01)
        self.assertIn('123',self.app.studio.records)
        body=b'\x00\x00\x00\x18ftypisom'+b'0'*150
        with patch.object(KwaiClient,'get',return_value=Response(body)):
            response=self.post('download',{'ids':['123'],'base':self.temp.name,'name':'Receitas','search_context':{'query':'receitas','mode':'Palavra-chave','network':'Kwai'}})
            self.assertEqual(response.status_code,200)
            self.wait()
        self.assertTrue((Path(self.temp.name)/'Receitas'/'kwai_123.mp4').is_file())

    def test_closing_explore_tab_releases_unreferenced_search_records(self):
        with patch.object(KwaiClient,'search_page',return_value=SearchPage([self.v],None,False,'test')):
            self.assertEqual(self.post('explore/search',{'session_id':'tab-close','query':'receitas','mode':'Palavra-chave'}).status_code,200)
            deadline=time.monotonic()+5
            while self.app.studio.explore_sessions.get('tab-close',{}).get('busy') and time.monotonic()<deadline:
                time.sleep(.01)
        self.assertIn('123',self.app.studio.records)
        self.assertEqual(self.post('explore/close',{'session_id':'tab-close'}).status_code,200)
        self.assertNotIn('tab-close',self.app.studio.explore_sessions)
        self.assertNotIn('123',self.app.studio.records)

    def test_invalid_download_does_not_create_folder(self):
        self.seed()
        self.assertEqual(self.post('download',{'ids':['123'],'base':self.temp.name,'name':'../outside'}).status_code,400)
        self.assertEqual(self.post('download',{'ids':['missing'],'base':self.temp.name,'name':'unused'}).status_code,400)
        self.assertFalse((Path(self.temp.name)/'unused').exists())

    def test_settings_persist_without_replacing_library(self):
        self.app.studio.library.save([self.v])
        self.assertEqual(self.post('settings',{'pasta':self.temp.name,'nichos':['receitas','@tester']}).status_code,200)
        another=create_app(self.temp.name).studio
        self.assertEqual(another.settings['nichos'],['receitas','@tester'])
        self.assertEqual(another.library.load()[0].title,self.v.title)
        self.assertEqual(another.records,{})

    def test_cover_and_public_state_hide_media_urls(self):
        self.seed()
        data=self.client.get('/api/state').get_json()['videos'][0]
        self.assertTrue(data['cover']);self.assertNotIn('media',data);self.assertNotIn('covers',data)
        with patch('wallace_web.fetch_cover',return_value=Image.new('RGB',(200,300))) as fetch:
            for _ in range(2):
                response=self.client.get('/api/cover/123')
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.mimetype,'image/jpeg')
            self.assertEqual(fetch.call_count,1)
        self.assertEqual(self.client.get('/api/cover/unknown').status_code,404)

    def test_compact_activity_only_sends_video_catalog_when_it_changes(self):
        self.seed()
        self.app.studio.state_revision=4
        first=self.client.get('/api/activity?revision=4').get_json()
        self.assertFalse(first['catalog_changed'])
        self.assertEqual(first['videos'],[])
        changed=self.client.get('/api/activity?revision=3').get_json()
        self.assertTrue(changed['catalog_changed'])
        self.assertEqual([video['id'] for video in changed['videos']],['123'])
        self.assertNotIn('media',changed['videos'][0])

    def test_instagram_extension_import_updates_explore_catalog(self):
        before = self.client.get('/api/state').get_json()['state_revision']
        response = self.client.post('/api/extension/instagram/import',
            headers={'Origin':'chrome-extension://test-extension'},
            json={
                'profileHandle':'@cortesdocro',
                'reels':[
                    {'url':'https://www.instagram.com/reel/Abc123xyz/',
                     'title':'Reel de teste','views':1200,
                     'coverUrl':'https://scontent.cdninstagram.com/cover.jpg',
                     'videoUrl':'https://scontent.cdninstagram.com/video.mp4'},
                    {'url':'https://www.instagram.com/reel/Def456uvw/',
                     'title':'Segundo Reel','views':800},
                ],
            })
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        self.assertEqual(response.json['imported'],2)
        update = self.client.get('/api/activity?revision='+str(before)).get_json()
        self.assertTrue(update['catalog_changed'])
        self.assertEqual(update['context']['network'],'Instagram')
        self.assertEqual(update['context']['provider'],'extension')
        self.assertEqual([video['id'] for video in update['videos']],
                         ['instagram_Abc123xyz','instagram_Def456uvw'])

    def test_global_pause_stops_new_downloads_and_resume_releases_the_queue(self):
        self.seed()
        paused=self.post('tasks/pause')
        self.assertEqual(paused.status_code,200)
        self.assertTrue(paused.json['paused'])
        self.assertTrue(self.client.get('/api/state').json['tasks_paused'])
        with self.assertRaisesRegex(ValueError,'pausadas'):
            self.app.studio.start('Teste',lambda:None)
        queued=self.post('download',{'ids':['123'],'base':self.temp.name,'name':'fila'})
        self.assertEqual(queued.status_code,200,queued.json)
        self.assertFalse(self.app.studio.busy)
        self.assertEqual(len(self.app.studio.pending_batches),1)
        with patch.object(self.app.studio,'batch') as start_queued:
            resumed=self.post('tasks/resume')
            self.assertEqual(resumed.status_code,200,resumed.json)
            self.assertFalse(resumed.json['paused'])
            start_queued.assert_called_once()
        self.assertEqual(self.app.studio.pending_batches,[])

    def test_busy_rejects_new_action_and_cancel_sets_event(self):
        self.app.studio.busy=True
        try:
            self.assertEqual(self.post('library').status_code,400)
            self.assertEqual(self.post('cancel').status_code,200)
            self.assertTrue(self.app.studio.cancel.is_set())
        finally:
            self.app.studio.busy=False

    def test_kwai_basket_prepare_uses_persistent_manual_review_without_removing_items(self):
        profile={'id':'profile-kwai','handle':'@novelas','name':'Novelas','platform':'instagram','archived':False}
        mined=Video('kwai-123','https://www.kwai.com/@tester/video/123','Cena','tester',
                    mining_source_id='source-1',mining_source_input='@tester',mining_album_id='album-1')
        self.app.baskets.add(profile['id'],[mined])
        with patch.object(self.app.editor,'profile',return_value=profile), \
             patch.object(self.app.onlypult_flow,'prepare',return_value=[{'profile':profile['id'],'ok':True,'flow_id':'flow-1'}]) as prepare:
            response=self.post('baskets/prepare',{'profile':profile['id']})
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json['review'])
        prepare.assert_called_once_with([{'profile':profile['id'],'ids':['kwai-123']}],delivery_mode='review')
        self.assertEqual([video.id for video in self.app.baskets.records(profile['id'])],['kwai-123'])

    def test_import_only_resolved_video_and_failure_visible(self):
        with patch.object(KwaiClient,'resolve',side_effect=[self.v,ValueError('Vídeo indisponível')]):
            self.post('import',{'text':'https://www.kwai.com/@tester/video/123 https://www.kwai.com/@tester/video/456'})
            self.wait()
        self.assertEqual(self.app.studio.current,['123'])
        self.assertIn('1 links indisponíveis',self.app.studio.status)


if __name__=='__main__':
    unittest.main()
