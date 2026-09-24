"""Headless tests. Camera decisions are simulated here, not biometric accuracy."""
import tempfile
import unittest
from pathlib import Path
import sqlite3
import time
import numpy as np
from PIL import Image
from argon2 import PasswordHasher
from cryptography.exceptions import InvalidTag
from halcyon_core import Vault, IDLE_SECONDS, new_vault_key

class VaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.v = Vault(self.root/'halcyon.db')
        self.face = np.arange(128,dtype=np.float32).reshape(1,128)
        self.password = 'Test only passphrase 42'
        self.v.register('alice',self.password,self.face,b'mouse sample digest')
        self.image = self.root/'test.png'
        Image.new('RGB',(16,16),'green').save(self.image)

    def tearDown(self):
        self.tmp.cleanup()

    def login(self,user='alice'):
        return self.v.login(user,self.password,lambda face: True)

    def test_no_plaintext_template_and_roundtrip_restart(self):
        token = self.login()
        pid = self.v.add_photo(token,self.image)
        self.v.logout(token)
        self.v = Vault(self.root/'halcyon.db')
        token = self.login()
        self.assertEqual(self.v.photo(token,pid)[1],self.image.read_bytes())
        with sqlite3.connect(self.v.path) as c:
            self.assertIsNone(c.execute('SELECT face_template FROM users').fetchone()[0])
            encrypted = c.execute('SELECT payload FROM vault_photos').fetchone()[0]
            self.assertNotIn(b'test.png',encrypted)
            self.assertNotIn(self.image.read_bytes(),encrypted)

    def test_wrong_password_never_calls_camera(self):
        def camera(face):
            self.fail('Camera should not open')
        with self.assertRaises(ValueError):
            self.v.login('alice','wrong password',camera)
        self.assertFalse(self.v.sessions)

    def test_failed_cancelled_and_error_face_no_session(self):
        for answer in (False,None):
            with self.assertRaises(PermissionError):
                self.v.login('alice',self.password,lambda f:answer)
        def broken(f):
            raise RuntimeError('camera error')
        with self.assertRaises(ValueError):
            self.v.login('alice',self.password,broken)
        self.assertFalse(self.v.sessions)

    def test_face_belongs_to_selected_account(self):
        seen=[]
        self.v.login('alice',self.password,lambda f:seen.append(f.copy()) or True)
        np.testing.assert_array_equal(seen[0],self.face)

    def test_other_account_read_and_delete_denied(self):
        a = self.login()
        pid = self.v.add_photo(a,self.image)
        self.v.register('bob',self.password,self.face)
        b = self.login('bob')
        self.assertEqual(self.v.photos(b),[])
        for method in (self.v.photo,self.v.delete_photo):
            with self.assertRaises(ValueError):
                method(b,pid)
        self.assertEqual(len(self.v.photos(a)),1)

    def test_logout_and_expiry(self):
        token = self.login()
        self.v.logout(token)
        with self.assertRaises(PermissionError):
            self.v.photos(token)
        token = self.login()
        self.v.sessions[token]['last'] -= IDLE_SECONDS+1
        with self.assertRaises(PermissionError):
            self.v.history(token)

    def test_lockout_survives_restart(self):
        for i in range(5):
            with self.assertRaises(ValueError):
                self.v.login('alice','wrong password',lambda f:True)
        self.v = Vault(self.v.path)
        with self.assertRaisesRegex(ValueError,'Too many'):
            self.login()
        with sqlite3.connect(self.v.path) as c:
            c.execute('UPDATE login_limits SET blocked_until=?',(time.time()-1,))
        self.assertTrue(self.login())

    def test_tampered_photo_rejected(self):
        token = self.login()
        pid = self.v.add_photo(token,self.image)
        with sqlite3.connect(self.v.path) as c:
            payload=bytearray(c.execute('SELECT payload FROM vault_photos').fetchone()[0])
            payload[-1]^=1
            c.execute('UPDATE vault_photos SET payload=?',(bytes(payload),))
        with self.assertRaises(InvalidTag):
            self.v.photo(token,pid)

    def test_bad_image_and_duplicate_registration(self):
        with self.assertRaises(ValueError):
            self.v.register('alice',self.password,self.face)
        fake = self.root/'fake.png'
        fake.write_bytes(b'not a photo')
        with self.assertRaises(Exception):
            self.v.add_photo(self.login(),fake)
        self.assertEqual(self.v.photos(self.login()),[])

    def test_delete_and_history(self):
        token = self.login()
        pid=self.v.add_photo(token,self.image)
        self.v.delete_photo(token,pid)
        self.assertEqual(self.v.photos(token),[])
        self.assertEqual(self.v.history(token)[0][1],'Login succeeded')

    def test_legacy_upgrade_only_after_face_success(self):
        path=self.root/'legacy.db'
        with sqlite3.connect(path) as c:
            c.execute('CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE,password_hash TEXT,face_template BLOB)')
            c.execute('INSERT INTO users VALUES (1,?,?,?)',('old',PasswordHasher().hash(self.password),self.face.tobytes()))
        old=Vault(path)
        self.assertTrue(list(self.root.glob('halcyon.before_upgrade.*.db')))
        with self.assertRaises(PermissionError):
            old.login('old',self.password,lambda f:False)
        with sqlite3.connect(path) as c:
            self.assertIsNone(c.execute('SELECT wrapped_key FROM users').fetchone()[0])
        old.login('old',self.password,lambda f:True)
        with sqlite3.connect(path) as c:
            row=c.execute('SELECT wrapped_key,face_template FROM users').fetchone()
            self.assertIsNotNone(row[0]); self.assertIsNone(row[1])
        old=Vault(path)
        self.assertTrue(old.login('old',self.password,lambda f:True))

    def test_os_randomness_even_identical_mouse_input(self):
        self.assertNotEqual(new_vault_key(b'identical'),new_vault_key(b'identical'))

if __name__=='__main__':
    unittest.main(verbosity=2)
