"""Local drafts for account-sale images. Profile statistics are user supplied."""
from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from flask import jsonify, request, send_file


def _text(value, limit):
    if not isinstance(value, str):
        raise ValueError('Texto inválido no anúncio.')
    return value.strip()[:limit]


def _count(value, label):
    if value is None or value == '':
        return None
    if isinstance(value, bool):
        raise ValueError(f'{label} inválido.')
    try:
        parsed = int(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f'{label} inválido.') from None
    if parsed < 0 or parsed > 1_000_000_000:
        raise ValueError(f'{label} fora do limite.')
    return parsed


def _follower_label(value):
    if not isinstance(value, str):
        return ''
    value = ' '.join(value.strip().split())
    match = re.fullmatch(r'(\d{1,3}(?:[.,]\d{1,2})?)\s*(mil|mi)', value, re.IGNORECASE)
    if not match:
        return ''
    return f"{match.group(1).replace('.', ',')} {match.group(2).lower()}"


def _account(value):
    if not isinstance(value, dict):
        raise ValueError('Conta inválida no anúncio.')
    avatar = _text(value.get('avatarDataUrl', ''), 100_001)
    if avatar and (not avatar.startswith('data:image/jpeg;base64,') or len(avatar) > 100_000):
        raise ValueError('A foto deve ser JPEG e ter no máximo 100 KB.')
    profile_id = _text(value.get('profileId') or '', 64)
    price = _text(value.get('price', ''), 32)
    price_mode = value.get('priceMode')
    if price_mode not in ('auto', 'manual'):
        price_mode = 'manual' if price else 'auto'
    if price and not re.fullmatch(r'(?:R\$\s*)?\d[\d., ]*', price, re.IGNORECASE):
        raise ValueError('Preço inválido.')
    followers = _count(value.get('followers'), 'Seguidores')
    followers_approximate = value.get('followersApproximate') is True
    followers_label = _follower_label(value.get('followersLabel', '')) if followers_approximate else ''
    if followers_approximate:
        if followers is not None or not followers_label:
            raise ValueError('Seguidores aproximados precisam de uma abreviação válida, sem número exato.')
        # An abbreviated count never produces an automatic price.
        if price_mode != 'manual':
            price = ''
        price_mode = 'manual'
    censor = value.get('censor')
    if censor is not None:
        if not isinstance(censor, dict):
            raise ValueError('Área de censura inválida.')
        try:
            censor = {key: float(censor[key]) for key in ('x', 'y', 'w', 'h')}
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ValueError('Área de censura inválida.') from None
        if (not all(math.isfinite(number) for number in censor.values())
                or censor['x'] < 0 or censor['y'] < 0 or censor['w'] <= 0 or censor['h'] <= 0
                or censor['x'] + censor['w'] > 1 or censor['y'] + censor['h'] > 1):
            raise ValueError('Área de censura inválida.')
    return dict(
        id=_text(value.get('id', ''), 80),
        profileId=profile_id or None,
        sourceName=_text(value.get('sourceName', ''), 80),
        sourceHandle=_text(value.get('sourceHandle', ''), 80),
        avatarDataUrl=avatar,
        posts=_count(value.get('posts'), 'Posts'),
        followers=followers,
        followersLabel=followers_label,
        followersApproximate=followers_approximate,
        following=_count(value.get('following'), 'Seguindo'),
        price=price,
        priceMode=price_mode,
        isNew=value.get('isNew') is True,
        censor=censor,
    )


