"""Importacao manual de links publicos de Reels do Facebook para o Explorar.

Nao navega no Facebook, nao extrai cookies e nao inicia downloads/publicacoes.
A requisicao parte da aba autenticada do Wallace Studio.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlsplit, parse_qs

from flask import jsonify, request
from wallace_core import Video

_ALLOWED_HOSTS = {"facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com"}
_ID = re.compile(r"^[0-9]{5,30}$")
_COVER_HOST = re.compile(r"(^|\.)((facebook|fbcdn)\.(com|net)|fbsbx\.com)$", re.I)


def facebook_reel_url(value):
    if not isinstance(value, str) or len(value) > 1800:
        raise ValueError("Link do Reel invalido.")
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        raise ValueError("Link do Reel invalido.") from None
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in _ALLOWED_HOSTS:
        raise ValueError("Use um link HTTPS do Facebook.")
    bits = [part for part in parsed.path.strip("/").split("/") if part]
    reel_id = ""
    for i, part in enumerate(bits):
        if part in ("reel", "reels", "videos") and i + 1 < len(bits) and _ID.fullmatch(bits[i + 1]):
            reel_id = bits[i + 1]
            break
    if not reel_id and bits and bits[0] == "watch":
        reel_id = (parse_qs(parsed.query).get("v") or [""])[0]
    if not _ID.fullmatch(reel_id):
        raise ValueError("Nao foi possivel encontrar o ID de um Reel. Abra o video e copie seu link direto.")
    return "https://www.facebook.com/reel/" + reel_id, reel_id


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if 0 <= value <= 10_000_000_000 else None


def _cover(value):
    if not isinstance(value, str) or len(value) > 2000:
        return []
    try:
        url = urlsplit(value)
    except ValueError:
        return []
    return [value] if url.scheme == "https" and _COVER_HOST.search(url.hostname or "") else []


def prepare_import(data):
    if not isinstance(data, dict):
        raise ValueError("Dados de importacao invalidos.")
    items = data.get("reels")
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise ValueError("Selecione de 1 a 100 Reels para importar.")
    page = data.get("pageName") or "Facebook"
    if not isinstance(page, str):
        page = "Facebook"
    page = re.sub(r"\s+", " ", page).strip()[:100]
    imported = []
    seen = set()
    rejected = 0
    for obj in items:
        if not isinstance(obj, dict):
            rejected += 1
            continue
        try:
            link, rid = facebook_reel_url(obj.get("url"))
        except ValueError:
            rejected += 1
            continue
        if rid in seen:
            continue
        seen.add(rid)
        title = obj.get("title") if isinstance(obj.get("title"), str) else ""
        title = re.sub(r"\s+", " ", title).strip()[:240] or ("Facebook Reel " + rid)
        duration = obj.get("durationSec")
        duration = float(duration) if isinstance(duration, (int, float)) and not isinstance(duration, bool) and 0 < duration < 86400 else None
        imported.append(Video(
            id="facebook_" + rid, url=link, source="facebook", external_id=rid,
            title=title, author=page, views=_number(obj.get("views")),
            likes=_number(obj.get("likes")), comments=_number(obj.get("comments")),
            shares=_number(obj.get("shares")), covers=_cover(obj.get("coverUrl")),
            duration=duration, needs_resolve=True,
        ))
    if not imported:
        raise ValueError("Nenhum Reel valido foi encontrado na selecao.")
    return page, imported, rejected


def register_facebook_collector(app, studio):
    @app.post("/api/facebook-collector/import")
    def facebook_collector_import():
        page, imported, rejected = prepare_import(request.get_json(silent=True) or {})
        with studio.lock:
            if studio.shutting_down:
                raise ValueError("O Studio esta reiniciando. Tente novamente depois.")
            existing = set(studio.records)
            studio.records.update({v.id: v for v in imported})
            studio.current = [v.id for v in imported]
            studio.context = dict(query=page, mode="Perfil", network="Facebook", provider="extension")
            studio.cursor = None
            studio.more = False
            studio.pages = 1
            studio.covers.clear()
            studio.source = f"Facebook Reels · {page} · {datetime.now():%d/%m %H:%M} · extensao"
            studio.status = f"{len(imported)} Reel(s) do Facebook importado(s) para Explorar."
            studio.state_revision += 1
        try:
            studio.library.save(imported)
        except Exception:
            pass
        return jsonify(ok=True, imported=len(imported),
                       inserted=sum(v.id not in existing for v in imported),
                       duplicates=sum(v.id in existing for v in imported),
                       rejected=rejected, page=page, destination="explore")
