"""Instagram downloader for Wallace Studio.

Uses yt-dlp with the user's local browser session. It never sends cookies,
credentials, or browser data anywhere except to Instagram through yt-dlp.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

from wallace_core import Cancelled

MAX_BYTES = 1024 ** 3
SHORTCODE_RE = re.compile(r"^[A-Za-z0-9_-]{3,100}$")


def instagram_url(value):
    if not isinstance(value, str):
        raise ValueError("URL do Instagram inválida.")
    raw = value.strip()
    try:
        parsed = urlsplit(raw)
    except ValueError:
        raise ValueError("URL do Instagram inválida.") from None
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or host not in ("instagram.com", "www.instagram.com"):
        raise ValueError("Use um link instagram.com válido.")
    parts = [part for part in parsed.path.split("/") if part]
    marker = next((i for i, part in enumerate(parts) if part in ("reel", "reels", "p")), -1)
    if marker < 0 or marker + 1 >= len(parts):
        raise ValueError("Use um link de Reel ou publicação do Instagram.")
    shortcode = parts[marker + 1]
    if not SHORTCODE_RE.fullmatch(shortcode):
        raise ValueError("Shortcode do Instagram inválido.")
    kind = "p" if parts[marker] == "p" else "reel"
    canonical = f"https://www.instagram.com/{kind}/{shortcode}/"
    return canonical, shortcode, kind


def is_instagram_url(value):
    try:
        instagram_url(value)
        return True
    except ValueError:
        return False


def _safe_target(v, folder):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", v.id)[:100] or "instagram"
    target = folder / f"{safe}.mp4"
    if target.exists():
        target = folder / f"{safe}_{time.time_ns()}.mp4"
    return target


def _validate_mp4(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("yt-dlp não gerou um arquivo de vídeo.")
    size = path.stat().st_size
    if size <= 0:
        raise ValueError("O arquivo baixado está vazio.")
    if size > MAX_BYTES:
        raise ValueError("Arquivo maior que 1 GB.")
    with path.open("rb") as stream:
        first = stream.read(64)
    if len(first) < 12 or b"ftyp" not in first:
        raise ValueError("O arquivo recebido não é um MP4 válido.")
    return size


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _cleanup(tmp_base):
    base = Path(tmp_base)
    for path in base.parent.glob(base.name + ".*"):
        if path.is_file():
            try:
                path.unlink()
            except OSError:
                pass


def _direct_media_url(value):
    if not isinstance(value, str) or not value.strip():
        return ""
    value = value.strip()
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    host = (parsed.hostname or "").lower()
    allowed = (
        host == "instagram.com"
        or host.endswith(".instagram.com")
        or host == "cdninstagram.com"
        or host.endswith(".cdninstagram.com")
        or host == "fbcdn.net"
        or host.endswith(".fbcdn.net")
    )
    if parsed.scheme != "https" or not allowed:
        return ""
    return value


def _download_direct(url, part, cancel, progress):
    headers = {
        "Referer": "https://www.instagram.com/",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "*/*",
    }
    try:
        with requests.get(url, headers=headers, stream=True, timeout=(10, 60), allow_redirects=True) as response:
            response.raise_for_status()
            total = 0
            hinted = response.headers.get("Content-Length")
            try:
                hinted_total = int(hinted) if hinted else 0
            except ValueError:
                hinted_total = 0
            if hinted_total > MAX_BYTES:
                raise ValueError("Arquivo maior que 1 GB.")
            with Path(part).open("wb") as stream:
                for chunk in response.iter_content(1024 * 1024):
                    if cancel.is_set():
                        raise Cancelled("Cancelado.")
                    if not chunk:
                        continue
                    stream.write(chunk)
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise ValueError("Arquivo maior que 1 GB.")
                    progress(total, hinted_total or 0)
    except Cancelled:
        raise
    except requests.RequestException as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        if code in (401, 403):
            raise ValueError(f"MP4 direto recusado pelo Instagram (HTTP {code}).") from None
        raise ValueError("MP4 direto do Instagram expirou ou ficou indisponível.") from None
    size = _validate_mp4(part)
    return size


def _yt_dlp_base():
    executable = shutil.which("yt-dlp")
    if executable:
        return [executable]
    return [sys.executable, "-m", "yt_dlp"]


def _cookie_attempts(cookies_file=None):
    # Reels públicos: tenta sem cookies primeiro. Isso evita travar no banco
    # de cookies enquanto Chrome/Edge estão abertos. Se o Instagram exigir
    # login, seguimos para a sessão local do navegador.
    attempts = [("Anônimo", [])]
    if cookies_file:
        cookie_path = Path(cookies_file).expanduser()
        if cookie_path.is_file():
            attempts.append(("cookies.txt", ["--cookies", str(cookie_path.resolve())]))
    attempts.extend([
        ("Chrome", ["--cookies-from-browser", "chrome"]),
        ("Chrome Default", ["--cookies-from-browser", "chrome:Default"]),
        ("Edge", ["--cookies-from-browser", "edge"]),
        ("Edge Default", ["--cookies-from-browser", "edge:Default"]),
    ])
    return attempts


def _command(url, tmp_base, cookie_args):
    return [
        *_yt_dlp_base(),
        *cookie_args,
        "--no-playlist",
        "--concurrent-fragments", "2",
        "--merge-output-format", "mp4",
        "--remux-video", "mp4",
        "--format", "bv*+ba/b",
        "--newline",
        "--no-progress",
        "--max-filesize", "1G",
        "--no-overwrites",
        "-o", str(tmp_base) + ".%(ext)s",
        url,
    ]


def _run(command, log_path, cancel, timeout):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    started = time.monotonic()
    with Path(log_path).open("w", encoding="utf-8", errors="replace") as log:
        try:
            process = subprocess.Popen(
                command,
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
                creationflags=flags,
            )
        except OSError as exc:
            raise ValueError("Não foi possível iniciar o yt-dlp.") from exc
        while process.poll() is None:
            if cancel.is_set():
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                raise Cancelled("Cancelado.")
            elapsed = time.monotonic() - started
            # Se o navegador está aberto, o yt-dlp às vezes fica parado só em
            # "Extracting cookies from ...". Abandona essa tentativa e segue
            # para o próximo fallback sem consumir os 180s inteiros.
            if "--cookies-from-browser" in command and elapsed > 12:
                try:
                    snapshot = Path(log_path).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    snapshot = ""
                if "Extracting cookies from" in snapshot and "[download]" not in snapshot and "[Instagram]" not in snapshot:
                    process.kill()
                    process.wait(timeout=5)
                    return 2, snapshot + "\nCookie database ocupado pelo navegador."
            if elapsed > timeout:
                process.kill()
                process.wait(timeout=5)
                raise ValueError("O download do Instagram excedeu 180 segundos.")
            time.sleep(0.2)
    try:
        output = Path(log_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        output = ""
    return process.returncode, output


def _candidate(tmp_base):
    base = Path(tmp_base)
    candidates = [
        p for p in base.parent.glob(base.name + ".*")
        if p.is_file() and p.suffix.lower() == ".mp4"
    ]
    return max(candidates, key=lambda p: p.stat().st_mtime_ns) if candidates else None


def _error_message(output, kind, cookie_failure):
    text = (output or "").lower()
    if kind == "p" and any(word in text for word in (
        "no video", "there is no video", "not a video", "image", "photo"
    )):
        return "Esta publicação do Instagram não é um vídeo."
    if any(word in text for word in (
        "login required", "login to", "not logged in", "private",
        "challenge_required", "checkpoint_required", "requested content is not available"
    )):
        return "Instagram exigiu login. Confirme que o Chrome está logado neste perfil."
    if cookie_failure:
        return "Não foi possível ler a sessão do navegador. Feche o Chrome ou exporte cookies.txt e selecione em Preferências."
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    detail = lines[-1] if lines else "yt-dlp não retornou um vídeo."
    detail = re.sub(r"https?://\S+", "[URL]", detail)[:220]
    return "Não foi possível baixar este Reel com yt-dlp. " + detail


def download(v, folder, library, cancel, progress=lambda *_: None, cookies_file=None, timeout=180):
    url, _shortcode, kind = instagram_url(v.url)
    target = _safe_target(v, folder)
    existing = library.completed(v.id)
    if existing and Path(existing).resolve().parent == Path(folder).resolve():
        return existing, "Já baixado"

    part = target.with_suffix(".mp4.part")
    tmp_base = target.parent / ("." + target.stem + ".instagram_" + str(time.time_ns()))
    log_path = Path(str(tmp_base) + ".log")
    last_output = ""
    saw_cookie_failure = False
    started = time.monotonic()

    # Tentativa 1: URL assinada enviada pela extensão v1.6.
    direct_candidates = []
    explicit = _direct_media_url(getattr(v, "video_url", ""))
    if explicit:
        direct_candidates.append(explicit)
    for candidate in getattr(v, "media", []) or []:
        candidate = _direct_media_url(candidate)
        if candidate and candidate not in direct_candidates:
            direct_candidates.append(candidate)
    direct_error = ""
    try:
        for direct in direct_candidates[:4]:
            try:
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass
                size = _download_direct(direct, part, cancel, progress)
                digest = _sha256(part)
                if cancel.is_set():
                    raise Cancelled("Cancelado.")
                part.replace(target)
                library.mark(v.id, target, size, digest)
                return target, "Concluído"
            except Cancelled:
                raise
            except ValueError as exc:
                direct_error = str(exc)
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass

        # Tentativas 2/3: yt-dlp com sessão do navegador/cookies.txt e, por último, anônimo.
        for _label, cookie_args in _cookie_attempts(cookies_file):
            if cancel.is_set():
                raise Cancelled("Cancelado.")
            _cleanup(tmp_base)
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                last_output = "O download do Instagram excedeu 180 segundos."
                break
            command = _command(url, tmp_base, cookie_args)
            try:
                code, output = _run(command, log_path, cancel, remaining)
            except ValueError as exc:
                last_output = str(exc)
                continue
            last_output = output
            lower = output.lower()
            if any(token in lower for token in (
                "could not copy", "cookie database", "database is locked",
                "decrypt", "permission denied", "failed to load cookies"
            )):
                saw_cookie_failure = True
            candidate = _candidate(tmp_base)
            if code == 0 and candidate is None and kind == "p":
                raise ValueError("Esta publicação do Instagram não é um vídeo.")
            if code != 0 or candidate is None:
                continue

            candidate.replace(part)
            size = _validate_mp4(part)
            digest = _sha256(part)
            if cancel.is_set():
                raise Cancelled("Cancelado.")
            part.replace(target)
            library.mark(v.id, target, size, digest)
            progress(size, size)
            return target, "Concluído"

        raise ValueError(_error_message(last_output, kind, saw_cookie_failure))
    finally:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        _cleanup(tmp_base)
