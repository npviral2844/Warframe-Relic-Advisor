"""Price providers: conditional HTTP, per-provider backoff, per-item quotes.

Providers (all public, read-only, TLS verification always on):
  wfinfo_primary    api.warframestat.us/wfinfo/prices        bulk table
  wfinfo_secondary  wfinfo.duckdns.org:21606/wfinfo/prices   bulk table (WFInfo's own backup)
  market            api.warframe.market statistics           per item, on demand

A quote keeps three different times apart:
  quoted_at         when WE retrieved / validated it
  newest_trade_at   start of the newest trade bucket inside the window (None if the provider gives none)
  window            the span the average was computed over (e.g. "48h")
"""
import datetime as dt, json, math, os, pathlib, random, socket, ssl, threading, time, zlib
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import advisor

UTC = dt.timezone.utc
UA = "RelicAdvisor/2.0 (read-only community utility)"
URLS = {
    "wfinfo_primary": "https://api.warframestat.us/wfinfo/prices",
    "wfinfo_secondary": "https://wfinfo.duckdns.org:21606/wfinfo/prices",
}
MARKET_STATS = "https://api.warframe.market/v1/items/{}/statistics"
TIMEOUT = 10
MAX_BYTES = 12_000_000
BACKOFF_BASE = 300          # 5 min after the first failure, doubling ...
BACKOFF_CAP = 7200          # ... up to 2 h
TABLE_REFRESH = 3600        # healthy bulk table is re-validated hourly (cheap 304 when supported)
MARKET_FRESH = 1800         # a per-item market quote is reused for 30 min
MARKET_PACE = 0.4           # warframe.market allows 3 req/s; we stay at 2.5/s
MARKET_BUDGET = 6.0         # seconds one reward screen may spend on live quotes
MANUAL_MIN_GAP = 30         # seconds between manual refreshes
STATE = pathlib.Path("providers.json")   # relocated by relic.py to the user data folder
QUOTES = pathlib.Path("quotes.json")


def now():
    return dt.datetime.now(UTC)


def iso(t):
    return t.isoformat()


def parse_time(s):
    try:
        t = dt.datetime.fromisoformat(s)
        return t if t.tzinfo else t.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def age_s(s, t):
    p = parse_time(s)
    return None if p is None else (t - p).total_seconds()


# ---------- files ----------
def _atomic(p, obj):
    import tempfile
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=p.parent, delete=False) as f:
            tmp = pathlib.Path(f.name)
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


def _load(p, default):
    try:
        v = json.loads(pathlib.Path(p).read_text(encoding="utf-8-sig"))
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


# ---------- HTTP ----------
class HttpResult:
    def __init__(self, status, text=None, etag=None, modified=None, retry_after=None):
        self.status, self.text, self.etag, self.modified, self.retry_after = status, text, etag, modified, retry_after


def _read_timeout(r, secs):
    """Best effort: shrink the socket timeout of an open response to the time left, so one slow read cannot overrun."""
    try:
        r.fp.raw._sock.settimeout(max(0.05, secs))
    except (AttributeError, OSError, ValueError):
        pass


def http_get(url, etag=None, modified=None, timeout=TIMEOUT, limit=MAX_BYTES):
    """GET with validators. 304 -> HttpResult(304). Certificate verification is never altered.
    `timeout` is a TOTAL budget for connect, headers and the whole body (a server trickling bytes cannot hold the caller
    longer), not only a per-read limit."""
    h = {"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip"}
    if etag:
        h["If-None-Match"] = etag
    if modified:
        h["If-Modified-Since"] = modified
    end = time.monotonic() + timeout
    try:
        with urlopen(Request(url, headers=h), timeout=timeout) as r:
            parts, n = [], 0
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    raise socket.timeout("total time budget spent")
                _read_timeout(r, left)
                c = r.read1(65536)      # returns what has arrived (one socket read), so the deadline is checked between reads
                if not c:
                    break
                n += len(c)
                if n > limit:
                    raise ValueError("oversized response")
                parts.append(c)
            b = b"".join(parts)
            if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                b = zlib.decompressobj(31).decompress(b, limit + 1)
                if len(b) > limit:
                    raise ValueError("oversized response")
            return HttpResult(r.status, b.decode("utf-8-sig"), r.headers.get("ETag"), r.headers.get("Last-Modified"))
    except HTTPError as e:
        try:
            if e.code == 304:
                return HttpResult(304)
            ra = e.headers.get("Retry-After") if e.headers else None
        finally:
            e.close()                       # an error response owns its socket: release it (was the ResourceWarning)
        raise _HttpFail(e.code, ra)


