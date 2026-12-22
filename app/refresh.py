"""Relic Advisor data layer: public read-only snapshots, each source aged independently.

Sources (all public, no login, no game access, TLS verification always on):
  prices  WFInfo community feed (api.warframestat.us)  - primary price table
  drops   official Warframe drop tables                 - positive availability evidence
  world   official worldState (Prime Resurgence offers) - temporary availability
  market  warframe.market statistics, per item, on demand - price fallback only
A failing source never discards another source's data. Every result carries its own
timestamp so the interface can tell current, stale and unavailable data apart.
"""
import datetime as dt, html, json, math, os, pathlib, re, socket, sys, tempfile, time, zlib
from collections import defaultdict
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
ROOT=pathlib.Path(__file__).resolve().parent
ENGINE=ROOT
sys.dont_write_bytecode=True
sys.path.insert(0,str(ENGINE))
import advisor, providers, odds
UTC=dt.timezone.utc
URLS={
 "prices":"https://api.warframestat.us/wfinfo/prices",
 "drops":"https://www.warframe.com/droptables",
 "world":"https://api.warframe.com/cdn/worldState.php",
 "map":"https://raw.githubusercontent.com/WFCD/warframe-items/master/data/json/Relics.json",
 "market_items":"https://api.warframe.market/v2/items",
}
MARKET_STATS="https://api.warframe.market/v1/items/{}/statistics"
SCHEMA=3
CACHE=ROOT/"cache.json"
MARKET=ROOT/"market-prices.json"
MAP_PATH=ROOT/"relic-ids-cache.json"
LOG=ROOT/"refresh.log"
REFRESH_AGE=21600      # healthy source is re-fetched every 6 h
_FORCE=False          # set by a manual refresh: bypass provider retry delays once
PRICE_REFRESH=3600     # bulk price table re-validated hourly (conditional request)
RETRY_AGE=1800         # failed source is retried after 30 min, also across restarts
MAP_AGE=86400*7
AVAIL_CURRENT=86400*2  # official availability: current for 2 days, usable for 7
AVAIL_MAX=86400*7
MARKET_TTL=10800       # a per-item market quote is reused for 3 h
MARKET_PACE=0.4        # warframe.market allows 3 requests/second; stay below
TIMEOUT=10
LIMITS={"map":20_000_000,"market_items":8_000_000}
UA="RelicAdvisor/0.2 (read-only community utility)"
RELIC=r"(?:Lith|Meso|Neo|Axi|Requiem) [A-Z][0-9]+"
ROW=re.compile(r"<tr(?:\s[^>]*)?>(.*?)</tr>",re.I|re.S)
CELL=re.compile(r"<(td|th)(?:\s[^>]*)?>(.*?)</\1>",re.I|re.S)
SECTION=re.compile(r'<h3\s+id="([^"]+)"[^>]*>.*?</h3>',re.I|re.S)
MISSION_SECTIONS={"missionRewards","cetusRewards","solarisRewards","deimosRewards","zarimanRewards","entratiLabRewards","hexRewards","tauRewards"}
SOURCES=("drops","world","prices")
WHY={"tls_untrusted":"certificate not trusted","timeout":"timed out","network":"unreachable","bad_data":"unexpected data","never":"not fetched yet"}
def now(): return dt.datetime.now(UTC)
def iso(t): return t.isoformat()
def text(s): return " ".join(html.unescape(re.sub(r"<[^>]*>","",s)).split())
def key(s): return advisor.key(s)

# ---------- network ----------
def fetch(name,url=None):
    """Return decoded text. Default certificate verification is never altered."""
    req=Request(url or URLS[name],headers={"User-Agent":UA,"Accept":"*/*","Accept-Encoding":"gzip"})
    limit=LIMITS.get(name,10_000_000)
    with urlopen(req,timeout=TIMEOUT) as r:
        if r.status!=200: raise ValueError("HTTP "+str(r.status))
        b=r.read(limit+1)
        if len(b)>limit: raise ValueError("oversized "+name)
        if (r.headers.get("Content-Encoding") or "").lower()=="gzip":
            d=zlib.decompressobj(31); b=d.decompress(b,limit+1)
            if len(b)>limit: raise ValueError("oversized "+name)
    return b.decode("utf-8-sig")
