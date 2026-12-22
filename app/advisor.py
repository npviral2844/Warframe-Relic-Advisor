"""Price-only ranking for contiguous one-to-four-slot layouts."""
import datetime, math
PATCH="https://www.warframe.com/en/patch-notes/pc/45-0-0"
PRICE_CURRENT=86400      # prices up to 24 h old are current
PRICE_STALE_MAX=3*86400  # up to 72 h they are shown, flagged stale; beyond that no recommendation
def key(n): return " ".join(n.split()).casefold()
def normnum(n):
    try:
        x=float(n)
        return x if math.isfinite(x) and x>0 else None
    except (ValueError,TypeError): return None
def freshness(at,now,current=PRICE_CURRENT,stale_max=PRICE_STALE_MAX):
    """'current' | 'stale' | 'expired' | 'unavailable' (never fetched) | 'clock' (timestamp in the future)."""
    if not at: return "unavailable"
    try: age=(now-datetime.datetime.fromisoformat(at)).total_seconds()
    except (ValueError,TypeError): return "unavailable"
    if age<-300: return "clock"
    return "current" if age<=current else "stale" if age<=stale_max else "expired"
def rank(cards,cache,now=None):
    now=now or datetime.datetime.now(datetime.timezone.utc)
    state=freshness((cache["price_at"] if "price_at" in cache else cache.get("fetched_at")),now)
    fresh=state in ("current","stale")
    result=[]
    for c in cards:
        r=cache["records"].get(key(c.get("item") or ""))
        special=c.get("item")=="Forma Blueprint" and c.get("quantity") in (1,2)
        p=r.get("estimated_plat") if r and not special and fresh and c.get("quantity")==1 else None
        result.append(dict(c,estimated_plat=p,availability=(r or {}).get("availability","unknown"),community_vaulted=(r or {}).get("community_vaulted"),special=special))
    reason=None
    if not 1<=len(result)<=4 or [c["slot"] for c in result]!=list(range(1,len(result)+1)): reason="unsupported_layout"
    elif not fresh: reason="snapshot_stale"
    elif any(not c.get("item") or (not c["special"] and c["estimated_plat"] is None) for c in result): reason="unrecognized_or_unpriced_reward"
    priced=[c for c in result if c["estimated_plat"] is not None]
    if not priced and reason is None: reason="no_tradeable_reward"
    top=[] if reason else [c["slot"] for c in priced if c["estimated_plat"]==max(t["estimated_plat"] for t in priced)]
    return {"cards":result,"highest_estimated_plat_slots":top,"abstention":reason,"price_state":state,"price_source":cache.get("price_source","wfinfo"),"note":"Price-only estimate; availability and Forma utility not used in ranking."}
