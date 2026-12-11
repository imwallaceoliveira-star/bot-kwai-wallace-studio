"""Isolated local tests; no real login, download or mLabs publishing."""
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wallace_clippers_ingest import assets
from wallace_editor import executable
from wallace_web import create_app
from wallace_core import Video


class ClipsIngestTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='wallace_clip_ingest_')
        self.app=create_app(self.tmp.name,token='test-token')
        self.client=self.app.test_client()
        self.client.get('/?launch=test-token')
        self.profile=self.app.editor.save({
            'name':'Teste Clipadores','handle':'@clipe_test','platform':'instagram',
            'identity_mode':'raw_clippers','phrase_enabled':False,'headlines':[],'watermark':False
        })
        source=Path(self.tmp.name)/'sample.mp4'
        ff=executable('ffmpeg')
        cmd=[ff,'-hide_banner','-loglevel','error','-y',
             '-f','lavfi','-i','color=c=blue:s=240x426:r=15:d=1',
             '-f','lavfi','-i','sine=frequency=400:sample_rate=44100:duration=1',
             '-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',
             '-shortest',str(source)]
        proc=subprocess.run(cmd,capture_output=True,timeout=30)
        if proc.returncode:raise RuntimeError(proc.stderr.decode('utf8',errors='replace'))
        self.media=source.read_bytes()

    def tearDown(self):
        self.tmp.cleanup()

    def send(self,route,data):
        return self.client.post(route,json=data,headers={'X-Wallace-App':'1'})

    def test_chunked_upload_and_preview(self):
        pid=self.profile['id']
        init=self.send('/api/clippers/publish/upload/init',{
            'profile':pid,'filename':'campanha.mp4','size':len(self.media)})
        self.assertEqual(init.status_code,200,init.get_json())
        token=init.get_json()['token']
        split=len(self.media)//2
        for off,piece in [(0,self.media[:split]),(split,self.media[split:])]:
            res=self.client.post('/api/clippers/publish/upload/'+token+'/chunk',
                data=piece,headers={'X-Wallace-App':'1','Content-Type':'application/octet-stream',
                                    'X-Chunk-Offset':str(off)})
            self.assertEqual(res.status_code,200,res.get_json())
        finish=self.send('/api/clippers/publish/upload/'+token+'/finish',{})
        self.assertEqual(finish.status_code,200,finish.get_json())
        asset=finish.get_json()['asset_id']
        state=self.client.get('/api/clippers/publish/state').get_json()
        clips=[x for x in state['assets'] if x['id']==asset]
        self.assertEqual(len(clips),1)
        self.assertEqual(clips[0]['origin'],'upload')
        preview=self.client.get('/api/clippers/publish/video/'+asset)
        self.assertEqual(preview.status_code,200)
        self.assertEqual(preview.mimetype,'video/mp4')
        self.assertEqual(preview.data,self.media)
        preview.close()
        self.assertEqual(len(assets(self.app.editor)),1)

    def test_bad_data_and_wrong_sequence_rejected(self):
        pid=self.profile['id']
        init=self.send('/api/clippers/publish/upload/init',{
            'profile':pid,'filename':'campanha.mp4','size':len(self.media)})
        token=init.get_json()['token']
        out_of_order=self.client.post('/api/clippers/publish/upload/'+token+'/chunk',
            data=self.media[:1024],headers={'X-Wallace-App':'1','Content-Type':'application/octet-stream',
                                          'X-Chunk-Offset':'512'})
        self.assertNotEqual(out_of_order.status_code,200)
        self.assertEqual(len(assets(self.app.editor)),0)
        bad=self.send('/api/clippers/publish/upload/init',{
            'profile':pid,'filename':'programa.exe','size':123456})
        self.assertNotEqual(bad.status_code,200)

    def test_explore_queue_only_no_publish(self):
        pid=self.profile['id']
        video=Video(id='test-k1',url='https://www.kwai.com/discover/test',title='Demo',author='Source')
        self.app.studio.records[video.id]=video
        with patch.object(self.app.studio,'enqueue_batch',return_value=True) as mock:
            r=self.send('/api/clippers/publish/from-explore',{
                'profile':pid,'ids':[video.id],'session_id':'not-existent'})
            self.assertEqual(r.status_code,200,r.get_json())
            self.assertTrue(mock.called)
            self.assertEqual(mock.call_args.kwargs['origin'],'clipadores')
            after=mock.call_args.kwargs['after']
            self.app.studio.jobs[video.id]={'id':video.id,'state':'Concluído','outputs':[str(Path(self.tmp.name)/'sample.mp4')]}
            after([video.id])
            imported=assets(self.app.editor)
            self.assertEqual(len(imported),1)
            self.assertEqual(imported[0]['origin'],'explorar')
        with self.app.mlabs.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM batches').fetchone()[0],0)

    def test_explore_unknown_video_rejected(self):
        bad=self.send('/api/clippers/publish/from-explore',{
            'profile':self.profile['id'],'ids':['fabricated'],'session_id':'fake'})
        self.assertNotEqual(bad.status_code,200)


if __name__=='__main__':unittest.main()
