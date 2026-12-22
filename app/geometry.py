"""Physical client pixels -> calibrated 1440p coordinates. No desktop assumptions."""
from detector import Detector
import native
import math

header=Detector()

def scaled(rect,x,y,w,h,source=None):
    ox,oy,cw,ch=rect
    if cw*9!=ch*16 or ch not in (1080,1440,2160):
        raise ValueError("Unsupported client")
    s=ch/1440
    return native.pixels(ox+round(s*x),oy+round(s*y),round(s*w),round(s*h),w,h,source)

def matches(rect,source=None):
    data=scaled(rect,360,48,780,80,source)
    return header.match(data)

def layout(b):
    # Score centered odd/even grids by the extent and symmetry of the glyphs on
    # BOTH name lines (a wrapped name may leave one short word on the lower one), requiring separation at every proposed boundary. Never remove a
    # missing slot between occupied ones. Reject competing plausible counts.
    ink=[]
    for x in range(1400):
        n=0
        for i in range(x*4,(64*1400+x)*4,5600):
            blue,g,r=b[i],b[i+1],b[i+2]
            if 149<=r<=223 and 129<=g<=198 and 48<=blue<=124 and g-blue>=39:
                n+=1
        if n>=3: ink.append(x-700)
    if len(ink)<45: raise ValueError('No reward text')
    possible={}
    for count in range(1,5):
        for pitch in range(317,330):
            centers=[round((k-(count-1)/2)*pitch) for k in range(count)]
            if sum(abs(x)>count*pitch/2 for x in ink)>6: continue
            score=0.15*abs(323-pitch)
            occupied=0
            for c in centers:
                xs=[x-c for x in ink if abs(x-c)<pitch/2]
                if len(xs)<10:
                    score+=25
                    continue
                if len(xs)<42 or xs[-3]-xs[2]<66: break
                error=abs(xs[-3]+xs[2])/2
                if error>17 or sum(abs(x)>154 for x in xs)>2: break
                score+=error
                occupied+=1
            else:
                if occupied and all(sum(abs(x-c)<154 for x in ink)>=42 for c in {centers[0],centers[-1]}):
                    possible[count]=min(possible.get(count,(1e6,[])),(score,centers))
    if len(possible)!=1: raise ValueError('Uncertain card spacing')
    centers=next(iter(possible.values()))[1]
    if len(centers)<4:
        # A clipped multiline label outside a smaller grid must not disappear.
        outer=0
        for x in range(1400):
            if centers[0]-160<=x-700<=centers[-1]+160: continue
            for y in range(5,32):
                i=4*(y*1400+x)
                blue,g,r=b[i],b[i+1],b[i+2]
                if abs(r-194)<=28 and abs(g-169)<=26 and abs(blue-92)<=26 and g-blue>=48:
                    outer+=1
                    if outer>100: raise ValueError('Possible additional reward')
    return [1280+c for c in centers]

def band_ex(rect,source=None):
    """(centers, OCR bitmap, signature) from ONE capture: the signature describes exactly the pixels the OCR reads."""
    b=scaled(rect,580,548,1400,64,source)
    centers=layout(b)
    rows=bytearray(4*2560*64)
    for slot,c in enumerate(centers):
        for y in range(64):
            start=4*(1400*y+c-580-156)
            target=4*(2560*y+639+323*slot)
            rows[target:target+1248]=b[start:start+1248]
    return centers,native.bitmap(2560,64,rows),_signature(b)

def band(rect,source=None):
    centers,bitmap,_=band_ex(rect,source)
    return centers,bitmap

CELLS = 4
CELL_W = 350            # the 1400-px band in four fixed columns; a card's text never spans more than two of them
MATERIAL = 12           # fewer text pixels than this in a column (either side) is noise, not a reward


def _ink(b):
    """Per-column sets of text-coloured pixels in the 1400x64 reward-name band (the same gold test layout() uses)."""
    cells = [set() for _ in range(CELLS)]
    for y in range(64):
        row = y * 1400
        for x in range(1400):
            i = 4 * (row + x)
            blue, g, r = b[i], b[i + 1], b[i + 2]
            if 149 <= r <= 223 and 129 <= g <= 198 and 48 <= blue <= 124 and g - blue >= 39:
                cells[x // CELL_W].add(row + x)
    return tuple(frozenset(c) for c in cells)


def _signature(b):
    cells = _ink(b)
    return cells if sum(len(c) for c in cells) >= 45 else None


def signature(rect, source=None):
    """A comparable fingerprint of the reward-name band: the text pixels of each of four fixed columns. Local only: it
    is compared in memory and never stored or sent. None when the band holds too little text to identify a reward screen."""
    return _signature(scaled(rect, 580, 548, 1400, 64, source))


def similar(a, b, threshold=0.85):
    """Same reward screen? EVERY column holding material text on either side must match on its own (Jaccard >= threshold),
    so a changed card cannot hide behind unchanged text elsewhere (the old single global score accepted 50 of 1000 pixels
    replaced). Anything missing or too sparse is a different screen."""
    if not a or not b or len(a) != CELLS or len(b) != CELLS:
        return False
    for x, y in zip(a, b):
        if max(len(x), len(y)) < MATERIAL:
            continue
        if len(x & y) / len(x | y) < threshold:
            return False
    return True