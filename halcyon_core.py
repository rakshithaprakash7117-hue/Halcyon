"""Halcyon's local account, encryption and storage logic.
Face checks are an application gate, not a cryptographic second secret.
"""
from pathlib import Path
from contextlib import closing
import base64
import hashlib
import io
import json
import re
import secrets
import sqlite3
import time
import warnings

import numpy as np
from PIL import Image
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from argon2.low_level import hash_secret_raw, Type
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes

ROOT = Path(__file__).resolve().parent
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 20_000_000
IDLE_SECONDS = 300
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def template_bytes(template):
    a = np.asarray(template, dtype=np.float32)
    if a.shape != (1, 128) or not np.isfinite(a).all() or np.linalg.norm(a) == 0:
        raise ValueError('Invalid face template.')
    return a.astype('<f4').tobytes()


def template_array(raw):
    if len(raw) != 512:
        raise ValueError('Invalid face template size.')
    a = np.frombuffer(raw, dtype='<f4').astype(np.float32).reshape(1, 128)
    template_bytes(a)
    return a


def seal(key, data, context):
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key).encrypt(nonce, data, context)


def unseal(key, data, context):
    return AESGCM(key).decrypt(data[:12], data[12:], context)


def wrapping_key(password, salt):
    # Fixed, version-1 parameters; separate from the password-verifier salt.
    return hash_secret_raw(password.encode(), salt, 3, 65536, 4, 32, Type.ID)


def new_vault_key(mouse_digest=b''):
    # Security relies on OS randomness, not an estimate of mouse entropy.
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=b'Halcyon/v1/vault-key').derive(secrets.token_bytes(32) + mouse_digest)


