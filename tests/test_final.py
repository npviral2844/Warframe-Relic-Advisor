"""Regression tests for the final independent audit of 2.0.1-candidate (Final-audit.md).
Findings covered: redirected storage safety, reward-screen identity (per slot, same pixels as the OCR), concurrent provider
cooldowns (catalog, bulk table, market), duplicate rewards, OCR catalog compatibility (real catalog names, wrapped
"Blueprint" lines), packaging reproducibility (tests/test_build.py). Offline; loopback only; no game, no real profile.
Run: py -3.13 -I -B -m unittest discover -s tests"""
import ast, gzip, json, os, pathlib, shutil, subprocess, sys, tempfile, threading, unittest
HOME_TMP = tempfile.mkdtemp(prefix="ra-test-home3-")
os.environ.setdefault("RELIC_ADVISOR_HOME", HOME_TMP)
HERE = pathlib.Path(__file__).resolve().parent
APP = HERE.parent / "app"
sys.path.insert(0, str(APP)); sys.dont_write_bytecode = True
import advisor, catalog, geometry, paths, providers, refresh, store
import test_v2 as v2
import test_candidate2 as c2

H = v2.H


def junction(link, target):
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
    return r.returncode == 0


# ============================================================== redirected storage safety
class WriteSafety(v2.Env):
    def game(self):
        g = self.d / "steamapps" / "common" / "Warframe"
        g.mkdir(parents=True)
        return g

    def test_profile_inside_a_game_folder_is_refused_and_nothing_is_created(self):
        g = self.game()
        with self.assertRaises(paths.UnsafePath): paths.profile_dir({"RELIC_ADVISOR_HOME": str(g / "Relic Advisor")})
        self.assertFalse((g / "Relic Advisor").exists())

    def test_profile_next_to_game_files_is_refused_whatever_the_folder_is_called(self):
        odd = self.d / "games" / "x1"; odd.mkdir(parents=True); (odd / "Warframe.x64.exe").write_bytes(b"MZ")
        with self.assertRaises(paths.UnsafePath): paths.profile_dir({"RELIC_ADVISOR_HOME": str(odd / "Relic Advisor")})
        (self.d / "cfg").mkdir(); (self.d / "cfg" / "EE.cfg").write_text("x")
        with self.assertRaises(paths.UnsafePath): paths.profile_dir({"RELIC_ADVISOR_HOME": str(self.d / "cfg" / "profile")})

    def test_a_junction_into_a_game_folder_cannot_hide_the_destination(self):
        g = self.game(); link = self.d / "innocent"
        if not junction(link, g): self.skipTest("junctions cannot be created here")
        self.addCleanup(lambda: os.rmdir(link) if os.path.exists(link) else None)
        with self.assertRaises(paths.UnsafePath): paths.profile_dir({"RELIC_ADVISOR_HOME": str(link / "profile")})
        self.assertFalse((g / "profile").exists())
        s = store.Store(self.d / "u.json")
        with self.assertRaises(paths.UnsafePath): s.export_to(link / "x.json")
        self.assertFalse((g / "x.json").exists())

    def test_profile_inside_the_application_folder_is_refused(self):
        with self.assertRaises(paths.UnsafePath): paths.profile_dir({"RELIC_ADVISOR_HOME": str(paths.INSTALL_DIR / "scratch-profile")})
        with self.assertRaises(paths.UnsafePath): paths.profile_dir({"RELIC_ADVISOR_HOME": str(paths.APP_DIR)})
        self.assertFalse((paths.INSTALL_DIR / "scratch-profile").exists())

    def test_a_normal_profile_is_created(self):
        p = paths.profile_dir({"RELIC_ADVISOR_HOME": str(self.d / "Relic Advisor")})
        self.assertTrue(p.is_dir())
        self.assertEqual(paths.profile_dir({"LOCALAPPDATA": str(self.d)}), (self.d / "Relic Advisor").resolve())
        with self.assertRaises(paths.UnsafePath): paths.profile_dir({})

    def test_the_application_refuses_to_start_on_an_unsafe_profile(self):
        g = self.game()
        env = dict(os.environ, RELIC_ADVISOR_HOME=str(g / "Relic Advisor"), LOCALAPPDATA=str(self.d))
        r = subprocess.run([sys.executable, "-I", "-B", "-c", "import sys; sys.path.insert(0, %r); import relic" % str(APP)], env=env, capture_output=True, timeout=60)
        self.assertNotEqual(r.returncode, 0); self.assertIn(b"profile folder", r.stderr)
        self.assertFalse((g / "Relic Advisor").exists())

    def test_export_will_not_replace_a_file_that_is_not_an_export(self):
        s = store.Store(self.d / "u.json"); s.set_owned("p", 1)
        dummy = self.d / "dummy.json"; dummy.write_text('{"precious": true}')
        with self.assertRaises(paths.UnsafePath): s.export_to(dummy)
        self.assertEqual(dummy.read_text(), '{"precious": true}')
        s.export_to(self.d / "new.json"); s.export_to(self.d / "new.json")          # a fresh file, then replacing an earlier export, are fine
        self.assertEqual(json.loads((self.d / "new.json").read_text())["inventory"], {"p": 1})

    def test_export_will_not_touch_the_live_data_backup_settings_or_a_non_json_name(self):
        s = store.Store(self.d / "u.json"); s.set_owned("p", 1); s.set_owned("p", 2)
        before = (self.d / "u.json").read_bytes()
        for target in (self.d / "u.json", s.bak, self.d / "userdata.json", self.d / "settings.json", self.d / "cache.json", self.d / "notes.txt"):
            with self.assertRaises(paths.UnsafePath, msg=str(target)): s.export_to(target)
        self.assertEqual((self.d / "u.json").read_bytes(), before)

    def test_export_into_a_game_folder_or_the_application_folder_is_refused(self):
        g = self.game(); s = store.Store(self.d / "u.json")
        for target in (g / "Relic Advisor" / "dummy.json", g / "x.json", paths.INSTALL_DIR / "export.json", paths.APP_DIR / "relic.json"):
            with self.assertRaises(paths.UnsafePath, msg=str(target)): s.export_to(target)
        self.assertEqual(list(g.iterdir()), [])
        self.assertFalse((paths.INSTALL_DIR / "export.json").exists())

    def test_the_audits_mock_game_tree_scenario(self):
        # audit: a pre-created dummy JSON under steamapps/common/Warframe was replaced by an export
        g = self.game(); (g / "Relic Advisor").mkdir(); dummy = g / "Relic Advisor" / "dummy.json"; dummy.write_text("{}")
        with self.assertRaises(paths.UnsafePath): store.Store(self.d / "u.json").export_to(dummy)
        self.assertEqual(dummy.read_text(), "{}")

    def test_import_does_not_read_from_a_game_folder(self):
        g = self.game(); f = g / "x.json"; f.write_text("{}")
        with self.assertRaises(paths.UnsafePath): store.Store(self.d / "u.json").import_from(f)

    def test_open_data_folder_opens_only_the_validated_profile(self):
        tree = ast.parse((APP / "relic.py").read_text("utf-8"))
        calls = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) == "os.startfile"]
        self.assertEqual(calls, ["os.startfile(str(HOME))"])
        self.assertIn("HOME = paths.profile_dir()", (APP / "relic.py").read_text("utf-8"))


