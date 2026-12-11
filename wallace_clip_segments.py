"""Isolated, verifiable video segment cutter for proposed WALLACE STUDIO Reel lots.

Does not overwrite source media; only called after a confirmed download,
before an existing Editor render. Does not publish or modify mLabs.
"""
from pathlib import Path
import math
import subprocess
import time

from wallace_core import Cancelled
from wallace_editor import FLAGS, executable, probe


def cut_segment(path, start, seconds, cancel):
    path = Path(path).resolve()
    if not path.is_file() or path.suffix.casefold() != ".mp4":
        raise ValueError("O arquivo de origem nao e um MP4 valido.")
    if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in (start, seconds)):
        raise ValueError("Intervalo do recorte invalido.")
    if start < 0 or seconds < 10 or seconds > 58.0:
        raise ValueError("O recorte deve ter de 10 a 58 segundos.")
    total = float(probe(path)["duration"])
    if total < start + seconds - 0.7:
        raise ValueError("O video de origem terminou antes do trecho solicitado.")
    suffix = f".wsclip_{int(start*1000):09d}_{int(seconds*1000):05d}"
    output = path.with_name(path.stem + suffix + ".mp4")
    temp = path.with_name(path.stem + suffix + ".part.mp4")
    temp.unlink(missing_ok=True)
    command = [
        executable("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-ss", f"{start:.3f}", "-i", str(path), "-t", f"{seconds:.3f}",
        "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", str(temp),
    ]
    process = subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=FLAGS
    )
    try:
        deadline = time.monotonic() + max(120, seconds * 10)
        while process.poll() is None:
            if cancel.wait(0.15):
                process.kill()
                process.wait(timeout=10)
                raise Cancelled()
            if time.monotonic() > deadline:
                process.kill()
                process.wait(timeout=10)
                raise ValueError("O recorte ultrapassou o tempo maximo.")
        if process.returncode:
            error = (process.stderr.read() if process.stderr else b"").decode(
                "utf8", errors="replace"
            )
            raise ValueError("O FFmpeg nao conseguiu cortar o trecho: " + error[-230:])
        result = float(probe(temp)["duration"])
        if not (max(8.0, seconds - 2.0) <= result <= 60):
            raise ValueError("O recorte nao passou na verificacao de duracao.")
        temp.replace(output)
        return output
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        temp.unlink(missing_ok=True)
