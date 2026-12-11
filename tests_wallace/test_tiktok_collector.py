import tempfile
import unittest

from wallace_tiktok_collector import prepare_import, tiktok_video_url
from wallace_web import create_app


class TikTokCollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app(self.temp.name, token='test-session')
        self.client = self.app.test_client()
        self.client.get('/?launch=test-session')

    def tearDown(self):
        self.temp.cleanup()

    def post(self, path, data):
        return self.client.post('/api/' + path, json=data, headers={'X-Wallace-App': '1'})

    def test_accepts_only_canonical_tiktok_video_urls(self):
        url, handle, video_id = tiktok_video_url('https://www.tiktok.com/@criador/video/7251234567890123456?lang=pt-BR')
        self.assertEqual(url, 'https://www.tiktok.com/@criador/video/7251234567890123456')
        self.assertEqual(handle, 'criador')
        self.assertEqual(video_id, '7251234567890123456')
        for invalid in ('http://www.tiktok.com/@criador/video/7251234567890123456',
                        'https://example.com/@criador/video/7251234567890123456',
                        'https://www.tiktok.com/@criador/photo/7251234567890123456'):
            with self.assertRaises(ValueError):
                tiktok_video_url(invalid)

    def test_imports_public_page_selection_as_tiktok_explore_results(self):
        response = self.post('tiktok-collector/import', {
            'query': 'novela', 'mode': 'Palavra-chave',
            'videos': [
                {'url': 'https://www.tiktok.com/@criador/video/7251234567890123456',
                 'title': 'Cena da novela', 'coverUrl': 'https://p16-sign.tiktokcdn.com/cover.jpg', 'views': 2300},
                {'url': 'https://www.tiktok.com/@criador/video/7251234567890123456',
                 'title': 'Duplicado'},
                {'url': 'https://example.com/falso', 'title': 'Rejeitado'},
            ],
        })
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['imported'], 1)
        self.assertEqual(response.get_json()['duplicates'], 0)
        self.assertEqual(response.get_json()['rejected'], 1)
        self.assertEqual(self.app.studio.current, ['tiktok_7251234567890123456'])
        self.assertEqual(self.app.studio.context, {'query': 'novela', 'mode': 'Palavra-chave', 'network': 'TikTok', 'provider': 'extension'})
        video = self.app.studio.records['tiktok_7251234567890123456']
        self.assertEqual(video.views, 2300)
        self.assertEqual(video.source, 'TikTok')
        self.assertEqual(video.covers, ['https://p16-sign.tiktokcdn.com/cover.jpg'])

    def test_import_rejects_empty_or_oversized_selection(self):
        self.assertEqual(self.post('tiktok-collector/import', {'videos': []}).status_code, 400)
        videos = [{'url': f'https://www.tiktok.com/@creator/video/{7251234567890123456+i}'} for i in range(101)]
        self.assertEqual(self.post('tiktok-collector/import', {'videos': videos}).status_code, 400)

    def test_prepare_import_uses_safe_fallback_for_external_cover(self):
        _, _, videos, _ = prepare_import({'videos': [
            {'url': 'https://www.tiktok.com/@creator/video/7251234567890123456',
             'coverUrl': 'https://attacker.example/track.png'}
        ]})
        self.assertEqual(videos[0].covers, [])


if __name__ == '__main__':
    unittest.main()
