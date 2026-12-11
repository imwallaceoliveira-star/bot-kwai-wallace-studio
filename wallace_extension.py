"""Bridge local e isolado para a extensão Wallace Studio · Instagram Miner.

Não altera a coleta do Kwai. Recebe apenas metadados de Reels já visíveis no
Instagram e os transforma em registros do Explorar; o download continua usando
o pipeline social já existente do Studio.
"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import urlsplit
import re

from flask import jsonify, request

from wallace_core import Video


def _instagram_reel_url(value):
    if not isinstance(value, str):
        raise ValueError("URL do Reel inválida.")
    raw = value.strip()
    try:
        parsed = urlsplit(raw)
    except ValueError:
        raise ValueError("URL do Reel inválida.") from None
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in ("instagram.com", "www.instagram.com"):
        raise ValueError("A extensão só pode importar Reels do Instagram.")
    parts = [p for p in parsed.path.split("/") if p]
    marker = next((i for i,p in enumerate(parts) if p in ("reel","reels","p")), -1)
    shortcode = parts[marker + 1] if marker >= 0 and marker + 1 < len(parts) else ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,100}", shortcode):
        raise ValueError("O link não revelou um shortcode de Reel/publicação válido.")
    kind = "p" if marker >= 0 and parts[marker] == "p" else "reel"
    return f"https://www.instagram.com/{kind}/{shortcode}/", shortcode


def _metric(value):
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if 0 <= number < 10_000_000_000 else None


def _cover(value):
    if not isinstance(value, str):
        return []
    value = value.strip()
    try:
        parsed = urlsplit(value)
    except ValueError:
        return []
    if parsed.scheme != "https" or not parsed.hostname:
        return []
    return [value]


def _media_urls(values):
    if not isinstance(values, list):
        return []
    out = []
    for value in values[:12]:
        if not isinstance(value, str):
            continue
        value = value.strip()
        try:
            parsed = urlsplit(value)
        except ValueError:
            continue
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
            continue
        if value not in out:
            out.append(value)
        if len(out) >= 8:
            break
    return out


def register_extension(app, studio):
    @app.get("/api/extension/status")
    def extension_status():
        return jsonify(ok=True, studio="Wallace Studio", port=request.host.split(":")[-1])

    @app.get("/api/extension/open-url")
    def extension_open_url():
        return jsonify(ok=True, url=f"/?launch={app.local_token}")

    @app.post("/api/extension/instagram/clear")
    def extension_instagram_clear():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError("Dados de limpeza inválidos.")

        raw_handle = data.get("handle")
        handle = raw_handle.strip().lstrip("@").lower() if isinstance(raw_handle, str) else ""
        clear_all = bool(data.get("all"))
        if not clear_all and not handle:
            raise ValueError("Informe o perfil a limpar.")

        with studio.lock:
            ids = []
            for vid, video in list(studio.records.items()):
                if str(getattr(video, "source", "") or "").casefold() != "instagram":
                    continue
                author = str(getattr(video, "author", "") or "").lstrip("@").lower()
                if clear_all or author == handle:
                    ids.append(vid)
            for vid in ids:
                studio.records.pop(vid, None)
            studio.current = [vid for vid in studio.current if vid not in ids]
            if studio.context and studio.context.get("network") == "Instagram":
                if clear_all or str(studio.context.get("query", "")).lstrip("@").lower() == handle:
                    studio.current = []
                    studio.context = None
                    studio.source = "Instagram · itens limpos pela extensão"
            studio.covers.clear()
            studio.status = f"{len(ids)} vídeo(s) Instagram removido(s) do Studio."

        if ids:
            try:
                with studio.library.connect() as db:
                    db.executemany("DELETE FROM videos WHERE id=?", [(vid,) for vid in ids])
                    db.executemany("DELETE FROM snapshots WHERE id=?", [(vid,) for vid in ids])
            except Exception:
                pass

        return jsonify(ok=True, deleted=len(ids))

    @app.post("/api/extension/instagram/import")
    def extension_instagram_import():
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise ValueError("Dados da extensão inválidos.")

        reels = data.get("reels")
        if not isinstance(reels, list) or not reels or len(reels) > 100:
            raise ValueError("Envie entre 1 e 100 Reels por importação.")

        profile_handle = data.get("profileHandle")
        if not isinstance(profile_handle, str):
            profile_handle = ""
        profile_handle = profile_handle.strip()[:80]
        if profile_handle and not profile_handle.startswith("@"):
            profile_handle = "@" + profile_handle

        source_query = data.get("sourceQuery")
        if not isinstance(source_query, str):
            source_query = ""
        source_query = re.sub(r"\s+", " ", source_query).strip()[:120]
        source_mode = data.get("sourceMode")
        if source_mode not in ("hashtag", "keyword"):
            source_query = ""
            source_mode = "profile"

        imported = []
        failures = 0
        seen = set()
        for item in reels:
            if not isinstance(item, dict):
                failures += 1
                continue
            try:
                url, shortcode = _instagram_reel_url(item.get("url"))
            except ValueError:
                failures += 1
                continue
            vid = "instagram_" + shortcode
            if vid in seen:
                continue
            seen.add(vid)

            title = item.get("title")
            if not isinstance(title, str) or not title.strip():
                title = f"Reel {shortcode}"
            title = re.sub(r"\s+", " ", title).strip()[:240]

            author = profile_handle.lstrip("@")
            if not author and source_query:
                raw_author = item.get("owner")
                raw_author = raw_author.strip().lstrip("@") if isinstance(raw_author, str) else ""
                author = raw_author[:80] if re.fullmatch(r"[A-Za-z0-9._]{1,80}", raw_author) else ""

            imported.append(Video(
                id=vid,
                url=url,
                title=title,
                author=author,
                views=_metric(item.get("views")),
                likes=_metric(item.get("likes")),
                comments=_metric(item.get("comments")),
                shares=_metric(item.get("shares")),
                covers=_cover(item.get("coverUrl")),
                media=_media_urls(item.get("mediaUrls")),
                duration=(float(item.get("durationSec")) if isinstance(item.get("durationSec"), (int,float)) and not isinstance(item.get("durationSec"), bool) and 0 < float(item.get("durationSec")) < 86400 else None),
                source="instagram",
                external_id=shortcode,
                video_url=(_media_urls([item.get("videoUrl")])[0] if _media_urls([item.get("videoUrl")]) else ""),
                needs_resolve=bool(item.get("needsResolve")) or not bool(_media_urls([item.get("videoUrl")])),
            ))

        if not imported:
            raise ValueError("Nenhum Reel válido foi recebido da extensão.")

        with studio.lock:
            previous = set(studio.records)
            studio.records.update({v.id: v for v in imported})
            studio.current = [v.id for v in imported]
            # The desktop polls /api/activity using this revision. Without the
            # bump, the extension import is stored but never reaches the UI.
            studio.state_revision += 1
            context_query = source_query or profile_handle or "Instagram"
            context_mode = {"hashtag": "Hashtag", "keyword": "Palavra-chave"}.get(source_mode, "Perfil")
            studio.context = dict(
                query=context_query,
                mode=context_mode,
                network="Instagram",
                provider="extension",
            )
            studio.cursor = None
            studio.more = False
            studio.pages = 1
            studio.covers.clear()
            studio.source = (
                f"Instagram · {context_query} · "
                f"{datetime.now():%d/%m às %H:%M:%S} · extensão"
            )
            studio.status = (
                f"{len(imported)} Reel(s) do Instagram prontos no Explorar"
                + (f" a partir de {source_query}." if source_query else ".")
                + (f" {failures} item(ns) ignorado(s)." if failures else "")
            )

        # Mantém metadados disponíveis no Library.
        try:
            studio.library.save(imported)
        except Exception:
            pass

        # A extensão serve apenas como fonte do Explorar.
        # Download só começa depois que o usuário selecionar no Studio
        # e clicar em Preparar lote / Baixar.
        duplicates = sum(1 for v in imported if v.id in previous)
        inserted = len(imported) - duplicates
        return jsonify(
            ok=True,
            inserted=inserted,
            duplicates=duplicates,
            imported=len(imported),
            failures=failures,
            rejected=failures,
            source="instagram",
            destination="explore",
        )
