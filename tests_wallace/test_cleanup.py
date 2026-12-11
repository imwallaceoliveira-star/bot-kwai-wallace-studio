import json
import tempfile
import time
import unittest
from pathlib import Path

from wallace_cleanup import Cleanup,RETENTION_SECONDS
from wallace_editor import Editor
from wallace_mlabs import Mlabs


class CleanupTests(unittest.TestCase):
    def test_profile_and_edited_folders_disappear_only_when_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);editor=Editor(root);mlabs=Mlabs(root)
            cleaner=Cleanup(root,editor,mlabs)
            source_dir=root/'downloads'/'@perfil';edit_dir=root/'downloads'/'@perfil_editados'
            source_dir.mkdir(parents=True);edit_dir.mkdir(parents=True)
            original=source_dir/'original.mp4';original.write_bytes(b'original')
            keep=source_dir/'nao-enviado.mp4';keep.write_bytes(b'keep')
            output=edit_dir/'reel.mp4';output.write_bytes(b'edited')
            cleaner.track(original,'original');cleaner.track(output,'edit')
            cleaner.export_completed({'sources':{'source':{'path':str(original)}}},
                                     [{'id':'source','state':'Concluído','path':str(output)}])
            with mlabs.db() as db:
                db.execute("INSERT INTO batches(id,account,handle,caption,status,publish_at,publish_mode) VALUES('batch','account','@perfil','','Concluído','[null]','now')")
                db.execute("INSERT INTO items VALUES('item','batch',?,'fingerprint','Agendado na mLabs')",(str(output),))
            with cleaner.db() as db:
                db.execute('UPDATE files SET eligible=? WHERE path=?',(time.time()-RETENTION_SECONDS-1,str(original)))
                db.execute('UPDATE files SET accepted=? WHERE path=?',(time.time()-1,str(output)))
            cleaner.sweep()
            self.assertFalse(original.exists())
            self.assertFalse(output.exists())
            self.assertTrue(keep.exists())
            self.assertTrue(source_dir.exists())
            keep.unlink()
            cleaner.sweep()
            self.assertFalse(source_dir.exists())
            self.assertFalse(edit_dir.exists())

    def test_paused_render_keeps_original_profile_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);editor=Editor(root);mlabs=Mlabs(root)
            cleaner=Cleanup(root,editor,mlabs)
            folder=root/'downloads'/'@perfil';folder.mkdir(parents=True)
            original=folder/'original.mp4';original.write_bytes(b'original')
            cleaner.track(original,'original')
            with editor.db() as db:
                db.execute("INSERT INTO render_queue(id,profile,handle,payload,status,created) VALUES('queued','profile','@perfil',?,'Pausado',0)",
                           (json.dumps({'sources':{'s':{'path':str(original)}}}),))
            with cleaner.db() as db:db.execute('UPDATE files SET eligible=? WHERE path=?',(time.time()-RETENTION_SECONDS-1,str(original)))
            cleaner.sweep()
            self.assertTrue(original.exists())
            self.assertTrue(folder.exists())

    def test_only_owned_original_is_removed_after_success_and_grace_period(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);editor=Editor(root);mlabs=Mlabs(root)
            cleaner=Cleanup(root,editor,mlabs)
            original=root/'downloaded.mp4';original.write_bytes(b'original')
            manual=root/'manual.mp4';manual.write_bytes(b'manual')
            output=root/'edited.mp4';output.write_bytes(b'edited')
            cleaner.track(original,'original')
            cleaner.export_completed({'sources':{'source':{'path':str(original)}}},
                                     [{'id':'source','state':'Concluído','path':str(output)}])
            cleaner.sweep()
            self.assertTrue(original.exists())
            with cleaner.db() as db:db.execute('UPDATE files SET eligible=? WHERE path=?',(time.time()-3601,str(original)))
            cleaner.sweep()
            self.assertFalse(original.exists())
            self.assertTrue(manual.exists())
            self.assertTrue(output.exists())

    def test_edit_waits_for_confirmed_mlabs_and_retention(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);editor=Editor(root);mlabs=Mlabs(root)
            cleaner=Cleanup(root,editor,mlabs)
            output=root/'edited.mp4';output.write_bytes(b'edited')
            cleaner.track(output,'edit')
            cleaner.sweep()
            self.assertTrue(output.exists())
            with mlabs.db() as db:
                db.execute("INSERT INTO batches(id,account,handle,caption,status,publish_at,publish_mode) VALUES('batch','account','@a','','Concluído','[null]','now')")
                db.execute("INSERT INTO items VALUES('item','batch',?,'fingerprint','Conferir resultado')",(str(output),))
            with cleaner.db() as db:db.execute('UPDATE files SET accepted=? WHERE path=?',(time.time()-RETENTION_SECONDS-1,str(output)))
            cleaner.sweep()
            self.assertTrue(output.exists())
            with mlabs.db() as db:db.execute("UPDATE items SET status='Enviado para publicação na mLabs' WHERE id='item'")
            cleaner.sweep()
            self.assertFalse(output.exists())
