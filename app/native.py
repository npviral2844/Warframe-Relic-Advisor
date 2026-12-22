"""Win32 one-shot capture, passive labels and a system-registered shortcut."""
import ctypes as C
from ctypes import wintypes as T
import struct
from threading import Thread
from settings import DEFAULTS

u, g = C.windll.user32, C.windll.gdi32
# Physical coordinates even when Windows scales the desktop.
if not u.SetProcessDpiAwarenessContext(C.c_void_p(-4)):
    u.SetProcessDPIAware()
H = C.c_void_p
for fn in (u.CreateWindowExW, u.GetForegroundWindow, u.GetDC, g.CreateCompatibleDC,
           g.CreateCompatibleBitmap, g.SelectObject, g.CreateSolidBrush, g.CreateFontW):
    fn.restype = H
u.CreateWindowExW.argtypes = [T.DWORD,T.LPCWSTR,T.LPCWSTR,T.DWORD]+[C.c_int]*4+[H]*4
u.SendMessageW.argtypes = [H,T.UINT,T.WPARAM,T.LPARAM]
u.SendMessageW.restype = T.LPARAM
u.SetWindowPos.argtypes = [H,H,C.c_int,C.c_int,C.c_int,C.c_int,T.UINT]
u.SetLayeredWindowAttributes.argtypes = [H,T.DWORD,T.BYTE,T.DWORD]
for fn in (u.DestroyWindow,u.GetDC,u.ReleaseDC,g.DeleteDC,g.DeleteObject,g.CreateCompatibleDC):
    fn.argtypes = [H] if fn!=u.ReleaseDC else [H,H]
g.SelectObject.argtypes=[H,H]
g.CreateCompatibleBitmap.argtypes=[H,C.c_int,C.c_int]
g.BitBlt.argtypes=[H,C.c_int,C.c_int,C.c_int,C.c_int,H,C.c_int,C.c_int,T.DWORD]
g.GetDIBits.argtypes=[H,H,T.UINT,T.UINT,H,H,T.UINT]
u.FillRect.argtypes=[H,H,H]
g.SetBkMode.argtypes=[H,C.c_int]
g.SetTextColor.argtypes=[H,T.DWORD]
u.DrawTextW.argtypes=[H,T.LPCWSTR,C.c_int,H,T.UINT]

def check(ok):
    if not ok:
        raise OSError('Windows display operation failed')
    return ok

u.GetWindowLongW.argtypes=[H,C.c_int]
u.GetWindowTextW.argtypes=[H,T.LPWSTR,C.c_int]
u.GetWindowTextW.restype=C.c_int

def foreground_game():
    hwnd=u.GetForegroundWindow()
    title=C.create_unicode_buffer(256)
    if hwnd and u.GetWindowTextW(hwnd,title,len(title)) and title.value.strip().casefold()=='warframe':
        return hwnd
    return None

u.GetClientRect.argtypes=[H,H]
u.ClientToScreen.argtypes=[H,H]
g.StretchBlt.argtypes=[H]+[C.c_int]*4+[H]+[C.c_int]*4+[T.DWORD]
g.SetStretchBltMode.argtypes=[H,C.c_int]

def client():
    hwnd=foreground_game()
    if not hwnd: return None
    r,p=T.RECT(),T.POINT()
    if not u.GetClientRect(hwnd,C.byref(r)) or not u.ClientToScreen(hwnd,C.byref(p)): return None
    if r.bottom not in (1080,1440,2160) or r.right*9!=16*r.bottom: return None
    return hwnd,(p.x,p.y,r.right,r.bottom)

def pixels(x,y,sw,sh,w,h,source=None):
    screen=source or check(u.GetDC(None))
    dc=bmp=None
    try:
        dc=check(g.CreateCompatibleDC(screen))
        bmp=check(g.CreateCompatibleBitmap(screen,w,h))
        old=check(g.SelectObject(dc,bmp))
        try:
            if (sw,sh)==(w,h):
                check(g.BitBlt(dc,0,0,w,h,screen,x,y,0x00CC0020))
            else:
                g.SetStretchBltMode(dc,4)
                check(g.StretchBlt(dc,0,0,w,h,screen,x,y,sw,sh,0x00CC0020))
        finally:
            g.SelectObject(dc,old)
        buf=C.create_string_buffer(w*h*4)
        info=C.create_string_buffer(struct.pack('<IiiHHIIiiII',40,w,-h,1,32,0,0,0,0,0,0))
        check(g.GetDIBits(dc,bmp,0,h,buf,info,0)==h)
        return buf.raw
    finally:
        if dc: g.DeleteDC(dc)
        if bmp: g.DeleteObject(bmp)
        if not source: u.ReleaseDC(None,screen)

