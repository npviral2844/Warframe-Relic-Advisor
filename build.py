"""Reproducible offline build of Relic Advisor 2.x from THIS source tree. Windows x64 only.

    py -3.13 -I -B build.py --out <new empty folder>          build into <folder>/Relic Advisor and <folder>/Relic Advisor.zip
    py -3.13 -I -B build.py --verify-twice [--compare-exe a.exe b.exe ...]
                                                               build twice in scratch folders and compare the manifests
    py -3.13 -I -B build.py --record-toolchain                 (re)write build/toolchain.json from this machine (a reviewed act)

Inputs are only: src/native/*.cs (recovered, hash-pinned in src/native/SOURCES.sha256), app/*.py listed in APP_FILES,
app/header.json, licenses/, the project documents, the CPython 3.13 x64 install named in build/toolchain.json and the
.NET Framework 4 `csc.exe` named there. No network, no pip, no paid service, no registry or game access.

Determinism: every packaged file except the two native executables is byte-identical between builds (zip entries are sorted
and carry a fixed timestamp). csc (C# 5, .NET Framework 4.8) has no deterministic mode, so the executables embed a PE timestamp
and GUIDs that change on every compile; `normalized_sha256` zeroes exactly those fields and the build compares THAT hash. The
manifest records both the raw and the normalized hash. See BUILD.md for what this does and does not prove."""
import argparse, hashlib, json, os, re, shutil, struct, subprocess, sys, tempfile, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOOLCHAIN = ROOT / "build" / "toolchain.json"
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
APP_FILES = ("advisor.py catalog.py detector.py geometry.py intel.py native.py odds.py paths.py providers.py refresh.py relic.py "
             "settings.py store.py ui.py header.json recognize.exe").split()
