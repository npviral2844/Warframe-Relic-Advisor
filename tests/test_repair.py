"""Regression tests for the defects in the 2026-12-21 independent audit (findings 1-9). Offline, no network, no real user data.
Run: py -3.13 -I -B -m unittest discover -s tests
Each class names the audit finding it pins down."""
import datetime as dt, json, os, pathlib, shutil, sys, tempfile, unittest
from urllib.error import URLError
HOME_TMP = tempfile.mkdtemp(prefix="ra-test-home-")
os.environ["RELIC_ADVISOR_HOME"] = HOME_TMP          # relic.py must never touch a real profile
APP = pathlib.Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP)); sys.dont_write_bytecode = True
import advisor, catalog, intel, providers, refresh, store
import test_v2 as v2
UTC = dt.timezone.utc
T0 = v2.T0
H = v2.H

CH = {"Intact": (25.33, 11.0, 2.0), "Exceptional": (23.33, 13.0, 4.0), "Flawless": (20.0, 17.0, 6.0), "Radiant": (16.67, 20.0, 10.0)}
TIERS = (0, 0, 0, 1, 1, 2)


def probs_for(names, tiers=TIERS):
    return {ref: [[n, ch[t]] for n, t in zip(names, tiers)] for ref, ch in CH.items()}


def relic_page(n=450, mutate=None):
    """Drop-table fragment in the real page's format (Forma slot, misleading labels), optionally mutated per relic."""
    out = ['<b>Last Update:</b> 16 December, 2026', '<h3 id="relicRewards">R</h3><table>']
    for i in range(n):
        for ref, ch in CH.items():
            out.append('<tr><th>Axi Z%d Relic (%s)</th></tr>' % (i, ref))
            for j, tier in enumerate(TIERS):
                name = "Forma Blueprint" if j == 3 else "Frame%d Prime Part%d" % (i, j)
                pct = ch[tier]
                if mutate: name, pct = mutate(i, ref, j, name, pct)
                out.append('<tr><td>%s</td><td>%s (%.2f%%)</td></tr>' % (name, "Rare" if tier == 2 else "Uncommon", pct))
    out.append('</table><h3 id="x">x</h3>')
    return "".join(out)


class Env(v2.Env):
    pass


