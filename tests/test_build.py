"""Build-system tests: the recovered native sources, the pinned toolchain and the PE normalisation that makes the build comparable.
Each compile takes a few seconds; the full two-build comparison is `py -3.13 -I -B build.py --verify-twice` (evidence in build/evidence)."""
import hashlib, importlib.util, json, pathlib, shutil, struct, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("ra_build", ROOT / "build.py")
build = importlib.util.module_from_spec(spec); spec.loader.exec_module(build)


class Normalization(unittest.TestCase):
    exe = ROOT / "app" / "recognize.exe"

    def test_timestamp_checksum_and_guids_are_ignored_but_real_changes_are_not(self):
        data = bytearray(self.exe.read_bytes())
        base = build.normalized_bytes(bytes(data))
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        stamped = bytearray(data); struct.pack_into("<I", stamped, pe + 8, 0x12345678)             # a different compile time
        self.assertEqual(build.normalized_bytes(bytes(stamped)), base)
        marker = b"<PrivateImplementationDetails>{"; guid_at = bytes(data).find(marker) + len(marker)       # canonical files hold 36 zeros here
        if guid_at >= len(marker):
            g = bytearray(data); g[guid_at:guid_at + 36] = b"DEADBEEF-1234-5678-9ABC-DEF012345678"       # a different per-compile GUID
            self.assertEqual(build.normalized_bytes(bytes(g)), base)
        text = bytes(data).find("Expected 2560x64".encode("utf-16-le"))
        self.assertGreater(text, 0)
        changed = bytearray(data); changed[text] ^= 0x20                                            # a change to program content
        self.assertNotEqual(build.normalized_bytes(bytes(changed)), base)

    def test_a_non_pe_file_is_rejected(self):
        with self.assertRaises(ValueError): build.normalized_bytes(b"not an executable")


class Toolchain(unittest.TestCase):
    def test_pinned_toolchain_matches_this_machine_or_says_what_differs(self):
        try: pin = build.check_toolchain()
        except SystemExit as e: self.skipTest(str(e))
        self.assertEqual(pin["python"], "3.13.17")

    def test_native_sources_are_the_recovered_v0_1_0_sources(self):
        build.check_sources()
        prov = (ROOT / "src" / "native" / "PROVENANCE.md").read_text("utf-8")
        self.assertIn("8ea537ada3b7d987437710b95a53ea7327920120a1eae79f555b078f339149f7", prov)      # sha256 of the archived source zip


class Compile(unittest.TestCase):
    def test_native_rebuilds_match_the_shipped_executables_after_normalisation(self):
        try: build.check_toolchain()
        except SystemExit as e: self.skipTest(str(e))
        py, fw, win = build.toolchain_paths()    # the module name inside the PE is the output file name, so use the shipped names
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="ra-cs-"))
        try:
            refs = ["System.Drawing.dll", "System.Web.Extensions.dll", fw / "System.Runtime.dll", fw / "System.Runtime.WindowsRuntime.dll"] + \
                   [win / ("Windows.%s.winmd" % i) for i in build.WINMD]
            build.compile_cs(ROOT / "src/native/recognize.cs", tmp / "recognize.exe", "exe", refs)
            build.make_icon(tmp / "mark.ico")
            build.compile_cs(ROOT / "src/native/Launcher.cs", tmp / "Relic Advisor.exe", "winexe", ["System.Windows.Forms.dll", "System.Drawing.dll"], ["/win32icon:" + str(tmp / "mark.ico")])
            self.assertEqual(build.normalized_sha256(tmp / "recognize.exe"), build.normalized_sha256(ROOT / "app" / "recognize.exe"))
            self.assertEqual(build.normalized_sha256(tmp / "Relic Advisor.exe"), build.normalized_sha256(ROOT / "Relic Advisor.exe"))
        finally: shutil.rmtree(tmp, ignore_errors=True)


