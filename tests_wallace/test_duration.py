import unittest
from wallace_core import video_duration, collect_records, Video

class DurationTests(unittest.TestCase):
    def test_manifest_milliseconds_and_iso_seconds(self):
        self.assertEqual(video_duration({'transcode_manifest_info':{'adaptationSet':[{'duration':119999}]}}),119.999)
        self.assertEqual(video_duration({'transcode_manifest_info':'{"adaptationSet":[{"duration":120000}]}'}),120)
        self.assertEqual(video_duration({'@type':'VideoObject','duration':'PT1M30.5S'}),90.5)
        for obj in ({},{'duration':120},{'transcode_manifest_info':'bad'},{'@type':'VideoObject','duration':'PT'}):
            self.assertIsNone(video_duration(obj))
    def test_record_and_legacy_default(self):
        records=collect_records({'photo_id_str':'123','caption':'Test','transcode_manifest_info':{'adaptationSet':[{'duration':30000}]}})
        self.assertEqual(records[0].duration,30)
        self.assertIsNone(Video('1','https://www.kwai.com/@a/video/1').duration)
