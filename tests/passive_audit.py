"""Dynamic passive-operation audit: runs the WHOLE unit-test suite (including the real recognize.exe tests and the controller,
store, provider and UI tests) under Python audit hooks and reports what the code actually did:

  * every file opened for writing, created, renamed, deleted, copied      -> must all be inside this machine's TEMP folder
  * every process started                                                  -> only the bundled OCR helper
  * every network connection                                               -> only loopback (the tests' own HTTP server)
  * every native library loaded and every foreign symbol resolved          -> only user32/gdi32 symbols on the reviewed allowlist
  * os.startfile / os.system / winreg / ctypes remote-process style events -> none

    py -3.13 -I -B tests/passive_audit.py [evidence-file]

It never starts the game, the launcher or the tray, never installs a hook of its own into another process, and redirects the
profile folder to a scratch directory. Exit status 0 only if the suite passes AND every audit rule holds."""
import collections, os, pathlib, sys, tempfile, unittest

HERE = pathlib.Path(__file__).resolve().parent
SCRATCH = pathlib.Path(tempfile.mkdtemp(prefix="ra-audit-"))
os.environ["LOCALAPPDATA"] = str(SCRATCH / "localappdata")
os.environ["RELIC_ADVISOR_HOME"] = str(SCRATCH / "home")
os.makedirs(os.environ["LOCALAPPDATA"], exist_ok=True)
TEMP = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
sys.path.insert(0, str(HERE)); sys.dont_write_bytecode = True
import test_passive                         # the reviewed allowlists live in one place

ev = collections.defaultdict(set)
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


def norm(p):
    try:
        return os.path.normcase(os.path.realpath(os.fsdecode(p)))
    except (TypeError, ValueError):
        return None


APP_DIR = os.path.normcase(os.path.realpath(str(HERE.parent / "app"))) + os.sep
GAME_WORDS = ("steamapps", "\\warframe\\", "\\warframe", "ee.cfg", "cache.windows", "packages.bin", "digital extremes")   # no exemption for the word 'relic'


def from_app():
    """True when the event was triggered by code in the application folder (any frame of the call stack), as opposed to test
    scaffolding that builds fixtures or runs the compiler. Attribution makes the game-path rule strict for the app itself."""
    f = sys._getframe(2)
    while f is not None:
        if os.path.normcase(f.f_code.co_filename).startswith(APP_DIR):
            return True
        f = f.f_back
    return False


def hook(event, args):
    if event == "open":
        path, mode, flags = args
        p = norm(path) if isinstance(path, (str, bytes, os.PathLike)) else None
        if p is None:
            return
        wrote = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & WRITE_FLAGS)
        ev["write" if wrote else "read"].add(p)
        if from_app(): ev["app_write" if wrote else "app_read"].add(p)
    elif event in ("os.remove", "os.rmdir", "os.mkdir", "os.truncate", "os.chmod"):
        ev["write"].add(norm(args[0]))
        if from_app(): ev["app_write"].add(norm(args[0]))
    elif event in ("os.rename", "shutil.move"):                              # the source is removed, the destination created
        for a in args[:2]:
            if isinstance(a, (str, bytes, os.PathLike)): ev["write"].add(norm(a))
    elif event in ("shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.copytree"):   # the source is only read
        if len(args) > 1 and isinstance(args[1], (str, bytes, os.PathLike)): ev["write"].add(norm(args[1]))
        if len(args) > 1 and from_app() and isinstance(args[1], (str, bytes, os.PathLike)): ev["app_write"].add(norm(args[1]))
    elif event == "shutil.rmtree":
        ev["write"].add(norm(args[0]))
    elif event == "subprocess.Popen":
        exe, argv = args[0], args[1]
        if not exe:                                                         # Windows passes executable=None when argv[0] is the program
            exe = (argv[0] if isinstance(argv, (list, tuple)) else __import__("shlex").split(str(argv), posix=False)[0].strip(chr(34)))
        ev["process"].add(os.path.basename(os.fsdecode(exe)).lower())
        if from_app():
            toks = list(argv) if isinstance(argv, (list, tuple)) else [t.strip(chr(34)) for t in __import__("shlex").split(str(argv), posix=False)]
            ev["app_process"].add((norm(exe), tuple(norm(a) if (os.sep in str(a) or "/" in str(a)) else str(a) for a in toks[1:])))
    elif event == "socket.connect":
        ev["socket"].add(str(args[1][0]) if isinstance(args[1], tuple) else str(args[1]))
    elif event == "ctypes.dlopen":
        ev["dlopen"].add(str(args[0]).lower())
    elif event == "ctypes.dlsym":
        ev["dlsym"].add(str(args[1]))
    elif event == "winreg.OpenKey":
        ev["registry_open"].add((args[1], args[3] if len(args) > 3 else None))
    elif event in ("os.startfile", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "winreg.CreateKey", "winreg.SetValue",
                   "winreg.SetValueEx", "winreg.DeleteKey", "winreg.DeleteValue", "winreg.SaveKey", "winreg.LoadKey", "msvcrt.locking"):
        ev["forbidden"].add("%s %r" % (event, args[:1]))


def pretty(p):
    p = str(p)
    for real, label in ((TEMP, "%TEMP%"), (os.path.normcase(os.path.realpath(str(pathlib.Path.home()))), "%USERPROFILE%")):
        p = p.replace(real, label)
    return p


