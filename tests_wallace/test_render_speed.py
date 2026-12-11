import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from wallace_editor import Editor, video_encoder_args


class RenderSpeedTests(unittest.TestCase):
    def test_nvenc_uses_measured_preset_with_existing_quality_target(self):
        args=video_encoder_args('h264_nvenc')
        self.assertEqual(args[:4],['-c:v','h264_nvenc','-preset','p2'])
        self.assertIn('21',args)

    def test_cpu_fallback_uses_fastest_x264_preset(self):
        self.assertEqual(video_encoder_args('libx264'),
                         ['-c:v','libx264','-preset','ultrafast','-crf','21'])

    def test_raw_clips_use_nvenc_when_available(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            source_path=root/'source.mp4'
            source_path.write_bytes(b'synthetic source')
            stat=source_path.stat()
            source=dict(path=str(source_path),size=stat.st_size,
                        modified=stat.st_mtime_ns,duration=90,start=0)
            editor=Editor(root)
            with patch('wallace_editor.render_ffmpeg',return_value='ffmpeg'), \
                 patch('wallace_editor.render_encoder',return_value='h264_nvenc'), \
                 patch('wallace_editor.subprocess.run',return_value=type('Result',(),{'returncode':0})()) as run:
                editor.render({'identity_mode':'raw_clippers'},source,{},'',root/'output.mp4',threading.Event())
            command=run.call_args.args[0]
            self.assertIn('h264_nvenc',command)
            self.assertIn('p2',command)
            self.assertIn('90',command)


if __name__=='__main__':
    unittest.main()
