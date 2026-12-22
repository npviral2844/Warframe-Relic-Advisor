"""Offline regression tests (no network, no game). Run:  runtime\\python.exe -I tests\\test_regression.py"""
import datetime as dt, json, pathlib, shutil, ssl, sys, tempfile, unittest
from urllib.error import HTTPError, URLError
APP=pathlib.Path(__file__).resolve().parent.parent/"app"
sys.path.insert(0,str(APP)); sys.dont_write_bytecode=True
import advisor, refresh, settings
from detector import Gate
UTC=dt.timezone.utc
T0=dt.datetime(2026,12,20,12,0,tzinfo=UTC)
H=dt.timedelta(hours=1)

def drop_html(date="16 December, 2026"):
    out=['<b>Last Update:</b> %s'%date,'<h3 id="missionRewards">M</h3><table>']
    out.append('<tr><th>Perita/Silica (Mobile Defense)</th></tr><tr><th>Rotation A</th></tr>')
    for n in range(30): out.append('<tr><td>Lith X%d Relic</td><td>Common (10.00%%)</td></tr>'%n)
    out.append('</table><h3 id="relicRewards">R</h3><table>')
    # Real page format: all four refinements, explicit chances, and the page's misleading labels (non-rare = "Uncommon")
    CH={"Intact":(25.33,11.0,2.0),"Exceptional":(23.33,13.0,4.0),"Flawless":(20.0,17.0,6.0),"Radiant":(16.67,20.0,10.0)}
    for n in range(450):
        for ref,ch in CH.items():
            out.append('<tr><th>Lith X%d Relic (%s)</th></tr>'%(n,ref))
            for j,tier in enumerate((0,0,0,1,1,2)): out.append('<tr><td>Frame%d Prime Part%d</td><td>%s (%.2f%%)</td></tr>'%(n,j,"Rare" if tier==2 else "Uncommon",ch[tier]))
    out.append('</table><h3 id="modByAvatar">x</h3>')
    return "".join(out)
def price_feed(scale=1.0):
    return [{"name":"Frame%d Prime Part%d"%(n,j),"custom_avg":round((n%20+j+1)*scale,1),"today_vol":5} for n in range(450) for j in range(6)]
def world(t=T0):
    ms=lambda x:{"$date":{"$numberLong":str(int(x.timestamp()*1000))}}
    return {"PrimeVaultTraders":[{"Activation":ms(t-H),"Expiry":ms(t+H*5),"Manifest":[{"ItemType":"/Lotus/StoreItems/Types/Game/Projections/R1","RegularPrice":3}]}]}
IDS={"/Lotus/Types/Game/Projections/R1":"Lith X5"}
def tls_error(): return URLError(ssl.SSLCertVerificationError(1,"certificate verify failed: self-signed certificate"))
def getter(prices=True,drops=True,world_=True,calls=None,wt=T0):
    def get(name,url=None):
        if calls is not None: calls.append(name)
        if name=="prices":
            if prices is True: return json.dumps(price_feed())
            raise prices
        if name=="drops":
            if drops is True: return drop_html()
            raise drops
        if name=="world":
            if world_ is True: return json.dumps(world(wt))
            raise world_
        if name=="map": return json.dumps([{"name":"Lith X100 Intact","uniqueName":"/Lotus/Types/Game/Projections/R1"}]+[{"name":"Lith Y%d Intact"%i,"uniqueName":"/Lotus/Types/Game/Projections/Y%d"%i} for i in range(450)])
        raise AssertionError(name)
    return get

class Base(unittest.TestCase):
    def setUp(self):
        self.d=pathlib.Path(tempfile.mkdtemp())
        refresh.ROOT=self.d; refresh.CACHE=self.d/"cache.json"; refresh.MARKET=self.d/"market.json"
        refresh.MAP_PATH=self.d/"ids.json"; refresh.LOG=self.d/"refresh.log"
        import providers; providers.STATE=self.d/"providers.json"; providers.QUOTES=self.d/"quotes.json"
    def tearDown(self): shutil.rmtree(self.d,ignore_errors=True)

