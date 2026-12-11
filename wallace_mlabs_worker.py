"""Isolated headed Chrome worker with one durable browser profile per mLabs account."""
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path


def browser_session_start_hint(error):
    """Return a safe, actionable hint without exposing Playwright's raw error."""
    detail = str(error or '').casefold()
    if any(marker in detail for marker in (
        'disk is full', 'no space left', 'not enough space',
        'winerror 112', 'there is not enough space on the disk',
    )):
        return (
            'O disco ficou sem espaço ao abrir a sessão da mLabs. '
            'Libere espaço e retome; nenhum Reel foi enviado.'
        )
    if 'timeout' in detail or 'timed out' in detail:
        return (
            'O Chrome demorou mais que o tempo limite para abrir a sessão salva da mLabs. '
            'Nenhum Reel foi enviado; tente retomar novamente.'
        )
    profile_lock_markers = (
        'user data directory is already in use',
        'profile is already in use',
        'profile appears to be in use',
        'processsingleton',
        'singletonlock',
        'failed to create a processsingleton',
    )
    if any(marker in detail for marker in profile_lock_markers):
        return (
            'A sessão do Chrome desta conta está aberta em outra janela. '
            'Conclua o que estiver fazendo nela, feche-a e retome; nenhum Reel foi enviado.'
        )
    if any(marker in detail for marker in (
        'executable doesn\'t exist', 'browser was not found',
        'chrome not found', 'failed to launch because executable',
    )):
        return (
            'O Google Chrome não foi localizado ou não conseguiu iniciar. '
            'Confira a instalação e retome; nenhum Reel foi enviado.'
        )
    return (
        'O Chrome não conseguiu abrir a sessão salva da mLabs. '
        'Confira se outra janela está usando a sessão desta conta e retome; '
        'nenhum Reel foi enviado.'
    )


TEST_REELS_CONFIRMATION_ERROR = (
    'Modo Reels de teste não confirmado antes do upload'
)

MAX_REEL_BYTES = 300_000_000
MAX_FACEBOOK_REEL_BYTES = 100_000_000


def batch_network(batch):
    """Read the saved network from dicts and sqlite3.Row values alike."""
    try:
        return batch['network'] or 'instagram'
    except (IndexError, KeyError, TypeError):
        return 'instagram'


def schedule_date_value_matches(expected_br, actual_value):
    """Compare a scheduled date across native HTML date and localized text inputs."""
    try:
        expected = datetime.strptime(str(expected_br or '').strip(), '%d/%m/%Y').date()
    except (TypeError, ValueError):
        return False
    actual = str(actual_value or '').strip()
    if not actual:
        return False
    candidates = [actual]
    if 'T' in actual:
        candidates.append(actual.split('T', 1)[0])
    elif ' ' in actual:
        candidates.append(actual.split(' ', 1)[0])
    for candidate in candidates:
        for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
            try:
                if datetime.strptime(candidate, fmt).date() == expected:
                    return True
            except ValueError:
                continue
    return False


def set_schedule_date(page, fallback_set_date, expected_br):
    """Set and verify mLabs' native date input before falling back to the legacy helper."""
    native_fields = []
    try:
        inputs = page.locator('input[type="date"]')
        for index in range(min(inputs.count(), 10)):
            field = inputs.nth(index)
            try:
                if field.is_visible():
                    native_fields.append(field)
            except Exception:
                continue
    except Exception:
        pass

    native_field = native_fields[0] if len(native_fields) == 1 else None
    expected_iso = ''
    try:
        expected_iso = datetime.strptime(str(expected_br or '').strip(), '%d/%m/%Y').date().isoformat()
    except (TypeError, ValueError):
        return False

    if native_field is not None:
        try:
            if schedule_date_value_matches(expected_br, native_field.input_value()):
                return True
            native_field.fill(expected_iso)
            try:
                native_field.press('Tab')
            except Exception:
                pass
            try:
                page.wait_for_timeout(200)
            except Exception:
                pass
            if schedule_date_value_matches(expected_br, native_field.input_value()):
                return True
        except Exception:
            pass

    try:
        if not fallback_set_date(expected_br):
            return False
    except Exception:
        return False

    # If a unique native date field exists, trust only its actual value.
    if native_field is not None:
        try:
            return schedule_date_value_matches(expected_br, native_field.input_value())
        except Exception:
            return False
    return True


class ReelSizeRejected(RuntimeError):
    """mLabs explicitly discarded this item; no publication can have happened."""


def reel_size_rejection(text):
    normalized = ' '.join((text or '').casefold().split())
    return bool(re.search(r'(?:reels?|v[íi]deos?).{0,100}(?:300\s*m(?:b|egabytes?)|tamanho\s+m[áa]ximo)', normalized))


def classify_mlabs_expired_access(text, today=None):
    """Classify explicit mLabs expiry screens without relying on page structure."""
    original = ' '.join(str(text or '').split())
    normalized = ''.join(
        char for char in unicodedata.normalize('NFD', original.casefold())
        if unicodedata.category(char) != 'Mn'
    )
    social_expiry = bool(
        re.search(r'\bredes sociais\b.{0,70}\bexpirad[oa]s?\b', normalized)
        and (
            re.search(r'\breconect', normalized)
            or re.search(r'posts?\s+nao\s+serao\s+agendad', normalized)
        )
    )
    if social_expiry:
        return ('social_networks', '')

    inactive_profile_expiry = bool(
        re.search(r'\binativo\b.{0,100}\bexpirad[oa]\s+em\b', normalized)
    )
    if not re.search(
        r'fora\s+do\s+seu\s+periodo\s+de\s+teste|'
        r'periodo\s+de\s+teste.{0,100}(expir|encerr|termin|acab)|'
        r'(acesso|plano).{0,80}(expir|encerr)',
        normalized,
    ) and not inactive_profile_expiry:
        return None

    expiry = ''
    match = re.search(
        r'(?:v[áa]lid[oa]\s+at[ée]|expira(?:\s+em)?|expirad[oa]\s+em|at[ée])\s*:?\s*(\d{1,2}/\d{1,2}/\d{4})',
        original,
        re.I,
    )
    if match:
        try:
            expiry_date = datetime.strptime(match.group(1), '%d/%m/%Y').date()
            expiry = expiry_date.isoformat()
            # mLabs displays the last valid day in its expiry notice. Keep the
            # account usable through that date; only pause from the following day.
            if expiry_date >= (today or datetime.now().date()):
                return None
        except ValueError:
            pass
    return ('subscription', expiry)


def is_mlabs_plans_url(url):
    """Identify mLabs' subscription page so auth redirects are not fought."""
    return bool(re.match(r'^https?://mlabsplans\.mlabs\.io(?:/|$)', str(url or '').strip(), re.I))


def check_reel_size_rejection(page):
    try:
        if reel_size_rejection(page.locator('body').inner_text(timeout=1000)):
            raise ReelSizeRejected('Vídeo acima de 300 MB: a mLabs descartou este Reel.')
    except ReelSizeRejected:
        raise
    except Exception:
        pass


class MlabsCharacterLimitRejected(RuntimeError):
    """A clear mLabs validation rejection; the post was not accepted."""


def mlabs_character_limit_rejection(text):
    original = ' '.join(str(text or '').split())
    normalized = ''.join(
        char for char in unicodedata.normalize('NFD', original.casefold())
        if unicodedata.category(char) != 'Mn'
    )
    return bool(
        re.search(
            r'(?:agendamentos?|posts?).{0,180}(?:exced\w*|ultrapass\w*).{0,120}limite.{0,40}caracter',
            normalized,
        )
        or re.search(
            r'limite.{0,40}caracter.{0,100}(?:exced\w*|ultrapass\w*)',
            normalized,
        )
    )


def check_mlabs_character_limit_rejection(page):
    try:
        body = page.locator('body').inner_text(timeout=1000)
    except Exception:
        return
    if mlabs_character_limit_rejection(body):
        raise MlabsCharacterLimitRejected(
            'A mLabs rejeitou o post por limite de caracteres. '
            'Este lote foi pausado; revise a legenda antes de retomar.'
        )


def prepare_test_reels_before_upload(batch, bot, page, status):
    """Set and verify Test Reels on the empty composer before attaching a video."""
    if not batch['test_reels']:
        return
    status('Confirmando modo Reels de teste antes do upload')
    try:
        enabled=bot.enable_test_reels_mode(page, force=True)
    except Exception:
        if page.is_closed():
            reason='A sessão da mLabs fechou durante a configuração; nenhum upload foi iniciado.'
        else:
            reason='Não foi possível concluir a configuração de Reels de teste; nenhum upload foi iniciado.'
        raise RuntimeError(f'{TEST_REELS_CONFIRMATION_ERROR}: {reason}') from None
    if not enabled:
        reason=getattr(bot,'_test_reels_failure_reason','')
        safe_reasons=(
            'Não localizei a opção Manual/Automático em Configurações avançadas > Teste.',
            'Não consegui selecionar a opção Manual/Automático de Reels de teste.',
            'A mLabs não confirmou a opção Manual/Automático de Reels de teste.',
            'Não encontrei “Salvar e voltar” após confirmar Reels de teste.',
            'Não foi possível ler as configurações de Reels de teste da mLabs.',
            'A sessão da mLabs fechou durante a configuração; nenhum upload foi iniciado.',
            'Não foi possível concluir a configuração de Reels de teste; nenhum upload foi iniciado.',
        )
        if reason not in safe_reasons:
            reason='A mLabs não confirmou a opção Manual/Automático de Reels de teste.'
        raise RuntimeError(f'{TEST_REELS_CONFIRMATION_ERROR}: {reason}')
    status('Modo Reels de teste confirmado · iniciando upload')


def batch_failure_must_pause(error, submitted, page_closed, stage):
    if isinstance(error, MlabsCharacterLimitRejected):
        return True
    if isinstance(error, ReelSizeRejected):
        return False
    message = str(error or '')
    blocking_prefixes = (
        'Acesso mLabs expirado',
        'Não foi possível confirmar o canal de destino na mLabs.',
        'A tela de publicação',
        'Data de publicação não confirmada.',
        'Horário de publicação não confirmado.',
        'O campo de legenda não foi localizado',
        'Confira na mLabs',
        'Modo Reels de teste não confirmado',
        'Configurações avançadas não confirmadas:',
    )
    return bool(
        submitted or page_closed
        or stage in (
            'abrir o formulário de publicação',
            'aguardar o processamento do vídeo',
            'substituir a legenda do post',
            'reconectar à mLabs',
            'selecionar o canal Reels',
            'confirmar o canal de destino',
            'confirmar o modo Reels de teste',
            'confirmar música e colaboração',
        )
        or message.startswith(blocking_prefixes)
    )