def image_check(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('Choose a photo smaller than 10 MB.')
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in ('JPEG', 'PNG', 'WEBP'):
                raise ValueError('Use a JPEG, PNG or WebP photo.')
            if im.width * im.height > MAX_PIXELS:
                raise ValueError('Photo must be at most 20 megapixels.')
            im.verify()


class Vault:
    def __init__(self, path=ROOT / 'halcyon.db'):
        self.path = Path(path)
        self.hasher = PasswordHasher()
        self.dummy = self.hasher.hash(secrets.token_hex(24))
        self.sessions = {}
        self.initialize()

    def connect(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA secure_delete=ON')
        return c

    def initialize(self):
        # SQLite backup preserves existing experiments before changing the schema.
        if self.path.exists():
            with closing(self.connect()) as c:
                tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                cols = {r[1] for r in c.execute('PRAGMA table_info(users)')}
                if 'users' in tables and 'wrapped_key' not in cols:
                    backup = self.path.with_name('halcyon.before_upgrade.' + str(time.time_ns()) + '.db')
                    with closing(sqlite3.connect(backup)) as dest:
                        c.backup(dest)
                    backup.chmod(0o600)
        with closing(self.connect()) as c, c:
            c.execute('CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL)')
            cols = {r[1] for r in c.execute('PRAGMA table_info(users)')}
            for name, kind in [('face_template','BLOB'), ('face_cipher','BLOB'), ('key_salt','BLOB'), ('wrapped_key','BLOB')]:
                if name not in cols:
                    c.execute(f'ALTER TABLE users ADD COLUMN {name} {kind}')
            c.execute('CREATE TABLE IF NOT EXISTS vault_photos (id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), payload BLOB NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS login_history (id INTEGER PRIMARY KEY, username TEXT NOT NULL, happened REAL NOT NULL, outcome TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS login_limits (username TEXT PRIMARY KEY, failures INTEGER NOT NULL, blocked_until REAL NOT NULL)')
        self.path.chmod(0o600)

    def validate(self, username, password):
        username = username.strip().lower()
        if not re.fullmatch(r'[a-z0-9_]{1,30}', username):
            raise ValueError('Use 1–30 letters, numbers or underscores for the username.')
        if not 8 <= len(password) <= 128:
            raise ValueError('Use a password of 8–128 characters.')
        return username

    def exists(self, username):
        with closing(self.connect()) as c:
            return c.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone() is not None

    def register(self, username, password, face, mouse_digest=b''):
        username = self.validate(username, password)
        raw = template_bytes(face)
        key = new_vault_key(mouse_digest)
        salt = secrets.token_bytes(16)
        context = ('Halcyon/v1/' + username).encode()
        wrapped = seal(wrapping_key(password, salt), key, context + b'/key')
        encrypted_face = seal(key, raw, context + b'/face')
        with closing(self.connect()) as c, c:
            try:
                c.execute('INSERT INTO users (username,password_hash,face_cipher,key_salt,wrapped_key) VALUES (?,?,?,?,?)',
                          (username, self.hasher.hash(password), encrypted_face, salt, wrapped))
            except sqlite3.IntegrityError:
                raise ValueError('That username is already taken.') from None

    def record(self, username, outcome, failure=False, success=False):
        now = time.time()
        with closing(self.connect()) as c, c:
            c.execute('INSERT INTO login_history (username,happened,outcome) VALUES (?,?,?)', (username, now, outcome))
            if success:
                c.execute('DELETE FROM login_limits WHERE username=?', (username,))
            elif failure:
                r = c.execute('SELECT failures,blocked_until FROM login_limits WHERE username=?', (username,)).fetchone()
                count = 0 if r is None or (r['blocked_until'] and r['blocked_until'] <= now) else r['failures']
                count += 1
                c.execute('INSERT OR REPLACE INTO login_limits VALUES (?,?,?)', (username, count, now + 300 if count >= 5 else 0))

    def login(self, username, password, face_check):
        username = username.strip().lower()
        if not re.fullmatch(r'[a-z0-9_]{1,30}', username) or not 8 <= len(password) <= 128:
            raise ValueError('Invalid username or password.')
        with closing(self.connect()) as c:
            limit = c.execute('SELECT blocked_until FROM login_limits WHERE username=?', (username,)).fetchone()
            row = c.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
        if limit and limit[0] > time.time():
            raise ValueError(f'Too many attempts. Try again in {int(limit[0]-time.time())+1} seconds.')
        try:
            self.hasher.verify(row['password_hash'] if row else self.dummy, password)
        except (VerificationError, InvalidHashError):
            self.record(username, 'Password failed', failure=True)
            raise ValueError('Invalid username or password.') from None
        if row is None:
            raise ValueError('Invalid username or password.')
        context = ('Halcyon/v1/' + username).encode()
        legacy = row['wrapped_key'] is None
        try:
            if legacy:
                raw = row['face_template']
                if raw is None:
                    p = self.path.parent / 'face_templates' / (username + '.npy')
                    raw = template_bytes(np.load(p, allow_pickle=False))
                enrolled = template_array(raw)
            else:
                key = unseal(wrapping_key(password, row['key_salt']), row['wrapped_key'], context + b'/key')
                enrolled = template_array(unseal(key, row['face_cipher'], context + b'/face'))
            # Callback runs the live camera comparison; no session exists yet.
            if face_check(enrolled) is not True:
                self.record(username, 'Face failed or cancelled', failure=True)
                raise PermissionError('Face verification failed or was cancelled.')
        except PermissionError:
            raise
        except Exception:
            self.record(username, 'Face/key error', failure=True)
            raise ValueError('Could not verify face or unlock key. Check model files, camera permissions and account data.') from None
        if legacy:
            key = new_vault_key()
            salt = secrets.token_bytes(16)
            with closing(self.connect()) as c, c:
                c.execute('UPDATE users SET wrapped_key=?,key_salt=?,face_cipher=?,face_template=NULL WHERE id=?',
                          (seal(wrapping_key(password,salt),key,context+b'/key'), salt,
                           seal(key,template_bytes(enrolled),context+b'/face'),row['id']))
        self.record(username, 'Login succeeded', success=True)
        token = secrets.token_urlsafe(32)
        self.sessions[token] = {'id': row['id'], 'username': username, 'key': key, 'last': time.monotonic()}
        return token

    def session(self, token, touch=True):
        s = self.sessions.get(token)
        if s is None or time.monotonic() - s['last'] >= IDLE_SECONDS:
            self.sessions.pop(token, None)
            raise PermissionError('Vault locked. Please log in again.')
        if touch:
            s['last'] = time.monotonic()
        return s

    def logout(self, token):
        s = self.sessions.pop(token, None)
        if s:
            self.record(s['username'], 'Logged out')

    def add_photo(self, token, path):
        s = self.session(token)
        with open(path, 'rb') as f:
            raw = f.read(MAX_BYTES + 1)
        image_check(raw)
        photo_id = secrets.token_hex(16)
        payload = json.dumps({'name': Path(path).name, 'data': base64.b64encode(raw).decode()}).encode()
        aad = f"Halcyon/v1/photo/{s['id']}/{photo_id}".encode()
        encrypted = seal(s['key'], payload, aad)
        self.session(token)
        with closing(self.connect()) as c, c:
            c.execute('INSERT INTO vault_photos VALUES (?,?,?)', (photo_id, s['id'], encrypted))
        return photo_id

    def photo(self, token, photo_id):
        s = self.session(token)
        with closing(self.connect()) as c:
            row = c.execute('SELECT payload FROM vault_photos WHERE id=? AND user_id=?', (photo_id,s['id'])).fetchone()
        if row is None:
            raise ValueError('Photo not found in this account.')
        aad = f"Halcyon/v1/photo/{s['id']}/{photo_id}".encode()
        obj = json.loads(unseal(s['key'],row[0],aad))
        return obj['name'], base64.b64decode(obj['data'], validate=True)

    def photos(self, token):
        s = self.session(token)
        with closing(self.connect()) as c:
            ids = [r[0] for r in c.execute('SELECT id FROM vault_photos WHERE user_id=? ORDER BY rowid DESC', (s['id'],))]
        return [(pid,self.photo(token,pid)[0]) for pid in ids]

    def delete_photo(self, token, photo_id):
        s = self.session(token)
        with closing(self.connect()) as c, c:
            cursor = c.execute('DELETE FROM vault_photos WHERE id=? AND user_id=?',(photo_id,s['id']))
            if cursor.rowcount != 1:
                raise ValueError('Photo not found in this account.')

    def history(self, token):
        s = self.session(token)
        with closing(self.connect()) as c:
            return [tuple(r) for r in c.execute('SELECT happened,outcome FROM login_history WHERE username=? ORDER BY id DESC LIMIT 50', (s['username'],))]
