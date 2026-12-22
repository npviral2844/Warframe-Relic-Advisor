"""Lite app: settings, the pick rule, what is drawn, when it appears and disappears. Offline; no game, no network."""
import gzip, json, os, pathlib, shutil, sys, tempfile, time, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
APP = HERE.parent / "app"
sys.path.insert(0, str(APP)); sys.dont_write_bytecode = True
os.environ.setdefault("RELIC_ADVISOR_HOME", tempfile.mkdtemp(prefix="ra-lite-"))
import native, pick, providers, settings, relic


def quote(plat, age_hours=0):
    import datetime as dt
    t = providers.now() - dt.timedelta(hours=age_hours)
    q = providers.feed_quote({"n": "x", "p": plat, "v": 20}, {"provider": "wfinfo", "retrieved_at": providers.iso(t), "modified_iso": None}, providers.now())
    return q


def cards(*names):
    return [{"slot": i + 1, "item": n, "quantity": 1} for i, n in enumerate(names)]


class Settings(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(settings.DEFAULTS, {"duration": 10, "color_frame": "ffcf77", "color_price": "ffcf77"})

    def test_bad_values_fall_back(self):
        for raw in (None, [], {"duration": 1}, {"duration": 99}, {"duration": "10"}, {"color_frame": "ff00ff"}, {"color_price": "red"}):
            self.assertEqual(settings.validated(raw), settings.DEFAULTS, raw)

    def test_round_trip(self):
        p = pathlib.Path(tempfile.mkdtemp()) / "settings.json"
        settings.save(p, {"duration": 15, "color_frame": "#00FF00"})
        self.assertEqual(settings.load(p), {"duration": 15, "color_frame": "00ff00", "color_price": "ffcf77"})


class Pick(unittest.TestCase):
    def priced(self, **prices):
        names = list(prices)
        return pick.price_cards(cards(*names), {n: quote(v) for n, v in prices.items() if v is not None})

    def test_highest_plat_wins_even_by_a_little(self):
        self.assertEqual(pick.best(self.priced(a=3.3, b=3.4, c=1.0)), [2])

    def test_equal_prices_frame_both(self):
        self.assertEqual(pick.best(self.priced(a=3.0, b=3.0)), [1, 2])

    def test_no_frame_when_a_reward_has_no_price(self):
        self.assertEqual(pick.best(self.priced(a=30.0, b=None)), [])

    def test_forma_is_never_priced_and_does_not_block_the_pick(self):
        c = pick.price_cards(cards("Forma Blueprint", "a"), {"forma blueprint": quote(99), "a": quote(2.0)})
        self.assertEqual((c[0]["plat"], c[0]["special"], pick.best(c)), (None, True, [2]))

    def test_expired_quotes_are_not_shown(self):
        old = quote(5.0); old = dict(old, quoted_at="2020-01-01T00:00:00+00:00")
        self.assertIsNone(pick.price_cards(cards("a"), {"a": old})[0]["plat"])


class Recorder(native.Markers):
    def __init__(self):
        super().__init__()
        self.rect, self.drawn = (0, 0, 2560, 1440), []

    def clear(self): self.windows.clear(); self.drawn = []
    def frame(self, center): self.drawn.append(("frame", center)); self.windows.append(1)
    def badge(self, center, text, strong): self.drawn.append(("badge", center, text, strong)); self.windows.append(1)


class Drawing(unittest.TestCase):
    def test_a_badge_per_card_and_one_frame(self):
        m = Recorder()
        c = [{"slot": 1, "plat": 3.4, "special": False, "stale": False}, {"slot": 2, "plat": None, "special": True, "stale": False},
             {"slot": 3, "plat": 2.0, "special": False, "stale": True}]
        m.show(c, [1], [10, 20, 30])
        self.assertEqual(m.drawn, [("frame", 10), ("badge", 10, "3.4", True), ("badge", 20, "\u2014", False), ("badge", 30, "~2", False)])


class Root:
    def __init__(self): self.jobs, self.n = {}, 0
    def after(self, ms, fn, *a):
        self.n += 1; self.jobs[self.n] = (ms, fn, a); return self.n
    def after_cancel(self, i): self.jobs.pop(i, None)
    def run(self, fn):
        for i, (ms, f, a) in list(self.jobs.items()):
            if f == fn: del self.jobs[i]; f(*a)


OWNER = (1, (0, 0, 2560, 1440))


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.root = Root()
        self.app = a = relic.App(self.root, offline=True)
        a.markers = Recorder()
        a.options = dict(settings.DEFAULTS)
        a.owner, a.sig, a.centers, a.busy, a.capture_id = OWNER, "sig", [1280], True, 1
        self.on_screen = True
        a.same_screen = lambda owner, sig: self.on_screen
        for p in (mock.patch.object(native, "client", lambda: OWNER), mock.patch.object(relic.geometry, "matches", lambda rect: self.on_screen)):
            p.start(); self.addCleanup(p.stop)
        self.result = ([{"slot": 1, "plat": 3.0, "special": False, "stale": False}], [1], [1280])

    def hides(self):
        return [ms for ms, f, _ in self.root.jobs.values() if f == self.app.expire]

    def test_shown_for_exactly_the_set_time_once(self):
        self.app.preview(1, self.result)
        self.app.complete(1, time.monotonic(), self.result, None)
        self.assertEqual(self.hides(), [10000])            # refreshing prices does not restart the clock
        self.assertTrue(self.app.markers.drawn)
        self.root.run(self.app.expire)
        self.assertEqual(self.app.markers.drawn, [])

    def test_time_over_before_live_prices_arrive_stays_hidden(self):
        self.app.preview(1, self.result)
        self.root.run(self.app.expire)
        self.app.complete(1, time.monotonic(), self.result, None)
        self.assertEqual((self.app.markers.drawn, self.app.gate.accepted), ([], True))

    def test_screen_gone_clears_the_overlay(self):
        self.app.preview(1, self.result)
        self.on_screen = False
        self.app.watch()
        self.assertEqual(self.app.markers.drawn, [])

    def test_changed_rewards_are_never_drawn(self):
        self.on_screen = False
        self.app.complete(1, time.monotonic(), self.result, None)
        self.assertEqual((self.app.markers.drawn, self.app.gate.accepted), ([], False))

    def test_failed_or_late_reading_shows_nothing_and_can_retry(self):
        for start, error in ((time.monotonic(), "1 reward(s) not recognized"), (time.monotonic() - 60, None)):
            self.app.busy = True
            self.app.complete(1, start, None if error else self.result, error)
            self.assertEqual((self.app.markers.drawn, self.app.gate.accepted), ([], False))


class SameRewards(unittest.TestCase):
    CENTERS = [794, 1118, 1442, 1766]

    @staticmethod
    def ink(*shapes):
        """One signature; shapes: per card (first pixel column offset, number of pixels)."""
        px = {row * 1400 + c - 580 - 100 + off + k % 200 for c, (off, n) in zip(SameRewards.CENTERS, shapes)
              for k in range(n) for row in (k // 200,)}
        return (frozenset(px),)

    def check(self, *now):
        return relic.compare(self.ink(*[(0, 1500)] * 4), self.ink(*now), self.CENTERS)[1]

    def test_unchanged(self):
        self.assertTrue(self.check(*[(0, 1500)] * 4))

    def test_a_hovered_card_keeps_the_tags(self):
        self.assertTrue(self.check((0, 1500), (0, 1500), (0, 1500), (0, 108)))

    def test_different_text_on_a_card_is_a_new_screen(self):
        self.assertFalse(self.check((0, 1500), (0, 1500), (0, 1500), (0, 700)))
        self.assertFalse(self.check((40, 1500), (0, 1500), (0, 1500), (0, 1500)))

    def test_all_names_gone_is_not_the_same_screen(self):
        self.assertFalse(self.check(*[(0, 20)] * 4))


class Helper(unittest.TestCase):
    """The real recognize.exe on synthetic bands, through the same strict parser the app uses."""
    NAMES = ["Acceltra Prime Barrel", "Nova Prime Systems Blueprint", "Mag Prime Chassis Blueprint", "Volt Prime Neuroptics Blueprint"]

    def read(self, fixture, n):
        import subprocess
        d = pathlib.Path(tempfile.mkdtemp(prefix="ra-ocr-")); self.addCleanup(shutil.rmtree, d, True)
        (d / "band.bmp").write_bytes(gzip.decompress((HERE / "fixtures" / "ocr" / (fixture + ".bmp.gz")).read_bytes()))
        (d / "names.txt").write_text("\n".join(sorted(self.NAMES)), encoding="utf8")
        out = subprocess.run([str(APP / "recognize.exe"), str(d / "names.txt"), str(d / "band.bmp")], capture_output=True, timeout=60, check=True)
        return relic.parse_helper(json.loads(out.stdout), n, self.NAMES)

    def test_four_cards(self):
        self.assertEqual([c["item"] for c in self.read("full-4", 4)], self.NAMES)

    def test_reward_outside_the_detected_layout_is_rejected(self):
        with self.assertRaises(ValueError):
            self.read("full-4", 3)


if __name__ == "__main__":
    unittest.main()
