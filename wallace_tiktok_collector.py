"""Import TikTok videos already visible in the user's browser into Explore."""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlsplit

from flask import jsonify, request

from wallace_core import Video

_ID = re.compile(r"^[0-9]{8,24}$")
_HANDLE = re.compile(r"^[A-Za-z0-9._]{1,64}$")
_COVER_HOSTS = ("tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com", "byteoversea.net", "byteimg.com")


def tiktok_video_url(value):
    if not isinstance(value, str) or len(value) > 1800:
        raise ValueError("Link do vídeo TikTok inválido.")
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        raise ValueError("Link do vídeo TikTok inválido.") from None
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (host == "tiktok.com" or host.endswith(".tiktok.com")):
        raise ValueError("Use um link HTTPS do TikTok.")
    match = re.fullmatch(r"/@([A-Za-z0-9._]{1,64})/video/([0-9]{8,24})/?", parsed.path)
    if not match:
        raise ValueError("O link precisa apontar para um vídeo TikTok público.")
    handle, video_id = match.groups()
    return f"https://www.tiktok.com/@{handle}/video/{video_id}", handle, video_id


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if 0 <= value <= 10_000_000_000 else None


def _cover(value):
    if not isinstance(value, str) or len(value) > 2000:
        return []
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return []
    host = (parsed.hostname or "").lower()
    allowed = any(host == suffix or host.endswith("." + suffix) for suffix in _COVER_HOSTS)
    return [value.strip()] if parsed.scheme == "https" and allowed else []


def prepare_import(data):
    if not isinstance(data, dict):
        raise ValueError("Dados de importação inválidos.")
    items = data.get("videos")
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise ValueError("Selecione de 1 a 100 vídeos TikTok para importar.")
    query = data.get("query")
    if not isinstance(query, str):
        query = "TikTok"
    query = re.sub(r"\s+", " ", query).strip()[:120] or "TikTok"
    mode = data.get("mode") if data.get("mode") in ("Perfil", "Palavra-chave") else "Palavra-chave"
    imported = []
    seen = set()
    rejected = 0
    for item in items:
        if not isinstance(item, dict):
            rejected += 1
            continue
        try:
            url, handle, video_id = tiktok_video_url(item.get("url"))
        except ValueError:
            rejected += 1
            continue
        if video_id in seen:
            continue
        seen.add(video_id)
        title = item.get("title") if isinstance(item.get("title"), str) else ""
        title = re.sub(r"\s+", " ", title).strip()[:240] or f"TikTok de @{handle}"
        imported.append(Video(
            id="tiktok_" + video_id, url=url, source="TikTok", external_id=video_id,
            title=title, author=handle, views=_number(item.get("views")),
            likes=_number(item.get("likes")), comments=_number(item.get("comments")),
            shares=_number(item.get("shares")), covers=_cover(item.get("coverUrl")),
            needs_resolve=True,
        ))
    if not imported:
        raise ValueError("Nenhum vídeo TikTok válido foi encontrado na seleção.")
    return query, mode, imported, rejected


def register_tiktok_collector(app, studio):
    @app.post("/api/tiktok-collector/import")
    def tiktok_collector_import():
        query, mode, imported, rejected = prepare_import(request.get_json(silent=True) or {})
        with studio.lock:
            if studio.shutting_down:
                raise ValueError("O Studio está reiniciando. Tente novamente depois.")
            existing = set(studio.records)
            studio.records.update({video.id: video for video in imported})
            studio.current = [video.id for video in imported]
            studio.context = dict(query=query, mode=mode, network="TikTok", provider="extension")
            studio.cursor = None
            studio.more = False
            studio.pages = 1
            studio.covers.clear()
            studio.source = f"TikTok · {query} · {datetime.now():%d/%m %H:%M} · navegador"
            studio.status = f"{len(imported)} vídeo(s) TikTok recebidos do navegador."
            studio.state_revision += 1
        try:
            studio.library.save(imported)
        except Exception:
            pass
        return jsonify(ok=True, imported=len(imported), inserted=sum(v.id not in existing for v in imported),
                       duplicates=sum(v.id in existing for v in imported), rejected=rejected,
                       query=query, mode=mode, destination="explore")
