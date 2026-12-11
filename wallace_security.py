from __future__ import annotations
import json
import re
import sqlite3
from pathlib import Path
from flask import jsonify, request

PROFILE_ID = re.compile(r'^[0-9a-f]{32}$')

class ProfileSecurityStore:
    def __init__(self, root: Path):
        self.path = root / 'wallace_security.sqlite3'
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS profile_vault (profile TEXT PRIMARY KEY, envelope TEXT NOT NULL, updated REAL NOT NULL)')

    def db(self):
        return sqlite3.connect(self.path, timeout=15)

    def all(self):
        with self.db() as db:
            return [{'profile': row[0], 'envelope': json.loads(row[1]), 'updated': row[2]}
                    for row in db.execute('SELECT profile,envelope,updated FROM profile_vault ORDER BY updated DESC')]

    def save(self, profile: str, envelope: dict):
        if not PROFILE_ID.fullmatch(profile or ''):
            raise ValueError('Selecione um perfil válido.')
        if not isinstance(envelope, dict) or envelope.get('version') != 1:
            raise ValueError('Formato de cofre inválido.')
        for key, maximum in (('salt', 64), ('iv', 32), ('ciphertext', 120000)):
            value = envelope.get(key)
            if not isinstance(value, str) or not value or len(value) > maximum:
                raise ValueError('Registro criptografado inválido.')
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO profile_vault(profile,envelope,updated) VALUES(?,?,strftime("%s","now"))',
                       (profile, json.dumps(envelope, separators=(',', ':'))))

    def delete(self, profile: str):
        if not PROFILE_ID.fullmatch(profile or ''):
            raise ValueError('Selecione um perfil válido.')
        with self.db() as db:
            db.execute('DELETE FROM profile_vault WHERE profile=?', (profile,))


def register_security(app, studio):
    store = ProfileSecurityStore(studio.root)
    app.profile_security = store

    @app.get('/api/security/state')
    def profile_security_state():
        profiles = []
        for p in app.editor.profiles():
            profiles.append({key: p.get(key) for key in ('id', 'name', 'handle', 'archived', 'created_at', 'folder')})
        return jsonify(profiles=profiles, vault=store.all())

    @app.post('/api/security/save')
    def profile_security_save():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        if not app.editor.profile(data.get('profile', '')):
            raise ValueError('Perfil não encontrado no Wallace Studio.')
        store.save(data.get('profile', ''), data.get('envelope'))
        return jsonify(ok=True)

    @app.post('/api/security/delete')
    def profile_security_delete():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError('Dados inválidos.')
        store.delete(data.get('profile', ''))
        return jsonify(ok=True)
