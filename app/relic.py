import sys
sys.dont_write_bytecode = True
import native, geometry, os
import settings
from detector import Gate
import tkinter as tk
from pathlib import Path
from threading import Thread
from datetime import datetime, timezone, timedelta
import tempfile, time, subprocess, json

APP = Path(__file__).resolve().parent
import paths
HOME = paths.profile_dir()      # validated before anything is created or written: refuses game folders, links, the application folder
import refresh, advisor, providers, catalog, intel, store as storemod
from intel import NONTRADE
refresh.ROOT = HOME
refresh.CACHE = HOME / 'cache.json'
refresh.MARKET = HOME / 'market-prices.json'
refresh.MAP_PATH = HOME / 'relic-ids-cache.json'
refresh.LOG = HOME / 'refresh.log'
providers.STATE = HOME / 'providers.json'
providers.QUOTES = HOME / 'quotes.json'
catalog.PATH = HOME / 'catalog.json'
USERDATA = HOME / 'userdata.json'
VERSION = '2.1.0'
DEADLINE = 5.0          # seconds from trigger to a displayed result, quotes included; later results are rejected
QUOTE_BUDGET = 2.0      # share of that spent on live market requests during a capture


HELPER_SLOTS = 4      # recognize.exe ALWAYS reports four slot records (src/recognize.cs: `for(int i=0;i<4;i++)`), blank slots included


def parse_helper(doc, n, names):
    """Native contract of recognize.exe (v0.1.0): exactly four records, slot 1..4, in order. geometry.band() places the n
    detected cards in slots 1..n and leaves the rest blank, so a correct read has slots n+1..4 empty (no label, no text).
    Cards are trimmed to n ONLY after proving that nothing was read outside the detected layout: a reward in a trailing
    slot means the layout and the reading disagree, and the whole read is rejected, never silently truncated.
    Every record is also checked: item must be an exact catalog name (or Forma Blueprint), quantity 1 (2 only for Forma),
    unknown means item and quantity are both null. Returns the n cards, or raises ValueError."""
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


