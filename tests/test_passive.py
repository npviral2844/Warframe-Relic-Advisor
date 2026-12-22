"""Passive-operation checks, static part: the application never touches the game's files or memory, never injects, hooks or
automates input. These are ALLOWLIST tests over the shipped Python and the recovered native sources: adding any new Win32
function, import, process launch or file write makes a test fail until a reviewer extends the list on purpose.
The dynamic part (what the whole test suite actually did, from Python's audit hooks) is tests/passive_audit.py.
Run: py -3.13 -I -B -m unittest discover -s tests"""
import ast, pathlib, re, sys, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = ROOT / "app"
NATIVE = ROOT / "src" / "native"

# Windows functions native.py may call, and why each is passive.
USER32 = {
    "GetForegroundWindow": "which window is in front (read-only query)",
    "GetWindowTextW": "that window's title, to recognise 'Warframe' (read-only)",
    "GetClientRect": "client size of that window (read-only)", "ClientToScreen": "client origin on the desktop (read-only)",
    "GetWindowRect": "geometry of OUR OWN overlay windows", "GetWindowLongW": "style of OUR OWN overlay windows",
    "GetLayeredWindowAttributes": "OUR OWN overlay", "SetLayeredWindowAttributes": "OUR OWN overlay (opacity, colour key)",
    "CreateWindowExW": "creates OUR OWN click-through, non-activating overlay windows", "DestroyWindow": "destroys OUR OWN overlay windows",
    "SetWindowPos": "positions OUR OWN overlay (topmost, no activate)", "SendMessageW": "STM_SETIMAGE on OUR OWN overlay window only (checked below)",
    "GetDC": "screen device context for pixel capture", "ReleaseDC": "releases it", "FillRect": "draws into OUR OWN bitmap", "DrawTextW": "draws into OUR OWN bitmap",
    "RegisterHotKey": "registers OUR shortcut with Windows (receives a key press; never sends one)", "UnregisterHotKey": "unregisters it",
    "GetMessageW": "waits for that hotkey message", "SetProcessDPIAware": "DPI awareness of THIS process",
    "SetProcessDpiAwarenessContext": "DPI awareness of THIS process",
    "GetDpiForSystem": "system DPI, to scale OUR window (read-only; called from relic.py)", "GetSystemMetrics": "screen size, to place OUR window (read-only; called from relic.py)"}
GDI32 = {k: "pixel capture or drawing into OUR OWN bitmaps" for k in
         "BitBlt CreateCompatibleBitmap CreateCompatibleDC CreateFontW CreateSolidBrush DeleteDC DeleteObject GetDIBits GetStockObject "
         "GetTextExtentPoint32W Polygon SelectObject SetBkMode SetStretchBltMode SetTextColor StretchBlt".split()}
# Never acceptable anywhere in the shipped sources, whatever the context.
FORBIDDEN = ("OpenProcess", "ReadProcessMemory", "WriteProcessMemory", "VirtualAllocEx", "VirtualProtectEx", "VirtualQueryEx", "CreateRemoteThread",
             "NtReadVirtualMemory", "NtWriteVirtualMemory", "DebugActiveProcess", "CreateToolhelp32Snapshot", "Module32", "Process32", "EnumProcessModules",
             "SetWindowsHookEx", "SetWinEventHook", "UnhookWindowsHookEx", "SendInput", "keybd_event", "mouse_event", "PostMessage", "PostThreadMessage",
             "SetForegroundWindow", "SetCursorPos", "SetCapture", "BlockInput", "AttachThreadInput", "LoadLibrary", "GetProcAddress", "WriteFile(",
             "pymem", "pyautogui", "pynput", "keyboard.", "win32process", "win32api", "win32gui", "frida", "detours", "MinHook")


def source(path):
    return pathlib.Path(path).read_text(encoding="utf-8-sig")


def code_only(text):
    """Python source with comments and docstrings removed, so words in prose do not count (and nothing hides in code)."""
    tree = ast.parse(text)
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr) \
                and isinstance(getattr(n.body[0], "value", None), ast.Constant) and isinstance(n.body[0].value.value, str):
            n.body[0].value.value = ""
    return ast.unparse(tree)


