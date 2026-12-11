"""Modern desktop shell. Data and actions live in wallace_app.py."""
import tkinter as tk
from tkinter import ttk
import customtkinter as ctk

BG = '#0B1017'
RAIL = '#101721'
PANEL = '#151E2B'
INPUT = '#0F1722'
LINE = '#293749'
TEXT = '#EFF4FA'
MUTED = '#9CACC1'
ORANGE = '#FF965F'


def label(parent, text='', size=14, color=TEXT, bold=False, **kwargs):
    return ctk.CTkLabel(parent, text=text, text_color=color, font=ctk.CTkFont('Segoe UI', size, weight='bold' if bold else 'normal'), **kwargs)


def button(parent, text, command, primary=False, **kwargs):
    return ctk.CTkButton(parent, text=text, command=command, height=42, corner_radius=10,
                         fg_color=ORANGE if primary else '#243247', hover_color='#FFB182' if primary else '#334761',
                         text_color='#26170D' if primary else TEXT, font=ctk.CTkFont('Segoe UI', 14, weight='bold'), **kwargs)


def setup_style(app):
    ctk.set_appearance_mode('dark')
    ctk.set_default_color_theme('dark-blue')
    s = ttk.Style(app)
    s.theme_use('clam')
    s.configure('TFrame', background=BG)
    s.configure('TNotebook', background=BG, borderwidth=0, tabmargins=0)
    s.layout('TNotebook.Tab', [])
    s.configure('Treeview', background=PANEL, fieldbackground=PANEL, foreground=TEXT,
                rowheight=58, font=('Segoe UI', 11), borderwidth=0, bordercolor=PANEL)
    s.configure('Treeview.Heading', background='#1C2939', foreground=MUTED,
                font=('Segoe UI', 10, 'bold'), padding=(12, 14), borderwidth=0, relief='flat')
    s.map('Treeview', background=[('selected', '#334D65')], foreground=[('selected', '#FFFFFF')])
    s.map('Treeview.Heading', background=[('active', '#26384F')])
    s.configure('Horizontal.TProgressbar', background=ORANGE, troughcolor=LINE, borderwidth=0)


