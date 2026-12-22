"""Relic Advisor Lite: watch for the relic reward screen, show each reward's platinum price, frame the best one.
Screen reading only: no game files, memory or logs, no input sent."""
import sys
sys.dont_write_bytecode = True
import json, os, subprocess, tempfile, time
import tkinter as tk
from pathlib import Path
from threading import Thread
import paths

if not os.environ.get('RELIC_ADVISOR_HOME') and os.environ.get('LOCALAPPDATA'):
    os.environ['RELIC_ADVISOR_HOME'] = os.path.join(os.environ['LOCALAPPDATA'], 'Relic Advisor Lite')
HOME = paths.profile_dir()      # validated before anything is written: refuses game folders, links, the application folder

import native, geometry, settings, pick, advisor, refresh, providers, catalog
from detector import Gate
refresh.ROOT = HOME
refresh.CACHE = HOME / 'cache.json'
refresh.MARKET = HOME / 'market-prices.json'
refresh.MAP_PATH = HOME / 'relic-ids-cache.json'
refresh.LOG = HOME / 'refresh.log'
providers.STATE = HOME / 'providers.json'
providers.QUOTES = HOME / 'quotes.json'
catalog.PATH = HOME / 'catalog.json'

VERSION = '3.0.0'
DEADLINE = 5.0          # seconds from trigger to prices on screen; later results are rejected
QUOTE_BUDGET = 2.0      # share of that spent on live market requests
HELPER_SLOTS = 4        # recognize.exe always reports four slot records, blank ones included


def parse_helper(doc, n, names):
    """Strict contract of recognize.exe: four records, slot 1..4 in order. Cards are trimmed to the n detected ones only
    after proving nothing was read outside them. Every item must be a known name. Returns n cards or raises ValueError."""
    cards = doc.get('cards') if isinstance(doc, dict) else None
    if not isinstance(cards, list) or len(cards) != HELPER_SLOTS:
        raise ValueError('OCR helper did not return four slot records')
    if type(n) is not int or not 1 <= n <= HELPER_SLOTS:
        raise ValueError('detected layout is not 1-4 cards')
    known = set(names) | {'Forma Blueprint'}
    clean = []
    for i, c in enumerate(cards, 1):
        if not isinstance(c, dict) or type(c.get('slot')) is not int or c['slot'] != i:
            raise ValueError('OCR slot order differs from detected layout')
        item, qty, raw = c.get('item'), c.get('quantity'), c.get('raw')
        if raw is not None and not isinstance(raw, str):
            raise ValueError('OCR text is malformed')
        if item is None:
            if qty is not None or c.get('label') is not None:
                raise ValueError('OCR record has a quantity without an item')
        else:
            if not isinstance(item, str) or item not in known:
                raise ValueError('OCR item is not in the catalog')
            if type(qty) is not int or qty not in (1, 2) or (qty == 2 and item != 'Forma Blueprint'):
                raise ValueError('OCR quantity is not allowed for this item')
        clean.append({'slot': i, 'raw': raw or '', 'label': c.get('label'), 'item': item, 'quantity': qty})
    for c in clean[n:]:
        if c['item'] is not None or c['raw'].strip():
            raise ValueError('OCR read a reward outside the detected layout')
    return clean[:n]


