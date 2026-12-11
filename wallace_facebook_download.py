"""Best-effort download of openly accessible Facebook Reels using yt-dlp.

No browser cookies, login automation, private endpoints, or verification bypass.
A selected Reel may not be downloadable when Facebook restricts media.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import time_ns

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError
from wallace_core import Cancelled

MAX_BYTES = 1024 ** 3


def download_facebook_reel(video, folder, library, cancel: Event, progress=lambda *_: None):
    from wallace_facebook_collector import facebook_reel_url

    url, reel_id = facebook_reel_url(video.url)
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    if cancel.is_set():
        raise Cancelled()
    existing = library.completed(video.id)
    if existing and Path(existing).is_file() and Path(existing).resolve().parent == folder:
        return existing, "Já baixado"
    base = "facebook_" + re.sub(r"[^0-9]", "", reel_id)
    target = folder / (base + ".mp4")
    if target.exists():
        target = folder / (base + "_" + str(time_ns()) + ".mp4")

    def report(status):
        if cancel.is_set():
            raise Cancelled()
        done = int(status.get("downloaded_bytes") or 0)
        total = int(status.get("total_bytes") or status.get("total_bytes_estimate") or 0)
        if done > MAX_BYTES or total > MAX_BYTES:
            raise ValueError("Video acima do limite de 1 GB.")
        progress(done, total)

    with TemporaryDirectory(prefix="wallace_fb_", dir=folder) as td:
        stage = Path(td)
        opts = {
            "quiet": True, "no_warnings": True, "noplaylist": True,
            "socket_timeout": 20, "retries": 2, "fragment_retries": 2,
            "format": "best[ext=mp4][acodec!=none]/best[ext=mp4]/best",
            "outtmpl": str(stage / "reel.%(ext)s"),
            "max_filesize": MAX_BYTES,
            "progress_hooks": [report],
            "overwrites": False,
        }
        try:
            with YoutubeDL(opts) as ydl:
                ydl.download([url])
        except Cancelled:
            raise
        except (DownloadError, OSError) as exc:
            raise ValueError("Facebook nao disponibilizou o MP4 publico para download. Abra o link na rede ou importe um MP4 autorizado diretamente no Editor.") from exc
        candidates = list(stage.glob("reel*.mp4"))
        if not candidates:
            raise ValueError("O Facebook nao forneceu um MP4 compativel. Importe o arquivo autorizado no Editor.")
        media = max(candidates, key=lambda path: path.stat().st_size)
        size = media.stat().st_size
        if not 12 <= size <= MAX_BYTES:
            raise ValueError("MP4 vazio ou acima de 1 GB.")
        with media.open("rb") as stream:
            if b"ftyp" not in stream.read(64):
                raise ValueError("Arquivo retornado nao e um MP4 valido.")
        if cancel.is_set():
            raise Cancelled()
        digest = hashlib.sha256()
        with media.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                if cancel.is_set():
                    raise Cancelled()
                digest.update(chunk)
        media.replace(target)
    library.mark(video.id, target, size, digest.hexdigest())
    return target, "Concluído"
