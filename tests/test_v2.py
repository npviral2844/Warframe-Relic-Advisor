"""Offline v2 tests: providers, quotes, catalog, store, reward intelligence. py -3.13 -B tests\\test_v2.py
Includes a real local HTTP server for ETag / 304 / Retry-After behaviour."""
import datetime as dt, json, pathlib, shutil, ssl, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import URLError
APP = pathlib.Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP)); sys.dont_write_bytecode = True
import advisor, catalog, intel, providers, store
UTC = dt.timezone.utc
T0 = dt.datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
H = dt.timedelta(hours=1)


def feed(n=450, scale=1.0):
    return json.dumps([{"name": "Frame%d Prime Part%d" % (i, j), "custom_avg": round((i % 20 + j + 1) * scale, 1), "today_vol": 5, "yesterday_vol": 3}
                       for i in range(n) for j in range(6)])


def stats(vol48=(3, 1), price48=(8.0, 12.0), newest="2026-12-20T11:00:00.000+00:00"):
    return {"payload": {"statistics_closed": {
        "48hours": [{"datetime": newest, "volume": v, "avg_price": p, "min_price": p - 1, "max_price": p + 1} for v, p in zip(vol48, price48)],
        "90days": [{"datetime": "2026-12-%02dT00:00:00.000+00:00" % d, "volume": 2, "avg_price": 6.0, "min_price": 5.0, "max_price": 7.0} for d in range(1, 20)]}}}


class Env(unittest.TestCase):
    def setUp(self):
        self.d = pathlib.Path(tempfile.mkdtemp())
        providers.STATE = self.d / "providers.json"; providers.QUOTES = self.d / "quotes.json"
        providers.PACER.gap = 0
    def tearDown(self): shutil.rmtree(self.d, ignore_errors=True)


class Quotes(Env):
    def test_window_volume_and_times_are_separate(self):
        q = providers.quote_from_stats(stats(), T0)
        self.assertEqual((q["plat"], q["basis"], q["volume"], q["window_hours"]), (9.0, "48h", 4, 48))
        self.assertEqual(q["quoted_at"], T0.isoformat())               # retrieval time
        self.assertTrue(q["newest_trade_at"].startswith("2026-12-20T11:00"))   # underlying trade bucket
        self.assertEqual(q["newest_resolution_s"], 3600)
    def test_thin_market_is_unpriced_not_invented(self):
        s = stats(vol48=(1,), price48=(8.0,)); s["payload"]["statistics_closed"]["90days"] = [dict(s["payload"]["statistics_closed"]["90days"][0], volume=1)]
        self.assertIsNone(providers.quote_from_stats(s, T0))
    def test_widens_to_7d_then_30d_with_low_or_medium_confidence(self):
        s = stats(vol48=(1,), price48=(8.0,))
        for b in s["payload"]["statistics_closed"]["90days"]: b["datetime"] = (T0 - dt.timedelta(days=2)).isoformat()
        q = providers.quote_from_stats(s, T0); self.assertEqual(q["basis"], "7d"); self.assertEqual(q["confidence"], "medium")
        for b in s["payload"]["statistics_closed"]["90days"]: b["datetime"] = (T0 - dt.timedelta(days=20)).isoformat()
        q = providers.quote_from_stats(s, T0); self.assertEqual(q["basis"], "30d"); self.assertEqual(q["confidence"], "low")
    def test_confidence_rule(self):
        self.assertEqual(providers.confidence("48h", 12, 9, 11, 10), "high")
        self.assertEqual(providers.confidence("48h", 12, 2, 40, 10), "low")        # wide spread
        self.assertEqual(providers.confidence("48h", 5, 9, 11, 10), "medium")
        self.assertEqual(providers.confidence("30d", 50, 9, 11, 10), "low")
    def test_freshness_states(self):
        q = {"quoted_at": T0.isoformat()}
        self.assertEqual([providers.freshness(q, T0 + H * x) for x in (0.5, 5, 46, 80)], ["fresh", "current", "stale", "expired"])
        self.assertEqual(providers.freshness(q, T0 - H), "clock")