TAG_W,TAG_H,TAG_Y=210,26,308  # band through the game's Owned/Crafted tag, 1440p units from the card's left edge

def tag_right(data,w=TAG_W,h=TAG_H):
    """Right edge of the gold tag text in a BGRA band, or None when the card has no tag."""
    # The tag sits on a flat dark plate. Card art can be gold too, so stop where the plate ends.
    plate=data[(w+8)*4:(w+8)*4+3]
    off=[any(abs(data[(w+x)*4+i]-plate[i])>8 for i in range(3)) for x in range(w)]
    end=next((x for x in range(40,w-7) if all(off[x:x+8])),w)
    first=last=None
    for x in range(6,end):
        ink=0
        for i in range(x*4,w*h*4,w*4):
            blue,green,red=data[i],data[i+1],data[i+2]
            if red>130 and green>115 and red-blue>35 and green-blue>20: ink+=1
        if ink<2: continue
        if first is None:
            if x>34: return None   # the tag's icon always starts near the left edge
            first=x
        elif x-last>28: break      # a wide gap ends the tag; anything further is item art
        last=x
    return last if first is not None and 70<=last<w-2 else None

def bitmap(w,h,data):
    return struct.pack('<2sIHHIIiiHHIIiiII',b'BM',54+len(data),0,0,54,40,w,-h,1,32,0,len(data),0,0,0,0)+data

def color(rgb):
    return int.from_bytes(bytes.fromhex(rgb),'little')

# Transparent key is never used for visible drawing.
KEY=color('ff00ff')
GOLD='ffcf77'
NEUTRAL='536379'
CARD_W,CARD_H,CARD_Y=316,320,296
BADGE_W,BADGE_H,BADGE_Y=108,46,302
g.GetTextExtentPoint32W.argtypes=[H,T.LPCWSTR,C.c_int,H]
g.CreateFontW.argtypes=[C.c_int]*13+[T.LPCWSTR]
g.Polygon.argtypes=[H,H,C.c_int]
g.GetStockObject.argtypes=[C.c_int]
g.GetStockObject.restype=H
u.GetWindowRect.argtypes=[H,H]
u.GetLayeredWindowAttributes.argtypes=[H,H,H,H]