def build_ui(app):
    app.configure(fg_color=BG)
    app.grid_columnconfigure(1, weight=1)
    app.grid_rowconfigure(0, weight=1)
    rail = ctk.CTkFrame(app, width=210, corner_radius=0, fg_color=RAIL)
    rail.grid(row=0, column=0, sticky='nsew')
    rail.grid_propagate(False)
    rail.grid_rowconfigure(8, weight=1)
    brand = ctk.CTkFrame(rail, fg_color='transparent')
    brand.grid(row=0, column=0, padx=22, pady=(28, 28), sticky='ew')
    label(brand, 'W', 23, '#26170D', True, width=42, height=42, fg_color=ORANGE, corner_radius=12).pack(side='left')
    label(brand, 'wallace\nSTUDIO', 16, TEXT, True, justify='left').pack(side='left', padx=10)
    label(rail, 'SEU ESPAÇO', 11, MUTED, True).grid(row=1, column=0, padx=24, pady=(0, 12), sticky='w')
    app.nav_buttons = []

    body = ctk.CTkFrame(app, fg_color=BG, corner_radius=0)
    body.grid(row=0, column=1, sticky='nsew', padx=28, pady=(25, 16))
    body.grid_columnconfigure(0, weight=1)
    body.grid_rowconfigure(2, weight=1)
    head = ctk.CTkFrame(body, fg_color='transparent')
    head.grid(row=0, column=0, sticky='ew', pady=(0, 20))
    label(head, 'Radar de conteúdo', 29, TEXT, True).pack(side='left')
    label(head, 'KWAI  /  USO PESSOAL', 12, ORANGE, True, fg_color='#28231F', corner_radius=8, height=32, padx=14).pack(side='right')
    app.page_subtitle = label(body, 'Pesquise um tema, um famoso ou o @ de um perfil.', 14, MUTED)
    app.page_subtitle.grid(row=1, column=0, sticky='w', pady=(0, 18))
    app.tabs = ttk.Notebook(body)
    app.tabs.grid(row=2, column=0, sticky='nsew')
    radar, links, downloads, settings = [ctk.CTkFrame(app.tabs, fg_color=BG, corner_radius=0) for _ in range(4)]
    for frame, name in zip((radar, links, downloads, settings), ('Explorar', 'Importar links', 'Downloads', 'Preferências')):
        app.tabs.add(frame, text=name)
    app.download_tab = downloads
    names = ['Explorar', 'Importar links', 'Downloads', 'Preferências']
    for index, name in enumerate(names):
        b = ctk.CTkButton(rail, text=name, command=lambda i=index: app.tabs.select(i), width=170, height=45, anchor='w', corner_radius=10, fg_color='transparent', hover_color='#233146', font=ctk.CTkFont('Segoe UI', 15), text_color=MUTED)
        b.grid(row=index + 2, column=0, padx=20, pady=4)
        app.nav_buttons.append(b)
    def highlight(_=None):
        selected = app.tabs.index(app.tabs.select())
        for i, b in enumerate(app.nav_buttons):
            b.configure(fg_color='#293246' if i == selected else 'transparent', text_color=ORANGE if i == selected else MUTED)
    app.tabs.bind('<<NotebookTabChanged>>', highlight)
    label(rail, 'SEM ASSINATURA', 11, ORANGE, True).grid(row=9, column=0, padx=24, sticky='w')
    label(rail, 'Coleta pública do Kwai.\nArquivos no seu PC.', 12, MUTED, justify='left').grid(row=10, column=0, padx=24, pady=(7, 24), sticky='w')

    radar.grid_columnconfigure(0, weight=1)
    radar.grid_rowconfigure(3, weight=1)
    search = ctk.CTkFrame(radar, fg_color=PANEL, corner_radius=14)
    search.grid(row=0, column=0, sticky='ew', pady=(0, 16))
    search.grid_columnconfigure(0, weight=1)
    search_top = ctk.CTkFrame(search, fg_color='transparent')
    search_top.grid(row=0, column=0, sticky='ew', padx=18, pady=(15, 10))
    label(search_top, 'O que você quer encontrar?', 16, TEXT, True).pack(side='left')
    app.mode_control = ctk.CTkSegmentedButton(search_top, values=['Palavra-chave', 'Perfil'], variable=app.mode,
                                            selected_color='#334A62', selected_hover_color='#3F5B77', fg_color=INPUT,
                                            unselected_color=INPUT, unselected_hover_color='#24364B', height=32)
    app.mode_control.pack(side='right')
    inputs = ctk.CTkFrame(search, fg_color='transparent')
    inputs.grid(row=1, column=0, sticky='ew', padx=18, pady=(0, 10))
    inputs.grid_columnconfigure(0, weight=1)
    app.query_box = ctk.CTkEntry(inputs, placeholder_text='Digite: Neymar, Anitta, receitas… ou @perfil no modo Perfil', height=48,
                               fg_color=INPUT, border_color=LINE, corner_radius=10, font=ctk.CTkFont('Segoe UI', 16))
    app.query_box.grid(row=0, column=0, sticky='ew', padx=(0, 10))
    app.query_box.bind('<Return>', lambda _: app.search())
    app.search_button = button(inputs, 'Buscar vídeos', app.search, True, width=155)
    app.search_button.grid(row=0, column=1)
    bottom_search = ctk.CTkFrame(search, fg_color='transparent')
    bottom_search.grid(row=2, column=0, sticky='ew', padx=18, pady=(0, 14))
    label(bottom_search, 'Nome de famoso busca vídeos sobre ele. Perfil exige o @ exato.', 12, MUTED).pack(side='left')
    button(bottom_search, '+ Salvar termo', app.save_niche, width=125).pack(side='right')

    metrics = ctk.CTkFrame(radar, fg_color='transparent')
    metrics.grid(row=1, column=0, sticky='ew', pady=(0, 16))
    app.stat_labels = []
    for i, title in enumerate(('NESTA CONSULTA', 'APÓS OS FILTROS', 'SELECIONADOS')):
        metrics.grid_columnconfigure(i, weight=1)
        card = ctk.CTkFrame(metrics, fg_color=PANEL, corner_radius=12)
        card.grid(row=0, column=i, sticky='ew', padx=(0 if i == 0 else 6, 0 if i == 2 else 6))
        label(card, title, 11, MUTED, True).pack(anchor='w', padx=16, pady=(12, 0))
        value = label(card, '0', 25, ORANGE if i == 2 else TEXT, True)
        value.pack(anchor='w', padx=16, pady=(0, 10))
        app.stat_labels.append(value)
    filters = ctk.CTkFrame(radar, fg_color='transparent')
    filters.grid(row=2, column=0, sticky='ew', pady=(0, 12))
    filters.grid_columnconfigure(0, weight=1)
    local_filter = ctk.CTkEntry(filters, textvariable=app.text_filter, height=38, fg_color=INPUT, border_color=LINE, width=175)
    local_filter.grid(row=0, column=0, sticky='ew', padx=(0, 8))
    local_filter.bind('<KeyRelease>', lambda _: app.render())
    for i, (variable, values, width) in enumerate([(app.order, ['Mais visualizações', 'Mais recentes', 'Mais curtidas', 'Crescimento/h'], 160), (app.age, ['Qualquer data', 'Últimas 24h', 'Últimos 7 dias', 'Últimos 30 dias'], 155)]):
        ctk.CTkOptionMenu(filters, variable=variable, values=values, command=lambda _: app.render(), width=width, height=38, fg_color='#243247', button_color='#2C3D54', button_hover_color='#3C5270').grid(row=0, column=i+1, padx=(0, 8))
    label(filters, 'Views mín.', 12, MUTED).grid(row=0, column=3, padx=(0, 5))
    minimum = ctk.CTkEntry(filters, textvariable=app.min_views, width=72, height=38, fg_color=INPUT, border_color=LINE)
    minimum.grid(row=0, column=4)
    minimum.bind('<KeyRelease>', lambda _: app.render())
    button(filters, 'Limpar filtros', app.reset_filters, width=110).grid(row=0, column=5, padx=(8, 0))
    app.source_label = label(filters, '', 12, MUTED, textvariable=app.source_text)
    app.source_label.grid(row=1, column=0, columnspan=6, sticky='w', pady=(10, 0))

    table_panel = ctk.CTkFrame(radar, fg_color=PANEL, corner_radius=12)
    table_panel.grid(row=3, column=0, sticky='nsew')
    table_panel.grid_columnconfigure(0, weight=1)
    table_panel.grid_rowconfigure(0, weight=1)
    ttk.Style(app).configure('Videos.Treeview', rowheight=112)
    app.tree = ttk.Treeview(table_panel, style='Videos.Treeview', columns=('title', 'author', 'views', 'likes', 'date', 'speed'), show='tree headings', selectmode='extended')
    app.tree.heading('#0', text='CAPA')
    app.tree.column('#0', width=104, minwidth=104, stretch=False, anchor='center')
    for name, title, width in [('title', 'VÍDEO', 310), ('author', 'PERFIL', 150), ('views', 'VIEWS', 82), ('likes', 'CURTIDAS', 82), ('date', 'PUBLICADO', 100), ('speed', 'VIEWS/H', 90)]:
        app.tree.heading(name, text=title)
        app.tree.column(name, width=width, minwidth=75, stretch=name == 'title', anchor='w' if name in ('title', 'author') else 'center')
    app.tree.tag_configure('even', background=PANEL)
    app.tree.tag_configure('odd', background='#192433')
    app.tree.grid(row=0, column=0, sticky='nsew', padx=(2, 0), pady=(2, 0))
    sy = ctk.CTkScrollbar(table_panel, command=app.tree.yview, button_color='#3B4E66')
    sy.grid(row=0, column=1, sticky='ns')
    sx = ctk.CTkScrollbar(table_panel, orientation='horizontal', command=app.tree.xview)
    sx.grid(row=1, column=0, sticky='ew')
    app.tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
    app.tree.bind('<<TreeviewSelect>>', app.select)
    app.tree.bind('<Double-1>', lambda _: app.open_video())
    app.tree.bind('<Control-a>', lambda _: app.select_all())
    label(radar, '', 12, MUTED, textvariable=app.summary, anchor='w').grid(row=4, column=0, sticky='ew', pady=(8, 0))
    label(radar, '', 12, MUTED, textvariable=app.detail, anchor='w', wraplength=950, justify='left').grid(row=5, column=0, sticky='ew', pady=(3, 8))
    controls = ctk.CTkFrame(radar, fg_color='transparent')
    controls.grid(row=6, column=0, sticky='ew')
    button(controls, 'Selecionar todos', app.select_all, width=130).pack(side='left')
    button(controls, 'Ver no Kwai', app.open_video, width=110).pack(side='left', padx=8)
    app.load_more_button = button(controls, 'Carregar mais', app.load_more, width=125)
    app.load_more_button.pack(side='left')
    app.download_button = button(controls, 'Baixar selecionados', app.download_selected, True, width=165)
    app.download_button.pack(side='right')

    label(links, 'Se você já tem o link, comece por aqui.', 23, TEXT, True).pack(anchor='w', pady=(8, 6))
    label(links, 'Cole URLs ou mensagens de compartilhamento. O app identifica cada vídeo pelo ID.', 14, MUTED).pack(anchor='w')
    app.link_text = ctk.CTkTextbox(links, fg_color=PANEL, border_color=LINE, border_width=1, corner_radius=12, font=ctk.CTkFont('Segoe UI', 15), wrap='word')
    app.link_text.pack(fill='both', expand=True, pady=20)
    app.resolve_button = button(links, 'Carregar vídeos no radar', app.resolve_links, True, width=225)
    app.resolve_button.pack(side='left')
    button(links, 'Limpar', lambda: app.link_text.delete('1.0', 'end'), width=95).pack(side='left', padx=10)

    label(downloads, 'Seus downloads', 23, TEXT, True).pack(anchor='w', pady=(8, 6))
    label(downloads, 'Até 3 transferências simultâneas. Arquivos íntegros ficam salvos no seu computador.', 14, MUTED).pack(anchor='w', pady=(0, 18))
    job_frame = ctk.CTkFrame(downloads, fg_color=PANEL)
    job_frame.pack(fill='both', expand=True)
    app.jobs_tree = ttk.Treeview(job_frame, columns=('title', 'state', 'progress'), show='headings')
    for key, title, width in [('title', 'VÍDEO', 380), ('state', 'SITUAÇÃO', 330), ('progress', 'TRANSFERIDO', 155)]:
        app.jobs_tree.heading(key, text=title)
        app.jobs_tree.column(key, width=width)
    scroll = ctk.CTkScrollbar(job_frame, command=app.jobs_tree.yview)
    scroll.pack(side='right', fill='y')
    app.jobs_tree.configure(yscrollcommand=scroll.set)
    app.jobs_tree.pack(fill='both', expand=True)
    app.progress = ttk.Progressbar(downloads, mode='determinate')
    app.progress.pack(fill='x', pady=16)
    app.retry_button = button(downloads, 'Tentar falhas novamente', app.retry, width=200)
    app.retry_button.pack(side='left')
    button(downloads, 'Abrir pasta', app.open_folder, width=130).pack(side='right')

    prefs = ctk.CTkScrollableFrame(settings, fg_color=BG)
    prefs.pack(fill='both', expand=True)
    label(prefs, 'Do seu jeito', 24, TEXT, True).pack(anchor='w', pady=(8, 18))
    panel = ctk.CTkFrame(prefs, fg_color=PANEL, corner_radius=14)
    panel.pack(fill='x', pady=(0, 16))
    label(panel, 'Pasta de downloads', 17, TEXT, True).pack(anchor='w', padx=20, pady=(18, 8))
    label(panel, '', 13, MUTED, textvariable=app.folder, wraplength=780, anchor='w').pack(anchor='w', padx=20)
    button(panel, 'Escolher pasta', app.choose_folder, width=155).pack(anchor='w', padx=20, pady=(12, 20))
    panel = ctk.CTkFrame(prefs, fg_color=PANEL, corner_radius=14)
    panel.pack(fill='x', pady=(0, 16))
    label(panel, 'Biblioteca e termos salvos', 17, TEXT, True).pack(anchor='w', padx=20, pady=(18, 8))
    label(panel, 'Biblioteca é o histórico local. Uma nova busca consulta o Kwai novamente.', 13, MUTED).pack(anchor='w', padx=20)
    actions = ctk.CTkFrame(panel, fg_color='transparent')
    actions.pack(fill='x', padx=20, pady=15)
    button(actions, 'Ver biblioteca', app.show_library, width=145).pack(side='left')
    button(actions, 'Exportar lista CSV', app.export, width=160).pack(side='left', padx=10)
    app.saved_terms = ctk.CTkOptionMenu(panel, values=app.niches or ['Nenhum termo salvo'], command=app.use_saved_term, width=260, fg_color='#243247', button_color='#2C3D54')
    app.saved_terms.pack(anchor='w', padx=20, pady=(0, 20))
    panel = ctk.CTkFrame(prefs, fg_color=PANEL, corner_radius=14)
    panel.pack(fill='x', pady=(0, 16))
    label(panel, 'Sobre os resultados', 17, TEXT, True).pack(anchor='w', padx=20, pady=(18, 8))
    info = ('Os resultados e as métricas vêm do Kwai. Podem se repetir entre consultas e incluir vídeos antigos.\n\n'
            'Carregar mais acumula páginas sem duplicar IDs. Não há teto fixo de vídeos na consulta; o Kwai pode encerrar, limitar ou repetir a resposta.\n\n'
            'Buscar um famoso encontra vídeos relacionados ao nome, não verifica qual é a conta oficial. Para uma conta específica, use o @ no modo Perfil.\n\n'
            'Crescimento/h exige duas coletas separadas por pelo menos um minuto. Dados ausentes aparecem como —.')
    label(panel, info, 14, MUTED, justify='left', wraplength=780).pack(anchor='w', padx=20, pady=(0, 20))
    footer = ctk.CTkFrame(body, fg_color='transparent')
    footer.grid(row=3, column=0, sticky='ew', pady=(14, 0))
    footer.grid_columnconfigure(0, weight=1)
    label(footer, '', 12, MUTED, textvariable=app.status, wraplength=800, anchor='w', justify='left').grid(row=0, column=0, sticky='ew')
    app.cancel_button = button(footer, 'Cancelar tarefa', app.cancel_task, width=140)
    app.cancel_button.grid(row=0, column=1, padx=(12, 0))
    app.cancel_button.configure(state='disabled')
    highlight()