def classify(e):
    import ssl
    if getattr(e,"error_code",None): return e.error_code
    if isinstance(e,HTTPError): return "http_%d"%e.code
    reason=getattr(e,"reason",e)
    if isinstance(reason,ssl.SSLCertVerificationError) or isinstance(e,ssl.SSLCertVerificationError): return "tls_untrusted"
    if isinstance(e,(socket.timeout,TimeoutError)) or isinstance(reason,(socket.timeout,TimeoutError)): return "timeout"
    if isinstance(e,(URLError,OSError,ConnectionError)): return "network"
    return "bad_data"
def why(code): return WHY.get(code) or ("server error "+code[5:] if (code or "").startswith("http_") else (code or "failed"))
def log(line):
    try:
        if LOG.exists() and LOG.stat().st_size>65536: LOG.write_bytes(LOG.read_bytes()[-24000:])
        with LOG.open("a",encoding="utf-8") as f: f.write(iso(now())+" "+line.replace("\n"," ")[:400]+"\n")
    except OSError: pass

# ---------- files ----------
def atomic(p,obj):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=p.parent,delete=False) as f:
            tmp=pathlib.Path(f.name); json.dump(obj,f,ensure_ascii=False,separators=(",",":")); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if tmp is not None and tmp.exists(): tmp.unlink()
def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))

# ---------- parsers (unchanged behaviour) ----------
def rows(section):
    for m in ROW.finditer(section):
        cells=[(kind.lower(),text(value)) for kind,value in CELL.findall(m.group(1))]
        if cells: yield cells
def parse_drops(doc):
    stamp=re.search(r"Last Update:</b>\s*([0-9]+ [A-Za-z]+, [0-9]{4})",doc)
    if not stamp: raise ValueError("official drop-table date absent")
    published=dt.datetime.strptime(stamp.group(1),"%d %B, %Y").date()
    if published>now().date()+dt.timedelta(days=1): raise ValueError("drop table date in future")
    sections=list(SECTION.finditer(doc))
    reward_map=defaultdict(set); mission_map=defaultdict(set)
    for i,m in enumerate(sections):
        name=m.group(1); part=doc[m.end():sections[i+1].start() if i+1<len(sections) else len(doc)]
        if name=="relicRewards":
            current=None
            for cells in rows(part):
                kind,value=cells[0]
                if kind=="th":
                    match=re.fullmatch("("+RELIC+r") Relic \(Intact\)",value)
                    current=match.group(1) if match else None
                elif current and value and len(cells)==2:
                    if re.search(r"\([0-9.]+%\)$",cells[1][1]) and " Prime " in value:
                        reward_map[current].add(value)
        elif name in MISSION_SECTIONS:
            source=None
            for cells in rows(part):
                kind,value=cells[0]
                if kind=="th":
                    if name=="missionRewards" and not re.fullmatch(r"Rotation [A-Z]",value):
                        source=value if "/" in value and not value.startswith("Event:") else None
                    elif name!="missionRewards" and value and not re.fullmatch(r"Rotation [A-Z]",value): source=value
                elif source and len(cells)==2:
                    match=re.fullmatch("("+RELIC+r") Relic",value)
                    if match and re.search(r"\([0-9.]+%\)$",cells[1][1]):
                        mission_map[match.group(1)].add(name+": "+source)
    if len(reward_map)<400 or len(mission_map)<20: raise ValueError("drop table incomplete or schema changed")
    if len(set(mission_map)-set(reward_map))>20: raise ValueError("too many unmapped active relics")
    return published.isoformat(),dict(reward_map),dict(mission_map)
def map_ids(items):
    result=defaultdict(set)
    for row in items:
        m=re.fullmatch("("+RELIC+") Intact",row.get("name",""))
        u=row.get("uniqueName","")
        if m and u.startswith("/Lotus/Types/Game/Projections/"):
            result[u].add(m.group(1))
    if len(result)<400: raise ValueError("relic ID map incomplete")
    return {k:next(iter(v)) for k,v in result.items() if len(v)==1}
