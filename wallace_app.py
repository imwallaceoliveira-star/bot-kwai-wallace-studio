from __future__ import annotations

import csv
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import customtkinter as ctk
from wallace_ui import setup_style, build_ui
from wallace_covers import fetch_cover
from wallace_destination import DestinationDialog
from PIL import ImageTk
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from wallace_core import Cancelled, KwaiClient, Library, Video, download, extract_links, kwai_url, video_id

BASE = Path(__file__).resolve().parent
BG, PANEL, LINE, TEXT, MUTED, ORANGE, GREEN = '#0d1117', '#161d27', '#2b3747', '#eef2f7', '#9eacc0', '#ff925f', '#73ddbd'


def count(value):
    if value is None:
        return '—'
    if value >= 1000000:
        return f'{value/1000000:.1f} mi'
    if value >= 1000:
        return f'{value/1000:.1f} mil'
    return str(round(value))


class WallaceApp(ctk.CTk):
    def __init__(self, data_dir=BASE):
        # Extended Windows paths avoid Tcl 8.6 normalization failures in
        # redirected/restricted user directories, without copying runtime files.
        if os.name == 'nt':
            for variable, directory in [('TCL_LIBRARY', 'tcl' + tk.TclVersion.__str__()), ('TK_LIBRARY', 'tk' + tk.TkVersion.__str__())]:
                location = Path(sys.base_prefix) / 'tcl' / directory
                if location.is_dir() and variable not in os.environ:
                    os.environ[variable] = '//?/' + location.as_posix()
        super().__init__()
        self.title('Wallace App • Pulso Kwai')
        self.geometry('1460x960')
        self.minsize(1180, 820)
        self.configure(fg_color=BG)
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.library = Library(self.data_dir / 'wallace_library.sqlite3')
        self.settings_path = self.data_dir / 'wallace_settings.json'
        try:
            settings = json.loads(self.settings_path.read_text(encoding='utf-8'))
            if not isinstance(settings, dict):
                settings = {}
        except (OSError, ValueError):
            settings = {}
        self.niches = settings.get('nichos', ['receitas', 'humor', 'pets', 'curiosidades'])
        if not isinstance(self.niches, list) or not all(isinstance(n, str) for n in self.niches):
            self.niches = ['receitas', 'humor', 'pets']
        self.folder = tk.StringVar(value=str(settings.get('pasta', self.data_dir / 'downloads')))
        self.mode = tk.StringVar(value='Palavra-chave')
        self.query = tk.StringVar(value='')
        self.source_text = tk.StringVar(value='Biblioteca local • clique em Buscar vídeos para fazer uma consulta nova.')
        self.search_context = None
        self.next_cursor = None
        self.has_more = False
        self.search_seen = set()
        self.page_count = 0
        self.order = tk.StringVar(value='Mais visualizações')
        self.age = tk.StringVar(value='Qualquer data')
        self.min_views = tk.StringVar(value='0')
        self.text_filter = tk.StringVar()
        self.status = tk.StringVar(value='Pronto. Busque um tema ou cole o @ de um perfil.')
        self.summary = tk.StringVar(value='Sua biblioteca de vídeos reais')
        self.detail = tk.StringVar(value='Selecione um vídeo para ver o link e as informações.')
        self.events = queue.Queue()
        self.cover_images = {}
        self.cover_pending = set()
        self.cover_failed = set()
        self.cover_cancel = threading.Event()
        self.cancel = threading.Event()
        self.busy = False
        self.records = {v.id: v for v in self.library.load()}
        self.current = list(self.records.values())
        self.jobs = {}
        self._style()
        self._ui()
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.after(100, self.poll)
        self.render()
        self.set_busy(False)

    def _style(self):
        setup_style(self)

    def _ui(self):
        build_ui(self)

    def save_settings(self):
        temp = self.settings_path.with_suffix('.tmp')
        try:
            temp.write_text(json.dumps({'nichos': self.niches, 'pasta': self.folder.get()}, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(self.settings_path)
        except OSError as e:
            messagebox.showerror('Não foi possível salvar', str(e), parent=self)

    def save_niche(self):
        name = self.query_box.get().strip()
        if name and name not in self.niches:
            self.niches.append(name[:150])
            self.saved_terms.configure(values=self.niches)
            self.save_settings()
            self.status.set('Nicho salvo na lista de pesquisa.')

    def choose_folder(self):
        path = filedialog.askdirectory(parent=self, initialdir=self.folder.get(), title='Pasta para os vídeos')
        if path:
            self.folder.set(path)
            self.save_settings()

    def open_folder(self):
        try:
            path = Path(self.folder.get())
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(str(path))
        except OSError as e:
            messagebox.showerror('Pasta', str(e), parent=self)

    def start(self, task, message):
        if self.busy:
            self.status.set('Aguarde ou cancele a tarefa atual.')
            return False
        self.busy = True
        self.cancel.clear()
        self.status.set(message)
        self.set_busy(True)

        def run():
            try:
                task()
            except Cancelled:
                self.events.put(('status', 'Tarefa cancelada.'))
            except Exception as e:
                self.events.put(('error', str(e).split('?')[0][:500]))
            finally:
                self.events.put(('idle', None))
        threading.Thread(target=run, daemon=True).start()
        return True

    def set_busy(self, active):
        for button in (self.search_button, self.download_button, self.resolve_button, self.retry_button):
            button.configure(state='disabled' if active else 'normal')
        self.cancel_button.configure(state='normal' if active else 'disabled')
        self.load_more_button.configure(state='normal' if not active and self.has_more else 'disabled')

    def search(self):
        query, mode = self.query_box.get().strip(), self.mode.get()
        if not query:
            self.status.set('Digite um tema ou nome de famoso. Para uma conta, use o @ no modo Perfil.')
            return
        self.request_page(query, mode, None, False)

    def load_more(self):
        if self.search_context and self.has_more and not self.busy:
            self.request_page(*self.search_context, self.next_cursor, True)

    def request_page(self, query, mode, cursor, append):
        def task():
            client = KwaiClient(self.cancel)
            try:
                result = client.search_page(query, mode, cursor, count=20)
                client.check()
                self.library.save(result.videos)
                self.events.put(('search_page', (query, mode, result, append)))
            finally:
                client.session.close()
        self.start(task, ('Buscando a próxima página' if append else 'Nova consulta ao Kwai') + ' · ' + query + '…')

    def reset_filters(self):
        self.text_filter.set('')
        self.min_views.set('0')
        self.age.set('Qualquer data')
        self.render()

    def use_saved_term(self, term):
        if term not in self.niches:
            return
        self.query_box.delete(0, 'end')
        self.query_box.insert(0, term)
        self.tabs.select(0)
        self.query_box.focus_set()

    def resolve_links(self):
        links = extract_links(self.link_text.get('1.0', 'end'))
        if not links:
            self.status.set('Nenhum link válido do Kwai encontrado.')
            return
        if len(links) > 200:
            self.status.set('Cole no máximo 200 links por vez.')
            return
        def task():
            records, failures = [], []
            client = KwaiClient(self.cancel)
            try:
                for i, link in enumerate(links):
                    client.check()
                    self.events.put(('status', f'Verificando link {i + 1}/{len(links)}…'))
                    try:
                        records.append(client.resolve(link))
                    except Cancelled:
                        raise
                    except Exception as e:
                        failures.append(f'{link}: {str(e).split("?")[0][:180]}')
                self.library.save(records)
                self.events.put(('records', records))
                self.events.put(('status', f'{len(records)} vídeos carregados; {len(failures)} links indisponíveis.'))
                if failures:
                    self.events.put(('error', '\n'.join(failures[:8])))
            finally:
                client.session.close()
        self.start(task, 'Verificando os links…')

    def show_library(self):
        self.current = list(self.records.values())
        self.search_context = None
        self.has_more = False
        self.source_text.set('Biblioteca local • registros guardados, não uma nova consulta.')
        self.tabs.select(0)
        self.render()
        self.set_busy(self.busy)
        self.status.set('Biblioteca local. As métricas refletem a última coleta; pesquise novamente para atualizar.')

    def filtered(self):
        text = self.text_filter.get().casefold().strip()
        try:
            minimum = max(0, int(self.min_views.get() or 0))
        except ValueError:
            minimum = 0
        days = {'Últimas 24h': 1, 'Últimos 7 dias': 7, 'Últimos 30 dias': 30}.get(self.age.get())
        records = [v for v in self.current if (not text or text in (v.title + ' ' + v.author).casefold()) and (not minimum or (v.views is not None and v.views >= minimum)) and (not days or (v.published and time.time() - days * 86400 <= v.published <= time.time() + 300))]
        field = {'Mais visualizações': 'views', 'Mais recentes': 'published', 'Mais curtidas': 'likes', 'Crescimento/h': 'velocity'}[self.order.get()]
        return sorted(records, key=lambda v: getattr(v, field) if getattr(v, field) is not None else -1, reverse=True)

    def render(self):
        selected = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        records = self.filtered()
        for row_index, v in enumerate(records):
            date = datetime.fromtimestamp(v.published).strftime('%d/%m/%Y') if v.published else '—'
            title = v.title.replace('\n', ' ').strip()
            if not title.strip('.… '):
                title = 'Vídeo sem legenda · ' + v.id[-8:]
            self.tree.insert('', 'end', iid=v.id, image=self.cover_images.get(tuple(v.covers), ''), text='' if tuple(v.covers) in self.cover_images else 'Sem capa' if not v.covers else '…', tags=('odd' if row_index % 2 else 'even',), values=(title[:150], '@' + v.author, count(v.views), count(v.likes), date, count(v.velocity)))
        keep = [v.id for v in records if v.id in selected]
        if keep:
            self.tree.selection_set(keep)
        self.summary.set(f'{len(records)} exibidos de {len(self.current)} carregados • {len(self.records)} na biblioteca • Ctrl/clique para selecionar vários')
        self.stat_labels[0].configure(text=str(len(self.current)))
        self.stat_labels[1].configure(text=str(len(records)))
        self.stat_labels[2].configure(text=str(len(keep)))

    def select(self, _=None):
        ids = self.tree.selection()
        self.stat_labels[2].configure(text=str(len(ids)))
        if not ids:
            self.detail.set('Selecione um vídeo para ver o link. Duplo clique abre no Kwai.')
        if ids:
            v = self.records[ids[0]]
            self.detail.set(f'{len(ids)} selecionado(s) • Comentários: {count(v.comments)} • Compartilhamentos: {count(v.shares)}\n{v.url}')

    def select_all(self):
        self.tree.selection_set(self.tree.get_children())
        return 'break'

    def open_video(self):
        ids = self.tree.selection()
        if ids:
            webbrowser.open(kwai_url(self.records[ids[0]].url))

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.csv', initialfile='wallace-videos.csv', filetypes=[('CSV', '*.csv')])
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8-sig', newline='') as f:
                writer = csv.writer(f, delimiter=';')
                writer.writerow(['id', 'titulo', 'perfil', 'url', 'views', 'curtidas', 'comentarios', 'compartilhamentos', 'publicado', 'views_por_hora'])
                for v in self.filtered():
                    # Prevent spreadsheet formulas in titles/usernames from external pages.
                    safe = lambda s: "'" + s if str(s).startswith(('=', '+', '-', '@')) else s
                    writer.writerow([v.id, safe(v.title), safe(v.author), v.url, v.views, v.likes, v.comments, v.shares, datetime.fromtimestamp(v.published).isoformat() if v.published else '', v.velocity])
            self.status.set('CSV exportado.')
        except OSError as e:
            messagebox.showerror('Exportação', str(e), parent=self)

    def download_selected(self):
        selected = [self.records[x] for x in self.tree.selection()]
        if not selected:
            self.status.set('Selecione os vídeos que deseja baixar.')
            return
        self.start_downloads(selected)

    def start_downloads(self, records, folder=None):
        if self.busy:
            return
        if folder is None:
            authors = {v.author for v in records if v.author}
            suggested = self.search_context[0] if self.search_context else ('@' + next(iter(authors)).lstrip('@') if len(authors) == 1 else '')
            dialog = DestinationDialog(self, len(records), suggested)
            self.wait_window(dialog)
            folder = dialog.result
            if folder is None:
                return
        self.batch_folder = folder
        self.jobs = {v.id: {'video': v, 'status': 'Na fila'} for v in records}
        self.jobs_tree.delete(*self.jobs_tree.get_children())
        for v in records:
            self.jobs_tree.insert('', 'end', iid=v.id, values=(v.title[:120], 'Na fila', '—'))
        self.progress.configure(value=0, maximum=len(records))
        self.tabs.select(self.download_tab)

        def task():
            def one(v):
                self.events.put(('job', (v.id, 'Baixando', '')))
                last = [0.0]
                def progress(done, total):
                    if time.monotonic() - last[0] > .25 or done == total:
                        last[0] = time.monotonic()
                        amount = f'{done / 1048576:.1f} MB' + (f' / {total / 1048576:.1f} MB' if total else '')
                        self.events.put(('job', (v.id, 'Baixando', amount)))
                try:
                    path, state = download(v, folder, self.library, self.cancel, progress)
                    return v.id, state, str(path)
                except Cancelled:
                    return v.id, 'Cancelado', ''
                except Exception as e:
                    return v.id, 'Falhou', str(e).split('?')[0][:180]
            done = 0
            with ThreadPoolExecutor(max_workers=3) as pool:
                futures = [pool.submit(one, v) for v in records]
                for future in as_completed(futures):
                    result = future.result()
                    done += 1
                    self.events.put(('finished', result))
                    self.events.put(('progress', done))
            self.events.put(('status', f'Lote encerrado: {done} item(ns) processado(s). Confira os resultados na fila.'))
        self.start(task, 'Baixando para ' + str(folder))

    def retry(self):
        failed = [j['video'] for j in self.jobs.values() if j['status'] in ('Falhou', 'Cancelado')]
        if failed:
            self.start_downloads(failed, self.batch_folder)
        else:
            self.status.set('Não há falhas ou cancelamentos para repetir.')

    def cancel_task(self):
        self.cancel.set()
        self.cancel_button.configure(state='disabled')
        self.status.set('Cancelando… uma solicitação de rede em andamento pode levar até o timeout para terminar.')

    def poll(self):
        for _ in range(200):
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == 'cover':
                key, picture = value
                self.cover_pending.discard(key)
                if picture is None:
                    self.cover_failed.add(key)
                else:
                    self.cover_images[key] = ImageTk.PhotoImage(picture, master=self)
                for vid in self.tree.get_children():
                    if tuple(self.records[vid].covers) == key:
                        self.tree.item(vid, image=self.cover_images.get(key, ''), text='' if picture is not None else 'Sem capa')
            elif event == 'status':
                self.status.set(value)
            elif event == 'error':
                self.status.set(value.split('\n')[0])
                messagebox.showwarning('Wallace App', value, parent=self)
            elif event == 'idle':
                self.busy = False
                self.set_busy(False)
            elif event == 'records':
                self.search_context = None
                self.has_more = False
                self.source_text.set('Links importados • conferidos no Kwai às ' + datetime.now().strftime('%H:%M:%S'))
                for v in value:
                    self.records[v.id] = v
                self.current = value
                self.tabs.select(0)
                self.render()
            elif event == 'search_page':
                query, mode, page, append = value
                previous_ids = {v.id for v in self.current} if append else set()
                fresh = [v for v in page.videos if v.id not in previous_ids]
                for v in page.videos:
                    self.records[v.id] = v
                if append:
                    combined = {v.id: v for v in self.current}
                    combined.update({v.id: v for v in page.videos})
                    self.current = list(combined.values())
                    self.page_count += 1
                else:
                    self.current = list({v.id: v for v in page.videos}.values())
                    self.page_count = 1
                    self.reset_filters()
                self.search_context = (query, mode)
                self.next_cursor = page.cursor
                self.has_more = page.has_more and bool(fresh)
                self.source_text.set(f'Consulta real: {query}  •  {mode}  •  {datetime.now():%d/%m %H:%M:%S}  •  {self.page_count} página(s)')
                self.tabs.select(0)
                self.render()
                if not self.has_more:
                    self.status.set(f'{len(self.current)} vídeos carregados. O Kwai encerrou a lista ou não retornou IDs novos nesta página.')
                else:
                    self.status.set(f'{len(fresh)} novos vídeos. Use Carregar mais para ampliar a consulta; os filtros atuam apenas nos vídeos já carregados.')
            elif event == 'job':
                vid, state, progress = value
                if self.jobs_tree.exists(vid):
                    self.jobs_tree.set(vid, 'state', state)
                    self.jobs_tree.set(vid, 'progress', progress)
            elif event == 'finished':
                vid, state, info = value
                self.jobs[vid]['status'] = state
                self.jobs[vid]['info'] = info
                self.jobs_tree.set(vid, 'state', state + (': ' + info if state == 'Falhou' else ''))
            elif event == 'progress':
                self.progress.configure(value=value)
        self.load_visible_covers()
        self.after(100, self.poll)

    def load_visible_covers(self):
        # Only visible rows trigger work; at most four background requests.
        for vid in self.tree.get_children():
            if len(self.cover_pending) >= 4:
                break
            if not self.tree.bbox(vid):
                continue
            key = tuple(self.records[vid].covers)
            if not key or key in self.cover_images or key in self.cover_pending or key in self.cover_failed:
                continue
            self.cover_pending.add(key)
            def run(urls=key):
                picture = fetch_cover(urls, self.cover_cancel)
                self.events.put(('cover', (urls, picture)))
            threading.Thread(target=run, daemon=True).start()

    def destroy(self):
        self.cover_cancel.set()
        super().destroy()

    def close(self):
        if self.busy:
            if messagebox.askyesno('Tarefa em andamento', 'Cancelar e fechar quando a tarefa terminar?', parent=self):
                self.cancel_task()
                self.after(250, self.wait_close)
            return
        self.save_settings()
        self.destroy()

    def wait_close(self):
        if self.busy:
            self.after(250, self.wait_close)
        else:
            self.close()


if __name__ == '__main__':
    WallaceApp().mainloop()
