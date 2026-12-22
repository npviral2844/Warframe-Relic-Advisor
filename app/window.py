"""The only window: display time and two colours. Changes apply and save at once."""
import tkinter as tk
from tkinter import colorchooser
import settings

BACK, PANEL, TEXT, MUTED, GOLD = '#11161d', '#1b2330', '#f2f6ff', '#93a1b5', '#ffcf77'
FONT = ('Segoe UI', 10)


class SettingsWindow:
    def __init__(self, app):
        self.app = app
        self.top = top = tk.Toplevel(app.root)
        top.title('Relic Advisor')
        top.configure(bg=BACK, padx=22, pady=18)
        top.resizable(False, False)
        self.icon = icon = tk.PhotoImage(master=top, width=32, height=32)
        for y in range(32):                                  # the same gold diamond as the tray
            half = 15 - abs(y - 16)
            if half >= 0:
                icon.put(GOLD, to=(16 - half, y, 17 + half, y + 1))
        top.iconphoto(False, icon)
        self.seconds = tk.IntVar(top, app.options['duration'])

        def label(row, text):
            tk.Label(top, text=text, bg=BACK, fg=TEXT, font=FONT, anchor='w').grid(row=row, column=0, sticky='w', pady=7, padx=(0, 28))

        label(0, 'Display time (seconds)')
        spin = tk.Spinbox(top, from_=settings.MIN_SECONDS, to=settings.MAX_SECONDS, textvariable=self.seconds, width=5,
                          font=FONT, justify='center', bg=PANEL, fg=TEXT, buttonbackground=PANEL, insertbackground=TEXT,
                          relief='flat', command=self.save_seconds)
        spin.grid(row=0, column=1, sticky='e')
        spin.bind('<FocusOut>', lambda e: self.save_seconds())
        spin.bind('<Return>', lambda e: self.save_seconds())

        self.swatches = {}
        for row, (key, text) in enumerate((('color_frame', 'Best card frame'), ('color_price', 'Plat price')), 1):
            label(row, text)
            b = tk.Button(top, width=7, relief='flat', cursor='hand2', command=lambda k=key: self.choose(k))
            b.grid(row=row, column=1, sticky='e')
            self.swatches[key] = b

        bar = tk.Frame(top, bg=BACK)
        bar.grid(row=3, column=0, columnspan=2, sticky='we', pady=(14, 0))
        tk.Button(bar, text='Defaults', command=self.reset, bg=PANEL, fg=MUTED, activebackground=PANEL,
                  activeforeground=TEXT, relief='flat', font=FONT, padx=12).pack(side='left')
        tk.Button(bar, text='Done', command=self.close, bg=GOLD, fg=BACK, activebackground=GOLD,
                  relief='flat', font=('Segoe UI', 10, 'bold'), padx=18).pack(side='right')
        top.protocol('WM_DELETE_WINDOW', self.close)
        self.paint()
        top.update_idletasks()
        top.geometry('+%d+%d' % ((top.winfo_screenwidth() - top.winfo_reqwidth()) // 2,
                                 (top.winfo_screenheight() - top.winfo_reqheight()) // 3))

    def alive(self):
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def raise_(self):
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()

    def paint(self):
        for key, b in self.swatches.items():
            colour = '#' + self.app.options[key]
            b.configure(bg=colour, activebackground=colour)
        self.seconds.set(self.app.options['duration'])

    def change(self, key, value):
        self.app.apply(dict(self.app.options, **{key: value}))
        self.paint()

    def save_seconds(self):
        try:
            value = int(self.seconds.get())
        except (tk.TclError, ValueError):
            value = self.app.options['duration']
        self.change('duration', max(settings.MIN_SECONDS, min(settings.MAX_SECONDS, value)))

    def choose(self, key):
        picked = colorchooser.askcolor('#' + self.app.options[key], parent=self.top)[1]
        if picked:
            self.change(key, picked)

    def reset(self):
        self.app.apply(dict(settings.DEFAULTS))
        self.paint()

    def close(self):
        self.save_seconds()
        self.top.destroy()