def apply_reel_cover_with_retry(bot, page, path, status=None, attempts=3, retry_wait_ms=1800):
    """Retry only the pre-publication cover step; it is safe before the final submit click."""
    attempts=max(1,min(3,int(attempts or 3)))
    for attempt in range(1,attempts+1):
        try:
            if bot.apply_reel_cover(page,Path(path)):
                return True
        except Exception:
            # Cover upload is before the final publication click, so a bounded
            # retry cannot create a duplicate post. Keep diagnostics sanitized.
            pass
        if attempt>=attempts:
            return False
        try:
            if page.is_closed():
                return False
        except Exception:
            pass
        if status:
            status(f'A capa ainda não foi confirmada · tentando novamente ({attempt+1}/{attempts})')
        try:
            page.wait_for_timeout(retry_wait_ms)
        except Exception:
            try:
                if page.is_closed():
                    return False
            except Exception:
                return False
    return False


def submission_needs_review_but_can_continue(error, submitted, page_closed, stage):
    """Never retry an uncertain final click; let independent queued Reels proceed."""
    return bool(
        submitted and not page_closed
        and stage == 'confirmar o agendamento/publicação na mLabs'
        and not isinstance(error, ReelSizeRejected)
        and not isinstance(error, MlabsCharacterLimitRejected)
        and not str(error).startswith('Acesso mLabs expirado')
    )


def closed_session_recovery(submitted, page_closed):
    """Pause after a closed mLabs session; never auto-retry an uncertain batch."""
    if not page_closed:
        return 'continue'
    # Even when the current Reel has not reached the final click, the closed
    # composer/session is a batch-level failure. Keep the item queued for an
    # explicit resume instead of cycling new Chrome sessions automatically.
    return 'pause_review' if submitted else 'pause_retry'


def caption_text(page):
    for field in (page.get_by_label(re.compile(r'legenda|texto do post',re.I)),
                  page.locator('textarea'),page.locator('[contenteditable="true"]')):
        try:
            if field.count():
                value=field.first.input_value() if field.first.evaluate('(e) => "value" in e') else field.first.inner_text()
                if value.strip():return value.strip()
        except Exception:pass
    return ''


def caption_matches(actual, expected, exact=False):
    def comparable(value):
        return (
            unicodedata.normalize('NFC', str(value or ''))
            .replace('\r\n', '\n')
            .replace('\r', '\n')
            .replace('\xa0', ' ')
            .replace('\u200b', '')
            .replace('\ufeff', '')
            .replace('\u2060', '')
        )

    actual_value = comparable(actual)
    expected_value = comparable(expected)
    if exact:
        return actual_value == expected_value
    # The mLabs caption editor drops emoji zero-width joiners while retaining
    # the visible emoji characters. Treat that platform normalization as equal
    # for flexible captions, while exact captions remain strict above.
    actual_value = actual_value.replace('\u200d', '')
    expected_value = expected_value.replace('\u200d', '')
    actual_normalized = re.sub(r'\s+', ' ', actual_value.strip())
    expected_normalized = re.sub(r'\s+', ' ', expected_value.strip())
    # mLabs can append the selected profile's saved signature after the text
    # supplied by Studio. In the non-exact mode, accept that suffix only when
    # the complete requested caption remains at the start of the editor.
    return actual_normalized == expected_normalized or actual_normalized.startswith(expected_normalized)


def set_batch_caption(page, value, exact=False):
    """Replace the post caption in the isolated Studio publisher worker."""
    raw_value = str(value or '')
    expected = raw_value.replace('\r\n', '\n').replace('\r', '\n') if exact else re.sub(r'\s+', ' ', raw_value.strip())
    if not expected:
        return True
    input_value = raw_value if exact else raw_value.strip()

    specific = (
        page.get_by_placeholder(re.compile(r'digite\s+o\s+seu\s+texto|digite\s+a\s+legenda|legenda|caption|texto\s+do\s+post', re.I)),
        page.get_by_label(re.compile(r'legenda|caption|texto\s+do\s+post|descri[cç][aã]o', re.I)),
        page.locator('[contenteditable="true"][data-placeholder*="texto" i]'),
        page.locator('[contenteditable="true"][aria-label*="legenda" i], [contenteditable="true"][aria-label*="caption" i]'),
        page.locator('textarea[placeholder*="texto" i], textarea[placeholder*="legenda" i], textarea[placeholder*="caption" i]'),
    )
    def visible_candidates():
        candidates = []

        def add_visible(locator):
            try:
                for index in range(min(locator.count(), 20)):
                    item = locator.nth(index)
                    if item.is_visible() and item.is_enabled():
                        candidates.append(item)
            except Exception:
                return

        for locator in specific:
            add_visible(locator)

        # Fallback only to a uniquely identifiable visible editor, so a generic
        # textbox elsewhere in the composer is never overwritten by accident.
        try:
            generic = page.locator('textarea, input[type="text"], [contenteditable="true"], [role="textbox"]')
            visible = []
            for index in range(min(generic.count(), 30)):
                item = generic.nth(index)
                if not item.is_visible() or not item.is_enabled():
                    continue
                attrs = item.evaluate("e => [e.getAttribute('placeholder'), e.getAttribute('aria-label'), e.getAttribute('name'), e.getAttribute('data-placeholder'), e.getAttribute('role')].filter(Boolean).join(' ')")
                if re.search(r'legenda|caption|texto\s+do\s+post|digite\s+o\s+seu\s+texto|descri[cç][aã]o', attrs or '', re.I):
                    visible.append((item, True))
                else:
                    visible.append((item, False))
            hinted = [item for item, has_hint in visible if has_hint]
            if hinted:
                candidates.extend(hinted)
            elif len(visible) == 1:
                candidates.append(visible[0][0])
        except Exception:
            pass
        return candidates

    # The media upload can re-render the composer after the video's processing
    # indicator disappears. Give mLabs time to expose its caption editor before
    # treating the batch as failed.
    candidates = []
    for attempt in range(24):
        candidates = visible_candidates()
        if candidates:
            break
        if attempt < 23:
            page.wait_for_timeout(250)

    for field in candidates:
        try:
            field.scroll_into_view_if_needed()
            field.fill(input_value, timeout=10000)
            # mLabs renders the composer asynchronously. A successful fill can
            # reach the DOM before its controlled editor reflects the new value;
            # verify long enough for the profile-specific editor to settle.
            for attempt in range(40):
                try:
                    actual = field.evaluate(
                        '(e) => ("value" in e && e.value != null) ? String(e.value) : String(e.innerText || e.textContent || "")',
                        timeout=1200,
                    )
                except Exception:
                    try:
                        actual = field.input_value(timeout=1200)
                    except Exception:
                        actual = field.inner_text(timeout=1200)
                if caption_matches(actual, expected, exact=exact):
                    return True
                if attempt < 39:
                    page.wait_for_timeout(200)

            # Some controlled editors accept a direct fill but drop it during
            # their next React update. Re-enter once with real keyboard events.
            try:
                field.click(timeout=3000)
                page.keyboard.press('Control+A')
                page.keyboard.insert_text(input_value)
            except Exception:
                continue

            for attempt in range(20):
                try:
                    actual = field.evaluate(
                        '(e) => ("value" in e && e.value != null) ? String(e.value) : String(e.innerText || e.textContent || "")',
                        timeout=1200,
                    )
                except Exception:
                    try:
                        actual = field.input_value(timeout=1200)
                    except Exception:
                        actual = field.inner_text(timeout=1200)
                if caption_matches(actual, expected, exact=exact):
                    return True
                if attempt < 19:
                    page.wait_for_timeout(200)
        except Exception:
            continue

    return False


def apply_signature(page):
    """Use the signature stored by mLabs; never invent a caption."""
    for target in (page.get_by_role('button',name=re.compile('assinatura',re.I)),
                   page.get_by_title(re.compile('assinatura',re.I)),
                   page.locator('[aria-label*="ssinatura" i]')):
        try:
            if target.count()==1 and target.first.is_visible():
                target.first.click()
                page.wait_for_timeout(350)
                options=page.get_by_role('menuitem',name=re.compile('assinatura',re.I))
                if options.count()==1:options.click()
                if caption_text(page):return True
        except Exception:pass
    return False


def _visible_first(locator):
    try:
        for i in range(min(locator.count(), 30)):
            item = locator.nth(i)
            try:
                if item.is_visible():
                    return item
            except Exception:
                pass
    except Exception:
        pass
    return None


def reels_selected_visually(page):
    """Best-effort visual/DOM confirmation that Reels is the selected format."""
    try:
        labels = page.get_by_text(re.compile(r'^\s*(instagram\s+)?reels?\s*$', re.I))
        for i in range(min(labels.count(), 20)):
            label = labels.nth(i)
            try:
                if not label.is_visible():
                    continue
            except Exception:
                continue

            node = label
            for _ in range(8):
                try:
                    # Native checked control inside/around the Reels option.
                    if node.locator('input[type="checkbox"]:checked, input[type="radio"]:checked').count():
                        return True
                    if node.locator(
                        '[aria-checked="true"],[aria-selected="true"],[aria-pressed="true"],'
                        '[data-state="checked"],[data-state="active"],[data-state="on"]'
                    ).count():
                        return True

                    attrs = node.evaluate(
                        """e => ({
                            cls: String(e.className || ''),
                            ac: e.getAttribute('aria-checked'),
                            asel: e.getAttribute('aria-selected'),
                            ap: e.getAttribute('aria-pressed'),
                            ds: e.getAttribute('data-state')
                        })"""
                    )
                    blob = " ".join(str(v or "") for v in attrs.values()).lower()
                    if any(word in blob for word in ("selected", "active", "checked")):
                        return True

                    node = node.locator("xpath=..")
                except Exception:
                    break
    except Exception:
        pass
    return False


def ensure_reels(page, bot, network='instagram', attempts=2):
    """
    Use the exact select_reels implementation copied from the user's working
    MLabInstallerBase_NAOREMOVER_lvb.py.

    Important:
    - no generic "third icon" guess;
    - no success just because a click didn't throw;
    - selection is accepted only when the level-PY positive channel-state
      checks confirm an item marked inside "2. Selecione canais".
    """
    for attempt in range(1, attempts + 1):
        try:
            if bot.select_reels(page, network):
                page.wait_for_timeout(700)
                if bot._channel_choice_selected(page, network):
                    return True
        except Exception:
            pass

        page.wait_for_timeout(900 if attempt < 3 else 1400)

    return False


def _normalize_handle(value):
    return re.sub(r'[^a-z0-9]', '', (value or '').lower())