# ============================================================== reward-screen identity
def cells(*sets):
    out = [frozenset(s) for s in sets] + [frozenset()] * (geometry.CELLS - len(sets))
    return tuple(out)


class SlotIdentity(unittest.TestCase):
    def card(self, k, n=250):
        return range(k * 100000, k * 100000 + n)

    def test_one_changed_card_cannot_hide_behind_three_unchanged_ones(self):
        a = cells(*[self.card(k) for k in range(4)])
        swapped = list(range(250))
        swapped = [set(self.card(k)) for k in range(4)]
        swapped[2] = (set(self.card(2)) - set(list(self.card(2))[:50])) | set(range(900000, 900050))        # 50 of 250 pixels replaced
        b = cells(*swapped)
        flat = lambda t: frozenset().union(*t)
        old_global = len(flat(a) & flat(b)) / len(flat(a) | flat(b))
        self.assertGreaterEqual(old_global, 0.85)                       # the audit's counterexample passed the old single score
        self.assertFalse(geometry.similar(a, b))                        # per-slot comparison rejects it

    def test_a_card_appearing_or_disappearing_is_a_different_screen(self):
        a = cells(self.card(0), self.card(1), self.card(2), self.card(3)); fewer = cells(self.card(0), self.card(1), self.card(2))
        self.assertFalse(geometry.similar(a, fewer)); self.assertFalse(geometry.similar(fewer, a))

    def test_small_noise_in_an_empty_column_and_identical_screens_pass(self):
        a = cells(self.card(0), self.card(1)); noisy = cells(self.card(0), self.card(1), range(5000, 5005))
        self.assertTrue(geometry.similar(a, a)); self.assertTrue(geometry.similar(a, noisy))
        self.assertFalse(geometry.similar(a, None)); self.assertFalse(geometry.similar(a, (frozenset(),) * 3))

    def test_the_signature_comes_from_the_same_pixels_as_the_ocr_band(self):
        b = bytearray(4 * 1400 * 64)
        for x in range(100, 300):
            i = 4 * (10 * 1400 + x); b[i:i + 3] = bytes((92, 169, 194))
        sig = geometry._signature(bytes(b))
        self.assertEqual(sum(map(len, sig)), 200)
        self.assertIsNone(geometry._signature(bytes(4 * 1400 * 64)))
        import inspect
        src = inspect.getsource(geometry.band_ex)
        self.assertIn("_signature(b)", src)                              # the same `b` the OCR rows are cut from
        self.assertIn("band_ex", inspect.getsource(__import__("relic").recognize))