class Security(unittest.TestCase):
    def test_tls_verification_never_weakened(self):
        for f in APP.glob("*.py"):
            src=f.read_text(encoding="utf-8-sig")
            for bad in ("CERT_NONE","_create_unverified_context","check_hostname=False","verify=False","load_verify_locations","import certifi"):
                self.assertNotIn(bad,src.replace("TLS verification","") if f.name!="refresh.py" else src,f.name+" "+bad)
    def test_classify(self):
        self.assertEqual(refresh.classify(tls_error()),"tls_untrusted")
        self.assertEqual(refresh.classify(HTTPError("u",503,"x",{},None)),"http_503")
        self.assertEqual(refresh.classify(TimeoutError()),"timeout")
        self.assertEqual(refresh.classify(URLError("down")),"network")
        self.assertEqual(refresh.classify(ValueError("x")),"bad_data")

class Paths(unittest.TestCase):
    def test_all_user_data_redirected_to_local_app_data(self):
        src=(APP/'relic.py').read_text(encoding='utf-8-sig')
        for name in ('CACHE','MARKET','MAP_PATH','LOG'): self.assertIn('refresh.%s=HOME/'%name,src.replace(' ',''))
        for name in ('providers.STATE','providers.QUOTES','catalog.PATH','USERDATA'): self.assertIn(name+'=HOME/' if name!='USERDATA' else name+'=HOME/',src.replace(' ',''))

class Freshness(unittest.TestCase):
    def test_states(self):
        f=lambda h:advisor.freshness((T0-dt.timedelta(hours=h)).isoformat(),T0)
        self.assertEqual(f(1),"current"); self.assertEqual(f(24),"current"); self.assertEqual(f(25),"stale")
        self.assertEqual(f(72),"stale"); self.assertEqual(f(73),"expired"); self.assertEqual(f(-2),"clock")
        self.assertEqual(advisor.freshness(None,T0),"unavailable"); self.assertEqual(advisor.freshness("junk",T0),"unavailable")