PROJECT_DOCS = ("NOTICES.md", "LICENSE", "BUILD.md", "RUNTIME-TERMS.md", "README.md", "CHANGELOG.md")
RUNTIME_TOP = "python.exe python313.dll python3.dll LICENSE.txt".split()
RUNTIME_PYD = "_bz2 _ctypes _decimal _hashlib _lzma _queue _socket _ssl _tkinter select unicodedata pyexpat _uuid".split()
RUNTIME_DLL = "tcl86t tk86t libcrypto-3 libssl-3 libffi-8 zlib1".split()
LIB_EXCLUDE = {"site-packages", "ensurepip", "test", "tests", "idlelib", "venv", "turtledemo", "unittest", "pydoc_data", "__pycache__", "config-3.13"}
WINMD = ("Foundation", "Globalization", "Media", "Graphics", "Storage")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- PE normalisation (the only nondeterminism is csc's)
def _rva_to_offset(data, sections, rva):
    for va, vsize, raw in sections:
        if va <= rva < va + max(vsize, 1):
            return raw + rva - va
    raise ValueError("RVA outside every section")


def normalized_bytes(data):
    """Return a copy of a csc-built .NET PE with the fields that differ between identical compiles zeroed:
    COFF TimeDateStamp, the optional-header checksum, every 16-byte entry of the #GUID heap (module GUID) and the GUID inside
    the compiler-generated `<PrivateImplementationDetails>{...}` type name. Anything else that differs stays different."""
    b = bytearray(data)
    if b[:2] != b"MZ":
        raise ValueError("not a PE file")
    pe = struct.unpack_from("<I", b, 0x3C)[0]
    if b[pe:pe + 4] != b"PE\0\0":
        raise ValueError("bad PE signature")
    nsec, = struct.unpack_from("<H", b, pe + 6)
    opt_size, = struct.unpack_from("<H", b, pe + 20)
    struct.pack_into("<I", b, pe + 8, 0)                       # TimeDateStamp
    opt = pe + 24
    magic, = struct.unpack_from("<H", b, opt)
    if magic not in (0x10B, 0x20B):
        raise ValueError("unknown optional header")
    struct.pack_into("<I", b, opt + 64, 0)                      # CheckSum
    dd = opt + (96 if magic == 0x10B else 112)
    sec_at = opt + opt_size
    sections = []
    for i in range(nsec):
        s = sec_at + 40 * i
        vsize, va, rawsize, raw = struct.unpack_from("<IIII", b, s + 8)
        sections.append((va, vsize, raw))
    clr_rva, clr_size = struct.unpack_from("<II", b, dd + 14 * 8)
    if clr_rva:
        clr = _rva_to_offset(b, sections, clr_rva)
        md_rva, md_size = struct.unpack_from("<II", b, clr + 8)
        md = _rva_to_offset(b, sections, md_rva)
        if b[md:md + 4] != b"BSJB":
            raise ValueError("bad metadata root")
        vlen, = struct.unpack_from("<I", b, md + 12)
        p = md + 16 + vlen
        nstreams, = struct.unpack_from("<H", b, p + 2)
        p += 4
        for _ in range(nstreams):
            off, size = struct.unpack_from("<II", b, p)
            name_end = b.index(0, p + 8)
            name = bytes(b[p + 8:name_end]).decode("ascii")
            if name == "#GUID":
                b[md + off:md + off + size] = bytes(size)
            p = p + 8 + ((name_end - (p + 8) + 1 + 3) & ~3)
    pattern = re.compile(rb"<PrivateImplementationDetails>\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}")
    for m in pattern.finditer(bytes(b)):
        start = m.start() + len(b"<PrivateImplementationDetails>{")          # the 36-character GUID text only
        b[start:m.end() - 1] = b"0" * (m.end() - 1 - start)
    return bytes(b)


def normalized_sha256(path):
    return hashlib.sha256(normalized_bytes(Path(path).read_bytes())).hexdigest()


# ---------------------------------------------------------------- toolchain pinning
def toolchain_paths():
    py = Path(sys.base_prefix)
    fw = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319"
    win = Path(os.environ["WINDIR"]) / "System32" / "WinMetadata"
    return py, fw, win


def toolchain_files():
    """{label: path} of every external input whose bytes must match the pin."""
    py, fw, win = toolchain_paths()
    files = {"python/" + f: py / f for f in RUNTIME_TOP}
    files.update({"python/DLLs/" + f + ".pyd": py / "DLLs" / (f + ".pyd") for f in RUNTIME_PYD})
    files.update({"python/DLLs/" + f + ".dll": py / "DLLs" / (f + ".dll") for f in RUNTIME_DLL})
    files["dotnet/csc.exe"] = fw / "csc.exe"
    for n in ("System.Runtime.dll", "System.Runtime.WindowsRuntime.dll", "System.Drawing.dll", "System.Windows.Forms.dll", "System.Web.Extensions.dll"):
        files["dotnet/" + n] = fw / n
    files.update({"winmd/Windows.%s.winmd" % i: win / ("Windows.%s.winmd" % i) for i in WINMD})
    return files


def record_toolchain():
    files = {k: sha256(p) for k, p in sorted(toolchain_files().items())}
    csc = subprocess.run([str(toolchain_paths()[1] / "csc.exe"), "/help"], capture_output=True, text=True).stdout.splitlines()
    TOOLCHAIN.parent.mkdir(exist_ok=True)
    TOOLCHAIN.write_text(json.dumps({"python": "%d.%d.%d" % sys.version_info[:3], "python_64bit": sys.maxsize > 2 ** 32,
                                     "csc": next((l.strip() for l in csc if "Compiler version" in l), ""), "files": files},
                                    indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("wrote", TOOLCHAIN)


def check_toolchain():
    pin = json.loads(TOOLCHAIN.read_text(encoding="utf-8"))
    problems = []
    if "%d.%d.%d" % sys.version_info[:3] != pin["python"] or not sys.maxsize > 2 ** 32:
        problems.append("Python %s x64 required, running %d.%d.%d" % ((pin["python"],) + sys.version_info[:3]))
    for label, path in toolchain_files().items():
        want = pin["files"].get(label)
        if not path.exists():
            problems.append("missing " + label)
        elif sha256(path) != want:
            problems.append("hash differs from the pin: " + label)
    if problems:
        raise SystemExit("Toolchain does not match build/toolchain.json:\n  " + "\n  ".join(problems))
    return pin


def check_sources():
    for line in (ROOT / "src" / "native" / "SOURCES.sha256").read_text(encoding="ascii").splitlines():
        digest, name = line.split(" *", 1)
        if sha256(ROOT / name) != digest:
            raise SystemExit("native source does not match SOURCES.sha256: " + name)


# ---------------------------------------------------------------- build
def compile_cs(src, out, target, refs, extra=()):
    py, fw, win = toolchain_paths()
    subprocess.run([str(fw / "csc.exe"), "/nologo", "/platform:x64", "/optimize+", "/target:" + target, "/out:" + str(out),
                    *["/r:" + str(r) for r in refs], str(src), *extra], check=True)


def make_icon(path):
    """Original diamond mark, 32-bit Windows icon with an alpha mask (unchanged from v0.1.0)."""
    frames = []
    for size in (16, 32, 48, 64):
        pixels = bytearray()
        for y in range(size):
            for x in range(size):
                d = (abs(x + .5 - size / 2) + abs(y + .5 - size / 2)) * 2 / size
                pixels.extend(bytes.fromhex("00000000" if d >= 1 else "77cfffFF" if d >= .73 or d < .32 else "211710FF"))
        mask = bytes(4 * ((size + 31) // 32) * size)
        frames.append((size, struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(pixels), 0, 0, 0, 0) + pixels + mask))
    head = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    for size, data in frames:
        head += struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    Path(path).write_bytes(head + b"".join(f[1] for f in frames))


def zip_dir(zip_path, base, arc_root=None):
    """Deterministic zip: sorted names, fixed timestamp, fixed attributes."""
    names = sorted(str(p.relative_to(base)).replace("\\", "/") for p in Path(base).rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for n in names:
            zi = zipfile.ZipInfo((arc_root + "/" if arc_root else "") + n, FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, (Path(base) / n).read_bytes(), compresslevel=9)


def build(out_root):
    """Build into out_root (must not exist or be empty). Returns the manifest dict."""
    pin = check_toolchain()
    check_sources()
    out_root = Path(out_root)
    if out_root.exists() and any(out_root.iterdir()):
        raise SystemExit("Output folder is not empty: " + str(out_root))
    py, fw, win = toolchain_paths()
    pkg = out_root / "Relic Advisor"
    app, rt = pkg / "app", pkg / "runtime"
    for d in (app, rt / "DLLs"):
        d.mkdir(parents=True, exist_ok=True)
    work = out_root / "_native"
    work.mkdir()
    refs = ["System.Drawing.dll", "System.Web.Extensions.dll", fw / "System.Runtime.dll", fw / "System.Runtime.WindowsRuntime.dll"] + \
           [win / ("Windows.%s.winmd" % i) for i in WINMD]
    compile_cs(ROOT / "src/native/recognize.cs", work / "recognize.exe", "exe", refs)
    make_icon(work / "mark.ico")
    compile_cs(ROOT / "src/native/Launcher.cs", work / "Relic Advisor.exe", "winexe", ["System.Windows.Forms.dll", "System.Drawing.dll"],
               ["/win32icon:" + str(work / "mark.ico")])
    compiled = {}
    for src, dest in ((work / "recognize.exe", app / "recognize.exe"), (work / "Relic Advisor.exe", pkg / "Relic Advisor.exe")):
        raw = src.read_bytes()
        compiled[str(dest.relative_to(pkg)).replace("\\", "/")] = hashlib.sha256(raw).hexdigest()
        dest.write_bytes(normalized_bytes(raw))      # CANONICAL executable: csc's per-build timestamp, checksum and GUIDs zeroed, so the package is byte-identical on every build
    for f in APP_FILES:
        if f != "recognize.exe":
            shutil.copyfile(ROOT / "app" / f, app / f)
    for f in RUNTIME_TOP:
        shutil.copyfile(py / f, rt / f)
    for f in RUNTIME_PYD:
        shutil.copyfile(py / "DLLs" / (f + ".pyd"), rt / "DLLs" / (f + ".pyd"))
    for f in RUNTIME_DLL:
        shutil.copyfile(py / "DLLs" / (f + ".dll"), rt / "DLLs" / (f + ".dll"))
    for f in ("tcl8", "tcl8.6", "tk8.6"):
        shutil.copytree(py / "tcl" / f, rt / "tcl" / f, ignore=shutil.ignore_patterns("demos", "*.pyc", "__pycache__"))
    (rt / "python313._pth").write_text("python313.zip\nDLLs\n.\n..\\app\n", encoding="ascii", newline="\n")
    lib = []
    for folder, dirs, files in os.walk(py / "Lib"):
        dirs[:] = sorted(d for d in dirs if d not in LIB_EXCLUDE)
        lib += [Path(folder) / n for n in sorted(files) if n.endswith(".py")]
    with zipfile.ZipFile(rt / "python313.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in lib:
            zi = zipfile.ZipInfo(str(f.relative_to(py / "Lib")).replace("\\", "/"), FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, f.read_bytes(), compresslevel=9)
    shutil.copytree(ROOT / "licenses", pkg / "licenses")
    for f in PROJECT_DOCS:
        shutil.copyfile(ROOT / f, pkg / f)
    manifest = {"toolchain": {k: pin[k] for k in ("python", "csc")}, "native_sources": (ROOT / "src/native/SOURCES.sha256").read_text(encoding="ascii").splitlines(),
                "files": {}, "native": {}}
    for p in sorted(pkg.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(pkg)).replace("\\", "/")
            manifest["files"][rel] = sha256(p)
            if rel in compiled:
                manifest["native"][rel] = {"compiled_raw": compiled[rel], "shipped": sha256(p), "normalized": normalized_sha256(p)}
    shutil.rmtree(work)
    zip_dir(out_root / "Relic Advisor.zip", pkg, "Relic Advisor")
    manifest["zip_sha256"] = sha256(out_root / "Relic Advisor.zip")
    manifest["zip_bytes"] = (out_root / "Relic Advisor.zip").stat().st_size
    src_zip(out_root / "Relic Advisor source.zip")
    manifest["source_zip_sha256"] = sha256(out_root / "Relic Advisor source.zip")
    manifest["source_zip_bytes"] = (out_root / "Relic Advisor source.zip").stat().st_size
    (out_root / "MANIFEST.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


SOURCE_TOP = ("app", "src", "tests", "licenses", "legacy-v0.1.0", "build/toolchain.json")
SOURCE_FILES = ("build.py", "NOTICES.md", "LICENSE", "BUILD.md", "RUNTIME-TERMS.md", "README.md", "CHANGELOG.md")


def src_zip(zip_path):
    """The SOURCE distribution: everything needed to rebuild and test (sources, tests, fixtures, docs, toolchain pin), none of
    the prebuilt executables or runtime (build.py recreates them). Deterministic like the binary zip."""
    stage = Path(tempfile.mkdtemp(prefix="ra-src-"))
    try:
        for top in SOURCE_TOP:
            s = ROOT / top
            if s.is_dir():
                for p in sorted(s.rglob("*")):
                    if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".exe", ".pyc"):
                        d = stage / p.relative_to(ROOT); d.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(p, d)
            elif s.is_file():
                d = stage / top; d.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(s, d)
        for f in SOURCE_FILES:
            if (ROOT / f).is_file(): shutil.copyfile(ROOT / f, stage / f)
        zip_dir(zip_path, stage, "Relic Advisor source")
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def comparable(m):
    """Everything that must be identical between two builds. Since the executables are canonicalised (csc's timestamp,
    checksum and GUIDs zeroed), that is EVERYTHING: every packaged file and both zip hashes. Only the raw compiler output
    (which differs per compile by exactly those fields) is excluded; it is informational."""
    c = json.loads(json.dumps(m))
    for rel in c["native"]:
        c["native"][rel].pop("compiled_raw")
    return c


def verify_twice(compare_exes):
    tmp = Path(tempfile.mkdtemp(prefix="ra-build-"))
    try:
        a, b = build(tmp / "one"), build(tmp / "two")
        same = comparable(a) == comparable(b)
        print("build 1 vs build 2 (every packaged file, the binary zip and the source zip, byte-for-byte):", "IDENTICAL" if same else "DIFFERENT")
        if not same:
            for k in sorted(set(a["files"]) | set(b["files"])):
                if a["files"].get(k) != b["files"].get(k): print("  differs:", k)
            for k in ("zip_sha256", "source_zip_sha256"):
                if a[k] != b[k]: print("  differs:", k, a[k][:12], b[k][:12])
            return 1
        print("  binary zip %s (%d bytes) | source zip %s (%d bytes)" % (a["zip_sha256"], a["zip_bytes"], a["source_zip_sha256"], a["source_zip_bytes"]))
        for rel, v in a["native"].items():
            print("  %-22s compiler output build1 %s build2 %s (differ by timestamp/checksum/GUIDs only) | shipped canonical %s" % (rel, v["compiled_raw"][:12], b["native"][rel]["compiled_raw"][:12], v["shipped"][:12]))
        rc = 0
        for exe in compare_exes:
            n = normalized_sha256(exe)
            hit = [rel for rel, v in a["native"].items() if v["normalized"] == n]
            print("  compare %s -> %s" % (exe, ("matches " + hit[0]) if hit else "NO MATCH")); rc |= 0 if hit else 1
        return rc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out"); ap.add_argument("--verify-twice", action="store_true"); ap.add_argument("--record-toolchain", action="store_true")
    ap.add_argument("--compare-exe", nargs="*", default=[])
    a = ap.parse_args()
    if a.record_toolchain:
        record_toolchain()
    elif a.verify_twice:
        sys.exit(verify_twice(a.compare_exe))
    elif a.out:
        m = build(a.out)
        print("built", a.out, "| files", len(m["files"]), "| zip", m["zip_bytes"], "bytes", m["zip_sha256"][:16])
    else:
        ap.print_help()
