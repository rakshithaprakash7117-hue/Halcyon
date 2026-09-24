"""Live YuNet + SFace capture, integrated into a Tk dialog."""
from pathlib import Path
import sys
import time
import tkinter as tk
from tkinter import ttk
import cv2
import numpy as np
from PIL import Image, ImageTk
from halcyon_core import template_bytes

ROOT = Path(__file__).resolve().parent
MATCH_THRESHOLD = 0.363  # Experimental benchmark starting point, not calibrated accuracy.


def capture(parent, enrolled=None):
    detector_path = ROOT / 'models' / 'face_detection_yunet_2023mar.onnx'
    recognizer_path = ROOT / 'models' / 'face_recognition_sface_2021dec.onnx'
    for p in (detector_path, recognizer_path):
        if not p.is_file():
            raise FileNotFoundError(f'Missing model: {p.name}. Copy your models folder beside halcyon_app.py.')
    detector = cv2.FaceDetectorYN.create(str(detector_path),'',(640,480),score_threshold=0.9)
    recognizer = cv2.FaceRecognizerSF.create(str(recognizer_path),'')
    camera = cv2.VideoCapture(0, cv2.CAP_AVFOUNDATION if sys.platform == 'darwin' else cv2.CAP_ANY)
    if not camera.isOpened():
        camera.release()
        raise RuntimeError('Camera unavailable. Check permissions or close other camera apps.')
    dialog = tk.Toplevel(parent)
    dialog.title('Halcyon • Face verification' if enrolled is not None else 'Halcyon • Enrol face')
    dialog.transient(parent)
    result = [None]
    state = {'frame': None, 'faces': None, 'captured': 0, 'job': None, 'closed': False}
    started = time.monotonic()
    view = ttk.Label(dialog)
    view.pack(padx=16,pady=12)
    status = tk.StringVar(value='Face the camera in good lighting. Capture when exactly one face is visible.')
    ttk.Label(dialog,textvariable=status,wraplength=600).pack(padx=16,pady=8)

    def close():
        state['closed'] = True
        if state['job']:
            dialog.after_cancel(state['job'])
        camera.release()
        dialog.destroy()

    def take():
        faces = state['faces']
        if state['frame'] is None or time.monotonic()-state['captured'] > 1 or faces is None or len(faces) != 1:
            if enrolled is not None:
                close()
            else:
                status.set('Exactly one clearly visible face is required.')
            return
        try:
            feature = recognizer.feature(recognizer.alignCrop(state['frame'],faces[0]))
            template_bytes(feature)
            if enrolled is None:
                result[0] = feature.copy()
            else:
                score = recognizer.match(enrolled,feature,cv2.FaceRecognizerSF_FR_COSINE)
                result[0] = bool(np.isfinite(score) and score >= MATCH_THRESHOLD)
        except Exception:
            result[0] = None
        close()

    def update():
        if state['closed']:
            return
        if time.monotonic()-started >= 60:
            close()
            return
        try:
            ok, frame = camera.read()
            if not ok:
                close()
                return
            h,w = frame.shape[:2]
            frame = cv2.resize(frame,(640,round(h*640/w)))
            h,w = frame.shape[:2]
            detector.setInputSize((w,h))
            _, faces = detector.detect(frame)
            state.update(frame=frame,faces=faces,captured=time.monotonic())
            preview = frame.copy()
            if faces is not None:
                for f in faces:
                    x,y,bw,bh = f[:4].astype(int)
                    cv2.rectangle(preview,(x,y),(x+bw,y+bh),(90,200,140),2)
            preview = cv2.cvtColor(cv2.flip(preview,1),cv2.COLOR_BGR2RGB)
            photo = ImageTk.PhotoImage(Image.fromarray(preview))
            view.configure(image=photo)
            view.image = photo
            count = 0 if faces is None else len(faces)
            status.set(f'Faces: {count} • {max(0,60-int(time.monotonic()-started))} seconds remaining. Capture once ready.')
        except Exception:
            close()
            return
        state['job'] = dialog.after(40,update)

    buttons = ttk.Frame(dialog)
    buttons.pack(pady=12)
    ttk.Button(buttons,text='Verify face' if enrolled is not None else 'Enrol this face',command=take).pack(side='left',padx=8)
    ttk.Button(buttons,text='Cancel',command=close).pack(side='left',padx=8)
    dialog.protocol('WM_DELETE_WINDOW',close)
    dialog.bind('<Escape>',lambda e:close())
    dialog.grab_set()
    state['job'] = dialog.after(50,update)
    try:
        parent.wait_window(dialog)
    finally:
        camera.release()
    return result[0]
