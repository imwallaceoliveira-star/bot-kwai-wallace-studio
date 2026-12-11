import tempfile
import unittest

from wallace_web import create_app


class AdsTests(unittest.TestCase):
    def test_inventory_capture_exceeds_ad_limit_and_survives_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            app=create_app(directory,token='ads-test')
            client=app.test_client();client.get('/?launch=ads-test')
            profiles=[app.editor.save(dict(name=f'Perfil {i}',handle=f'perfil{i}',theme='white',headlines=['Frase'])) for i in range(32)]
            for index,profile in enumerate(profiles):
                result=client.post('/api/ads/capture',json=dict(id=profile['id'],handle=profile['handle'],followers=index*100,status='ok',requestId='inventory-test'),headers={'X-Wallace-App':'1'})
                self.assertEqual(result.status_code,200,result.text)
            state=client.get('/api/ads/state').json
            self.assertEqual(len(state['metrics']),32)
            self.assertEqual(state['metrics'][profiles[0]['id']]['followers'],0)
            self.assertTrue(state['metrics'][profiles[-1]['id']]['capturedAt'])
            from wallace_ads import Ads
            self.assertEqual(len(Ads(directory).state(app.editor)['metrics']),32)
            self.assertEqual(state['listings'],[])

    def test_inventory_partial_capture_preserves_price_posts_and_last_good_reading(self):
        with tempfile.TemporaryDirectory() as directory:
            app=create_app(directory,token='ads-test')
            profile=app.editor.save(dict(name='Perfil',handle='perfil',theme='white',headlines=['Frase']))
            ads=app.ads
            with ads.db() as db:
                db.execute('INSERT INTO metrics(profile_id,posts,followers,following,price) VALUES(?,?,?,?,?)',(profile['id'],42,1200,10,'400,00'))
            reading=dict(id=profile['id'],handle='@perfil',followers=2500,status='ok',requestId='request-1')
            result=ads.capture(reading,app.editor)
            self.assertEqual((result['posts'],result['followers'],result['price']),(42,2500,'400,00'))
            self.assertEqual(ads.capture(reading,app.editor)['capturedAt'],result['capturedAt'])
            missing=ads.capture(dict(reading,followers=None,status='missing',requestId='request-2'),app.editor)
            self.assertEqual(missing['followers'],2500)
            self.assertEqual(missing['capturedAt'],result['capturedAt'])
            self.assertEqual(missing['captureStatus'],'missing')
            with self.assertRaises(ValueError):ads.capture(dict(reading,handle='outra'),app.editor)
            with self.assertRaises(ValueError):ads.capture(dict(reading,followers=-1),app.editor)

    def test_abbreviated_capture_stays_approximate_and_requires_manual_price(self):
        with tempfile.TemporaryDirectory() as directory:
            app=create_app(directory,token='ads-test')
            profile=app.editor.save(dict(name='Perfil',handle='perfil',theme='white',headlines=['Frase']))
            ads=app.ads
            exact=ads.capture(dict(id=profile['id'],handle='perfil',followers=10342,status='ok',requestId='exact'),app.editor)
            approximate=ads.capture(dict(id=profile['id'],handle='perfil',followers=None,followersLabel='10.3 mil',status='approximate',requestId='approx'),app.editor)
            self.assertEqual(approximate['followers'],10342)  # old exact value is retained only as history
            self.assertEqual(approximate['followersLabel'],'10,3 mil')
            self.assertEqual(approximate['captureStatus'],'approximate')
            self.assertTrue(approximate['capturedAt'])
            state=ads.state(app.editor)
            self.assertEqual(state['metrics'][profile['id']]['followersLabel'],'10,3 mil')
            self.assertEqual(state['metrics'][profile['id']]['captureStatus'],'approximate')
            with self.assertRaises(ValueError):
                ads.capture(dict(id=profile['id'],handle='perfil',followers=10300,followersLabel='10,3 mil',status='approximate',requestId='bad'),app.editor)

            body=dict(title='Lista',accounts=[dict(id='approx',profileId=profile['id'],sourceName='Perfil',sourceHandle='@perfil',posts=12,followers=None,followersLabel='10,3 mil',followersApproximate=True,following=None,price='275',priceMode='manual')],items=[])
            client=app.test_client();client.get('/?launch=ads-test')
            listing=client.post('/api/ads/save',json=body,headers={'X-Wallace-App':'1'})
            self.assertEqual(listing.status_code,200,listing.text)
            saved=ads.state(app.editor)['listings'][0]['accounts'][0]
            self.assertIsNone(saved['followers'])
            self.assertEqual(saved['followersLabel'],'10,3 mil')
            self.assertTrue(saved['followersApproximate'])
            self.assertEqual(saved['priceMode'],'manual')
            self.assertEqual(saved['price'],'275')
            self.assertEqual(ads.state(app.editor)['metrics'][profile['id']]['followers'],10342)

    def test_approximate_saved_count_cannot_keep_an_automatic_price(self):
        from wallace_ads import _account
        account=_account(dict(id='approx',profileId=None,sourceName='Perfil',sourceHandle='@perfil',followers=None,followersLabel='10,3 mil',followersApproximate=True,price='400',priceMode='auto'))
        self.assertEqual(account['followers'],None)
        self.assertEqual(account['price'],'')
        self.assertEqual(account['priceMode'],'manual')

    def test_existing_editor_profiles_make_one_saved_ad_with_real_metrics(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, token='ads-test')
            first = app.editor.save(dict(name='Primeira', handle='@primeira', theme='white', headlines=['Frase']))
            second = app.editor.save(dict(name='Segunda', handle='@segunda', theme='white', headlines=['Frase']))
            client = app.test_client()
            client.get('/?launch=ads-test')
            state = client.get('/api/ads/state').json
            self.assertEqual({p['id'] for p in state['profiles']}, {first['id'], second['id']})
            self.assertEqual(state['metrics'], {})
            accounts = [
                dict(id='one', profileId=first['id'], sourceName=first['name'], sourceHandle=first['handle'], avatarDataUrl='', posts=33, followers=27300, following=None, price='650,00', isNew=True),
                dict(id='two', profileId=second['id'], sourceName=second['name'], sourceHandle=second['handle'], avatarDataUrl='', posts=42, followers=12800, following=None, price='400,00', isNew=False),
            ]
            body = dict(title='Páginas disponíveis', accounts=accounts, cta='Interessados chama no pv', items=[dict(icon='check', text='Status verde')], showFollowing=False)
            saved = client.post('/api/ads/save', json=body, headers={'X-Wallace-App': '1'})
            self.assertEqual(saved.status_code, 200, saved.text)
            listing_id = saved.json['id']
            state = client.get('/api/ads/state').json
            self.assertEqual(len(state['listings']), 1)
            self.assertEqual([a['followers'] for a in state['listings'][0]['accounts']], [27300, 12800])
            self.assertEqual(state['metrics'][first['id']]['posts'], 33)
            body['id'] = listing_id
            body['accounts'][0]['followers'] = 28000
            updated = client.post('/api/ads/save', json=body, headers={'X-Wallace-App': '1'})
            self.assertEqual(updated.status_code, 200, updated.text)
            state = client.get('/api/ads/state').json
            self.assertEqual(len(state['listings']), 1)
            self.assertEqual(state['metrics'][first['id']]['followers'], 28000)
            removed = client.post('/api/ads/delete', json={'id': listing_id}, headers={'X-Wallace-App': '1'})
            self.assertEqual(removed.status_code, 200, removed.text)
            self.assertEqual(client.get('/api/ads/state').json['listings'], [])

    def test_bad_avatar_and_bad_metrics_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, token='ads-test')
            client = app.test_client()
            client.get('/?launch=ads-test')
            body = dict(accounts=[dict(id='one', profileId=None, sourceName='Manual', sourceHandle='', avatarDataUrl='https://example.com/avatar.png', posts=1, followers=2, following=None, price='10,00', isNew=False)], items=[])
            response = client.post('/api/ads/save', json=body, headers={'X-Wallace-App': '1'})
            self.assertEqual(response.status_code, 400)
            body['accounts'][0]['avatarDataUrl'] = ''
            body['accounts'][0]['followers'] = -1
            response = client.post('/api/ads/save', json=body, headers={'X-Wallace-App': '1'})
            self.assertEqual(response.status_code, 400)


if __name__ == '__main__':
    unittest.main()