class _HttpFail(Exception):
    def __init__(self, code, retry_after=None):
        super().__init__("HTTP %d" % code)
        self.code, self.retry_after = code, retry_after


def classify(e):
    if isinstance(e, _HttpFail):
        return "http_%d" % e.code
    reason = getattr(e, "reason", e)
    if isinstance(reason, ssl.SSLCertVerificationError) or isinstance(e, ssl.SSLCertVerificationError):
        return "tls_untrusted"
    if isinstance(e, (socket.timeout, TimeoutError)) or isinstance(reason, (socket.timeout, TimeoutError)):
        return "timeout"
    if isinstance(e, (URLError, OSError, ConnectionError)):
        return "network"
    return "bad_data"


WHY = {"tls_untrusted": "certificate not trusted", "timeout": "timed out", "network": "unreachable",
       "bad_data": "unexpected data", "backoff": "waiting to retry"}


def why(code):
    if not code:
        return "failed"
    if code.startswith("http_"):
        return "server error " + code[5:]
    return WHY.get(code, code)


# ---------- provider state (ETag, backoff) ----------
def backoff_delay(fails, rng=random.random):
    base = min(BACKOFF_CAP, BACKOFF_BASE * 2 ** max(0, fails - 1))
    return base * (0.8 + 0.4 * rng())


def state():
    return _load(STATE, {})


def save_state(s):
    try:
        _atomic(STATE, s)
    except OSError:
        pass


def entry(s, name):
    return s.setdefault(name, {"etag": None, "modified": None, "ok_at": None, "attempt": None,
                               "fails": 0, "next_at": None, "error": None, "last_status": None})


def retry_after_s(v, t):
    """Seconds a server asked us to wait: delta-seconds or an HTTP date, capped at 24 h. None if absent/unusable."""
    if not v:
        return None
    try:
        s = float(v)
    except (TypeError, ValueError):
        d = http_date_iso(str(v))
        p = parse_time(d) if d else None
        if p is None:
            return None
        s = (p - t).total_seconds()
    return min(max(s, 0.0), 86400.0) or None


def may_try(e, t, force=False):
    """A manual refresh bypasses our own retry delays, never a cooldown the server explicitly asked for."""
    c = parse_time(e.get("cooldown_until"))
    if c is not None and t < c:
        return False
    if force:
        return True
    n = parse_time(e.get("next_at"))
    return n is None or t >= n


def record_ok(e, t, res):
    c = parse_time(e.get("cooldown_until"))
    keep = c is not None and c > now()      # a request that was already in flight must not erase a newer server cooldown
    e.update(ok_at=iso(t), attempt=iso(t), fails=0, next_at=e.get("next_at") if keep else None,
             cooldown_until=e.get("cooldown_until") if keep else None, error=e.get("error") if keep else None, last_status=res.status)
    if res.etag:
        e["etag"] = res.etag
    if res.modified:
        e["modified"] = res.modified


def record_fail(e, t, exc, rng=random.random):
    e["fails"] = int(e.get("fails") or 0) + 1
    e["attempt"] = iso(t)
    e["error"] = classify(exc)
    delay = backoff_delay(e["fails"], rng)
    cool = retry_after_s(getattr(exc, "retry_after", None), t)
    if cool:
        delay = max(delay, cool)
        later = parse_time(e.get("cooldown_until"))
        end = t + dt.timedelta(seconds=cool)
        e["cooldown_until"] = iso(later if later is not None and later > end else end)      # a longer cooldown already on record is never shortened
    e["next_at"] = iso(t + dt.timedelta(seconds=delay))
    e["last_status"] = getattr(exc, "code", None)