def destination_visible(page, handle):
    """Check whether the intended @ is visibly selected/displayed."""
    wanted = _normalize_handle(handle)
    if not wanted:
        return False

    prefix = re.escape(handle.lstrip('@')[:4])
    try:
        candidates = page.locator('body *').filter(has_text=re.compile(prefix, re.I))
        for i in range(min(candidates.count(), 250)):
            node = candidates.nth(i)
            try:
                if not node.is_visible():
                    continue
                if node.evaluate('(e) => !!e.closest("[contenteditable],textarea,input")'):
                    continue
                value = node.inner_text(timeout=500).strip()
                if _normalize_handle(value) == wanted:
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def auto_select_destination(page, handle, attempts=5):
    """
    Best-effort automatic profile selection.
    It never asks the user to confirm the channel manually.
    """
    if destination_visible(page, handle):
        return True

    wanted = handle.lstrip('@').strip()
    exact = re.compile(r'^\s*@?' + re.escape(wanted) + r'\s*$', re.I)

    for _ in range(attempts):
        # Open likely profile/account pickers.
        picker_patterns = [
            r'perfil',
            r'conta',
            r'rede\s+social',
            r'selecionar',
            r'escolher',
        ]
        for pattern in picker_patterns:
            for role in ('button', 'combobox'):
                try:
                    loc = page.get_by_role(role, name=re.compile(pattern, re.I))
                    item = _visible_first(loc)
                    if item is not None:
                        try:
                            item.click()
                            page.wait_for_timeout(450)
                        except Exception:
                            pass
                except Exception:
                    pass

        # Click the exact @/handle if it appears in a menu/list/dialog.
        exact_candidates = [
            page.get_by_role('option', name=exact),
            page.get_by_role('menuitem', name=exact),
            page.get_by_role('button', name=exact),
            page.get_by_text(exact),
        ]
        for locator in exact_candidates:
            item = _visible_first(locator)
            if item is None:
                continue
            try:
                item.click()
                page.wait_for_timeout(900)
                if destination_visible(page, handle):
                    return True
            except Exception:
                continue

        if destination_visible(page, handle):
            return True

        page.wait_for_timeout(650)

    return False


def ensure_destination(page, handle, trusted_file=None):
    """
    Fully automatic destination guard:
    1) accept visible exact @;
    2) try to select the exact @ automatically;
    3) if this account was already successfully validated before, trust the
       durable browser profile instead of pausing for a manual confirmation.
    """
    if destination_visible(page, handle):
        return True

    if auto_select_destination(page, handle):
        return True

    if trusted_file is not None and trusted_file.exists():
        return True

    return False


def wait_optional_confirmation_then_success(page, timeout_seconds=75):
    """
    Works for scheduled publishing:
    - some mLabs versions show a confirmation dialog;
    - others jump directly to the success modal.
    """
    deadline = time.monotonic() + timeout_seconds
    yes_re = re.compile(r'^\s*sim\s*$', re.I)
    confirm_re = re.compile(r'tem\s+certeza|confirmar|deseja\s+agendar', re.I)

    while time.monotonic() < deadline:
        check_reel_size_rejection(page)
        check_mlabs_character_limit_rejection(page)
        # If a confirmation modal appears, click Sim once.
        try:
            question = _visible_first(page.get_by_text(confirm_re))
            yes = _visible_first(page.get_by_role('button', name=yes_re))
            if question is not None and yes is not None and yes.is_enabled():
                page.wait_for_timeout(450)
                yes.click()
                page.wait_for_timeout(650)
        except Exception:
            pass

        # Reuse the success recognizer with a tiny slice of the remaining time.
        try:
            body = page.locator('body').inner_text(timeout=1000)
            if re.search(
                r'(agendamento\s+salvo\s+com\s+sucesso|'
                r'^\s*sucesso\s*$|'
                r'(agendamento|publica[çc][ãa]o|post|reel|v[íi]deo).{0,120}sucesso)',
                body,
                re.I | re.M,
            ):
                page.wait_for_timeout(550)
                try:
                    ok = _visible_first(page.get_by_role('button', name=re.compile(r'^\s*ok\s*$', re.I)))
                    if ok is not None and ok.is_enabled():
                        ok.click()
                except Exception:
                    pass
                return True
        except Exception:
            pass

        page.wait_for_timeout(300)

    return False


def dismiss_known_mlabs_black_friday_promo(page):
    """Close only the known Black Friday promo overlay on the mLabs composer.

    mLabs shows a persistent campaign strip at the top and a separate centered
    image/modal. Detect the campaign from the page, then close only a dark,
    centered overlay card; verify the card disappeared so the strip behind it
    does not make the close appear to fail. Never dismiss generic confirmations.
    """
    def is_promo_copy(value):
        text = str(value or '')
        has_campaign = bool(re.search(r'black\s*friday', text, re.I))
        has_brand = bool(re.search(r'mlabs', text, re.I))
        has_offer = bool(re.search(
            r'(?:(?:menor|melhor)\s+pre[cç]o.{0,40}ano|superdesconto|'
            r'ativar\s+(?:desconto|oferta)|b[oô]nus.{0,25}surpresa)',
            text,
            re.I,
        ))
        return has_campaign and has_brand and has_offer

    def visible_content(container):
        try:
            return container.evaluate("""el => {
                const parts = [el.innerText || ''];
                const nodes = el.querySelectorAll('img, [aria-label], [title]');
                for (const node of Array.from(nodes).slice(0, 150)) {
                    const rect = node.getBoundingClientRect();
                    const style = getComputedStyle(node);
                    if (!rect.width || !rect.height || style.display === 'none' || style.visibility === 'hidden') continue;
                    for (const value of [node.getAttribute('alt'), node.getAttribute('aria-label'), node.getAttribute('title'), node.getAttribute('src'), style.backgroundImage]) {
                        if (value) parts.push(value);
                    }
                }
                return parts.join('\\n');
            }""")
        except Exception:
            try:
                return container.inner_text(timeout=1000)
            except Exception:
                return ''

    promo_detected = False
    try:
        url = (page.url or '').lower()
        if not url.startswith('https://publish.mlabs.io/'):
            return False
        frames = list(page.frames)

        # Primary selector for the Black Friday modal confirmed in the live
        # mLabs DOM: .ml-black-friday-2026__card + its explicit Fechar button.
        # This avoids relying on promotional copy rendered inside an image.
        # The campaign class is stable, while mLabs has varied the ARIA
        # attributes across sessions. Prefer the fully-labelled dialog, then
        # relax only those attributes while staying inside this exact campaign.
        modal_selectors = (
            'div.ml-black-friday-2026__card[role="dialog"][aria-modal="true"][aria-label="Black Friday"]',
            'div.ml-black-friday-2026__card[role="dialog"]',
            'div.ml-black-friday-2026__card',
        )
        close_selectors = (
            'button.ml-black-friday-2026__close[aria-label="Fechar"][title="Fechar"]',
            'button.ml-black-friday-2026__close',
        )

        def click_modal_close(modal, close):
            """Try the exact close button normally, forcibly, then by DOM click.

            The standard Playwright click can fail when the promo animation or
            backdrop intercepts input. Keep retries scoped to the button inside
            the identified campaign dialog, and report success only when the
            dialog is actually hidden.
            """
            for force, timeout_ms in ((False, 2500), (True, 2500)):
                try:
                    close.click(force=force, timeout=timeout_ms)
                except Exception:
                    pass
                try:
                    modal.wait_for(state='hidden', timeout=2200)
                except Exception:
                    pass
                try:
                    if not modal.is_visible():
                        return True
                except Exception:
                    return True

            # Last resort: invoke the same verified button's own click handler.
            # This is not a coordinate guess and cannot hit the banner behind it.
            try:
                close.evaluate('(button) => button.click()')
            except Exception:
                pass
            try:
                modal.wait_for(state='hidden', timeout=3000)
            except Exception:
                pass
            try:
                return not modal.is_visible()
            except Exception:
                return True

        for frame in frames:
            try:
                modal = None
                for selector in modal_selectors:
                    candidate = frame.locator(selector)
                    if candidate.count() == 1 and candidate.is_visible():
                        modal = candidate
                        break
                if modal is None:
                    continue
                promo_detected = True
                close = None
                for selector in close_selectors:
                    candidate = modal.locator(selector)
                    if candidate.count() == 1 and candidate.is_visible() and candidate.is_enabled():
                        close = candidate
                        break
                if close is None:
                    return None
                return True if click_modal_close(modal, close) else None
            except Exception:
                if promo_detected:
                    return None

        promo_frames = []
        for frame in frames:
            try:
                if is_promo_copy(visible_content(frame.locator('body'))):
                    promo_frames.append(frame)
            except Exception:
                continue
        # The campaign artwork may be a single image, so its copy can be
        # invisible to DOM text/alt extraction. Still inspect the page for a
        # centered image modal with a dimmed backdrop and its own close control.
        promo_detected = bool(promo_frames)

        # Mark the centered campaign card in the page DOM. The promo graphic is
        # sometimes an image, so its words and close icon are not exposed as
        # accessible text or a button. The persistent strip is excluded by its
        # shallow geometry; the modal must be centered and sit over a dark
        # full-screen backdrop.
        card_script = """allowWithoutBackdrop => {
            const vw = window.innerWidth, vh = window.innerHeight;
            const elements = Array.from(document.body.querySelectorAll('*'));
            const visible = (el, r, s) => r.width > 0 && r.height > 0
                && s.display !== 'none' && s.visibility !== 'hidden'
                && Number(s.opacity || 1) > 0.05;
            const isDark = color => {
                const values = (String(color || '').match(/[\\d.]+/g) || []).map(Number);
                if (values.length < 3) return false;
                const alpha = values.length > 3 ? values[3] : 1;
                return alpha >= 0.18 && Math.max(values[0], values[1], values[2]) < 100;
            };
            const hasBackdrop = elements.some(el => {
                const r = el.getBoundingClientRect(), s = getComputedStyle(el);
                const z = Number.parseInt(s.zIndex, 10);
                return visible(el, r, s) && (s.position === 'fixed' || s.position === 'absolute')
                    && (!Number.isFinite(z) || z >= 1)
                    && r.width >= vw * 0.90 && r.height >= vh * 0.78
                    && isDark(s.backgroundColor);
            });
            if (!hasBackdrop && !allowWithoutBackdrop) return {backdrop:false, rect:null};

            const cards = [];
            for (const el of elements) {
                const r = el.getBoundingClientRect(), s = getComputedStyle(el);
                if (!visible(el, r, s)) continue;
                if (r.width < Math.max(360, vw * 0.34) || r.height < Math.max(220, vh * 0.28)) continue;
                if (r.width > vw * 0.90 || r.height > vh * 0.90) continue;
                if (Math.abs((r.left + r.width / 2) - vw / 2) > vw * 0.14) continue;
                if (Math.abs((r.top + r.height / 2) - vh / 2) > vh * 0.20) continue;
                const ratio = r.width / r.height;
                if (ratio < 1.20 || ratio > 2.55) continue;
                let layered = false;
                for (let n = el, depth = 0; n && n !== document.body && depth < 6; n = n.parentElement, depth++) {
                    const ns = getComputedStyle(n);
                    const nz = Number.parseInt(ns.zIndex, 10);
                    if (ns.position === 'fixed' || ns.position === 'absolute' || (Number.isFinite(nz) && nz > 10)) {
                        layered = true;
                        break;
                    }
                }
                if (!layered) continue;
                const hasImage = el.tagName === 'IMG' || !!el.querySelector('img');
                const backgroundImage = s.backgroundImage && s.backgroundImage !== 'none';
                if (!isDark(s.backgroundColor) && !backgroundImage && !hasImage) continue;
                cards.push({el, area: r.width * r.height, rect: {x:r.x,y:r.y,width:r.width,height:r.height}});
            }
            if (!cards.length) return {backdrop:true, rect:null};
            cards.sort((a,b) => b.area - a.area);
            const chosen = cards[0];
            const cardText = chosen.el.innerText || '';
            const promoText = /black\\s*friday/i.test(cardText) && /mlabs/i.test(cardText)
                && /(menor|melhor|desconto|oferta|b[oô]nus|pre[cç]o)/i.test(cardText);
            const hasVisibleArtwork = Array.from(chosen.el.querySelectorAll('img')).some(img => {
                const ir = img.getBoundingClientRect(), is = getComputedStyle(img);
                return visible(img, ir, is) && ir.width >= chosen.rect.width * 0.22
                    && ir.height >= chosen.rect.height * 0.18;
            });
            const hasBackgroundArtwork = /url\\(/i.test(getComputedStyle(chosen.el).backgroundImage || '');
            const hasForm = !!chosen.el.querySelector('input,textarea,select,[contenteditable="true"]');
            const promoSignature = promoText || (hasBackdrop && !hasForm && (hasVisibleArtwork || hasBackgroundArtwork));
            document.querySelectorAll('[data-wallace-bf-modal-close-target="1"]').forEach(el => el.removeAttribute('data-wallace-bf-modal-close-target'));
            document.querySelectorAll('[data-wallace-bf-modal-close-control="1"]').forEach(el => el.removeAttribute('data-wallace-bf-modal-close-control'));
            chosen.el.setAttribute('data-wallace-bf-modal-close-target', '1');
            const right = chosen.rect.x + chosen.rect.width;
            const top = chosen.rect.y;
            const targetX = right - 28, targetY = top + 28;
            const candidates = new Map();
            for (const el of elements) {
                const r = el.getBoundingClientRect(), s = getComputedStyle(el);
                if (!visible(el, r, s) || r.width < 7 || r.height < 7 || r.width > 90 || r.height > 90) continue;
                if (r.right < right - 100 || r.left > right + 14 || r.bottom < top - 14 || r.top > top + 82) continue;
                const target = el.closest('button,[role="button"],a,[tabindex],[onclick]') || el;
                const tr = target.getBoundingClientRect(), ts = getComputedStyle(target);
                if (!visible(target, tr, ts) || tr.width > 96 || tr.height > 96) continue;
                if (tr.right < right - 100 || tr.left > right + 14 || tr.bottom < top - 14 || tr.top > top + 82) continue;
                const label = [target.innerText, target.getAttribute('aria-label'), target.getAttribute('title'), el.getAttribute('aria-label'), el.getAttribute('title')].filter(Boolean).join(' ').trim();
                const semanticClose = /close|dismiss|fechar|cerrar|encerrar/i.test(label);
                const glyph = /^[\\s×✕✖xX✗✘]+$/.test(label) && label.length <= 3;
                const hasSvg = target.tagName.toLowerCase() === 'svg' || !!target.querySelector('svg') || el.tagName.toLowerCase() === 'svg';
                const clickable = ['BUTTON','A'].includes(target.tagName) || target.getAttribute('role') === 'button'
                    || target.hasAttribute('onclick') || typeof target.onclick === 'function'
                    || ts.cursor === 'pointer' || target.hasAttribute('tabindex');
                if (!semanticClose && !glyph && !(hasSvg && clickable) && !(clickable && Math.hypot((tr.left+tr.width/2)-targetX,(tr.top+tr.height/2)-targetY) <= 42)) continue;
                const distance = Math.hypot((tr.left+tr.width/2)-targetX,(tr.top+tr.height/2)-targetY);
                const score = (semanticClose ? 1000 : 0) + (glyph ? 500 : 0) + (hasSvg ? 80 : 0) + (clickable ? 40 : 0) - distance;
                const prior = candidates.get(target);
                if (!prior || score > prior.score) candidates.set(target,{target,score,rect:{x:tr.x,y:tr.y,width:tr.width,height:tr.height}});
            }
            const closeControl = Array.from(candidates.values()).sort((a,b) => b.score-a.score)[0];
            if (closeControl) closeControl.target.setAttribute('data-wallace-bf-modal-close-control','1');
            return {backdrop:hasBackdrop, rect:chosen.rect, closeFound:!!closeControl, promoSignature};
        }"""
        card_frame = None
        card = None
        backdrop_detected = False
        for frame in frames:
            try:
                found = frame.evaluate(card_script, frame in promo_frames)
            except Exception:
                continue
            backdrop_detected = backdrop_detected or bool(found and found.get('backdrop'))
            if found and found.get('rect'):
                card_frame, card = frame, found
                break
        if not card or not card.get('rect'):
            # A campaign strip can remain after the centered dialog is gone.
            # With no dimmed backdrop, treat it as normal publisher chrome.
            return None if backdrop_detected else False
        if not card.get('promoSignature'):
            return None if backdrop_detected else False
        promo_detected = True
        if not card.get('closeFound'):
            return None

        marker = card_frame.locator('[data-wallace-bf-modal-close-target="1"]').first
        close_control = card_frame.locator('[data-wallace-bf-modal-close-control="1"]').first
        close_control.click(force=True, timeout=4000)
        try:
            marker.wait_for(state='hidden', timeout=3000)
            return True
        except Exception:
            # Some mLabs builds ignore the first synthetic click while the
            # promotion animation is settling. Retry only at the same point
            # inside the positively identified modal, never on the banner.
            if not marker.is_visible():
                return True
            close_control.click(force=True, timeout=2500)
            try:
                marker.wait_for(state='hidden', timeout=3500)
            except Exception:
                pass
            return not marker.is_visible()
    except Exception:
        # A changed or ambiguous promo layout must pause for review rather than
        # clicking an unrelated control on the publisher.
        return None if promo_detected else False


