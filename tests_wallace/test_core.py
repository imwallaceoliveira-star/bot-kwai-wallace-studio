import tempfile
import threading
import unittest
import json
from pathlib import Path
from unittest.mock import patch

from wallace_core import Cancelled, DataParser, KwaiClient, Library, Video, collect_records, download, extract_links, parse_nuxt, video_id


class Response:
    def __init__(self, body, length=None):
        self.body = body
        self.headers = {'Content-Length': str(len(body) if length is None else length)}
        self.status_code = 200

    def raise_for_status(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def iter_content(self, _):
        yield self.body


class CoreTests(unittest.TestCase):
    def test_search_offset_and_server_cursor(self):
        client = KwaiClient()
        feed = {'photo_id_str': '123', 'caption': 'Neymar', 'kwai_id': 'FoodArt', 'main_mv_urls': [{'url': 'https://cdn.example.com/a.mp4'}]}
        with patch.object(client.session, 'post', return_value=Response(json.dumps({'result': 1, 'feeds': [feed]}).encode())) as post:
            page = client.search_page('Neymar', cursor=20)
            self.assertEqual(page.cursor, 21)
            self.assertTrue(page.has_more)
            self.assertEqual(post.call_args.kwargs['json']['searchWord'], 'Neymar')
            self.assertEqual(post.call_args.kwargs['json']['pcursor'], 20)
        with patch.object(client.session, 'post', return_value=Response(json.dumps({'result': 1, 'feeds': [feed], 'cursor': 'opaque-next'}).encode())):
            page = client.search_page('@FoodArt', 'Perfil', cursor='opaque-old')
            self.assertEqual(page.cursor, 'opaque-next')
            self.assertEqual(len(page.videos), 1)

    def test_search_stops_at_end_and_rejects_blocked_responses(self):
        client = KwaiClient()
        with patch.object(client.session, 'post', return_value=Response(b'{"result":1,"feeds":[],"pcursor":"no_more"}')):
            page = client.search_page('Anitta')
            self.assertFalse(page.has_more)
        with patch.object(client.session, 'post', return_value=Response(b'{"result":22,"feeds":[]}')):
            with self.assertRaisesRegex(ValueError, 'n\u00e3o liberou'):
                client.search_page('Anitta')
    def test_nuxt_aliases_exact_ids_and_no_execution(self):
        source = '<script>window.__NUXT__=(function(a,b,c){c[0]={photo_id_str:a,caption:b};return {data:c}}("5250784325268879049","Receita",Array(1)));</script>'
        state = parse_nuxt(source)
        self.assertEqual(state['data'][0]['photo_id_str'], '5250784325268879049')
        with self.assertRaises(ValueError):
            parse_nuxt('<script>window.__NUXT__=alert("x");</script>')
        with self.assertRaises(ValueError):
            parse_nuxt('<script>window.__NUXT__=(function(a){return {x:process}}(1));</script>')

    def test_url_formats_and_domain_validation(self):
        self.assertEqual(video_id('https://www.kwai.com/@example/video/123456789'), '123456789')
        self.assertEqual(video_id('https://www.kwai.com/f/abc_123'), 'abc_123')
        self.assertEqual(video_id('https://m.kwaiapps.com/photo/150001711495465/5204340957637021634'), '5204340957637021634')
        with self.assertRaises(ValueError):
            video_id('https://m.kwaiapps.com.evil.com/photo/1/2')
        links = extract_links('https://www.kwai.com/@a/video/123 https://www.kwai.com.evil.com/video/2 https://www.kwai.com/@a/video/123')
        self.assertEqual(len(links), 1)

    def test_schema_metrics_stay_missing(self):
        data = {'@type': 'VideoObject', 'url': 'https://www.kwai.com/@a/video/123', 'description': 'Olá', 'contentUrl': 'https://cdn.example.com/a.mp4', 'interactionStatistic': [{'interactionType': {'@type': 'https://schema.org/WatchAction'}, 'userInteractionCount': 50}]}
        v = collect_records(data)[0]
        self.assertEqual(v.views, 50)
        self.assertIsNone(v.likes)
        self.assertIsNone(v.published)

    def test_requested_video_does_not_fall_back_to_recommendation(self):
        client = KwaiClient()
        with patch.object(client, 'page', return_value=('https://www.kwai.com/@a/video/123', '<script>window.__NUXT__={data:[{photo_id_str:"999",caption:"Outro",main_mv_urls:[{url:"https://cdn.example.com/other.mp4"}]}]};</script>')):
            with self.assertRaisesRegex(ValueError, 'Recomendações'):
                client.resolve('https://www.kwai.com/@a/video/123')

    def test_snapshot_velocity_needs_elapsed_time(self):
        with tempfile.TemporaryDirectory() as temp:
            lib = Library(Path(temp) / 'state.db')
            v = Video('123', 'https://www.kwai.com/@a/video/123', views=100)
            with patch('wallace_core.time.time', return_value=1000):
                lib.save([v])
            self.assertIsNone(v.velocity)
            v.views = 120
            with patch('wallace_core.time.time', return_value=1120):
                lib.save([v])
            self.assertAlmostEqual(v.velocity, 600)
            self.assertEqual(lib.load()[0].views, 120)

    def test_atomic_download_and_duplicate_check(self):
        body = b'\x00\x00\x00\x18ftypisom' + b'0' * 150
        with tempfile.TemporaryDirectory() as temp:
            lib = Library(Path(temp) / 'state.db')
            v = Video('123', 'https://www.kwai.com/@a/video/123', media=['https://cdn.example.com/a.mp4'])
            with patch.object(KwaiClient, 'get', return_value=Response(body)) as getter:
                dest, state = download(v, temp, lib, threading.Event())
                self.assertEqual(state, 'Concluído')
                self.assertEqual(dest.read_bytes(), body)
                self.assertFalse(list(Path(temp).glob('*.part')))
                self.assertEqual(download(v, temp, lib, threading.Event())[1], 'Já baixado')
                self.assertEqual(getter.call_count, 1)

    def test_bad_media_and_partial_files_not_success(self):
        for body, length in [(b'<html>Access denied</html>', None), (b'\x00\x00\x00\x18ftypisom' + b'0'*80, 10000)]:
            with self.subTest(length=length), tempfile.TemporaryDirectory() as temp:
                lib = Library(Path(temp) / 'state.db')
                v = Video('123', 'https://www.kwai.com/@a/video/123', media=['https://cdn.example.com/a.mp4'])
                with patch.object(KwaiClient, 'get', return_value=Response(body, length)), patch.object(KwaiClient, 'resolve', side_effect=ValueError('indisponível')):
                    with self.assertRaises(ValueError):
                        download(v, temp, lib, threading.Event())
                self.assertFalse(list(Path(temp).glob('*.mp4')))
                self.assertFalse(list(Path(temp).glob('*.part')))

    def test_cancel_cleans_partial(self):
        with tempfile.TemporaryDirectory() as temp:
            lib = Library(Path(temp) / 'state.db')
            event = threading.Event()
            v = Video('123', 'https://www.kwai.com/@a/video/123', media=['https://cdn.example.com/a.mp4'])
            body = b'\x00\x00\x00\x18ftypisom' + b'0' * 150
            with patch.object(KwaiClient, 'get', return_value=Response(body)):
                with self.assertRaises(Cancelled):
                    download(v, temp, lib, event, lambda *_: event.set())
            self.assertFalse(list(Path(temp).glob('*.mp4')))
            self.assertFalse(list(Path(temp).glob('*.part')))


if __name__ == '__main__':
    unittest.main()