# ---------------------------------------------------------------- finding 1: relic probabilities
class RelicOdds(Env):
    def setUp(self):
        super().setUp()
        refresh.LOG = self.d / "r.log"
        self.cat = catalog.parse_items(v2.market_items())
        self.names = ["Frame%d Prime Part0" % i for i in range(1, 7)]
        self.cache = {"records": {}, "relic_avail": {}}

    def test_parser_reads_numbers_keeps_forma_and_ignores_labels(self):
        r = refresh.parse_relic_probs(relic_page())
        self.assertEqual(len(r), 450)
        self.assertEqual([n for n, _ in r["Axi Z3"]["Intact"]][3], "Forma Blueprint")      # non-Prime slot preserved
        for ref in CH:
            self.assertAlmostEqual(sum(p for _, p in r["Axi Z3"][ref]), 100.0, delta=0.1)
            self.assertEqual(len(r["Axi Z3"][ref]), 6)
        self.assertEqual(r["Axi Z3"]["Radiant"][5][1], 10.0)

    def test_parser_drops_only_the_invalid_relic(self):
        bad = lambda i, ref, j, n, p: (n, 3.0) if (i == 7 and ref == "Flawless" and j == 0) else (n, p)      # impossible chance
        r = refresh.parse_relic_probs(relic_page(mutate=bad))
        self.assertNotIn("Axi Z7", r); self.assertIn("Axi Z8", r)
        swapped = lambda i, ref, j, n, p: ("Other Prime Thing", p) if (i == 9 and ref == "Radiant" and j == 0) else (n, p)   # slot list differs
        self.assertNotIn("Axi Z9", refresh.parse_relic_probs(relic_page(mutate=swapped)))
        moved = lambda i, ref, j, n, p: (n, {25.33: 11.0, 11.0: 25.33}.get(p, p)) if (i == 11 and ref == "Intact" and j in (0, 3)) else (n, p)
        self.assertNotIn("Axi Z11", refresh.parse_relic_probs(relic_page(mutate=moved)))                    # tiers not 3/2/1
        with self.assertRaises(ValueError): refresh.parse_relic_probs(relic_page(n=100))                    # table too small

    def test_constant_price_invariance_audit_case(self):
        """Axi A1 shape: six slots priced 10p each must be worth ~10p at EVERY refinement, never 5.7 .. 11.0."""
        probs = probs_for(self.names)
        for ref in intel.REFINEMENTS:
            v = intel.relic_value("Axi A1", probs, self.cache, self.cat, lambda k: 10.0, ref)
            self.assertAlmostEqual(v["ev_plat"], 10.0, delta=0.01, msg=ref)
            self.assertLessEqual(v["ev_plat"], 10.0)                                   # never above the best payout
            self.assertTrue(v["complete_plat"])
        g = intel.refinement_gain("Axi A1", probs, self.cache, self.cat, lambda k: 10.0)
        for ref in ("Exceptional", "Flawless", "Radiant"): self.assertAlmostEqual(g[ref]["gain"], 0.0, delta=0.01)

    def test_ev_bounded_by_payouts_for_arbitrary_prices(self):
        probs = probs_for(self.names)
        prices = {n.lower(): p for n, p in zip(self.names, (3.0, 40.0, 7.0, 0.0, 15.0, 90.0))}
        for ref in intel.REFINEMENTS:
            v = intel.relic_value("Axi A1", probs, self.cache, self.cat, lambda k: prices.get(k), ref)
            self.assertLessEqual(v["ev_plat"], max(prices.values()) + 1e-9)
            self.assertGreaterEqual(v["ev_plat"], min(prices.values()))

    def test_forma_is_an_explicit_zero_not_a_gap(self):
        names = ["Frame1 Prime Part0", "Frame2 Prime Part0", "Frame3 Prime Part0", "Forma Blueprint", "Frame5 Prime Part0", "Frame6 Prime Part0"]
        v = intel.relic_value("Axi A1", probs_for(names), self.cache, self.cat, lambda k: None if k == "forma blueprint" else 10.0, "Intact")
        forma = next(r for r in v["rewards"] if r["name"] == "Forma Blueprint")
        self.assertEqual((forma["plat"], forma["ducats"]), (0.0, 0)); self.assertTrue(v["complete_plat"])
        self.assertAlmostEqual(v["ev_plat"], 10.0 * (100 - 11.0) / 100, delta=0.01)

    def test_invalid_or_missing_odds_show_no_value(self):
        for probs in (None, {}, {"Intact": [["a", 50.0]]}, {"Intact": [[n, 10.0] for n in self.names]}):
            v = intel.relic_value("Axi A1", probs, self.cache, self.cat, lambda k: 10.0, "Intact")
            self.assertIsNone(v["ev_plat"]); self.assertIsNone(v["ev_ducats"]); self.assertTrue(v["problem"])
        legacy = intel.relic_rows({"relic_rewards": {"Axi A1": self.names}, "relic_rarity": {"Axi A1": {n: "Rare" for n in self.names}}}, self.cat, lambda k: 10.0)
        self.assertIsNone(legacy[0]["ev_plat"])                                             # v2.0.0 labels are never used again

    def test_partial_pricing_is_a_labelled_lower_bound_and_claims_no_gain(self):
        probs = probs_for(self.names)
        part = lambda k: 10.0 if k != "frame6 prime part0" else None
        v = intel.relic_value("Axi A1", probs, self.cache, self.cat, part, "Radiant")
        self.assertFalse(v["complete_plat"]); self.assertLess(v["priced_pct"], 100); self.assertIsNotNone(v["ev_plat"])
        self.assertTrue(all(x is None for x in intel.refinement_gain("Axi A1", probs, self.cache, self.cat, part).values()))

    def test_ducats_and_platinum_coverage_are_separate(self):
        probs = probs_for(self.names)
        v = intel.relic_value("Axi A1", probs, self.cache, self.cat, lambda k: 10.0, "Intact")
        self.assertTrue(v["complete_plat"]); self.assertIn("ducat_pct", v)

    def test_old_cache_without_odds_is_refetched(self):
        c = refresh.blank(); c["relic_rewards"] = {"Axi A1": ["x"]}; c["sources"]["drops"] = {"at": T0.isoformat(), "attempt": None, "status": "ok", "error": None}
        self.assertTrue(refresh.due(c, "drops", T0 + H))
        c["relic_probs"] = {}
        self.assertFalse(refresh.due(c, "drops", T0 + H))


