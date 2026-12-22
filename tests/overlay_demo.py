"""Renders the on-screen overlay (native.Markers) into memory on a synthetic 1440p backdrop and saves BMP strips.
No windows are created, so nothing appears over the game. Run: py -3.13 -B tests\\overlay_demo.py <outdir>"""
import pathlib, sys
out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'app')); sys.dont_write_bytecode = True
import native, settings, ctypes as C
from native import u, g

W, H = 2560, 1440
CARD_Y0, CARD_H = 296, 320
tiles = []

class Capture(native.Markers):
    def _render(self, x, y, w, h, paint):
        screen = u.GetDC(None); dc = g.CreateCompatibleDC(screen); bmp = g.CreateCompatibleBitmap(screen, w, h)
        g.SelectObject(dc, bmp); paint(dc, w, h)
        tiles.append((x, y, w, h, native.pixels(0, 0, w, h, w, h, dc)))
        g.DeleteObject(bmp); g.DeleteDC(dc); u.ReleaseDC(None, screen)

def backdrop(centers):
    canvas = bytearray(W * 700 * 4)       # rows 0..699 of a 1440p reward screen
    for i in range(0, len(canvas), 4):
        y = (i // 4) // W
        canvas[i:i + 4] = bytes((28 + y // 14, 22 + y // 18, 16 + y // 22, 0))
    for c in centers:                      # fake reward cards (art area + name row)
        for yy in range(CARD_Y0, CARD_Y0 + CARD_H + 40):
            for xx in range(c - 158, c + 158):
                canvas[4 * (yy * W + xx):4 * (yy * W + xx) + 4] = bytes((52, 44, 36, 0))
    return canvas

def compose(centers, name):
    canvas = backdrop(centers)
    for x, y, w, h, data in tiles:
        for row in range(h):
            if not 0 <= y + row < 700: continue
            for col in range(w):
                px = data[4 * (row * w + col):4 * (row * w + col) + 4]
                if px[:3] == b'\xff\x00\xff': continue       # transparent key
                o = 4 * ((y + row) * W + x + col)
                canvas[o:o + 4] = px
    crop = bytearray()
    x0, x1 = centers[0] - 200, centers[-1] + 200
    for row in range(250, 640):
        crop += canvas[4 * (row * W + x0):4 * (row * W + x1)]
    (out / (name + '.bmp')).write_bytes(native.bitmap(x1 - x0, 640 - 250, bytes(crop)))
    tiles.clear()

def card(slot, item, plat, ducats, fresh='fresh', needed=False, special=False):
    return {'slot': slot, 'item': item, 'plat': plat, 'ducats': ducats, 'fresh': fresh, 'needed': needed, 'special': special}

centers = [1280 + round((k - 1.5) * 323) for k in range(4)]
m = Capture(); m.options = settings.validated({}); m.rect = (0, 0, W, H); m.centers = centers
cards = [card(1, 'A', 8.1, 25), card(2, 'B', 38.5, 45, needed=True), card(3, 'C', None, 15), card(4, 'Forma Blueprint', None, None, special=True)]
res = lambda head_slots, kind, conf, plat, duc, coll: {'cards': cards, 'headline': {'slots': head_slots, 'kind': kind, 'confirmed': conf, 'why': ''},
                                                       'best_plat': {'slots': plat}, 'best_ducats': {'slots': duc}, 'collection': {'slots': coll}}
m.show(res([2], 'plat', False, [2], [2], [2]));  compose(centers, 'overlay_provisional')
cards[2] = card(3, 'C', 12.0, 15, fresh='stale')
m.show(res([2], 'plat', True, [2], [2], [2]));   compose(centers, 'overlay_confirmed')
m.options = settings.validated({'style': 'Best only', 'overlay_scale': 130, 'overlay_dx': -20, 'color_plat': '8fd3ff'})
m.show(res([2], 'plat', True, [2], [2], [2]));   compose(centers, 'overlay_best_only_big_blue')
m.options = settings.validated({'headline': 'Ducats'})
m.show(res([2], 'ducats', True, [2], [2], [2])); compose(centers, 'overlay_ducat_headline')
print('saved', out)
