"""A local visual signature of the reward title, never game memory or logs."""
from pathlib import Path
import json
X,Y,W,H=360,48,780,80
def gold(b,i):
    blue,g,r=b[i],b[i+1],b[i+2]
    return 150<=r and 128<=g and r-g>=4 and r-g<=75 and g-blue>=24
class Detector:
    def __init__(self,path=None):
        self.groups=json.loads((path or Path(__file__).with_name('header.json')).read_text())['groups']
    def scores(self,b):
        if len(b)!=W*H*4: return []
        return [(sum(gold(b,i) for i in pos)/len(pos),sum(gold(b,i) for i in neg)/len(neg)) for pos,neg in self.groups]
    def match(self,b):
        s=self.scores(b)
        return bool(s) and all(p>=.70 and n<=.34 for p,n in s)

class Gate:
    """One bounded trigger per stable header appearance; retry only incomplete OCR."""
    def __init__(self):
        self.reset()
    def reset(self):
        self.owner=None
        self.hits=self.misses=self.attempts=0
        self.due=0
        self.accepted=False
    def observe(self,owner,match,now,busy=False):
        if owner!=self.owner:
            self.reset()
            self.owner=owner
        if not owner or not match:
            self.hits=0
            self.misses+=1
            if self.misses>=2:
                self.attempts=0
                self.accepted=False
                self.due=0
            return False
        self.misses=0
        self.hits+=1
        if self.hits>=2 and not self.accepted and self.attempts<3 and now>=self.due and not busy:
            self.attempts+=1
            self.due=now+1.25
            return True
        return False
    def success(self):
        self.accepted=True