# ---------------------------------------------------------------- finding 2: false freshness
class PriceFreshness(Env):
    def setUp(self):
        super().setUp()
        refresh.ROOT = self.d; refresh.CACHE = self.d / "cache.json"; refresh.MARKET = self.d / "m.json"; refresh.MAP_PATH = self.d / "ids.json"; refresh.LOG = self.d / "r.log"
        self.cat = catalog.parse_items(v2.market_items())
        rows = providers.parse_table(v2.feed())
        self.legacy = {"schema": 3, "sources": {"prices": {"at": (T0 - 74 * H).isoformat(), "status": "failed", "error": "http_503"}},
                       "records": {k: {"name": r["n"], "estimated_plat": r["p"], "availability": "unknown"} for k, r in rows.items()},
                       "price_rows": rows, "price_at": (T0 - 74 * H).isoformat()}                      # NO price_meta (the installed shape)

    def ok_get(self, bad_slug=None):
        def get(url, *a):
            if bad_slug and bad_slug in url: raise TimeoutError()
            return providers.HttpResult(200, json.dumps(v2.stats()))
        return get

    def test_fresh_item_never_revives_unrelated_expired_price(self):
        before = dict(self.legacy)
        c2, quotes, _ = refresh.with_prices(self.legacy, ["frame1 prime part0"], T0, self.ok_get(), self.cat)
        self.assertEqual(quotes["frame1 prime part0"]["source"], "market")
        self.assertEqual(c2["price_at"], before["price_at"])                                      # bulk time untouched
        c3, q3, _ = refresh.with_prices(c2, ["frame2 prime part0"], T0, self.ok_get("f2_prime_p0"), self.cat)
        self.assertIsNone(q3["frame2 prime part0"])                                              # 74 h old feed stays unusable

    def test_repeated_pricing_cannot_make_bulk_table_look_young(self):
        c = self.legacy
        for k in ("frame1 prime part0", "frame3 prime part0"):
            c, _, _ = refresh.with_prices(c, [k], T0, self.ok_get(), self.cat)
        _, q, _ = refresh.with_prices(c, ["frame9 prime part1"], T0, self.ok_get("f9_prime_p1"), self.cat)
        self.assertIsNone(q["frame9 prime part1"])

    def test_unknown_bulk_age_is_unusable(self):
        legacy = dict(self.legacy, sources={}); legacy.pop("price_at")
        self.assertIsNone(refresh.price_meta(legacy))
        _, q, _ = refresh.with_prices(legacy, ["frame1 prime part0"], T0, self.ok_get("f1_prime_p0"), self.cat)
        self.assertIsNone(q["frame1 prime part0"])

    def test_boundaries_24_and_72_hours(self):
        for hours, expect in ((23, "current"), (25, "stale"), (71, "stale"), (73, None)):
            cache = dict(self.legacy, sources={"prices": {"at": (T0 - hours * H).isoformat()}})
            _, q, _ = refresh.with_prices(cache, ["frame1 prime part1"], T0, self.ok_get("f1_prime_p1"), self.cat)
            got = q["frame1 prime part1"]
            self.assertEqual(None if got is None else providers.freshness(got, T0) if hours > 1 else "fresh", expect if expect != "current" else "current", msg=str(hours))

    def test_young_feed_candidate_only_when_its_own_time_is_young(self):
        cache = dict(self.legacy, price_meta={"provider": "wfinfo_primary", "retrieved_at": (T0 - dt.timedelta(minutes=5)).isoformat(), "modified_iso": None})
        calls = []
        def get(url, *a): calls.append(url); return providers.HttpResult(200, json.dumps(v2.stats()))
        refresh.with_prices(cache, ["frame1 prime part0"], T0, get, self.cat)
        self.assertEqual(calls, [])                         # a 5-minute-old table is a real young candidate: no market call needed
        old = dict(self.legacy)
        refresh.with_prices(old, ["frame1 prime part0"], T0, get, self.cat)
        self.assertEqual(len(calls), 1)                     # the expired table must not suppress the market attempt

    def test_shared_selector_prefers_the_younger_source_everywhere(self):
        feed_new = {"p": 5.0, "v": 20}
        table = {"provider": "wfinfo_primary", "retrieved_at": (T0 - H * 0.2).isoformat(), "modified_iso": None, "rows": {"k": feed_new}}
        old_mkt = {"plat": 9.0, "quoted_at": (T0 - 20 * H).isoformat(), "source": "market"}
        best = providers.youngest(providers.usable_candidates(old_mkt, feed_new, table, T0), T0)
        self.assertEqual(best["plat"], 5.0)                 # newer feed beats an older market quote (relic.price_of used to prefer the market)
        self.assertEqual(providers.usable_candidates(None, feed_new, {}, T0), [])


# ---------------------------------------------------------------- finding 3: availability
class RelicAvailability(unittest.TestCase):
    def test_shared_part_does_not_make_the_other_relic_available(self):
        c = {"records": {}, "sources": {"drops": {"at": T0.isoformat()}},
             "relic_rewards": {"Axi A1": ["Shared Prime Part", "A"], "Axi A2": ["Shared Prime Part", "B"], "Axi A3": ["C"]},
             "relic_sources": {"Axi A1": ["missionRewards: X"]},
             "offers": {"Axi A3": [{"expiry": (T0 + H).isoformat(), "path": "p"}], "Axi A9": [{"expiry": (T0 - H).isoformat(), "path": "p"}]}}
        e = refresh.effective(c, T0)["relic_avail"]
        self.assertEqual(e, {"Axi A1": "listed_drop", "Axi A3": "resurgence"})                 # A2 and expired A9 are NOT available

    def test_stale_drop_table_and_expired_offer_give_nothing(self):
        c = {"records": {}, "sources": {"drops": {"at": (T0 - 9 * 24 * H).isoformat()}}, "relic_sources": {"Axi A1": ["x"]},
             "offers": {"Axi A3": [{"expiry": (T0 - H).isoformat(), "path": "p"}]}}
        self.assertEqual(refresh.effective(c, T0)["relic_avail"], {})

    def test_relic_value_uses_exact_relic_availability(self):
        v = intel.relic_value("Axi A2", probs_for(["a", "b", "c", "d", "e", "f"]), {"relic_avail": {"Axi A1": "listed_drop"}}, None, lambda k: 1.0, "Intact")
        self.assertEqual(v["avail"], "unknown")