def publisher_ready(page, status=None):
    """True only when the actual mLabs publisher UI is rendered."""
    try:
        url = (page.url or '').lower()
        if 'accounts.mlabs.io' in url or '/login' in url or '/signin' in url or '/sign-in' in url:
            return False
        if 'publish.mlabs.io/schedule/new' not in url:
            return False

        # Dismiss only the known marketing overlay before treating controls
        # behind it as usable. This is checked throughout the wait/retry loops.
        promo_state = dismiss_known_mlabs_black_friday_promo(page)
        if promo_state is None:
            try:
                already_reported = bool(getattr(page, '_wallace_mlabs_promo_waiting', False))
            except Exception:
                already_reported = False
            if status and not already_reported:
                try:
                    status('Aviso da Black Friday detectado, mas o X não foi confirmado; aguardando fechamento seguro.')
                except Exception:
                    pass
                try:
                    page._wallace_mlabs_promo_waiting = True
                except Exception:
                    pass
            return False
        if promo_state:
            try:
                page._wallace_mlabs_promo_waiting = False
            except Exception:
                pass
            if status:
                try:
                    status('Aviso promocional da mLabs fechado · retomando a automação')
                except Exception:
                    pass

        # A publisher control can remain visible underneath a blocking overlay.
        # Never treat the form as ready while any modal dialog is still open.
        for frame in page.frames:
            try:
                dialogs = frame.locator('[role="dialog"][aria-modal="true"], dialog[open]')
                for index in range(min(dialogs.count(), 8)):
                    if dialogs.nth(index).is_visible():
                        if status:
                            status('Janela da mLabs aberta · aguardando liberar o formulário')
                        return False
            except Exception:
                continue

        # Do not rely on URL alone. Wait for real publisher controls.
        probes = [
            page.get_by_text(re.compile(r'^\s*(instagram\s+)?reels?\s*$', re.I)),
            page.get_by_role('button', name=re.compile(r'publicar\s+agora|agendar', re.I)),
            page.locator('input[type="file"]'),
            page.locator('textarea'),
        ]
        for probe in probes:
            try:
                if _visible_first(probe) is not None:
                    return True
            except Exception:
                pass
    except Exception:
        pass
    return False


def reopen_publisher_form(bot, page, status, check, timeout_seconds=35, check_access=None):
    """Open a fresh composer and verify it before the next Reel is touched."""
    target = 'https://publish.mlabs.io/schedule/new'
    opened = False
    try:
        opened = bool(bot.open_schedule_page(page, reuse=False))
    except Exception as error:
        if is_playwright_closed_error(error):
            raise

    if opened:
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            check()
            if check_access:
                check_access()
            if is_mlabs_plans_url(page.url):
                raise RuntimeError(
                    'A mLabs redirecionou para a página de assinatura; '
                    'verifique a validade do perfil antes de retomar.'
                )
            if publisher_ready(page, status=status):
                page.wait_for_timeout(700)
                if publisher_ready(page, status=status):
                    return True
            page.wait_for_timeout(350)

    # A URL alone does not prove the composer returned. Retry navigation once,
    # then pause the batch if mLabs still has not rendered its publisher UI.
    status('A tela de publicação não confirmou · tentando recuperar o formulário')
    try:
        page.goto(target, wait_until='domcontentloaded', timeout=25000)
    except Exception as error:
        if is_playwright_closed_error(error):
            raise

    deadline = time.monotonic() + max(1, timeout_seconds)
    while time.monotonic() < deadline:
        check()
        if check_access:
            check_access()
        url = (page.url or '').lower()
        if is_mlabs_plans_url(url):
            raise RuntimeError(
                'A mLabs redirecionou para a página de assinatura; '
                'verifique a validade do perfil antes de retomar.'
            )
        if (
            'accounts.mlabs.io' in url
            or '/login' in url
            or '/signin' in url
            or '/sign-in' in url
        ):
            raise RuntimeError('Acesso mLabs expirado ao reabrir o formulário; nenhum novo Reel foi enviado.')
        if publisher_ready(page, status=status):
            page.wait_for_timeout(700)
            if publisher_ready(page, status=status):
                return True
        page.wait_for_timeout(500)

    raise RuntimeError(
        'A tela de publicação não voltou após o Reel anterior; '
        'o lote foi pausado e os pendentes foram preservados.'
    )