class Refresh(Base):
    def test_full_refresh_builds_records(self):
        c,s=refresh.refresh(T0,get=getter())
        self.assertEqual(s,"refreshed"); self.assertGreaterEqual(len(c["records"]),400)
        r=c["records"][advisor.key("Frame100 Prime Part2")]
        self.assertEqual(r["availability"],"resurgence"); self.assertEqual(r["estimated_plat"],3.0)
        self.assertEqual(c["records"][advisor.key("Frame0 Prime Part0")]["availability"],"listed_drop")
        self.assertEqual(refresh.describe(refresh.health(c,T0)),"Prices current")
    def test_price_outage_keeps_availability_and_reports_tls(self):
        c,s=refresh.refresh(T0,get=getter(prices=tls_error()))
        self.assertTrue(s.startswith("partial")); self.assertIn("certificate not trusted",s)
        self.assertEqual(c["sources"]["drops"]["status"],"ok"); self.assertEqual(c["sources"]["prices"]["error"],"tls_untrusted")
        self.assertEqual(refresh.health(c,T0)["prices"]["state"],"unavailable")
        self.assertEqual(c["records"][advisor.key("Frame0 Prime Part0")]["availability"],"listed_drop")
        self.assertIsNone(c["records"][advisor.key("Frame0 Prime Part0")]["estimated_plat"])
    def test_independent_sources_keep_old_data(self):
        refresh.refresh(T0,get=getter())
        c,s=refresh.refresh(T0+H*7,get=getter(prices=tls_error(),drops=URLError("down")))
        self.assertTrue(s.startswith("partial"))
        self.assertEqual(c["records"][advisor.key("Frame1 Prime Part1")]["estimated_plat"],3.0)   # old price kept
        self.assertEqual(c["records"][advisor.key("Frame0 Prime Part0")]["availability"],"listed_drop")
        h=refresh.health(c,T0+H*7); self.assertEqual(h["prices"]["state"],"current"); self.assertEqual(h["prices"]["status"],"failed")
        self.assertEqual(refresh.health(c,T0+H*40)["prices"]["state"],"stale")
        self.assertEqual(refresh.health(c,T0+H*80)["prices"]["state"],"expired")
    def test_failed_source_backs_off_across_restarts(self):
        calls=[]; refresh.refresh(T0,get=getter(prices=tls_error(),calls=calls)); self.assertIn("prices",calls)
        calls.clear(); refresh.refresh(T0+dt.timedelta(minutes=10),get=getter(prices=tls_error(),calls=calls)); self.assertEqual(calls,[])
        refresh.refresh(T0+dt.timedelta(minutes=31),get=getter(prices=tls_error(),calls=calls)); self.assertIn("prices",calls)
    def test_no_refetch_while_current(self):
        refresh.refresh(T0,get=getter()); calls=[]
        c,s=refresh.refresh(T0+dt.timedelta(minutes=30),get=getter(calls=calls)); self.assertEqual((s,calls),("cached",[]))
    def test_recovery_after_outage(self):
        refresh.refresh(T0,get=getter(prices=tls_error()))
        c,s=refresh.refresh(T0+dt.timedelta(minutes=31),get=getter())
        self.assertEqual(s,"refreshed"); self.assertEqual(c["records"][advisor.key("Frame1 Prime Part1")]["estimated_plat"],3.0)
        self.assertEqual(refresh.health(c,T0+dt.timedelta(minutes=31))["prices"]["state"],"current")
    def test_bad_price_feed_rejected(self):
        c,s=refresh.refresh(T0,get=getter(prices=None) if False else (lambda n,u=None: "[]" if n=="prices" else getter()(n)))
        self.assertEqual(c["sources"]["prices"]["error"],"bad_data")
    def test_corrupt_cache_recovers(self):
        refresh.CACHE.write_text("{not json"); c,s=refresh.refresh(T0,get=getter()); self.assertEqual(s,"refreshed")
    def test_effective_expires_offers_and_old_drops(self):
        c,_=refresh.refresh(T0,get=getter())
        k=advisor.key("Frame100 Prime Part2")
        self.assertEqual(refresh.effective(c,T0)["records"][k]["availability"],"resurgence")
        self.assertEqual(refresh.effective(c,T0+H*6)["records"][k]["availability"],"unknown")
        k0=advisor.key("Frame0 Prime Part0")
        self.assertEqual(refresh.effective(c,T0+H*24*6)["records"][k0]["availability"],"listed_drop")
        self.assertEqual(refresh.effective(c,T0+H*24*8)["records"][k0]["availability"],"unknown")
    def test_v01_cache_migrates_and_reprices(self):
        c,_=refresh.refresh(T0,get=getter())
        old={"fetched_at":T0.isoformat(),"records":c["records"],"official_drop_date":"2026-12-16","price_source":refresh.URLS["prices"]}
        refresh.CACHE.write_text(json.dumps(old)); m=refresh.load()
        self.assertTrue(m["legacy"]); self.assertEqual(refresh.health(m,T0)["prices"]["state"],"current")
        new,s=refresh.refresh(T0+H*7,get=getter(drops=URLError("down")))
        self.assertTrue(new["legacy"]); self.assertEqual(new["sources"]["prices"]["at"],(T0+H*7).isoformat())
        new,s=refresh.refresh(T0+H*14,get=getter(wt=T0+H*14))
        self.assertNotIn("legacy",new); self.assertEqual(new["records"][advisor.key("Frame100 Prime Part2")]["availability"],"resurgence")