# ---------------------------------------------------------------- finding 4: certainty
class Certainty(Env):
    def stats_at(self, newest, vol=4, n=1):
        return {"payload": {"statistics_closed": {"48hours": [{"datetime": newest, "volume": vol, "avg_price": 8.0, "min_price": 7.0, "max_price": 9.0}] * n, "90days": []}}}

    def test_ancient_or_undated_or_future_buckets_are_rejected(self):
        self.assertIsNone(providers.quote_from_stats(self.stats_at("2020-01-01T00:00:00+00:00"), T0))        # the audit's 8p / high / 2020 case
        self.assertIsNone(providers.quote_from_stats(self.stats_at(None), T0))
        self.assertIsNone(providers.quote_from_stats(self.stats_at("garbage"), T0))
        self.assertIsNone(providers.quote_from_stats(self.stats_at((T0 + 3 * H).isoformat()), T0))
        self.assertIsNone(providers.quote_from_stats(self.stats_at((T0 - 60 * H).isoformat()), T0))           # outside the 48 h window
        self.assertEqual(providers.quote_from_stats(self.stats_at((T0 - H).isoformat()), T0)["newest_trade_at"], (T0 - H).isoformat())

    def test_daily_rows_with_missing_dates_do_not_pass(self):
        s = {"payload": {"statistics_closed": {"48hours": [], "90days": [{"volume": 9, "avg_price": 5.0}] * 3}}}
        self.assertIsNone(providers.quote_from_stats(s, T0))

    def test_malformed_rows_are_skipped_not_fatal(self):
        s = self.stats_at((T0 - H).isoformat()); s["payload"]["statistics_closed"]["48hours"] += ["junk", {"volume": True, "avg_price": 5, "datetime": (T0 - H).isoformat()}, {"volume": -3, "avg_price": 5, "datetime": (T0 - H).isoformat()}, {"volume": 2, "avg_price": "x", "datetime": (T0 - H).isoformat()}]
        self.assertEqual(providers.quote_from_stats(s, T0)["volume"], 4)

    def test_old_newest_trade_lowers_confidence(self):
        self.assertEqual(providers.confidence("48h", 20, 9, 11, 10, 3600), "high")
        self.assertEqual(providers.confidence("48h", 20, 9, 11, 10, 30 * 3600), "medium")
        self.assertEqual(providers.confidence("48h", 20, 9, 11, 10, 80 * 3600), "low")


class Headline(v2.Intel):
    """v2.Intel's fixtures; re-run its tests too (inherited) so the original behaviour stays pinned."""

    def test_floor_headline_is_unconfirmed_when_another_reward_is_unpriced(self):
        r = self.ev(["Frame1 Prime Part0", "Frame1 Prime Part2"], {"frame1 prime part0": self.q(8)}, {"headline": "Platinum", "min_plat": 10})   # audit case
        self.assertEqual(r["headline"]["kind"], "ducats"); self.assertFalse(r["headline"]["confirmed"])
        self.assertIn("unpriced", r["headline"]["caution"])

    def test_floor_headline_confirmed_only_with_complete_trustworthy_prices(self):
        r = self.ev(["Frame1 Prime Part0", "Frame1 Prime Part2"], {"frame1 prime part0": self.q(8), "frame1 prime part2": self.q(5)}, {"min_plat": 10})
        self.assertTrue(r["headline"]["confirmed"])

    def test_low_confidence_old_or_close_prices_are_not_confirmed(self):
        two = ["Frame1 Prime Part0", "Frame2 Prime Part0"]
        low = self.ev(two, {"frame1 prime part0": self.q(30, conf="low"), "frame2 prime part0": self.q(10)})
        self.assertFalse(low["best_plat"]["confirmed"]); self.assertFalse(low["headline"]["confirmed"])
        old = self.ev(two, {"frame1 prime part0": self.q(30, age_h=30), "frame2 prime part0": self.q(10)})
        self.assertFalse(old["headline"]["confirmed"])
        close = self.ev(two, {"frame1 prime part0": self.q(20), "frame2 prime part0": self.q(19)})
        self.assertFalse(close["headline"]["confirmed"])
        good = self.ev(two, {"frame1 prime part0": self.q(30), "frame2 prime part0": self.q(10)})
        self.assertTrue(good["headline"]["confirmed"])

    def test_collection_not_confirmed_when_a_reward_is_missing_from_the_catalog(self):
        self.st.set_owned("Frame1 Prime Part1", 1)
        r = self.ev(["Frame1 Prime Part0", "Mystery Prime Thing"], {"frame1 prime part0": self.q(5)}, {"headline": "Collection first"})
        self.assertFalse(r["collection"]["confirmed"]); self.assertFalse(r["headline"]["confirmed"])

    def test_wanted_only_profile_enables_collection_priority(self):
        self.st.set_wanted("Frame2 Prime", True)
        r = self.ev(["Frame1 Prime Part0", "Frame2 Prime Part0"], {"frame1 prime part0": self.q(5), "frame2 prime part0": self.q(9)})
        self.assertTrue(r["tracking"]); self.assertEqual(r["collection"]["slots"], [2])

    def test_unknown_slot_blocks_ducat_confirmation(self):
        r = self.ev(["Frame1 Prime Part0", "Mystery Prime Thing"], {})
        self.assertFalse(r["best_ducats"]["confirmed"])