def recognize(cache, owner, deadline, sig):
    """(card centres, cards) read from the reward-name band. The helper gets only that band and the list of names."""
    names = sorted(r['name'] for r in cache['records'].values())
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        image, listing = Path(tmp) / 'band.bmp', Path(tmp) / 'names.txt'
        if native.client() != owner:
            raise ValueError('Focus changed')
        centers, data, seen = geometry.band_ex(owner[1])
        if not geometry.similar(sig, seen):
            raise ValueError('Reward screen changed')
        image.write_bytes(data)
        listing.write_text('\n'.join(names), encoding='utf8')
        timeout = min(4, deadline - time.monotonic())
        if timeout <= 0.25:
            raise ValueError('Capture time budget spent')
        out = subprocess.run([str(refresh.ENGINE / 'recognize.exe'), str(listing), str(image)],
                             check=True, timeout=timeout, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return centers, parse_helper(json.loads(out.stdout), len(centers), names)


def compare(before, now, centers):
    """(match per card, same rewards?) from two signatures of the name band. The game turns a name white while the mouse
    is on its card, so a card that lost most of its gold text says nothing either way. Different gold text always does,
    and at least one other card must still match."""
    if not before or not now:
        return None, False
    a, b = frozenset().union(*before), frozenset().union(*now)
    scores, matched, changed = [], 0, False
    for c in centers or []:
        x, y = ({i for i in s if abs(580 + i % 1400 - c) < CARD_HALF} for s in (a, b))
        score = len(x & y) / len(x | y) if x | y else 0
        scores.append(round(score, 2))
        if len(x) < geometry.MATERIAL or len(y) < LIT * len(x):
            continue                        # highlighted (or nothing was there): no evidence
        if score >= 0.85:
            matched += 1
        else:
            changed = True
    return scores, not changed and (matched > 0 or len(scores) == 1)

CARD_HALF, LIT = 161, 0.25             # half a card in 1440p units; below this share of its gold text a name is highlighted

class App:
    def __init__(self, root, offline=False):
        self.root, self.offline = root, offline
        self.options = settings.load(HOME / 'settings.json')
        self.markers = native.Markers()
        self.markers.options = self.options
        self.gate = Gate()
        self.cache = refresh.load()
        self.cat = catalog.load()
        self.watch_timer = self.hide = self.recheck = None
        self.busy = self.refreshing = False
        self.capture_id = 0
        self.expired_id = None          # the capture whose display time has already run out
        self.owner = self.sig = self.seen_at = self.shown_at = self.why = self.scores = None
        self.window = None
        self.centers = None             # card centres of the reading on screen

    def start(self):
        self.say('Starting' if self.cache else 'Downloading prices')
        self.update_cache()
        self.start_watch()

    def close(self):
        for t in (self.watch_timer, self.hide, self.recheck):
            if t is not None:
                self.root.after_cancel(t)
        self.watch_timer = self.hide = self.recheck = None
        self.markers.clear()
        self.root.destroy()

    def say(self, text):
        """One status line for the tray tooltip."""
        if not self.offline:
            print(text, flush=True)

    def timing(self, text):
        """Times, reasons and match numbers only (no names, no screen data), so a problem can be traced. Kept small."""
        try:
            path = HOME / 'timing.log'
            old = path.read_text(encoding='utf8')[-20000:] if path.exists() else ''
            path.write_text(old + '%s %s\n' % (time.strftime('%H:%M:%S'), text), encoding='utf8')
        except (OSError, ValueError):
            pass

    # ---------- prices in the background ----------
    def update_cache(self):
        """Each source decides for itself whether it is due, so calling this often is cheap."""
        if self.offline or self.refreshing:
            return
        self.refreshing = True
        def worker():
            cache = cat = None
            try:
                cat, _ = catalog.refresh()
                cache, _ = refresh.refresh()
            except Exception as e:
                refresh.log('refresh error: %s' % e)
            self.root.after(0, self.updated, cache, cat)
        Thread(target=worker, daemon=True).start()

    def updated(self, cache, cat):
        self.refreshing = False
        if cache:
            self.cache = cache
        if cat:
            self.cat = cat
        self.say('Ready' if self.cache else 'No price data - check connection')
        if self.recheck:
            self.root.after_cancel(self.recheck)
        self.recheck = self.root.after(3600000 if self.cache else 60000, self.update_cache)

    # ---------- watching the screen ----------
    def start_watch(self):
        if self.watch_timer is None and not self.offline:
            self.watch_timer = self.root.after(500 if self.markers.windows else 250, self.watch)

    def watch(self):
        self.watch_timer = None
        try:
            owner = native.client()
            match = bool(owner and geometry.matches(owner[1]))
            if not match:
                self.seen_at = None
            elif self.seen_at is None:
                self.seen_at = time.monotonic()
            if self.markers.windows:
                if not match or owner != self.owner:
                    self.why = 'reward header not seen' if owner == self.owner else 'game window changed or not in front'
                    self.dismiss()
                elif not self.same_screen(owner, self.sig):
                    self.why = 'name text changed, match per card %s' % self.scores
                    self.dismiss()
            if self.busy and (not match or owner != self.owner):
                self.capture_id += 1            # the screen left while it was being read: that result is for nothing
            if self.gate.observe(owner, match, time.monotonic(), self.busy):
                self.trigger()
        except (OSError, ValueError):
            self.gate.reset()
            if self.busy:
                self.capture_id += 1
            self.dismiss()
        finally:
            self.start_watch()

    def same_screen(self, owner, sig):
        """True only if the reward names on screen now are the ones that were read."""
        try:
            self.scores, same = compare(sig, geometry.signature(owner[1]), self.centers)
            return same
        except (ValueError, OSError):
            return False

    # ---------- one reading of the reward screen ----------
    def trigger(self):
        if self.busy:
            return
        try:
            owner = native.client()
            sig = geometry.signature(owner[1]) if owner and geometry.matches(owner[1]) else None
        except (OSError, ValueError):
            owner = sig = None
        if sig is None:
            return
        self.dismiss()
        self.capture_id += 1
        cid = self.capture_id
        self.busy, self.owner, self.sig = True, owner, sig
        start = time.monotonic()
        self.update_cache()

        def worker():
            result = error = None
            try:
                cache = self.cache or refresh.load()
                if cache is None:
                    raise ValueError('no price data yet')
                centers, cards = recognize(cache, owner, start + DEADLINE, sig)
                self.centers = centers
                if not all(c['item'] for c in cards):
                    raise ValueError('%d reward(s) not recognized' % sum(1 for c in cards if not c['item']))
                keys = [advisor.key(c['item']) for c in cards]
                cat = self.cat or catalog.load()
                def priced(budget):
                    _, quotes, _ = refresh.with_prices(cache, keys, catalog_=cat, budget=budget, deadline=start + DEADLINE)
                    found = pick.price_cards(cards, quotes)
                    return found, pick.best(found), centers
                quick = priced(0.0)             # saved prices at once: a zero budget makes no request
                self.root.after(0, self.preview, cid, quick)
                try:
                    result = priced(max(0.0, min(QUOTE_BUDGET, start + DEADLINE - time.monotonic() - 1.0)))
                except Exception:
                    result = quick
            except ValueError as e:
                error = str(e)
            except Exception:
                error = 'reward data unavailable'
            self.root.after(0, self.complete, cid, start, result, error)
        Thread(target=worker, daemon=True).start()

    def still_current(self, cid):
        try:
            return cid == self.capture_id and cid != self.expired_id and native.client() == self.owner \
                and geometry.matches(self.owner[1]) and self.same_screen(self.owner, self.sig)
        except (OSError, ValueError):
            return False

    def draw(self, cid, result):
        """Put the overlay up, or refresh it in place. The display time counts from the first time it appears."""
        cards, best, centers = result
        first = not self.markers.windows
        self.markers.rect = self.owner[1]
        self.markers.show(cards, best, centers)
        if first:
            self.shown_at = time.monotonic()
            self.hide = self.root.after(1000 * self.options['duration'], self.expire, cid)
            if self.seen_at:
                self.timing('shown %.0f ms after the reward screen was seen' % ((time.monotonic() - self.seen_at) * 1000))

    def preview(self, cid, result):
        try:
            if self.busy and self.still_current(cid):
                self.draw(cid, result)
        except (OSError, ValueError):
            self.dismiss()

    def complete(self, cid, start, result, error):
        self.busy = False
        if cid == self.expired_id:
            self.gate.success()                 # it was shown for its full time already
            return
        late = time.monotonic() - start > DEADLINE
        if error or result is None or late or not self.still_current(cid):
            why = error or ('took too long' if late else 'reward screen changed')
            self.why = why
            self.dismiss()
            self.timing('nothing shown: ' + why)
            return                              # the gate tries again while the screen is still there
        self.gate.success()
        try:
            self.draw(cid, result)
            self.start_watch()
        except (OSError, ValueError):
            self.dismiss()

    def expire(self, cid):
        self.hide = None
        self.expired_id = cid
        self.why = 'display time over'
        self.dismiss()

    def dismiss(self):
        if self.hide:
            self.root.after_cancel(self.hide)
            self.hide = None
        if self.shown_at and self.markers.windows:
            self.timing('hidden after %.1f s: %s' % (time.monotonic() - self.shown_at, self.why or 'new reading'))
        self.shown_at = self.why = None
        self.markers.clear()

    # ---------- tray and settings ----------
    def command(self, line):
        if line == 'exit':
            self.close()
        elif line == 'settings':
            import window
            if self.window is None or not self.window.alive():
                self.window = window.SettingsWindow(self)
            self.window.raise_()

    def apply(self, values):
        try:
            self.options = settings.save(HOME / 'settings.json', values)
        except OSError:
            self.options = settings.validated(values)      # still applies now, even if it could not be saved
        self.markers.options = self.options


def main():
    root = tk.Tk()
    root.withdraw()
    app = App(root)
    app.start()
    def commands():
        for line in sys.stdin:
            root.after(0, app.command, line.strip())
        root.after(0, app.close)
    Thread(target=commands, daemon=True).start()
    root.mainloop()


if __name__ == '__main__':
    main()