def wait_for_login_then_open_schedule(page, status, check, check_access=None):
    """
    Keep the Chrome window open as long as needed.

    If mLabs asks for login/CAPTCHA, the worker simply waits.
    As soon as login finishes, it opens /schedule/new and only returns after
    the actual publisher UI is rendered.
    """
    target = 'https://publish.mlabs.io/schedule/new'
    last_navigation = 0.0
    subscription_wait_reported = False

    try:
        page.goto(target, wait_until='domcontentloaded', timeout=30000)
    except Exception:
        pass

    while True:
        check()
        if check_access:
            check_access()
        url = (page.url or '').lower()

        if publisher_ready(page, status=status):
            status('Login concluído · preparando os Reels')
            page.wait_for_timeout(1000)
            return True

        # An expired mLabs account redirects to the separate plans site. Let
        # that page finish rendering so check_access can inspect its profile
        # status instead of navigating back to /schedule/new in a loop.
        if is_mlabs_plans_url(url):
            if not subscription_wait_reported:
                status('mLabs abriu a assinatura · verificando a validade do perfil')
                subscription_wait_reported = True
            page.wait_for_timeout(650)
            continue
        subscription_wait_reported = False

        if (
            'accounts.mlabs.io' in url
            or '/login' in url
            or '/signin' in url
            or '/sign-in' in url
        ):
            status('Aguardando você fazer login na mLabs · navegador continuará aberto')
            page.wait_for_timeout(650)
            continue

        # schedule/new may briefly appear before auth redirect or before its
        # controls finish rendering. Never fail/close during this transition.
        if 'publish.mlabs.io/schedule/new' in url:
            status('Aguardando a tela de publicação carregar')
            page.wait_for_timeout(650)
            continue

        # Login may finish on dashboard/settings. Redirect to publisher, but
        # rate-limit navigation so we don't fight the website.
        if 'mlabs.io' in url:
            now = time.monotonic()
            if now - last_navigation >= 2.5:
                status('Login detectado · abrindo Publicar')
                try:
                    page.goto(target, wait_until='domcontentloaded', timeout=30000)
                except Exception:
                    pass
                last_navigation = now
            page.wait_for_timeout(650)
            continue

        status('Aguardando login da mLabs · navegador continuará aberto')
        page.wait_for_timeout(650)


def wait_for_reels_auto(page, bot, status, check, network='instagram', timeout_seconds=150, check_access=None):
    """
    Reels is automatic. If the mLabs UI is still loading, keep the browser open
    and retry briefly. A broken or changed channel selector must not leave a
    publishing batch in an infinite loop.
    """
    deadline=time.monotonic()+timeout_seconds
    while time.monotonic()<deadline:
        check()
        if check_access:
            check_access()

        if not publisher_ready(page, status=status):
            wait_for_login_then_open_schedule(page, status, check, check_access=check_access)

        target='Facebook Reels' if network=='facebook_page' else 'Instagram Reels'
        status('Confirmando canal '+target)
        if ensure_reels(page, bot, network, attempts=2):
            page.wait_for_timeout(850)
            return True

        status('Aguardando e tentando selecionar Reels pela rotina validada do bot')
        page.wait_for_timeout(min(800,max(100,int((deadline-time.monotonic())*1000))))

    raise RuntimeError(
        'Não foi possível confirmar o canal de destino na mLabs: '+target+'. '
        'O Studio interrompeu o lote sem enviar vídeos para uma rede diferente.'
    )


def wait_publish_confirmation_and_click_yes(page, timeout_seconds=40):
    deadline = time.monotonic() + timeout_seconds
    question_re = re.compile(
        r'tem\s+certeza\s+que\s+deseja\s+publicar\s+o\s+post\s+agora',
        re.I,
    )
    yes_re = re.compile(r'^\s*sim\s*$', re.I)

    while time.monotonic() < deadline:
        check_reel_size_rejection(page)
        check_mlabs_character_limit_rejection(page)
        try:
            question = _visible_first(page.get_by_text(question_re))
            yes = _visible_first(page.get_by_role('button', name=yes_re))
            if question is not None and yes is not None and yes.is_enabled():
                page.wait_for_timeout(500)
                yes.click()
                return True
        except Exception:
            pass
        page.wait_for_timeout(250)

    return False


def wait_publish_success_and_click_ok(page, timeout_seconds=75):
    deadline = time.monotonic() + timeout_seconds
    patterns = [
        re.compile(r'^\s*sucesso\s*$', re.I),
        re.compile(r'agendamento\s+salvo\s+com\s+sucesso', re.I),
        re.compile(r'publica[çc][ãa]o.{0,100}sucesso', re.I),
        re.compile(r'post.{0,100}sucesso', re.I),
        re.compile(r'reel.{0,100}sucesso', re.I),
        re.compile(r'v[íi]deo.{0,100}sucesso', re.I),
    ]
    ok_re = re.compile(r'^\s*ok\s*$', re.I)

    while time.monotonic() < deadline:
        check_reel_size_rejection(page)
        check_mlabs_character_limit_rejection(page)
        success = False
        for pattern in patterns:
            try:
                if _visible_first(page.get_by_text(pattern)) is not None:
                    success = True
                    break
            except Exception:
                pass

        if success:
            page.wait_for_timeout(600)
            try:
                ok = _visible_first(page.get_by_role('button', name=ok_re))
                if ok is not None and ok.is_enabled():
                    ok.click()
            except Exception:
                pass
            return True

        page.wait_for_timeout(300)

    return False