class SlotIdentityController(c2.Scaffold, v2.Env):
    class Markers(c2.Scaffold.Markers):
        def __init__(self): super().__init__(); self.cleared = 0
        def clear(self): self.cleared += 1; self.windows = []

    def make(self, auto=False):
        u = super().make(auto); u.markers = self.Markers(); u.busy = False; return u

    def test_ocr_pixels_that_differ_from_the_detected_screen_are_rejected_before_the_helper_runs(self):
        import relic
        R = relic; owner = ("w", (0, 0, 1920, 1080))
        olds = (R.native.client, R.geometry.band_ex, R.subprocess.run)
        def boom(*a, **k): raise AssertionError("the helper must not run on a changed screen")
        R.native.client = lambda: owner; R.geometry.band_ex = lambda rect: ([(1, 1)], b"BM", c2.SIG_B); R.subprocess.run = boom
        try:
            with self.assertRaises(ValueError) as cm: R.recognize({"records": {"a": {"name": "A"}}}, owner, None, c2.SIG_A)
            self.assertIn("changed", str(cm.exception))
        finally: R.native.client, R.geometry.band_ex, R.subprocess.run = olds

    def test_a_change_in_any_slot_under_a_shown_overlay_dismisses_it(self):
        u = self.make(); owner = self.patched(sig=c2.SIG_A); u.display_owner = owner; u.display_sig = c2.SIG_A; u.markers.windows = ["w"]
        u.watch()
        self.assertEqual(u.markers.cleared, 0)                          # same band: stays
        u.markers.windows = ["w"]; self.state["sig"] = c2.SIG_B         # header unchanged, a reward changed
        u.watch()
        self.assertEqual(u.markers.cleared, 1); self.assertEqual(u.markers.windows, [])

    def test_a_shown_result_remembers_the_signature_it_was_read_from(self):
        u = self.make(); owner = self.patched(); u.busy = True
        self.done(u, owner, self.result(), 1)
        self.assertIs(u.display_sig, c2.SIG_A)


