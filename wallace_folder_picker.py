import os
import sys
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog
if os.name == 'nt':
    for key, version in [('TCL_LIBRARY',tk.TclVersion),('TK_LIBRARY',tk.TkVersion)]:
        directory = Path(sys.base_prefix)/'tcl'/('tcl' if key=='TCL_LIBRARY' else 'tk')
        directory = Path(str(directory)+str(version))
        os.environ.setdefault(key, '//?/'+directory.as_posix())
root=tk.Tk()
root.withdraw()
root.attributes('-topmost',True)
mode = sys.argv[2] if len(sys.argv)>2 else 'folder'
if mode in ('videos','instagram_video','avatar','cookies'):
    if mode=='videos':
        types=[('Vídeos','*.mp4 *.mov *.mkv *.webm *.m4v')]
    elif mode=='instagram_video':
        types=[('Vídeos compatíveis com Instagram','*.mp4 *.mov')]
    elif mode=='avatar':
        types=[('Imagens','*.png *.jpg *.jpeg *.webp')]
    else:
        types=[('Cookies Netscape','*.txt')]
    print(json.dumps(list(filedialog.askopenfilenames(parent=root,initialdir=sys.argv[1] if len(sys.argv)>1 else None,filetypes=types))),flush=True)
else:
    print(filedialog.askdirectory(parent=root,initialdir=sys.argv[1] if len(sys.argv)>1 else None),flush=True)
root.destroy()