class Rank(Base):
    def cards(self,*names,q=1): return [{"slot":i+1,"item":n,"quantity":q} for i,n in enumerate(names)]
    def cache(self,age_h=1):
        c,_=refresh.refresh(T0,get=getter()); c=dict(c); return c, T0+H*age_h
    def test_highest_and_ties(self):
        c,now=self.cache(); r=advisor.rank(self.cards("Frame1 Prime Part1","Frame1 Prime Part3","Frame2 Prime Part0"),c,now)
        self.assertEqual(r["highest_estimated_plat_slots"],[2]); self.assertIsNone(r["abstention"])
        r=advisor.rank(self.cards("Frame1 Prime Part1","Frame1 Prime Part1"),c,now); self.assertEqual(r["highest_estimated_plat_slots"],[1,2])
    def test_stale_still_ranks_but_flagged_expired_abstains(self):
        c,_=self.cache(); cs=self.cards("Frame1 Prime Part1","Frame1 Prime Part3")
        r=advisor.rank(cs,c,T0+H*40); self.assertEqual((r["price_state"],r["abstention"]),("stale",None)); self.assertEqual(r["highest_estimated_plat_slots"],[2])
        r=advisor.rank(cs,c,T0+H*80); self.assertEqual((r["price_state"],r["abstention"],r["highest_estimated_plat_slots"]),("expired","snapshot_stale",[]))
    def test_no_price_data_never_recommends(self):
        c,_=refresh.refresh(T0,get=getter(prices=tls_error())); r=advisor.rank(self.cards("Frame1 Prime Part1"),c,T0)
        self.assertEqual((r["price_state"],r["abstention"]),("unavailable","snapshot_stale"))
    def test_unrecognized_or_unpriced_abstains(self):
        c,now=self.cache(); r=advisor.rank(self.cards("Frame1 Prime Part1",None),c,now); self.assertEqual(r["abstention"],"unrecognized_or_unpriced_reward"); self.assertEqual(r["highest_estimated_plat_slots"],[])
        r=advisor.rank(self.cards("Not A Real Item"),c,now); self.assertEqual(r["abstention"],"unrecognized_or_unpriced_reward")
    def test_forma_is_not_priced_and_layout_gaps_rejected(self):
        c,now=self.cache(); c["records"]["forma blueprint"]={"name":"Forma Blueprint","estimated_plat":None,"availability":"not_applicable"}
        r=advisor.rank(self.cards("Forma Blueprint","Frame1 Prime Part3"),c,now); self.assertEqual(r["highest_estimated_plat_slots"],[2]); self.assertTrue(r["cards"][0]["special"])
        r=advisor.rank([{"slot":1,"item":"Frame1 Prime Part1","quantity":1},{"slot":3,"item":"Frame1 Prime Part3","quantity":1}],c,now); self.assertEqual(r["abstention"],"unsupported_layout")
        self.assertEqual(advisor.rank(self.cards(*["Frame1 Prime Part1"]*5),c,now)["abstention"],"unsupported_layout")
    def test_sentinel_and_invalid_prices_never_win(self):
        for bad in (0,-1,float("nan"),float("inf"),"x",None): self.assertIsNone(advisor.normnum(bad))

class Market(Base):
    STATS={"payload":{"statistics_closed":{"48hours":[{"volume":3,"avg_price":8.0},{"volume":1,"avg_price":12.0}],"90days":[{"volume":10,"avg_price":6.0}]*10}}}
    def test_price_from_stats(self):
        self.assertEqual(refresh.price_from_stats(self.STATS),(9.0,"48h",4))
        thin={"payload":{"statistics_closed":{"48hours":[{"volume":1,"avg_price":8.0}],"90days":[{"volume":2,"avg_price":6.0}]*7}}}
        self.assertEqual(refresh.price_from_stats(thin),(6.0,"7d",14))
        none={"payload":{"statistics_closed":{"48hours":[],"90days":[{"volume":1,"avg_price":6.0}]}}}
        self.assertIsNone(refresh.price_from_stats(none))
        with self.assertRaises(KeyError): refresh.price_from_stats({})

class Gating(unittest.TestCase):
    def test_gate_triggers_once_and_bounded(self):
        g=Gate(); o=(1,(0,0,2560,1440)); fired=0
        for i in range(40): fired+=g.observe(o,True,i*2.0)
        self.assertEqual(fired,3)           # bounded retries when OCR never completes
        g.reset(); g.observe(o,True,0); self.assertTrue(g.observe(o,True,2)); g.success(); self.assertFalse(g.observe(o,True,10))
        self.assertFalse(g.observe(None,False,11))
    def test_settings_validated(self):
        d=settings.validated({"auto":"yes","shortcut":"Ctrl + Q","duration":999,"opacity":59,"style":"x"}); self.assertEqual(d,settings.DEFAULTS)
        self.assertEqual(settings.validated({"duration":13,"opacity":80,"auto":False,"style":"Best only","shortcut":"F9"})["duration"],13)
        p=pathlib.Path(tempfile.mkdtemp())/"s.json"; settings.save(p,{"duration":13}); self.assertEqual(settings.load(p)["duration"],13)
        p.write_text("garbage"); self.assertEqual(settings.load(p),settings.DEFAULTS)

if __name__=="__main__": unittest.main(verbosity=1)