# ---------- bulk WFInfo table ----------
def parse_table(text):
    """name-key -> {n, p, v}. Duplicate names are ambiguous and stay unpriced. Tolerates missing fields."""
    feed = json.loads(text)
    if not isinstance(feed, list):
        raise ValueError("price feed not a list")
    rows = {}
    for row in feed:
        n = row.get("name") if isinstance(row, dict) else None
        if not isinstance(n, str):
            continue
        k = advisor.key(n)
        vol = 0
        for f in ("today_vol", "yesterday_vol"):
            v = row.get(f)
            if isinstance(v, str) and v.strip().isdigit():     # the live feed sends volumes as text ("43")
                v = int(v)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
                vol += int(v)
        if k in rows:
            rows[k] = {"n": n, "p": None, "v": None}
        else:
            rows[k] = {"n": n, "p": advisor.normnum(row.get("custom_avg")), "v": vol if ("today_vol" in row or "yesterday_vol" in row) else None}
    if len(rows) < 400 or sum(v["p"] is not None for v in rows.values()) < 400:
        raise ValueError("price feed incomplete")
    return rows


def http_date_iso(s):
    try:
        from email.utils import parsedate_to_datetime
        d = parsedate_to_datetime(s)
        return iso(d if d.tzinfo else d.replace(tzinfo=UTC))
    except (TypeError, ValueError):
        return None


def fetch_table(get=http_get, force=False, t=None, rng=random.random, stored=None):
    """Try primary then secondary. Returns dict(rows, provider, retrieved_at, modified, unchanged) or raises RuntimeError
    whose text lists every provider's failure. 304 => unchanged=True, rows=None (caller keeps its stored rows).
    stored = {"provider", "etag", "modified"} saved atomically WITH the rows the caller currently holds (None if none).
    Validators are sent only to that provider, so a 304 can never be paired with another provider's rows (or with rows
    that were not saved); any other provider is fetched unconditionally."""
    t = t or now()
    s = state()
    problems = []
    for name in ("wfinfo_primary", "wfinfo_secondary"):
        e = entry(s, name)
        if not may_try(e, t, force):
            problems.append("%s: %s" % (name, why(e.get("error") or "backoff")))
            continue
        try:
            cond = bool(stored) and stored.get("provider") == name and bool(stored.get("etag") or stored.get("modified"))
            res = get(URLS[name], stored.get("etag") if cond else None, stored.get("modified") if cond else None)
            if res.status == 304:
                if not cond:
                    raise ValueError("unexpected 304 without validators")
                update_state(name, lambda e, res=res: record_ok(e, t, res))
                mod = res.modified or stored.get("modified")
                return {"rows": None, "provider": name, "retrieved_at": iso(t), "modified": mod, "modified_iso": http_date_iso(mod), "etag": res.etag or stored.get("etag"), "unchanged": True}
            rows = parse_table(res.text)
            update_state(name, lambda e, res=res: record_ok(e, t, res))
            return {"rows": rows, "provider": name, "retrieved_at": iso(t), "modified": res.modified, "modified_iso": http_date_iso(res.modified), "etag": res.etag, "unchanged": False}
        except Exception as ex:
            update_state(name, lambda e, ex=ex: record_fail(e, t, ex, rng))
            problems.append("%s: %s" % (name, why(classify(ex))))
    with LOCK:
        code = entry(state(), "wfinfo_primary").get("error") or "bad_data"
    raise AllFailed("; ".join(problems), code)


class AllFailed(RuntimeError):
    def __init__(self, msg, code):
        super().__init__(msg)
        self.error_code = code


# ---------- per-item market quotes ----------
class Pacer:
    """Global spacing between warframe.market requests (3 req/s allowed)."""
    def __init__(self, gap=MARKET_PACE):
        self.gap, self.last, self.lock = gap, 0.0, threading.Lock()

    def wait(self):
        with self.lock:
            d = self.gap - (time.monotonic() - self.last)
            if d > 0:
                time.sleep(d)
            self.last = time.monotonic()


PACER = Pacer()


def _bucket_time(b):
    return parse_time(b.get("datetime"))


def _valid_buckets(rows, t, max_age_s):
    """Buckets that are well-formed, dated, not from the future and inside the window. A bucket with a missing,
    unparseable or out-of-window date is dropped, never assumed to be recent."""
    out = []
    for b in rows if isinstance(rows, list) else []:
        if not isinstance(b, dict):
            continue
        v, p = b.get("volume"), advisor.normnum(b.get("avg_price"))
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0 or v != int(v) or p is None:
            continue
        bt = _bucket_time(b)
        if bt is None:
            continue
        age = (t - bt).total_seconds()
        if age < 0 or age > max_age_s:    # a bucket from the future is rejected literally (no clock-skew allowance)
            continue
        out.append((b, bt, int(v), p))
    return out


