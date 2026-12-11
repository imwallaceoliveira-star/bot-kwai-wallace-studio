import tempfile
import unittest
from pathlib import Path
from wallace_editor import Editor

class ProfileTests(unittest.TestCase):
    def test_duplicate_archive_delete_preserve_outputs(self):
        with tempfile.TemporaryDirectory() as root:
            editor=Editor(root)
            p=editor.save(dict(name='Perfil',handle='perfil',phrase_enabled=False,headlines=[],folder=root))
            asset=editor.root/'asset.png';asset.write_bytes(b'template')
            import json
            p['template']=asset.name
            with editor.db() as db:
                db.execute('UPDATE profiles SET data=? WHERE id=?',(json.dumps(p),p['id']))
                db.execute('INSERT INTO exports VALUES (?,?,?,?,?)',(p['id'],'abc','','export.mp4',0))
            copy=editor.manage_profile(p['id'],'duplicate-profile')
            self.assertNotEqual(copy['template'],p['template'])
            self.assertEqual((editor.root/copy['template']).read_bytes(),b'template')
            self.assertEqual(editor.profile(copy['id'])['count'],0)
            self.assertEqual(editor.profile(p['id'])['folder'],root)
            editor.manage_profile(p['id'],'archive-profile')
            self.assertTrue(editor.profile(p['id'])['archived'])
            editor.manage_profile(p['id'],'restore-profile')
            self.assertFalse(editor.profile(p['id'])['archived'])
            output=Path(root)/'export.mp4';output.write_bytes(b'video')
            editor.manage_profile(p['id'],'delete-profile')
            self.assertIsNone(editor.profile(p['id']))
            self.assertEqual(output.read_bytes(),b'video')
            self.assertIsNotNone(editor.profile(copy['id']))
