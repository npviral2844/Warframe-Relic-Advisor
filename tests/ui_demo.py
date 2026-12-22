"""Renders the real window with real (cached) data in a temporary data folder and saves a BMP per tab.
Run: py -3.13 -B tests\\ui_demo.py <outdir> [source-cache-dir]   (never touches the user's data)"""
import os, pathlib, shutil, sys, tempfile, time
out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
src = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else pathlib.Path(os.environ['LOCALAPPDATA']) / 'Relic Advisor'
home = pathlib.Path(tempfile.mkdtemp())
for n in ('cache.json', 'catalog.json', 'quotes.json', 'relic-ids-cache.json'):
    if (src / n).exists(): shutil.copy2(src / n, home / n)
os.environ['RELIC_ADVISOR_HOME'] = str(home)
APP = pathlib.Path(__file__).resolve().parent.parent / 'app'
sys.path.insert(0, str(APP)); sys.dont_write_bytecode = True
import tkinter as tk
import advisor, catalog, intel, providers, refresh, relic, native
native.shortcut = lambda *a, **k: None      # no global hotkey from a demo process
refresh.refresh()                         # live: brings the copied cache up to date (rarity tables, drop data)

root = tk.Tk()
win = relic.Utility(root, offline=True)
cat = catalog.load()
if not cat:
    cat, note = catalog.refresh(); win.cat = cat
win.cache = refresh.load(); c = win.cache
names = ['Volt Prime Blueprint', 'Ash Prime Chassis Blueprint', 'Nyx Prime Blueprint', 'Forma Blueprint']
keys = [advisor.key(n) for n in names if n != 'Forma Blueprint']
c2, quotes, notes = refresh.with_prices(c, keys, catalog_=cat)
win.cache = c2 if c2 else c
# a little inventory so Owned / NEED / mastery are visible
win.store.set_owned('Volt Prime Blueprint', 1); win.store.set_owned('Nyx Prime Systems', 2); win.store.set_mastered('Nyx Prime', True)
win.store.set_wanted('Ash Prime', True)
cards = [{'slot': i + 1, 'item': n, 'quantity': 1} for i, n in enumerate(names)]
quotes['nyx prime blueprint'] = None; notes['nyx prime blueprint'] = 'live quote failed: timed out'   # show a partial-pricing screen too
res = intel.evaluate(cards, c2, cat, quotes, notes, win.store, win.options)
win.last = res
win.entry = win.store.log_result([{'name': x['item'], 'plat': x['plat'], 'ducats': x['ducats'], 'quantity': 1, 'countable': x['countable']} for x in res['cards']])
win.store.take(win.entry, 2)
win.note, level = win.status_line(); win.ui.set_status(win.note, level)
root.deiconify(); root.update(); win.ui.show_result(res)

import ctypes as C
from ctypes import wintypes as T
H = C.c_void_p
native.u.PrintWindow.argtypes = [H, H, T.UINT]
native.u.GetParent.argtypes = [H]; native.u.GetParent.restype = H
# The game is full-screen on the only monitor, so an off-screen or covered window is never repainted. Make the demo window
# practically invisible (1% alpha), non-activating and topmost so it paints, and read its own surface with PrintWindow.
root.withdraw()
hw = native.u.GetParent(root.winfo_id()) or root.winfo_id()
native.u.GetWindowLongW.restype = C.c_long
ex = native.u.GetWindowLongW(hw, -20)
native.u.SetWindowLongW.argtypes = [H, C.c_int, C.c_long]
native.u.SetWindowLongW(hw, -20, ex | 0x08000000 | 0x80)   # NOACTIVATE | TOOLWINDOW
root.attributes('-alpha', 0.01); root.attributes('-topmost', True); root.geometry('+60+40'); root.deiconify()

def shot(name):
    root.update_idletasks(); root.update(); time.sleep(0.5); root.update()
    hwnd = native.u.GetParent(root.winfo_id()) or root.winfo_id()
    r = T.RECT(); native.u.GetWindowRect(hwnd, C.byref(r)); w, h = r.right - r.left, r.bottom - r.top
    screen = native.u.GetDC(None); dc = native.g.CreateCompatibleDC(screen); bmp = native.g.CreateCompatibleBitmap(screen, w, h)
    native.g.SelectObject(dc, bmp); native.u.PrintWindow(hwnd, dc, 2)
    (out / (name + '.bmp')).write_bytes(native.bitmap(w, h, native.pixels(0, 0, w, h, w, h, dc)))
    native.g.DeleteObject(bmp); native.g.DeleteDC(dc); native.u.ReleaseDC(None, screen)

shot('rewards')
win.ui.show_result(None); shot('rewards_empty'); win.ui.show_result(res)
for tab in ('Relics', 'Collection', 'History', 'Data', 'Settings'):
    win.ui.nb.select(win.ui.pages[tab]); win.ui.tab_changed()
    if tab == 'Relics':
        win.ui.relic_tree.selection_set(win.ui.relic_tree.get_children()[0]); win.ui.relic_selected()
    if tab == 'Collection':
        for k in win.ui.col_tree.get_children():
            if k == 'nyx prime': win.ui.col_tree.selection_set(k); win.ui.col_tree.see(k); win.ui.col_selected(); break
    shot(tab.lower())
print('saved to', out, 'home', home)
root.destroy()