def main(out_file=None):
    sys.addaudithook(hook)
    suite = unittest.defaultTestLoader.discover(str(HERE), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=0, stream=open(os.devnull, "w")).run(suite)
    problems = []
    if not result.wasSuccessful():
        problems.append("unit tests failed: %d failures, %d errors" % (len(result.failures), len(result.errors)))
    devnull = norm(os.devnull)        # the runner's own silenced output stream
    outside = sorted(p for p in ev["write"] if p and p != devnull and not (p == TEMP or p.startswith(TEMP + os.sep)))
    if outside:
        problems.append("writes outside TEMP: " + "; ".join(pretty(p) for p in outside[:10]))
    game = sorted(p for p in ev["app_write"] | ev["app_read"] if p and any(w in p for w in GAME_WORDS))
    if game:
        problems.append("the application opened paths that look like game files: " + "; ".join(pretty(p) for p in game[:10]))
    app_outside = sorted(p for p in ev["app_write"] if p and p != devnull and not p.startswith(TEMP + os.sep))
    if app_outside:
        problems.append("the application wrote outside TEMP: " + "; ".join(pretty(p) for p in app_outside[:10]))
    helper = os.path.normcase(os.path.realpath(str(HERE.parent / "app" / "recognize.exe")))
    for exe, argv in sorted(ev["app_process"]):
        if exe != helper or len(argv) != 2 or not all(a.startswith(TEMP + os.sep) for a in argv):
            problems.append("the application started %s %s (only %s with two files in TEMP is allowed)" % (pretty(exe), [pretty(a) for a in argv], pretty(helper)))
    # Test scaffolding may start csc.exe (tests/test_build.py), cmd (mklink junction fixture) and python (start-up refusal test); the application itself only recognize.exe, checked above by call-stack attribution
    if ev["process"] - {"recognize.exe", "csc.exe", "cmd", "cmd.exe", "python.exe"}:
        problems.append("processes started: %s" % sorted(ev["process"]))
    nonlocal_hosts = sorted(h for h in ev["socket"] if not (h.startswith("127.") or h in ("::1", "localhost")))
    if nonlocal_hosts:
        problems.append("network connections beyond loopback: %s" % nonlocal_hosts)
    # GetLastError comes from the standard library's own `import ctypes` (it binds kernel32.GetLastError at import time), not from the app
    allowed_sym = set(test_passive.USER32) | set(test_passive.GDI32) | {"GetLastError"}
    odd_sym = sorted(ev["dlsym"] - allowed_sym)
    if odd_sym:
        problems.append("foreign symbols outside the allowlist: %s" % odd_sym)
    odd_lib = sorted(l for l in ev["dlopen"] if not any(l.endswith(x) or l == x for x in ("user32", "gdi32", "user32.dll", "gdi32.dll", "kernel32", "kernel32.dll")))
    odd_reg = sorted(k for k in ev["registry_open"] if not (isinstance(k[0], str) and k[0].lower().endswith("internet settings") and k[1] in (None, 0x20019)))   # urllib reads the proxy setting (read-only)
    if odd_reg:
        problems.append("registry keys opened: %s" % odd_reg)
    if odd_lib:
        problems.append("native libraries loaded: %s" % odd_lib)
    if ev["forbidden"]:
        problems.append("forbidden events: %s" % sorted(ev["forbidden"]))
    wdirs = collections.Counter(pretty(pathlib.Path(p).parent) for p in ev["write"] if p)
    for case, tb in (result.errors + result.failures)[:5]:
        problems.append("test problem: %s: %s" % (case.id(), tb.strip().splitlines()[-1]))
    lines = ["Relic Advisor dynamic passive-operation audit (Python audit hooks over the full unit-test suite)",
             "tests run: %d, failures: %d, errors: %d, skipped: %d" % (result.testsRun, len(result.failures), len(result.errors), len(result.skipped)),
             "files written/created/deleted/renamed: %d distinct paths in %d folders, all under %%TEMP%%: %s" % (len(ev["write"]), len(wdirs), "yes" if not outside else "NO"),
             "  folders: " + ", ".join("%s (%d)" % kv for kv in sorted(wdirs.items())[:12]) + (" ..." if len(wdirs) > 12 else ""),
             "processes started (all, incl. test scaffolding): %s" % (sorted(ev["process"]) or "none"),
             "processes started BY THE APPLICATION (full path and arguments): %s" % (sorted({"%s with %d file argument(s) under %%TEMP%%" % (pretty(e), sum(a.startswith(TEMP + os.sep) for a in av)) for e, av in ev["app_process"]}) or "none"),
             "paths written BY THE APPLICATION: %d (all under TEMP: %s); read: %d; looking like game files: %s" % (len(ev["app_write"]), "yes" if not app_outside else "NO", len(ev["app_read"]), game or "none"),
             "network peers: %s" % (sorted(ev["socket"]) or "none"),
             "native libraries loaded via ctypes: %s" % (sorted(ev["dlopen"]) or "none"),
             "foreign symbols resolved (%d): %s" % (len(ev["dlsym"]), ", ".join(sorted(ev["dlsym"]))),
             "registry keys opened (read-only, by urllib proxy discovery): %s" % (sorted(map(str, ev["registry_open"])) or "none"),
             "forbidden events (startfile/system/exec/registry writes): %s" % (sorted(ev["forbidden"]) or "none"),
             "RESULT: " + ("PASS" if not problems else "FAIL")] + ["  PROBLEM: " + p for p in problems]
    text = "\n".join(lines)
    print(text)
    if out_file:
        pathlib.Path(out_file).write_text(text + "\n", encoding="utf-8")
    return 0 if not problems else 1


if __name__ == "__main__":
    code = main(sys.argv[1] if len(sys.argv) > 1 else None)
    import shutil
    shutil.rmtree(SCRATCH, ignore_errors=True)
    sys.exit(code)