class Table(Env):
    def test_partial_and_malformed_rows_tolerated(self):
        rows = json.loads(feed()); rows += [{"name": None}, "junk", {"name": "NoPrice Prime X"}, {"name": "Frame1 Prime Part1", "custom_avg": 9}]
        t = providers.parse_table(json.dumps(rows))
        self.assertIsNone(t[advisor.key("Frame1 Prime Part1")]["p"])         # duplicate -> ambiguous -> unpriced
        self.assertEqual(t[advisor.key("Frame0 Prime Part0")]["v"], 8)
        with self.assertRaises(ValueError): providers.parse_table("[]")
        with self.assertRaises(ValueError): providers.parse_table("{}")
    def test_secondary_used_when_primary_fails_and_backoff_recorded(self):
        calls = []
        def get(url, etag=None, mod=None, *a):
            calls.append(url)
            if "warframestat" in url: raise URLError(ssl.SSLCertVerificationError(1, "self-signed certificate"))
            return providers.HttpResult(200, feed(), '"v1"', "Sun, 20 Dec 2026 11:00:00 GMT")
        r = providers.fetch_table(get, t=T0)
        self.assertEqual(r["provider"], "wfinfo_secondary"); self.assertEqual(r["modified_iso"], "2026-12-20T11:00:00+00:00")
        s = providers.state()
        self.assertEqual(s["wfinfo_primary"]["error"], "tls_untrusted"); self.assertEqual(s["wfinfo_primary"]["fails"], 1)
        calls.clear(); providers.fetch_table(get, t=T0 + dt.timedelta(minutes=2))
        self.assertEqual([("warframestat" in u) for u in calls], [False])         # primary skipped during backoff
        self.assertEqual(providers.state()["wfinfo_secondary"]["etag"], '"v1"')
    def test_all_fail_reports_primary_cause(self):
        def get(url, *a): raise URLError(ssl.SSLCertVerificationError(1, "self-signed certificate")) if "warframestat" in url else TimeoutError()
        with self.assertRaises(providers.AllFailed) as cm: providers.fetch_table(get, t=T0)
        self.assertEqual(cm.exception.error_code, "tls_untrusted"); self.assertIn("wfinfo_secondary: timed out", str(cm.exception))
    def test_backoff_grows_caps_and_resets(self):
        d = [providers.backoff_delay(n, lambda: 0.5) for n in range(1, 9)]
        self.assertEqual(d[:3], [300, 600, 1200]); self.assertEqual(max(d), providers.BACKOFF_CAP)
        e = providers.entry({}, "x"); providers.record_fail(e, T0, TimeoutError()); providers.record_ok(e, T0, providers.HttpResult(200)); self.assertEqual((e["fails"], e["next_at"]), (0, None))
    def test_retry_after_is_honored(self):
        e = providers.entry({}, "x"); providers.record_fail(e, T0, providers._HttpFail(429, "3000"), lambda: 0.0)
        self.assertGreaterEqual((providers.parse_time(e["next_at"]) - T0).total_seconds(), 3000)
    def test_unchanged_304_keeps_rows(self):
        def get(url, etag=None, mod=None, *a): return providers.HttpResult(304)
        r = providers.fetch_table(get, t=T0, stored={"provider": "wfinfo_primary", "etag": '"v"', "modified": None}); self.assertTrue(r["unchanged"]); self.assertIsNone(r["rows"])


