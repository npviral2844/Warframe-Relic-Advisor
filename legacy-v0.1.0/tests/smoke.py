"""Offline regression smoke tests; no game interaction or external requests."""
from pathlib import Path
import sys
from datetime import datetime, timezone, timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import advisor, settings
from detector import Gate
from refresh import validate, MAX_AGE
now=datetime(2026,1,1,tzinfo=timezone.utc)
def card(slot,name,qty=1):
    return {'slot':slot,'item':name,'quantity':qty}
a,b='Example Prime Blueprint','Example Prime Part'
cache={'fetched_at':now.isoformat(),'records':{
    advisor.key(a):{'name':a,'estimated_plat':7.1,'availability':'unknown'},
    advisor.key(b):{'name':b,'estimated_plat':3.2,'availability':'listed_drop'}}}
def check(cards,winners,reason=None,t=now):
    r=advisor.rank(cards,cache,t)
    assert r['highest_estimated_plat_slots']==winners,r
    assert r['abstention']==reason,r
check([card(1,a),card(2,b)],[1])
check([card(1,a),card(2,a)],[1,2])
check([card(1,'Forma Blueprint',2),card(2,a)],[2])
check([card(1,'Forma Blueprint')],[],'no_tradeable_reward')
check([card(1,a),card(2,None)],[],'unrecognized_or_unpriced_reward')
check([card(1,a),card(3,b)],[],'unsupported_layout')
check([card(1,a)],[],'snapshot_stale',now+timedelta(seconds=86401))
assert settings.validated(dict(settings.DEFAULTS,position='Below cards',accent='Mint'))==settings.DEFAULTS
g=Gate()
assert not g.observe('screen',True,0)
assert g.observe('screen',True,.5)
g.success()
assert not g.observe('screen',True,2)
assert not g.observe('screen',False,3)
assert not g.observe('screen',False,3.5)
assert not g.observe('screen',True,4)
assert g.observe('screen',True,4.5)
print('PASS: ranking, ties, Forma, incomplete/expired data, settings migration, trigger/rearm')
