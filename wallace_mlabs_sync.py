"""One-shot read-only sync of the real mLabs calendar using the saved account Chrome profile."""
from __future__ import annotations

import argparse
import calendar
import json
import re
import shutil
import tempfile
from urllib.parse import urlencode, urlparse, parse_qs, urlsplit, urlunsplit
from datetime import datetime
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright

MONTHS={
    'janeiro':1,'fevereiro':2,'março':3,'marco':3,'abril':4,'maio':5,'junho':6,
    'julho':7,'agosto':8,'setembro':9,'outubro':10,'novembro':11,'dezembro':12,
}
MONTH_NAMES=('Janeiro','Fevereiro','Março','Abril','Maio','Junho',
             'Julho','Agosto','Setembro','Outubro','Novembro','Dezembro')

CHROME_CANDIDATES=(
    Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe'),
    Path(r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe'),
)

ANALYTICS_API='https://analytics-api.mlabs.io'
ANALYTICS_WIDGETS=(
    'header-widget','summary-widget','followers-widget','demographic-widget',
    'top-stories-widget','top-reels-widget','top-posts-widget',
)
SENSITIVE_REPORT_KEYS={'authorization','accesstoken','refreshtoken','token','password','secret','cookie','email'}

class SyncCancelled(Exception):
    """Cooperative stop signal for a one-shot calendar sync process."""

def copy_profile(src:Path,dst:Path):
    dst.mkdir(parents=True,exist_ok=True)
    for name in ('Local State','Last Version'):
        s=src/name
        if s.exists():
            shutil.copy2(s,dst/name)
    dd=dst/'Default'
    dd.mkdir(exist_ok=True)
    for name in ('Preferences','Secure Preferences'):
        s=src/'Default'/name
        if s.exists():
            shutil.copy2(s,dd/name)
    for name in ('Network','Local Storage','Session Storage','Sessions'):
        s=src/'Default'/name
        if s.exists():
            shutil.copytree(s,dd/name,dirs_exist_ok=True)

def month_key(text:str):
    clean=' '.join(text.lower().split())
    m=re.search(r'([a-zçãáéíóú]+)\s+(\d{4})',clean,re.I)
    if not m:
        raise RuntimeError(f'Não consegui identificar o mês exibido na mLabs: {text!r}')
    name=m.group(1).lower()
    month=MONTHS.get(name)
    if not month:
        raise RuntimeError(f'Mês desconhecido na mLabs: {name}')
    return int(m.group(2)),month

def scan_month(page):
    title=page.locator('.filter-month .selectMonth').first.inner_text(timeout=5000).strip()
    year,month=month_key(title)
    result={}
    cells=page.locator('.calendar-day.day:not(.old):not(.new)')
    # Read the month's calendar in one browser round-trip. Per-cell Playwright
    # calls made a three-month sync spend most of its time crossing into Chromium.
    rows=cells.evaluate_all("""items => items.map(cell => {
      const content=cell.querySelector('.content');
      return {
        text:cell.innerText||'',
        header:cell.querySelector('.header')?.innerText||'',
        more:cell.querySelector('.more')?.innerText||'',
        children:content?content.children.length:0
      };
    })""")
    for row in rows:
        txt=(row.get('text') or '').strip()
        header=row.get('header') or ''
        day_match=re.search(r'\b(\d{1,2})\b',header)
        if not day_match:
            continue
        day=int(day_match.group(1))
        count=0
        m=re.search(r'(\d+)\s*/\s*5',row.get('more') or '')
        if m:
            count=int(m.group(1))
        if not count:
            # Each visible event card is a direct child. Empty days have zero.
            count=int(row.get('children') or 0)
        times=sorted(set(re.findall(r'\b\d{2}:\d{2}\b',txt)))[:5]
        key=f'{year:04d}-{month:02d}-{day:02d}'
        result[key]={'count':min(99,int(count)),'times':times}
    return title,result

def wait_for_month_grid(page, year:int, month:int, timeout=12000):
    """Wait for the visible month grid to match its header instead of sleeping blindly."""
    expected_days=calendar.monthrange(year,month)[1]
    page.wait_for_function(
        """(expectedDays) => {
          const cells = [...document.querySelectorAll('.calendar-day.day:not(.old):not(.new)')];
          if (cells.length !== expectedDays) return false;
          const days = cells.map(cell => {
            const text = cell.querySelector('.header')?.innerText || '';
            const match = text.match(/\\b(\\d{1,2})\\b/);
            return match ? Number(match[1]) : NaN;
          });
          return days.every((day, index) => day === index + 1);
        }""",
        arg=expected_days,
        timeout=timeout,
    )

def read_schedule_api(page, months:int, cancel_check=None):
    """Read calendar occupancy from mLabs' authenticated JSON endpoint.

    Going straight to the endpoint used by the calendar avoids loading the
    visual schedule, waiting for its grid to hydrate, and clicking through
    each month. This also prevents a temporarily empty grid being counted as
    a free calendar.
    """
    today=datetime.now().date()
    specs=[]
    year,month=today.year,today.month
    for _ in range(months):
        specs.append({'year':year,'month':month})
        month+=1
        if month==13:
            year+=1
            month=1

    days={}
    scanned=[]
    for item in specs:
        if cancel_check:
            cancel_check()
        year,month=item['year'],item['month']
        query=urlencode({
            'filters[filter[date-end]]':'',
            'filters[filter[date-start]]':'',
            'filters[filter[month]]':str(month),
            'filters[filter[year]]':str(year),
        })
        response=page.goto(
            f'https://post-api.mlabs.io/schedules/by_date?{query}',
            wait_until='domcontentloaded',timeout=20000,
        )
        if cancel_check:
            cancel_check()
        if not response:
            raise RuntimeError('A mLabs não respondeu à leitura da agenda.')
        if response.status in (401,403):
            raise RuntimeError('A sessão salva desta conta expirou. Abra a conta na mLabs e faça login novamente.')
        if response.status!=200:
            raise RuntimeError(f'A mLabs respondeu HTTP {response.status} ao ler a agenda.')
        try:
            payload=response.json()
        except Exception as error:
            raise RuntimeError('A mLabs não devolveu JSON válido para a agenda.') from error
        counts=payload.get('counts') if isinstance(payload,dict) else None
        if not isinstance(counts,dict):
            raise RuntimeError('A resposta da mLabs não trouxe as ocupações da agenda.')
        schedules=payload.get('schedules') if isinstance(payload,dict) else None
        records=schedules.get('data') if isinstance(schedules,dict) else None
        if not isinstance(records,list):
            raise RuntimeError('A mLabs não confirmou os Reels carregados na agenda.')
        try:
            counted_total=sum(int(value) for value in counts.values())
        except (TypeError,ValueError):
            raise RuntimeError('A mLabs devolveu uma ocupação inválida para a agenda.')
        if counted_total!=len(records):
            raise RuntimeError('A mLabs devolveu dados incompletos para a agenda; sincronização não confirmada.')
        prefix=f'{year:04d}-{month:02d}-'
        for day,count in counts.items():
            if not isinstance(day,str) or not day.startswith(prefix):
                continue
            try:
                occupied=int(count)
            except (TypeError,ValueError):
                raise RuntimeError('A mLabs devolveu uma ocupação inválida para a agenda.')
            if occupied<0:
                raise RuntimeError('A mLabs devolveu uma ocupação inválida para a agenda.')
            days[day]=occupied
        scanned.append(f'{MONTH_NAMES[month-1]} {year}')

    usage={}
    for item in specs:
        year,month=item['year'],item['month']
        for day in range(1,calendar.monthrange(year,month)[1]+1):
            key=f'{year:04d}-{month:02d}-{day:02d}'
            count=days.get(key,0)
            if isinstance(count,bool) or not isinstance(count,(int,float)) or count<0:
                raise RuntimeError('A mLabs devolveu uma ocupação inválida para a agenda.')
            usage[key]={'count':int(count),'times':[]}
    return scanned,usage

def _safe_report(value,depth=0):
    """Keep report data while removing any credential-like fields defensively."""
    if depth>18:
        return None
    if isinstance(value,dict):
        return {str(key):_safe_report(item,depth+1) for key,item in value.items()
                if not any(secret in str(key).replace('_','').replace('-','').lower()
                           for secret in SENSITIVE_REPORT_KEYS)}
    if isinstance(value,list):
        return [_safe_report(item,depth+1) for item in value[:500]]
    if isinstance(value,str):
        return value[:10000]
    if value is None or isinstance(value,(bool,int,float)):
        return value
    return None

def _report_json(response):
    if not response or response.status in (204,404):
        return None
    try:
        body=response.body()
        if not body:
            return None
        return json.loads(body.decode('utf-8-sig'))
    except (ValueError,UnicodeDecodeError):
        return None

def _report_handle(value):
    return re.sub(r'[^a-z0-9._]','',str(value or '').strip().lower().lstrip('@'))

def _analytics_headers(request_headers):
    # Authentication is held in memory only and reused from the authenticated
    # Analytics request created by the mLabs app. It is never written to disk.
    allowed={'accept','accept-version','authorization','origin','referer','user-agent'}
    return {key:value for key,value in request_headers.items()
            if key.lower() in allowed or key.lower().startswith('x-')}

def read_analytics_report(page,context,expected_handle,start_date,end_date):
    """Read the selected profile's Analytics widgets through its saved session."""
    expected=_report_handle(expected_handle)
    if not expected:
        raise RuntimeError('O perfil do Studio não tem um @ válido para consultar na mLabs.')

    clients=[]
    auth_headers={}
    client_list_url=''
    client_total_pages=1

    def on_request(req):
        nonlocal auth_headers,client_list_url
        parsed=urlparse(req.url)
        if parsed.netloc!='analytics-api.mlabs.io':
            return
        headers=dict(req.headers)
        if parsed.path=='/client/list':
            client_list_url=req.url
            auth_headers=_analytics_headers(headers)

    def on_response(response):
        nonlocal client_total_pages
        parsed=urlparse(response.url)
        if parsed.netloc!='analytics-api.mlabs.io' or parsed.path!='/client/list':
            return
        payload=_report_json(response)
        records=payload.get('data') if isinstance(payload,dict) else None
        if isinstance(records,list):
            clients.extend(item for item in records if isinstance(item,dict))
            try:client_total_pages=max(client_total_pages,int(payload.get('totalPages') or 1))
            except (TypeError,ValueError):pass

    page.on('request',on_request)
    page.on('response',on_response)
    try:
        page.goto('https://analytics.mlabs.io/monitoring',wait_until='domcontentloaded',timeout=60000)
        try:
            page.wait_for_load_state('networkidle',timeout=18000)
        except PlaywrightTimeoutError:
            pass
        try:
            page.wait_for_function("document.querySelector('body')?.innerText?.length > 40",timeout=12000)
        except PlaywrightTimeoutError:
            pass
    finally:
        page.remove_listener('request',on_request)
        page.remove_listener('response',on_response)

    if not clients or not client_list_url:
        if 'login' in page.url.lower() or 'signin' in page.url.lower():
            raise RuntimeError('A sessão salva da mLabs expirou. Abra a conta na mLabs e valide o acesso novamente.')
        raise RuntimeError('O Analytics da mLabs não disponibilizou a lista de perfis desta sessão.')

    # The initial page request includes the authenticated headers needed to
    # read the same widgets for a selected date range. Pagination stays small.
    try:
        query=parse_qs(urlsplit(client_list_url).query)
        current_page=int((query.get('page') or ['1'])[0])
        for next_page in range(current_page+1,min(current_page+5,client_total_pages)+1):
            params={key:values[-1] for key,values in query.items()}
            params['page']=str(next_page)
            url=urlunsplit(('https','analytics-api.mlabs.io','/client/list',urlencode(params,doseq=True),''))
            response=context.request.get(url,headers=auth_headers,timeout=20000)
            payload=_report_json(response)
            records=payload.get('data') if isinstance(payload,dict) else None
            if response.status in (401,403):
                raise RuntimeError('A sessão salva da mLabs expirou. Abra a conta na mLabs e valide o acesso novamente.')
            if not isinstance(records,list):
                break
            clients.extend(item for item in records if isinstance(item,dict))
    except RuntimeError:
        raise
    except Exception:
        # If optional paging is unavailable, the profiles from the first page
        # are still checked below; no data is silently treated as a match.
        pass

    clients=list({str(item.get('id')):item for item in clients if item.get('id')}.values())
    if not clients:
        raise RuntimeError('A mLabs não retornou perfis disponíveis no Analytics.')

    def get_widget(client_id,widget):
        url=f'{ANALYTICS_API}/monitoring/{client_id}/facebook-instagram/{widget}'
        response=context.request.get(url,params={'startDate':start_date,'endDate':end_date},headers=auth_headers,timeout=30000)
        if response.status in (401,403):
            raise RuntimeError('A sessão salva da mLabs expirou. Abra a conta na mLabs e valide o acesso novamente.')
        if response.status>=500:
            raise RuntimeError(f'A mLabs falhou ao carregar {widget}. Tente sincronizar novamente.')
        return _report_json(response)

    matched=None
    header=None
    for client in clients:
        try:
            candidate_header=get_widget(str(client['id']),'header-widget')
        except RuntimeError as error:
            if 'sessão salva' in str(error):
                raise
            continue
        username=candidate_header.get('username') if isinstance(candidate_header,dict) else None
        if _report_handle(username)==expected:
            matched=client
            header=candidate_header
            break
    if matched is None:
        raise RuntimeError(f'Nenhum perfil do Analytics nesta sessão corresponde a @{expected_handle.lstrip("@")} . Confira a conexão mLabs deste perfil.')

    report={
        'source':'mlabs-analytics','profileId':str(matched.get('profileId') or ''),
        'clientId':str(matched.get('id') or ''),'clientName':str(matched.get('name') or '')[:120],
        'handle':expected,'period':{'start':start_date,'end':end_date},
        'syncedAt':datetime.now().astimezone().isoformat(timespec='seconds'),
        'widgets':{'header-widget':header},'unavailableWidgets':[],
    }
    for widget in ANALYTICS_WIDGETS:
        if widget=='header-widget':
            continue
        try:
            payload=get_widget(str(matched['id']),widget)
        except RuntimeError:
            raise
        except Exception:
            payload=None
        if payload is None:
            report['unavailableWidgets'].append(widget)
        else:
            report['widgets'][widget]=payload

    # Best-times is a separate Analytics view and is not returned by every
    # account/plan. Try the known widget route, then preserve an honest
    # unavailable state rather than synthesizing times.
    for widget in ('best-times-widget','best-time-widget','best-times'):
        try:
            payload=get_widget(str(matched['id']),widget)
        except Exception:
            payload=None
        if payload is not None:
            report['widgets'][widget]=payload
            break
    else:
        report['unavailableWidgets'].append('best-times-widget')

    safe=_safe_report(report)
    if len(json.dumps(safe,ensure_ascii=False,separators=(',',':')).encode('utf-8'))>5_000_000:
        raise RuntimeError('O relatório retornado pela mLabs excedeu o tamanho seguro para salvar localmente.')
    return safe

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root',required=True)
    ap.add_argument('--account',required=True)
    ap.add_argument('--months',type=int,default=3)
    ap.add_argument('--cancel-file',default='')
    ap.add_argument('--analytics',action='store_true')
    ap.add_argument('--profile-handle',default='')
    ap.add_argument('--start-date',default='')
    ap.add_argument('--end-date',default='')
    args=ap.parse_args()

    root=Path(args.root).resolve()
    profile=root/'studio_mlabs'/('chrome_'+args.account)
    if not profile.is_dir():
        raise SystemExit(json.dumps({
            'ok':False,
            'error':'Sessão salva da mLabs não encontrada. Use Trocar acesso mLabs e valide o novo acesso para este perfil.',
        },ensure_ascii=False))

    chrome=next((p for p in CHROME_CANDIDATES if p.is_file()),None)
    if not chrome:
        raise SystemExit(json.dumps({'ok':False,'error':'Google Chrome não encontrado.'},ensure_ascii=False))

    months=max(1,min(6,args.months))
    with tempfile.TemporaryDirectory(prefix='wallace_mlabs_sync_') as td:
        clone=Path(td)
        copy_profile(profile,clone)
        with sync_playwright() as pw:
            context=pw.chromium.launch_persistent_context(
                str(clone),
                headless=True,
                executable_path=str(chrome),
                args=['--disable-extensions','--disable-gpu','--disable-background-networking'],
                extra_http_headers={'Accept-Version':'v1','Accept':'*/*'},
            )
            page=context.pages[0] if context.pages else context.new_page()
            try:
                if args.analytics:
                    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',args.start_date) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',args.end_date):
                        raise RuntimeError('Período do relatório inválido.')
                    start=datetime.strptime(args.start_date,'%Y-%m-%d').date()
                    end=datetime.strptime(args.end_date,'%Y-%m-%d').date()
                    if end<start or (end-start).days>365:
                        raise RuntimeError('Escolha um período de até 366 dias.')
                    payload=read_analytics_report(page,context,args.profile_handle,start.isoformat(),end.isoformat())
                    payload['ok']=True
                else:
                    cancel_path=Path(args.cancel_file) if args.cancel_file else None
                    def check_cancelled():
                        if cancel_path and cancel_path.exists():
                            raise SyncCancelled()
                    check_cancelled()
                    scanned,usage=read_schedule_api(page,months,cancel_check=check_cancelled)
                    keys=sorted(usage)
                    payload={
                        'ok':True,
                        'account':args.account,
                        'synced_at':datetime.now().isoformat(timespec='seconds'),
                        'months':scanned,
                        'start_day':keys[0] if keys else '',
                        'end_day':keys[-1] if keys else '',
                        'days':usage,
                    }
                # JSON goes through a Windows subprocess pipe on the Studio host;
                # escaping non-ASCII keeps it independent of the console codepage.
                print(json.dumps(payload,ensure_ascii=True))
            except SyncCancelled:
                print(json.dumps({'ok':False,'cancelled':True},ensure_ascii=True))
            finally:
                context.close()

if __name__=='__main__':
    main()