def quote_from_stats(data, t, name=""):
    """Volume-weighted quote from warframe.market closed-trade statistics, widening the window until enough trades.
    Returns None when trading is too thin. Never invents a value. Only dated, in-window, past buckets count.
    Note: a volume-weighted average of past trades is an estimate of recent prices, not an executable sale price."""
    closed = data["payload"]["statistics_closed"]
    plans = (("48h", 48, closed.get("48hours"), 4, 3600), ("7d", 168, closed.get("90days"), 3, 86400), ("30d", 720, closed.get("90days"), 2, 86400))
    for label, hours, raw, need, res in plans:
        rows = _valid_buckets(raw, t, hours * 3600)
        vol = sum(v for _, _, v, _ in rows)
        if vol < need:
            continue
        p = advisor.normnum(sum(pr * v for _, _, v, pr in rows) / vol)
        if not p:
            continue
        lo = min(float(b.get("min_price") or pr) for b, _, _, pr in rows)
        hi = max(float(b.get("max_price") or pr) for b, _, _, pr in rows)
        newest = max(bt for _, bt, _, _ in rows)
        return {"plat": round(p, 1), "basis": label, "window_hours": hours, "volume": vol, "min": lo, "max": hi,
                "newest_trade_at": iso(newest), "newest_resolution_s": res,
                "quoted_at": iso(t), "source": "market",
                "confidence": confidence(label, vol, lo, hi, p, (t - newest).total_seconds())}
    return None


def confidence(basis, volume, lo, hi, plat, newest_age_s=None):
    """Documented rule. high: >=10 trades in 48 h and (max-min) <= 50% of price.
    medium: >=4 trades within 7 days and spread <= 100% of price. low: everything else (thin or widened window).
    Old evidence is capped: newest trade over 24 h ago -> at most medium; over 72 h ago -> low."""
    spread = (hi - lo) / plat if plat else 9
    if basis == "48h" and volume >= 10 and spread <= 0.5:
        level = "high"
    elif basis in ("48h", "7d") and volume >= 4 and spread <= 1.0:
        level = "medium"
    else:
        level = "low"
    if newest_age_s is not None:
        if newest_age_s > 72 * 3600:
            level = "low"
        elif newest_age_s > 24 * 3600 and level == "high":
            level = "medium"
    return level

def feed_quote(row, table_meta, t):
    vol = row.get("v")
    conf = "medium" if (vol or 0) >= 10 else "low"
    return {"plat": row["p"], "basis": "feed", "window_hours": None, "volume": vol, "min": None, "max": None,
            "newest_trade_at": None, "newest_resolution_s": None,
            "quoted_at": table_meta.get("modified_iso") or table_meta.get("retrieved_at"),
            "retrieved_at": table_meta.get("retrieved_at"), "source": table_meta.get("provider", "wfinfo"), "confidence": conf}


QUOTE_LEVELS = ("high", "medium", "low")
LOCK = threading.RLock()     # every read-modify-write of quotes.json / providers.json happens under this lock


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def valid_quote(q):
    """A stored quote is usable only if it is well-formed and consistent with itself: positive price, parseable retrieval
    time, a known confidence level and, for market quotes, a newest-trade time that is not in the future relative to the
    retrieval and lies inside the window the average claims to cover. Anything else is quarantined, never ranked."""
    if not isinstance(q, dict) or not _num(q.get("plat")) or q["plat"] <= 0:
        return False
    qa = parse_time(q.get("quoted_at"))
    if qa is None or not isinstance(q.get("source"), str) or q.get("confidence") not in QUOTE_LEVELS:
        return False
    if q.get("basis") == "feed":
        return True
    wh, vol, nt = q.get("window_hours"), q.get("volume"), parse_time(q.get("newest_trade_at"))
    if not _num(wh) or wh <= 0 or type(vol) is not int or vol <= 0 or nt is None:
        return False
    if nt > qa or (qa - nt).total_seconds() > wh * 3600:
        return False
    for f in ("min", "max"):
        if q.get(f) is not None and not _num(q[f]):
            return False
    return True