def date_ms(x): return dt.datetime.fromtimestamp(int(x["$date"]["$numberLong"])/1000,UTC)
def parse_offers(world,ids,t):
    result=defaultdict(list); unresolved=[]
    for trader in world.get("PrimeVaultTraders",[]):
        start,end=date_ms(trader["Activation"]),date_ms(trader["Expiry"])
        if not start<=t<end: continue
        for row in trader.get("Manifest",[]):
            u=row.get("ItemType","")
            if row.get("RegularPrice",0)>0 and u.startswith("/Lotus/StoreItems/Types/Game/Projections/"):
                relic=ids.get(u.replace("/Lotus/StoreItems/","/Lotus/",1))
                if relic: result[relic].append({"expiry":end.isoformat(),"path":u})
                else: unresolved.append(u)
    return dict(result),unresolved
def _vol(row):
    if "today_vol" not in row and "yesterday_vol" not in row: return None
    vals=[int(v.strip()) if isinstance(v,str) and v.strip().isdigit() else v for v in (row.get("today_vol"),row.get("yesterday_vol"))]  # live feed sends text
    return sum(int(v) for v in vals if isinstance(v,(int,float)) and not isinstance(v,bool) and v>=0)
# Chance (%) of each reward slot by refinement, per the published relic mechanics. A parsed table is accepted only
# when its numbers match these tiers exactly; the page's own Common/Uncommon/Rare labels are NOT trusted (the
# official page labels every non-rare slot "Uncommon").
TIERS=odds.TIERS
TIER_COUNT=odds.TIER_COUNT
REFINEMENT_NAMES=odds.REFINEMENT_NAMES
ANY_RELIC_HEADING=re.compile(r"([A-Z][A-Za-z]+) ([A-Z][0-9]+) Relic \(([A-Za-z]+)\)")
def excluded_relics(doc):
    """Relic names that have a reward table on the official page but are outside the supported eras (RELIC), e.g. Vanguard
    and Requiem variants. They are listed, not valued: their odds and eligibility need their own rules, so they are not
    assumed to be ordinary Prime relics. Returned sorted so the exclusion is visible and testable."""
    out=set()
    for m in re.finditer(r"<h3\s+id=\"relicRewards\"[^>]*>.*?</h3>(.*?)(?=<h3\s|\Z)",doc,re.I|re.S):
        for cells in rows(m.group(1)):
            kind,value=cells[0]
            if kind!="th": continue
            mm=ANY_RELIC_HEADING.fullmatch(value)
            if mm and not re.fullmatch(RELIC,mm.group(1)+" "+mm.group(2)): out.add(mm.group(1)+" "+mm.group(2))
    return sorted(out)
def parse_relic_probs(doc):
    """relic -> {refinement: [[reward name, chance %], ...]} for every slot (Prime parts, Forma, anything else).
    A relic is kept only if all four refinements are present, list the same rewards in the same order, have six
    slots, use exactly the published chance tiers (3/2/1) and keep every slot in one tier across refinements.
    Invalid relics are dropped (and logged), never guessed."""
    raw=defaultdict(dict)
    for m in re.finditer(r"<h3\s+id=\"relicRewards\"[^>]*>.*?</h3>(.*?)(?=<h3\s|\Z)",doc,re.I|re.S):
        current=None
        for cells in rows(m.group(1)):
            kind,value=cells[0]
            if kind=="th":
                mm=re.fullmatch("("+RELIC+r") Relic \(([A-Za-z]+)\)",value)
                current=(mm.group(1),mm.group(2)) if mm and mm.group(2) in TIERS else None
                if current: raw[current[0]].setdefault(current[1],[])
            elif current and len(cells)==2 and value:
                pm=re.search(r"\(([0-9]+(?:\.[0-9]+)?)%\)$",cells[1][1])
                if pm: raw[current[0]][current[1]].append([value,float(pm.group(1))])
    out={}
    for relic,by in raw.items():
        try:
            odds.validate(by)       # the same validator intel.relic_value applies to stored data on every use
            out[relic]=by
        except ValueError as e:
            log("relic odds rejected %s: %s"%(relic,e))
    if len(out)<400: raise ValueError("relic odds table incomplete")
    return out