def recognize(cache, owner, deadline=None, sig=None):
    # The existing executable needs paths. Restrict its inputs to the name band and catalog and suppress console
    # creation when launched via pythonw. `deadline` is an absolute time.monotonic() value: the helper gets what is left.
    names = sorted(r['name'] for r in cache['records'].values())
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        image = Path(tmp) / 'band.bmp'
        catalog_txt = Path(tmp) / 'names.txt'
        if native.client() != owner: raise ValueError('Focus changed')
        centers, data, seen = geometry.band_ex(owner[1])
        if sig is not None and not geometry.similar(sig, seen):
            raise ValueError('Reward screen changed')      # the pixels the OCR reads are not the screen that was detected
        image.write_bytes(data)
        catalog_txt.write_text('\n'.join(names), encoding='utf8')
        timeout = 4 if deadline is None else min(4, deadline - time.monotonic())
        if timeout <= 0.25: raise ValueError('Capture time budget spent')
        out = subprocess.run([str(refresh.ENGINE / 'recognize.exe'), str(catalog_txt), str(image)],
                             check=True, timeout=timeout, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return centers, parse_helper(json.loads(out.stdout), len(centers), names)

class Utility:
    """Controller: capture pipeline, background refresh, and the data the window shows."""

    def __init__(self, root, offline=False):
        import ui
        self.root = root
        self.options = settings.load(HOME / 'settings.json')
        self.active_shortcut = self.options['shortcut']
        self.markers = native.Markers()
        self.markers.options = self.options
        self.gate = Gate()
        self.store = storemod.Store(USERDATA)
        self.cache = refresh.load()
        self.cat = catalog.load()
        self.watch_timer = self.hide = self.recheck = None
        self.auto_capture = False
        self.offline = offline
        self.busy = False
        self.refreshing = False
        self.last_manual = 0.0
        self.short = 'Starting shortcut…'
        self.note = 'Checking prices…' if not offline else 'Offline test'
        self.entry = None
        self.generation = 0
        self.capture_id = 0
        self.display_owner = None
        self.screen_event = None            # {'owner','sig','names','id'}: the one history entry of the reward screen on display
        self.last = None
        root.title('Relic Advisor')
        self.ui = ui.MainWindow(root, self)
        scale = 1.0
        try:
            scale = max(1.0, native.u.GetDpiForSystem() / 96)
            root.tk.call('tk', 'scaling', 96 * scale / 72)
        except Exception:
            pass
        sw, sh = native.u.GetSystemMetrics(0), native.u.GetSystemMetrics(1)
        w, h = min(1120, sw - 40), min(900, sh - 90)
        root.minsize(min(1060, w), min(700, h))
        root.geometry('%dx%d+%d+%d' % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 3)))
        root.protocol('WM_DELETE_WINDOW', root.withdraw)
        root.bind('<Unmap>', lambda e: root.after_idle(root.withdraw) if e.widget == root and root.state() == 'iconic' else None)
        root.after(100, lambda: native.shortcut(root, self.trigger, self.ready, settings.KEYS[self.active_shortcut]))
        if not offline: self.start_watch()
        self.update_cache()
        self.banner()

    # ---------- lifecycle / status ----------
    def close(self):
        for t in (self.watch_timer, self.recheck, self.hide):
            if t is not None: self.root.after_cancel(t)
        self.watch_timer = self.recheck = self.hide = None
        self.markers.clear()
        self.root.destroy()

    def ready(self, ok):
        self.short = self.active_shortcut if ok else 'Shortcut busy · use button'
        self.banner()

    def banner(self):
        if not self.offline:
            print(('ON' if self.options['auto'] else 'Paused') + ' | ' + self.note + ' | ' + self.short, flush=True)
        changed = ' (restart to apply)' if self.options['shortcut'] != self.active_shortcut else ''
        self.ui.set_mode('Auto %s  ·  %s%s' % ('ON' if self.options['auto'] else 'OFF', self.short, changed))

    def status_line(self):
        """(text, level). Describes where prices can come from right now, in plain words."""
        t = providers.now()
        c = self.cache
        feed = refresh.health(c, t)['prices'] if c else {'state': 'unavailable', 'hours': None, 'status': 'never', 'error': None}
        # A catalog says warframe.market is KNOWN, not that it is answering: availability comes from the provider's own
        # recorded outcomes (cooldown, repeated failures), shown with the last success and the last failure.
        ms = providers.market_status(t) if self.cat else None
        market = bool(ms and ms['available'])
        paused = (' · ' + ms['note']) if (ms and not ms['available']) else ''
        if feed['state'] == 'current':
            return 'Prices current · WFInfo feed %s%s%s' % (self.age_text(feed['hours']), ' + live market quotes' if market else '', paused), 'ok' if not paused else 'warn'
        if market:
            why = (' (feed %s)' % providers.why(feed['error'])) if feed['status'] == 'failed' else ''
            if not ms['last_ok']: why += ' (not yet confirmed: no live quote has succeeded)'
            return 'Live market quotes per reward%s' % why, 'warn' if feed['status'] == 'failed' else 'ok'
        if feed['state'] in ('stale',):
            return 'Prices stale (%d h) · no live source%s' % (round(feed['hours']), paused), 'bad'
        return 'Prices unavailable · no live source%s' % paused, 'bad'

    @staticmethod
    def age_text(h):
        return 'just now' if h is None or h < 0.1 else '%d min old' % round(h * 60) if h < 1.5 else '%.0f h old' % h

    # ---------- background refresh ----------
    def update_cache(self, force=False):
        if self.offline or self.refreshing: return
        self.refreshing = True
        self.ui.set_refreshing(True)
        self.ui.set_status('Refreshing data…', 'busy')
        def worker():
            problems = []
            try:
                cat, cnote = catalog.refresh(force=force)
                if cnote.startswith('refresh failed') or cnote.startswith('waiting'): problems.append('catalog ' + cnote)
                refresh._FORCE = force
                cache, status = refresh.refresh(force=force)
                if status.startswith(('partial', 'refresh failed')): problems.append(status)
            except Exception as e:
                cat, cache = self.cat, self.cache
                problems.append('refresh error: %s' % e)
            self.root.after(0, self.updated, cache, cat, problems)
        Thread(target=worker, daemon=True).start()

    def updated(self, cache, cat, problems):
        self.refreshing = False
        if cache: self.cache = cache
        if cat: self.cat = cat
        self.ui.set_refreshing(False)
        text, level = self.status_line()
        self.note = text
        self.ui.set_status(text, level)
        self.banner()
        if self.recheck: self.root.after_cancel(self.recheck)
        self.recheck = self.root.after(3600000, self.update_cache)   # hourly; each source decides if it is due
        self.ui.tab_changed()

    def refresh_now(self):
        gap = time.monotonic() - self.last_manual
        if gap < providers.MANUAL_MIN_GAP:
            self.ui.set_status('Refreshed %d s ago — wait a moment before refreshing again' % gap, 'warn')
            return
        self.last_manual = time.monotonic()
        self.update_cache(force=True)

    # ---------- capture ----------
    def capture(self):
        if not self.busy:
            self.root.withdraw()
            self.root.after(2000, self.trigger)

    def watching(self):
        """The header region is sampled (500 ms) while auto mode is on, an overlay is up, a read is in flight, or a
        reward screen is remembered: any of those must notice the screen leaving, whether or not auto mode is on."""
        return bool(self.options['auto'] or self.markers.windows or self.busy or getattr(self, 'screen_event', None))

    def start_watch(self):
        if self.watch_timer is None and self.watching():
            self.watch_timer = self.root.after(250 if self.options['auto'] and not self.markers.windows else 500, self.watch)

    def watch(self):
        self.watch_timer = None
        try:
            if not self.watching(): return
            owner = native.client()
            match = bool(owner and geometry.matches(owner[1]))
            if not match:
                self.seen_at = None
                if owner: self.screen_event = None    # the game is in front without the screen: the next one is new
            elif getattr(self, 'seen_at', None) is None:
                self.seen_at = time.monotonic()
            if self.markers.windows and (not match or owner != self.display_owner):
                self.dismiss()
            elif self.markers.windows and getattr(self, 'display_sig', None) is not None and not self.same_screen(owner, self.display_sig):
                self.dismiss()              # a reward in ANY slot changed under a shown overlay: stop recommending it
            if self.busy and (not match or owner != getattr(self, 'display_owner', owner)):
                self.capture_id += 1        # the reward screen went away mid-read (manual or automatic): whatever arrives is for a screen that is gone
            if self.options['auto'] and self.gate.observe(owner, match, time.monotonic(), self.busy):
                self.trigger(automatic=True)
        except (OSError, ValueError):
            self.gate.reset()
            self.screen_event = None
            if self.busy: self.capture_id += 1
            self.dismiss()
        finally:
            self.start_watch()

    def trigger(self, automatic=False):
        if self.busy: return
        if not automatic and self.root.state() == 'normal' and self.root.focus_displayof():
            self.capture()
            return
        owner = native.client()
        sig = None
        try:
            supported = owner and geometry.matches(owner[1])
            if supported:
                sig = geometry.signature(owner[1])       # identity of THIS reward band, compared again before anything is shown
                supported = sig is not None
        except (OSError, ValueError):
            supported = False
        if not supported:
            self.dismiss()
            self.ui.show_result(None, 'No supported Warframe reward screen detected.')
            return
        generation = self.generation
        self.auto_capture = automatic
        self.dismiss()
        self.capture_id += 1
        cid = self.capture_id
        self.entry = None                  # nothing from an earlier screen may be selected while this one is read
        self.ui.refresh_take_buttons()
        self.busy = True
        self.ui.set_busy(True)
        self.display_owner = owner
        start = time.perf_counter()
        deadline = time.monotonic() + DEADLINE     # ONE absolute deadline for helper, pacing, requests and body reads
        if not self.offline: self.start_watch()    # a manual read is watched too, so a vanished screen invalidates it
        self.update_cache()
        def worker():
            result = centers = error = None
            try:
                cache = self.cache or refresh.load()
                if cache is None: raise ValueError('no cache')
                try:
                    centers, cards = recognize(cache, owner, deadline, sig)
                except Exception as e:
                    if str(e) == 'Reward screen changed': raise ValueError('Reward screen changed')
                    if self.offline:
                        import traceback; traceback.print_exc()
                    raise ValueError('Check reward layout or English OCR')
                cat = self.cat or catalog.load()
                keys = [advisor.key(c['item']) for c in cards if c.get('item')]
                budget = max(0.0, min(QUOTE_BUDGET, deadline - time.monotonic() - 1.0))    # keep a second to evaluate and draw
                ocr_done = time.perf_counter()
                def priced(share):
                    cache2, quotes, notes = refresh.with_prices(cache, keys, catalog_=cat, budget=share, deadline=deadline)
                    return intel.evaluate(cards, cache2, cat, quotes, notes, self.store, self.options)
                quick = priced(0.0)          # saved prices, ducats and tags only: no request is made with a zero budget
                self.root.after(0, self.preview, owner, generation, quick, centers, cid, sig)
                self.timing('ocr %.0f ms, local result %.0f ms' % ((ocr_done - start) * 1000, (time.perf_counter() - start) * 1000))
                try:
                    result = priced(budget)
                except Exception:
                    result = quick           # a failed price lookup never takes the local facts off the screen
            except ValueError as e:
                error = str(e) if str(e) != 'no cache' else 'No price data yet · check connection'
            except Exception:
                error = 'Reward data unavailable'
            self.root.after(0, self.complete, owner, start, generation, result, centers, error, cid, sig)
        Thread(target=worker, daemon=True).start()

    def timing(self, text):
        """Local step timings (no names, no screen data), so a late overlay can be measured. Kept small."""
        try:
            path = HOME / 'timing.log'
            old = path.read_text(encoding='utf8')[-20000:] if path.exists() else ''
            path.write_text(old + '%s %s\n' % (time.strftime('%H:%M:%S'), text), encoding='utf8')
        except (OSError, ValueError):
            pass

    def preview(self, owner, generation, result, centers, cid, sig):
        """Draw what is known locally while live prices are still loading. Logs nothing and binds no selection;
        complete() replaces it. Same screen checks as the final result."""
        try:
            if not (self.busy and generation == self.generation and cid == self.capture_id and result['layout_ok']
                    and all(c['recognized'] for c in result['cards']) and native.client() == owner
                    and geometry.matches(owner[1]) and (sig is None or self.same_screen(owner, sig))):
                return
            self.markers.rect = owner[1]
            self.markers.centers = centers
            self.display_sig = sig
            self.markers.show(result, '')
            seen = getattr(self, 'seen_at', None)
            if seen: self.timing('overlay drawn %.0f ms after the reward header was first seen' % ((time.monotonic() - seen) * 1000))
            self.start_watch()
        except (OSError, ValueError):
            self.dismiss()

    def dismiss(self):
        if self.hide:
            self.root.after_cancel(self.hide)
            self.hide = None
        self.markers.clear()

    def same_screen(self, owner, sig):
        """True only if the reward band on screen NOW is the one that was captured: a matching header and an unchanged
        window do not prove the same rewards are still showing."""
        try:
            return geometry.similar(sig, geometry.signature(owner[1]))
        except (ValueError, OSError):
            return False

    def complete(self, owner, start, generation, result, centers, error, cid=None, sig=None):
        self.busy = False
        self.ui.set_busy(False)
        elapsed = time.perf_counter() - start
        warning = error or ''
        seconds = self.options['duration']
        try:
            valid = generation == self.generation and (cid is None or cid == self.capture_id) and native.client() == owner and geometry.matches(owner[1]) \
                and (sig is None or self.same_screen(owner, sig))
        except (ValueError, OSError):
            valid = False
        if not valid:
            self.entry = self.last = None
            self.ui.show_result(None, 'Reward screen changed')
            self.dismiss()
            return
        self.markers.rect = owner[1]
        self.display_sig = sig
        self.markers.centers = centers or []
        if result and not warning:
            if not result['layout_ok']: warning = 'Unsupported layout'
            elif not any(c['recognized'] for c in result['cards']): warning = 'No rewards recognized'
        if owner != native.client() or elapsed > DEADLINE:
            warning = 'Screen changed or capture delayed · retry'
        recognized_all = bool(result and all(c['recognized'] for c in result['cards']))
        if self.auto_capture and not recognized_all and self.gate.attempts < 3:
            # incomplete automatic read: the gate retries. Nothing is shown, logged or made selectable for it.
            return
        if result and not warning and not recognized_all:
            # Fail closed at the last attempt (and for a manual read): an incomplete screen is never an actionable record.
            warning = '%d reward(s) not recognized · nothing recorded · retry' % sum(1 for c in result['cards'] if not c['recognized'])
        if not warning and recognized_all and (self.auto_capture or (owner == self.gate.owner and self.gate.hits)):
            self.gate.success()                 # only a read that was complete AND on time consumes the gate
        self.entry = self.last = None
        if warning:
            self.ui.show_result(None, warning)
        else:
            self.log_history(result, owner, sig)   # binds the "I took this one" buttons to THIS capture only
            self.last = result
            self.ui.show_result(result)
            if self.options['clipboard']: self.copy_prices(result)
        try:
            if owner == native.client():
                self.markers.show(result, warning)
                self.start_watch()
                self.hide = self.root.after(2200 if warning else int(1000 * seconds), self.dismiss)
        except OSError:
            self.dismiss()
            self.ui.show_result(None, 'Indicator unavailable')

    def copy_prices(self, result):
        text = ' | '.join('%s (%s)' % (c['item'] or '?', '?' if c['special'] else ('%gp' % c['plat'] if c['plat'] is not None else '?')) for c in result['cards'])
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
        except tk.TclError:
            pass

    def store_op(self, fn, *args):
        """Run a user-data change. A failed save leaves memory and disk unchanged; say so instead of hiding it."""
        try:
            fn(*args)
            return True
        except (OSError, ValueError) as e:
            self.ui.set_status('Not saved: %s' % (e.strerror or e), 'bad')
            return False

    def log_history(self, result, owner=None, sig=None):
        """One reward screen, one history entry: a repeated capture of the same visible offer (same window, same rewards,
        same reward band, no screen loss in between) re-binds to the entry it already has instead of adding another."""
        names = tuple(c['item'] or '?' for c in result['cards'])
        ev = getattr(self, 'screen_event', None)
        if ev and sig is not None and time.monotonic() - ev.get('at', 0) < 30 and ev['owner'] == owner and ev['names'] == names and geometry.similar(ev['sig'], sig):
            same = next((x for x in self.store.data['history'] if x['id'] == ev['id']), None)
            if same is not None:
                self.entry = same
                self.ui.refresh_take_buttons()
                return
        rows = [{'name': c['item'] or '?', 'plat': c['plat'], 'ducats': c['ducats'], 'quantity': c['quantity'], 'countable': c['countable']} for c in result['cards']]
        try:
            self.entry = self.store.log_result(rows)
            if sig is not None: self.screen_event = {'owner': owner, 'sig': sig, 'names': names, 'id': self.entry['id'], 'at': time.monotonic()}
        except (OSError, ValueError) as e:
            self.entry = None
            self.ui.set_status('History not saved (%s); selections for this screen are disabled' % (getattr(e, 'strerror', None) or e), 'warn')
        self.ui.refresh_take_buttons()

    def took(self, slot):
        entry, last = self.entry, self.last
        if entry is None or last is None: return      # nothing is bound to the screen on show (stale or never saved)
        if not self.store_op(self.store.take, entry, slot): return
        r = intel.evaluate([{'slot': c['slot'], 'item': c['item'], 'quantity': c['quantity']} for c in last['cards']], self.cache, self.cat,
                           {advisor.key(c['item']): c['quote'] for c in last['cards'] if c['quote']}, {}, self.store, self.options)
        self.last = r
        self.ui.show_result(r)
    # ---------- commands from the tray launcher ----------
    def command(self, line):
        if line == 'exit':
            self.close()
        elif line == 'toggle':
            self.apply_settings(dict(self.options, auto=not self.options['auto']))
        elif line == 'capture':
            self.capture()
        elif line in ('last', 'settings'):
            self.root.deiconify()
            self.root.lift()
            self.ui.nb.select(self.ui.pages['Settings' if line == 'settings' else 'Rewards'])

    # ---------- settings ----------
    def apply_settings(self, values):
        self.generation += 1
        self.options = settings.save(HOME / 'settings.json', values)
        self.markers.options = self.options
        self.gate.reset()
        self.dismiss()
        self.banner()
        if self.options['auto'] and not self.offline: self.start_watch()
        elif self.watch_timer is not None:
            self.root.after_cancel(self.watch_timer)
            self.watch_timer = None

    # ---------- data for the window ----------
    def price_of(self):
        """Callable key -> platinum from the same age-aware selector the reward screen uses (providers.usable_candidates):
        the youngest usable of {stored market quote, bulk-table row}; None when neither has a known age under 72 h."""
        t = providers.now()
        qs = providers.load_quotes()
        c = self.cache or {}
        rows = c.get('price_rows') or {}
        meta = refresh.price_meta(c) if c else None
        table = dict(meta, rows=rows) if meta else {}
        def f(k):
            best = providers.youngest(providers.usable_candidates(qs.get(k), rows.get(k), table, t), t)
            return best['plat'] if best else None
        return f

    def price_basis(self):
        """Plain statement of how old the prices behind relic values are."""
        t = providers.now()
        c = self.cache or {}
        meta = refresh.price_meta(c) if c else None
        a = providers.age_s((meta or {}).get('modified_iso') or (meta or {}).get('retrieved_at'), t)
        table = 'WFInfo table %s' % ('%d h old' % round(a / 3600) if a > 5400 else 'current') if c.get('price_rows') and a is not None and 0 <= a <= 3 * 86400 else 'no usable price table'
        q = providers.load_quotes()
        fresh = sum(1 for x in q.values() if providers.freshness(x, t) in ('fresh', 'current'))
        return 'prices: %s + %d live market quotes' % (table, fresh)

    def relic_rows(self, ref):
        c = self.cache
        if not c or not c.get('relic_rewards'): return None
        if 'relic_probs' not in c: return []        # odds not fetched yet (or an older cache): no values are shown, never guessed
        return intel.relic_rows(refresh.effective(c), self.cat, self.price_of(), ref)

    def relic_detail(self, relic):
        c = refresh.effective(self.cache)
        probs, price = (c.get('relic_probs') or {}).get(relic), self.price_of()
        by = {ref: intel.relic_value(relic, probs, c, self.cat, price, ref) for ref in intel.REFINEMENTS}
        return {'value': by['Radiant'], 'by_ref': by, 'gain': intel.refinement_gain(relic, probs, c, self.cat, price)}

    def price_relic(self, relic, done):
        """Fetch live quotes for one relic's rewards into the quote store only. The shared cache is never replaced by
        this worker; `done(failed)` receives the notes of rewards that could not be quoted."""
        names = [n for n in self.cache['relic_rewards'][relic]]
        cache, cat = self.cache, self.cat
        def worker():
            failed = {}
            try:
                keys = [advisor.key(n) for n in names]
                _, quotes, notes = refresh.with_prices(cache, keys, catalog_=cat)
                # Report only what ended UNPRICED. A live attempt that failed but fell back to a usable stored price is not
                # a failure of the result and is not described as one.
                failed = {n: notes.get(k) or 'no usable price' for n, k in zip(names, keys) if quotes.get(k) is None and not NONTRADE.match(n.strip())}
            except Exception as e:
                failed = {'*': 'price request failed: %s' % e}
            self.root.after(0, done, failed)
        Thread(target=worker, daemon=True).start()
    def collection_rows(self, q, flt):
        if not self.cat: return None
        out = []
        for k, e in self.cat['equipment'].items():
            if q and q not in e['name'].casefold(): continue
            owned = sum(1 for p in set(e['parts']) if self.store.owned(self.cat['items'][p]['name']))   # DISTINCT parts held, not copies
            m, w = self.store.is_mastered(e['name']), self.store.is_wanted(e['name'])
            if (flt == 'Incomplete' and owned == len(e['parts'])) or (flt == 'Not mastered' and m) or (flt == 'Mastered' and not m) or (flt == 'Wanted' and not w): continue
            out.append({'key': k, 'name': e['name'], 'type': e.get('type'), 'owned': owned, 'total': len(e['parts']), 'mastered': m, 'wanted': w})
        return sorted(out, key=lambda r: r['name'])

    def equipment_detail(self, key):
        e = self.cat['equipment'][key]
        parts = [{'key': p, 'name': self.cat['items'][p]['name'], 'owned': self.store.owned(self.cat['items'][p]['name']), 'ducats': self.cat['items'][p]['ducats']} for p in e['parts']]
        return {'name': e['name'], 'parts': parts, 'mastered': self.store.is_mastered(e['name']), 'wanted': self.store.is_wanted(e['name'])}

    def _eq_name(self, key): return self.cat['equipment'][key]['name']
    def adjust_owned(self, part_key, d): return self.store_op(self.store.adjust, self.cat['items'][part_key]['name'], d)
    def set_owned(self, part_key, v): return self.store_op(self.store.set_owned, self.cat['items'][part_key]['name'], v)
    def set_mastered(self, key, flag): return self.store_op(self.store.set_mastered, self._eq_name(key), flag)
    def set_wanted(self, key, flag): return self.store_op(self.store.set_wanted, self._eq_name(key), flag)
    def history(self): return self.store.data['history']

    def clear_history(self):
        if self.store_op(self.store.clear_history):
            self.entry = None
            self.ui.refresh_take_buttons()

    def export(self, path): self.store.export_to(path)

    def import_(self, path, merge):
        self.store.import_from(path, merge)       # raises (nothing changed) on an invalid file; the caller shows it
        self.entry = None                          # the screen on display no longer matches the data: selections off
        self.ui.refresh_take_buttons()

    def open_folder(self): os.startfile(str(HOME))

    def data_info(self):
        t = providers.now()
        st = providers.state()
        h = refresh.health(self.cache, t) if self.cache else {}
        def e(name):
            s = st.get(name) or {}
            nxt = providers.parse_time(s.get('next_at'))
            return (ui_ago(s.get('ok_at'), t) if s.get('ok_at') else 'never', ('in %d min' % max(1, round((nxt - t).total_seconds() / 60))) if nxt and nxt > t else '—', providers.why(s['error']) if s.get('error') else '')
        rows = []
        for name, role, label in (('wfinfo_primary', 'Bulk prices (WFInfo feed)', 'WFInfo feed · warframestat'), ('wfinfo_secondary', 'Bulk prices (WFInfo backup)', 'WFInfo backup · duckdns'), ('catalog', 'Item list, ducats, equipment', 'warframe.market items')):
            last, nxt, prob = e(name)
            s = st.get(name) or {}
            rows.append({'name': label, 'role': role, 'state': 'failing' if s.get('fails') else 'ok' if s.get('ok_at') else 'untried', 'last': last, 'next': nxt, 'problem': prob})
        q = providers.load_quotes()
        newest = max((x['quoted_at'] for x in q.values() if x.get('quoted_at')), default=None)
        rows.append({'name': 'warframe.market quotes', 'role': 'Per-reward live prices', 'state': 'on demand', 'last': ui_ago(newest, t) if newest else 'never', 'next': '—', 'problem': ''})
        for n, role in (('drops', 'Relic rewards, availability'), ('world', 'Prime Resurgence offers')):
            x = h.get(n)
            if x: rows.append({'name': {'drops': 'Official drop tables', 'world': 'Official worldState'}[n], 'role': role, 'state': x['state'], 'last': self.age_text(x['hours']) if x['hours'] is not None else 'never', 'next': '—', 'problem': providers.why(x['error']) if x['error'] else ''})
        text, level = self.status_line()
        note = ('%s. Quotes distinguish when they were retrieved, the newest trade they contain and the window they average.  Manual refresh bypasses retry delays but is limited to once per %d s.' % (text, providers.MANUAL_MIN_GAP))
        return {'rows': rows, 'note': note, 'paths': 'Data folder: %s\nUser data: %s (rolling backup userdata.bak.json)\nApp version %s' % (HOME, USERDATA, VERSION)}


def ui_ago(iso_s, now):
    import ui
    return ui.ago(iso_s, now)


if __name__ == '__main__':
    root = tk.Tk()
    root.withdraw()
    win = Utility(root)
    def commands():
        for line in sys.stdin:
            root.after(0, win.command, line.strip())
        root.after(0, win.close)
    Thread(target=commands, daemon=True).start()
    root.mainloop()