class Ads:
    def __init__(self, root):
        self.path = Path(root) / 'wallace_ads.sqlite3'
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS listings(id INTEGER PRIMARY KEY, title TEXT NOT NULL, payload TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
            db.execute('CREATE TABLE IF NOT EXISTS metrics(profile_id TEXT PRIMARY KEY, posts INTEGER, followers INTEGER, following INTEGER, price TEXT NOT NULL DEFAULT "")')
            columns={row[1] for row in db.execute('PRAGMA table_info(metrics)')}
            for column in ('captured_at','capture_status','capture_request','followers_label','capture_message'):
                if column not in columns:
                    db.execute(f'ALTER TABLE metrics ADD COLUMN {column} TEXT NOT NULL DEFAULT ""')
            # Older extension builds could save the first bare tooltip number
            # (usually 0/1) as an exact follower count. Do not present those
            # values as real after the next backend start; they remain in the
            # row for audit but must be captured again.
            db.execute("UPDATE metrics SET capture_status='needs_attention', capture_message='Leitura antiga 0/1 descartada; capture novamente para obter a contagem real.' WHERE capture_status='ok' AND followers IS NOT NULL AND followers<=1 AND (capture_message IS NULL OR capture_message='')")

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path)
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def state(self, editor):
        with self.db() as db:
            db.row_factory = sqlite3.Row
            listings = [dict(id=r['id'], title=r['title'], created=r['created'], **json.loads(r['payload'])) for r in db.execute('SELECT * FROM listings ORDER BY id DESC LIMIT 40')]
            metrics = {r['profile_id']: dict(posts=r['posts'], followers=r['followers'], following=r['following'], price=r['price'],followersLabel=r['followers_label'],capturedAt=r['captured_at'],captureStatus=r['capture_status'],captureMessage=r['capture_message']) for r in db.execute('SELECT * FROM metrics')}
        catalog=editor.profile_catalog() if hasattr(editor,'profile_catalog') else editor.profiles()
        profiles = [dict(id=p['id'], name=p['name'], handle=p['handle'], avatar=bool(p.get('avatar')), archived=bool(p.get('archived'))) for p in catalog]
        return dict(profiles=profiles, listings=listings, metrics=metrics)

    def capture(self, data, editor):
        if not isinstance(data,dict):
            raise ValueError('Leitura inválida.')
        profile=editor.profile(data.get('id'))
        if not profile or str(data.get('handle','')).strip().lstrip('@').lower()!=profile['handle'].strip().lstrip('@').lower():
            raise ValueError('O perfil da leitura não corresponde ao cadastro do Studio.')
        counts={key:_count(data.get(key),key) for key in ('posts','followers','following')}
        status=data.get('status')
        followers_label=_follower_label(data.get('followersLabel',''))
        if status not in ('ok','approximate','missing','needs_attention'):
            raise ValueError('Estado da leitura inválido.')
        if status=='approximate' and (counts['followers'] is not None or not followers_label):
            raise ValueError('Leitura aproximada precisa conter apenas uma abreviação válida de seguidores.')
        request_id=_text(data.get('requestId',''),100)
        now=datetime.now(timezone.utc).isoformat(timespec='seconds')
        with self.db() as db:
            db.row_factory=sqlite3.Row
            prior=db.execute('SELECT * FROM metrics WHERE profile_id=?',(profile['id'],)).fetchone()
            if prior and request_id and prior['capture_request']==request_id and prior['capture_status']==status and all(counts[k] is None or prior[k]==counts[k] for k in counts) and (status!='approximate' or prior['followers_label']==followers_label):
                return dict(posts=prior['posts'],followers=prior['followers'],following=prior['following'],price=prior['price'],followersLabel=prior['followers_label'],capturedAt=prior['captured_at'],captureStatus=status,captureMessage=prior['capture_message'])
            suspicious = ''
            if status == 'ok' and counts['followers'] is not None and prior and prior['followers'] is not None:
                previous = int(prior['followers'])
                current = int(counts['followers'])
                # A real profile can change, but a drop from a stored value to
                # 0/1 (or below one fifth) is the signature of Instagram's
                # unrelated tooltip number. Keep the last valid reading and
                # force a visible recapture instead of freezing bad data.
                if previous >= 10 and (current <= 1 or current * 5 < previous):
                    suspicious = f'Leitura suspeita ({current:,} seguidores) descartada; última leitura válida: {previous:,}. Capture novamente.'
                    status = 'needs_attention'
            # Only successful readings replace numbers; a failed capture keeps the last known values.
            values={key:counts[key] if status=='ok' and counts[key] is not None else (prior[key] if prior else None) for key in counts}
            captured=now if status=='approximate' or status=='ok' and counts['followers'] is not None else (prior['captured_at'] if prior else '')
            stored_label=followers_label if status=='approximate' else ('' if status=='ok' and counts['followers'] is not None else (prior['followers_label'] if prior else ''))
            message=suspicious or ('' if status in ('ok','approximate') else 'O Instagram não exibiu uma leitura confiável nesta tentativa.')
            price=prior['price'] if prior else ''
            db.execute('INSERT INTO metrics(profile_id,posts,followers,following,price,captured_at,capture_status,capture_request,followers_label,capture_message) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(profile_id) DO UPDATE SET posts=excluded.posts,followers=excluded.followers,following=excluded.following,captured_at=excluded.captured_at,capture_status=excluded.capture_status,capture_request=excluded.capture_request,followers_label=excluded.followers_label,capture_message=excluded.capture_message',
                       (profile['id'],values['posts'],values['followers'],values['following'],price,captured,status,request_id,stored_label,message))
        return dict(**values,price=price,followersLabel=stored_label,capturedAt=captured,captureStatus=status,captureMessage=message)

    def save(self, data):
        if not isinstance(data, dict):
            raise ValueError('Anúncio inválido.')
        values = data.get('accounts')
        if not isinstance(values, list) or not 1 <= len(values) <= 30:
            raise ValueError('Adicione entre 1 e 30 contas.')
        accounts = [_account(value) for value in values]
        if len({a['id'] for a in accounts}) != len(accounts) or not all(a['id'] for a in accounts):
            raise ValueError('Há contas repetidas ou sem identificação.')
        items = data.get('items', [])
        if not isinstance(items, list) or len(items) > 12:
            raise ValueError('O checklist deve ter até 12 itens.')
        allowed = {'page', 'mail', 'check', 'woman', 'man'}
        clean_items = []
        for item in items:
            if not isinstance(item, dict) or item.get('icon') not in allowed:
                raise ValueError('Item inválido no checklist.')
            label = _text(item.get('text', ''), 90)
            if label:
                clean_items.append(dict(icon=item['icon'], text=label))
        title = _text(data.get('title', 'Anúncio de contas'), 90) or 'Anúncio de contas'
        view_mode = data.get('viewMode', 'grid')
        if view_mode not in ('grid', 'list'):
            raise ValueError('Formato do anúncio inválido.')
        font_size = data.get('followersFontSize', 29)
        if isinstance(font_size, bool) or not isinstance(font_size, int) or not 20 <= font_size <= 52:
            raise ValueError('Tamanho da fonte dos seguidores inválido.')
        payload = dict(accounts=accounts, viewMode=view_mode, cta=_text(data.get('cta', ''), 180), items=clean_items,
                       showFollowing=data.get('showFollowing') is True, followersFontSize=font_size)
        with self.db() as db:
            listing_id = data.get('id')
            if listing_id is not None:
                try:
                    listing_id = int(listing_id)
                except (TypeError, ValueError, OverflowError):
                    raise ValueError('Anúncio inválido.') from None
                cursor = db.execute('UPDATE listings SET title=?,payload=? WHERE id=?', (title, json.dumps(payload, ensure_ascii=False), listing_id))
                if cursor.rowcount != 1:
                    raise ValueError('Anúncio salvo não encontrado.')
            else:
                cursor = db.execute('INSERT INTO listings(title,payload) VALUES (?,?)', (title, json.dumps(payload, ensure_ascii=False)))
                listing_id = cursor.lastrowid
            for account in accounts:
                if account['profileId']:
                    db.execute('INSERT INTO metrics(profile_id,posts,followers,following,price) VALUES (?,?,?,?,?) '
                               'ON CONFLICT(profile_id) DO UPDATE SET posts=excluded.posts,followers=COALESCE(excluded.followers,metrics.followers),following=excluded.following,price=excluded.price',
                               (account['profileId'], account['posts'], account['followers'], account['following'], account['price']))
            return listing_id

    def delete(self, listing_id):
        try:
            listing_id = int(listing_id)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('Anúncio inválido.') from None
        with self.db() as db:
            db.execute('DELETE FROM listings WHERE id=?', (listing_id,))