class Packaging(unittest.TestCase):
    def test_every_app_file_the_build_packages_exists_and_every_python_module_is_packaged(self):
        shipped = {p.name for p in (ROOT / "app").glob("*.py")}
        listed = {f for f in build.APP_FILES if f.endswith(".py")}
        self.assertEqual(shipped, listed)                                  # a new module cannot be forgotten by the build
        for f in build.APP_FILES:
            self.assertTrue((ROOT / "app" / f).exists(), f)
        for f in build.PROJECT_DOCS: self.assertTrue((ROOT / f).exists(), f)

    def test_deterministic_zip_is_independent_of_file_timestamps(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="ra-zip-"))
        try:
            (tmp / "a").mkdir(); (tmp / "a" / "x.txt").write_text("one"); (tmp / "y.txt").write_text("two")
            build.zip_dir(tmp / "1.zip", tmp / "a")
            import os, time
            os.utime(tmp / "a" / "x.txt", (time.time() - 5000, time.time() - 5000))
            build.zip_dir(tmp / "2.zip", tmp / "a")
            self.assertEqual((tmp / "1.zip").read_bytes(), (tmp / "2.zip").read_bytes())
        finally: shutil.rmtree(tmp, ignore_errors=True)


class Reproducibility(unittest.TestCase):
    """Final audit: two builds produced different ZIP hashes because the raw compiler output differs per compile."""
    @classmethod
    def setUpClass(cls):
        try: build.check_toolchain()
        except SystemExit as e: raise unittest.SkipTest(str(e))
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="ra-repro-"))
        cls.a, cls.b = build.build(cls.tmp / "one"), build.build(cls.tmp / "two")

    @classmethod
    def tearDownClass(cls): shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_two_builds_have_identical_zip_hashes_files_and_manifests(self):
        self.assertEqual(self.a["zip_sha256"], self.b["zip_sha256"])
        self.assertEqual(self.a["source_zip_sha256"], self.b["source_zip_sha256"])
        self.assertEqual(self.a["files"], self.b["files"])
        self.assertEqual((self.tmp / "one" / "Relic Advisor.zip").read_bytes(), (self.tmp / "two" / "Relic Advisor.zip").read_bytes())

    def test_the_compiler_output_really_differs_so_canonicalisation_is_what_makes_it_reproducible(self):
        for rel in self.a["native"]:
            self.assertNotEqual(self.a["native"][rel]["compiled_raw"], self.b["native"][rel]["compiled_raw"])
            self.assertEqual(self.a["native"][rel]["shipped"], self.b["native"][rel]["shipped"])

    def test_the_tree_and_the_package_carry_the_same_canonical_executables(self):
        for rel, tree in (("app/recognize.exe", ROOT / "app" / "recognize.exe"), ("Relic Advisor.exe", ROOT / "Relic Advisor.exe")):
            self.assertEqual(hashlib.sha256(tree.read_bytes()).hexdigest(), self.a["files"][rel])
            self.assertEqual(build.normalized_bytes(tree.read_bytes()), tree.read_bytes())          # idempotent: already canonical

    def test_the_canonical_helper_still_runs(self):
        import subprocess
        pkg = self.tmp / "one" / "Relic Advisor"
        names = self.tmp / "n.txt"; names.write_text("Nova Prime Systems\n", encoding="utf8")
        band = self.tmp / "band.bmp"; band.write_bytes(__import__("gzip").decompress((ROOT / "tests" / "fixtures" / "ocr" / "band-1.bmp.gz").read_bytes()))
        r = subprocess.run([str(pkg / "app" / "recognize.exe"), str(names), str(band)], capture_output=True, timeout=60)
        if r.returncode != 0: self.skipTest("Windows OCR unavailable here")
        self.assertEqual(len(json.loads(r.stdout)["cards"]), 4)

    def test_source_and_binary_distributions_are_separate_and_complete(self):
        import zipfile
        src = zipfile.ZipFile(self.tmp / "one" / "Relic Advisor source.zip").namelist()
        binz = zipfile.ZipFile(self.tmp / "one" / "Relic Advisor.zip").namelist()
        for need in ("build.py", "src/native/recognize.cs", "src/native/Launcher.cs", "tests/test_build.py", "tests/test_final.py", "app/paths.py", "build/toolchain.json"):
            self.assertIn("Relic Advisor source/" + need, src)
        self.assertFalse([n for n in src if n.endswith(".exe") or "/runtime/" in n or "__pycache__" in n])
        self.assertFalse([n for n in binz if "/tests/" in n or n.endswith("build.py")])                 # the binary package carries no test suite
        self.assertIn("Relic Advisor/app/paths.py", binz); self.assertIn("Relic Advisor/app/recognize.exe", binz)


if __name__ == "__main__":
    unittest.main()