def parse_prices(feed):
    """name -> {n,p}; duplicate names are ambiguous and stay unpriced."""
    if not isinstance(feed,list): raise ValueError("price feed not a list")
    index={}
    for row in feed:
        n=row.get("name") if isinstance(row,dict) else None
        if not isinstance(n,str): continue
        k=key(n)
        index[k]={"n":n,"p":None,"v":None} if k in index else {"n":n,"p":advisor.normnum(row.get("custom_avg")),"v":_vol(row)}
    if len(index)<400: raise ValueError("price feed incomplete")
    if sum(v["p"] is not None for v in index.values())<400: raise ValueError("too few priced rewards")
    return index

# ---------- cache model ----------
def blank(): return {"schema":SCHEMA,"sources":{},"records":{}}
def src(c,name): return c["sources"].setdefault(name,{"at":None,"attempt":None,"status":"never","error":None,"detail":""})
def rebuild(c):
    """Derive records from the stored source pieces. Pure; any source may be older than another."""
    relics=c.get("relic_rewards") or {}; missions=c.get("relic_sources") or {}
    offers=c.get("offers") or {}; prices=c.get("price_rows") or {}
    names=set().union(*relics.values()) if relics else {v["n"] for v in prices.values() if " Prime " in v["n"] and not v["n"].endswith(" Set")}
    records={}; alias={}
    for name in sorted(names):
        k=key(name); row=prices.get(k)
        if row is None and not name.endswith(" Blueprint"): row=prices.get(key(name+" Blueprint"))
        alias[key(name)]=k
        if row: name=row["n"]; k=key(name); alias[key(name)]=k
        records[k]={"name":name,"estimated_plat":row["p"] if row else None,"price_source":"wfinfo" if row else None,"feed_volume":row.get("v") if row else None,"availability":"unknown","community_vaulted":None,"equipment":None,"relics":[],"drop_relics":[],"resurgence_relics":[],"availability_source":None}
    alias.update({k:k for k in records})
    for relic,rnames in relics.items():
        for name in rnames:
            k=alias.get(key(name)) or alias.get(key(name+" Blueprint"))
            if k not in records: continue
            r=records[k]; r["relics"].append(relic)
            if relic in missions:
                r["drop_relics"].append({"relic":relic,"sources":missions[relic]})
                r.update(availability="listed_drop",availability_source=URLS["drops"])
            if relic in offers:
                r["resurgence_relics"].extend({"relic":relic,**o} for o in offers[relic])
                if r["availability"]=="unknown": r.update(availability="resurgence",availability_source=URLS["world"])
    for n in ("Forma Blueprint","2 X Forma Blueprint"):
        records[key(n)]={"name":n,"estimated_plat":None,"availability":"not_applicable","community_vaulted":None}
    c["records"]=records
    c["price_source"]=URLS["prices"]
    c["price_at"]=src(c,"prices")["at"]
    ats=[s["at"] for s in c["sources"].values() if s.get("at")]
    c["fetched_at"]=max(ats) if ats else None
def migrate(c):
    """Accept the v0.1 single-timestamp cache: keep prices/offers, refetch drops for the relic map."""
    if c.get("schema")==SCHEMA: return c
    if not isinstance(c,dict) or not isinstance(c.get("records"),dict) or not c.get("fetched_at"): raise ValueError("cache invalid")
    new=blank(); at=c["fetched_at"]
    for n in ("prices","world"): new["sources"][n]={"at":at,"attempt":at,"status":"ok","error":None,"detail":"migrated"}
    new["sources"]["drops"]={"at":at,"attempt":at,"status":"ok","error":None,"detail":"migrated","published":c.get("official_drop_date")}
    new["records"]=c["records"]; new["price_source"]=c.get("price_source"); new["price_at"]=at; new["fetched_at"]=at
    new["price_rows"]={k:{"n":r["name"],"p":r["estimated_plat"]} for k,r in c["records"].items() if r.get("availability")!="not_applicable"}
    new["offers"]={}
    for r in c["records"].values():
        for o in r.get("resurgence_relics",[]): new["offers"].setdefault(o["relic"],[]).append({"expiry":o["expiry"],"path":o.get("path","")})
    new["legacy"]=True   # no stored drop pieces yet: the first successful drop-table fetch rebuilds the records
    return new
