"""Regenerate tests/fixtures/ocr/*.bmp.gz (deterministic: gzip mtime 0). Windows only: runs make_ocr_fixtures.ps1.
    py -3.13 -I -B tests/fixtures/make_ocr_fixtures.py"""
import gzip, pathlib, subprocess, sys, tempfile
here = pathlib.Path(__file__).resolve().parent
out = here / "ocr"
out.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(["powershell", "-NoProfile", "-File", str(here / "make_ocr_fixtures.ps1"), "-Out", tmp], check=True)
    for f in sorted(pathlib.Path(tmp).glob("*.bmp")):
        with gzip.GzipFile(out / (f.name + ".gz"), "wb", 9, mtime=0) as z:
            z.write(f.read_bytes())
        print("wrote", f.name)
