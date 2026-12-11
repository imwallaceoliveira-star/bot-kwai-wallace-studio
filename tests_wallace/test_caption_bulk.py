import tempfile
import unittest
from pathlib import Path

from wallace_caption_bulk import parse_caption_blocks
from wallace_web import create_app


PROFILES = [
    dict(id='carminha', name='Carminha Vila', handle='@carminhavilareels'),
    dict(id='bibi', name='Bibi Perigosa', handle='@bibiperigosacenas'),
    dict(id='impuros', name='Impuros Reels', handle='@impurosreelsbr'),
]


class CaptionBulkParserTests(unittest.TestCase):
    def test_exact_handles_names_and_caption_mentions_keep_full_text(self):
        text=(
            'PERFIL: @carminhavilareels\n'
            'As melhores cenas ✨\nSiga @bibiperigosacenas para acompanhar!\n#Carminha\n---\n'
            'Bibi Perigosa\nA Bibi chegou!\n#Novelas\n'
            '@impurosreelsbr\nCenas de Impuros\n'
        )
        result=parse_caption_blocks(text,PROFILES)
        self.assertEqual(result['counts'],dict(found=3,not_found=0,conflicts=0,total=3))
        self.assertEqual([block['profile_id'] for block in result['blocks']],['carminha','bibi','impuros'])
        self.assertEqual(result['blocks'][0]['caption'],'As melhores cenas ✨\nSiga @bibiperigosacenas para acompanhar!\n#Carminha')
        self.assertEqual(result['blocks'][1]['caption'],'A Bibi chegou!\n#Novelas')

    def test_duplicate_and_ambiguous_names_are_never_auto_assigned(self):
        profiles=PROFILES+[dict(id='bibi2',name='Bibi Perigosa',handle='@bibi2')]
        parsed=parse_caption_blocks(
            '@bibiperigosacenas\nPrimeira\n@bibiperigosacenas\nSegunda\nBibi Perigosa\nAmbígua',profiles,
        )
        self.assertEqual(parsed['counts']['conflicts'],3)
        self.assertTrue(parsed['blocks'][0]['duplicate'])
        self.assertEqual(parsed['blocks'][2]['status'],'ambiguous')
        self.assertIsNone(parsed['blocks'][2]['profile_id'])

    def test_unknown_explicit_header_and_empty_block_are_reported(self):
        parsed=parse_caption_blocks('CONTA: @desconhecida\nLegenda\n@impurosreelsbr\n',PROFILES)
        self.assertEqual(parsed['counts']['not_found'],1)
        self.assertEqual(parsed['blocks'][0]['status'],'not_found')
        self.assertEqual(parsed['blocks'][0]['candidate_profile_ids'],[])
        self.assertEqual(parsed['blocks'][1]['status'],'empty')

    def test_unregistered_standalone_handle_does_not_start_a_block(self):
        parsed=parse_caption_blocks('@desconhecida\nTexto sem perfil\n',PROFILES)
        self.assertEqual(parsed['blocks'],[])
        self.assertEqual(len(parsed['orphan_lines']),2)

    def test_large_import_has_no_small_batch_limit(self):
        profiles=[dict(id=f'p{i}',name=f'Perfil {i}',handle=f'@perfil{i}') for i in range(150)]
        text='\n\n'.join(f'@perfil{i}\nLegenda número {i} 🎬\n#reels' for i in range(150))
        parsed=parse_caption_blocks(text,profiles)
        self.assertEqual(parsed['counts'],dict(found=150,not_found=0,conflicts=0,total=150))
        self.assertEqual(parsed['blocks'][-1]['caption'],'Legenda número 149 🎬\n#reels')


class CaptionBulkApiTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.app=create_app(self.root,token='caption-bulk-test')
        self.app.mlabs.dispatch_waiting=lambda:None
        self.profile=self.app.editor.save(dict(
            name='Perfil de teste',handle='perfil_teste',theme='white',headlines=['Não alterar headline'],
        ))
        self.other=self.app.editor.save(dict(
            name='Outro perfil',handle='outro_teste',theme='black',headlines=['Outra headline'],
        ))
        self.client=self.app.test_client()
        self.client.get('/?launch=caption-bulk-test')
        self.headers={'X-Wallace-App':'1'}

    def tearDown(self):
        self.temp.cleanup()

    def add_batch(self,batch_id,profile,status='Aguardando vaga',caption='Legenda anterior',item_status='Na fila'):
        with self.app.mlabs.db() as db:
            account=self.app.mlabs.binding(profile['id'])
            db.execute(
                '''INSERT INTO batches(id,account,handle,caption,status,publish_mode,network)
                   VALUES(?,?,?,?,?,'scheduled','instagram')''',
                (batch_id,account,profile['handle'],caption,status),
            )
            db.execute(
                'INSERT INTO items(id,batch,path,fingerprint,status) VALUES(?,?,?,?,?)',
                (batch_id+'-item',batch_id,'/tmp/test.mp4',batch_id,item_status),
            )
        return batch_id

    def apply(self,mode,profiles,batch_ids=None):
        return self.client.post('/api/mlabs/captions-bulk/apply',json=dict(
            mode=mode,profiles=profiles,batch_ids=batch_ids or [],
        ),headers=self.headers)

    def test_identification_api_and_default_only_persists_without_touching_queue(self):
        batch=self.add_batch('pending-default',self.profile)
        result=self.client.post('/api/mlabs/captions-bulk/identify',json={
            'text':'@perfil_teste\nNova legenda 🎬\n@outro_teste\nOutra legenda',
        },headers=self.headers)
        self.assertEqual(result.status_code,200,result.json)
        self.assertEqual(result.json['counts']['found'],2)
        applied=self.apply('default',[dict(profile_id=self.profile['id'],caption='Nova legenda 🎬')])
        self.assertEqual(applied.status_code,200,applied.json)
        self.assertEqual(applied.json['updated_profiles'],1)
        self.assertEqual(self.app.editor.profile(self.profile['id'])['headlines'],['Não alterar headline'])
        with self.app.mlabs.db() as db:
            self.assertEqual(self.app.mlabs.caption_for_account(self.profile['id'],db),'Nova legenda 🎬')
            self.assertEqual(db.execute('SELECT caption FROM batches WHERE id=?',(batch,)).fetchone()['caption'],'Legenda anterior')
        undone=self.client.post('/api/mlabs/captions-bulk/undo',json={'id':applied.json['operation_id']},headers=self.headers)
        self.assertEqual(undone.status_code,200,undone.json)
        with self.app.mlabs.db() as db:
            self.assertEqual(self.app.mlabs.caption_for_account(self.profile['id'],db),'')
        from wallace_mlabs import Mlabs
        reopened=Mlabs(self.root)
        with reopened.db() as db:
            self.assertEqual(reopened.caption_for_account(self.profile['id'],db),'')

    def test_screen_state_lists_profiles_safe_pending_batches_and_history(self):
        safe=self.add_batch('listed-safe',self.profile)
        active=self.add_batch('listed-active',self.profile)
        with self.app.mlabs.db() as db:
            db.execute('INSERT INTO runtime(batch,pid,account) VALUES(?,?,?)',
                       (active,999999,self.app.mlabs.binding(self.profile['id'])))
        applied=self.apply('default',[dict(profile_id=self.profile['id'],caption='Histórico visível')])
        self.assertEqual(applied.status_code,200,applied.json)
        state=self.client.get('/api/mlabs/captions-bulk')
        self.assertEqual(state.status_code,200,state.json)
        profile=next(item for item in state.json['profiles'] if item['id']==self.profile['id'])
        self.assertTrue(profile['linked'])
        self.assertEqual(profile['caption'],'Histórico visível')
        self.assertEqual([batch['id'] for batch in state.json['pending_batches']],[safe])
        history=self.client.get('/api/mlabs/captions-bulk/history?limit=10')
        self.assertEqual(history.status_code,200,history.json)
        self.assertEqual(history.json['history'][0]['versions'][0]['new_value'],'Histórico visível')

    def test_batch_records_independent_profile_failure_and_keeps_successful_profile(self):
        bridge=self.app.mlabs
        original_binding=bridge.binding
        def binding(profile_id):
            if profile_id==self.other['id']:
                raise ValueError('Conta mLabs ainda não conectada.')
            return original_binding(profile_id)
        bridge.binding=binding
        applied=self.apply('default',[
            dict(profile_id=self.profile['id'],caption='Legenda válida'),
            dict(profile_id=self.other['id'],caption='Legenda sem vínculo'),
        ])
        self.assertEqual(applied.status_code,200,applied.json)
        self.assertEqual(applied.json['updated_profiles'],1)
        self.assertEqual(applied.json['errors'],1)
        self.assertEqual(applied.json['profile_errors'][0]['error'],'Conta mLabs ainda não conectada.')
        bridge.binding=original_binding
        with bridge.db() as db:
            self.assertEqual(bridge.caption_for_account(self.profile['id'],db),'Legenda válida')
            self.assertEqual(bridge.caption_for_account(self.other['id'],db),'')

    def test_mass_apply_handles_one_hundred_profiles(self):
        updates=[]
        profiles=[]
        for index in range(100):
            profile=self.app.editor.save(dict(
                name=f'Perfil em lote {index}',handle=f'lote_{index}',theme='white',headlines=[f'Headline {index}'],
            ))
            profiles.append(profile)
            updates.append(dict(profile_id=profile['id'],caption=f'Legenda em lote {index} 🎬'))
        applied=self.apply('default',updates)
        self.assertEqual(applied.status_code,200,applied.json)
        self.assertEqual(applied.json['updated_profiles'],100)
        with self.app.mlabs.db() as db:
            for profile,update in zip(profiles,updates):
                self.assertEqual(self.app.mlabs.caption_for_account(profile['id'],db),update['caption'])

    def test_validator_warns_when_a_caption_was_used_before(self):
        first=self.apply('default',[dict(profile_id=self.profile['id'],caption='Legenda reaproveitada')])
        self.assertEqual(first.status_code,200,first.json)
        undo=self.client.post('/api/mlabs/captions-bulk/undo',json={'id':first.json['operation_id']},headers=self.headers)
        self.assertEqual(undo.status_code,200,undo.json)
        checked=self.client.post('/api/mlabs/captions-bulk/validate',json={
            'profiles':[dict(profile_id=self.profile['id'],caption='Legenda reaproveitada')],
        },headers=self.headers)
        self.assertEqual(checked.status_code,200,checked.json)
        self.assertTrue(any('usada anteriormente' in warning for warning in checked.json['results'][0]['warnings']))

    def test_update_default_and_only_safe_pending_queue_items(self):
        safe=self.add_batch('safe-batch',self.profile)
        active=self.add_batch('active-batch',self.profile)
        finished=self.add_batch('finished-batch',self.profile,status='Concluído',item_status='Concluído')
        with self.app.mlabs.db() as db:
            db.execute('INSERT INTO runtime(batch,pid,account) VALUES(?,?,?)',
                       (active,999999,self.app.mlabs.binding(self.profile['id'])))
        applied=self.apply('default_and_pending',[dict(profile_id=self.profile['id'],caption='Nova legenda')])
        self.assertEqual(applied.status_code,200,applied.json)
        with self.app.mlabs.db() as db:
            captions={row['id']:row['caption'] for row in db.execute('SELECT id,caption FROM batches')}
        self.assertEqual(captions[safe],'Nova legenda')
        self.assertEqual(captions[active],'Legenda anterior')
        self.assertEqual(captions[finished],'Legenda anterior')

    def test_future_automated_publication_reads_the_saved_profile_caption(self):
        applied=self.apply('default',[dict(profile_id=self.profile['id'],caption='Legenda usada no próximo envio 🎬')])
        self.assertEqual(applied.status_code,200,applied.json)
        prepared=self.root/'prepared-reel.mp4'
        prepared.write_bytes(b'local test video')
        bridge=self.app.mlabs
        bridge.register_auto_pipeline('future-caption',self.profile)
        pipeline=dict(id='future-caption',profile=self.profile['id'],delivery_mode='schedule',schedule_variant='standard')
        render=dict(status='Concluído',results=[dict(state='Concluído',path=str(prepared))])
        from unittest.mock import patch
        with patch.object(bridge,'ensure_calendar_fresh'),patch.object(bridge,'dispatch_waiting'):
            batch_ids=bridge.schedule_auto_pipeline(pipeline,render)
        self.assertEqual(len(batch_ids),1)
        with bridge.db() as db:
            batch=db.execute('SELECT caption,status FROM batches WHERE id=?',(batch_ids[0],)).fetchone()
        self.assertEqual(batch['caption'],'Legenda usada no próximo envio 🎬')
        self.assertEqual(batch['status'],'Aguardando vaga')

    def test_selected_pending_updates_only_selected_items_and_undo_is_guarded(self):
        selected=self.add_batch('selected-batch',self.profile)
        other=self.add_batch('other-batch',self.other)
        applied=self.apply('selected_pending',[
            dict(profile_id=self.profile['id'],caption='Legenda selecionada'),
            dict(profile_id=self.other['id'],caption='Outra selecionada'),
        ],[selected])
        self.assertEqual(applied.status_code,200,applied.json)
        with self.app.mlabs.db() as db:
            captions={row['id']:row['caption'] for row in db.execute('SELECT id,caption FROM batches')}
            self.assertEqual(self.app.mlabs.caption_for_account(self.profile['id'],db),'')
        self.assertEqual(captions[selected],'Legenda selecionada')
        self.assertEqual(captions[other],'Legenda anterior')
        undone=self.client.post('/api/mlabs/captions-bulk/undo',json={'id':applied.json['operation_id']},headers=self.headers)
        self.assertEqual(undone.status_code,200,undone.json)
        with self.app.mlabs.db() as db:
            self.assertEqual(db.execute('SELECT caption FROM batches WHERE id=?',(selected,)).fetchone()['caption'],'Legenda anterior')

    def test_undo_refuses_to_overwrite_a_batch_that_changed_after_apply(self):
        batch=self.add_batch('changed-after-apply',self.profile)
        applied=self.apply('default_and_pending',[dict(profile_id=self.profile['id'],caption='Legenda nova')])
        with self.app.mlabs.db() as db:
            db.execute('UPDATE batches SET caption=? WHERE id=?',('Edição posterior',batch))
        undone=self.client.post('/api/mlabs/captions-bulk/undo',json={'id':applied.json['operation_id']},headers=self.headers)
        self.assertEqual(undone.status_code,409,undone.json)
        with self.app.mlabs.db() as db:
            self.assertEqual(db.execute('SELECT caption FROM batches WHERE id=?',(batch,)).fetchone()['caption'],'Edição posterior')
            self.assertEqual(self.app.mlabs.caption_for_account(self.profile['id'],db),'Legenda nova')

    def test_validation_rejects_empty_and_over_limit_without_changing_profiles(self):
        empty=self.apply('default',[dict(profile_id=self.profile['id'],caption='  ')])
        long=self.apply('default',[dict(profile_id=self.profile['id'],caption='x'*2201)])
        self.assertEqual(empty.status_code,400)
        self.assertEqual(long.status_code,400)
        with self.app.mlabs.db() as db:
            self.assertEqual(self.app.mlabs.caption_for_account(self.profile['id'],db),'')


if __name__=='__main__':
    unittest.main()
