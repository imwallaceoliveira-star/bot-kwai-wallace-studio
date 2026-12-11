"""Small deterministic Portuguese intent parser and schedule planner."""

from datetime import date, datetime, time, timedelta
import re
import unicodedata


WEEKDAYS = {
    "segunda": 0, "segunda-feira": 0,
    "terca": 1, "terca-feira": 1,
    "quarta": 2, "quarta-feira": 2,
    "quinta": 3, "quinta-feira": 3,
    "sexta": 4, "sexta-feira": 4,
    "sabado": 5, "domingo": 6,
}


def _fold(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in value if not unicodedata.combining(ch)).casefold()


def parse_objective(text, profiles, selected_profile="", today=None):
    """Parse common Studio commands without an LLM or executing any action."""
    raw = str(text or "").strip()
    if not raw or len(raw) > 600:
        raise ValueError("Descreva o objetivo em até 600 caracteres.")
    folded = _fold(raw)
    profile = next((p for p in profiles if p.get("id") == selected_profile and not p.get("archived")), None)
    mentioned = re.search(r"(?<!\w)@([\w.]{2,60})", raw)
    if mentioned:
        handle = mentioned.group(1).casefold()
        found = [p for p in profiles if not p.get("archived") and str(p.get("handle", "")).lstrip("@").casefold() == handle]
        if len(found) == 1:
            profile = found[0]
        elif not found:
            raise ValueError(f"Não encontrei o perfil @{handle} no Editor.")
    if profile is None:
        names = []
        for item in profiles:
            if item.get("archived"):
                continue
            label = _fold(item.get("name", ""))
            handle = _fold(str(item.get("handle", "")).lstrip("@"))
            if label and label in folded or handle and handle in folded:
                names.append(item)
        if len(names) == 1:
            profile = names[0]
        elif len(names) > 1:
            raise ValueError("O texto combina com mais de um perfil. Escolha a conta na lista.")
    if not profile:
        raise ValueError("Escolha um perfil do Editor para montar o plano.")

    count_match = re.search(r"\b(\d{1,3})\s*(?:reels?|videos?|posts?)\b", folded)
    requested_count = int(count_match.group(1)) if count_match else None
    if requested_count is not None and not 1 <= requested_count <= 200:
        raise ValueError("A meta precisa ficar entre 1 e 200 vídeos.")

    today = today or date.today()
    until = None
    if "hoje" in folded:
        until = today
    elif "amanha" in folded:
        until = today + timedelta(days=1)
    else:
        day_match = re.search(r"\b(?:ate|para|ate o dia)\s+(?:proximo\s+)?(segunda(?:-feira)?|terca(?:-feira)?|quarta(?:-feira)?|quinta(?:-feira)?|sexta(?:-feira)?|sabado|domingo)\b", folded)
        if day_match:
            target_weekday = WEEKDAYS[day_match.group(1)]
            days_ahead = (target_weekday - today.weekday()) % 7
            until = today + timedelta(days=days_ahead or 7)
        else:
            date_match = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b", raw)
            if date_match:
                day, month, year = date_match.groups()
                until = date(int(year or today.year), int(month), int(day))
                if until < today and not year:
                    until = date(today.year + 1, int(month), int(day))

    mode = "now_and_schedule" if any(phrase in folded for phrase in ("agora e o restante", "5 agora", "publicar agora", "publique agora")) else "schedule"
    source = "Instagram" if "instagram" in folded else "Dailymotion" if "dailymotion" in folded else "Kwai"
    return {
        "profile": {"id": profile["id"], "name": profile.get("name") or profile.get("handle"), "handle": profile.get("handle", "")},
        "objective": raw,
        "intent": "COMPLETE_COVERAGE" if any(w in folded for w in ("abastec", "complet", "agenda", "agend")) else "SEARCH_CONTENT",
        "requested_count": requested_count,
        "until": until.isoformat() if until else "",
        "source": source,
        "delivery_mode": mode,
    }


def build_plan(parsed, query_terms, reserved=None, daily_limit=5, start_day=None, publish_time="09:00", requested_count=None):
    """Calculate a transparent plan from the cached calendar occupancy."""
    terms = list(dict.fromkeys(str(term).strip() for term in (query_terms or []) if str(term).strip()))
    if not terms:
        profile_name = parsed["profile"].get("name") or parsed["profile"].get("handle")
        terms = [profile_name]
    if len(terms) > 20 or any(len(term) > 120 for term in terms):
        raise ValueError("Use até 20 termos de busca, com no máximo 120 caracteres cada.")
    limit = 10 if str(daily_limit) in ("10", "daynight", "5+5") else 5
    today = date.today()
    first = date.fromisoformat(start_day) if start_day else today + timedelta(days=1)
    if first < today:
        raise ValueError("A data inicial não pode estar no passado.")
    end = date.fromisoformat(parsed["until"]) if parsed.get("until") else first + timedelta(days=6)
    if end < first:
        raise ValueError("A data final deve ser igual ou posterior à inicial.")
    if (end - first).days > 365:
        raise ValueError("O planejamento pode cobrir até 365 dias.")
    capacity = dict(reserved or {})
    free_by_day = []
    day = first
    while day <= end:
        used = max(0, int(capacity.get(day.isoformat(), 0) or 0))
        free = max(0, limit - used)
        if free:
            free_by_day.append({"date": day.isoformat(), "free": free, "used": used})
        day += timedelta(days=1)
    free_total = sum(item["free"] for item in free_by_day)
    goal = requested_count or parsed.get("requested_count") or free_total or limit
    goal = max(1, min(int(goal), 200))
    if parsed.get("delivery_mode") == "now_and_schedule":
        estimated_future = max(0, goal - min(goal, 5))
        future_capacity = max(0, free_total)
        if estimated_future > future_capacity:
            free_total = future_capacity
            goal = min(goal, 5 + future_capacity)
    if requested_count is None and parsed.get("requested_count") is None and free_total:
        goal = free_total
    try:
        hour, minute = [int(part) for part in publish_time.split(":", 1)]
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError
        normalized_time = time(hour, minute).strftime("%H:%M")
    except (AttributeError, TypeError, ValueError):
        raise ValueError("Escolha um horário válido, como 09:00.") from None
    return {
        "profile": parsed["profile"],
        "objective": parsed["objective"],
        "intent": parsed["intent"],
        "source": parsed["source"],
        "query_terms": terms,
        "start_day": first.isoformat(),
        "until": end.isoformat(),
        "daily_limit": limit,
        "publish_time": normalized_time,
        "delivery_mode": parsed["delivery_mode"],
        "requested_count": goal,
        "free_slots": free_total,
        "free_by_day": free_by_day,
        "calendar_verified": False,
        "calendar_note": "Estimativa baseada na agenda local sincronizada; será reconferida na mLabs antes do agendamento.",
    }
