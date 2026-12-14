import sys
sys.dont_write_bytecode=True
import native, geometry, os
import settings
from detector import Gate
import tkinter as tk
from pathlib import Path
from threading import Thread
from datetime import datetime,timezone,timedelta
import tempfile, time, subprocess, json

APP=Path(__file__).resolve().parent
HOME=Path(os.environ['LOCALAPPDATA'])/'Relic Advisor'
HOME.mkdir(parents=True,exist_ok=True)
import app, refresh, advisor
refresh.ROOT=HOME
refresh.CACHE=HOME/'cache.json'

def recognize(cache,owner):
    # The existing executable needs paths. Restrict its inputs to the name band
    # and catalog and suppress console creation when launched via pythonw.
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        image=Path(tmp)/'band.bmp'
        catalog=Path(tmp)/'names.txt'
        if native.client()!=owner: raise ValueError('Focus changed')
        centers,data=geometry.band(owner[1])
        image.write_bytes(data)
        catalog.write_text('\n'.join(sorted(r['name'] for r in cache['records'].values())),encoding='utf8')
        out=subprocess.run([str(refresh.ENGINE/'recognize.exe'),str(catalog),str(image)],
            check=True,timeout=4,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        return centers,json.loads(out.stdout)['cards'][:len(centers)]

class Utility(app.Window):
    def __init__(self,root,offline=False):
        self.options=settings.load(HOME/'settings.json')
        self.active_shortcut=self.options['shortcut']
        self.markers=native.Markers()
        self.markers.options=self.options
        self.gate=Gate()
        self.watch_timer=None
        self.auto_capture=False
        self.settings_dialog=None
        self.offline=offline
        self.short='Starting shortcut…'
        self.hide=None
        self.refreshing=False
        self.note='Checking prices…' if not offline else 'Offline test'
        self.last=None
        super().__init__(root)
        root.geometry(f'+{max(0,(native.u.GetSystemMetrics(0)-956)//2)}+{max(0,(native.u.GetSystemMetrics(1)-338)//2)}')
        root.protocol('WM_DELETE_WINDOW',root.withdraw)
        root.bind('<Unmap>',lambda e: root.after_idle(root.withdraw) if e.widget==root and root.state()=='iconic' else None)
        self.generation=0
        root.after(100,lambda:native.shortcut(root,self.trigger,self.ready,settings.KEYS[self.active_shortcut]))
        if not offline: self.start_watch()
        self.update_cache()

    def close(self):
        if self.watch_timer is not None:
            self.root.after_cancel(self.watch_timer)
            self.watch_timer=None
        self.markers.clear()
        self.root.destroy()

    def ready(self,ok):
        self.short=self.active_shortcut if ok else 'Shortcut busy · use button'
        self.banner()

    def banner(self):
        if not self.offline:
            print(('ON' if self.options['auto'] else 'Paused')+' | '+self.note+' | '+self.short,flush=True)
        self.c.delete('hint')
        mode='Auto ON' if self.options['auto'] else 'Auto OFF'
        changed=' (restart)' if self.options['shortcut']!=self.active_shortcut else ''
        for y,label in ((34,mode+'  ·  '+self.short+changed),(52,self.note)):
            tag=self.text(325,y,label,12,app.DIM)
            self.c.addtag_withtag('hint',tag)

    def draw(self,result=None,message='',warning=False,fetched=None):
        super().draw(result,message or ('English gold theme   ·   1080p, 1440p or 2160p   ·   Windowed or borderless   ·   Close to tray' if not result else ''),warning,fetched)
        self.banner()
        self.c.delete('settings')
        btn=self.box(650,22,72,42,app.PANEL,app.EDGE,8,'settings')
        label=self.text(686,43,'Settings',12,app.TEXT,True,'center')
        self.c.addtag_withtag('settings',label)
        self.c.tag_bind('settings','<ButtonRelease-1>',lambda e:self.configure())

    def configure(self):
        if self.settings_dialog is not None and self.settings_dialog.winfo_exists():
            self.settings_dialog.lift()
            return
        self.settings_dialog=settings.dialog(self.root,self.options,self.apply_settings)

    def apply_settings(self,values):
        self.generation+=1
        self.options=settings.save(HOME/'settings.json',values)
        self.markers.options=self.options
        self.gate.reset()
        self.dismiss()
        self.banner()
        if self.options['auto'] and not self.offline:
            self.start_watch()
        elif self.watch_timer is not None:
            self.root.after_cancel(self.watch_timer)
            self.watch_timer=None

    def start_watch(self):
        if self.watch_timer is None and (self.options['auto'] or self.markers.windows):
            self.watch_timer=self.root.after(500,self.watch)

    def watch(self):
        self.watch_timer=None
        try:
            if not self.options['auto'] and not self.markers.windows: return
            owner=native.client()
            match=bool(owner and geometry.matches(owner[1]))
            if self.markers.windows and (not match or owner!=self.display_owner):
                self.dismiss()
            if self.options['auto'] and self.gate.observe(owner,match,time.monotonic(),self.busy):
                self.trigger(automatic=True)
        except (OSError,ValueError):
            self.gate.reset()
            self.dismiss()
        finally:
            self.start_watch()

    def update_cache(self):
        if self.offline or self.refreshing: return
        self.refreshing=True
        def worker():
            try:
                cache,status=refresh.refresh()
                note=('Prices unavailable' if cache is None else
                      'Refresh failed · cached prices' if status.startswith(('refresh failed','refresh deferred')) else '')
            except Exception:
                note='Refresh failed'
            self.root.after(0,self.updated,note)
        Thread(target=worker,daemon=True).start()

    def updated(self,note):
        self.refreshing=False
        self.note=note or 'Ready'
        self.banner()

    def choose(self,event=None):
        if not self.busy:
            self.root.withdraw()
            self.root.after(2000,self.trigger)

    def trigger(self,automatic=False):
        if self.busy: return
        if not automatic and self.root.state()=='normal' and self.root.focus_displayof():
            self.choose()
            return
        owner=native.client()
        try:
            supported=owner and geometry.matches(owner[1])
        except (OSError,ValueError):
            supported=False
        if not supported:
            self.dismiss()
            if self.timer: self.root.after_cancel(self.timer); self.timer=None
            self.finish('No supported Warframe reward screen detected.')
            return
        generation=self.generation
        self.auto_capture=automatic
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer=None
        self.dismiss()
        self.busy=True
        self.last=None
        self.draw(message='Reading rewards…')
        self.update_cache()
        self.display_owner=owner
        start=time.perf_counter()
        def worker():
            try:
                cache=refresh.validate(refresh.read(refresh.CACHE),refresh.now())
                for rec in cache['records'].values():
                    val=rec.get('estimated_plat')
                    if val is not None and (type(val) not in (int,float) or not advisor.normnum(val)):
                        rec['estimated_plat']=None
            except Exception:
                args=('No fresh prices · retry after refresh',None,[])
            else:
                try:
                    centers,cards=recognize(cache,owner)
                    args=(cards,cache,centers)
                except Exception:
                    if self.offline:
                        import traceback; traceback.print_exc()
                    args=('Check reward layout or English OCR',None,[])
            self.root.after(0,self.complete,owner,start,generation,*args)
        Thread(target=worker,daemon=True).start()

    def dismiss(self):
        if self.hide:
            self.root.after_cancel(self.hide)
            self.hide=None
        self.markers.clear()

    def complete(self,owner,start,generation,cards,cache,centers):
        elapsed=time.perf_counter()-start
        warning=''
        result=None
        seconds=self.options['duration']
        try:
            valid=generation==self.generation and native.client()==owner and geometry.matches(owner[1])
        except (ValueError,OSError):
            valid=False
        if not valid:
            self.finish('Reward screen changed')
            self.dismiss()
            return
        self.markers.rect=owner[1]
        self.markers.centers=centers
        if cache is None:
            warning=cards
        else:
            now=refresh.now()
            try:
                result=advisor.rank(cards,refresh.effective(cache,now),now)
                reason=result['abstention']
                if reason=='unsupported_layout': warning='Unsupported layout'
                elif reason=='snapshot_stale': warning='Prices expired'
                elif not any(c['item'] for c in cards): warning='No rewards recognized'
                deadline=datetime.fromisoformat(cache['fetched_at'])+timedelta(days=1)
                for c in result['cards']:
                    if c['availability']=='resurgence':
                        for offer in cache['records'][advisor.key(c['item'])]['resurgence_relics']:
                            end=datetime.fromisoformat(offer['expiry'])
                            if now<end<deadline: deadline=end
                seconds=min(seconds,(deadline-now).total_seconds())
                if not warning and seconds<0.25: warning='Snapshot expiring · retry'
            except Exception:
                warning='Invalid offline data'
        if owner!=native.client() or elapsed>3:
            warning='Screen changed or capture delayed · retry'
        if warning:
            self.finish(warning)
        else:
            self.finish(cards,cache)
        if self.auto_capture:
            complete=bool(result and all(c['item'] for c in result['cards']))
            terminal=complete
            if terminal or self.gate.attempts>=3: self.gate.success()
            else:
                self.last=(result,warning,time.perf_counter()-start)
                return
        elif owner==self.gate.owner and self.gate.hits and result and all(c['item'] for c in result['cards']):
            self.gate.success()
        try:
            if owner==native.client():
                self.markers.show(result,warning)
                self.start_watch()
                self.hide=self.root.after(2200 if warning else int(1000*seconds),self.dismiss)
        except OSError:
            self.dismiss()
            self.finish('Indicator unavailable')
        self.last=(result,warning,time.perf_counter()-start)

    def command(self,line):
        if line=='exit':
            self.close()
        elif line=='toggle':
            self.apply_settings(dict(self.options,auto=not self.options['auto']))
        elif line=='capture':
            self.root.withdraw()
            self.root.after(2000,self.trigger)
        elif line in ('last','settings'):
            self.root.deiconify()
            self.root.lift()
            if line=='settings': self.configure()

if __name__=='__main__':
    root=tk.Tk()
    root.withdraw()
    win=Utility(root)
    def commands():
        for line in sys.stdin:
            root.after(0,win.command,line.strip())
        root.after(0,win.close)
    Thread(target=commands,daemon=True).start()
    root.mainloop()