# ============================================================== concurrent provider cooldowns
class Cooldowns(v2.Env):
    def setUp(self):
        super().setUp(); catalog.PATH = self.d / "catalog.json"
        self.t = providers.now()

    def inject_429(self):
        providers.update_state("market", lambda e: providers.record_fail(e, self.t, providers._HttpFail(429, "3600")))

    def market_cooldown(self):
        return providers.parse_time(providers.state().get("market", {}).get("cooldown_until"))

    def test_catalog_success_keeps_a_market_cooldown_set_while_it_was_in_flight(self):
        def get(*a): self.inject_429(); return providers.HttpResult(200, v2.market_items())
        c, note = catalog.refresh(get, self.t); self.assertEqual(note, "refreshed")
        self.assertIsNotNone(self.market_cooldown()); self.assertGreater(self.market_cooldown(), self.t)
        self.assertIsNotNone(providers.state()["catalog"]["ok_at"])

    def test_catalog_failure_keeps_it_too(self):
        def get(*a): self.inject_429(); raise TimeoutError()
        c, note = catalog.refresh(get, self.t); self.assertIn("failed", note)
        self.assertGreater(self.market_cooldown(), self.t); self.assertEqual(providers.state()["catalog"]["fails"], 1)

    def test_bulk_table_success_error_and_304_keep_it(self):
        def ok(*a): self.inject_429(); return providers.HttpResult(200, v2.feed(), etag='"e"')
        providers.fetch_table(ok, t=self.t); self.assertGreater(self.market_cooldown(), self.t)
        providers.update_state("market", lambda e: e.update(cooldown_until=None, next_at=None, fails=0))
        def nm(*a): self.inject_429(); return providers.HttpResult(304, etag='"e"')
        providers.fetch_table(nm, t=self.t, force=True, stored={"provider": "wfinfo_primary", "etag": '"e"', "modified": None})
        self.assertGreater(self.market_cooldown(), self.t)
        providers.update_state("market", lambda e: e.update(cooldown_until=None, next_at=None, fails=0))
        def bad(*a): self.inject_429(); raise TimeoutError()
        with self.assertRaises(providers.AllFailed): providers.fetch_table(bad, t=self.t, force=True)
        self.assertGreater(self.market_cooldown(), self.t)

    def test_a_longer_cooldown_is_never_shortened_by_a_later_shorter_one(self):
        e = {}
        providers.record_fail(e, self.t, providers._HttpFail(429, "3600")); long_ = e["cooldown_until"]
        providers.record_fail(e, self.t, providers._HttpFail(429, "60"))
        self.assertEqual(e["cooldown_until"], long_)

    def test_interleaved_catalog_bulk_and_item_writes_each_keep_their_own_entry(self):
        def cat(*a):
            providers.fetch_table(lambda *x: providers.HttpResult(200, v2.feed(), etag='"b"'), t=self.t)
            self.inject_429()
            return providers.HttpResult(200, v2.market_items())
        catalog.refresh(cat, self.t)
        s = providers.state()
        self.assertIn("catalog", s); self.assertIn("wfinfo_primary", s); self.assertGreater(self.market_cooldown(), self.t)

    def test_every_state_write_goes_through_the_locked_merge(self):
        offenders = []
        for p in sorted(APP.glob("*.py")):
            tree = ast.parse(p.read_text("utf-8"))
            for fn in ast.walk(tree):
                for n in ast.walk(fn) if isinstance(fn, (ast.FunctionDef, ast.Module)) else ():
                    pass
            parents = {}
            for node in ast.walk(tree):
                for ch in ast.iter_child_nodes(node): parents[ch] = node
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and ast.unparse(n.func).split(".")[-1] == "save_state":
                    f = n
                    while f in parents and not isinstance(f, ast.FunctionDef): f = parents[f]
                    if not (p.name == "providers.py" and isinstance(f, ast.FunctionDef) and f.name == "update_state"):
                        offenders.append("%s:%d" % (p.name, n.lineno))
        self.assertEqual(offenders, [])


# ============================================================== duplicate rewards
class Duplicates(v2.Env):
    def setUp(self):
        super().setUp(); self.t = providers.now()
        self.stats = json_stats = __import__("json").dumps(v2.stats(newest=(self.t - H).isoformat()))

    def test_a_reward_shown_twice_is_looked_up_once_and_priced_in_both_slots(self):
        calls = []
        def get(*a):
            calls.append(a)
            if len(calls) > 1: raise TimeoutError()                      # the old code's second lookup timed out and erased the first result
            return providers.HttpResult(200, self.stats)
        items = [("k", "Acceltra Prime Barrel", "s"), ("k", "Acceltra Prime Barrel", "s")]
        out, notes = providers.price_items(items, self.t, None, get, budget=10)
        self.assertEqual(len(calls), 1); self.assertIsNotNone(out["k"]); self.assertNotIn("k", notes)
        self.assertEqual(providers.load_quotes()["k"]["plat"], out["k"]["plat"])

    def test_duplicates_with_a_429_or_a_spent_deadline_send_one_request_at_most(self):
        calls = []
        def limited(*a): calls.append(1); raise providers._HttpFail(429, "3600")
        out, notes = providers.price_items([("k", "A", "s")] * 3, self.t, None, limited, budget=10)
        self.assertEqual(len(calls), 1); self.assertIsNone(out["k"])
        out, notes = providers.price_items([("j", "A", "s")] * 2, self.t, None, lambda *a: calls.append(2), budget=10, force=True)
        self.assertEqual(len(calls), 1)                                  # the cooldown from the 429 holds, even when forced

    def test_with_prices_maps_one_result_back_to_every_slot(self):
        calls = []
        def get(*a): calls.append(a); return providers.HttpResult(200, self.stats)
        cache = {"records": {"k": {"name": "Acceltra Prime Barrel", "availability": "unknown"}}}
        cat = {"items": {"k": {"slug": "s", "name": "Acceltra Prime Barrel"}}}
        c, quotes, notes = refresh.with_prices(cache, ["k", "k"], self.t, get, cat, budget=10)
        self.assertEqual(len(calls), 1); self.assertIsNotNone(c["records"]["k"]["estimated_plat"]); self.assertEqual(list(quotes), ["k"])

    def test_a_persisted_quote_is_reused_by_the_next_reward_screen_without_a_new_request(self):
        out, _ = providers.price_items([("k", "A", "s")], self.t, None, lambda *a: providers.HttpResult(200, self.stats), budget=10)
        self.assertIsNotNone(out["k"]); self.assertIn("k", providers.load_quotes())
        def never(*a): raise AssertionError("a fresh stored quote must not be fetched again")
        out2, _ = providers.price_items([("k", "A", "s"), ("k", "A", "s")], self.t, None, never, budget=10)
        self.assertEqual(out2["k"]["plat"], out["k"]["plat"])

