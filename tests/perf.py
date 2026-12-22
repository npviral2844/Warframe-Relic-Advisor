"""Startup time, idle CPU/RAM and transfer sizes. Uses a temporary data folder seeded from a cache copy.
py -3.13 -B tests\\perf.py <app-dir> <python.exe> <cache.json> [--old]      (--old: LOCALAPPDATA redirect for the v0.1 layout)"""
import os, pathlib, shutil, subprocess, sys, tempfile, threading, time
appdir, py, cache = map(pathlib.Path, sys.argv[1:4]); old = '--old' in sys.argv
home = pathlib.Path(tempfile.mkdtemp())
env = dict(os.environ)
if old:
    data = home / 'Relic Advisor'; data.mkdir(); env['LOCALAPPDATA'] = str(home)
else:
    data = home; env['RELIC_ADVISOR_HOME'] = str(home)
shutil.copy2(cache, data / 'cache.json')
t0 = time.perf_counter()
p = subprocess.Popen([str(py), '-I', '-B', '-X', 'utf8', str(appdir / 'app' / 'relic.py')], cwd=appdir, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
first = {}
def reader():
    for line in p.stdout:
        first.setdefault('line', (time.perf_counter() - t0, line.strip()))
threading.Thread(target=reader, daemon=True).start()
while 'line' not in first and time.perf_counter() - t0 < 30: time.sleep(0.02)
print('startup to first status line: %.2f s  [%s]' % first.get('line', (-1, 'none')))
import ctypes as C
from ctypes import wintypes as T
class PMC(C.Structure):
    _fields_ = [('cb', T.DWORD), ('PageFaultCount', T.DWORD), ('PeakWorkingSetSize', C.c_size_t), ('WorkingSetSize', C.c_size_t), ('QuotaPeakPagedPoolUsage', C.c_size_t), ('QuotaPagedPoolUsage', C.c_size_t), ('QuotaPeakNonPagedPoolUsage', C.c_size_t), ('QuotaNonPagedPoolUsage', C.c_size_t), ('PagefileUsage', C.c_size_t), ('PeakPagefileUsage', C.c_size_t)]
def mem(pid):
    h = C.windll.kernel32.OpenProcess(0x1010, False, pid); m = PMC(); m.cb = C.sizeof(m)
    C.windll.psapi.GetProcessMemoryInfo(h, C.byref(m), m.cb); C.windll.kernel32.CloseHandle(h)
    return m.WorkingSetSize / 2**20, m.PagefileUsage / 2**20
def cpu(pid):
    h = C.windll.kernel32.OpenProcess(0x1000, False, pid); a = [T.FILETIME() for _ in range(4)]
    C.windll.kernel32.GetProcessTimes(h, *[C.byref(x) for x in a]); C.windll.kernel32.CloseHandle(h)
    f = lambda x: ((x.dwHighDateTime << 32) | x.dwLowDateTime) / 1e7
    return f(a[2]) + f(a[3])
def phase(label, wait, span):
    time.sleep(wait); c0 = cpu(p.pid); w0 = time.perf_counter(); time.sleep(span)
    pct = (cpu(p.pid) - c0) / (time.perf_counter() - w0) / (os.cpu_count() or 1) * 100
    ws, pf = mem(p.pid); print('%-34s CPU %.2f%% of machine  RAM working set %.1f MB, private %.1f MB' % (label, pct, ws, pf))
phase('after start + data refresh (0-15 s)', 0, 15)
phase('idle, window hidden in tray', 20, 20)
if not old:
    p.stdin.write('last\n'); p.stdin.flush()
    phase('idle, main window open', 3, 15)
p.stdin.write('exit\n'); p.stdin.flush()
try: p.wait(8)
except subprocess.TimeoutExpired: p.kill()
print('files created:', sorted(x.name for x in data.iterdir()))
