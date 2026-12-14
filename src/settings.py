"""Small validated local settings. No dependencies or network."""
import json,os,tempfile
from pathlib import Path
DEFAULTS={'auto':True,'shortcut':'Ctrl + Alt + R','duration':5,'opacity':100,'style':'All rewards'}
KEYS={'Ctrl + Alt + R':(0x4003,ord('R')),'Ctrl + Shift + R':(0x4006,ord('R')),'Ctrl + Alt + F8':(0x4003,0x77),'F8':(0x4000,0x77),'F9':(0x4000,0x78),'F10':(0x4000,0x79)}
def validated(raw):
    d=dict(DEFAULTS)
    if not isinstance(raw,dict): return d
    for k,options in [('shortcut',KEYS),('style',('All rewards','Best only'))]:
        if isinstance(raw.get(k),str) and raw[k] in options: d[k]=raw[k]
    if type(raw.get('auto')) is bool: d['auto']=raw['auto']
    for k,lo,hi in [('duration',2,20),('opacity',60,100)]:
        if type(raw.get(k)) is int and lo<=raw[k]<=hi: d[k]=raw[k]
    return d
def load(path):
    try:return validated(json.loads(Path(path).read_text(encoding='utf8')))
    except (OSError,ValueError):return dict(DEFAULTS)
def save(path,raw):
    path=Path(path); d=validated(raw)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=path.parent,delete=False) as f:
            tmp=Path(f.name);json.dump(d,f,indent=2);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp is not None and tmp.exists():tmp.unlink()
    return d
def dialog(owner,values,apply):
    import tkinter as tk
    from tkinter import ttk,messagebox
    w=tk.Toplevel(owner)
    w.title('Relic Advisor settings');w.resizable(False,False)
    w.transient(owner)
    style=ttk.Style(w)
    style.theme_use('clam')
    bg,fg,panel,gold='#141a23','#f2f5fa','#242e3d','#ffcf77'
    style.configure('.',background=bg,foreground=fg,font=('Segoe UI',10))
    for control in ('TCombobox','TSpinbox'):
        style.configure(control,fieldbackground=panel,background=panel,foreground=fg,
                        arrowcolor=gold,bordercolor='#455165',padding=6,insertcolor=fg)
        style.map(control,fieldbackground=[('readonly',panel)],foreground=[('readonly',fg)])
    style.configure('TButton',padding=(18,7),background=panel,foreground=fg)
    style.configure('Save.TButton',background=gold,foreground=bg)
    style.map('TButton',background=[('active','#36465a')])
    style.map('Save.TButton',background=[('active','#ffe3b2')])
    style.map('TCheckbutton',background=[('active',bg)],indicatorbackground=[('selected',gold)])
    w.option_add('*TCombobox*Listbox.background',panel)
    w.option_add('*TCombobox*Listbox.foreground',fg)
    f=ttk.Frame(w,padding=22);f.grid(sticky='nsew')
    auto=tk.BooleanVar(value=values['auto'])
    ttk.Checkbutton(f,text='Automatically detect reward screens',variable=auto).grid(row=0,columnspan=2,sticky='w',pady=(0,12))
    ttk.Label(f,text='Only when Warframe is foreground.').grid(row=1,columnspan=2,sticky='w',pady=(0,12))
    variables={'auto':auto}
    for i,(k,label,options) in enumerate([('shortcut','Fallback shortcut',list(KEYS)),('style','Indicators',['All rewards','Best only'])],2):
        ttk.Label(f,text=label).grid(row=i,column=0,sticky='w',pady=4)
        v=tk.StringVar(value=values[k]);variables[k]=v
        ttk.Combobox(f,textvariable=v,values=options,state='readonly',width=22).grid(row=i,column=1,sticky='ew',padx=(14,0),pady=4)
    for i,(k,label,lo,hi) in enumerate([('duration','Duration (seconds)',2,20),('opacity','Opacity (%)',60,100)],4):
        ttk.Label(f,text=label).grid(row=i,column=0,sticky='w',pady=4)
        v=tk.StringVar(value=str(values[k]));variables[k]=v
        ttk.Spinbox(f,from_=lo,to=hi,textvariable=v,width=20).grid(row=i,column=1,sticky='ew',padx=(14,0),pady=4)
    ttk.Label(f,text='Shortcut changes apply after restarting the advisor.').grid(row=6,columnspan=2,sticky='w',pady=(10,8))
    def commit():
        try:
            d={k:v.get() for k,v in variables.items()}
            for k,lo,hi in [('duration',2,20),('opacity',60,100)]:
                d[k]=int(d[k])
                if not lo<=d[k]<=hi:raise ValueError()
            apply(d)
        except (ValueError,OSError) as exc:
            messagebox.showerror('Settings','Invalid setting or unable to save.',parent=w);return
        w.destroy()
    ttk.Button(f,text='Cancel',command=w.destroy).grid(row=7,column=0,sticky='e',pady=(8,0))
    ttk.Button(f,text='Save',style='Save.TButton',command=commit).grid(row=7,column=1,sticky='e',pady=(8,0))
    w.update_idletasks()
    w.geometry('+%d+%d'%(max(0,owner.winfo_rootx()+(owner.winfo_width()-w.winfo_width())//2),
                          max(0,owner.winfo_rooty()+(owner.winfo_height()-w.winfo_height())//2)))
    w.grab_set()
    return w
