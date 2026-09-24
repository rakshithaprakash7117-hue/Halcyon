# Halcyon — desktop photo vault

A small SEPM prototype with password + webcam matching, encrypted photo storage, login history, and logout. Use test photos while evaluating it. This is not Apple Face ID or production-grade security.

## Start on your Mac

1. Close any running Halcyon scripts. Make a copy of your existing Halcyon project folder first.
2. Extract this ZIP. Copy its contents into your existing Halcyon project folder, alongside `halcyon.db` and your `models` folder. These new modules do not replace your original experiment scripts.
3. In PyCharm's Terminal, with your project's `.venv` active, run:

```bash
python -m pip install -r requirements-halcyon.txt
python -m tkinter
```

The second command should open a small Tk window. Close it. Then run:

```bash
python halcyon_app.py
```

You can also run `halcyon_app.py` using the same interpreter in PyCharm.

Keep these existing pretrained models in `models` beside the app:

- `face_detection_yunet_2023mar.onnx`
- `face_recognition_sface_2021dec.onnx`

If Python reports `No module named '_tkinter'`, your Homebrew Python 3.14 installation needs its matching Tk package:

```bash
brew install python-tk@3.14
```

Homebrew may update Python's patch version. Restart PyCharm and check the selected project interpreter afterward. Official package information: https://formulae.brew.sh/formula/python-tk@3.14

The dependency ranges allow Apple Silicon wheels, but the exact resolution and camera behavior still need checking in your Mac environment. Do not install a second OpenCV distribution alongside an already working one; use one environment and one OpenCV package.

## Try it

1. Sign in with your existing account, or create a test account with an 8–128 character password and enroll your face.
2. New accounts can contribute mouse movements to key generation. This is optional; secure operating-system randomness is always included. You never need to repeat the movements.
3. Log in with the password, then complete the face check. Cancellation or a failed face check must leave you locked out.
4. Upload a small JPEG, PNG, or WebP. Select it and view it.
5. Log out, close the app, reopen it, and verify the photo still opens after login.
6. Try another account: it must not list or access the first account's photos.
7. Delete a test photo and inspect login history.

Uploads are limited to 10 MB and 20 megapixels per image. The app stores an encrypted copy; it does not delete the source photo from your Mac. Preview images are decoded in memory without exporting a plaintext file.

Five failed login attempts for a username trigger a five-minute cooldown. Five minutes without a vault action expires the session. Moving the mouse alone does not keep it unlocked. Logout closes previews and revokes the app session.

## Existing accounts

On its first schema upgrade, the app makes a `halcyon.before_upgrade.<timestamp>.db` backup. Existing password hashes are preserved. Accounts with an existing face BLOB, or a matching legacy `face_templates/<username>.npy`, migrate to encrypted face storage only after a successful password and face check.

If a legacy account has no saved face template, use a new test account; this version does not bypass face verification or provide account recovery. Run the new app after migration. Keep the older scripts as experiments, because they do not understand the new encrypted face format.

Old backups and `.npy` files may still contain unencrypted face templates. Keep them private. Once the migrated account works and you have a suitable backup, you can remove obsolete copies yourself. Ordinary deletion does not guarantee secure erasure on an SSD or in backups.

## How encryption works

Each account gets a random 32-byte vault key. Optional mouse data is mixed with secure OS randomness through HKDF. Mouse sample count is not a measure of security strength.

AES-GCM encrypts photos and filenames, and detects ciphertext tampering. A fresh random nonce is generated for each encryption. Each encrypted photo is tied to its owner and ID through authenticated context.

The password has two separate jobs:

- An Argon2 password hash verifies login.
- Argon2id with a separate salt derives a wrapping key that encrypts the account's vault key.

The face template is also encrypted. After the password succeeds, the app decrypts the template, checks the webcam face, and creates a session only if both checks pass.

**Security boundary:** Face matching is an application access check, not another cryptographic secret. Someone with the database and the correct password can decrypt data outside the app without passing its camera check. Webcam matching can also accept a photograph or other spoof. The two-step flow demonstrates the college project concept; it is not strong biometric protection against a hostile machine or offline attacker.

There is no password reset or key recovery. Losing the password means losing access to these photos. Back up the database privately with the app closed. Database usernames, history, record counts, and encrypted payload sizes are not hidden. Logout releases references to keys; Python does not guarantee secure memory erasure. Use one app instance at a time.

## Understand the code

- `halcyon_app.py`: Tkinter screens, optional mouse collection, previews, and button actions.
- `halcyon_camera.py`: pretrained model loading, live capture, enrollment, and comparison.
- `halcyon_core.py`: accounts, session checks, encryption, SQLite storage, and history.
- `test_halcyon.py`: backend tests with temporary databases and simulated face-check results.

Start by reading `login` in the core module, then `add_photo` and the photo retrieval methods. The interface calls those methods; it does not directly read the database.

## Validation

The delivered backend passed 12 automated tests covering encryption across restart, changed ciphertext, cross-account isolation, face failure/cancellation/errors, password-before-camera ordering, account-specific templates, migration, persistent cooldown, logout/expiry, deletion/history, and input rejection.

Run them yourself from the project folder:

```bash
python -m unittest test_halcyon -v
```

These tests simulate face results. They do not measure face recognition accuracy, spoof resistance, or Mac webcam behavior. The desktop interface and camera need the manual checks above on your Mac.

Keep databases, backup databases, face templates, photos, and your `.venv` out of any public project submission or repository. Submit source and test data only.
