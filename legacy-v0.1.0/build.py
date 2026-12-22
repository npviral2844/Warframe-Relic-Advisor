"""Build from a clean x64 CPython 3.13 installation on Windows."""
import os,sys,shutil,subprocess,zipfile,struct,math
from pathlib import Path
assert sys.version_info[:2]==(3,13) and sys.maxsize>2**32
root=Path(__file__).resolve().parent
os.chdir(root)
py=Path(sys.base_prefix)
win=Path(os.environ['WINDIR'])
fw=win/'Microsoft.NET/Framework64/v4.0.30319'
out=root/'Relic Advisor'
if out.exists():
    raise SystemExit('Output directory already exists. Build in a fresh source directory.')
rt=out/'runtime'
app=out/'app'
for d in [app,rt,rt/'DLLs']: d.mkdir(exist_ok=True,parents=True)
def compile(name,output,target,refs,extra=()):
    subprocess.run([fw/'csc.exe','/nologo','/platform:x64','/optimize+','/target:'+target,'/out:'+str(root/output),
        *['/r:'+str(r) for r in refs],root/name,*extra],check=True)
compile('src/recognize.cs','src/recognize.exe','exe',['System.Drawing.dll','System.Web.Extensions.dll',
    fw/'System.Runtime.dll',fw/'System.Runtime.WindowsRuntime.dll']+
    [win/('System32/WinMetadata/Windows.'+i+'.winmd') for i in ['Foundation','Globalization','Media','Graphics','Storage']])
# Original diamond mark, 32-bit Windows icon with an alpha mask.
def mark():
    frames=[]
    for size in (16,32,48,64):
        pixels=bytearray()
        for y in range(size):
            for x in range(size):
                d=(abs(x+.5-size/2)+abs(y+.5-size/2))*2/size
                pixels.extend(bytes.fromhex('00000000' if d>=1 else '77cfffFF' if d>=.73 or d<.32 else '211710FF'))
        mask=bytes(4*((size+31)//32)*size)
        frames.append((size,struct.pack('<IiiHHIIiiII',40,size,size*2,1,32,0,len(pixels),0,0,0,0)+pixels+mask))
    head=struct.pack('<HHH',0,1,len(frames));offset=6+16*len(frames)
    for size,data in frames:
        head+=struct.pack('<BBBBHHII',size,size,0,0,1,32,len(data),offset)
        offset+=len(data)
    Path('src/mark.ico').write_bytes(head+b''.join(f[1] for f in frames))
mark()
compile('src/Launcher.cs',out/'Relic Advisor.exe','winexe',['System.Windows.Forms.dll','System.Drawing.dll'],['/win32icon:'+str(root/'src/mark.ico')])
for f in 'advisor.py app.py native.py detector.py geometry.py settings.py relic.py refresh.py recognize.exe header.json'.split():
    shutil.copyfile(root/'src'/f,app/f)
for f in 'python.exe python313.dll python3.dll LICENSE.txt'.split():
    shutil.copyfile(py/f,rt/f)
for f in '_bz2 _ctypes _decimal _hashlib _lzma _queue _socket _ssl _tkinter select unicodedata pyexpat _uuid'.split():
    shutil.copyfile(py/'DLLs'/(f+'.pyd'),rt/'DLLs'/(f+'.pyd'))
for f in 'tcl86t tk86t libcrypto-3 libssl-3 libffi-8 zlib1'.split():
    shutil.copyfile(py/'DLLs'/(f+'.dll'),rt/'DLLs'/(f+'.dll'))
for f in ['tcl8','tcl8.6','tk8.6']:
    shutil.copytree(py/'tcl'/f,rt/'tcl'/f,dirs_exist_ok=True,ignore=shutil.ignore_patterns('demos','*.pyc','__pycache__'))
(rt/'python313._pth').write_text('python313.zip\nDLLs\n.\n..\\app\n',encoding='ascii')
exclude={'site-packages','ensurepip','test','tests','idlelib','venv','turtledemo','unittest','pydoc_data','__pycache__','config-3.13'}
with zipfile.ZipFile(rt/'python313.zip','w',zipfile.ZIP_DEFLATED) as z:
    for folder,dirs,files in os.walk(py/'Lib'):
        dirs[:]=[d for d in dirs if d not in exclude]
        for name in files:
            if name.endswith('.py'):
                f=Path(folder)/name
                z.write(f,f.relative_to(py/'Lib'))
shutil.copytree('licenses',out/'licenses',dirs_exist_ok=True)
for f in ['NOTICES.md','LICENSE','BUILD.md','RUNTIME-TERMS.md']:
    shutil.copyfile(f,out/f)
# Do not leave a broken relative image link or bundle game art in the binary.
readme=Path('README.md').read_text(encoding='utf8')
readme='\n'.join(line for line in readme.splitlines() if not line.startswith(('![Compact overlay','*Actual renderer output')))
(out/'README.md').write_text(readme,encoding='utf8')
shutil.make_archive(str(root/'Relic Advisor'),'zip',root_dir=root,base_dir=out.name)
print('Folder bytes',sum(f.stat().st_size for f in out.rglob('*') if f.is_file()),'zip',Path('Relic Advisor.zip').stat().st_size)

# Explicit source allowlist. No generated runtime, data or private evidence.
with zipfile.ZipFile('Source candidate.zip','w',zipfile.ZIP_DEFLATED) as z:
    for name in ['README.md','NOTICES.md','BUILD.md','LICENSE','RUNTIME-TERMS.md','build.py','.gitignore','docs/overlay-preview.jpg','tests/smoke.py','tests/bootstrap.py','licenses/OpenSSL.txt','licenses/Tcl.txt','licenses/WFInfo-NOTICE.txt']:
        z.write(name)
    for name in 'Launcher.cs recognize.cs advisor.py app.py native.py detector.py geometry.py settings.py relic.py refresh.py header.json'.split():
        z.write(Path('src')/name)