def validate(c,t=None):
    """Structure only. Age is judged separately per source (see health)."""
    if not isinstance(c,dict) or not isinstance(c.get("sources"),dict): raise ValueError("cache invalid")
    records=c.get("records")
    if not isinstance(records,dict) or len(records)<400: raise ValueError("cache records invalid")
    for k,r in records.items():
        if not isinstance(r,dict) or not isinstance(r.get("name"),str) or key(r["name"])!=k: raise ValueError("cache record invalid")
        if r.get("availability") not in ("unknown","listed_drop","resurgence","permanent_program","not_applicable"): raise ValueError("cache availability invalid")
        if "estimated_plat" not in r: raise ValueError("cache price missing")
        val=r["estimated_plat"]
        if val is not None and (type(val) not in (int,float) or not advisor.normnum(val)): raise ValueError("cache price invalid")
        offers=r.get("resurgence_relics",[])
        if not isinstance(offers,list) or (r["availability"]=="resurgence" and not offers): raise ValueError("cache offers invalid")
        for offer in offers:
            if not isinstance(offer,dict) or not isinstance(offer.get("expiry"),str): raise ValueError("cache offer invalid")
            if dt.datetime.fromisoformat(offer["expiry"]).tzinfo is None: raise ValueError("cache offer timezone missing")
    return c
def load(t=None):
    """Return a structurally valid cache or None. Never raises."""
    try: c=validate(migrate(read(CACHE)))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError): return None
    return quarantine_probs(c)
def quarantine_probs(c):
    """Stored odds are re-validated on load with the ingestion rules; only the relics that fail are dropped (they show no
    value), the rest of the cache is untouched."""
    p=c.get("relic_probs")
    if p is None: return c
    if not isinstance(p,dict): c.pop("relic_probs"); return c
    good={}
    for relic,by in p.items():
        try: odds.validate(by); good[relic]=by
        except (ValueError,TypeError,StopIteration): pass
    if len(good)!=len(p): log("stored relic odds rejected for %d relics"%(len(p)-len(good)))
    c["relic_probs"]=good
    return c

# ---------- refresh ----------
def due(c,name,t,force=False):
    s=src(c,name); tried=s.get("attempt")
    if force or not s.get("at"):
        return not (tried and not force and 0<=(t-dt.datetime.fromisoformat(tried)).total_seconds()<RETRY_AGE)
    gap=(t-dt.datetime.fromisoformat(s["at"])).total_seconds()
    recent_try=bool(tried) and 0<=(t-dt.datetime.fromisoformat(tried)).total_seconds()<RETRY_AGE
    if name=="drops" and "relic_probs" not in c and c.get("relic_rewards") and not recent_try: return True
    if 0<=gap<(PRICE_REFRESH if name=="prices" else REFRESH_AGE): return False
    if s["status"]=="failed" and tried and 0<=(t-dt.datetime.fromisoformat(tried)).total_seconds()<RETRY_AGE: return False
    return True
def relic_ids(t,get):
    try:
        mc=read(MAP_PATH); ids=mc["ids"]; age=(t-dt.datetime.fromisoformat(mc["fetched_at"])).total_seconds()
        if not isinstance(ids,dict) or len(ids)<400 or any(not isinstance(k,str) or not isinstance(v,str) for k,v in ids.items()): raise ValueError("map incomplete")
        if 0<=age<MAP_AGE: return ids
    except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError): ids=None
    try:
        new=map_ids(json.loads(get("map"))); atomic(MAP_PATH,{"fetched_at":iso(t),"ids":new}); return new
    except Exception as e:
        log("map failed "+classify(e)+" "+str(e))
        if ids: return ids      # an expired map still resolves nearly every relic
        raise