# ---------------------------------------------------------------- finding 6: inventory and recovery
class Inventory(Env):
    def test_repeated_and_changed_selections_count_one_unit(self):
        s = store.Store(self.d / "u.json")
        e = s.log_result([{"name": "A", "countable": True, "quantity": 1}, {"name": "B", "countable": True, "quantity": 1}])
        s.take(e, 1); s.take(e, 1); s.take(e, 2)                                            # the audit's 1, 1, 2
        self.assertEqual((s.owned("a"), s.owned("b")), (0, 1))
        s.take(e, 1); self.assertEqual((s.owned("a"), s.owned("b")), (1, 0))
        s2 = store.Store(self.d / "u.json"); self.assertEqual((s2.owned("a"), s2.owned("b")), (1, 0))      # same after restart
        self.assertEqual(s2.data["history"][-1]["taken"], 1)

    def test_taking_a_non_countable_after_a_countable_reverses_it(self):
        s = store.Store(self.d / "u.json")
        e = s.log_result([{"name": "A", "countable": True, "quantity": 2}, {"name": "Forma Blueprint", "countable": False}])
        s.take(e, 1); self.assertEqual(s.owned("a"), 2); s.take(e, 2); self.assertEqual(s.owned("a"), 0)

    def test_failed_save_leaves_memory_and_disk_unchanged(self):
        s = store.Store(self.d / "u.json"); s.set_owned("a", 1)
        real = store.os.replace
        def boom(*a): raise OSError(28, "No space left on device")
        store.os.replace = boom
        try:
            with self.assertRaises(OSError): s.set_owned("a", 5)
            with self.assertRaises(OSError): s.set_mastered("Ash Prime", True)
            e = None
            with self.assertRaises(OSError): e = s.log_result([{"name": "A", "countable": True}])
        finally: store.os.replace = real
        self.assertEqual((s.owned("a"), s.data["mastered"], s.data["history"]), (1, [], []))
        self.assertEqual(store.Store(self.d / "u.json").owned("a"), 1)
        self.assertEqual(list(self.d.glob("tmp*")), [])                                      # no leftover temp files

    def test_import_rejects_null_wrong_type_and_future_files_without_changes(self):
        s = store.Store(self.d / "u.json"); s.set_owned("a", 3)
        for i, body in enumerate(['{"inventory": null}', '[]', '{"inventory": {"a": "3"}}', '{"inventory": {}, "history": {}}', '{"version": 9, "inventory": {}}', '{"inventory": {"a": -1}}']):
            (self.d / ("bad%d.json" % i)).write_text(body)
            with self.assertRaises(ValueError, msg=body): s.import_from(self.d / ("bad%d.json" % i))
            with self.assertRaises(ValueError, msg=body): s.import_from(self.d / ("bad%d.json" % i), merge=True)
        self.assertEqual(s.owned("a"), 3); self.assertEqual(store.Store(self.d / "u.json").owned("a"), 3)

    def test_valid_json_with_bad_schema_recovers_from_backup(self):
        p = self.d / "u.json"; s = store.Store(p); s.set_owned("abc", 5); s.set_owned("abc", 5)      # second save makes the backup
        for body in ("[]", "null", '{"inventory": null}', '{"inventory": {"abc": "x"}}'):
            p.write_text(body); s2 = store.Store(p)
            self.assertEqual(s2.owned("abc"), 5, msg=body); self.assertEqual(s2.note, "restored from backup")

    def test_corrupt_primary_never_overwrites_a_good_backup(self):
        p = self.d / "u.json"; s = store.Store(p); s.set_owned("abc", 5); s.set_owned("abc", 5)
        p.write_text("[]"); s2 = store.Store(p); self.assertEqual(s2.owned("abc"), 5)
        p.write_text("{broken"); s3 = store.Store(p); s3.set_owned("zzz", 1)                  # save while the primary is corrupt on disk? it was replaced by backup data in memory
        self.assertEqual(json.loads(p.with_name("u.bak.json").read_text())["inventory"], {"abc": 5})
        self.assertTrue(list(self.d.glob("u.corrupt-*.json")))

    def test_unreadable_everything_starts_empty_with_a_visible_note(self):
        p = self.d / "u.json"; p.write_text("{broken"); s = store.Store(p)
        self.assertEqual(s.data, store.blank()); self.assertIn("could not be read", s.note)

    def test_merge_orders_history_chronologically_across_overlapping_files(self):
        a = store.Store(self.d / "a.json"); b = store.Store(self.d / "b.json")
        for i in range(0, 400): a.log_result([{"name": "n%d" % i}], T0 + dt.timedelta(minutes=2 * i))
        for i in range(0, 400): b.log_result([{"name": "m%d" % i}], T0 + dt.timedelta(minutes=2 * i + 1))
        a.export_to(self.d / "x.json"); b.import_from(self.d / "x.json", merge=True)
        at = [e["at"] for e in b.data["history"]]
        self.assertEqual(at, sorted(at)); self.assertEqual(len(at), store.HISTORY_CAP)
        self.assertEqual(at[-1], (T0 + dt.timedelta(minutes=2 * 399 + 1)).isoformat())          # newest survive the cap

    def test_legacy_history_without_ids_loads_and_can_be_taken(self):
        p = self.d / "u.json"
        p.write_text(json.dumps({"version": 1, "inventory": {}, "mastered": [], "wanted": [], "history": [{"at": T0.isoformat(), "rewards": [{"name": "A", "countable": True, "quantity": 1}], "taken": None}]}))
        s = store.Store(p); s.take(s.data["history"][0], 1); self.assertEqual(s.owned("a"), 1)


