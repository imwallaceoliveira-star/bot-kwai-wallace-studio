import io
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from wallace_viral import multiply, processing_config, shorten


class FinishedProcess:
    def __init__(self, command, **_kwargs):
        Path(command[-1]).write_bytes(b'processed video')
        self.returncode=0
        self.stderr=io.BytesIO()
    def poll(self):return 0
    def wait(self,timeout=None):return 0
    def kill(self):pass


class ViralProcessingTests(unittest.TestCase):
    def test_processing_config_validates_presets_and_modes(self):
        defaults=processing_config({'preset':'instagram','adjust_duration':True,'minimum':30,'maximum':45,'target':38})
        self.assertEqual((defaults['minimum'],defaults['maximum'],defaults['target']),(30,45,38))
        self.assertFalse(defaults['shorten']);self.assertFalse(defaults['multiply'])
        self.assertEqual(defaults['quality'],'studio')
        with self.assertRaises(ValueError):
            processing_config({'preset':'custom','shorten':True,'multiply':True})
        with self.assertRaises(ValueError):
            processing_config({'preset':'custom','minimum':45,'maximum':30,'target':38})

    def test_shorten_creates_derived_file_without_modifying_source(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source.mp4';original=b'original bytes';source.write_bytes(original)
            with patch('wallace_viral.probe',side_effect=[{'duration':120,'width':720,'height':1280},{'duration':38,'width':720,'height':1280}]), \
                 patch('wallace_viral.subprocess.Popen',FinishedProcess):
                output,changed,duration=shorten(source,threading.Event(),threshold=45,target=38,preserve_scenes=False)
            self.assertTrue(changed);self.assertEqual(duration,38)
            self.assertNotEqual(output,source);self.assertTrue(output.is_file())
            self.assertEqual(source.read_bytes(),original)

    def test_multiply_keeps_source_and_creates_distinct_derived_parts(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source.mp4';original=b'original bytes';source.write_bytes(original)
            with patch('wallace_viral.probe',side_effect=[{'duration':130}]+[{'duration':43.3}]*3), \
                 patch('wallace_viral.subprocess.Popen',FinishedProcess):
                outputs,changed,durations=multiply(source,threading.Event(),threshold=60,max_part=60,preserve_scenes=False)
            self.assertTrue(changed);self.assertEqual(len(outputs),3);self.assertEqual(len(set(outputs)),3)
            self.assertTrue(all(output.is_file() and output!=source for output in outputs))
            self.assertEqual(source.read_bytes(),original)


if __name__=='__main__':
    unittest.main()