def live_confidence(q, t):
    """Confidence as of NOW: a stored 'high' decays as its newest trade ages (documented in confidence())."""
    if q.get("basis") == "feed":
        return q["confidence"]
    nt = parse_time(q.get("newest_trade_at"))
    lo = q["min"] if _num(q.get("min")) else q["plat"]
    hi = q["max"] if _num(q.get("max")) else q["plat"]
    now_level = confidence(q["basis"], q["volume"], lo, hi, q["plat"], None if nt is None else (t - nt).total_seconds())
    # the LOWER of stored and recomputed: QUOTE_LEVELS is ordered best first, so the larger index is the weaker level
    return max(now_level, q["confidence"], key=QUOTE_LEVELS.index)


def load_quotes():
    """Stored per-item quotes. Entries that fail valid_quote are dropped one by one (a bad entry never hides a good one)."""
    raw = _load(QUOTES, {})
    return {k: v for k, v in raw.items() if isinstance(k, str) and valid_quote(v)}


def save_quotes(q):
    try:
        _atomic(QUOTES, q)
    except OSError:
        pass


def merge_quote(key, quote):
    """Store one item's quote without disturbing anything else: re-read the latest file under the lock, keep the
    most recently quoted version of each key, write atomically. Two workers finishing in any order lose nothing."""
    with LOCK:
        cur = load_quotes()
        old = cur.get(key)
        if old is None or (parse_time(quote["quoted_at"]) or now()) >= (parse_time(old["quoted_at"]) or now()):
            cur[key] = quote
        try:
            _atomic(QUOTES, cur)
        except OSError:
            pass
        return cur


def update_state(name, fn):
    """Apply fn(entry) to ONE provider's state entry against the latest stored state, under the lock."""
    with LOCK:
        s = state()
        fn(entry(s, name))
        save_state(s)

def quote_age(q, t):
    a = age_s(q.get("quoted_at"), t)
    return None if a is None else a


def freshness(q, t):
    """'fresh' <=1 h, 'current' <=24 h, 'stale' <=72 h, 'expired' beyond, 'clock' if from the future."""
    a = quote_age(q, t)
    if a is None:
        return "expired"
    if a < -300:
        return "clock"
    return "fresh" if a <= 3600 else "current" if a <= 86400 else "stale" if a <= 3 * 86400 else "expired"


class BudgetSpent(Exception):
    """Our own time budget ran out: says nothing about the provider's health."""


class Blocked(Exception):
    """A provider cooldown or backoff appeared after the decision to send was made."""
    def __init__(self, note):
        super().__init__(note)
        self.note = note


def fetch_market_quote(slug, name, t, get=http_get, timeout=TIMEOUT, deadline=None, precheck=None):
    """One paced request. `deadline` is an absolute time.monotonic() value for the whole capture: pacing time is deducted,
    so the request gets only what is really left. `precheck()` runs after pacing, immediately before sending, and may
    raise Blocked (shared provider limits are enforced at the last moment, not when the item list was planned)."""
    PACER.wait()
    if deadline is not None:
        timeout = min(timeout, deadline - time.monotonic())
        if timeout <= 0.25:
            raise BudgetSpent("time budget spent while pacing")
    if precheck is not None:
        precheck()
    res = get(MARKET_STATS.format(slug), None, None, timeout, 4_000_000)
    return quote_from_stats(json.loads(res.text), t, name)


MARKET_FAIL_LIMIT = 3       # consecutive real failures before warframe.market is paused (backoff doubles from 5 min)


def usable_candidates(cached, row, table, t):
    """THE selector for stored prices (reward screen and relic views alike): the cached per-item quote and the bulk-table
    row, each kept only if it is well-formed and its own age is known and under 72 h. Unknown bulk age (no verified time)
    means unusable. A cached quote's confidence is recomputed for NOW."""
    cand = []
    if cached and valid_quote(cached) and freshness(cached, t) not in ("expired", "clock"):
        cand.append(dict(cached, confidence=live_confidence(cached, t)))
    if row and row.get("p"):
        fq = feed_quote(row, table or {}, t)
        if freshness(fq, t) not in ("expired", "clock"):
            cand.append(fq)
    return cand


