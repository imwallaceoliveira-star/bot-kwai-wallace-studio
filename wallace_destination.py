"""Choose a destination for one download batch."""
import re
from pathlib import Path
import tkinter as tk
import customtkinter as ctk
from tkinter import filedialog


def destination(base, name=''):
    if not isinstance(base, (str, Path)) or not str(base).strip() or not isinstance(name, str):
        raise ValueError('Informe uma pasta principal e um nome válidos.')
    root = Path(base).expanduser().resolve()
    if not name:
        return root
    if (name != name.strip() or name.endswith('.') or len(name) > 100
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or name in ('.', '..')
            or re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', name)):
        raise ValueError('Use um nome de pasta simples, sem barras ou caracteres especiais do Windows.')
    target = (root / name).resolve()
    if target.parent != root:
        raise ValueError('A subpasta precisa ficar dentro da pasta escolhida.')
    return target


class DestinationDialog(ctk.CTkToplevel):
    def __init__(self, app, count, suggested):
        super().__init__(app)
        self.result = None
        self.title('Organizar downloads')
        self.geometry('650x440')
        self.resizable(False, False)
        self.transient(app)
        self.base = tk.StringVar(value=app.folder.get())
        self.name = tk.StringVar(value=suggested)
        self.use_subfolder = tk.BooleanVar(value=bool(suggested))
        ctk.CTkLabel(self, text=f'Baixar {count} vídeo(s)', font=('Segoe UI', 24, 'bold')).pack(anchor='w', padx=24, pady=(22, 12))
        ctk.CTkLabel(self, text='Pasta principal').pack(anchor='w', padx=24)
        ctk.CTkLabel(self, textvariable=self.base, wraplength=590, anchor='w').pack(fill='x', padx=24)
        ctk.CTkButton(self, text='Escolher outra pasta', command=self.choose).pack(anchor='w', padx=24, pady=8)
        ctk.CTkCheckBox(self, text='Criar / usar subpasta para este lote', variable=self.use_subfolder, command=self.preview).pack(anchor='w', padx=24, pady=10)
        self.entry = ctk.CTkEntry(self, textvariable=self.name, placeholder_text='Nicho ou @perfil', height=38)
        self.entry.pack(fill='x', padx=24)
        self.path_label = ctk.CTkLabel(self, text='', wraplength=590, justify='left', anchor='w')
        self.path_label.pack(fill='x', padx=24, pady=12)
        actions = ctk.CTkFrame(self, fg_color='transparent')
        actions.pack(side='bottom', fill='x', padx=24, pady=20)
        ctk.CTkButton(actions, text='Cancelar', command=self.destroy).pack(side='left')
        ctk.CTkButton(actions, text='Baixar nesta pasta', command=self.confirm, fg_color='#D96B32').pack(side='right')
        self.name.trace_add('write', lambda *_: self.preview())
        self.preview()
        self.bind('<Escape>', lambda _: self.destroy())
        self.after(100, self.grab_set)

    def choose(self):
        selected = filedialog.askdirectory(parent=self, initialdir=self.base.get())
        if selected:
            self.base.set(selected)
            self.preview()

    def target(self):
        name = self.name.get() if self.use_subfolder.get() else ''
        if self.use_subfolder.get() and not name.strip():
            raise ValueError('Digite o nome da subpasta.')
        return destination(self.base.get(), name)

    def preview(self):
        self.entry.configure(state='normal' if self.use_subfolder.get() else 'disabled')
        try:
            self.path_label.configure(text='Destino: ' + str(self.target()), text_color='#9CACC1')
        except ValueError as error:
            self.path_label.configure(text=str(error), text_color='#FF965F')

    def confirm(self):
        try:
            target = self.target()
            target.mkdir(parents=True, exist_ok=True)
            self.result = str(target)
            self.destroy()
        except (OSError, ValueError) as error:
            self.path_label.configure(text=str(error), text_color='#FF965F')
