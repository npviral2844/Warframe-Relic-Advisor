"""Relic Advisor main window: Rewards, Relics, Collection, History, Data, Settings.
Pure Tkinter/ttk, dark theme, DPI aware. All data comes through the controller (`ctl`); nothing here touches the network."""
import datetime as dt
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import advisor, intel, providers, settings

BG, PANEL, PANEL2, EDGE = '#10141b', '#191f29', '#202836', '#303946'
TEXT, DIM, GOLD, AMBER, GREEN, RED, BLUE = '#f2f5fa', '#a7b3c5', '#ffcf77', '#e8a24c', '#6fdc9f', '#ff8f85', '#8fb8e0'
FONT = 'Segoe UI'
AVAIL = {'listed_drop': ('Available · listed relic drop', GREEN), 'resurgence': ('Prime Resurgence offer', GREEN),
         'permanent_program': ('Permanent · Prime Legends', GREEN), 'not_applicable': ('Not tradeable', DIM)}


def ago(iso_s, now=None):
    now = now or providers.now()
    a = providers.age_s(iso_s, now)
    if a is None: return 'unknown'
    a = max(0, a)
    return 'just now' if a < 90 else '%d min ago' % (a // 60) if a < 5400 else '%.0f h ago' % (a / 3600) if a < 172800 else '%.0f days ago' % (a / 86400)


def local_hm(iso_s):
    t = providers.parse_time(iso_s)
    return t.astimezone().strftime('%d %b %H:%M') if t else '—'


class MainWindow:
    def __init__(self, root, ctl):
        self.root, self.ctl = root, ctl
        self.last = None
        self.relic_cache = []
        self.detail_relic = None
        root.title('Relic Advisor')
        root.configure(bg=BG)
        root.minsize(1060, 700)
        self.theme()
        self.header()
        self.nb = ttk.Notebook(root, style='RA.TNotebook')
        self.nb.pack(fill='both', expand=True, padx=14, pady=(0, 12))
        self.pages = {}
        for name, builder in (('Rewards', self.build_rewards), ('Relics', self.build_relics), ('Collection', self.build_collection),
                              ('History', self.build_history), ('Data', self.build_data), ('Settings', self.build_settings)):
            f = tk.Frame(self.nb, bg=BG)
            self.nb.add(f, text='  %s  ' % name)
            self.pages[name] = f
            builder(f)
        self.nb.bind('<<NotebookTabChanged>>', self.tab_changed)
        self.show_result(None)

    # ---------- theme ----------
    def theme(self):
        st = ttk.Style(self.root)
        st.theme_use('clam')
        st.configure('.', background=BG, foreground=TEXT, font=(FONT, 10), fieldbackground=PANEL2, bordercolor=EDGE, lightcolor=EDGE, darkcolor=EDGE)
        st.configure('RA.TNotebook', background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
        st.configure('RA.TNotebook.Tab', background=PANEL, foreground=DIM, padding=(10, 7), borderwidth=0, font=(FONT, 10, 'bold'))
        st.map('RA.TNotebook.Tab', background=[('selected', PANEL2)], foreground=[('selected', GOLD)])
        st.configure('Treeview', background=PANEL, fieldbackground=PANEL, foreground=TEXT, rowheight=26, borderwidth=0, font=(FONT, 10))
        st.configure('Treeview.Heading', background=PANEL2, foreground=DIM, relief='flat', font=(FONT, 9, 'bold'), padding=(6, 5))
        st.map('Treeview', background=[('selected', '#34445a')], foreground=[('selected', TEXT)])
        st.map('Treeview.Heading', background=[('active', EDGE)])
        for c in ('TCombobox', 'TSpinbox', 'TEntry'):
            st.configure(c, fieldbackground=PANEL2, background=PANEL2, foreground=TEXT, arrowcolor=GOLD, insertcolor=TEXT, padding=5)
        st.map('TCombobox', fieldbackground=[('readonly', PANEL2)], foreground=[('readonly', TEXT)])
        st.configure('TButton', background=PANEL2, foreground=TEXT, padding=(14, 6), borderwidth=1)
        st.map('TButton', background=[('active', '#36465a'), ('disabled', PANEL)], foreground=[('disabled', '#6b7686')])
        st.configure('Gold.TButton', background=GOLD, foreground=BG, font=(FONT, 10, 'bold'))
        st.map('Gold.TButton', background=[('active', '#ffe0a6'), ('disabled', '#6b5c3c')])
        st.configure('TCheckbutton', background=BG, foreground=TEXT)
        st.map('TCheckbutton', background=[('active', BG)], indicatorbackground=[('selected', GOLD)])
        st.configure('TLabel', background=BG, foreground=TEXT)
        st.configure('Vertical.TScrollbar', background=PANEL2, troughcolor=BG, arrowcolor=DIM)
        self.root.option_add('*TCombobox*Listbox.background', PANEL2)
        self.root.option_add('*TCombobox*Listbox.foreground', TEXT)

    def label(self, parent, text='', size=10, color=TEXT, bold=False, bg=None, **kw):
        return tk.Label(parent, text=text, bg=bg or parent['bg'], fg=color, font=(FONT, size, 'bold' if bold else 'normal'), anchor=kw.pop('anchor', 'w'), justify=kw.pop('justify', 'left'), **kw)

    # ---------- header ----------
    def header(self):
        h = tk.Frame(self.root, bg=BG)
        h.pack(fill='x', padx=18, pady=(14, 8))
        self.label(h, 'Relic Advisor', 20, TEXT, True).pack(side='left')
        right = tk.Frame(h, bg=BG)
        right.pack(side='right')
        self.btn_capture = ttk.Button(right, text='Capture in 2 seconds', style='Gold.TButton', command=self.ctl.capture)
        self.btn_capture.pack(side='right', padx=(10, 0))
        self.btn_refresh = ttk.Button(right, text='Refresh data', command=self.ctl.refresh_now)
        self.btn_refresh.pack(side='right')
        mid = tk.Frame(h, bg=BG)
        mid.pack(side='left', padx=24)
        self.status_dot = tk.Label(mid, text='●', bg=BG, fg=DIM, font=(FONT, 12))
        self.status_dot.pack(side='left')
        self.status = self.label(mid, 'Starting…', 10, DIM)
        self.status.pack(side='left', padx=(4, 0))
        self.mode = self.label(h, '', 9, DIM)
        self.mode.pack(side='left')

    def set_status(self, text, level='dim'):
        self.status.config(text=text)
        self.status_dot.config(fg={'ok': GREEN, 'warn': AMBER, 'bad': RED, 'busy': BLUE}.get(level, DIM))

    def set_mode(self, text):
        self.mode.config(text=text)

    def set_busy(self, busy):
        self.btn_capture.config(text='Reading…' if busy else 'Capture in 2 seconds', state='disabled' if busy else 'normal')

    def set_refreshing(self, on):
        self.btn_refresh.config(state='disabled' if on else 'normal', text='Refreshing…' if on else 'Refresh data')

    def tab_changed(self, _=None):
        name = self.nb.tab(self.nb.select(), 'text').strip()
        {'Relics': self.refresh_relics, 'Collection': self.refresh_collection, 'History': self.refresh_history, 'Data': self.refresh_data}.get(name, lambda: None)()

    # ---------- rewards ----------
    def build_rewards(self, f):
        self.empty = tk.Frame(f, bg=BG)
        self.cards_row = tk.Frame(f, bg=BG)
        self.cards = []
        for i in range(4):
            c = {}
            fr = tk.Frame(self.cards_row, bg=PANEL, highlightthickness=2, highlightbackground=EDGE, width=252, height=396)
            fr.grid(row=0, column=i, padx=6, sticky='n')
            fr.pack_propagate(False)
            c['frame'] = fr
            c['take'] = ttk.Button(fr, text='I took this one', command=lambda s=i + 1: self.ctl.took(s))
            c['take'].pack(side='bottom', pady=10)
            top = tk.Frame(fr, bg=PANEL)
            top.pack(fill='x', padx=14, pady=(10, 0))
            c['slot'] = self.label(top, 'SLOT 0%d' % (i + 1), 9, DIM, True)
            c['slot'].pack(side='left')
            c['tags'] = tk.Frame(top, bg=PANEL)
            c['tags'].pack(side='right')
            c['name'] = self.label(fr, '', 12, TEXT, True, wraplength=216, height=2, anchor='nw')
            c['name'].pack(fill='x', padx=14, pady=(6, 2))
            row = tk.Frame(fr, bg=PANEL)
            row.pack(fill='x', padx=14)
            c['row'] = row
            c['plat'] = self.label(row, '', 24, TEXT, True)
            c['plat'].pack(side='left')
            c['platlbl'] = self.label(row, '', 10, DIM)
            c['platlbl'].pack(side='left', padx=(6, 0), pady=(10, 0))
            c['conf'] = self.label(fr, '', 9, DIM, wraplength=216)
            c['conf'].pack(fill='x', padx=14)
            c['duc'] = self.label(fr, '', 11, AMBER, True, wraplength=216)
            c['duc'].pack(fill='x', padx=14, pady=(8, 0))
            tk.Frame(fr, bg=EDGE, height=1).pack(fill='x', padx=14, pady=8)
            c['avail'] = self.label(fr, '', 10, DIM, wraplength=216)
            c['avail'].pack(fill='x', padx=14)
            c['own'] = self.label(fr, '', 10, DIM, wraplength=216)
            c['own'].pack(fill='x', padx=14)
            c['fresh'] = self.label(fr, '', 8, DIM, wraplength=216)
            c['fresh'].pack(fill='x', padx=14, pady=(4, 0))
            self.cards.append(c)
        self.rec = tk.Frame(f, bg=PANEL, highlightthickness=1, highlightbackground=EDGE)
        self.head_lbl = self.label(self.rec, '', 15, GOLD, True, bg=PANEL, wraplength=980)
        self.head_lbl.pack(fill='x', padx=16, pady=(12, 0))
        self.head_why = self.label(self.rec, '', 9, DIM, bg=PANEL, wraplength=980)
        self.head_why.pack(fill='x', padx=16)
        self.rec_rows = {}
        for key, name, color in (('plat', 'Platinum', GOLD), ('ducats', 'Ducats', AMBER), ('collection', 'Collection', GREEN)):
            r = tk.Frame(self.rec, bg=PANEL)
            r.pack(fill='x', padx=16, pady=(8, 0))
            tk.Label(r, text='●', bg=PANEL, fg=color, font=(FONT, 11)).pack(side='left')
            self.label(r, name, 10, TEXT, True, bg=PANEL, width=11).pack(side='left', padx=(4, 0))
            v = self.label(r, '', 10, TEXT, bg=PANEL, width=34)
            v.pack(side='left')
            w = self.label(r, '', 9, DIM, bg=PANEL, wraplength=520)
            w.pack(side='left', fill='x')
            self.rec_rows[key] = (v, w)
        self.warn_lbl = self.label(self.rec, '', 10, AMBER, bg=PANEL, wraplength=980)
        self.warn_lbl.pack(fill='x', padx=16, pady=(10, 12))

    def show_result(self, result, message=None):
        self.last = result
        for w in (self.empty, self.cards_row, self.rec):
            w.pack_forget()
        if not result:
            self.empty.pack(fill='both', expand=True)
            for w in self.empty.winfo_children(): w.destroy()
            msg = message or 'Waiting for a reward screen'
            tk.Frame(self.empty, bg=BG, height=70).pack()
            self.label(self.empty, msg, 18, GOLD if message else TEXT, True, anchor='center', justify='center').pack()
            self.label(self.empty, 'Open a Void Fissure reward screen in Warframe (English, gold UI theme, borderless or windowed, 1080p / 1440p / 2160p).\n'
                       'Rewards are read automatically. If nothing appears, press the shortcut or "Capture in 2 seconds".\n'
                       'Prices come live from warframe.market and the WFInfo feed; nothing is selected for you.', 10, DIM, anchor='center', justify='center').pack(pady=14)
            return
        self.cards_row.pack(pady=(12, 8))
        self.rec.pack(fill='x', padx=8, pady=6)
        head, bp, bd, co = result['headline'], result['best_plat'], result['best_ducats'], result['collection']
        n = len(result['cards'])
        for i, c in enumerate(self.cards):
            if i >= n:
                c['frame'].grid_remove()
                continue
            c['frame'].grid()
            self.fill_card(c, result['cards'][i], head, bp, bd, co)
        if head['slots']:
            names = ' & '.join('Slot %d' % s for s in head['slots'])
            who = result['cards'][head['slots'][0] - 1]['item']
            kind = {'plat': 'platinum', 'ducats': 'ducats', 'collection': 'collection'}[head['kind']]
            self.head_lbl.config(text='%s — %s (%s)' % ('Best pick' if head.get('tie') else '%s %s' % ('Highest' if head['confirmed'] else 'Best known', kind), names, who if len(head['slots']) == 1 else 'tie'), fg=GOLD if head['confirmed'] else AMBER)
        else:
            self.head_lbl.config(text='No recommendation', fg=AMBER)
        why = head['why'] if head['kind'] != 'plat' or head.get('tie') else ''
        self.head_why.config(text=(why + ('  ·  ' if why else '') + ('' if head['confirmed'] else 'Not confirmed: ' + head.get('caution', 'a reward could not be fully valued') + '.')))
        for key, rec in (('plat', bp), ('ducats', bd), ('collection', co)):
            v, w = self.rec_rows[key]
            v.config(text=('Slot ' + ', '.join(map(str, rec['slots'])) + ('' if rec['confirmed'] else '  (provisional)')) if rec['slots'] else '—')
            w.config(text=rec['rule'])
        self.warn_lbl.config(text='\n'.join('⚠ ' + w for w in result['warnings']))

    def refresh_take_buttons(self):
        ok = self.ctl.entry is not None and self.last is not None
        for i, c in enumerate(self.cards):
            countable = ok and i < len(self.last['cards']) and self.last['cards'][i]['countable']
            c['take'].config(state='normal' if countable else 'disabled')

    def fill_card(self, c, d, head, bp, bd, co):
        s = d['slot']
        hot = s in head['slots']
        col = {'plat': GOLD, 'ducats': AMBER, 'collection': GREEN}.get(head['kind'], GOLD)
        c['frame'].config(highlightbackground=(col if head['confirmed'] else '#8a7448') if hot else EDGE, bg='#262219' if hot else PANEL)
        for w in c['tags'].winfo_children(): w.destroy()
        for ok, text, color in ((s in bp['slots'], 'PLAT', GOLD), (s in bd['slots'], 'DUCATS', AMBER), (s in co['slots'], 'NEED', GREEN)):
            if ok: tk.Label(c['tags'], text=text, bg=c['frame']['bg'], fg=color, font=(FONT, 8, 'bold')).pack(side='left', padx=(6, 0))
        bgc = c['frame']['bg']
        for k in ('slot', 'name', 'plat', 'platlbl', 'conf', 'duc', 'avail', 'own', 'fresh'): c[k].config(bg=bgc)
        for k in ('tags', 'row'): c[k].config(bg=bgc)
        c['tags'].master.config(bg=bgc)
        c['slot'].config(fg=col if hot else DIM)
        name = d['item'] or 'Not recognized'
        c['name'].config(text=('2 × ' if d['special'] and d['quantity'] == 2 else '') + name, fg=TEXT if d['item'] else RED)
        if d['special']:
            c['plat'].config(text='—', fg=DIM); c['platlbl'].config(text='Not tradeable'); c['conf'].config(text='Forma is not valued')
        elif d['plat'] is None:
            c['plat'].config(text='?', fg=RED); c['platlbl'].config(text='no price'); c['conf'].config(text=d['price_note'] or 'No usable price right now')
        else:
            c['plat'].config(text=('~' if d['fresh'] == 'stale' else '') + '%g' % d['plat'], fg=GOLD if s in bp['slots'] else TEXT); c['platlbl'].config(text='platinum')
            q = d['quote']
            vol = ('%d trades' % d['volume']) if d['volume'] is not None else 'volume n/a'
            win = {'48h': 'last 48 h', '7d': 'last 7 days', '30d': 'last 30 days', 'feed': 'WFInfo feed'}.get(q['basis'], q['basis'])
            c['conf'].config(text='%s · %s · %s confidence' % (vol, win, d['confidence'] or 'unknown'))
        if d['ducats'] is not None and not d['special']:
            eff = '  ·  %.1f ducats per plat' % d['ducats_per_plat'] if d['ducats_per_plat'] else ''
            c['duc'].config(text='◆ %d ducats%s' % (d['ducats'], eff), fg=AMBER if s in bd['slots'] else '#b98a4c')
        else:
            c['duc'].config(text='◆ ducats unknown' if not d['special'] and d['item'] else '', fg=DIM)
        text, colr = AVAIL.get(d['availability'], ('Vault status unknown (not proof of vaulted)', DIM))
        c['avail'].config(text='● ' + ('Availability n/a' if d['special'] else text), fg=colr)
        bits = []
        if d['equipment']: bits.append(d['equipment'])
        if d['owned'] is not None: bits.append('owned %d' % d['owned'])
        if d['mastered'] is not None: bits.append('mastered' if d['mastered'] else 'not mastered')
        c['own'].config(text=' · '.join(bits) if bits else '', fg=GREEN if d['needed'] else DIM)
        q = d['quote']
        if q:
            tr = ('last trade %s' % local_hm(q['newest_trade_at'])) if q.get('newest_trade_at') else 'trade time n/a'
            src = {'market': 'warframe.market'}.get(q['source'], 'WFInfo feed')
            c['fresh'].config(text='%s · quoted %s · %s' % (src, ago(q['quoted_at']), tr))
        else:
            c['fresh'].config(text='')
        c['take'].config(state='normal' if d['countable'] and self.ctl.entry is not None else 'disabled')

    # ---------- relics ----------
    def build_relics(self, f):
        bar = tk.Frame(f, bg=BG)
        bar.pack(fill='x', pady=(10, 6))
        self.relic_q = tk.StringVar()
        self.relic_era = tk.StringVar(value='All eras')
        self.relic_ref = tk.StringVar(value='Radiant')
        self.relic_av = tk.StringVar(value='All')
        self.label(bar, 'Search', 10, DIM).pack(side='left')
        e = ttk.Entry(bar, textvariable=self.relic_q, width=24)
        e.pack(side='left', padx=(6, 12))
        for var, opts, w in ((self.relic_era, ['All eras', 'Lith', 'Meso', 'Neo', 'Axi', 'Requiem'], 10), (self.relic_av, ['All', 'Available', 'Unknown'], 10), (self.relic_ref, list(intel.REFINEMENTS), 12)):
            cb = ttk.Combobox(bar, textvariable=var, values=opts, state='readonly', width=w)
            cb.pack(side='left', padx=4)
            cb.bind('<<ComboboxSelected>>', lambda _: self.refresh_relics())
        self.relic_q.trace_add('write', lambda *_: self.later('_rq_job', self.refresh_relics))
        self.relic_info = self.label(bar, '', 9, DIM)
        self.relic_info.pack(side='right')
        body = tk.Frame(f, bg=BG)
        body.pack(fill='both', expand=True)
        cols = ('relic', 'avail', 'ev_plat', 'ev_ducats', 'priced', 'best')
        left = tk.Frame(body, bg=BG)
        left.pack(side='left', fill='both', expand=True)
        self.relic_tree = ttk.Treeview(left, columns=cols, show='headings', selectmode='browse')
        for c, t, w, a in (('relic', 'Relic', 90, 'w'), ('avail', 'Availability', 120, 'w'), ('ev_plat', 'Expected plat', 100, 'e'), ('ev_ducats', 'Expected ducats', 110, 'e'), ('priced', 'Priced', 70, 'e'), ('best', 'Top reward', 190, 'w')):
            self.relic_tree.heading(c, text=t, command=lambda c=c: self.sort_relics(c))
            self.relic_tree.column(c, width=w, anchor=a)
        sb = ttk.Scrollbar(left, orient='vertical', command=self.relic_tree.yview)
        self.relic_tree.configure(yscrollcommand=sb.set)
        self.relic_tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='left', fill='y')
        self.relic_tree.bind('<<TreeviewSelect>>', self.relic_selected)
        self.relic_sort = ('ev_plat', True)
        right = tk.Frame(body, bg=PANEL, width=490, highlightthickness=1, highlightbackground=EDGE)
        right.pack(side='left', fill='y', padx=(10, 0))
        right.pack_propagate(False)
        self.rd_title = self.label(right, 'Select a relic', 14, GOLD, True, bg=PANEL)
        self.rd_title.pack(fill='x', padx=14, pady=(12, 0))
        self.rd_sub = self.label(right, '', 9, DIM, bg=PANEL, wraplength=400)
        self.rd_sub.pack(fill='x', padx=14)
        self.rd_tree = ttk.Treeview(right, columns=('name', 'chance', 'plat', 'duc'), show='headings', height=7)
        for c, t, w, a in (('name', 'Reward', 200, 'w'), ('chance', 'Chance (Radiant)', 100, 'e'), ('plat', 'Plat', 60, 'e'), ('duc', 'Ducats', 60, 'e')):
            self.rd_tree.heading(c, text=t)
            self.rd_tree.column(c, width=w, anchor=a)
        self.rd_tree.pack(fill='x', padx=14, pady=10)
        self.rd_ref = self.label(right, '', 10, TEXT, bg=PANEL, wraplength=400)
        self.rd_ref.pack(fill='x', padx=14)
        self.rd_btn = ttk.Button(right, text='Get live prices for this relic', command=self.price_selected_relic, state='disabled')
        self.rd_btn.pack(padx=14, pady=10, anchor='w')
        self.rd_note = self.label(right, '', 9, DIM, bg=PANEL, wraplength=400)
        self.rd_note.pack(fill='x', padx=14)

    def later(self, slot, fn, ms=200):
        # one pending refresh per box: typing quickly cancels the older callback instead of queueing one per keystroke
        old = getattr(self, slot, None)
        if old is not None: self.root.after_cancel(old)
        setattr(self, slot, self.root.after(ms, lambda: (setattr(self, slot, None), fn())))

    def refresh_relics(self):
        rows = self.ctl.relic_rows(self.relic_ref.get())
        self.relic_cache = rows
        if rows is None:
            self.relic_info.config(text='Relic data not loaded yet — use Refresh data')
            return
        if not rows:
            self.relic_tree.delete(*self.relic_tree.get_children())
            self.clear_relic_detail()
            self.relic_info.config(text='Relic drop odds are not stored yet — use Refresh data. No values are shown without them.')
            return
        q = self.relic_q.get().strip().casefold()
        era, av = self.relic_era.get(), self.relic_av.get()
        out = []
        for r in rows:
            if era != 'All eras' and not r['relic'].startswith(era): continue
            if av == 'Available' and r['avail'] == 'unknown': continue
            if av == 'Unknown' and r['avail'] != 'unknown': continue
            if q and q not in r['relic'].casefold() and not any(q in x['name'].casefold() for x in r['rewards']): continue
            out.append(r)
        col, rev = self.relic_sort
        keyf = {'relic': lambda r: r['relic'], 'avail': lambda r: r['avail'], 'ev_plat': lambda r: (r['complete_plat'], r['ev_plat'] is not None, r['ev_plat'] or 0), 'ev_ducats': lambda r: r['ev_ducats'] or 0, 'priced': lambda r: r['priced_pct'], 'best': lambda r: max((x['plat'] or 0 for x in r['rewards']), default=0)}[col]
        out.sort(key=keyf, reverse=rev)
        self.relic_tree.delete(*self.relic_tree.get_children())
        for r in out:
            top = max(r['rewards'], key=lambda x: (x['plat'] or 0), default=None)
            self.relic_tree.insert('', 'end', iid=r['relic'], values=(r['relic'], {'listed_drop': 'Available', 'resurgence': 'Resurgence', 'unknown': 'Unknown'}[r['avail']],
                                   self.ev_text(r['ev_plat'], r['complete_plat']), self.ev_text(r['ev_ducats'], r['complete_ducats']), '%d%%' % r['priced_pct'],
                                   ('%s (%gp)' % (top['name'], top['plat'])) if top and top['plat'] else '—'))
        self.relic_info.config(text='showing %d of %d relics · %s · ≥ marks a lower bound (some rewards unpriced); — means the odds are missing or invalid' % (len(out), len(rows), self.ctl.price_basis()))
        if self.detail_relic and self.relic_tree.exists(self.detail_relic): self.relic_tree.selection_set(self.detail_relic)
        elif self.detail_relic: self.clear_relic_detail()      # the relic left the list: its detail must not linger

    def clear_relic_detail(self):
        self.detail_relic = None
        self.rd_title.config(text='Select a relic')
        self.rd_sub.config(text='')
        self.rd_tree.delete(*self.rd_tree.get_children())
        self.rd_ref.config(text='')
        self.rd_note.config(text='')
        self.rd_btn.config(state='disabled')

    @staticmethod
    def ev_text(v, complete):
        return '—' if v is None or (v == 0 and not complete) else ('%.1f' % v if complete else '≥ %.1f' % v)

    def sort_relics(self, col):
        self.relic_sort = (col, not self.relic_sort[1] if self.relic_sort[0] == col else col not in ('relic', 'avail', 'best'))
        self.refresh_relics()

    def relic_selected(self, _=None):
        sel = self.relic_tree.selection()
        if not sel: return
        self.detail_relic = sel[0]
        d = self.ctl.relic_detail(sel[0])
        if not d: return
        v = d['value']
        self.rd_title.config(text=sel[0])
        self.rd_sub.config(text='Availability: %s%s' % ({'listed_drop': 'listed drop sources', 'resurgence': 'Prime Resurgence', 'unknown': 'unknown (not proof of vaulted)'}[v['avail']], ''))
        self.rd_tree.delete(*self.rd_tree.get_children())
        for r in v['rewards']:
            self.rd_tree.insert('', 'end', values=(r['name'], '%g%%' % r['chance'], '—' if r['plat'] is None else '%g' % r['plat'], '—' if r['ducats'] is None else r['ducats']))
        lines = []
        for ref in intel.REFINEMENTS:
            ev = d['by_ref'][ref]
            g = d['gain'].get(ref)
            lines.append('%-12s %s plat · %s ducats%s' % (ref, self.ev_text(ev['ev_plat'], ev['complete_plat']), self.ev_text(ev['ev_ducats'], ev['complete_ducats']),
                                                      '' if ref == 'Intact' else ('   (%s)' % ('%+.1f plat for %d traces = %+.3f per trace' % (g['gain'], intel.TRACES[ref], g['per_trace']) if g else 'gain unknown: some rewards unpriced'))))
        self.rd_ref.config(text='\n'.join(lines))
        self.rd_btn.config(state='normal')
        if v['problem']: self.rd_note.config(text='No value shown: %s.' % v['problem'])
        else: self.rd_note.config(text=('%d%% of the reward chance is priced (%d%% for ducats). Unpriced rewards count as zero, so ≥ values are lower bounds and no gain is claimed.' % (v['priced_pct'], v['ducat_pct'])) if not (v['complete_plat'] and v['complete_ducats']) else 'All rewards priced. Forma counts as 0 platinum.')

    def price_selected_relic(self):
        if not self.detail_relic: return
        self.rd_btn.config(state='disabled', text='Fetching…')
        def done(failed):
            self.rd_btn.config(text='Get live prices for this relic', state='normal')
            self.refresh_relics()
            self.relic_selected()
            if failed: self.rd_note.config(text=self.rd_note.cget('text') + '\n%d reward(s) have no usable price: ' % len(failed) + '; '.join('%s (%s)' % (k, v) for k, v in failed.items()))
        self.ctl.price_relic(self.detail_relic, done)

    # ---------- collection ----------
    def build_collection(self, f):
        bar = tk.Frame(f, bg=BG)
        bar.pack(fill='x', pady=(10, 6))
        self.col_q = tk.StringVar()
        self.col_filter = tk.StringVar(value='All')
        self.label(bar, 'Search', 10, DIM).pack(side='left')
        ttk.Entry(bar, textvariable=self.col_q, width=24).pack(side='left', padx=(6, 12))
        self.col_q.trace_add('write', lambda *_: self.later('_cq_job', self.refresh_collection))
        cb = ttk.Combobox(bar, textvariable=self.col_filter, values=['All', 'Incomplete', 'Not mastered', 'Mastered', 'Wanted'], state='readonly', width=14)
        cb.pack(side='left')
        cb.bind('<<ComboboxSelected>>', lambda _: self.refresh_collection())
        self.col_info = self.label(bar, '', 9, DIM)
        self.col_info.pack(side='right')
        body = tk.Frame(f, bg=BG)
        body.pack(fill='both', expand=True)
        left = tk.Frame(body, bg=BG)
        left.pack(side='left', fill='both', expand=True)
        self.col_tree = ttk.Treeview(left, columns=('name', 'type', 'parts', 'mastered', 'wanted'), show='headings', selectmode='browse')
        for c, t, w, a in (('name', 'Equipment', 200, 'w'), ('type', 'Type', 100, 'w'), ('parts', 'Distinct parts', 100, 'e'), ('mastered', 'Mastered', 80, 'center'), ('wanted', 'Wanted', 70, 'center')):
            self.col_tree.heading(c, text=t)
            self.col_tree.column(c, width=w, anchor=a)
        sb = ttk.Scrollbar(left, orient='vertical', command=self.col_tree.yview)
        self.col_tree.configure(yscrollcommand=sb.set)
        self.col_tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='left', fill='y')
        self.col_tree.bind('<<TreeviewSelect>>', self.col_selected)
        right = tk.Frame(body, bg=PANEL, width=400, highlightthickness=1, highlightbackground=EDGE)
        right.pack(side='left', fill='y', padx=(10, 0))
        right.pack_propagate(False)
        self.cd_title = self.label(right, 'Select equipment', 14, GOLD, True, bg=PANEL)
        self.cd_title.pack(fill='x', padx=14, pady=(12, 6))
        self.cd_tree = ttk.Treeview(right, columns=('part', 'own', 'ducats'), show='headings', height=8, selectmode='browse')
        for c, t, w, a in (('part', 'Component', 230, 'w'), ('own', 'Owned', 60, 'e'), ('ducats', 'Ducats', 60, 'e')):
            self.cd_tree.heading(c, text=t)
            self.cd_tree.column(c, width=w, anchor=a)
        self.cd_tree.pack(fill='x', padx=14)
        row = tk.Frame(right, bg=PANEL)
        row.pack(fill='x', padx=14, pady=8)
        ttk.Button(row, text='+ 1', width=5, command=lambda: self.adjust_part(1)).pack(side='left')
        ttk.Button(row, text='− 1', width=5, command=lambda: self.adjust_part(-1)).pack(side='left', padx=6)
        ttk.Button(row, text='Set…', width=6, command=self.set_part).pack(side='left')
        self.mast_var, self.want_var = tk.BooleanVar(), tk.BooleanVar()
        self.mast_cb = ttk.Checkbutton(right, text='Mastered', variable=self.mast_var, command=self.toggle_mastered)
        self.mast_cb.pack(anchor='w', padx=14)
        self.want_cb = ttk.Checkbutton(right, text='Wanted (collection priority first)', variable=self.want_var, command=self.toggle_wanted)
        self.want_cb.pack(anchor='w', padx=14, pady=(2, 8))
        self.cd_note = self.label(right, 'Counts you enter here (or by choosing "I took this one" on a reward) drive the Owned and NEED indicators. '
                                  'The game itself is never read.', 9, DIM, bg=PANEL, wraplength=370)
        self.cd_note.pack(fill='x', padx=14)
        self.sel_eq = None

    def refresh_collection(self):
        rows = self.ctl.collection_rows(self.col_q.get().strip().casefold(), self.col_filter.get())
        if rows is None:
            self.col_info.config(text='Catalog not loaded yet — use Refresh data')
            return
        self.col_tree.delete(*self.col_tree.get_children())
        for r in rows:
            self.col_tree.insert('', 'end', iid=r['key'], values=(r['name'], (r['type'] or '').title(), '%d / %d' % (r['owned'], r['total']), '✔' if r['mastered'] else '', '★' if r['wanted'] else ''))
        self.col_info.config(text='%d equipment' % len(rows))
        if self.sel_eq and self.col_tree.exists(self.sel_eq): self.col_tree.selection_set(self.sel_eq)

    def col_selected(self, _=None):
        sel = self.col_tree.selection()
        if not sel: return
        self.sel_eq = sel[0]
        d = self.ctl.equipment_detail(sel[0])
        self.cd_title.config(text=d['name'])
        self.cd_tree.delete(*self.cd_tree.get_children())
        for p in d['parts']:
            self.cd_tree.insert('', 'end', iid=p['key'], values=(p['name'], p['owned'], '—' if p['ducats'] is None else p['ducats']))
        self.mast_var.set(d['mastered'])
        self.want_var.set(d['wanted'])

    def part_sel(self):
        s = self.cd_tree.selection()
        return s[0] if s else None

    def adjust_part(self, delta):
        k = self.part_sel()
        if k:
            self.ctl.adjust_owned(k, delta)
            self.after_collection_change()

    def set_part(self):
        k = self.part_sel()
        if not k: return
        from tkinter import simpledialog
        v = simpledialog.askinteger('Owned quantity', 'How many do you own?', parent=self.root, minvalue=0, maxvalue=9999)
        if v is not None:
            self.ctl.set_owned(k, v)
            self.after_collection_change()

    def toggle_mastered(self):
        if self.sel_eq:
            self.ctl.set_mastered(self.sel_eq, self.mast_var.get())
            self.after_collection_change()

    def toggle_wanted(self):
        if self.sel_eq:
            self.ctl.set_wanted(self.sel_eq, self.want_var.get())
            self.after_collection_change()

    def after_collection_change(self):
        part = self.part_sel()
        self.refresh_collection()
        self.col_selected()
        if part and self.cd_tree.exists(part): self.cd_tree.selection_set(part)

    # ---------- history ----------
    def build_history(self, f):
        bar = tk.Frame(f, bg=BG)
        bar.pack(fill='x', pady=(10, 6))
        self.hist_info = self.label(bar, '', 9, DIM)
        self.hist_info.pack(side='left')
        ttk.Button(bar, text='Clear history', command=self.clear_history).pack(side='right')
        self.hist_tree = ttk.Treeview(f, columns=('at', 'rewards', 'taken'), show='headings')
        for c, t, w, a in (('at', 'When', 130, 'w'), ('rewards', 'Rewards shown (platinum)', 640, 'w'), ('taken', 'You took', 200, 'w')):
            self.hist_tree.heading(c, text=t)
            self.hist_tree.column(c, width=w, anchor=a)
        self.hist_tree.pack(fill='both', expand=True)

    def refresh_history(self):
        h = self.ctl.history()
        self.hist_tree.delete(*self.hist_tree.get_children())
        for e in reversed(h):
            rs = ' · '.join('%s (%s)' % (r['name'], '%gp' % r['plat'] if r.get('plat') is not None else '?') for r in e['rewards'])
            t = e.get('taken')
            self.hist_tree.insert('', 'end', values=(local_hm(e['at']), rs, e['rewards'][t - 1]['name'] if t and t <= len(e['rewards']) else 'not recorded'))
        self.hist_info.config(text='%d reward screens · "You took" appears only when you press "I took this one" (the game is never read)' % len(h))

    def clear_history(self):
        if messagebox.askyesno('Clear history', 'Delete the reward history? Inventory and mastery are kept.', parent=self.root):
            self.ctl.clear_history()
            self.refresh_history()

    # ---------- data ----------
    def build_data(self, f):
        self.label(f, 'Data sources', 13, GOLD, True).pack(anchor='w', pady=(14, 6))
        self.data_tree = ttk.Treeview(f, columns=('src', 'role', 'state', 'last', 'next', 'problem'), show='headings', height=8)
        for c, t, w, a in (('src', 'Source', 170, 'w'), ('role', 'Used for', 220, 'w'), ('state', 'State', 90, 'w'), ('last', 'Last success', 120, 'w'), ('next', 'Next try', 120, 'w'), ('problem', 'Last problem', 280, 'w')):
            self.data_tree.heading(c, text=t)
            self.data_tree.column(c, width=w, anchor=a)
        self.data_tree.pack(fill='x')
        self.data_note = self.label(f, '', 10, DIM, wraplength=1000)
        self.data_note.pack(fill='x', pady=(10, 0))
        self.label(f, 'Your data', 13, GOLD, True).pack(anchor='w', pady=(18, 6))
        row = tk.Frame(f, bg=BG)
        row.pack(fill='x')
        for text, cmd in (('Export backup…', self.export), ('Import (replace)…', lambda: self.import_(False)), ('Import (merge)…', lambda: self.import_(True)), ('Open data folder', self.ctl.open_folder)):
            ttk.Button(row, text=text, command=cmd).pack(side='left', padx=(0, 8))
        self.data_paths = self.label(f, '', 9, DIM, wraplength=1000)
        self.data_paths.pack(fill='x', pady=(10, 0))

    def refresh_data(self):
        info = self.ctl.data_info()
        self.data_tree.delete(*self.data_tree.get_children())
        for r in info['rows']:
            self.data_tree.insert('', 'end', values=(r['name'], r['role'], r['state'], r['last'], r['next'], r['problem']))
        self.data_note.config(text=info['note'])
        self.data_paths.config(text=info['paths'])

    def export(self):
        p = filedialog.asksaveasfilename(parent=self.root, defaultextension='.json', initialfile='relic-advisor-backup-%s.json' % dt.date.today().isoformat(), filetypes=[('JSON', '*.json')])
        if p:
            try:
                self.ctl.export(p)
                messagebox.showinfo('Export', 'Backup saved.', parent=self.root)
            except OSError as e:
                messagebox.showerror('Export', 'Could not save: %s' % e, parent=self.root)

    def import_(self, merge):
        p = filedialog.askopenfilename(parent=self.root, filetypes=[('JSON', '*.json')])
        if not p: return
        if not merge and not messagebox.askyesno('Import', 'Replace your current inventory, mastery and history? A copy of the current data is saved first.', parent=self.root): return
        try:
            self.ctl.import_(p, merge)
            messagebox.showinfo('Import', 'Imported.', parent=self.root)
        except (OSError, ValueError) as e:
            messagebox.showerror('Import', 'Not a valid Relic Advisor backup: %s' % e, parent=self.root)

    # ---------- settings ----------
    def build_settings(self, f):
        o = self.ctl.options
        self.vars = {}
        g = tk.Frame(f, bg=BG)
        g.pack(anchor='nw', padx=6, pady=12)
        r = [0]
        def section(t):
            self.label(g, t, 12, GOLD, True).grid(row=r[0], column=0, columnspan=3, sticky='w', pady=(14 if r[0] else 0, 4)); r[0] += 1
        def row(key, text, kind, opts=None, hint=''):
            self.label(g, text, 10).grid(row=r[0], column=0, sticky='w', pady=4, padx=(0, 18))
            if kind == 'bool':
                v = tk.BooleanVar(value=o[key]); w = ttk.Checkbutton(g, variable=v)
            elif kind == 'choice':
                v = tk.StringVar(value=o[key]); w = ttk.Combobox(g, textvariable=v, values=opts, state='readonly', width=22)
            elif kind == 'int':
                lo, hi = settings.RANGES[key]; v = tk.StringVar(value=str(o[key])); w = ttk.Spinbox(g, from_=lo, to=hi, textvariable=v, width=10)
            else:
                v = tk.StringVar(value=o[key]); w = ttk.Entry(g, textvariable=v, width=12)
            self.vars[key] = (v, kind)
            w.grid(row=r[0], column=1, sticky='w', pady=4)
            if hint: self.label(g, hint, 9, DIM).grid(row=r[0], column=2, sticky='w', padx=12)
            r[0] += 1
        section('Detection')
        row('auto', 'Detect reward screens automatically', 'bool', hint='Only while Warframe is the foreground window')
        row('shortcut', 'Fallback shortcut', 'choice', list(settings.KEYS), 'Applies after restarting the advisor')
        section('Recommendation')
        row('headline', 'Highlight', 'choice', list(settings.CHOICES['headline']), 'Which rule picks the highlighted reward')
        row('min_plat', 'Platinum floor', 'int', hint='If the best platinum is below this, highlight the best ducats instead (0 = off)')
        section('Overlay')
        row('style', 'Indicators', 'choice', list(settings.CHOICES['style']))
        row('duration', 'Duration (seconds)', 'int')
        row('opacity', 'Opacity (%)', 'int')
        row('overlay_scale', 'Size (%)', 'int', hint='Scales the on-screen badges')
        row('overlay_dx', 'Shift left / right', 'int', hint='Pixels at 1440p, negative = left')
        row('overlay_dy', 'Shift up / down', 'int', hint='Pixels at 1440p, negative = up')
        row('show_best', 'Highlight best reward', 'bool', hint='Frame and BEST label; ? means a reward has no value yet')
        row('show_ducats', 'Show ducat badge', 'bool')
        row('show_collection', 'Show NEW collection badge', 'bool')
        row('show_vaulted', 'Show vaulted tag', 'bool', hint='VAULTED = WFInfo data; VAULT? = only inferred from drop tables')
        row('show_set', 'Show set price', 'bool', hint='WFInfo price of the complete set')
        row('show_volume', 'Show sold volume', 'bool', hint='Trades today and yesterday (WFInfo)')
        row('clipboard', 'Copy prices to clipboard', 'bool', hint='After each reward screen, e.g. to paste into squad chat (off by default)')
        row('color_plat', 'Platinum colour', 'text', hint='6-digit hex, e.g. ffcf77')
        row('color_ducat', 'Ducat colour', 'text', hint='e.g. e8a24c')
        row('color_collect', 'Collection colour', 'text', hint='e.g. 6fdc9f')
        b = tk.Frame(f, bg=BG)
        b.pack(anchor='nw', padx=6, pady=12)
        ttk.Button(b, text='Save settings', style='Gold.TButton', command=self.save_settings).pack(side='left')
        ttk.Button(b, text='Reset to defaults', command=self.reset_settings).pack(side='left', padx=8)
        self.set_msg = self.label(b, '', 10, GREEN)
        self.set_msg.pack(side='left', padx=12)

    def save_settings(self):
        d = {}
        try:
            for k, (v, kind) in self.vars.items():
                d[k] = int(v.get()) if kind == 'int' else v.get()
                if kind == 'int' and not settings.RANGES[k][0] <= d[k] <= settings.RANGES[k][1]: raise ValueError(k)
                if kind == 'text' and not settings.HEX.fullmatch(d[k].lstrip('#')): raise ValueError(k)
        except ValueError as e:
            self.set_msg.config(text='Invalid value: %s' % e, fg=RED)
            return
        self.ctl.apply_settings(d)
        self.set_msg.config(text='Saved', fg=GREEN)

    def reset_settings(self):
        for k, (v, kind) in self.vars.items():
            v.set(settings.DEFAULTS[k] if kind in ('bool',) else str(settings.DEFAULTS[k]))
        self.save_settings()
