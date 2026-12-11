"""Isolated headed Chrome worker with one durable browser profile per mLabs account."""
import hashlib
import importlib.util
import json
import re
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path


def caption_text(page):
    for field in (page.get_by_label(re.compile(r'legenda|texto do post',re.I)),
                  page.locator('textarea'),page.locator('[contenteditable="true"]')):
        try:
            if field.count():
                value=field.first.input_value() if field.first.evaluate('(e) => "value" in e') else field.first.inner_text()
                if value.strip():return value.strip()
        except Exception:pass
    return ''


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

def run(root, bid, script):
    root=Path(root)
    db=sqlite3.connect(root/'queue.sqlite3',timeout=15)
    db.row_factory=sqlite3.Row
    def sql(query,args=()):
        result=db.execute(query,args);db.commit();return result
    def status(value):sql('UPDATE batches SET status=? WHERE id=?',(value,bid))
    def command():
        row=db.execute('SELECT command FROM controls WHERE batch=?',(bid,)).fetchone()
        return row[0] if row else ''
    def check():
        if command()=='stop':raise InterruptedError()
    current=None
    submitted=False
    try:
        batch=db.execute('SELECT * FROM batches WHERE id=?',(bid,)).fetchone()
        if not batch:raise ValueError()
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
        is_now=batch['publish_mode']=='now'
        bot=Bot(dict(name=batch['handle'],test_publish_now=is_now),str(root),bid,Reporter())
        publish_at=json.loads(batch['publish_at'] or 'null')
        if not isinstance(publish_at,list) or len(publish_at)!=5:
            raise RuntimeError('Lote sem cinco horários.')
        user_data=root/('chrome_'+batch['account'])
        signature_file=root/('signature_'+batch['account']+'.txt')
        validated_file=root/('validated_'+batch['account']+'.txt')
        with module.sync_playwright() as pw:
            context=pw.chromium.launch_persistent_context(str(user_data),channel='chrome',headless=False,accept_downloads=True)
            page=context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(15000)
            page.goto('https://publish.mlabs.io/schedule/new',wait_until='domcontentloaded')
            handle=batch['handle'].lstrip('@').strip().lower()
            def verify_destination(pause=True):
                # mLabs sometimes renders @centralcarminha as "central carminha"
                # in the preview, while the profile picker says "Novo Perfil".
                # Only accept visible, standalone UI text; never count text typed
                # into an input, the post caption, or a hidden dropdown option.
                selected=page.locator('body *').filter(has_text=re.compile(re.escape(handle[:4]),re.I)) if handle else page.locator('body').locator('nothing')
                normalized=re.sub(r'[^a-z0-9]','',handle)
                def visible_match():
                    for i in range(min(selected.count(),200)):
                        node=selected.nth(i)
                        try:
                            if not node.is_visible() or node.evaluate('(e) => !!e.closest("[contenteditable],textarea,input")'):
                                continue
                            value=node.inner_text(timeout=500).strip()
                            if re.sub(r'[^a-z0-9]','',value.lower())==normalized:
                                return True
                        except Exception:
                            continue
                    return False
                if visible_match():return
                if not pause:raise RuntimeError('Não foi possível conferir o @ de destino nesta tela.')
                while True:
                    status('Confira no Chrome: selecione '+batch['handle']+' e confirme o nome no preview. Depois confirme no Studio.')
                    deadline=time.monotonic()+1800
                    while command()!='continue':
                        check()
                        if time.monotonic()>deadline:raise InterruptedError()
                        page.wait_for_timeout(500)
                    sql('DELETE FROM controls WHERE batch=?',(bid,))
                    if visible_match():return
            configured=False
            if signature_file.exists():
                try:
                    verify_destination(pause=False)
                    if bot.select_reels(page) and bot._selected_channel_count(page)==1:
                        page.wait_for_timeout(800)
                        saved=signature_file.read_text(encoding='utf-8')
                        if saved and not caption_text(page):
                            apply_signature(page)
                        configured=True
                except Exception:pass
            if not configured:
                status('Confira no Chrome: entre na mLabs, escolha '+batch['handle']+' e marque somente Reels. Depois confirme no Studio.')
                deadline=time.monotonic()+1800
                while command()!='continue':
                    check()
                    if time.monotonic()>deadline:raise InterruptedError()
                    page.wait_for_timeout(500)
                sql('DELETE FROM controls WHERE batch=?',(bid,))
                page=next((candidate for candidate in context.pages if 'publish.mlabs.io/schedule/new' in candidate.url),page)
                page.set_default_timeout(15000)
            if 'publish.mlabs.io' not in page.url or bot._selected_channel_count(page)!=1:
                raise RuntimeError('Selecione exatamente um canal na tela de criação da mLabs.')
            verify_destination()
            initial_caption=caption_text(page)
            # A profile signature can be injected by mLabs only at publication
            # time, so an empty post editor is a valid state.
            signature_file.write_text(initial_caption,encoding='utf-8')
            review_message=('Confira o primeiro envio na mLabs; depois confirme no Studio.' if is_now
                            else 'Confira o primeiro agendamento no calendário da mLabs; depois confirme no Studio.')
            if not validated_file.exists() and db.execute("SELECT 1 FROM items WHERE batch=? AND (status LIKE 'Agendado na mLabs%' OR status LIKE 'Enviado para publicação na mLabs%')",(bid,)).fetchone():
                status(review_message)
                deadline=time.monotonic()+1800
                while command()!='continue':
                    check()
                    if time.monotonic()>deadline:raise InterruptedError()
                    page.wait_for_timeout(500)
                sql('DELETE FROM controls WHERE batch=?',(bid,))
                validated_file.write_text('ok',encoding='utf-8')
            for index,row in enumerate(db.execute("SELECT * FROM items WHERE batch=? ORDER BY rowid",(bid,)).fetchall()):
                if row['status']!='Na fila':continue
                check();current=row['id'];submitted=False
                video=Path(row['path'])
                h=hashlib.sha256()
                with video.open('rb') as f:
                    for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
                if h.hexdigest()!=row['fingerprint']:raise RuntimeError('Arquivo alterado após entrar na fila.')
                status('Agendando lote')
                sql("UPDATE items SET status='Enviando' WHERE id=?",(current,))
                if index or page.url!='https://publish.mlabs.io/schedule/new':
                    bot.open_schedule_page(page,reuse=False)
                verify_destination()
                if not bot.select_reels(page) or bot._selected_channel_count(page)!=1:raise RuntimeError('Canal de destino não confirmado.')
                page.wait_for_timeout(900)
                verify_destination()
                set_caption,set_date,set_time,_=bot.make_helpers(page)
                if initial_caption:
                    if caption_text(page)!=initial_caption and not apply_signature(page):
                        if not set_caption(initial_caption):raise RuntimeError('Assinatura não aplicada.')
                    page.wait_for_timeout(750)
                    if caption_text(page)!=initial_caption:
                        raise RuntimeError('A assinatura não corresponde à assinatura confirmada no início.')
                if is_now:
                    # The mLabs footer has a separate "Publicar agora" action.
                    # Do not touch the date/time fields in immediate mode.
                    page.wait_for_timeout(850)
                else:
                    when=datetime.strptime(publish_at[index],'%Y-%m-%dT%H:%M')
                    if not set_date(when.strftime('%d/%m/%Y')):
                        raise RuntimeError('Data de publicação não confirmada.')
                    page.wait_for_timeout(650)
                    time_ok,actual_time=set_time(when.strftime('%H:%M'))
                    if not time_ok or actual_time!=when.strftime('%H:%M'):
                        raise RuntimeError('Horário de publicação não confirmado.')
                    page.wait_for_timeout(850)
                if not bot.upload_video(page,video):raise RuntimeError('Upload não concluído.')
                if not bot.wait_video_ready(page,video_name=video.name):raise RuntimeError('Processamento não concluído.')
                page.wait_for_timeout(1400)
                if (initial_caption and caption_text(page)!=initial_caption) or bot._selected_channel_count(page)!=1:
                    raise RuntimeError('A legenda ou o canal mudou durante o envio; confira o formulário.')
                check();verify_destination()
                # Write uncertainty BEFORE the only final click; never retry that click.
                if is_now:
                    target=page.get_by_role('button',name=re.compile(r'^\s*(publicar|postar)(\s+agora)?\s*$',re.I))
                    if target.count()!=1:target=page.get_by_role('link',name=re.compile(r'^\s*(publicar|postar)\s+agora\s*$',re.I))
                else:
                    target=page.get_by_role('button',name=re.compile(r'^\s*agendar( publicação| post)?\s*$',re.I))
                if target.count()!=1 or not target.is_visible() or not target.is_enabled():
                    raise RuntimeError('Botão de publicação não identificado com segurança.')
                page.wait_for_timeout(900)
                check();verify_destination()
                if not target.is_enabled():raise RuntimeError('Botão de publicação ficou indisponível antes da confirmação.')
                sql("UPDATE items SET status='Conferir resultado' WHERE id=?",(current,))
                submitted=True
                target.click()
                if not bot._click_confirmation_modal(page,wait_seconds=15):
                    raise RuntimeError('Confira na mLabs se a confirmação da publicação foi aceita.')
                page.wait_for_timeout(1500)
                body=page.locator('body').inner_text()
                if not re.search(r'(publica[çc][ãa]o|post|reel|v[íi]deo).{0,80}(sucesso|agendad[oa]|publicad[oa]|enviad[oa])',body,re.I):
                    raise RuntimeError('Confira na mLabs se este vídeo foi aceito antes de reenviar.')
                sql('UPDATE items SET status=? WHERE id=?',('Enviado para publicação na mLabs' if is_now else 'Agendado na mLabs',current))
                current=None;submitted=False
                bot._click_final_ok(page)
                if index==0 and not validated_file.exists():
                    status(review_message)
                    deadline=time.monotonic()+1800
                    while command()!='continue':
                        check()
                        if time.monotonic()>deadline:raise InterruptedError()
                        page.wait_for_timeout(500)
                    sql('DELETE FROM controls WHERE batch=?',(bid,))
                    validated_file.write_text('ok',encoding='utf-8')
            status('Concluído')
            context.close()
    except InterruptedError:
        status('Pausado')
    except Exception as error:
        # Only our own short validation messages are surfaced; browser errors may contain secrets.
        safe_prefixes=('Lote sem cinco horários.','Selecione exatamente um canal','Não foi possível conferir o @',
                       'A assinatura','A legenda','Arquivo alterado','Canal de destino','Data de publicação',
                       'Horário de publicação','Opção Publicar agora','Upload não concluído','Processamento não concluído',
                       'Botão de publicação','Confira na mLabs')
        if type(error) is RuntimeError and str(error).startswith(safe_prefixes):
            status('Pausado: '+str(error))
        else:
            status('Pausado: confira a conta, a assinatura, os horários e o último resultado na mLabs.')
    finally:
        if current and not submitted:
            sql("UPDATE items SET status='Na fila' WHERE id=? AND status='Enviando'",(current,))
        db.close()

if __name__=='__main__':run(*sys.argv[1:4])