def youngest(cand, t):
    return min(cand, key=lambda c: quote_age(c, t)) if cand else None


def market_blocked(e, t, force=False):
    c = parse_time(e.get("cooldown_until"))
    if c is not None and t < c:
        return True                      # the server asked us to wait: even a manual refresh respects it
    if force:
        return False
    return int(e.get("fails") or 0) >= MARKET_FAIL_LIMIT and not may_try(e, t)


def market_note(e, t):
    nxt = parse_time(e.get("cooldown_until")) or parse_time(e.get("next_at"))
    return "warframe.market paused (%s)%s" % (why(e.get("error")), "" if nxt is None else ", retry in %d min" % max(1, round((nxt - t).total_seconds() / 60)))


def market_status(t=None):
    """What the interface may say about live quotes right now, from the provider's own recorded outcomes (never from the
    mere presence of a catalog): {'available', 'note', 'last_ok', 'last_fail_code'}."""
    t = t or now()
    with LOCK:
        e = entry(state(), "market")
    blocked = market_blocked(e, t, False)
    return {"available": not blocked, "note": market_note(e, t) if blocked else "", "last_ok": e.get("ok_at"),
            "last_fail_code": e.get("error")}


def _counts_as_provider_failure(ex):
    # a missing item or a bad slug (4xx other than 408/429) says nothing about the provider's health
    return not (isinstance(ex, _HttpFail) and 400 <= ex.code < 500 and ex.code not in (408, 429)) and not isinstance(ex, (BudgetSpent, Blocked))


def price_items(items, t=None, table=None, get=http_get, force=False, budget=MARKET_BUDGET, store=None, deadline=None):
    """items: [(key, name, slug|None)]. Returns {key: quote|None} and {key: note}.
    Per-item policy: use the youngest usable quote among {fresh market, WFInfo table, cached market}.
    One item failing never touches another item's quote. Live requests share ONE wall-clock budget (and, when given, the
    caller's absolute `deadline`): pacing is deducted, each request's total time is capped to what is left, and none
    starts when under half a second remains.
    Concurrency: stored quotes and provider state are merged per key / per provider under LOCK at the moment each
    request finishes, so overlapping workers never overwrite each other and a server cooldown survives an in-flight success."""
    t = t or now()
    q = load_quotes() if store is None else store
    out, notes, started = {}, {}, time.monotonic()
    end = started + budget if deadline is None else min(deadline, started + budget)
    table = table or {}

    def gate():
        with LOCK:
            e = entry(state(), "market")
        return market_note(e, t) if market_blocked(e, t, force) else None

    def precheck():
        n = gate()
        if n:
            raise Blocked(n)

    seen = set()
    for key, name, slug in items:
        if key in seen:                 # a reward shown twice is ONE item: one lookup, one result, mapped back to every slot by key
            continue
        seen.add(key)
        cand = usable_candidates(q.get(key), (table.get("rows") or {}).get(key), table, t)
        best_age = min((quote_age(c, t) for c in cand), default=None)
        need_live = force or best_age is None or best_age > MARKET_FRESH
        if need_live and slug:
            remaining = end - time.monotonic()
            note = gate()
            if note:
                notes[key] = note
            elif remaining <= 0.5:
                notes[key] = "live quote skipped (time budget)"
            else:
                try:
                    live = fetch_market_quote(slug, name, t, get, min(TIMEOUT, remaining), end, precheck)
                    update_state("market", lambda e: record_ok(e, t, HttpResult(200)))
                    if live:
                        if store is None:
                            merge_quote(key, live)
                        q[key] = live               # the in-memory snapshot always holds what was just fetched
                        cand.append(live)
                    else:
                        notes[key] = "too few recent trades for a market quote"
                except Blocked as ex:
                    notes[key] = ex.note
                except BudgetSpent:
                    notes[key] = "live quote skipped (time budget)"
                except Exception as ex:
                    notes[key] = "live quote failed: " + why(classify(ex))
                    if _counts_as_provider_failure(ex):
                        update_state("market", lambda e, ex=ex: record_fail(e, t, ex))
        elif need_live and not slug:
            notes[key] = "not listed on warframe.market"
        out[key] = youngest(cand, t)
    return out, notes