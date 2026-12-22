"""Read-only LIVE check of every provider and the v2 data layer. Uses a temporary data folder; never touches user data.
Run: py -3.13 -B tests\\live_check.py"""
import pathlib, sys, tempfile, time
APP = pathlib.Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP)); sys.dont_write_bytecode = True
import advisor, catalog, intel, providers, refresh, store

d = pathlib.Path(tempfile.mkdtemp())
refresh.ROOT = d; refresh.CACHE = d / "cache.json"; refresh.MARKET = d / "m.json"; refresh.MAP_PATH = d / "ids.json"; refresh.LOG = d / "refresh.log"
providers.STATE = d / "providers.json"; providers.QUOTES = d / "quotes.json"; catalog.PATH = d / "catalog.json"
t0 = time.perf_counter()
print("== providers (certificate verification ON)")
for name, url in providers.URLS.items():
    t = time.perf_counter()
    try:
        r = providers.http_get(url, timeout=12); rows = providers.parse_table(r.text)
        print("  %-17s OK   %d rows, etag=%s, last-modified=%s, %.2fs" % (name, len(rows), r.etag, r.modified, time.perf_counter() - t))
    except Exception as e:
        print("  %-17s FAIL %s  %s  %.2fs" % (name, providers.classify(e), str(e)[:110], time.perf_counter() - t))
print("== catalog (warframe.market item list)")
cat, note = catalog.refresh(); print("  ", note, "items=%d equipment=%d" % (len(cat["items"]), len(cat["equipment"])) if cat else "none")
print("== refresh from empty cache (drops, worldState, price table)")
t = time.perf_counter(); c, status = refresh.refresh(); print("  ", status, "%.2fs" % (time.perf_counter() - t))
for n, h in refresh.health(c).items(): print("   ", n, h)
print("   relic_rarity relics:", len(c.get("relic_rarity", {})), " relic_rewards:", len(c.get("relic_rewards", {})))
print("== providers state after refresh")
for n, e in providers.state().items(): print("   ", n, {k: e[k] for k in ("fails", "error", "next_at", "etag")})
print("== one reward screen of four real items, cold then warm")
names = ["Volt Prime Blueprint", "Ash Prime Chassis Blueprint", "Nyx Prime Blueprint", "Rhino Prime Systems Blueprint"]
keys = [advisor.key(n) for n in names]
for label in ("cold", "warm"):
    t = time.perf_counter(); c2, quotes, notes = refresh.with_prices(c, keys, catalog_=cat); el = time.perf_counter() - t
    print("  %s %.2fs" % (label, el))
st = store.Store(d / "u.json")
res = intel.evaluate([{"slot": i + 1, "item": n, "quantity": 1} for i, n in enumerate(names)], c2, cat, quotes, notes, st, {})
for x in res["cards"]:
    q = x["quote"] or {}
    print("   %-32s plat=%-6s ducats=%-4s vol=%-4s %-6s basis=%-4s newest_trade=%s fresh=%s" % (x["item"], x["plat"], x["ducats"], x["volume"], x["confidence"], q.get("basis"), q.get("newest_trade_at"), x["fresh"]))
print("   best_plat", res["best_plat"]["slots"], "confirmed", res["best_plat"]["confirmed"], "| best_ducats", res["best_ducats"]["slots"], "| headline", res["headline"]["kind"], res["headline"]["slots"])
print("   warnings:", res["warnings"])
print("== relic detail (Lith A1) at four refinements")
for ref in intel.REFINEMENTS:
    rv = intel.relic_value("Lith A1", c["relic_rewards"]["Lith A1"], c["relic_rarity"]["Lith A1"], c, cat, lambda k: (quotes.get(k) or {}).get("plat"), ref)
    print("   ", ref, "rarity_known", rv["rarity_known"], "ev_plat", rv["ev_plat"], "ev_ducats", rv["ev_ducats"], "priced%", rv["priced_pct"])
print("total %.1fs" % (time.perf_counter() - t0))
