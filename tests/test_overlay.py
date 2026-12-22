"""Overlay and pick rules added in 2.1: tag measuring, BEST label, ducat tie-break, defaults. Offline; nothing is drawn."""
import pathlib, sys, unittest
APP = pathlib.Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP)); sys.dont_write_bytecode = True
import intel, native, settings

PLATE, GOLD, ART = (29, 19, 20), (90, 170, 200), (43, 32, 25)   # BGR


def band(marks, plate_end=native.TAG_W):
    """A synthetic tag band: flat plate up to plate_end, art after it, gold text in the given column ranges."""
    w, h = native.TAG_W, native.TAG_H
    px = bytearray()
    for y in range(h):
        for x in range(w):
            gold = 8 <= y < 20 and any(a <= x < b for a, b in marks)
            px += bytes(GOLD if gold else (PLATE if x < plate_end else ART)) + b"\xff"
    return bytes(px)


class TagRight(unittest.TestCase):
    def test_measures_icon_and_text(self):
        self.assertEqual(native.tag_right(band([(12, 36), (48, 148)])), 147)

    def test_no_tag(self):
        self.assertIsNone(native.tag_right(band([])))
        self.assertIsNone(native.tag_right(band([(90, 150)])))     # art in the middle is not a tag

    def test_gold_art_after_the_plate_is_ignored(self):
        self.assertEqual(native.tag_right(band([(12, 36), (48, 146), (160, 200)], plate_end=157)), 145)


def card(slot, plat, ducats):
    return {"slot": slot, "plat": plat, "ducats": ducats, "special": False}


def pick(cards, **prefs):
    bp = {"slots": intel._top(cards, "plat"), "confirmed": True, "rule": "plat"}
    bd = {"slots": intel._top(cards, "ducats"), "confirmed": True, "rule": "ducats"}
    return intel.headline(cards, bp, bd, {"slots": [], "confirmed": False, "rule": ""}, prefs)


class TieBreak(unittest.TestCase):
    def test_near_equal_price_goes_to_more_ducats(self):
        h = pick([card(1, 3.4, 15), card(2, 2.5, 45)])
        self.assertEqual((h["slots"], h.get("tie")), ([2], True))

    def test_exact_price_tie_goes_to_more_ducats(self):
        h = pick([card(1, 10.0, 15), card(2, 10.0, 45)])
        self.assertEqual(h["slots"], [2])

    def test_clear_price_lead_wins(self):
        h = pick([card(1, 6.5, 15), card(2, 2.8, 45)])
        self.assertEqual((h["slots"], h.get("tie")), ([1], None))

    def test_top_price_with_most_ducats_is_plain_best(self):
        h = pick([card(1, 6.5, 45), card(2, 6.0, 15)])
        self.assertEqual((h["slots"], h.get("tie")), ([1], None))

    def test_equal_ducats_go_to_the_higher_price(self):
        h = pick([card(1, 2.0, 45), card(2, 9.0, 45), card(3, 1.0, 15)], headline="Ducats")
        self.assertEqual(h["slots"], [2])


class Recorder(native.Markers):
    """Records what would be drawn instead of creating windows."""
    def __init__(self):
        super().__init__()
        self.labels, self.warned = [], []
        self.rect, self.centers = (0, 0, 2560, 1440), [796, 1118]

    def clear(self): pass
    def frame(self, *a): pass
    def stack(self, *a): pass
    def collect(self, *a, **k): pass
    def strip(self, *a): pass
    def tag_center(self, center): return None
    def best(self, center, text, shade, raised): self.labels.append(text)
    def warn(self, message): self.warned.append(message)


def result(plats, confirmed):
    cards = [{"slot": i + 1, "plat": p, "ducats": 15, "special": False, "needed": False, "fresh": "fresh"} for i, p in enumerate(plats)]
    return {"cards": cards, "headline": {"slots": [1], "kind": "plat", "confirmed": confirmed},
            "best_plat": {"slots": [1]}, "best_ducats": {"slots": []}, "collection": {"slots": []}}


class BestLabel(unittest.TestCase):
    def draw(self, res, **options):
        m = Recorder()
        m.options = dict(settings.DEFAULTS, **options)
        m.show(res)
        return m

    def test_minor_doubt_is_quiet(self):
        m = self.draw(result([3.4, 2.5], False))
        self.assertEqual((m.labels, m.warned), (["BEST PLAT"], []))

    def test_missing_price_is_flagged(self):
        m = self.draw(result([3.4, None], False))
        self.assertEqual(m.labels, ["BEST PLAT ?"])
        self.assertEqual(len(m.warned), 1)

    def test_highlight_can_be_turned_off(self):
        self.assertEqual(self.draw(result([3.4, 2.5], True), show_best=False).labels, [])


class Defaults(unittest.TestCase):
    def test_value_first(self):
        d = settings.DEFAULTS
        self.assertEqual((d["show_best"], d["show_set"], d["show_volume"], d["duration"]), (True, False, False, 10))


if __name__ == "__main__":
    unittest.main()
