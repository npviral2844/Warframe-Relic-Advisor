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

def bitmap(w,h,data):
    return struct.pack('<2sIHHIIiiHHIIiiII',b'BM',54+len(data),0,0,54,40,w,-h,1,32,0,len(data),0,0,0,0)+data

def color(rgb):
    return int.from_bytes(bytes.fromhex(rgb),'little')

# Transparent key is never used for visible drawing.
KEY=color('ff00ff')
GOLD='ffcf77'
NEUTRAL='536379'
CARD_W,CARD_H,CARD_Y=316,320,296
BADGE_W,BADGE_H,BADGE_Y=98,36,302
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

    def _crystal(self,dc,x,y,w,h):
        # Original faceted crystal, not a copied Warframe asset.
        def facet(points,shade):
            arr=(T.POINT*len(points))(*(T.POINT(x+round(px*w/20),y+round(py*h/24)) for px,py in points))
            brush=check(g.CreateSolidBrush(color(shade)))
            old=g.SelectObject(dc,brush)
            pen=g.SelectObject(dc,g.GetStockObject(8)) # NULL_PEN
            try:check(g.Polygon(dc,arr,len(arr)))
            finally:
                g.SelectObject(dc,pen)
                g.SelectObject(dc,old)
                g.DeleteObject(brush)
        facet([(10,0),(19,6),(19,17),(10,24),(1,17),(1,6)],'92a8bd')
        facet([(10,0),(19,6),(10,11),(1,6)],'e0edf5')
        facet([(1,6),(10,11),(10,24),(1,17)],'a6c5dc')
        facet([(10,11),(19,6),(19,17),(10,24)],'637c95')
        facet([(1,6),(10,0),(7,8),(10,11)],'f3f8fc')

    def tag(self,center,title,best=False):
        ox,oy,cw,ch=self.rect
        scale=ch/1440
        sc=lambda v:round(v*scale)
        # Native reward name begins at y=548; reserve that area completely.
        # Badge occupies the right side of the native ownership row.
        if best:
            x=ox+sc(center-CARD_W/2)
            y=oy+sc(CARD_Y)
            w,h=sc(CARD_W),sc(CARD_H)
            bx,by=w-sc(BADGE_W+5),sc(BADGE_Y-CARD_Y)
        else:
            x=ox+sc(center+CARD_W/2-BADGE_W-5)
            y=oy+sc(BADGE_Y)
            w,h=sc(BADGE_W),sc(BADGE_H)
            bx,by=0,0
        bw,bh=sc(BADGE_W),sc(BADGE_H)
        def paint(dc,w,h):
            self._fill(dc,(0,0,w,h),'ff00ff')
            if best:
                t=max(1,sc(2))
                for rect in ((0,0,w,t),(0,h-t,w,h),(0,t,t,h-t),(w-t,t,w,h-t)):
                    self._fill(dc,rect,GOLD)
            self._box(dc,bx,by,bw,bh,GOLD if best else NEUTRAL,
                      '302616' if best else '101721',max(1,sc(1)))
            shade=GOLD if best else 'f2f6ff'
            if title in ('—','?'):
                self._text(dc,title,bx,by,bw,bh,scale,shade)
            else:
                iw,ih=sc(17),sc(22)
                ix=bx+bw-sc(7)-iw
                iy=by+(bh-ih)//2
                self._text(dc,title,bx+sc(2),by,ix-bx-sc(4),bh,scale,shade)
                self._crystal(dc,ix,iy,iw,ih)
        self._render(x,y,w,h,paint)

    def warn(self,message):
        ox,oy,cw,ch=self.rect
        scale=ch/1440
        w,h=round(640*scale),round(42*scale)
        x=ox+(cw-w)//2
        y=oy+round(228*scale)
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
        top=result['highest_estimated_plat_slots'] if not result['abstention'] else []
        for card in result['cards']:
            slot=card['slot']
            best=slot in top
            if self.options['style']=='Best only' and top and not best: continue
            p=card['estimated_plat']
            title='—' if card['special'] else (f'{p:g}' if p is not None else '?')
            self.tag(self.centers[slot-1],title,best)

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