# ============================================================== OCR against the real catalog's names
class RealCatalogOcr(unittest.TestCase):
    """Real recognize.exe + relic.recognize + the real catalog names (every reward of the official drop table)."""
    @classmethod
    def setUpClass(cls):
        import relic
        cls.R = relic
        doc = c2.fixture_text("droptables-20261216.html.gz")
        _, relics, _ = refresh.parse_drops(doc)
        names = set()
        for v in relics.values(): names |= set(v)
        names |= {"Forma Blueprint", "2 X Forma Blueprint"}
        cls.names = sorted(names)
        cls.cache = {"records": {advisor.key(n): {"name": n} for n in cls.names}}
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="ra-ocr3-"))
        probe = cls.tmp / "n.txt"; probe.write_text("\n".join(cls.names), encoding="utf8")
        try:
            r = subprocess.run([str(APP / "recognize.exe"), str(probe), str(cls.band("full-1"))], capture_output=True, timeout=60)
        except Exception as e: raise unittest.SkipTest("OCR helper not runnable: %s" % e)
        if r.returncode != 0: raise unittest.SkipTest("Windows English OCR unavailable here")

    @classmethod
    def tearDownClass(cls): shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def band(cls, name):
        p = cls.tmp / (name + ".bmp")
        if not p.exists(): p.write_bytes(gzip.decompress((HERE / "fixtures" / "ocr" / (name + ".bmp.gz")).read_bytes()))
        return p

    def read(self, fixture, n):
        R = self.R; owner = ("w", (0, 0, 1920, 1080)); data = self.band(fixture).read_bytes()
        olds = (R.native.client, R.geometry.band_ex)
        R.native.client = lambda: owner; R.geometry.band_ex = lambda rect: ([(1280 + 323 * i, 0) for i in range(n)], data, None)
        try: return R.recognize(self.cache, owner)[1]
        finally: R.native.client, R.geometry.band_ex = olds

    def test_the_real_catalog_contains_the_names_the_fixtures_use(self):
        for n in ("Acceltra Prime Barrel", "Nova Prime Systems Blueprint", "Mag Prime Chassis Blueprint", "Volt Prime Neuroptics Blueprint", "Forma Blueprint"):
            self.assertIn(n, self.names)
        self.assertGreater(len(self.names), 300)

    def test_one_to_four_full_name_slots_resolve_to_exact_catalog_items(self):
        want = ["Acceltra Prime Barrel", "Nova Prime Systems Blueprint", "Mag Prime Chassis Blueprint", "Volt Prime Neuroptics Blueprint"]
        for n in range(1, 5):
            self.assertEqual([c["item"] for c in self.read("full-%d" % n, n)], want[:n], "full-%d" % n)

    def test_duplicates_and_forma_with_the_real_catalog(self):
        self.assertEqual([c["item"] for c in self.read("full-3-duplicate", 3)], ["Acceltra Prime Barrel"] * 2 + ["Nova Prime Systems Blueprint"])
        cards = self.read("full-2-forma", 2)
        self.assertEqual([(c["item"], c["quantity"]) for c in cards], [("Acceltra Prime Barrel", 1), ("Forma Blueprint", 1)])

    def test_a_suffixless_label_never_resolves_to_a_different_item(self):
        # the earlier fixtures omitted "Blueprint": against the real catalog such a slot may be unknown or the matching Blueprint, never another item
        cards = self.read("full-2-suffixless-label", 2)
        self.assertIn(cards[0]["item"], (None, "Nova Prime Systems Blueprint"))
        self.assertEqual(cards[1]["item"], "Acceltra Prime Barrel")

    def test_the_old_short_name_fixtures_do_not_match_a_real_catalog_by_accident(self):
        for fx, n in (("band-2", 2), ("band-3", 3), ("band-4", 4)):
            for c in self.read(fx, n): self.assertTrue(c["item"] is None or c["item"].endswith("Blueprint"), (fx, c))


if __name__ == "__main__":
    unittest.main()