# ---------------------------------------------------------------- finding 7: providers
class Providers(Env):
    P = "wfinfo_primary"; S = "wfinfo_secondary"

    def test_validators_are_never_paired_with_another_providers_rows(self):
        """A200 -> B200 -> A returns 304: the stored rows belong to B, so A must be asked unconditionally."""
        sent = []
        mode = {"a": 200}
        def get(url, etag=None, mod=None, *a):
            who = self.P if "warframestat" in url else self.S
            sent.append((who, etag))
            if who == self.P and mode["a"] == "down": raise TimeoutError()
            if who == self.P and etag == '"A1"': return providers.HttpResult(304)
            return providers.HttpResult(200, v2.feed(), '"A1"' if who == self.P else '"B1"', "Sun, 20 Dec 2026 11:00:00 GMT")
        r1 = providers.fetch_table(get, t=T0)
        stored = {"provider": r1["provider"], "etag": r1["etag"], "modified": r1["modified"]}
        self.assertEqual(r1["provider"], self.P)
        mode["a"] = "down"; sent.clear()
        r2 = providers.fetch_table(get, force=True, t=T0 + H, stored=stored)                # primary fails, secondary serves rows
        self.assertEqual(r2["provider"], self.S); self.assertFalse(r2["unchanged"])
        stored = {"provider": r2["provider"], "etag": r2["etag"], "modified": r2["modified"]}
        mode["a"] = 200; sent.clear()
        r3 = providers.fetch_table(get, force=True, t=T0 + 2 * H, stored=stored)
        self.assertEqual(sent[0], (self.P, None))                                           # NOT '"A1"': stored rows are B's
        self.assertFalse(r3["unchanged"]); self.assertIsNotNone(r3["rows"])

    def test_304_without_stored_rows_is_a_failure_not_empty_data(self):
        get = lambda url, e=None, m=None, *a: providers.HttpResult(304)
        with self.assertRaises(providers.AllFailed): providers.fetch_table(get, t=T0)
        with self.assertRaises(providers.AllFailed): providers.fetch_table(get, t=T0 + H, stored={"provider": self.P, "etag": None, "modified": None})

    def test_unchanged_updates_stored_validators(self):
        get = lambda url, e=None, m=None, *a: providers.HttpResult(304, etag='"A2"')
        r = providers.fetch_table(get, t=T0, stored={"provider": self.P, "etag": '"A1"', "modified": "Sun, 20 Dec 2026 11:00:00 GMT"})
        self.assertEqual((r["unchanged"], r["etag"]), (True, '"A2"'))

    def test_refresh_end_to_end_keeps_validators_with_their_rows(self):
        refresh.ROOT = self.d; refresh.CACHE = self.d / "cache.json"; refresh.MARKET = self.d / "m.json"; refresh.MAP_PATH = self.d / "ids.json"; refresh.LOG = self.d / "r.log"
        seen = []
        def get_http(url, etag=None, mod=None, *a):
            seen.append((url, etag))
            return providers.HttpResult(200, v2.feed(), '"E1"', "Sun, 20 Dec 2026 11:00:00 GMT")
        c = refresh.blank(); c["price_rows"] = providers.parse_table(v2.feed()); c["price_meta"] = {"provider": self.P, "etag": '"E1"', "modified": "Sun, 20 Dec 2026 11:00:00 GMT", "retrieved_at": T0.isoformat()}
        self.assertTrue(refresh.update_source(c, "prices", T0 + 2 * H, lambda name, url=None: v2.feed()))
        self.assertIn("etag", c["price_meta"])

    def test_retry_after_numeric_and_http_date_and_cap(self):
        self.assertEqual(providers.retry_after_s("120", T0), 120)
        self.assertEqual(providers.retry_after_s("99999999", T0), 86400)
        self.assertEqual(providers.retry_after_s("Sun, 20 Dec 2026 13:00:00 GMT", T0), 3600)
        self.assertIsNone(providers.retry_after_s("soon", T0)); self.assertIsNone(providers.retry_after_s(None, T0))
        e = providers.entry({}, "x"); providers.record_fail(e, T0, providers._HttpFail(503, "Sun, 20 Dec 2026 15:00:00 GMT"), lambda: 0.0)
        self.assertGreaterEqual((providers.parse_time(e["next_at"]) - T0).total_seconds(), 3 * 3600)

    def test_manual_refresh_does_not_override_a_server_cooldown(self):
        e = providers.entry({}, "x"); providers.record_fail(e, T0, providers._HttpFail(429, "1800"), lambda: 0.0)
        self.assertFalse(providers.may_try(e, T0 + dt.timedelta(minutes=5), force=True))
        self.assertTrue(providers.may_try(e, T0 + dt.timedelta(minutes=31), force=True))
        e2 = providers.entry({}, "y"); providers.record_fail(e2, T0, TimeoutError())
        self.assertTrue(providers.may_try(e2, T0 + dt.timedelta(seconds=1), force=True))       # our own backoff still yields to manual

    def test_market_pauses_after_repeated_failures_and_recovers(self):
        calls = []
        def dead(url, *a): calls.append(url); raise TimeoutError()
        items = [("k%d" % i, "Frame%d Prime Part0" % i, "s%d" % i) for i in range(6)]
        providers.price_items(items, T0, None, dead)
        self.assertEqual(len(calls), providers.MARKET_FAIL_LIMIT)                            # then paused; the rest were not attempted
        calls.clear(); out, notes = providers.price_items(items[:2], T0 + dt.timedelta(minutes=1), None, dead)
        self.assertEqual(calls, []); self.assertIn("paused", notes["k0"])
        ok = lambda url, *a: providers.HttpResult(200, json.dumps(v2.stats()))
        out, _ = providers.price_items(items[:1], T0 + H, None, ok)                          # backoff elapsed
        self.assertEqual(out["k0"]["source"], "market")
        self.assertEqual(providers.state()["market"]["fails"], 0)

    def test_a_missing_item_is_not_a_provider_failure(self):
        def nf(url, *a): raise providers._HttpFail(404)
        providers.price_items([("k%d" % i, "n", "s%d" % i) for i in range(6)], T0, None, nf)
        self.assertEqual(providers.state().get("market", {}).get("fails", 0), 0)

    def test_live_requests_share_one_deadline(self):
        seen = []
        def slow(url, etag, mod, timeout, limit):
            seen.append(timeout); return providers.HttpResult(200, json.dumps(v2.stats()))
        providers.price_items([("k1", "n", "s1")], T0, None, slow, budget=2.0)
        self.assertLessEqual(seen[0], 2.0)                                                   # request timeout capped to the remaining budget
        out, notes = providers.price_items([("k2", "n", "s2")], T0, None, slow, budget=0.0)
        self.assertEqual(len(seen), 1); self.assertIn("time budget", notes["k2"])