def update_source(c,name,t,get):
    s=src(c,name); s["attempt"]=iso(t)
    try:
        if name=="prices":
            tg=providers.http_get if get is fetch else (lambda url,etag=None,mod=None,*a: providers.HttpResult(200,get("prices")))
            stored=c.get("price_meta") if (c.get("price_rows") and isinstance(c.get("price_meta"),dict)) else None
            tbl=providers.fetch_table(tg,force=_FORCE,t=t,stored=stored)
            if tbl["unchanged"]:
                if not c.get("price_rows"): raise ValueError("price table unchanged but none stored")
            else:
                c["price_rows"]=tbl["rows"]
            c["price_meta"]={k:tbl.get(k) for k in ("provider","retrieved_at","modified","modified_iso","etag")}
        elif name=="drops":
            doc_=get("drops"); published,relics,missions=parse_drops(doc_)
            c["relic_rewards"]={r:sorted(v) for r,v in relics.items()}; c["relic_sources"]={r:sorted(v) for r,v in missions.items()}
            c.pop("relic_rarity",None)   # untrusted v2.0.0 labels: never read again
            try: c["relic_probs"]=parse_relic_probs(doc_)
            except ValueError as e_:
                c.pop("relic_probs",None); log("relic odds "+str(e_))
            c["relic_excluded"]=excluded_relics(doc_)
            if c["relic_excluded"]: log("relics outside the supported eras, not valued: "+", ".join(c["relic_excluded"]))
            s["published"]=published; c.pop("legacy",None)
        elif name=="world":
            offers,unresolved=parse_offers(json.loads(get("world")),relic_ids(t,get),t)
            c["offers"]=offers; c["unresolved_offer_ids"]=unresolved
        s.update(at=iso(t),status="ok",error=None,detail="")
        return True
    except Exception as e:
        s.update(status="failed",error=classify(e),detail=str(e)[:200])
        log(name+" failed "+s["error"]+" "+str(e))
        return False
def refresh(t=None,force=False,get=fetch):
    """Refresh every due source independently. Returns (cache or None, status text)."""
    t=t or now()
    c=load(t) or blank()
    todo=[n for n in SOURCES if due(c,n,t,force)]
    if not todo: return (c,"cached") if c["records"] else (None,"no data")
    ok=[]; bad=[]
    for n in todo:
        (ok if update_source(c,n,t,get) else bad).append(n)
    if ok:
        if not c.get("legacy"): rebuild(c)
        elif "prices" in ok:
            # v0.1 records stay usable until the drop table is fetched; only reprice them.
            for k,r in c["records"].items():
                row=c["price_rows"].get(k)
                if row and r.get("availability")!="not_applicable": r["estimated_plat"]=row["p"]; r["price_source"]="wfinfo"
            c["price_at"]=src(c,"prices")["at"]
            c["fetched_at"]=max(s["at"] for s in c["sources"].values() if s.get("at"))
    try:
        validate(c,t); atomic(CACHE,c)
    except Exception as e:
        log("cache write refused "+str(e))
        return (load(t),"refresh failed: "+str(e))
    status="refreshed" if not bad else ("partial: "+", ".join(n+" "+why(src(c,n)["error"]) for n in bad) if ok else "refresh failed: "+", ".join(n+" "+why(src(c,n)["error"]) for n in bad))
    return c,status
