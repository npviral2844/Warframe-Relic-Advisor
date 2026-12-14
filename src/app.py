import sys
sys.dont_write_bytecode = True
from pathlib import Path
import tkinter as tk
from tkinter import font
from datetime import datetime, timedelta, timezone
from threading import Thread
import subprocess

HERE = Path(__file__).resolve().parent
import advisor
import refresh

BG, PANEL, EDGE = '#10141b', '#191f29', '#303946'
TEXT, DIM, GOLD, GREEN = '#f2f5fa', '#a7b3c5', '#ffcf77', '#75dec1'
W, H = 956, 338


class Window:
    def __init__(self, root):
        self.root = root
        root.title('Relic Advisor')
        root.resizable(False, False)
        root.configure(bg=BG)
        self.c = tk.Canvas(root, width=W, height=H, bg=BG, highlightthickness=0)
        self.c.pack()
        self.timer = None
        self.busy = False
        self.fonts = {}
        root.bind('<Return>', self.choose)
        root.bind('<space>', self.choose)
        self.draw()

    def face(self, size, bold=False):
        if (size, bold) not in self.fonts:
            self.fonts[size, bold] = font.Font(family='Segoe UI', size=-size,
                                                weight='bold' if bold else 'normal')
        return self.fonts[size, bold]

    def text(self, x, y, value, size=13, color=TEXT, bold=False, anchor='w'):
        return self.c.create_text(x, y, text=value, anchor=anchor, fill=color,
                                  font=self.face(size, bold))

    def box(self, x, y, w, h, fill, edge, radius=12, tag=''):
        r = radius
        return self.c.create_polygon(x+r,y,x+w-r,y,x+w,y,x+w,y+r,x+w,y+h-r,
            x+w,y+h,x+w-r,y+h,x+r,y+h,x,y+h,x,y+h-r,x,y+r,x,y,
            smooth=True, splinesteps=20, fill=fill, outline=edge, tags=tag)

    def finish(self, cards, cache=None):
        self.busy = False
        if cache is None:
            self.draw(message=cards, warning=True)
            return
        try:
            now = datetime.now(timezone.utc)
            fetched = datetime.fromisoformat(cache['fetched_at'])
            result = advisor.rank(cards, refresh.effective(cache, now), now)
            result['refresh_status'] = cache.get('refresh_status', 'cached')
            self.draw(result, fetched=fetched)
            if result['abstention'] != 'snapshot_stale':
                deadline = fetched + timedelta(days=1)
                for record in cache['records'].values():
                    if record.get('availability') != 'resurgence':
                        continue
                    for offer in record.get('resurgence_relics', []):
                        expiry = datetime.fromisoformat(offer['expiry'])
                        if now < expiry < deadline:
                            deadline = expiry
                delay = max(1, int((deadline - now).total_seconds()*1000)+1)
                self.timer = self.root.after(delay, self.finish, cards, cache)
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
            self.draw(message='Invalid offline data. No recommendation.', warning=True)

    def draw(self, result=None, message='', warning=False, fetched=None):
        c = self.c
        c.delete('all')
        for r in (18, 11, 4):
            c.create_polygon(42,43-r,42+r*.8,43,42,43+r,42-r*.8,43,
                             outline=GOLD, fill=GOLD if r==4 else '', width=2)
        self.text(75, 42, 'Relic Advisor', 24, TEXT, True)
        self.text(249, 44, 'SCREEN', 11, DIM, True)
        btn = self.box(732, 22, 200, 42, GOLD, GOLD, 10, 'open')
        label = self.text(832,43,'Reading…' if self.busy else 'Capture in 2 seconds',15,BG,True,'center')
        c.addtag_withtag('open', label)
        if not self.busy:
            def hover(on):
                c.config(cursor='hand2' if on else '')
                c.itemconfig(btn, fill='#ffe0a6' if on else GOLD)
            c.tag_bind('open','<Enter>',lambda e: hover(True))
            c.tag_bind('open','<Leave>',lambda e: hover(False))
            c.tag_bind('open','<ButtonRelease-1>',self.choose)
        c.config(cursor='')
        reason = result and result['abstention']
        top = result['highest_estimated_plat_slots'] if result else []
        cards = result['cards'] if result and reason != 'unsupported_layout' else [None]*4
        for i, card in enumerate(cards):
            x = 24 + i*230 + (4-len(cards))*115
            best = i+1 in top
            accent = GOLD if best else TEXT
            panel = '#2c2720' if best else PANEL
            self.box(x,84,218,199,panel,GOLD if best else EDGE)
            self.text(x+17,108,f'SLOT  0{i+1}',12,GOLD if best else DIM,True)
            if best:
                self.text(x+201,108,'TIED BEST' if len(top)>1 else 'HIGHEST',11,GOLD,True,'e')
            if not card:
                self.text(x+109,183,'—',24,DIM,False,'center')
                continue
            special = card['special']
            name = card['item'] or 'Unrecognized'
            if special and card['quantity']==2:
                name = '2 × '+name
            for size in range(17,10,-1):
                face = self.face(size, True)
                lines = ['']
                for word in name.split():
                    line = (lines[-1]+' '+word).strip()
                    if face.measure(line)>182:
                        lines.append(word)
                    else:
                        lines[-1] = line
                if len(lines)*face.metrics('linespace')<=60:
                    break
            self.text(x+17,130,'\n'.join(lines),size,TEXT,True,'nw')
            p = card['estimated_plat']
            if p is not None:
                number = f'{p:g}'
                self.text(x+17,213,number,29,accent,True)
                self.text(x+25+self.face(29,True).measure(number),217,'Platinum',13,GOLD if best else DIM)
            else:
                value = 'Not tradeable' if special else 'Price expired' if reason=='snapshot_stale' else 'Price unknown'
                self.text(x+17,215,value,16,DIM,True)
            c.create_line(x+17,238,x+201,238,fill='#574832' if best else EDGE)
            verified = card['availability'] in ('permanent_program', 'listed_drop', 'resurgence')
            status = 'Availability N/A' if special else {'permanent_program':'Permanent · Prime Legends','listed_drop':'Listed relic drop','resurgence':'Prime Resurgence'}.get(card['availability'],'Vault status unknown')
            color = GREEN if verified else DIM
            c.create_oval(x+18,257,x+24,263,fill=color,outline='')
            self.text(x+32,260,status,13,color)
        if result:
            message = {
                'snapshot_stale':'Prices expired or clock mismatch. No recommendation.',
                'unsupported_layout':'Unsupported card layout.',
                'no_tradeable_reward':'No tradeable rewards.',
                'unrecognized_or_unpriced_reward':'Incomplete recognition or pricing. No recommendation.'
            }.get(reason, 'Estimated Platinum  ·  Equal highest values' if len(top)>1 else 'Estimated Platinum  ·  Highest value highlighted')
            warning = bool(reason)
            if not reason and result.get('refresh_status','').startswith(('refresh failed','refresh deferred')):
                message = 'Cached estimates · refresh unavailable'
                warning = True
        self.text(25,309,message or 'Waiting for a reward screen.',13,GOLD if warning else DIM)
        if fetched:
            self.text(931,309,fetched.astimezone().strftime('Snapshot fetched  %d %b %Y  ·  %H:%M'),13,DIM,False,'e')