class PythonSources(unittest.TestCase):
    def test_native_py_uses_only_the_reviewed_win32_functions(self):
        src = code_only(source(APP / "native.py"))
        used_u = set(re.findall(r"\bu\.([A-Za-z]\w+)", src)); used_g = set(re.findall(r"\bg\.([A-Za-z]\w+)", src))
        self.assertEqual(used_u - set(USER32), set(), "new user32 function: review and extend USER32")
        self.assertEqual(used_g - set(GDI32), set(), "new gdi32 function: review and extend GDI32")
        self.assertEqual(set(re.findall(r"windll\.(\w+)", src)), {"user32", "gdi32"})        # no kernel32, ntdll, advapi32, psapi ...
        for p in sorted(APP.glob("*.py")):                                                  # other modules may only reach user32 through native.u, reviewed names only
            for name in re.findall(r"native\.[ug]\.([A-Za-z]\w+)", code_only(source(p))):
                self.assertIn(name, USER32, "%s calls native.u.%s" % (p.name, name))

    def test_only_native_py_loads_native_libraries_and_nothing_third_party_is_imported(self):
        local = {p.stem for p in APP.glob("*.py")}
        for p in sorted(APP.glob("*.py")):
            tree = ast.parse(source(p)); mods = set()
            for n in ast.walk(tree):
                if isinstance(n, ast.Import): mods |= {a.name.split(".")[0] for a in n.names}
                elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0: mods.add(n.module.split(".")[0])
            self.assertEqual(mods - set(sys.stdlib_module_names) - local, set(), p.name)
            self.assertEqual("ctypes" in mods, p.name == "native.py", p.name)
            self.assertFalse(mods & {"winreg", "_winreg", "mmap", "multiprocessing", "pickle", "marshal", "importlib", "imp", "webbrowser", "ftplib", "smtplib", "telnetlib"}, p.name)
            self.assertEqual("socket" in mods, p.name in ("providers.py", "refresh.py"), p.name)             # only to name timeouts/certificate errors
            self.assertEqual("subprocess" in mods, p.name == "relic.py", p.name)

    def test_no_injection_hook_input_or_memory_primitive_appears_anywhere(self):
        for p in sorted(APP.glob("*.py")):
            code = code_only(source(p))
            for word in FORBIDDEN:
                self.assertNotIn(word, code, "%s contains %s" % (p.name, word))

    def test_the_only_sendmessage_targets_the_overlay_window_the_app_created(self):
        tree = ast.parse(source(APP / "native.py"))
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "SendMessageW"]
        self.assertEqual(len(calls), 1)
        fn = next(f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and any(c in ast.walk(f) for c in calls))
        first = calls[0].args[0]
        self.assertIsInstance(first, ast.Name); self.assertEqual(first.id, "hwnd")
        assigned = [n for n in ast.walk(fn) if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "hwnd" for t in n.targets)]
        self.assertEqual(len(assigned), 1)
        self.assertIn("CreateWindowExW", ast.unparse(assigned[0].value))                              # hwnd comes from our own CreateWindowExW
        self.assertEqual(calls[0].args[1].value, 0x172)                                               # STM_SETIMAGE: sets the picture of our window

    def test_the_only_process_launches_are_the_ocr_helper_and_the_data_folder(self):
        tree = ast.parse(source(APP / "relic.py"))
        runs = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) in ("subprocess.run", "subprocess.Popen", "subprocess.call", "subprocess.check_output")]
        self.assertEqual(len(runs), 1)
        self.assertIn("recognize.exe", ast.unparse(runs[0].args[0]))
        for p in APP.glob("*.py"):
            code = code_only(source(p))
            for banned in ("os.system", "os.popen", "os.spawn", "os.exec", "Popen(", "eval(", "exec(", "__import__", "os.kill", "taskkill", "powershell", "cmd.exe"):
                self.assertNotIn(banned, code, "%s: %s" % (p.name, banned))
        self.assertEqual(code_only(source(APP / "relic.py")).count("os.startfile"), 0)                  # the lite app opens nothing

    def test_no_path_in_the_shipped_python_names_a_game_or_launcher_folder(self):
        for p in sorted(APP.glob("*.py")):
            if p.name == "paths.py":          # the write guard: it names game locations ONLY to refuse them (checked below)
                continue
            code = code_only(source(p)).lower()
            for word in ("steamapps", "program files", "warframe.exe", "ee.cfg", "ee.log", "\\cache.windows", "\\local\\warframe", "appdata\\local\\warframe"):
                self.assertNotIn(word, code, "%s mentions %s" % (p.name, word))

    def test_the_write_guard_names_game_locations_only_in_its_deny_lists(self):
        tree = ast.parse(source(APP / "paths.py"))
        deny = {}
        for n in tree.body:
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in ("GAME_FOLDER_NAMES", "GAME_MARKER_FILES"):
                deny[n.targets[0].id] = n
        self.assertEqual(sorted(deny), ["GAME_FOLDER_NAMES", "GAME_MARKER_FILES"])
        inside = {id(c) for d in deny.values() for c in ast.walk(d)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and not n.value.startswith("Where Relic") and any(
                    w in n.value.lower() for w in ("steamapps", "warframe", "ee.cfg", "cache.windows", "packages.bin", "digital extremes")):
                if id(n) not in inside and "game" not in n.value.lower() and "launcher" not in n.value.lower():
                    self.fail("paths.py mentions a game location outside its deny-lists: %r" % n.value)
        # the guard never opens, writes or deletes anything in a game-looking place: it only reads existence and file text of the export target
        code = code_only(source(APP / "paths.py"))
        for banned in ("write_text", "write_bytes", "unlink", "rmtree", "os.remove", "os.rename", "shutil"):
            self.assertNotIn(banned, code)

    def test_network_access_is_https_to_the_documented_public_hosts_only(self):
        hosts = set()
        for p in sorted(APP.glob("*.py")):
            for url in re.findall(r"https?://[^\s\"'{}]+", source(p)):
                hosts.add(url.split("/")[2].split(":")[0])
                self.assertTrue(url.startswith("https://") or "{" in url, "%s: %s" % (p.name, url))
        self.assertEqual(hosts - {"api.warframestat.us", "wfinfo.duckdns.org", "api.warframe.market", "content.warframe.com", "www.warframe.com", "api.warframe.com", "docs.warframestat.us", "raw.githubusercontent.com"}, set())   # the last: WFCD relic-id map (public JSON)

    def test_tls_verification_is_never_weakened(self):
        for p in sorted(APP.glob("*.py")):
            code = code_only(source(p))
            for word in ("_create_unverified_context", "CERT_NONE", "check_hostname = False", "check_hostname=False", "verify=False", "PYTHONHTTPSVERIFY"):
                self.assertNotIn(word, code, p.name)


class NativeSources(unittest.TestCase):
    def test_recognize_cs_only_reads_its_inputs_and_writes_nothing_but_stdout(self):
        src = source(NATIVE / "recognize.cs")
        self.assertNotIn("DllImport", src)
        for word in FORBIDDEN + ("File.Write", "File.Delete", "File.Create", "File.Move", "File.Copy", "File.Append", "Directory.", "Registry", "Process.Start", "WebClient", "HttpClient", "Socket", "FileStream("):
            self.assertNotIn(word, src, word)
        self.assertEqual(sorted(set(re.findall(r"File\.(\w+)", src))), ["ReadAllLines"])            # the catalog list, nothing else
        self.assertIn("new Bitmap(path)", src)                                                       # the one image it is handed

    def test_launcher_cs_starts_only_the_bundled_python_and_imports_one_function(self):
        src = source(NATIVE / "Launcher.cs")
        self.assertEqual(re.findall(r'DllImport\("([^"]+)"\)\]\s*static extern \w+ (\w+)', src), [("user32.dll", "DestroyIcon")])
        for word in FORBIDDEN + ("Registry", "WebClient", "HttpClient", "Socket", "File.Write", "File.Delete", "Directory.Delete", "Assembly.Load"):
            self.assertNotIn(word, src, word)
        self.assertEqual(len(re.findall(r"\.Start\(\)", src)), 1)
        self.assertIn('si.FileName=Path.Combine(runtime,"python.exe")', src)
        self.assertIn('-I -B -X utf8 app\\\\relic.py', src)

    def test_compiled_executables_contain_no_forbidden_api_names(self):
        names = [w for w in FORBIDDEN if w.isidentifier() or w.rstrip("(").isidentifier()]
        for exe in (APP / "recognize.exe", ROOT / "Relic Advisor.exe"):
            if not exe.exists(): continue          # the launcher exists only in a built package
            data = exe.read_bytes()
            for w in names:
                w = w.rstrip("(")
                if w in ("keyboard", "pymem", "frida", "detours", "MinHook", "win32api", "win32gui", "win32process"): continue
                self.assertNotIn(w.encode("ascii"), data, "%s contains %s" % (exe.name, w))
                self.assertNotIn(w.encode("utf-16-le"), data, "%s contains %s (UTF-16)" % (exe.name, w))
        # the only native import the launcher declares is DestroyIcon from user32 (managed metadata carries P/Invoke names as text)
        if (ROOT / "Relic Advisor.exe").exists(): self.assertIn(b"DestroyIcon", (ROOT / "Relic Advisor.exe").read_bytes())
        self.assertNotIn(b"DestroyIcon", (APP / "recognize.exe").read_bytes())

    def test_native_sources_match_their_recorded_hashes(self):
        import hashlib
        for line in (NATIVE / "SOURCES.sha256").read_text("ascii").splitlines():
            digest, name = line.split(" *", 1)
            self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest, name)


if __name__ == "__main__":
    unittest.main()
