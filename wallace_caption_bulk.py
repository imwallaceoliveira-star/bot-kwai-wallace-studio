"""Safe parsing helpers for profile-specific Instagram captions."""
from __future__ import annotations

import difflib
import re
import unicodedata


_HEADER = re.compile(r"^(?:PERFIL|CONTA)\s*:\s*(.*?)\s*$", re.IGNORECASE)


def _text_key(value: str) -> str:
    value = unicodedata.normalize('NFKC', str(value or '')).casefold()
    return ' '.join(value.split())


def _handle_key(value: str) -> str:
    return _text_key(value).lstrip('@').strip()


def _suggest(identifier: str, keys: dict[str, list[str]]) -> list[str]:
    needle = _handle_key(identifier) if identifier.strip().startswith('@') else _text_key(identifier)
    if not needle or not keys:
        return []
    close = difflib.get_close_matches(needle, keys.keys(), n=4, cutoff=0.58)
    return list(dict.fromkeys(pid for key in close for pid in keys[key]))[:6]


def parse_caption_blocks(text: str, profiles: list[dict]) -> dict:
    """Split only at exact registered standalone identifiers or explicit labels.

    A plain @mention within a caption is ordinary text. Unrecognized identifiers
    become blocks only when intentionally introduced by PERFIL: or CONTA:.
    """
    if not isinstance(text, str):
        raise ValueError('Cole um texto válido para identificar as legendas.')
    if not isinstance(profiles, list):
        raise ValueError('Não foi possível carregar os perfis cadastrados.')
    safe_profiles = [
        p for p in profiles
        if isinstance(p, dict) and isinstance(p.get('id'), str)
        and isinstance(p.get('handle'), str) and isinstance(p.get('name', ''), str)
        and not p.get('archived')
    ]
    by_handle: dict[str, list[str]] = {}
    by_name: dict[str, list[str]] = {}
    suggestions: dict[str, list[str]] = {}
    for profile in safe_profiles:
        handle = _handle_key(profile.get('handle', ''))
        name = _text_key(profile.get('name', ''))
        if handle:
            by_handle.setdefault(handle, []).append(profile['id'])
            suggestions.setdefault(handle, []).append(profile['id'])
        if name:
            by_name.setdefault(name, []).append(profile['id'])
            suggestions.setdefault(name, []).append(profile['id'])

    def match(identifier: str, with_suggestions: bool = False):
        clean = identifier.strip()
        if clean.startswith('@'):
            ids = by_handle.get(_handle_key(clean), [])
            if len(ids) == 1:
                return 'handle', ids[0], ids
            if len(ids) > 1:
                return 'ambiguous', None, ids
        else:
            ids = by_name.get(_text_key(clean), [])
            if len(ids) == 1:
                return 'name', ids[0], ids
            if len(ids) > 1:
                return 'ambiguous', None, ids
        return 'not_found', None, _suggest(clean, suggestions) if with_suggestions else []

    blocks = []
    current = None
    orphan_lines = []

    def begin(identifier: str, line_number: int, explicit: bool):
        match_type, profile_id, candidates = match(identifier, with_suggestions=explicit)
        return dict(
            id=f'caption-{len(blocks) + 1}', line=line_number,
            identifier=identifier, explicit=explicit, profile_id=profile_id,
            match=match_type, candidate_profile_ids=candidates, caption_lines=[],
        )

    def finish():
        nonlocal current
        if current is None:
            return
        lines = current.pop('caption_lines')
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        caption = '\n'.join(lines)
        current['caption'] = caption
        current['length'] = len(caption)
        current['empty'] = not caption.strip()
        blocks.append(current)
        current = None

    for line_number, line in enumerate(text.splitlines(), 1):
        candidate = line.strip()
        if candidate == '---':
            continue
        explicit_match = _HEADER.fullmatch(candidate)
        explicit = explicit_match is not None
        identifier = explicit_match.group(1).strip() if explicit_match else candidate
        match_type, profile_id, candidates = match(identifier) if identifier else ('not_found', None, [])
        recognized = match_type in ('handle', 'name', 'ambiguous')
        if recognized or explicit:
            finish()
            current = begin(identifier, line_number, explicit)
            continue
        if current is not None:
            current['caption_lines'].append(line)
        elif line.strip():
            orphan_lines.append(dict(line=line_number, text=line))

    finish()

    duplicate_groups: dict[str, list[dict]] = {}
    for block in blocks:
        if block['profile_id']:
            duplicate_groups.setdefault(block['profile_id'], []).append(block)
    for group in duplicate_groups.values():
        if len(group) > 1:
            for block in group:
                block['duplicate'] = True

    for block in blocks:
        block.setdefault('duplicate', False)
        if block['empty']:
            block['status'] = 'empty'
        elif block['match'] == 'ambiguous':
            block['status'] = 'ambiguous'
        elif block['match'] == 'not_found':
            block['status'] = 'not_found'
        elif block['duplicate']:
            block['status'] = 'duplicate'
        else:
            block['status'] = 'matched'

    found = len({block['profile_id'] for block in blocks if block['profile_id']})
    not_found = sum(block['match'] == 'not_found' for block in blocks)
    conflicts = sum(block['match'] == 'ambiguous' or block['duplicate'] for block in blocks)
    return dict(
        blocks=blocks,
        counts=dict(found=found, not_found=not_found, conflicts=conflicts, total=len(blocks)),
        orphan_lines=orphan_lines,
    )
