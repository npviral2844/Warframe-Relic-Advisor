"""Relic Advisor data-v2: public snapshots, offline recognition, positive availability evidence.
Refresh on launch or recognition when due. No login or game access.
"""
import datetime as dt, html, json, math, os, pathlib, re, subprocess, sys, tempfile, time
from collections import defaultdict
from urllib.request import Request, urlopen
ROOT=pathlib.Path(__file__).resolve().parent
ENGINE=ROOT
sys.dont_write_bytecode=True
sys.path.insert(0,str(ENGINE))
import advisor
UTC=dt.timezone.utc
URLS={
 "prices":"https://api.warframestat.us/wfinfo/prices",
 "drops":"https://www.warframe.com/droptables",
 "world":"https://api.warframe.com/cdn/worldState.php",
 "map":"https://raw.githubusercontent.com/WFCD/warframe-items/master/data/json/Relics.json",
}
CACHE=ROOT/"cache.json"
MAX_AGE=86400
REFRESH_AGE=21600
MAP_AGE=86400*7
UA="RelicAdvisor/0.1 (read-only community utility)"
RELIC=r"(?:Lith|Meso|Neo|Axi|Requiem) [A-Z][0-9]+"
ROW=re.compile(r"<tr(?:\s[^>]*)?>(.*?)</tr>",re.I|re.S)
CELL=re.compile(r"<(td|th)(?:\s[^>]*)?>(.*?)</\1>",re.I|re.S)
SECTION=re.compile(r'<h3\s+id="([^"]+)"[^>]*>.*?</h3>',re.I|re.S)
MISSION_SECTIONS={"missionRewards","cetusRewards","solarisRewards","deimosRewards","zarimanRewards","entratiLabRewards","hexRewards","tauRewards"}
def now(): return dt.datetime.now(UTC)
def age(c,t): return (t-dt.datetime.fromisoformat(c["fetched_at"])).total_seconds()
def text(s): return " ".join(html.unescape(re.sub(r"<[^>]*>","",s)).split())
def key(s): return advisor.key(s)
def fetch(name):
    with urlopen(Request(URLS[name],headers={"User-Agent":UA,"Accept":"*/*"}),timeout=15) as r:
        limit=20_000_000 if name=="map" else 10_000_000
        b=r.read(limit+1)
        if len(b)>limit: raise ValueError("oversized "+name)
        if r.status!=200: raise ValueError("HTTP "+str(r.status))
        return b.decode("utf-8-sig")
def atomic(p,obj):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=p.parent,delete=False) as f:
            tmp=pathlib.Path(f.name); json.dump(obj,f,ensure_ascii=False,separators=(",",":")); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if tmp is not None and tmp.exists(): tmp.unlink()
def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def rows(section):
    for m in ROW.finditer(section):
        cells=[(kind.lower(),text(value)) for kind,value in CELL.findall(m.group(1))]
        if cells: yield cells
def parse_drops(doc):
    stamp=re.search(r"Last Update:</b>\s*([0-9]+ [A-Za-z]+, [0-9]{4})",doc)
    if not stamp: raise ValueError("official drop-table date absent")
    published=dt.datetime.strptime(stamp.group(1),"%d %B, %Y").date()
    if published>now().date(): raise ValueError("drop table date in future")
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
def build(prices,drop,world,ids,t):
    published,relics,missions=parse_drops(drop)
    offers,unresolved=parse_offers(world,ids,t)
    price_index=defaultdict(list)
    for row in prices:
        n=row.get("name")
        if isinstance(n,str): price_index[key(n)].append(row)
    if len(price_index)<400: raise ValueError("price feed incomplete")
    records={}
    # Build only from names actually listed in the official relic tables.
    for name in sorted(set().union(*relics.values())):
        k=key(name); found=price_index.get(k,[])
        if not found and not name.endswith(" Blueprint"): found=price_index.get(key(name+" Blueprint"),[])
        if len(found)==1: name=found[0]["name"]; k=key(name)
        p=advisor.normnum(found[0].get("custom_avg")) if len(found)==1 else None
        records[k]={"name":name,"estimated_plat":p,"availability":"unknown","community_vaulted":None,"equipment":None,"drop_relics":[],"resurgence_relics":[],"availability_source":None}
    for relic,names in relics.items():
        for name in names:
            k=key(name); k=k if k in records else key(name+" Blueprint")
            if k not in records: continue
            r=records[k]
            if relic in missions:
                r["drop_relics"].append({"relic":relic,"sources":sorted(missions[relic])})
                r.update(availability="listed_drop",availability_source=URLS["drops"])
            if relic in offers:
                r["resurgence_relics"].extend({"relic":relic,**o} for o in offers[relic])
                if r["availability"]=="unknown": r.update(availability="resurgence",availability_source=URLS["world"])
    for n in ("Forma Blueprint","2 X Forma Blueprint"):
        records[key(n)]={"name":n,"estimated_plat":None,"availability":"not_applicable","community_vaulted":None}
    if sum(r["estimated_plat"] is not None for r in records.values())<400: raise ValueError("too few priced rewards")
    return {"fetched_at":t.isoformat(),"price_source":URLS["prices"],"official_drop_date":published,"sources":URLS,"records":records,"relic_count":len(relics),"mission_relics":len(missions),"resurgence_relics":sorted(offers),"unresolved_offer_ids":unresolved,"note":"Positive evidence only; not listed does not prove vaulted. Price fetch time is not trade timestamp. Official drop tables may omit systems and event conditions."}
