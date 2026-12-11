"""On-demand niche comparisons using the existing public Kwai collector."""
import threading
import time
import statistics
from flask import jsonify, request
from wallace_core import KwaiClient, Cancelled


def summarize(videos, threshold, now=None):
    now = time.time() if now is None else now
    views = [v.views for v in videos if v.views is not None]
    rates = [(v.likes + v.comments) / v.views * 100 for v in videos
             if v.views and v.likes is not None and v.comments is not None]
    dated = [v for v in videos if v.published and v.published <= now]
    return dict(count=len(videos), measured=len(views),
                median=statistics.median(views) if views else None,
                strong=sum(n >= threshold for n in views),
                share=100 * sum(n >= threshold for n in views) / len(views) if views else None,
                engagement=statistics.median(rates) if rates else None,
                engagement_count=len(rates), dated=len(dated),
                recent=sum(now - v.published <= 7 * 86400 for v in dated),
                authors=len({v.author for v in videos if v.author}))


class Scanner:
    def __init__(self):
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.busy = False
        self.rows = []
        self.status = 'Pronto para comparar nichos.'

    def state(self):
        with self.lock:
            return dict(busy=self.busy, rows=[dict(r) for r in self.rows], status=self.status)

    def run(self, data):
        terms = data.get('terms')
        if not isinstance(terms, list) or not 1 <= len(terms) <= 10 or any(not isinstance(t, str) or not t.strip() or len(t) > 120 for t in terms):
            raise ValueError('Informe de 1 a 10 temas, um por linha.')
        terms = list(dict.fromkeys(t.strip() for t in terms))
        pages = int(data.get('pages', 2))
        threshold = int(data.get('threshold', 10000))
        if pages not in (1, 2, 3, 5) or not 1 <= threshold <= 1000000000:
            raise ValueError('Confira páginas e mínimo de visualizações.')
        with self.lock:
            if self.busy:
                raise ValueError('Uma análise já está em andamento.')
            self.busy = True
            self.cancel.clear()
            self.rows = [dict(term=t, state='Aguardando', videos=[], **summarize([], threshold)) for t in terms]
            self.status = 'Consultando páginas públicas do Kwai…'
        threading.Thread(target=self.work, args=(pages, threshold), daemon=True).start()

    def work(self, pages, threshold):
        client = None
        try:
            client = KwaiClient(self.cancel)
            for row in self.rows:
                if self.cancel.is_set():
                    raise Cancelled()
                found = {}
                with self.lock:
                    row['state'] = 'Pesquisando'
                cursor = None
                try:
                    for _ in range(pages):
                        if self.cancel.is_set():
                            raise Cancelled()
                        page = client.search_page(row['term'], 'Palavra-chave', cursor, 20)
                        fresh = [v for v in page.videos if v.id not in found]
                        found.update({v.id: v for v in fresh})
                        with self.lock:
                            row.update(summarize(list(found.values()), threshold))
                            row['videos'] = [dict(id=v.id, title=v.title, author=v.author, url=v.url, views=v.views)
                                             for v in sorted(found.values(), key=lambda v: v.views or 0, reverse=True)]
                        if not fresh or not page.has_more or page.cursor == cursor:
                            break
                        cursor = page.cursor
                        if self.cancel.wait(.4):
                            raise Cancelled()
                    with self.lock:
                        row['state'] = 'Concluído'
                except Cancelled:
                    raise
                except Exception as exc:
                    with self.lock:
                        row.update(state='Falha parcial' if found else 'Falha', error=str(exc))
            with self.lock:
                self.status = 'Análise encerrada. Compare as amostras abaixo.'
        except Cancelled:
            with self.lock:
                self.status = 'Análise interrompida. Resultados parciais preservados.'
        except Exception as exc:
            with self.lock:
                self.status = str(exc)
        finally:
            if client:
                client.session.close()
            with self.lock:
                for row in self.rows:
                    if row['state'] in ('Aguardando', 'Pesquisando'):
                        row['state'] = 'Interrompido'
                self.busy = False


def register_scanner(app, studio):
    scanner = Scanner()
    studio.scanner = scanner

    @app.get('/api/scanner/state')
    def scanner_state():
        return jsonify(scanner.state())

    @app.post('/api/scanner/<action>')
    def scanner_action(action):
        if action == 'run':
            scanner.run(request.get_json(silent=True) or {})
        elif action == 'stop':
            scanner.cancel.set()
        elif action == 'clear':
            with scanner.lock:
                if scanner.busy:
                    raise ValueError('Interrompa a análise antes de limpar.')
                scanner.rows = []
                scanner.status = 'Scanner limpo.'
        else:
            return jsonify(error='Ação não encontrada.'), 404
        return jsonify(scanner.state())
