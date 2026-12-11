import threading
import unittest
from unittest.mock import patch
from wallace_dailymotion import search,links,record
from wallace_web import create_app
import tempfile

class DailymotionTests(unittest.TestCase):
    def test_cursor_profile_and_unknown_metrics(self):
        with patch('wallace_dailymotion.get',return_value={'list':[{'id':'abc','title':'Video','duration':13}],'has_more':True}) as get:
            page=search('canal','Perfil',threading.Event(),cursor='2')
            self.assertEqual(page.cursor,'3')
            self.assertEqual(get.call_args.args[0],'user/canal/videos')
            self.assertEqual(get.call_args.args[1]['page'],2)
            self.assertIsNone(page.videos[0].likes)
            self.assertIsNone(page.videos[0].views)
        self.assertEqual(links('https://dai.ly/abc https://fake.test/video/abc'),['https://dai.ly/abc'])
    def test_retired_networks_rejected_without_requests(self):
        with tempfile.TemporaryDirectory() as root:
            app=create_app(root,'test');c=app.test_client();c.get('/?launch=test')
            for network in ('Instagram','TikTok'):
                r=c.post('/api/search',json={'network':network,'query':'teste'},headers={'X-Wallace-App':'1'})
                self.assertEqual(r.status_code,400)
            self.assertFalse(app.studio.busy)
