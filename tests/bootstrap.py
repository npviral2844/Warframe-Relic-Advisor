"""Deterministic seed-free refresh tests using synthetic service responses."""
from pathlib import Path
import tempfile,sys,json,datetime as dt,copy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import refresh as r
t=dt.datetime(2025,1,1,tzinfo=dt.timezone.utc)
count=400
names=[f'Example{i} Prime Blueprint' for i in range(count)]
ids=[f'/Lotus/Types/Game/Projections/Example{i}' for i in range(count)]
relics=[f'Lith A{i}' for i in range(count)]
drops='<b>Last Update:</b> 01 January, 2025<h3 id="relicRewards">Relics</h3>'
for n,relic in zip(names,relics):
    drops+=f'<tr><th>{relic} Relic (Intact)</th></tr><tr><td>{n}</td><td>Common (25%)</td></tr>'
drops+='<h3 id="missionRewards">Missions</h3><tr><th>Earth/Example</th></tr>'
for relic in relics[:20]:
    drops+=f'<tr><td>{relic} Relic</td><td>Common (5%)</td></tr>'
data={'prices':json.dumps([{'name':n,'custom_avg':str(i+1)} for i,n in enumerate(names)]),
      'drops':drops,'world':'{"PrimeVaultTraders":[]}',
      'map':json.dumps([{'uniqueName':i,'name':k+' Intact'} for i,k in zip(ids,relics)])}
calls=[]
def good(n):
    calls.append(n);return data[n]
def fail(n):
    raise OSError('simulated outage')
# No real network, no real clock sleeps, no user cache.
r.time.sleep=lambda _:None
with tempfile.TemporaryDirectory() as folder:
    r.ROOT=Path(folder);r.CACHE=r.ROOT/'cache.json';r._last_attempt=None
    assert not list(r.ROOT.iterdir())
    assert r.refresh(t,get=fail)[0] is None
    assert not r.CACHE.exists()
    assert r.refresh(t+dt.timedelta(seconds=1),get=good)[0] is None and not calls
    t+=dt.timedelta(minutes=5)
    c,status=r.refresh(t,get=good)
    assert status=='refreshed' and len(c['records'])==402
    assert sum(x['estimated_plat'] is not None for x in c['records'].values())==400
    assert set(calls)==set(data)
    assert not (r.ROOT/'catalog-data.json').exists()
    assert r.read(r.CACHE)==c
    print('PASS empty profile, failure cooldown and successful seed-free bootstrap')
    calls.clear()
    assert r.refresh(t+dt.timedelta(hours=1),get=good)[1]=='cached' and not calls
    before=r.CACHE.read_bytes()
    due=t+dt.timedelta(hours=7)
    assert r.refresh(due,get=fail)[0]==c and r.CACHE.read_bytes()==before
    expired=t+dt.timedelta(hours=25)
    assert r.refresh(expired,get=fail)[0] is None and r.CACHE.read_bytes()==before
    c,status=r.refresh(expired+dt.timedelta(minutes=5),get=good)
    assert status=='refreshed'
    print('PASS cache reuse, outage fallback, expiry and recovery')
    for bad in (dict(c,records=[{}]*613),dict(c,records={k:{'name':v['name']} for k,v in c['records'].items()}),dict(c,fetched_at='not a timestamp')):
        r.atomic(r.CACHE,bad);before=r.CACHE.read_bytes()
        assert r.refresh(expired+dt.timedelta(minutes=10),force=True,get=fail)[0] is None
        assert r.CACHE.read_bytes()==before
        repaired,status=r.refresh(expired+dt.timedelta(minutes=10),force=True,get=good)
        assert status=='refreshed' and r.read(r.CACHE)==repaired
    print('PASS invalid record container, missing fields and invalid timestamp self-repair')
    r.atomic(r.ROOT/'relic-ids-cache.json',{'fetched_at':(expired+dt.timedelta(minutes=10)).isoformat(),'ids':['bad']*400})
    calls.clear()
    c,status=r.refresh(expired+dt.timedelta(minutes=10),force=True,get=good)
    assert status=='refreshed' and 'map' in calls
    print('PASS malformed ID cache repaired')