def effective(c,t=None):
    """Availability as of t: expired Resurgence offers and over-age drop tables become unknown."""
    t=t or now()
    c=dict(c,records={k:dict(r) for k,r in c["records"].items()})
    stale_drops=advisor.freshness(c.get("sources",{}).get("drops",{}).get("at"),t,AVAIL_CURRENT,AVAIL_MAX) not in ("current","stale")
    for r in c["records"].values():
        if r["availability"]=="resurgence" and not any(t<dt.datetime.fromisoformat(o["expiry"]) for o in r.get("resurgence_relics",[])):
            r["availability"]="unknown"
        if r["availability"]=="listed_drop" and stale_drops: r["availability"]="unknown"
    # Relic-level availability from the relic's OWN evidence only: a mission entry for that relic (drop table fresh)
    # or an unexpired Prime Resurgence offer for it. A part dropping from another relic proves nothing about this one.
    avail={}
    if not stale_drops:
        for relic in (c.get("relic_sources") or {}): avail[relic]="listed_drop"
    for relic,offers in (c.get("offers") or {}).items():
        if any(t<dt.datetime.fromisoformat(o["expiry"]) for o in offers): avail[relic]="resurgence"
    c["relic_avail"]=avail
    return c
def health(c,t=None):
    """Per-source state: current / stale / expired / unavailable / clock, with age and last error."""
    t=t or now(); out={}
    for n,(cur,mx) in {"prices":(advisor.PRICE_CURRENT,advisor.PRICE_STALE_MAX),"drops":(AVAIL_CURRENT,AVAIL_MAX),"world":(AVAIL_CURRENT,AVAIL_MAX)}.items():
        s=(c or {}).get("sources",{}).get(n) or {}
        at=s.get("at"); state=advisor.freshness(at,t,cur,mx)
        out[n]={"state":state,"hours":None if not at else round((t-dt.datetime.fromisoformat(at)).total_seconds()/3600,1),"status":s.get("status","never"),"error":s.get("error")}
    return out
def describe(h):
    """One short line for the window banner."""
    p=h["prices"]; a=[h["drops"],h["world"]]
    if p["state"]=="current": line="Prices current"
    elif p["state"] in ("stale","expired"): line="Prices %s (%dh old)"%(p["state"],round(p["hours"]))
    else: line="Prices unavailable"
    if p["status"]=="failed": line+=" \u00b7 feed "+why(p["error"])
    bad=[x for x in a if x["state"] not in ("current","stale")]
    if bad: line+=" \u00b7 availability "+("unavailable" if all(x["state"]=="unavailable" for x in bad) else "limited")
    return line

# ---------- price fallback: warframe.market, per item, on demand ----------
_last_market=0.0
def market_get(name,url=None):
    global _last_market
    wait=MARKET_PACE-(time.monotonic()-_last_market)
    if wait>0: time.sleep(wait)
    try: return fetch(name,url)
    finally: _last_market=time.monotonic()
def price_from_stats(data):
    """Volume-weighted mean of closed trades: last 48 h if >=4 trades, then last 7 days if >=3, then last 30 days if >=2. Else None."""
    closed=data["payload"]["statistics_closed"]
    for basis,rows_,need in (("48h",closed.get("48hours") or [],4),("7d",(closed.get("90days") or [])[-7:],3),("30d",(closed.get("90days") or [])[-30:],2)):
        vol=sum(int(r["volume"]) for r in rows_)
        if vol>=need:
            p=advisor.normnum(sum(float(r["avg_price"])*int(r["volume"]) for r in rows_)/vol)
            if p: return round(p,1),basis,vol
    return None
def market_slugs(m,t,get):
    names={}
    for it in json.loads(get("market_items"))["data"]:
        n=((it.get("i18n") or {}).get("en") or {}).get("name"); s=it.get("slug")
        if isinstance(n,str) and isinstance(s,str) and " Prime " in n: names[key(n)]=s
    if len(names)<400: raise ValueError("market item list incomplete")
    m["slugs"]=names; m["slugs_at"]=iso(t)
