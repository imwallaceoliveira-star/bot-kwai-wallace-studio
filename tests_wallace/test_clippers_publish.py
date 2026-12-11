"""Safe offline tests; never contact actual mLabs."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from wallace_clippers_publish import validate_request, raw_assets
from wallace_mlabs_advanced import apply_advanced

class SafeClippersTests(unittest.TestCase):
    def test_missing_confirm_fails(self):
        with self.assertRaisesRegex(ValueError,'Confirme'):
            validate_request(dict(profile='a',asset='a'*24,caption='OK',mode='now'))

    def test_invalid_collab_fails(self):
        with self.assertRaisesRegex(ValueError,'colaborador'):
            validate_request(dict(confirm=True,profile='p',asset='a'*24,
                                  caption='Teste com direitos autorizados',mode='now',collaborator='@invalid espaço'))

    def test_validate_instagram_campaign(self):
        result=validate_request(dict(confirm=True,profile='p',asset='a'*24,
                                     caption='Legenda de campanha #teste',
                                     mode='scheduled',when='2026-10-21T15:00',
                                     collaborator='@colaborador.test',music='Musica da campanha'))
        self.assertEqual(result['music'],'Musica da campanha')
        self.assertEqual(result['collaborator'],'@colaborador.test')
        self.assertEqual(result['when'].hour,15)

    def test_raw_assets_only_saved_raw_mp4(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            keep=root/'clippers_raw_abc.mp4';keep.write_bytes(b'\0'*2020)
            normal=root/'reel_def.mp4';normal.write_bytes(b'\0'*2020)
            editor=Mock()
            editor.root=root
            editor.profiles.return_value=[
                {'id':'a','platform':'instagram','identity_mode':'raw_clippers'},
                {'id':'b','platform':'instagram','identity_mode':'template'},
                {'id':'c','platform':'facebook_page','identity_mode':'raw_clippers'}
            ]
            class DB:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def execute(self,*args):
                    if 'clippers_assets' in args[0]:
                        class Empty:
                            def fetchall(self):return []
                        return Empty()
                    class Rows:
                        def fetchall(self):return [
                            ('a',str(keep),1000),('a',str(normal),1001),('b',str(keep),1002),
                            ('c',str(keep),1003)]
                    return Rows()
            editor.db.return_value=DB()
            profiles,items=raw_assets(editor)
            self.assertEqual(set(profiles),{'a'})
            self.assertEqual(len(items),1)
            self.assertEqual(items[0]['filename'],'clippers_raw_abc.mp4')

    def test_advanced_no_option_is_noop(self):
        page=Mock()
        self.assertEqual(apply_advanced(page,{}),dict(music_requested=False,collaborator_requested=False))
        page.assert_not_called()

    def test_advanced_unknown_ui_aborts(self):
        page=Mock()
        page.get_by_role.return_value.count.return_value=0
        page.get_by_text.return_value.filter.return_value.count.return_value=0
        with self.assertRaises(RuntimeError):
            apply_advanced(page,dict(music='Teste'))

if __name__=='__main__':unittest.main()
