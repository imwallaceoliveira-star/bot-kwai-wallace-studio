from unittest.mock import patch, Mock
from types import SimpleNamespace
import unittest
import test_web

class ProductivityTests(unittest.TestCase):
    setUp = test_web.WebTests.setUp
    tearDown = test_web.WebTests.tearDown
    wait = test_web.WebTests.wait
    seed = test_web.WebTests.seed
    def test_transfer_only_successes_and_reused_files(self):
        self.seed()
        editor=SimpleNamespace(sources={})
        path=__import__('pathlib').Path(self.temp.name)/'ok.mp4'
        path.write_bytes(b'local')
        def add(paths,cancel):
            editor.sources['digest']=dict(path=str(path.resolve()))
        editor.add=Mock(side_effect=add)
        with patch('wallace_web.download',return_value=(path,'Já baixado')):
            self.app.studio.batch(['123'],self.temp.name,'',editor)
            self.wait()
        self.assertEqual(self.app.studio.editor_transfer['ids'],['digest'])
        editor.add.assert_called_once()
        with patch('wallace_web.download',side_effect=ValueError('download falhou')):
            self.app.studio.batch(['123'],self.temp.name,'',editor)
            self.wait()
        self.assertEqual(self.app.studio.editor_transfer['ids'],[])
        self.assertEqual(editor.add.call_count,1)

    def test_hover_range_forwarded_and_resources_closed(self):
        self.seed()
        response=Mock(status_code=206,headers={'Content-Type':'video/mp4','Content-Range':'bytes 0-2/3','Content-Length':'3'})
        response.iter_content.return_value=iter([b'abc'])
        with patch('wallace_hover.KwaiClient') as client:
            client.return_value.session.headers={}
            client.return_value.get.return_value=response
            result=self.client.get('/api/hover/123',headers={'Range':'bytes=0-2'})
            self.assertEqual(result.status_code,206)
            self.assertEqual(result.data,b'abc')
            self.assertEqual(client.return_value.session.headers['Range'],'bytes=0-2')
            result.close()
            response.close.assert_called()
            client.return_value.session.close.assert_called()
        self.assertEqual(self.client.get('/api/hover/missing').status_code,404)
        self.assertEqual(self.app.test_client().get('/api/hover/123').status_code,403)