def market_prices(keys,records,t,get=None):
    """key -> (plat, basis, fetched_at) or None. Reuses quotes up to 3 h old; cached quotes under 24 h survive an outage."""
    get=get or market_get
    try: m=read(MARKET)
    except (OSError,ValueError): m={}
    m.setdefault("items",{}); m.setdefault("slugs",{}); dirty=False; out={}; start=time.monotonic()
    for k in keys:
        q=m["items"].get(k); age=lambda q:(t-dt.datetime.fromisoformat(q["at"])).total_seconds()
        if q and 0<=age(q)<MARKET_TTL: out[k]=(q["p"],q["basis"],q["at"]); continue
        got=None
        try:
            if time.monotonic()-start>8: raise TimeoutError("market budget spent")
            name=records[k]["name"]
            if key(name) not in m["slugs"] and key(name+" Blueprint") not in m["slugs"] and not (m.get("slugs_at") and 0<=(t-dt.datetime.fromisoformat(m["slugs_at"])).total_seconds()<3600):
                market_slugs(m,t,get); dirty=True
            slug=m["slugs"].get(key(name)) or m["slugs"].get(key(name+" Blueprint"))
            if slug:
                r=price_from_stats(json.loads(get("market_stats",MARKET_STATS.format(slug))))
                if r: got=m["items"][k]={"p":r[0],"basis":r[1],"vol":r[2],"at":iso(t)}; dirty=True
            else: log("market slug missing for "+name)
        except Exception as e:
            log("market "+records[k]["name"]+" failed "+classify(e)+" "+str(e))
            if q and 0<=age(q)<advisor.PRICE_CURRENT: got=q
        out[k]=(got["p"],got["basis"],got["at"]) if got else None
    if dirty:
        try: atomic(MARKET,m)
        except OSError: pass
    return out
def price_meta(cache):
    """Bulk-table timing from verified source times only: the stored fetch metadata, else the prices source time.
    Never price_at/fetched_at, which older code overwrote with per-item quote times. None => age unknown => unusable."""
    m=cache.get("price_meta")
    if isinstance(m,dict) and (m.get("modified_iso") or m.get("retrieved_at")): return m
    at=((cache.get("sources") or {}).get("prices") or {}).get("at")
    return {"provider":"wfinfo","retrieved_at":at,"modified_iso":None} if at else None
def with_prices(cache,keys,t=None,get=None,catalog_=None,force=False,budget=providers.MARKET_BUDGET,deadline=None):
    """Per-item pricing. Returns (copy of cache, quotes, notes). Every reward gets its own best usable quote
    (fresh warframe.market, WFInfo table, or a younger cached quote); one reward without a quote never
    discards another reward fresh quote. Items without any usable quote stay unpriced (estimated_plat None)."""
    t=t or now(); c=dict(cache); recs=c["records"]=dict(cache["records"])
    meta=price_meta(cache)
    table={"rows":cache.get("price_rows"),**meta} if meta else {}
    items=[]
    for k in keys:
        if k not in recs or recs[k].get("availability")=="not_applicable": continue
        it=(catalog_ or {}).get("items",{}).get(k) or (catalog_ or {}).get("items",{}).get(key(recs[k]["name"]+" Blueprint")) if catalog_ else None
        items.append((k,recs[k]["name"],it["slug"] if it else None))
    quotes,notes=providers.price_items(items,t,table,get or providers.http_get,force=force,budget=budget,deadline=deadline)
    for k,_,_ in items:
        q=quotes.get(k); recs[k]=dict(recs[k],estimated_plat=q["plat"] if q else None,price_source=q["source"] if q else None,quote=q)
    # price_at / price_meta describe the bulk table only and are never touched here.
    return c,quotes,notes

def diagnose():
    """Console report: cache health plus a live check of every endpoint. Read-only."""
    t=now(); c=load(t); print("cache:",CACHE,"present" if c else "missing/invalid")
    if c:
        for n,v in health(c,t).items(): print(" ",n,v)
    for n in ("prices","drops","world","map"):
        t0=time.perf_counter()
        try: n_bytes=len(fetch(n)); print(" ",n,"OK",n_bytes,"bytes",round(time.perf_counter()-t0,2),"s")
        except Exception as e: print(" ",n,"FAIL",classify(e),str(e)[:160])
if __name__=="__main__":
    CACHE=pathlib.Path(os.environ["LOCALAPPDATA"])/"Relic Advisor"/"cache.json"
    if sys.argv[1:]==["diagnose"]: diagnose()
    else: print("usage: refresh.py diagnose")