class LiveHttp(Env):
    """Real sockets: conditional GET, 304, 429 Retry-After and gzip handled by http_get."""
    @classmethod
    def setUpClass(cls):
        cls.mode = {"v": "ok"}
        class H_(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                m = cls.mode["v"]
                if m == "429": self.send_response(429); self.send_header("Retry-After", "120"); self.end_headers(); return
                if self.headers.get("If-None-Match") == '"abc"': self.send_response(304); self.end_headers(); return
                b = b"[1,2,3]"; self.send_response(200); self.send_header("ETag", '"abc"'); self.send_header("Last-Modified", "Sun, 20 Dec 2026 10:00:00 GMT"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        cls.srv = HTTPServer(("127.0.0.1", 0), H_); threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d/x" % cls.srv.server_port
    @classmethod
    def tearDownClass(cls): cls.srv.shutdown(); cls.srv.server_close()
    def test_etag_roundtrip(self):
        self.mode["v"] = "ok"; r = providers.http_get(self.url); self.assertEqual((r.status, r.etag, r.text), (200, '"abc"', "[1,2,3]"))
        self.assertEqual(providers.http_get(self.url, etag=r.etag).status, 304)
    def test_429(self):
        self.mode["v"] = "429"
        with self.assertRaises(providers._HttpFail) as cm: providers.http_get(self.url)
        self.assertEqual((cm.exception.code, cm.exception.retry_after), (429, "120")); self.mode["v"] = "ok"


class PerItem(Env):
    def table(self, hours_ago=0):
        rows = providers.parse_table(feed())
        at = (T0 - H * hours_ago).isoformat()
        return {"rows": rows, "provider": "wfinfo_primary", "retrieved_at": at, "modified_iso": None}
    def items(self): return [("frame1 prime part1", "Frame1 Prime Part1", "s1"), ("frame2 prime part2", "Frame2 Prime Part2", "s2"), ("frame3 prime part3", "Frame3 Prime Part3", None)]
    def test_46h_old_feed_is_replaced_by_fresh_market_quote(self):
        get = lambda url, *a: providers.HttpResult(200, json.dumps(stats()))
        out, notes = providers.price_items(self.items()[:2], T0, self.table(46), get)
        for k in list(out): self.assertEqual((out[k]["source"], providers.freshness(out[k], T0)), ("market", "fresh"))
    def test_failing_item_never_discards_others(self):
        def get(url, *a):
            if "s2" in url: raise TimeoutError()
            return providers.HttpResult(200, json.dumps(stats()))
        out, notes = providers.price_items(self.items(), T0, self.table(46), get)
        self.assertEqual(out["frame1 prime part1"]["source"], "market")                 # fresh quote kept
        self.assertEqual(out["frame2 prime part2"]["source"], "wfinfo_primary")          # 46 h feed, labelled stale
        self.assertEqual(providers.freshness(out["frame2 prime part2"], T0), "stale")
        self.assertIn("timed out", notes["frame2 prime part2"])
        self.assertIn("not listed", notes["frame3 prime part3"])
    def test_everything_dead_and_old_gives_none_never_fabricates(self):
        def get(url, *a): raise TimeoutError()
        out, _ = providers.price_items(self.items(), T0, self.table(100), get)
        self.assertEqual(set(out.values()), {None})
    def test_cached_quote_reused_for_30_minutes_then_refreshed(self):
        calls = []
        def get(url, *a): calls.append(url); return providers.HttpResult(200, json.dumps(stats()))
        providers.price_items(self.items()[:1], T0, None, get); self.assertEqual(len(calls), 1)
        providers.price_items(self.items()[:1], T0 + dt.timedelta(minutes=20), None, get); self.assertEqual(len(calls), 1)
        providers.price_items(self.items()[:1], T0 + dt.timedelta(minutes=40), None, get); self.assertEqual(len(calls), 2)
        providers.price_items(self.items()[:1], T0 + dt.timedelta(minutes=41), None, get, force=True); self.assertEqual(len(calls), 3)
    def test_corrupt_quote_cache_ignored(self):
        providers.QUOTES.write_text("{oops"); self.assertEqual(providers.load_quotes(), {})
        get = lambda url, *a: providers.HttpResult(200, json.dumps(stats()))
        out, _ = providers.price_items(self.items()[:1], T0, None, get); self.assertIsNotNone(out["frame1 prime part1"])
    def test_garbage_stats_do_not_crash(self):
        get = lambda url, *a: providers.HttpResult(200, '{"payload":{}}')
        out, notes = providers.price_items(self.items()[:1], T0, None, get); self.assertIsNone(out["frame1 prime part1"]); self.assertIn("failed", notes["frame1 prime part1"])


def market_items(n=450):
    out = []
    for i in range(n):
        for j in range(3):
            out.append({"slug": "f%d_prime_p%d" % (i, j), "tags": ["prime", "component"], "ducats": 15 * (j + 1), "i18n": {"en": {"name": "Frame%d Prime Part%d" % (i, j)}}})
        out.append({"slug": "f%d_prime_set" % i, "tags": ["prime", "set", "warframe"], "i18n": {"en": {"name": "Frame%d Prime Set" % i}}})
    out.append({"slug": "junk", "tags": ["mod"], "i18n": {"en": {"name": "Serration"}}})
    return json.dumps({"data": out})


class Catalog(Env):
    def setUp(self):
        super().setUp(); catalog.PATH = self.d / "catalog.json"
    def test_parse_groups_equipment_and_ducats(self):
        c = catalog.parse_items(market_items())
        self.assertNotIn("serration", c["items"]); self.assertEqual(c["items"]["frame1 prime part2"]["ducats"], 45)
        self.assertEqual(c["equipment"]["frame1 prime"]["parts"].count("frame1 prime part0"), 1)
        self.assertEqual(c["equipment"]["frame1 prime"]["set_slug"], "f1_prime_set")
        with self.assertRaises(ValueError): catalog.parse_items('{"data":[]}')
    def test_refresh_failure_keeps_old_catalog_and_backs_off(self):
        ok = lambda *a: providers.HttpResult(200, market_items())
        c, n = catalog.refresh(ok, T0); self.assertEqual(n, "refreshed")
        def bad(*a): raise TimeoutError()
        c2, n2 = catalog.refresh(bad, T0 + dt.timedelta(days=2)); self.assertIn("failed", n2); self.assertIsNotNone(c2)
        c3, n3 = catalog.refresh(bad, T0 + dt.timedelta(days=2, minutes=1)); self.assertIn("waiting", n3); self.assertIsNotNone(c3)
    def test_lookup_blueprint_alias(self):
        c = catalog.parse_items(market_items()); c["items"]["frame1 prime blueprint"] = {"name": "Frame1 Prime Blueprint", "slug": "x", "ducats": 15}
        self.assertEqual(catalog.lookup(c, "Frame1 Prime")["slug"], "x")


class Store(Env):
    def test_roundtrip_and_inventory(self):
        s = store.Store(self.d / "u.json"); s.adjust("Ash Prime Systems", 2); s.adjust("Ash Prime Systems", -5); self.assertEqual(s.owned("ash prime systems"), 0)
        s.set_owned("Ash Prime Systems", 3); s.set_mastered("Ash Prime", True)
        s2 = store.Store(self.d / "u.json"); self.assertEqual((s2.owned("ASH PRIME SYSTEMS"), s2.is_mastered("Ash Prime")), (3, True))
    def test_corrupt_file_recovers_from_backup_and_is_preserved(self):
        p = self.d / "u.json"; s = store.Store(p); s.set_owned("a", 1); s.set_owned("a", 2)       # second save creates .bak with a=1
        p.write_text("{broken"); s2 = store.Store(p)
        self.assertEqual(s2.owned("a"), 1); self.assertEqual(s2.note, "restored from backup")
        self.assertTrue(list(self.d.glob("u.corrupt-*.json")))
    def test_untrusted_data_sanitized(self):
        d = store.sanitize({"inventory": {"x": 2, "y": -1, "z": "3", "w": True, 5: 1}, "mastered": ["A", 3], "history": [{"at": 1}, {"at": "t", "rewards": [{"name": "n"}, 5]}]})
        self.assertEqual(d["inventory"], {"x": 2}); self.assertEqual(d["mastered"], ["a"]); self.assertEqual(len(d["history"]), 1)
    def test_export_import_merge_and_pre_import_backup(self):
        a = store.Store(self.d / "a.json"); a.set_owned("p", 2); a.export_to(self.d / "export.json")
        b = store.Store(self.d / "b.json"); b.set_owned("p", 5); b.set_owned("q", 1)
        b.import_from(self.d / "export.json", merge=True); self.assertEqual((b.owned("p"), b.owned("q")), (5, 1))
        b.import_from(self.d / "export.json"); self.assertEqual((b.owned("p"), b.owned("q")), (2, 0))
        self.assertTrue(list(self.d.glob("userdata.before-import-*.json")))
        (self.d / "bad.json").write_text('{"x":1}')
        with self.assertRaises(ValueError): b.import_from(self.d / "bad.json")
    def test_history_capped_and_take_counts_component(self):
        s = store.Store(self.d / "u.json")
        for i in range(store.HISTORY_CAP + 20): s.log_result([{"name": "n%d" % i}], T0 + dt.timedelta(seconds=i))
        self.assertEqual(len(s.data["history"]), store.HISTORY_CAP)
        e = s.log_result([{"name": "Ash Prime Systems", "countable": True, "quantity": 1}, {"name": "Forma Blueprint", "countable": False}])
        s.take(e, 2); self.assertEqual(s.owned("Forma Blueprint"), 0); s.take(e, 1); self.assertEqual(s.owned("Ash Prime Systems"), 1)


class Intel(Env):
    def setUp(self):
        super().setUp()
        self.cat = catalog.parse_items(market_items())
        c = {"records": {}}
        for k, r in self.cat["items"].items(): c["records"][k] = {"name": r["name"], "availability": "listed_drop", "relics": ["Lith A1"]}
        c["records"]["forma blueprint"] = {"name": "Forma Blueprint", "availability": "not_applicable"}
        self.cache = c
        self.st = store.Store(self.d / "u.json")
    def q(self, plat, vol=12, conf="high", age_h=0, src="market"):
        at = T0 - H * age_h
        return {"plat": plat, "volume": vol, "confidence": conf, "quoted_at": at.isoformat(), "source": src, "basis": "48h", "window_hours": 48,
                "min": plat, "max": plat, "newest_trade_at": (at - H).isoformat()}
    def cards(self, *names): return [{"slot": i + 1, "item": n, "quantity": 2 if n == "Forma Blueprint" and False else 1} for i, n in enumerate(names)]
    def ev(self, names, quotes, prefs=None, notes=None):
        return intel.evaluate(self.cards(*names), self.cache, self.cat, quotes, notes or {}, self.st, prefs or {}, T0)
    def test_complete_pricing_gives_confirmed_best_with_independent_ducat_best(self):
        r = self.ev(["Frame1 Prime Part0", "Frame1 Prime Part2"], {"frame1 prime part0": self.q(30), "frame1 prime part2": self.q(10)})
        self.assertEqual((r["best_plat"]["slots"], r["best_plat"]["confirmed"]), ([1], True))
        self.assertEqual((r["best_ducats"]["slots"], r["best_ducats"]["confirmed"]), ([2], True))      # 45 ducats beats 15
        self.assertEqual(r["cards"][1]["ducats_per_plat"], 4.5); self.assertEqual(r["headline"]["kind"], "plat")
    def test_partial_pricing_keeps_fresh_prices_but_best_is_provisional(self):
        r = self.ev(["Frame1 Prime Part0", "Frame2 Prime Part0", "Frame3 Prime Part0"], {"frame1 prime part0": self.q(30), "frame2 prime part0": None, "frame3 prime part0": self.q(12)}, notes={"frame2 prime part0": "live quote failed: timed out"})
        self.assertEqual([c["plat"] for c in r["cards"]], [30, None, 12]); self.assertEqual(r["best_plat"]["slots"], [1]); self.assertFalse(r["best_plat"]["confirmed"])
        self.assertTrue(any("timed out" in w for w in r["warnings"])); self.assertFalse(r["headline"]["confirmed"])
    def test_unrecognized_reward_blocks_confirmation(self):
        r = self.ev(["Frame1 Prime Part0", None], {"frame1 prime part0": self.q(30)})
        self.assertFalse(r["best_plat"]["confirmed"]); self.assertIn("Slot 2 not recognized", r["warnings"])
    def test_ties_forma_and_unknown(self):
        r = self.ev(["Frame1 Prime Part0", "Frame2 Prime Part0", "Forma Blueprint"], {"frame1 prime part0": self.q(20), "frame2 prime part0": self.q(20)})
        self.assertEqual(r["best_plat"]["slots"], [1, 2]); self.assertTrue(r["cards"][2]["special"]); self.assertIsNone(r["cards"][2]["plat"])
        self.assertTrue(r["best_plat"]["confirmed"]); self.assertTrue(any("Equal highest" in w for w in r["warnings"]))
        r = self.ev(["Not A Real Item"], {}); self.assertEqual(r["best_plat"]["slots"], []); self.assertEqual(r["headline"]["kind"], None)
    def test_stale_price_flagged_and_expired_dropped(self):
        r = self.ev(["Frame1 Prime Part0", "Frame2 Prime Part0"], {"frame1 prime part0": self.q(30, age_h=46), "frame2 prime part0": self.q(40, age_h=100)})
        self.assertEqual((r["cards"][0]["fresh"], r["cards"][1]["plat"]), ("stale", None)); self.assertTrue(any("old" in w for w in r["warnings"]))
    def test_close_call_and_low_confidence_warnings(self):
        r = self.ev(["Frame1 Prime Part0", "Frame2 Prime Part0"], {"frame1 prime part0": self.q(20, conf="low"), "frame2 prime part0": self.q(19)})
        self.assertTrue(any("Close call" in w for w in r["warnings"])); self.assertTrue(any("low-confidence" in w for w in r["warnings"]))
    def test_headline_rules_are_configurable_and_explain_themselves(self):
        qs = {"frame1 prime part0": self.q(8), "frame1 prime part2": self.q(5)}
        r = self.ev(["Frame1 Prime Part0", "Frame1 Prime Part2"], qs, {"headline": "Platinum", "min_plat": 10})
        self.assertEqual((r["headline"]["kind"], r["headline"]["slots"]), ("ducats", [2])); self.assertIn("below your 10p floor", r["headline"]["why"])
        r = self.ev(["Frame1 Prime Part0", "Frame1 Prime Part2"], qs, {"headline": "Ducats"}); self.assertEqual(r["headline"]["slots"], [2])
        r = self.ev(["Frame1 Prime Part0", "Frame1 Prime Part2"], qs, {}); self.assertEqual(r["headline"]["slots"], [1])
    def test_collection_priority_rules(self):
        names = ["Frame1 Prime Part0", "Frame2 Prime Part0"]; qs = {"frame1 prime part0": self.q(5), "frame2 prime part0": self.q(50)}
        r = self.ev(names, qs); self.assertEqual(r["collection"]["slots"], []); self.assertIn("Enter inventory", r["collection"]["rule"])   # no tracking yet
        self.st.set_owned("Frame1 Prime Part1", 1); self.st.set_owned("Frame1 Prime Part2", 1)   # frame1 missing only Part0
        r = self.ev(names, qs); self.assertEqual(r["collection"]["slots"], [1])                   # fewest missing parts
        self.st.set_mastered("Frame1 Prime", True); r = self.ev(names, qs); self.assertEqual(r["collection"]["slots"], [2])
        self.st.set_owned("Frame2 Prime Part0", 1); r = self.ev(names, qs); self.assertEqual(r["collection"]["slots"], [])
        self.st.set_owned("Frame2 Prime Part0", 0); self.st.set_wanted("Frame2 Prime", True)
        r = self.ev(names, qs, {"headline": "Collection first"}); self.assertEqual((r["headline"]["kind"], r["headline"]["slots"]), ("collection", [2]))
    def test_relic_expected_values_by_refinement(self):
        CH = {"Intact": (25.33, 11.0, 2.0), "Exceptional": (23.33, 13.0, 4.0), "Flawless": (20.0, 17.0, 6.0), "Radiant": (16.67, 20.0, 10.0)}
        names = ["Frame%d Prime Part0" % i for i in range(1, 7)]
        probs = {ref: [[n, ch[t]] for n, t in zip(names, (0, 0, 0, 1, 1, 2))] for ref, ch in CH.items()}
        price = lambda k: 10.0
        v = intel.relic_value("Lith A1", probs, self.cache, self.cat, price, "Intact")
        self.assertAlmostEqual(v["ev_plat"], 10.0 * 0.9999, places=2); self.assertEqual((v["priced_pct"], v["complete_plat"]), (100, True))
        top = lambda k: 10.0 if k == "frame6 prime part0" else 1.0
        self.assertGreater(intel.relic_value("Lith A1", probs, self.cache, self.cat, top, "Radiant")["ev_plat"], intel.relic_value("Lith A1", probs, self.cache, self.cat, top, "Intact")["ev_plat"])
        part = intel.relic_value("Lith A1", probs, self.cache, self.cat, lambda k: 10.0 if k.startswith("frame1") else None, "Intact")
        self.assertEqual((part["priced_pct"], part["complete_plat"]), (25, False))
        g = intel.refinement_gain("Lith A1", probs, self.cache, self.cat, top)
        self.assertGreater(g["Radiant"]["gain"], g["Exceptional"]["gain"])
        self.assertIsNone(intel.relic_value("Lith A1", None, self.cache, self.cat, price, "Intact")["ev_plat"])

class Integration(Env):
    def setUp(self):
        super().setUp()
        import refresh
        self.refresh = refresh
        refresh.ROOT = self.d; refresh.CACHE = self.d / "cache.json"; refresh.MARKET = self.d / "m.json"; refresh.MAP_PATH = self.d / "ids.json"; refresh.LOG = self.d / "r.log"
        catalog.PATH = self.d / "catalog.json"
    def drop_html(self):
        out = ['<b>Last Update:</b> 16 December, 2026', '<h3 id="missionRewards">M</h3><table><tr><th>Perita/Silica (Mobile Defense)</th></tr><tr><th>Rotation A</th></tr>']
        out += ['<tr><td>Lith X%d Relic</td><td>Common (10.00%%)</td></tr>' % n for n in range(30)]
        out.append('</table><h3 id="relicRewards">R</h3><table>')
        CH = {"Intact": (25.33, 11.0, 2.0), "Exceptional": (23.33, 13.0, 4.0), "Flawless": (20.0, 17.0, 6.0), "Radiant": (16.67, 20.0, 10.0)}
        for n in range(450):            # real page format: every refinement, explicit chances, misleading rarity labels
            for ref, ch in CH.items():
                out.append('<tr><th>Lith X%d Relic (%s)</th></tr>' % (n, ref))
                for j, tier in enumerate((0, 0, 0, 1, 1, 2)):
                    out.append('<tr><td>Frame%d Prime Part%d</td><td>%s (%.2f%%)</td></tr>' % (n, j, "Rare" if tier == 2 else "Uncommon", ch[tier]))
        out.append('</table><h3 id="modByAvatar">x</h3>')
        return "".join(out)
    def test_relic_odds_parsed_from_numbers_and_empty_page_rejected(self):
        r = self.refresh.parse_relic_probs(self.drop_html())
        self.assertEqual(r["Lith X3"]["Intact"][5], ["Frame3 Prime Part5", 2.0]); self.assertEqual(r["Lith X3"]["Radiant"][0], ["Frame3 Prime Part0", 16.67])
        with self.assertRaises(ValueError): self.refresh.parse_relic_probs("<h3 id=\"relicRewards\"></h3>")
    def getter(self, prices_ok):
        def get(name, url=None):
            if name == "prices":
                if prices_ok: return feed()
                raise URLError(ssl.SSLCertVerificationError(1, "self-signed certificate"))
            if name == "drops": return self.drop_html()
            if name == "world": return json.dumps({"PrimeVaultTraders": []})
            raise AssertionError(name)
        return get
    def test_refresh_with_dead_feed_still_builds_records_and_rarity(self):
        c, status = self.refresh.refresh(T0, get=self.getter(False))
        self.assertIn("certificate not trusted", status); self.assertEqual(len(c["relic_probs"]), 450); self.assertNotIn("relic_rarity", c); self.assertEqual(c["records"]["frame1 prime part1"]["estimated_plat"], None)
        self.assertEqual(providers.state()["wfinfo_primary"]["error"], "tls_untrusted")
    def test_with_prices_keeps_fresh_quotes_when_one_reward_cannot_be_priced(self):
        c, _ = self.refresh.refresh(T0, get=self.getter(False))
        cat = catalog.parse_items(market_items())
        def get(url, *a):
            if "f2_prime_p0" in url: raise TimeoutError()
            return providers.HttpResult(200, json.dumps(stats()))
        c2, quotes, notes = self.refresh.with_prices(c, ["frame1 prime part0", "frame2 prime part0"], T0, get, cat)
        self.assertEqual(c2["records"]["frame1 prime part0"]["estimated_plat"], 9.0)            # the fresh quote survives
        self.assertIsNone(c2["records"]["frame2 prime part0"]["estimated_plat"]); self.assertIn("frame2 prime part0", notes)
        self.assertEqual(c["records"]["frame1 prime part0"]["estimated_plat"], None)             # original cache untouched
    def test_46h_old_table_is_replaced_per_item_when_market_answers(self):
        c, _ = self.refresh.refresh(T0, get=self.getter(True)); cat = catalog.parse_items(market_items())
        get = lambda url, *a: providers.HttpResult(200, json.dumps(stats()))
        c2, quotes, _ = self.refresh.with_prices(c, ["frame1 prime part0"], T0 + H * 46, get, cat)
        self.assertEqual((quotes["frame1 prime part0"]["source"], c2["records"]["frame1 prime part0"]["price_source"]), ("market", "market"))


class Settings(unittest.TestCase):
    def test_v2_settings_validated(self):
        import settings
        self.assertEqual(settings.validated({"headline": "x", "min_plat": -1, "overlay_scale": 500, "color_plat": "zzz", "show_ducats": "yes"}), settings.DEFAULTS)
        d = settings.validated({"headline": "Ducats", "min_plat": 15, "overlay_scale": 120, "overlay_dx": -20, "color_plat": "#AABBCC", "show_ducats": False})
        self.assertEqual((d["headline"], d["min_plat"], d["overlay_scale"], d["overlay_dx"], d["color_plat"], d["show_ducats"]), ("Ducats", 15, 120, -20, "aabbcc", False))
        self.assertEqual(settings.validated({"duration": 13})["duration"], 13)      # v0.x settings files stay valid


if __name__ == "__main__":
    unittest.main()