def validate(c,t):
    # Reject malformed caches before use; refresh can repair them atomically.
    if not isinstance(c,dict): raise ValueError("cache invalid")
    if not 0<=age(c,t)<=MAX_AGE: raise ValueError("cache stale")
    records=c.get("records")
    if not isinstance(records,dict) or len(records)<400:
        raise ValueError("cache records invalid")
    for k,r in records.items():
        if not isinstance(r,dict) or not isinstance(r.get("name"),str) or key(r["name"])!=k:
            raise ValueError("cache record invalid")
        if r.get("availability") not in ("unknown","listed_drop","resurgence","permanent_program","not_applicable"):
            raise ValueError("cache availability invalid")
        if "estimated_plat" not in r:
            raise ValueError("cache price missing")
        val=r["estimated_plat"]
        if val is not None and (type(val) not in (int,float) or not advisor.normnum(val)):
            raise ValueError("cache price invalid")
        offers=r.get("resurgence_relics",[])
        if not isinstance(offers,list) or (r["availability"]=="resurgence" and not offers):
            raise ValueError("cache offers invalid")
        for offer in offers:
            if not isinstance(offer,dict) or not isinstance(offer.get("expiry"),str):
                raise ValueError("cache offer invalid")
            expiry=dt.datetime.fromisoformat(offer["expiry"])
            if expiry.tzinfo is None: raise ValueError("cache offer timezone missing")
    return c
_last_attempt=None
def refresh(t=None,force=False,get=fetch):
    global _last_attempt
    t=t or now()
    try: old=validate(read(CACHE),t)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError): old=None
    if old and not force and age(old,t)<REFRESH_AGE: return old,"cached"
    if _last_attempt and not force and 0<=(t-_last_attempt).total_seconds()<300:
        return (old,"refresh deferred") if old else (None,"no fresh cache")
    _last_attempt=t
    try:
        map_path=ROOT/"relic-ids-cache.json"
        try:
            mc=read(map_path)
            if not 0<=(t-dt.datetime.fromisoformat(mc["fetched_at"])).total_seconds()<MAP_AGE: raise ValueError("map expired")
            ids=mc["ids"]
            if not isinstance(ids,dict) or len(ids)<400 or any(not isinstance(k,str) or not isinstance(v,str) for k,v in ids.items()): raise ValueError("map incomplete")
        except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
            ids=map_ids(json.loads(get("map")))
            atomic(map_path,{"fetched_at":t.isoformat(),"ids":ids})
            time.sleep(.5)
        prices=json.loads(get("prices")); time.sleep(.5)
        drop=get("drops"); time.sleep(.5)
        world=json.loads(get("world"))
        new=build(prices,drop,world,ids,t)
        validate(new,t)
        atomic(CACHE,new)
        return new,"refreshed"
    except Exception as e:
        return (old,"refresh failed: "+str(e)) if old else (None,"refresh failed: "+str(e))
def effective(c,t=None):
    t=t or now()
    c=dict(c,records={k:dict(r) for k,r in c["records"].items()})
    for r in c["records"].values():
        if r["availability"]=="resurgence" and not any(t<dt.datetime.fromisoformat(o["expiry"]) for o in r.get("resurgence_relics",[])):
            r["availability"]="unknown"
    return c

