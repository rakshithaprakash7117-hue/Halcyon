# Halcyon

A desktop photo vault built for my Software Engineering and Project Management project, exploring computer vision and encrypted storage.

## Features

- Password and webcam face verification
- Registration with face enrollment
- Encrypted photo upload, viewing and deletion
- Separate vaults for multiple users
- Login history, logout and inactivity locking

## Built with

Python, Tkinter, OpenCV, SQLite, Argon2 and AES-GCM.
Uses pretrained YuNet and SFace models.

## Run locally

Install the dependencies:

    python -m pip install -r requirements-halcyon.txt

Add the required face models and follow the setup instructions in
[START_HERE.md](START_HERE.md), then launch:

    python halcyon_app.py

## Limitations

This is a college prototype. Webcam matching can be spoofed.
Face verification controls access inside the app; it is not a second
cryptographic secret. Password recovery is not implemented.

Personal photos, databases and face templates are excluded from this repository.