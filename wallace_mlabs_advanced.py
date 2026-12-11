"""mLabs advanced Reels composer: music and collaborator, gated by observed UI.

The app already selects Instagram Reels and uploads/awaits processing before
this module runs. No final publish/schedule action exists in this module.
Screens shown by the user on 2026-10-14:
- 6. Configurações avançadas (main composer)
- Configuração de áudio -> Músicas comerciais -> Buscar áudio... -> Buscar
- Colaborador -> Ex.: @socialmlabs -> Buscar
- Salvar e voltar (once, after both selections)
Unknown result layouts fail closed; never silently skip requested settings.
"""
from __future__ import annotations

import re
import time
import unicodedata


class AdvancedSettingsError(RuntimeError):
    """Blocks the entire batch BEFORE the final publish/schedule click."""


def _fail(stage):
    raise AdvancedSettingsError(
        'Configurações avançadas não confirmadas: ' + stage +
        '. Nenhuma publicação foi iniciada neste Reel.'
    )


def _normal(value):
    decomp=unicodedata.normalize('NFKD',str(value or ''))
    unaccented=''.join(c for c in decomp if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[^a-z0-9@]+',' ',unaccented.casefold()).split())


def _visible(locator, cap=20):
    try:
        return [locator.nth(index) for index in range(min(locator.count(),cap))
                if locator.nth(index).is_visible()]
    except Exception:
        return []


def _unique(page, description, *locators):
    # The real audio catalog renders disabled controls while it loads.
    # Locator.count() is immediate: wait for readiness, not an arbitrary delay.
    deadline=time.monotonic()+25
    while True:
        for locator in locators:
            enabled=[]
            for node in _visible(locator):
                try:
                    if node.is_enabled():
                        enabled.append(node)
                except Exception:
                    pass
            if len(enabled)==1:
                return enabled[0]
        if time.monotonic()>=deadline:
            break
        page.wait_for_timeout(200)
    _fail('controle '+description+' não localizado de forma única')


def _click_named(page, label, expression):
    regex=re.compile(expression,re.I)
    element=_unique(
        page,label,
        page.get_by_role('button',name=regex),
        page.get_by_role('link',name=regex),
        page.get_by_text(regex),
    )
    try:
        element.click(timeout=7000)
    except Exception:
        _fail('não foi possível clicar em '+label)
    page.wait_for_timeout(450)
    return element


def _field(page, label, *patterns):
    locators=[]
    for pattern in patterns:
        search=re.compile(pattern,re.I)
        locators.extend([page.get_by_placeholder(search),
                         page.get_by_role('textbox',name=search)])
    return _unique(page,label,*locators)


def _search(page, field, term, target):
    try:
        field.fill(term,timeout=8000)
        if field.input_value().strip()!=term:
            _fail('campo de pesquisa de '+target+' não confirmou o texto')
        _click_named(page,'Buscar '+target,r'^\s*buscar\s*$')
    except AdvancedSettingsError: raise
    except Exception:
        _fail('não foi possível pesquisar '+target)


def _song_parts(track):
    chunks=re.split(r'\s+[•·]\s+',track.strip(),maxsplit=1)
    if len(chunks)==2:
        return chunks[1].strip(),chunks[0].strip()
    return track.strip(),''


def _find_result(page, needle, description, artist='', selected_check=None):
    wanted=_normal(needle)
    artist_normal=_normal(artist)
    if len(wanted)<2:
        _fail('nome de '+description+' insuficiente')
    pattern=re.compile(re.escape(needle),re.I)
    # Text labels (not the input's value) make the clickable row discoverable.
    stop=time.monotonic()+25
    while time.monotonic()<stop:
        if selected_check and selected_check():
            return None
        matches=[]
        for loc in _visible(page.get_by_text(pattern),cap=40):
            try:
                text=loc.inner_text(timeout=1200)[:400]
                # The result row often includes title plus artist in adjacent
                # elements, so inspect a short nearby container without clicking.
                family=loc.evaluate("""e=>{
                  let p=e;
                  for(let n=0;n<4 && p;n++,p=p.parentElement){
                    const text=(p.innerText||'').trim();
                    if(text.length>0 && text.length<450 &&
                       (p.matches('[role="option"],li') ||
                        (n>=1 && text.length>(e.innerText||'').length)))return text;
                  }
                  return (e.innerText||'').trim();
                }""")
                combined=_normal(family or text)
                if wanted not in combined:
                    continue
                if artist_normal and artist_normal not in combined:
                    continue
                if len(combined)>260:
                    continue
                matches.append(loc)
            except Exception:
                continue
        # Result list may contain a tiny duplicate (title + wrapped title).
        # Refuse ambiguity instead of picking the wrong copyrighted track/account.
        if len(matches)==1:
            return matches[0]
        if len(matches)>1:
            _fail('resultados ambíguos de '+description+'; refine o nome no Clipadores')
        page.wait_for_timeout(450)
    _fail(description+' não encontrado nos resultados da mLabs')


def _clicked_selected(node):
    """Positive selection evidence on the item or nearest two ancestors."""
    try:
        return bool(node.evaluate(r"""e=>{
          let p=e;
          for(let n=0;n<3 && p;n++,p=p.parentElement){
            if(['true'].includes(p.getAttribute('aria-selected')) ||
               ['true'].includes(p.getAttribute('aria-checked')) ||
               ['true'].includes(p.getAttribute('aria-pressed')) ||
               ['on','selected','checked'].includes(p.getAttribute('data-state')))return true;
            if(p.querySelector('input[type=checkbox]:checked,input[type=radio]:checked'))return true;
            const classes=String(p.className||'').toLowerCase();
            if(/(^|[\s_-])(selected|checked|chosen)([\s_-]|$)/.test(classes))return true;
          }
          return false;
        }"""))
    except Exception:
        return False


def _positive_feedback(page, kind):
    pattern=(
        r'(?:música|áudio)\s+(?:selecionad[ao]|adicionad[ao])|'
        r'(?:selecionad[ao]|adicionad[ao])\s+(?:música|áudio)|remover\s+(?:música|áudio)'
        if kind=='música' else
        r'colaborador\s+(?:selecionado|adicionado|convidado)|'
        r'(?:selecionado|adicionado|convidado)\s+colaborador|remover\s+colaborador'
    )
    try:return bool(_visible(page.get_by_text(re.compile(pattern,re.I)),cap=5))
    except Exception:return False


def _select_result(page, item, kind):
    try:
        item.click(timeout=7000)
        page.wait_for_timeout(550)
    except Exception:
        _fail('não foi possível escolher o resultado de '+kind)
    if _clicked_selected(item) or _positive_feedback(page,kind):
        return
    # Some mLabs catalogs require an additional explicit "Adicionar".
    add=page.get_by_role('button',name=re.compile(r'^\s*(adicionar|selecionar)\s*$',re.I))
    visible=_visible(add,cap=5)
    if len(visible)==1:
        try:
            visible[0].click(timeout=7000)
            page.wait_for_timeout(450)
        except Exception:
            _fail('o botão Adicionar '+kind+' falhou')
        if _positive_feedback(page,kind) or _clicked_selected(item):
            return
    _fail(kind+' foi clicada, mas a mLabs não confirmou a seleção')


def _open(page):
    _click_named(page,'6. Configurações avançadas',r'^\s*(?:6\.\s*)?configurações\s+avançadas\s*$')
    if not _visible(page.get_by_text(re.compile(r'^\s*configuração\s+de\s+áudio\s*$',re.I))):
        _fail('aba de configurações avançadas não abriu')


def _music(page, track, status):
    title,artist=_song_parts(track)
    status('mLabs avançado · Configuração de áudio')
    _click_named(page,'Configuração de áudio',r'^\s*configuraç(?:ão|ões)\s+de\s+áudio\s*$')
    tab=_visible(page.get_by_text(re.compile(r'^\s*músicas\s+comerciais\s*$',re.I)))
    if not tab:
        _fail('aba Músicas comerciais indisponível')
    if len(tab)==1:
        _click_named(page,'Músicas comerciais',r'^\s*músicas\s+comerciais\s*$')
    field=_field(page,'Buscar áudio',r'buscar\s+áudio',r'buscar\s+audio')
    status('mLabs avançado · Buscar música: '+title[:55])
    _search(page,field,title,'música')
    item=_find_result(page,title,'música '+title,artist=artist)
    _select_result(page,item,'música')
    status('mLabs avançado · música selecionada e confirmada')


def _collaborator_is_selected(page, handle):
    # Live UI: Buscar directly sets "Conta: username" and exposes Remover.
    # Require both the requested account and the remove control, not input text.
    if not _positive_feedback(page,'colaborador'):
        return False
    username=re.escape(handle.lstrip('@'))
    account=re.compile(r'^\s*Conta:\s*@?'+username+r'(?=\s|\(|$)',re.I)
    return bool(_visible(page.locator('p').filter(has_text=account)))


def _collab(page, handle, status):
    if not re.fullmatch(r'@[A-Za-z0-9._]{1,30}',handle):
        _fail('formato inválido do colaborador (@usuario)')
    status('mLabs avançado · Colaborador '+handle)
    _click_named(page,'Colaborador',r'^\s*colaborador(?:es)?\s*$')
    field=_field(page,'campo do colaborador',r'ex\.?\s*:\s*@',r'colaborador')
    # Screenshot: the handle begins with @, and the button says "Buscar".
    _search(page,field,handle,'colaborador')
    item=_find_result(page,handle,'colaborador '+handle,
                      selected_check=lambda:_collaborator_is_selected(page,handle))
    if item is not None:
        _select_result(page,item,'colaborador')
    status('mLabs avançado · colaborador selecionado e confirmado')


def _save_and_return(page):
    _click_named(page,'Salvar e voltar',r'^\s*salvar\s+e\s+voltar\s*$')
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        save_open=_visible(page.get_by_text(re.compile(r'^\s*salvar\s+e\s+voltar\s*$',re.I)))
        advanced=_visible(page.get_by_text(re.compile(r'^\s*(?:6\.\s*)?configurações\s+avançadas\s*$',re.I)))
        if advanced and not save_open:
            return
        page.wait_for_timeout(400)
    _fail('Salvar e voltar não retornou ao formulário do Reel')


def apply_advanced(page, options, status=lambda _:None):
    if not isinstance(options,dict):
        raise ValueError('Configurações avançadas inválidas.')
    music=str(options.get('music') or '').strip()
    collaborator=str(options.get('collaborator') or '').strip()
    if not music and not collaborator:
        return {'music_requested':False,'collaborator_requested':False}
    if len(music)>120 or len(collaborator)>31:
        _fail('nome de música ou colaborador acima do limite')
    _open(page)
    if music:
        _music(page,music,status)
    if collaborator:
        _collab(page,collaborator,status)
    status('mLabs avançado · salvando música e colaboração')
    _save_and_return(page)
    status('mLabs avançado · Salvar e voltar confirmado')
    return {'music_requested':bool(music),'collaborator_requested':bool(collaborator)}
