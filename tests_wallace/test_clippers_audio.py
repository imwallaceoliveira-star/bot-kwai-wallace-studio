"""Local synthetic-video tests for Clipadores audio replacement; no real mLabs calls."""
import array
import hashlib
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

from wallace_clippers_ingest import import_local, assets
from wallace_editor import executable, probe
from wallace_web import create_app


def synthetic(path,tone,duration=1.5,audio=True,audio_length=None):
    command=[executable('ffmpeg'),'-hide_banner','-loglevel','error','-nostdin','-y',
             '-f','lavfi','-i',f'color=c=blue:s=240x426:r=18:d={duration}']
    if audio:command+=['-f','lavfi','-i',f'sine=frequency={tone}:sample_rate=44100:duration={audio_length if audio_length is not None else duration}']
    command+=['-c:v','libx264','-pix_fmt','yuv420p']
    if audio:command+=['-c:a','aac']+([] if audio_length is not None else ['-shortest'])
    else:command+=['-an']
    command+=[str(path)]
    result=subprocess.run(command,capture_output=True,timeout=45)
    if result.returncode:raise RuntimeError(result.stderr.decode(errors='replace'))


def strength(path,freq):
    output=subprocess.run([executable('ffmpeg'),'-hide_banner','-loglevel','error',
        '-i',str(path),'-vn','-ac','1','-ar','16000',
        '-f','s16le','-acodec','pcm_s16le','pipe:1'],capture_output=True,timeout=30)
    if output.returncode:raise RuntimeError('Audio decoding failed')
    samples=array.array('h',output.stdout)
    take=min(len(samples),16000)
    return abs(sum(samples[i]*math.sin(i*2*math.pi*freq/16000) for i in range(take)))


class AudioSwapTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='wallace_clip_audio_test_')
        self.root=Path(self.temp.name)
        self.app=create_app(self.root,token='audio-test')
        self.client=self.app.test_client()
        self.client.get('/?launch=audio-test')
        self.profile=self.app.editor.save(dict(platform='instagram',
            identity_mode='raw_clippers',name='Audio Test',handle='@clip_audio_test',
            phrase_enabled=False,headlines=[],watermark=False))
        self.target=self.root/'principal.mp4'
        self.ref=self.root/'musica_ref.mp4'
        synthetic(self.target,850,1.6)
        synthetic(self.ref,440,.65)
        self.target_id=import_local(self.app.editor,self.profile['id'],self.target,'upload')
        self.reference_id=import_local(self.app.editor,self.profile['id'],self.ref,'upload')

    def tearDown(self):
        self.temp.cleanup()

    def send(self,video=None,audio=None,profile=None,mode=None):
        return self.client.post('/api/clippers/publish/audio/remix',
            json=dict(profile=profile or self.profile['id'],
                      video=video or self.target_id,audio_source=audio or self.reference_id,
                      **({'duration_mode':mode} if mode else {})),
            headers={'X-Wallace-App':'1'})

    def test_shortest_default_replaces_sound_and_trims_video(self):
        before=[hashlib.sha256(p.read_bytes()).digest() for p in (self.target,self.ref)]
        resp=self.send()
        self.assertEqual(resp.status_code,200,resp.get_json())
        data=resp.get_json()['asset']
        self.assertFalse(data['audio_looped'])
        self.assertTrue(data['video_trimmed'])
        self.assertTrue(data['audio_copied'])
        self.assertEqual(data['duration_mode'],'shortest')
        self.assertAlmostEqual(data['final_duration'],.65,delta=.12)
        self.assertIn('_audio_substituido.mp4',data['filename'])
        asset=next(a for a in assets(self.app.editor) if a['id']==data['id'])
        self.assertEqual(asset['origin'],'audio_swap')
        self.assertAlmostEqual(probe(asset['path'])['duration'],.65,delta=.18)
        # Output has the reference's 440Hz tone rather than original 850Hz.
        self.assertGreater(strength(asset['path'],440),strength(asset['path'],850)*4)
        self.assertEqual(before,[hashlib.sha256(p.read_bytes()).digest() for p in (self.target,self.ref)])
        preview=self.client.get('/api/clippers/publish/video/'+data['id'])
        self.assertEqual(preview.status_code,200)
        preview.close()
        with self.app.mlabs.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM batches').fetchone()[0],0)

    def test_loop_option_keeps_video_duration(self):
        resp=self.send(mode='loop')
        self.assertEqual(resp.status_code,200,resp.get_json())
        result=resp.get_json()['asset']
        self.assertTrue(result['audio_looped'])
        self.assertFalse(result['video_trimmed'])
        asset=next(a for a in assets(self.app.editor) if a['id']==result['id'])
        self.assertAlmostEqual(probe(asset['path'])['duration'],1.6,delta=.18)

    def test_long_audio_cuts_sound_to_short_video(self):
        longer=self.root/'audio_longo.mp4'
        synthetic(longer,440,2.5)
        ref_id=import_local(self.app.editor,self.profile['id'],longer,'upload')
        resp=self.send(audio=ref_id)
        self.assertEqual(resp.status_code,200,resp.get_json())
        result=resp.get_json()['asset']
        self.assertTrue(result['audio_trimmed'])
        self.assertFalse(result['video_trimmed'])
        asset=next(a for a in assets(self.app.editor) if a['id']==result['id'])
        self.assertAlmostEqual(probe(asset['path'])['duration'],1.6,delta=.18)

    def test_uses_audio_stream_length_not_mp4_container_length(self):
        reference=self.root/'video_mais_longo_que_audio.mp4'
        synthetic(reference,440,1.4,audio_length=.65)
        ref_id=import_local(self.app.editor,self.profile['id'],reference,'upload')
        resp=self.send(audio=ref_id)
        self.assertEqual(resp.status_code,200,resp.get_json())
        result=resp.get_json()['asset']
        self.assertTrue(result['video_trimmed'])
        self.assertAlmostEqual(result['source_audio_duration'],.65,delta=.12)
        self.assertAlmostEqual(result['final_duration'],.65,delta=.12)

    def test_invalid_mode_rejected(self):
        resp=self.send(mode='stretch')
        self.assertNotEqual(resp.status_code,200)

    def test_same_video_rejected(self):
        resp=self.send(audio=self.target_id)
        self.assertNotEqual(resp.status_code,200)
        self.assertEqual(len(assets(self.app.editor)),2)

    def test_reference_without_audio_rejected(self):
        no_audio=self.root/'silencioso.mp4'
        synthetic(no_audio,700,1.0,audio=False)
        silent_id=import_local(self.app.editor,self.profile['id'],no_audio,'upload')
        resp=self.send(audio=silent_id)
        self.assertNotEqual(resp.status_code,200)
        self.assertIn('não contém áudio',resp.get_json().get('error',''))

    def test_different_profile_disallowed(self):
        other=self.app.editor.save(dict(platform='instagram',identity_mode='raw_clippers',
            name='Other',handle='@other_test',phrase_enabled=False,headlines=[],watermark=False))
        resp=self.send(profile=other['id'])
        self.assertNotEqual(resp.status_code,200)


if __name__=='__main__': unittest.main()