# ---------------------------------------------------------------- finding 5 / controller-level (stubs, no Tk, no game)
class Controller(Env):
    @classmethod
    def setUpClass(cls):
        import relic
        cls.relic = relic

    class Ui:
        def __init__(self): self.shown, self.status, self.takes = [], [], 0
        def show_result(self, result, message=None): self.shown.append((result, message))
        def set_busy(self, b): pass
        def set_status(self, t, l): self.status.append((t, l))
        def refresh_take_buttons(self): self.takes += 1

    class Root:
        def after(self, ms, fn=None, *a): return "id"
        def after_cancel(self, i): pass
        def clipboard_clear(self): pass
        def clipboard_append(self, t): pass

    class Markers:
        def __init__(self): self.windows = []; self.shown = []; self.rect = None; self.centers = []
        def show(self, result, warning=''): self.shown.append((result, warning))
        def clear(self): pass

    def make(self):
        R = self.relic
        u = object.__new__(R.Utility)
        u.ui, u.root, u.markers = self.Ui(), self.Root(), self.Markers()
        u.store = store.Store(self.d / "u.json"); u.options = {"duration": 4, "clipboard": False, "auto": True}
        u.busy = True; u.auto_capture = False; u.generation = 0; u.capture_id = 1; u.entry = None; u.last = None; u.hide = None
        u.cache = {"records": {}}; u.cat = None
        u.gate = R.Gate(); u.watch_timer = None; u.recheck = None
        return u

    def result(self, n=2, recognized=True):
        cards = [{"slot": i + 1, "item": "A%d" % i if recognized else None, "quantity": 1, "recognized": recognized, "special": False, "plat": 5.0, "ducats": 15, "quote": None, "countable": True} for i in range(n)]
        return {"cards": cards, "layout_ok": True, "best_plat": {"slots": [1]}, "best_ducats": {"slots": [1]}, "collection": {"slots": []}, "headline": {"slots": [1], "kind": "plat", "confirmed": True, "why": ""}, "warnings": []}

    def patched(self, owner=("w", (0, 0, 1920, 1080))):
        R = self.relic
        old = (R.native.client, R.geometry.matches)
        R.native.client = lambda: owner; R.geometry.matches = lambda rect: True
        self.addCleanup(lambda: (setattr(R.native, "client", old[0]), setattr(R.geometry, "matches", old[1])))
        return owner

    def test_late_result_for_an_older_capture_is_rejected(self):
        owner = self.patched(); u = self.make(); u.capture_id = 2
        u.complete(owner, self.relic.time.perf_counter(), 0, self.result(), [(1, 1), (2, 2)], None, 1)         # started as capture 1
        self.assertEqual(u.ui.shown[-1][1], "Reward screen changed"); self.assertIsNone(u.entry); self.assertIsNone(u.last)
        self.assertEqual(u.store.data["history"], [])

    def test_screen_loss_mid_read_invalidates_even_if_header_returns(self):
        R = self.relic; owner = self.patched(); u = self.make()
        R.native.client = lambda: owner
        u.markers.windows = []; u.options["auto"] = True; u.display_owner = owner
        old = R.geometry.matches; R.geometry.matches = lambda rect: False
        try: u.watch()
        finally: R.geometry.matches = old
        self.assertEqual(u.capture_id, 2)                                                    # watch() invalidated the in-flight read
        u.complete(owner, R.time.perf_counter(), 0, self.result(), [(1, 1), (2, 2)], None, 1)
        self.assertEqual(u.ui.shown[-1][1], "Reward screen changed")

    def test_incomplete_automatic_read_is_neither_shown_logged_nor_selectable(self):
        owner = self.patched(); u = self.make(); u.auto_capture = True
        u.entry = {"id": "old"}; u.last = self.result()                                      # a previous capture's selection target
        u.complete(owner, self.relic.time.perf_counter(), 0, self.result(recognized=False), [(1, 1), (2, 2)], None, 1)
        self.assertEqual(u.ui.shown, []); self.assertEqual(u.store.data["history"], []); self.assertEqual(u.markers.shown, [])

    def test_complete_result_binds_selection_to_this_capture_only(self):
        owner = self.patched(); u = self.make()
        res = self.result()
        u.complete(owner, self.relic.time.perf_counter(), 0, res, [(1, 1), (2, 2)], None, 1)
        self.assertIsNotNone(u.entry); self.assertIs(u.last, res)
        u.took(2); self.assertEqual(u.store.data["history"][-1]["taken"], 2)
        self.assertEqual(u.store.owned("a1"), 1)
        u.took(2); u.took(1); self.assertEqual((u.store.owned("a0"), u.store.owned("a1")), (1, 0))

    def test_delayed_result_is_rejected_by_one_wall_clock_deadline(self):
        owner = self.patched(); u = self.make()
        u.complete(owner, self.relic.time.perf_counter() - self.relic.DEADLINE - 1, 0, self.result(), [(1, 1), (2, 2)], None, 1)
        self.assertIn("delayed", u.ui.shown[-1][1]); self.assertEqual(u.store.data["history"], [])

    def test_took_with_no_bound_entry_does_nothing(self):
        u = self.make(); u.last = self.result(); u.entry = None
        u.took(1); self.assertEqual(u.store.data["inventory"], {})

    def test_failed_save_is_reported_and_state_unchanged(self):
        u = self.make(); u.last = self.result(); u.entry = u.store.log_result([{"name": "A0", "countable": True, "quantity": 1}])
        real = store.os.replace
        store.os.replace = lambda *a: (_ for _ in ()).throw(OSError(13, "Access is denied"))
        try: u.took(1)
        finally: store.os.replace = real
        self.assertEqual(u.store.data["inventory"], {}); self.assertEqual(u.ui.status[-1][1], "bad"); self.assertIn("Not saved", u.ui.status[-1][0])

    def run_ocr(self, cards, n_centers):
        R = self.relic
        owner = ("w", (0, 0, 1920, 1080))
        olds = (R.native.client, R.geometry.band_ex, R.subprocess.run)
        R.native.client = lambda: owner; R.geometry.band_ex = lambda rect: ([(i, i) for i in range(n_centers)], b"BM", None)
        class P: stdout = json.dumps({"cards": cards}).encode()
        R.subprocess.run = lambda *a, **k: P
        try: return R.recognize({"records": {"a": {"name": "A"}}}, owner)
        finally: R.native.client, R.geometry.band_ex, R.subprocess.run = olds

    def test_ocr_helper_contract_four_records_trimmed_only_when_trailing_slots_are_empty(self):
        # The shipped recognize.exe ALWAYS emits four records (see test_candidate2.NativeContract for the real executable).
        card = lambda i, item="A": {"slot": i, "raw": item or "", "label": item, "item": item, "quantity": 1 if item else None}
        blank = lambda i: {"slot": i, "raw": "", "label": None, "item": None, "quantity": None}
        for n in (1, 2, 3, 4):
            cards = [card(i) for i in range(1, n + 1)] + [blank(i) for i in range(n + 1, 5)]
            self.assertEqual([c["slot"] for c in self.run_ocr(cards, n)[1]], list(range(1, n + 1)))
        for cards, n in (([card(1), card(2)], 2),                                              # fewer than four records
                         ([card(1), card(2), card(3), blank(4)], 2),                           # a reward outside the layout
                         ([card(2), card(1), blank(3), blank(4)], 2),                          # scrambled
                         ([card(1), {"slot": 3}, blank(3), blank(4)], 2),
                         ([], 0)):
            with self.assertRaises(ValueError): self.run_ocr(cards, n)
    def test_price_relic_does_not_replace_shared_cache(self):
        u = self.make(); u.cache = {"relic_rewards": {"Axi A1": ["Frame1 Prime Part0"]}, "records": {}, "sources": {}}
        before = u.cache; seen = []
        u.root.after = lambda ms, fn=None, *a: seen.append((fn, a))
        R = self.relic
        old = R.Thread; R.Thread = lambda target, daemon=True: type("T", (), {"start": lambda s: target()})()
        try: u.price_relic("Axi A1", lambda failed: None)
        finally: R.Thread = old
        self.assertIs(u.cache, before); self.assertEqual(len(seen), 1)

    def test_relic_rows_hide_values_until_odds_are_stored(self):
        u = self.make(); u.cache = {"relic_rewards": {"Axi A1": ["x"]}, "records": {}, "sources": {}}
        self.assertEqual(u.relic_rows("Radiant"), [])
        u.cache = None; self.assertIsNone(u.relic_rows("Radiant"))


if __name__ == "__main__":
    unittest.main()
