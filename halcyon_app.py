"""Run this file to open Halcyon. All camera/mouse capture stays in the app."""
import hashlib
import io
import struct
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk, ImageOps
from halcyon_core import Vault
from halcyon_camera import capture

BG = '#f4f1eb'
INK = '#263a36'


class App:
    def __init__(self, root):
        self.root = root
        self.vault = Vault()
        self.token = None
        self.previews = []
        root.title('Halcyon • Private photo vault')
        root.geometry('900x650')
        root.minsize(720,550)
        root.configure(bg=BG)
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('.',font=('Helvetica',12),background=BG,foreground=INK)
        style.configure('TButton',padding=10)
        style.configure('TEntry',padding=7)
        style.configure('Title.TLabel',font=('Helvetica',32,'bold'))
        style.configure('Treeview',rowheight=32,background='white',fieldbackground='white')
        root.protocol('WM_DELETE_WINDOW',self.exit)
        self.auth()
        root.after(1000,self.tick)

    def clear(self):
        for w in self.root.winfo_children():
            w.destroy()
        self.previews = []
        self.body = ttk.Frame(self.root,padding=28)
        self.body.pack(fill='both',expand=True)
        ttk.Label(self.body,text='Halcyon',style='Title.TLabel').pack(anchor='w')
        ttk.Label(self.body,text='A quiet place for your memories.').pack(anchor='w',pady=(4,20))

    def auth(self, message=''):
        self.clear()
        form = ttk.Frame(self.body)
        form.pack(pady=12)
        ttk.Label(form,text='Username').pack(anchor='w')
        self.username = ttk.Entry(form,width=34)
        self.username.pack(pady=(4,14))
        ttk.Label(form,text='Password • 8–128 characters').pack(anchor='w')
        self.password = ttk.Entry(form,width=34,show='•')
        self.password.pack(pady=(4,14))
        ttk.Label(form,text='Confirm password • registration only').pack(anchor='w')
        self.confirm = ttk.Entry(form,width=34,show='•')
        self.confirm.pack(pady=(4,14))
        ttk.Button(form,text='Unlock with password + face',command=lambda:self.guard(self.login)).pack(fill='x',pady=5)
        ttk.Button(form,text='Create account',command=lambda:self.guard(self.register)).pack(fill='x',pady=5)
        self.note = tk.StringVar(value=message)
        ttk.Label(self.body,textvariable=self.note,wraplength=780).pack(pady=12)
        ttk.Label(self.body,text='College prototype • Webcam matching can be spoofed. Use test photos.',wraplength=780).pack(side='bottom',anchor='w')
        self.username.focus_set()

    def guard(self, action):
        try:
            action()
        except PermissionError as e:
            self.lock(str(e))
        except Exception as e:
            messagebox.showerror('Halcyon',str(e) or 'The operation failed; no access was granted.',parent=self.root)

    def mouse_setup(self):
        dialog = tk.Toplevel(self.root)
        dialog.title('Halcyon • Create your vault key')
        dialog.transient(self.root)
        ttk.Label(dialog,text='Move your mouse here to contribute to key generation.',padding=16).pack()
        ttk.Label(dialog,text='Optional: secure system randomness is always included.').pack()
        canvas = tk.Canvas(dialog,width=580,height=230,bg='#203e38',highlightthickness=0)
        canvas.pack(padx=16,pady=16)
        digest = hashlib.sha256()
        count = [0]
        result = [None]
        status = tk.StringVar(value='0 movement samples')
        ttk.Label(dialog,textvariable=status).pack()
        def motion(e):
            count[0] += 1
            digest.update(struct.pack('!iiQ',e.x,e.y,time.perf_counter_ns()))
            canvas.delete('cursor')
            canvas.create_oval(e.x-5,e.y-5,e.x+5,e.y+5,fill='#c4ddbd',outline='',tags='cursor')
            status.set(f'{count[0]} movement samples • sample count is not a security-strength score')
        def done(skip=False):
            result[0] = b'' if skip else digest.digest()
            dialog.destroy()
        canvas.bind('<Motion>',motion)
        buttons = ttk.Frame(dialog)
        buttons.pack(pady=16)
        ttk.Button(buttons,text='Continue',command=done).pack(side='left',padx=6)
        ttk.Button(buttons,text='Use system randomness only',command=lambda:done(True)).pack(side='left',padx=6)
        ttk.Button(buttons,text='Cancel',command=dialog.destroy).pack(side='left',padx=6)
        dialog.grab_set()
        self.root.wait_window(dialog)
        return result[0]

    def register(self):
        username = self.vault.validate(self.username.get(),self.password.get())
        password = self.password.get()
        if password != self.confirm.get():
            raise ValueError('Passwords do not match.')
        if self.vault.exists(username):
            raise ValueError('That username is already taken.')
        self.note.set('Enrol your face in the camera window.')
        face = capture(self.root)
        if face is None:
            self.note.set('Registration cancelled. No account was created.')
            return
        digest = self.mouse_setup()
        if digest is None:
            self.note.set('Registration cancelled. No account was created.')
            return
        self.vault.register(username,password,face,digest)
        self.password.delete(0,'end')
        self.confirm.delete(0,'end')
        self.note.set('Account created. Enter your password and unlock with your face.')

    def login(self):
        username,password = self.username.get(),self.password.get()
        self.password.delete(0,'end')
        self.confirm.delete(0,'end')
        self.note.set('Checking password, then opening face verification…')
        self.root.update_idletasks()
        self.token = self.vault.login(username,password,lambda enrolled:capture(self.root,enrolled))
        self.show_vault()

    def show_vault(self):
        s = self.vault.session(self.token)
        self.clear()
        ttk.Label(self.body,text=f"Welcome, {s['username']} • Locks after 5 minutes without a vault action").pack(anchor='w')
        bar = ttk.Frame(self.body)
        bar.pack(fill='x',pady=16)
        for label,action in [('Upload photo',self.upload),('View selected',self.view),('Delete selected',self.delete),('Login history',self.history),('Lock / Logout',self.lock)]:
            ttk.Button(bar,text=label,command=lambda a=action:self.guard(a)).pack(side='left',padx=(0,6))
        self.tree = ttk.Treeview(self.body,columns=('name',),show='headings',selectmode='browse')
        self.tree.heading('name',text='Your photos • JPEG, PNG and WebP')
        self.tree.pack(fill='both',expand=True)
        self.tree.bind('<Double-1>',lambda e:self.guard(self.view))
        ttk.Label(self.body,text='Photos and filenames are encrypted in halcyon.db. Originals remain where you imported them from.').pack(anchor='w',pady=12)
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for pid,name in self.vault.photos(self.token):
            self.tree.insert('', 'end',iid=pid,values=(name,))

    def selected(self):
        selected = self.tree.selection()
        if not selected:
            raise ValueError('Select a photo first.')
        return selected[0]

    def upload(self):
        path = filedialog.askopenfilename(parent=self.root,title='Choose a photo',filetypes=[('Photos','*.jpg *.jpeg *.png *.webp')])
        if path:
            self.vault.add_photo(self.token,path)
            self.refresh()

    def view(self):
        name,raw = self.vault.photo(self.token,self.selected())
        with Image.open(io.BytesIO(raw)) as im:
            photo = ImageOps.exif_transpose(im).convert('RGB')
            photo.thumbnail((1000,700))
        dialog = tk.Toplevel(self.root)
        dialog.title(name)
        img = ImageTk.PhotoImage(photo)
        label = ttk.Label(dialog,image=img)
        label.image = img
        label.pack(padx=12,pady=12)
        self.previews.append(dialog)

    def delete(self):
        pid = self.selected()
        if messagebox.askyesno('Delete photo','Permanently delete this photo from Halcyon? Your original file is unaffected.',parent=self.root):
            self.vault.delete_photo(self.token,pid)
            for p in self.previews:
                if p.winfo_exists():
                    p.destroy()
            self.previews = []
            self.refresh()

    def history(self):
        rows = self.vault.history(self.token)
        dialog = tk.Toplevel(self.root)
        dialog.title('Halcyon • Your last 50 login events')
        tree = ttk.Treeview(dialog,columns=('time','event'),show='headings',height=15)
        tree.heading('time',text='Local time')
        tree.heading('event',text='Event')
        tree.column('time',width=190)
        tree.column('event',width=280)
        tree.pack(padx=16,pady=16)
        for stamp,event in rows:
            tree.insert('','end',values=(time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(stamp)),event))

    def lock(self, message='Vault locked.'):
        if self.token:
            self.vault.logout(self.token)
        self.token = None
        self.auth(message)

    def tick(self):
        if self.token:
            try:
                self.vault.session(self.token,touch=False)
            except PermissionError:
                self.lock('Locked after inactivity. Please log in again.')
        self.root.after(1000,self.tick)

    def exit(self):
        if self.token:
            self.vault.logout(self.token)
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    try:
        app = App(root)
        root.mainloop()
    except Exception as e:
        messagebox.showerror('Halcyon startup',str(e),parent=root)
        root.destroy()