def register_ads(app, studio):
    ads = Ads(studio.root)
    app.ads = ads

    @app.get('/api/ads/state')
    def ads_state():
        state=ads.state(app.editor)
        bridge=getattr(app,'mlabs',None)
        if bridge:
            profiles=app.editor.profile_catalog()
            with bridge.lock,bridge.db() as db:
                state['access_status']=bridge.access_status_by_handle(db,profiles,include_archived=True)
        else:
            state['access_status']={}
        return jsonify(state)

    @app.post('/api/ads/capture')
    def ads_capture():
        return jsonify(ads.capture(request.get_json(silent=True),app.editor))

    @app.get('/api/ads/avatar/<profile_id>')
    def ads_avatar(profile_id):
        profile = app.editor.profile(profile_id)
        if not profile or not profile.get('avatar'):
            return '', 404
        path = (app.editor.root / profile['avatar']).resolve()
        if path.parent != app.editor.root.resolve() or not path.is_file():
            return '', 404
        return send_file(path, mimetype='image/jpeg')

    @app.post('/api/ads/save')
    def ads_save():
        data = request.get_json(silent=True) or {}
        return jsonify(ok=True, id=ads.save(data))

    @app.post('/api/ads/delete')
    def ads_delete():
        data = request.get_json(silent=True) or {}
        ads.delete(data.get('id'))
        return jsonify(ok=True)