def run(root, bid, script, startup_attempt=0):
    root=Path(root)
    db=sqlite3.connect(root/'queue.sqlite3',timeout=15)
    db.row_factory=sqlite3.Row
    db.execute("CREATE TABLE IF NOT EXISTS access_state(account TEXT PRIMARY KEY,status TEXT NOT NULL DEFAULT 'unknown',updated_at TEXT,message TEXT,expires_on TEXT,last_ok_at TEXT)")
    db.commit()
    def sql(query,args=()):
        result=db.execute(query,args);db.commit();return result
    def status(value):sql('UPDATE batches SET status=? WHERE id=?',(value,bid))
    page=None
    def set_access(account,value,message='',expires_on='',success=False):
        now=datetime.now().isoformat(timespec='seconds')
        prior=db.execute('SELECT last_ok_at,expires_on FROM access_state WHERE account=?',(account,)).fetchone()
        last_ok=now if success else (prior['last_ok_at'] if prior else '')
        expiry=expires_on if value in ('reconnect','connected','active') else (expires_on or (prior['expires_on'] if prior else ''))
        sql(
            '''INSERT INTO access_state(account,status,updated_at,message,expires_on,last_ok_at)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(account) DO UPDATE SET
                 status=excluded.status,updated_at=excluded.updated_at,message=excluded.message,
                 expires_on=excluded.expires_on,last_ok_at=excluded.last_ok_at''',
            (account,value,now,message,expiry,last_ok),
        )
    def expired_access(page):
        try:
            body=page.locator('body').inner_text(timeout=1200)
        except Exception:
            return None
        return classify_mlabs_expired_access(body)

    def pause_for_expired_access(issue):
        issue_kind,expiry=issue
        if issue_kind=='social_networks':
            message='Acesso mLabs expirado · redes sociais desconectadas; reconecte na mLabs antes de retomar.'
            access_message='Redes sociais conectadas expiradas na mLabs · reconecte a conta antes de retomar a produção.'
        else:
            message='Acesso mLabs expirado · reconexão necessária.'
            access_message='Acesso mLabs expirado · reconexão necessária.'
        set_access(batch['account'],'expired',access_message,expiry)
        raise RuntimeError(message)

    def check_mlabs_access(page):
        issue=expired_access(page)
        if issue is not None:
            pause_for_expired_access(issue)

    def check_current_mlabs_access():
        if page is None:
            return None
        check_mlabs_access(page)
    def command():
        row=db.execute('SELECT command FROM controls WHERE batch=?',(bid,)).fetchone()
        return row[0] if row else ''
    pause_reported=False
    def check():
        nonlocal pause_reported
        if command()=='stop':raise InterruptedError()
        if command()=='pause':
            if not pause_reported:
                status('Pausado pelo Wallace Studio · aguardando retomada')
                pause_reported=True
            while command()=='pause':
                time.sleep(.35)
            if command()=='stop':raise InterruptedError()
            if pause_reported:
                pause_reported=False
                status('Retomado · continuando no ponto seguro')
    current=None
    submitted=False
    auto_replace=False
    retry_startup=False
    retry_delay=0
    stage='abrir a sessão da mLabs'
    try:
        batch=db.execute('SELECT * FROM batches WHERE id=?',(bid,)).fetchone()
        if not batch:raise ValueError()
        # The old publisher also supports a machine-wide environment flag.
        # Wallace Studio owns this mode per batch so normal posts can never
        # inherit an unrelated test-Reels toggle from another launcher.
        os.environ['MLABS_TEST_REELS']='0'
        spec=importlib.util.spec_from_file_location('studio_legacy_mlabs',script)
        module=importlib.util.module_from_spec(spec)
        sys.modules[spec.name]=module
        spec.loader.exec_module(module)
        # Legacy globals stay under this worker's directory, never in the live GUI folder.
        class Reporter:
            def log(self,*args):pass
            def progress(self,*args):pass
        class Bot(module.MlabsBot):
            def auto_renew_mlabs(self,*args,**kwargs):raise RuntimeError('Acesso precisa ser atualizado.')

            def enable_test_reels_mode(self, page, force=False):
                """Select and verify Manual/Automatic in advanced settings > Teste."""
                self._test_reels_failure_reason=''
                test_label=re.compile(r'(?:^|\s)teste\s*$',re.I)

                def visible_items(locator):
                    found=[]
                    try:
                        for index in range(min(locator.count(),20)):
                            item=locator.nth(index)
                            if item.is_visible():found.append(item)
                    except Exception:pass
                    return found

                def test_select():
                    try:selects=page.locator('select')
                    except Exception:selects=None
                    if selects is not None:
                        for index in range(min(selects.count(),20)):
                            item=selects.nth(index)
                            try:
                                if not item.is_visible():continue
                                labels=item.evaluate('(e) => Array.from(e.options).map(o => (o.textContent || o.value || "").trim())')
                                values=[str(label).strip().casefold() for label in labels]
                                if (any(value.startswith('manual') for value in values)
                                    and any(value.startswith('autom') for value in values)
                                    and any('nenhum' in value or value=='none' for value in values)):
                                    return item
                            except Exception:continue
                    # Some mLabs screens render the same control as a custom
                    # combobox instead of a native <select>.
                    try:combos=page.get_by_role('combobox')
                    except Exception:return None
                    for index in range(min(combos.count(),20)):
                        item=combos.nth(index)
                        try:
                            if not item.is_visible():continue
                            context=item.evaluate('(e) => [e.getAttribute("aria-label"),e.getAttribute("name"),e.parentElement?.innerText,e.parentElement?.parentElement?.innerText].filter(Boolean).join(" ")')
                            text=(context or '').casefold()
                            if 'teste' in text and 'manual' in text and 'autom' in text:return item
                        except Exception:continue
                    return None

                def click_test_section():
                    for build in (
                        lambda:page.get_by_role('button',name=test_label),
                        lambda:page.get_by_role('link',name=test_label),
                        lambda:page.get_by_role('tab',name=test_label),
                        lambda:page.get_by_text(test_label),
                    ):
                        try:
                            matches=visible_items(build())
                            if not matches:continue
                            matches[0].click(timeout=3500)
                            page.wait_for_timeout(700)
                            return True
                        except Exception:continue
                    return False

                def option_matches(select,wanted):
                    try:value=select.locator('option:checked').first.inner_text(timeout=1200)
                    except Exception:
                        value=''
                        for read in (
                            lambda:select.input_value(timeout=1200),
                            lambda:select.get_attribute('aria-valuetext'),
                            lambda:select.inner_text(timeout=1200),
                        ):
                            try:
                                value=read()
                                if value:break
                            except Exception:continue
                    value=(value or '').strip().casefold()
                    return value.startswith('manual') if wanted=='Manual' else value.startswith('autom')

                wanted='Automatico' if (self.test_reels_option or '').strip().casefold().startswith('auto') else 'Manual'
                select=test_select()
                if select is None:
                    click_test_section()
                    page.wait_for_timeout(350)
                    select=test_select()
                if select is None:
                    self._click_any(page,[
                        lambda:page.get_by_role('link',name=re.compile(r'configura\S*\s+avan\S*',re.I)),
                        lambda:page.get_by_role('button',name=re.compile(r'configura\S*\s+avan\S*',re.I)),
                        lambda:page.get_by_text(re.compile(r'configura\S*\s+avan\S*',re.I)),
                    ],timeout=5000)
                    page.wait_for_timeout(800)
                    click_test_section()
                    page.wait_for_timeout(350)
                    select=test_select()
                    if select is None:
                        self._test_reels_failure_reason='Não localizei a opção Manual/Automático em Configurações avançadas > Teste.'
                        self.emit('✖ '+self._test_reels_failure_reason)
                        return False

                selected=option_matches(select,wanted)
                if not selected:
                    labels=(['Automático','Automatico'] if wanted=='Automatico' else ['Manual'])
                    changed=False
                    is_native=False
                    try:is_native=select.evaluate('(e) => e.tagName.toLowerCase() === "select"')
                    except Exception:pass
                    if is_native:
                        # mLabs labels contain surrounding spaces; use the observed
                        # option value rather than an exact unpadded label.
                        options=select.evaluate('(e) => Array.from(e.options).map(o => ({label:o.textContent.trim(),value:o.value}))')
                        values=[o['value'] for o in options if o['label'].casefold().startswith('autom' if wanted=='Automatico' else 'manual')]
                        for value in values:
                            try:
                                select.select_option(value=value,timeout=2500)
                                changed=True
                                break
                            except Exception:continue
                    if not changed:
                        if is_native:
                            for value in (['automatic','auto'] if wanted=='Automatico' else ['manual']):
                                try:
                                    select.select_option(value=value,timeout=2500)
                                    changed=True
                                    break
                                except Exception:continue
                        else:
                            try:
                                select.click(timeout=2500)
                                page.wait_for_timeout(200)
                                options=page.get_by_role('option',name=re.compile(r'^\s*'+('autom' if wanted=='Automatico' else 'manual'),re.I))
                                visible=visible_items(options)
                                if len(visible)==1:
                                    visible[0].click(timeout=2500)
                                    changed=True
                            except Exception:pass
                    if not changed:
                        self._test_reels_failure_reason='Não consegui selecionar a opção Manual/Automático de Reels de teste.'
                        self.emit('✖ '+self._test_reels_failure_reason)
                        return False
                page.wait_for_timeout(400)
                if not option_matches(select,wanted):
                    self._test_reels_failure_reason='A mLabs não confirmou a opção Manual/Automático de Reels de teste.'
                    self.emit('✖ '+self._test_reels_failure_reason)
                    return False

                saved=self._click_any(page,[
                    lambda:page.get_by_role('link',name=re.compile(r'salvar\s+e\s+voltar',re.I)),
                    lambda:page.get_by_role('button',name=re.compile(r'salvar\s+e\s+voltar',re.I)),
                    lambda:page.get_by_text(re.compile(r'salvar\s+e\s+voltar',re.I)),
                ],timeout=4500)
                if not saved:
                    self._test_reels_failure_reason='Não encontrei “Salvar e voltar” após confirmar Reels de teste.'
                    self.emit('✖ '+self._test_reels_failure_reason)
                    return False
                page.wait_for_timeout(900)
                if self.dismiss_premature_confirm_modal(page):page.wait_for_timeout(400)
                self._test_mode_applied=True
                self.emit(f'✔ Reels de teste confirmado na tela da mLabs · {wanted}.')
                return True

            def _dismiss_alert_modal(self, page):
                    """Fecha alertas do tipo 'Favor selecionar ao menos um canal!' (botao OK)."""
                    try:
                        for sel in ['.swal2-confirm', 'button:text-is("OK")', 'button:has-text("OK")']:
                            loc = page.locator(sel).first
                            if loc.count() and loc.is_visible():
                                try:
                                    loc.click(timeout=2500)
                                except Exception:
                                    loc.click(timeout=2500, force=True)
                                page.wait_for_timeout(500)
                                return True
                    except Exception:
                        pass
                    return False

            def _channel_section(self, page):
                    """Find the complete mLabs channel step, not just its heading."""
                    heading_re=re.compile(r'^\s*(?:2\s*[.]\s*)?selecione canais\s*$',re.I)
                    try:
                        headings=page.get_by_text(heading_re)
                        for heading_index in range(min(headings.count(),4)):
                            heading=headings.nth(heading_index)
                            if not heading.is_visible():continue
                            # The current publisher renders the heading and the
                            # three channel icons in sibling containers. Walk up
                            # to the smallest parent that actually contains the
                            # icon controls; the old XPath stopped at the text
                            # wrapper and left the controls outside the scope.
                            for level in range(1,7):
                                candidate=heading.locator(f'xpath=ancestor::div[{level}]')
                                if not candidate.count():continue
                                named=candidate.locator(
                                    '[aria-label*="reel" i],[title*="reel" i],'
                                    '[data-testid*="reel" i],[class*="reel" i],'
                                )
                                if named.count():return candidate
                                controls=candidate.locator('button,[role="button"],a')
                                visible_controls=0
                                for control_index in range(min(controls.count(),8)):
                                    try:
                                        if controls.nth(control_index).is_visible():visible_controls+=1
                                    except Exception:pass
                                if visible_controls>=3:return candidate
                    except Exception:
                        pass
                    for xp in (
                        'xpath=//*[contains(translate(normalize-space(.),"SELECIONE CANAIS","selecione canais"),"selecione canais")][not(.//*[contains(translate(normalize-space(.),"SELECIONE CANAIS","selecione canais"),"selecione canais")])]/ancestor::div[1]',
                        'xpath=//*[contains(text(),"Selecione canais")]/parent::*',
                    ):
                        try:
                            loc = page.locator(xp).first
                            if loc.count():
                                return loc
                        except Exception:
                            continue
                    return None

            def _selected_channel_count(self, page):
                    """Conta canais REALMENTE marcados dentro de "2. Selecione canais".
                    Antes a ausencia do texto "Nenhum canal selecionado" era tratada como
                    prova de selecao. Mas esse resumo so e renderizado depois que a MLabs
                    carrega a etapa 5: numa tela recem-aberta o texto ainda nao existe, o
                    metodo respondia "ja estava selecionado" e o canal Reels NUNCA era
                    clicado -- caindo depois em "Favor selecionar ao menos um canal!".
                    Agora exigimos prova positiva: algum item marcado na etapa 2.
                    """
                    section = self._channel_section(page)
                    if section is None:
                        return 0
                    selectors = (
                        '[aria-pressed="true"]',
                        '[aria-checked="true"]',
                        'input[type="checkbox"]:checked',
                        'input[type="radio"]:checked',
                        '[class*="selected" i]',
                        '[class*="checked" i]',
                        '[class*="is-active" i]',
                    )
                    total = 0
                    for sel in selectors:
                        try:
                            loc = section.locator(sel)
                            count = loc.count()
                        except Exception:
                            continue
                        for idx in range(min(count, 12)):
                            try:
                                if loc.nth(idx).is_visible():
                                    total += 1
                            except Exception:
                                continue
                    return total

            def _channel_is_selected(self, page):
                    """True somente com prova positiva de canal marcado."""
                    try:
                        empty = page.get_by_text(re.compile(r"nenhum canal selecionado", re.I)).first
                        if empty.count() and empty.is_visible():
                            return False
                    except Exception:
                        pass
                    return self._selected_channel_count(page) > 0

            def _channel_control(self, page, network):
                    section=self._channel_section(page)
                    if network=='facebook_page':
                        pattern=re.compile(r'facebook\s*reels|reels\s*facebook',re.I)
                        selector='[title*="Facebook Reels" i],[aria-label*="Facebook Reels" i],[data-tooltip*="Facebook Reels" i],[data-original-title*="Facebook Reels" i],[data-testid*="facebook-reels" i],[class*="facebook-reels" i],img[alt*="Facebook Reels" i]'
                    else:
                        pattern=re.compile(r'(instagram\s*)?reels',re.I)
                        selector='[title*="Instagram Reels" i],[aria-label*="Instagram Reels" i],[data-tooltip*="Instagram Reels" i],[data-original-title*="Instagram Reels" i],[data-testid*="instagram-reels" i],[class*="instagram-reels" i],img[alt*="Instagram Reels" i],[title="Reels" i],[aria-label="Reels" i],[data-tooltip="Reels" i],[class*="reels" i],[class*="reel" i],img[alt="Reels" i]'
                    candidates=[]
                    scopes=[scope for scope in (section,page) if scope is not None]
                    for scope in scopes:
                        for build in (
                            lambda scope=scope:scope.get_by_role('button',name=pattern),
                            lambda scope=scope:scope.get_by_role('link',name=pattern),
                            lambda scope=scope:scope.get_by_label(pattern),
                            lambda scope=scope:scope.locator(selector),
                            lambda scope=scope:scope.get_by_text(pattern),
                        ):
                            try:
                                loc=build()
                                for index in range(min(loc.count(),8)):
                                    item=loc.nth(index)
                                    if item.is_visible() and all(item!=existing for existing in candidates):candidates.append(item)
                            except Exception:
                                continue
                    return candidates[0] if candidates else None

            def _channel_choice_selected(self, page, network):
                    item=self._channel_control(page,network)
                    if item is None:return False
                    for candidate in (item,item.locator('xpath=..'),item.locator('xpath=../..'),item.locator('xpath=../../..')):
                        try:
                            if not candidate.count():continue
                            for name in ('aria-pressed','aria-checked','aria-selected','data-state'):
                                value=(candidate.get_attribute(name) or '').strip().lower()
                                if value in ('true','checked','selected','active'):return True
                            classes=(candidate.get_attribute('class') or '').lower()
                            if re.search(r'(^|[\\s_-])(selected|checked|active|is-active|is-selected|bg-blue|text-blue)([\\s_-]|$)',classes):return True
                        except Exception:
                            continue
                    return False

            def select_reels(self, page, network='instagram'):
                    if network not in ('instagram','facebook_page'):return False
                    target='Facebook Reels' if network=='facebook_page' else 'Instagram Reels'
                    try:
                        page.keyboard.press('Escape')
                        page.wait_for_timeout(150)
                    except Exception:pass
                    self._dismiss_alert_modal(page)
                    if self._channel_choice_selected(page,network):
                        self.emit('Canal confirmado: '+target+'.')
                        return True
                    item=self._channel_control(page,network)
                    if item is None:
                        self.emit('Canal '+target+' não encontrado na etapa de canais.')
                        return False
                    try:
                        item.scroll_into_view_if_needed(timeout=1500)
                        item.click(timeout=6000)
                    except Exception:
                        try:item.click(timeout=6000,force=True)
                        except Exception:return False
                    page.wait_for_timeout(1000)
                    self._dismiss_alert_modal(page)
                    confirmed=self._channel_choice_selected(page,network)
                    if confirmed:self.emit('Canal confirmado: '+target+'.')
                    else:self.emit('O canal '+target+' não pôde ser confirmado visualmente; o lote não será enviado.')
                    return confirmed
        is_now=batch['publish_mode']=='now'
        network=batch_network(batch)
        if network not in ('instagram','facebook_page'):
            raise RuntimeError('Rede de destino inválida no lote.')
        max_reel_bytes=MAX_FACEBOOK_REEL_BYTES if network=='facebook_page' else MAX_REEL_BYTES
        max_reel_mb=max_reel_bytes//1_000_000
        bot=Bot(dict(
            name=batch['handle'],
            test_publish_now=is_now,
            test_reels_mode=bool(batch['test_reels']),
            test_reels_option=batch['test_reels_option'] or 'Manual',
        ),str(root),bid,Reporter())
        publish_at=json.loads(batch['publish_at'] or 'null')
        advanced=json.loads(batch['advanced_json'] or '{}') if 'advanced_json' in batch.keys() else {}
        if not isinstance(advanced,dict):
            raise RuntimeError('Opções avançadas inválidas no lote.')
        if network!='instagram' and any(advanced.values()):
            raise RuntimeError('Opções avançadas exclusivas de Instagram.')
        rows=db.execute("SELECT * FROM items WHERE batch=? ORDER BY rowid",(bid,)).fetchall()
        if not rows:
            raise RuntimeError('Lote sem vídeos.')
        if not isinstance(publish_at,list) or len(publish_at)!=len(rows):
            raise RuntimeError('Lote com grade de horários incompleta.')
        user_data=root/('chrome_'+batch['account'])
        validated_file=root/('validated_'+batch['account']+'.txt')
        with module.sync_playwright() as pw:
            try:
                # Use the installed Chrome executable explicitly.  On Windows,
                # resolving it through Playwright's `channel='chrome'` while
                # the worker is detached can leave the persistent launch
                # waiting forever without creating a visible browser window.
                chrome_candidates=(
                    Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe'),
                    Path(r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe'),
                )
                chrome_path=next((candidate for candidate in chrome_candidates if candidate.is_file()),None)
                # Existing mLabs profiles can take over 30 seconds to initialize,
                # especially when Chrome is recovering a large profile/cache.
                launch_options=dict(headless=False,accept_downloads=True,timeout=90_000)
                if chrome_path is not None:
                    launch_options['executable_path']=str(chrome_path)
                else:
                    launch_options['channel']='chrome'
                context=pw.chromium.launch_persistent_context(str(user_data),**launch_options)
            except Exception as launch_error:
                # Playwright errors can include the local profile path. Keep only
                # a classified hint in the batch status; never persist raw details.
                raise RuntimeError(browser_session_start_hint(launch_error)) from None
            page=context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(15000)
            stage='carregar a publicação da mLabs'
            wait_for_login_then_open_schedule(page,status,check,check_access=check_current_mlabs_access)
            handle=batch['handle'].lstrip('@').strip().lower()

            # Each mLabs account already has its own durable Chrome profile:
            # chrome_<account>. Do not close the browser just because the current
            # mLabs DOM does not expose the @ in a stable way.
            status('Conta mLabs carregada · preparando Reels')
            stage='confirmar o canal de destino'
            wait_for_reels_auto(page,bot,status,check,network=network,check_access=check_current_mlabs_access)
            if not validated_file.exists() and db.execute("SELECT 1 FROM items WHERE batch=? AND (status LIKE 'Agendado na mLabs%' OR status LIKE 'Enviado para publicação na mLabs%')",(bid,)).fetchone():
                validated_file.write_text('ok',encoding='utf-8')
            for index,row in enumerate(rows):
                if row['status']!='Na fila':continue
                check();current=row['id'];submitted=False
                try:
                    stage='validar o arquivo do Reel'
                    video=Path(row['path'])
                    try:
                        video_stat=video.stat()
                    except FileNotFoundError:
                        raise RuntimeError('Arquivo local não encontrado; confira se ele foi movido ou removido.') from None
                    except PermissionError:
                        raise RuntimeError('Arquivo em uso ou sem permissão de leitura; feche outros aplicativos e tente novamente.') from None
                    except OSError as error:
                        raise RuntimeError(f'Falha de leitura do arquivo ({type(error).__name__}); tente novamente.') from None
                    if video_stat.st_size > max_reel_bytes:
                        raise ReelSizeRejected(f'Vídeo acima de {max_reel_mb} MB: descartado antes do upload na mLabs.')
                    h=hashlib.sha256()
                    file_error=None
                    for attempt in range(3):
                        try:
                            h=hashlib.sha256()
                            with video.open('rb') as f:
                                for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
                            file_error=None
                            break
                        except OSError as error:
                            file_error=error
                            if attempt<2:time.sleep(.35*(attempt+1))
                    if file_error:
                        if isinstance(file_error,FileNotFoundError):
                            raise RuntimeError('Arquivo local não encontrado; confira se ele foi movido ou removido.') from None
                        if isinstance(file_error,PermissionError):
                            raise RuntimeError('Arquivo em uso ou sem permissão de leitura; feche outros aplicativos e tente novamente.') from None
                        raise RuntimeError(f'Falha de leitura do arquivo ({type(file_error).__name__}); tente novamente.') from None
                    if h.hexdigest()!=row['fingerprint']:raise RuntimeError('Arquivo alterado após entrar na fila.')
                    stage='registrar o início do envio'
                    try:
                        status('Agendando lote')
                        sql("UPDATE items SET status='Enviando' WHERE id=?",(current,))
                    except sqlite3.OperationalError as error:
                        if 'locked' in str(error).lower() or 'busy' in str(error).lower():
                            raise RuntimeError('Banco local ocupado por outra conta; tente novamente.') from None
                        raise RuntimeError(f'Falha ao atualizar a fila local ({type(error).__name__}); tente novamente.') from None
                    if index or page.url!='https://publish.mlabs.io/schedule/new':
                        stage='abrir o formulário de publicação'
                        reopen_publisher_form(bot,page,status,check,check_access=check_current_mlabs_access)

                    # If the session expired or mLabs redirected, keep this Chrome
                    # open and wait for login instead of failing the whole batch.
                    if not publisher_ready(page, status=status):
                        stage='reconectar à mLabs'
                        wait_for_login_then_open_schedule(page,status,check,check_access=check_current_mlabs_access)

                    stage='confirmar o canal de destino'
                    wait_for_reels_auto(page,bot,status,check,network=network,check_access=check_current_mlabs_access)
                    if batch['test_reels']:
                        # mLabs can discard/reset the composer when advanced
                        # settings are saved. Confirm Test Reels first, then
                        # attach this video's file to that configured composer.
                        stage='confirmar o modo Reels de teste'
                        prepare_test_reels_before_upload(batch,bot,page,status)
                    _unused_caption,set_date,set_time,_=bot.make_helpers(page)
                    if is_now:
                        # The mLabs footer has a separate "Publicar agora" action.
                        # Do not touch the date/time fields in immediate mode.
                        page.wait_for_timeout(850)
                    else:
                        stage='preencher a data e o horário'
                        when=datetime.strptime(publish_at[index],'%Y-%m-%dT%H:%M')
                        if not set_schedule_date(page, set_date, when.strftime('%d/%m/%Y')):
                            check_mlabs_access(page)
                            raise RuntimeError('Data de publicação não confirmada.')
                        page.wait_for_timeout(650)
                        time_ok,actual_time=set_time(when.strftime('%H:%M'))
                        if not time_ok or actual_time!=when.strftime('%H:%M'):
                            raise RuntimeError('Horário de publicação não confirmado.')
                        page.wait_for_timeout(850)
                    stage='enviar o vídeo para a mLabs'
                    if not bot.upload_video(page,video):raise RuntimeError('Upload não concluído.')
                    check_reel_size_rejection(page)
                    stage='aguardar o processamento do vídeo'
                    if not bot.wait_video_ready(page,video_name=video.name):
                        raise RuntimeError(
                            'A mLabs não confirmou o processamento do vídeo; '
                            'o agendamento foi interrompido sem clicar em publicar.'
                        )
                    check_reel_size_rejection(page)
                    cover_path=(batch['cover_path'] or '').strip()
                    if cover_path:
                        status('Aplicando a capa do lote')
                        stage='aplicar a capa do Reel'
                        if not apply_reel_cover_with_retry(bot,page,Path(cover_path),status):
                            raise RuntimeError('A mLabs não confirmou a capa do Reel após 3 tentativas; o item foi preservado para nova tentativa.')
                    exact_caption = bool(batch['caption_exact'])
                    caption = (batch['caption'] or '') if exact_caption else (batch['caption'] or '').strip()
                    if caption:
                        status('Substituindo a legenda')
                        stage='substituir a legenda do post'
                        if not set_batch_caption(page,caption,exact=exact_caption):
                            raise RuntimeError('O campo de legenda não foi localizado ou não confirmou o texto na mLabs.')
                    if advanced.get('music') or advanced.get('collaborator'):
                        from wallace_mlabs_advanced import apply_advanced, AdvancedSettingsError
                        stage='confirmar música e colaboração'
                        # A mLabs só habilita a configuração avançada completa
                        # depois de selecionar Instagram Reels e concluir o MP4.
                        if not bot._channel_choice_selected(page,network):
                            raise AdvancedSettingsError('Configurações avançadas não confirmadas: canal Instagram Reels não permaneceu selecionado após o upload.')
                        status('Reel processado · configurando música e colaborador na mLabs')
                        apply_advanced(page,advanced,status)
                    page.wait_for_timeout(1400)
                    check()
                    if not publisher_ready(page, status=status):
                        if advanced.get('music') or advanced.get('collaborator'):
                            raise RuntimeError('Configurações avançadas não confirmadas: formulário não retornou após Salvar e voltar.')
                        wait_for_login_then_open_schedule(page,status,check,check_access=check_current_mlabs_access)
                    # Write uncertainty BEFORE the only final click; never retry that click.
                    if is_now:
                        target=page.get_by_role('button',name=re.compile(r'^\s*(publicar|postar)(\s+agora)?\s*$',re.I))
                        if target.count()!=1:target=page.get_by_role('link',name=re.compile(r'^\s*(publicar|postar)\s+agora\s*$',re.I))
                    else:
                        target=page.get_by_role('button',name=re.compile(r'^\s*agendar( publicação| post)?\s*$',re.I))
                    if target.count()!=1 or not target.is_visible() or not target.is_enabled():
                        check_mlabs_access(page)
                        raise RuntimeError('Botão de publicação não identificado com segurança.')
                    page.wait_for_timeout(900)
                    check()
                    if not publisher_ready(page, status=status):
                        if advanced.get('music') or advanced.get('collaborator'):
                            raise RuntimeError('Configurações avançadas não confirmadas: formulário indisponível antes da publicação.')
                        wait_for_login_then_open_schedule(page,status,check,check_access=check_current_mlabs_access)
                    if not target.is_enabled():raise RuntimeError('Botão de publicação ficou indisponível antes da confirmação.')
                    stage='confirmar o agendamento/publicação na mLabs'
                    sql("UPDATE items SET status='Conferir resultado' WHERE id=?",(current,))
                    submitted=True
                    target.click()

                    if is_now:
                        status('Aguardando confirmação da mLabs')
                        if not wait_publish_confirmation_and_click_yes(page,timeout_seconds=40):
                            raise RuntimeError('Confira na mLabs: a confirmação de Publicar agora não apareceu.')
                        status('Aguardando confirmação de sucesso')
                        if not wait_publish_success_and_click_ok(page,timeout_seconds=75):
                            raise RuntimeError('Confira na mLabs se este vídeo foi aceito antes de reenviar.')
                    else:
                        status('Aguardando confirmação do agendamento')
                        if not wait_optional_confirmation_then_success(page,timeout_seconds=75):
                            issue=expired_access(page)
                            if issue is not None:
                                sql("UPDATE items SET status='Na fila' WHERE id=?",(current,))
                                submitted=False
                                pause_for_expired_access(issue)
                            raise RuntimeError('Confira na mLabs se este agendamento foi aceito antes de reenviar.')

                    sql('UPDATE items SET status=? WHERE id=?',('Enviado para publicação na mLabs' if is_now else 'Agendado na mLabs',current))
                    set_access(batch['account'],'active','Acesso mLabs validado por publicação/agendamento concluído.',success=True)
                    current=None;submitted=False
                    if index==0 and not validated_file.exists():
                        validated_file.write_text('ok',encoding='utf-8')
                except InterruptedError:
                    raise
                except Exception as error:
                    # A final click without confirmation is uncertain. Preserve its
                    # review state and continue with the next independent Reel.
                    # Never retry this item automatically: it may already be live.
                    message=str(error)
                    try:
                        page_closed=page.is_closed()
                    except Exception:
                        page_closed=True
                    cover_failed_before_submit=(
                        not submitted
                        and stage=='aplicar a capa do Reel'
                        and message.startswith('A mLabs não confirmou a capa do Reel após')
                    )
                    # A failed cover is a pre-submit failure. If the composer
                    # page closed during that step, recover a fresh page from
                    # the same signed-in context so later independent Reels
                    # are not stranded behind one bad cover.
                    if cover_failed_before_submit and page_closed:
                        try:
                            page=context.new_page()
                            page.set_default_timeout(15000)
                            wait_for_login_then_open_schedule(
                                page,status,check,check_access=check_current_mlabs_access
                            )
                            wait_for_reels_auto(
                                page,bot,status,check,network=network,
                                check_access=check_current_mlabs_access,
                            )
                            page_closed=False
                        except Exception:
                            page_closed=True
                    recovery=closed_session_recovery(submitted,page_closed)
                    if isinstance(error,MlabsCharacterLimitRejected):
                        sql('UPDATE items SET status=? WHERE id=?',('Falhou: '+message,current))
                        current=None;submitted=False
                        raise
                    if recovery!='continue':
                        if submitted:
                            # The final click may have reached mLabs. Keep the
                            # pre-click review marker and require manual review.
                            current=None;submitted=False
                        else:
                            # No final click happened, so this Reel is safe to
                            # retry later. Return it to the queue but pause the
                            # batch to prevent an automatic reopen/failure loop.
                            sql("UPDATE items SET status='Na fila' WHERE id=? AND status='Enviando'",(current,))
                            current=None;submitted=False
                        if recovery=='pause_review':
                            raise RuntimeError(
                                'A sessão do Chrome da mLabs fechou depois do clique final; '
                                'confira este Reel na mLabs antes de retomar.'
                            ) from None
                        raise RuntimeError(
                            f'A sessão do Chrome da mLabs fechou durante {stage}; '
                            'o Reel voltou para a fila e o lote foi pausado.'
                        ) from None
                    if submission_needs_review_but_can_continue(error,submitted,page_closed,stage):
                        current=None;submitted=False
                        status(f'Reel {index+1} precisa de conferência; continuando o lote')
                        continue
                    if batch_failure_must_pause(error,submitted,page_closed,stage):
                        raise
                    if isinstance(error, ReelSizeRejected):
                        sql('UPDATE items SET status=? WHERE id=?',('Falhou: '+message,current))
                        current=None;submitted=False
                        status(f'Reel {index+1} descartado por tamanho; continuando o lote')
                        continue
                    safe_item_prefixes=(
                        'Arquivo alterado após entrar na fila.',
                        'Arquivo local não encontrado;',
                        'Arquivo em uso ou sem permissão',
                        'Falha de leitura do arquivo',
                        'Banco local ocupado por outra conta;',
                        'Falha ao atualizar a fila local',
                        'Data de publicação não confirmada.',
                        'Horário de publicação não confirmado.',
                        'Upload não concluído.',
                        'Processamento não concluído.',
                        'A capa do Reel não foi confirmada',
                        'A mLabs não confirmou a capa do Reel após',
                        'O campo de legenda não foi localizado',
                        'Botão de publicação não identificado com segurança.',
                        'Botão de publicação ficou indisponível antes da confirmação.',
                    )
                    reason=message[:220] if message.startswith(safe_item_prefixes) else f'Falha ao {stage}; este Reel foi ignorado.'
                    sql('UPDATE items SET status=? WHERE id=?',('Falhou: '+reason,current))
                    current=None
                    submitted=False
                    status(f'Falha no Reel {index+1}; continuando o lote')
            # If a cover could not be applied, keep the planned slot and use
            # the most recent confirmed Reel once to fill that slot. The failed
            # source item was never submitted, so replacing its local file is
            # safe; a second failure on that already-used file is not repeated.
            cover_failures=db.execute(
                "SELECT id,path FROM items WHERE batch=? AND status LIKE 'Falhou: A mLabs não confirmou a capa do Reel após%' ORDER BY rowid",
                (bid,),
            ).fetchall()
            last_confirmed=db.execute(
                "SELECT path,fingerprint FROM items WHERE batch=? AND status IN ('Agendado na mLabs','Enviado para publicação na mLabs') ORDER BY rowid DESC LIMIT 1",
                (bid,),
            ).fetchone()
            if last_confirmed and Path(last_confirmed['path']).is_file():
                for failed_cover in cover_failures:
                    if Path(failed_cover['path'])==Path(last_confirmed['path']):
                        continue
                    db.execute(
                        "UPDATE items SET path=?,fingerprint=?,status='Na fila' WHERE id=? AND status LIKE 'Falhou: A mLabs não confirmou a capa do Reel após%'",
                        (last_confirmed['path'],last_confirmed['fingerprint'],failed_cover['id']),
                    )
                    auto_replace=auto_replace or db.execute('SELECT changes()').fetchone()[0]>0
            db.commit()
            if auto_replace:
                status('Aguardando vaga · reposição do último Reel')
            else:
                failed_count=db.execute("SELECT count(*) FROM items WHERE batch=? AND (status LIKE 'Falhou:%' OR status='Conferir resultado')",(bid,)).fetchone()[0]
                status('Concluído com falhas' if failed_count else 'Concluído')
            try:
                context.close()
            except Exception:
                pass
    except InterruptedError:
        status('Pausado')
    except Exception as error:
        # Only our own short validation messages are surfaced; browser errors may contain secrets.
        safe_prefixes=('Lote sem vídeos.','Lote com grade de horários incompleta.','Não foi possível selecionar Reels automaticamente.',
                       'Acesso mLabs expirado','A tela de publicação','Arquivo alterado','Data de publicação','Horário de publicação',
                       'A mLabs redirecionou para a página de assinatura',
                       'Opção Publicar agora','Upload não concluído','Processamento não concluído',
                       'A mLabs não confirmou o processamento do vídeo',
                       'Botão de publicação','Confira na mLabs','A capa do Reel não foi confirmada',
                       'Não consegui substituir o texto do post','O campo de legenda não foi localizado',
                       'A sessão do Chrome','O Google Chrome','O Chrome não conseguiu abrir',
                       'O disco ficou sem espaço',
                       'Modo Reels de teste não confirmado')
        error_text=str(error or '')
        error_lower=error_text.casefold()
        try:
            no_progress=(current is None and not submitted and db.execute(
                "SELECT COUNT(*) FROM items WHERE batch=? AND status!='Na fila'",(bid,)
            ).fetchone()[0]==0)
        except sqlite3.Error:
            no_progress=False
        known_startup_block=(
            error_text.startswith('A sessão do Chrome desta conta está aberta')
            or error_text.startswith('O Google Chrome não foi localizado')
            or error_text.startswith('O disco ficou sem espaço')
            or any(marker in error_lower for marker in (
                'user data directory is already in use', 'processsingleton',
                'singletonlock', 'executable doesn\'t exist', 'chrome not found',
                'winerror 112', 'disk is full', 'no space left',
            ))
        )
        if stage=='abrir a sessão da mLabs' and no_progress:
            if known_startup_block:
                status('Pausado: '+browser_session_start_hint(error))
            elif startup_attempt<2:
                retry_delay=15
                retry_startup=True
                status(
                    f'Falha temporária ao abrir a mLabs · nova tentativa '
                    f'{startup_attempt+2}/3 em {retry_delay}s. Nenhum Reel foi enviado.'
                )
            else:
                status(
                    'Pausado: o Chrome não conseguiu abrir a sessão da mLabs '
                    'após 3 tentativas; nenhum Reel foi enviado. Confira se outra '
                    'janela está usando a sessão desta conta e tente retomar.'
                )
        elif isinstance(error,MlabsCharacterLimitRejected):
            status('Pausado: '+str(error))
        elif isinstance(error,RuntimeError) and (str(error).startswith(safe_prefixes) or str(error).startswith('Configurações avançadas não confirmadas:')):
            status('Pausado: '+str(error))
        else:
            status(f'Pausado: falha ao {stage}; confira o último resultado na mLabs antes de retomar.')
    finally:
        if current and not submitted:
            sql("UPDATE items SET status='Na fila' WHERE id=? AND status='Enviando'",(current,))
        db.close()
    if retry_startup:
        time.sleep(retry_delay)
        return run(root,bid,script,startup_attempt+1)
    if auto_replace:
        return run(root,bid,script)

if __name__=='__main__':run(*sys.argv[1:4])