class Markers:
    def __init__(self):
        self.windows=[]
        self.options=dict(DEFAULTS)

    def clear(self):
        for hwnd,bmp in self.windows:
            u.DestroyWindow(hwnd)
            g.DeleteObject(bmp)
        self.windows.clear()

    def _render(self,x,y,w,h,paint):
        # Only passive, click-through, nonactivating desktop windows.
        hwnd=check(u.CreateWindowExW(0x080800A8,'STATIC','',0x8000000E,
                   x,y,w,h,None,None,None,None))
        screen=dc=bmp=prev=None
        try:
            screen=check(u.GetDC(None))
            dc=check(g.CreateCompatibleDC(screen))
            bmp=check(g.CreateCompatibleBitmap(screen,w,h))
            prev=check(g.SelectObject(dc,bmp))
            paint(dc,w,h)
            g.SelectObject(dc,prev)
            prev=None
            u.SendMessageW(hwnd,0x172,0,bmp)
            check(u.SetLayeredWindowAttributes(hwnd,KEY,round(255*self.options['opacity']/100),3))
            check(u.SetWindowPos(hwnd,H(-1),0,0,0,0,0x53))
            self.windows.append((hwnd,bmp))
        except BaseException:
            u.DestroyWindow(hwnd)
            if prev and dc:g.SelectObject(dc,prev)
            if bmp:g.DeleteObject(bmp)
            raise
        finally:
            if dc:g.DeleteDC(dc)
            if screen:u.ReleaseDC(None,screen)

    @staticmethod
    def _fill(dc,rect,shade):
        brush=check(g.CreateSolidBrush(color(shade)))
        try:check(u.FillRect(dc,C.byref(T.RECT(*rect)),brush))
        finally:g.DeleteObject(brush)

    def _box(self,dc,x,y,w,h,border,back,thick):
        # Slightly clipped corners without antialiasing into the color key.
        k=max(2,thick*2)
        self._fill(dc,(x+k,y,x+w-k,y+h),border)
        self._fill(dc,(x,y+k,x+w,y+h-k),border)
        self._fill(dc,(x+k,y+thick,x+w-k,y+h-thick),back)
        self._fill(dc,(x+thick,y+k,x+w-thick,y+h-k),back)

    def _text(self,dc,text,x,y,w,h,scale,shade,size=23):
        g.SetBkMode(dc,1)
        g.SetTextColor(dc,color(shade))
        for n in range(size,12,-1):
            # NONANTIALIASED_QUALITY keeps keyed transparent edges exact.
            face=check(g.CreateFontW(-max(10,round(n*scale)),0,0,0,600,0,0,0,1,0,0,3,0,'Segoe UI'))
            old=g.SelectObject(dc,face)
            dim=T.SIZE()
            try:
                check(g.GetTextExtentPoint32W(dc,text,len(text),C.byref(dim)))
                if dim.cx<=w-8 or n==13:
                    u.DrawTextW(dc,text,-1,C.byref(T.RECT(x,y,x+w,y+h)),0x825)
                    break
            finally:
                g.SelectObject(dc,old)
                g.DeleteObject(face)

    def _poly(self,dc,x,y,w,h,points,shade,gw=20,gh=24):
        arr=(T.POINT*len(points))(*(T.POINT(x+round(px*w/gw),y+round(py*h/gh)) for px,py in points))
        brush=check(g.CreateSolidBrush(color(shade)))
        old=g.SelectObject(dc,brush)
        pen=g.SelectObject(dc,g.GetStockObject(8)) # NULL_PEN
        try:check(g.Polygon(dc,arr,len(arr)))
        finally:
            g.SelectObject(dc,pen)
            g.SelectObject(dc,old)
            g.DeleteObject(brush)

    def _coin(self,dc,x,y,w,h,shade):
        # Original octagonal ducat coin (not a copied Warframe asset).
        self._poly(dc,x,y,w,h,[(6,0),(14,0),(20,6),(20,18),(14,24),(6,24),(0,18),(0,6)],shade)
        self._poly(dc,x,y,w,h,[(7,4),(13,4),(16,8),(16,16),(13,20),(7,20),(4,16),(4,8)],'3a2a12')
        self._poly(dc,x,y,w,h,[(9,8),(11,8),(11,16),(9,16)],shade)

    @staticmethod
    def _mix(a,b,t):
        # a,b are 'rrggbb'; returns a*(1-t)+b*t
        ca,cb=bytes.fromhex(a),bytes.fromhex(b)
        return bytes(round(x*(1-t)+y*t) for x,y in zip(ca,cb)).hex()

    def _chip(self,dc,x,y,w,h,text,edge,strong,icon,scale,k):
        back=self._mix('0d121a',edge,0.22 if strong else 0.08)
        self._box(dc,x,y,w,h,edge if strong else self._mix(edge,'536379',0.55),back,max(1,round(scale*(2 if strong else 1))))
        shade='f6f8fc' if strong else self._mix('f2f6ff',edge,0.15)
        iw,ih=round(20*scale*k),round(26*scale*k)
        ix=x+w-round(7*scale*k)-iw
        iy=y+(h-ih)//2
        if text in ('—','?'):
            self._text(dc,text,x,y,w,h,scale*k,shade,32)
            return
        self._text(dc,text,x+round(2*scale*k),y,ix-x-round(4*scale*k),h,scale*k,edge if strong else shade,32)
        (self._crystal if icon=='plat' else self._coin)(dc,ix,iy,iw,ih,*(() if icon=='plat' else (edge,)))

    def _crystal(self,dc,x,y,w,h):
        # Original faceted crystal, not a copied Warframe asset.
        for pts,shade in (([(10,0),(19,6),(19,17),(10,24),(1,17),(1,6)],'92a8bd'),([(10,0),(19,6),(10,11),(1,6)],'e0edf5'),
                          ([(1,6),(10,11),(10,24),(1,17)],'a6c5dc'),([(10,11),(19,6),(19,17),(10,24)],'637c95'),
                          ([(1,6),(10,0),(7,8),(10,11)],'f3f8fc')):
            self._poly(dc,x,y,w,h,pts,shade)

    def frame(self,center,col,confirmed):
        ox,oy,cw,ch=self.rect
        scale=ch/1440
        sc=lambda v:round(v*scale)
        o=self.options
        x=ox+sc(center-CARD_W/2)+sc(o['overlay_dx'])
        y=oy+sc(CARD_Y)+sc(o['overlay_dy'])
        edge=col   # the label, not a faded frame, says when a pick is uncertain
        t=max(2,sc(6 if confirmed else 4))
        def paint(dc,w,h):
            self._fill(dc,(0,0,w,h),'ff00ff')
            for rect in ((0,0,w,t),(0,h-t,w,h),(0,t,t,h-t),(w-t,t,w,h-t)):
                self._fill(dc,rect,edge)
        self._render(x,y,sc(CARD_W),sc(CARD_H),paint)

    def stack(self,center,rows):
        """rows: [(icon, text, strong, colorhex)] drawn top-down at the right edge of the card."""
        ox,oy,cw,ch=self.rect
        scale=ch/1440
        o=self.options
        k=o['overlay_scale']/100
        bw,bh,gap=round(BADGE_W*scale*k),round(BADGE_H*scale*k),round(6*scale*k)
        w,h=bw,len(rows)*bh+(len(rows)-1)*gap
        x=ox+round((center+CARD_W/2-5)*scale)-bw+round(o['overlay_dx']*scale)
        y=oy+round(BADGE_Y*scale)+round(o['overlay_dy']*scale)
        def paint(dc,w,h):
            self._fill(dc,(0,0,w,h),'ff00ff')
            for i,(icon,text,strong,shade) in enumerate(rows):
                self._chip(dc,0,i*(bh+gap),bw,bh,text,shade,strong,icon,scale,k)
        self._render(x,y,w,h,paint)

    def tag_center(self,center):
        """Offset from the card's left edge to the middle of the game's tag, or None."""
        ox,oy,cw,ch=self.rect
        sc=lambda v:round(v*ch/1440)
        try:
            right=tag_right(pixels(ox+sc(center-CARD_W/2),oy+sc(TAG_Y),sc(TAG_W),sc(TAG_H),TAG_W,TAG_H))
        except Exception:
            return None   # placement only; fall back to the left edge
        return None if right is None else (right+10)/2

    def collect(self,center,strong,shade,text='NEW',row=1,width=0.78,under=None):
        ox,oy,cw,ch=self.rect
        scale=ch/1440
        o=self.options
        k=o['overlay_scale']/100
        bw,bh=round(BADGE_W*width*scale*k),round(BADGE_H*0.8*scale*k)
        x=ox+round((center-CARD_W/2+5)*scale)+round(o['overlay_dx']*scale)
        if under is not None: x=ox+round((center-CARD_W/2+under)*scale)-bw//2+round(o['overlay_dx']*scale)
        y=oy+round(BADGE_Y*scale)+round(o['overlay_dy']*scale)+row*(bh+round(8*scale))   # below the game's own Owned/Crafted tag
        def paint(dc,w,h):
            self._fill(dc,(0,0,w,h),'ff00ff')
            back=self._mix('0d121a',shade,0.30 if strong else 0.10)
            self._box(dc,0,0,bw,bh,shade if strong else self._mix(shade,'536379',0.5),back,max(1,round(scale*(2 if strong else 1))))
            self._text(dc,text,0,0,bw,bh,scale*k,'f6f8fc' if strong else shade,19)
        self._render(x,y,bw,bh,paint)

    def strip(self,center,text):
        """One quiet line inside the card, above the item name (names start at y 548)."""
        ox,oy,cw,ch=self.rect
        scale=ch/1440
        o=self.options
        k=o['overlay_scale']/100
        w,h=round(min(290*k,CARD_W-8)*scale),round(30*scale*k)
        x=ox+round(center*scale)-w//2+round(o['overlay_dx']*scale)
        y=min(oy+round(540*scale)-h+round(o['overlay_dy']*scale),oy+round(546*scale)-h)
        def paint(dc,w,h):
            self._fill(dc,(0,0,w,h),'ff00ff')
            self._box(dc,0,0,w,h,'536379','101721',max(1,round(scale)))
            self._text(dc,text,0,0,w,h,scale*k,'f2f6ff',18)
        self._render(x,y,w,h,paint)

    def best(self,center,text,shade,raised):
        """Label on the recommended card, above the item name."""
        ox,oy,cw,ch=self.rect
        scale=ch/1440
        o=self.options
        k=o['overlay_scale']/100
        w,h=round(min(190*k,CARD_W-16)*scale),round(38*scale*k)
        x=ox+round(center*scale)-w//2+round(o['overlay_dx']*scale)
        y=min(oy+round((506 if raised else 540)*scale)-h+round(o['overlay_dy']*scale),oy+round(546*scale)-h)   # stay above the item names
        def paint(dc,w,h):
            self._fill(dc,(0,0,w,h),'ff00ff')
            self._box(dc,0,0,w,h,shade,self._mix('0d121a',shade,0.35),max(1,round(scale*2)))
            self._text(dc,text,0,0,w,h,scale*k,'ffffff',24)
        self._render(x,y,w,h,paint)

    def warn(self,message):
        ox,oy,cw,ch=self.rect
        scale=ch/1440
        w,h=round(640*scale),round(42*scale)
        x=ox+(cw-w)//2
        y=oy+round(1250*scale)  # below the reward screen content; higher up it hid the countdown
        def paint(dc,w,h):
            self._fill(dc,(0,0,w,h),'ff00ff')
            self._box(dc,0,0,w,h,NEUTRAL,'101721',max(1,round(scale)))
            self._text(dc,message,0,0,w,h,scale,'f2f6ff',18)
        self._render(x,y,w,h,paint)

    def show(self,result,warning=''):
        self.clear()
        if warning:
            self.warn(warning)
            return
        o=self.options
        head=result['headline']
        hs=set(head['slots'])
        plat_best=set(result['best_plat']['slots'])
        duc_best=set(result['best_ducats']['slots'])
        coll=set(result['collection']['slots'])
        # Only missing data marks a pick as doubtful; close calls and thin trading stay quiet (details are in the app).
        need={'plat':'plat','ducats':'ducats'}.get(head['kind'])
        sure=head['confirmed'] or bool(need) and all(x['special'] or x[need] is not None for x in result['cards'])
        col={'plat':o['color_plat'],'ducats':o['color_ducat'],'collection':o['color_collect']}
        for card in result['cards']:
            slot=card['slot']
            if o['style']=='Best only' and hs and slot not in hs: continue
            c=self.centers[slot-1]
            if slot in hs and o['show_best']: self.frame(c,col.get(head['kind'],o['color_plat']),sure)
            if card['special']: txt='—'
            elif card['plat'] is None: txt='?'
            else: txt=('~' if card['fresh']=='stale' else '')+f"{card['plat']:g}"
            rows=[('plat',txt,slot in plat_best and not card['special'],o['color_plat'])]
            if o['show_ducats'] and card['ducats'] is not None and not card['special']:
                rows.append(('ducat',str(card['ducats']),slot in duc_best,o['color_ducat']))
            self.stack(c,rows)
            new=bool(o['show_collection'] and card['needed'])
            vault=bool(o.get('show_vaulted') and (card.get('vaulted') or card.get('likely_vaulted')))
            under=self.tag_center(c) if new or vault else None
            if new: self.collect(c,slot in coll,o['color_collect'],under=under)
            if vault:
                self.collect(c,False,'b9a7ff','VAULTED' if card.get('vaulted') else 'VAULT?',row=2 if new else 1,width=1.05,under=under)
            parts=[]
            old='~' if card.get('extras_stale') else ''
            if o.get('show_set') and card.get('set_plat') is not None: parts.append('set %s%gp'%(old,card['set_plat']))
            if o.get('show_volume') and card.get('sold') is not None: parts.append('%d sold/2d'%card['sold'])
            if parts: self.strip(c,'   '.join(parts))
            if slot in hs and o['show_best']:
                kind=head['kind']
                label='BEST PICK' if head.get('tie') else {'plat':'BEST PLAT','ducats':'BEST DUCATS'}.get(kind,'BEST PICK')
                self.best(c,label if sure else label+' ?',col.get(kind,o['color_plat']),bool(parts))
        if hs and not sure:
            self.warn(('Not confirmed: ' + head.get('caution', 'a reward could not be fully valued'))[:78])


def shortcut(root,trigger,ready,key=(0x4003,ord("R"))):
    def listen():
        # Thread message queue blocks until a registered hotkey arrives.
        if not u.RegisterHotKey(None,1,*key):
            root.after(0,ready,False)
            return
        try:
            root.after(0,ready,True)
            msg=T.MSG()
            while u.GetMessageW(C.byref(msg),None,0,0)>0:
                if msg.message==0x312 and msg.wParam==1:
                    root.after(0,trigger)
        finally:
            u.UnregisterHotKey(None,1)
    Thread(target=listen,daemon=True).start()
