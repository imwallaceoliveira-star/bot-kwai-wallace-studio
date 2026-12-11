import threading
import tempfile
import time
import unittest
from unittest.mock import patch

from wallace_youtube import search_shorts
from wallace_core import SearchPage, Video
from wallace_web import create_app


def entry(video_id, duration, title=None):
    return {
        'id': video_id,
        'duration': duration,
        'title': title or video_id,
        'uploader': 'canal ' + video_id[-1],
        'view_count': 1000,
    }


class FakeYoutubeDL:
    results = {}
    calls = []

    def __init__(self, options):
        self.options = options

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_info(self, target, download=False):
        self.calls.append((target, self.options))
        return {'entries': self.results.get(target, [])}


class YouTubeSearchTests(unittest.TestCase):
    def setUp(self):
        FakeYoutubeDL.results = {}
        FakeYoutubeDL.calls = []

    def test_keyword_search_combines_sources_deduplicates_and_keeps_shorts_length(self):
        tagged = 'ytsearch4:Bolsonaro #shorts'
        general = 'ytsearch4:Bolsonaro'
        FakeYoutubeDL.results = {
            tagged: [entry('AAAAAA00001', 30), entry('AAAAAA00002', 45),
                     entry('AAAAAA00003', 240), entry('AAAAAA00004', 70)],
            general: [entry('AAAAAA00002', 45), entry('AAAAAA00004', 70),
                      entry('AAAAAA00005', 12), entry('AAAAAA00006', 500)],
        }
        with patch('wallace_youtube.YoutubeDL', FakeYoutubeDL):
            page = search_shorts('Bolsonaro', 'Palavra-chave', threading.Event(), count=4)
        self.assertEqual([video.external_id for video in page.videos],
                         ['AAAAAA00001', 'AAAAAA00002', 'AAAAAA00004', 'AAAAAA00005'])
        self.assertEqual(len(FakeYoutubeDL.calls), 2)
        self.assertEqual(page.cursor, '4')
        self.assertTrue(page.has_more)
        self.assertEqual(page.origin, 'YouTube Shorts · busca ampliada')

    def test_pagination_uses_same_offset_for_both_result_sets(self):
        tagged = 'ytsearch53:tema #shorts'
        general = 'ytsearch53:tema'
        FakeYoutubeDL.results = {
            tagged: [entry('BBBBBB00001', 25), entry('BBBBBB00002', 40), entry('BBBBBB00003', 60)],
            general: [entry('BBBBBB00004', 15), entry('BBBBBB00005', 55), entry('BBBBBB00006', 90)],
        }
        with patch('wallace_youtube.YoutubeDL', FakeYoutubeDL):
            page = search_shorts('tema', 'Palavra-chave', threading.Event(), cursor='50', count=3)
        self.assertEqual(page.cursor, '53')
        self.assertTrue(page.has_more)
        self.assertEqual([call[1]['playliststart'] for call in FakeYoutubeDL.calls], [51, 51])
        self.assertEqual([call[1]['playlistend'] for call in FakeYoutubeDL.calls], [53, 53])

    def test_explore_initial_youtube_search_loads_two_larger_pages(self):
        with tempfile.TemporaryDirectory() as root:
            app = create_app(root, 'test')
            calls = []

            def fake_search(query, mode, cancel, cursor=None, count=20):
                calls.append((cursor, count))
                start = int(cursor or 0)
                total = 50 if start == 0 else 20
                videos = [
                    Video(
                        id='youtube_' + str(start + index).zfill(6),
                        url='https://www.youtube.com/shorts/' + str(start + index).zfill(6),
                        title='Short ' + str(start + index),
                        author='Canal ' + str(index),
                        duration=25,
                    )
                    for index in range(total)
                ]
                has_more = start == 0
                return SearchPage(videos, '50' if has_more else None, has_more, 'YouTube Shorts')

            with patch('wallace_web.yt_shorts_search', side_effect=fake_search):
                app.studio.search_explore('qa-youtube', 'tema', 'Palavra-chave', network='YouTube Shorts')
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    snapshot = app.studio.explore_session_state('qa-youtube')
                    if not snapshot.get('search_busy'):
                        break
                    time.sleep(.01)

            snapshot = app.studio.explore_session_state('qa-youtube')
            self.assertEqual(calls, [(None, 50), ('50', 50)])
            self.assertEqual(len(snapshot['videos']), 70)
            self.assertFalse(snapshot['more'])
            self.assertFalse(snapshot['search_busy'])

    def test_channel_search_uses_only_channel_shorts_source(self):
        target = 'https://www.youtube.com/@canal/shorts'
        FakeYoutubeDL.results = {
            target: [entry('CCCCCC00001', 22), entry('CCCCCC00002', 220)],
        }
        with patch('wallace_youtube.YoutubeDL', FakeYoutubeDL):
            page = search_shorts('@canal', 'Canal', threading.Event(), count=2)
        self.assertEqual([video.external_id for video in page.videos], ['CCCCCC00001'])
        self.assertEqual(len(FakeYoutubeDL.calls), 1)


if __name__ == '__main__':
    unittest.main()
