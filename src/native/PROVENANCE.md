# Provenance of src/native

`Launcher.cs` (tray host) and `recognize.cs` (Windows.Media.Ocr helper) are the sources of the v0.1.0 release, recovered on
2026-12-22 from the v0.1.0 release source archive:

    assets-Relic-Advisor-v0.1.0-source.zip
    sha256 8ea537ada3b7d987437710b95a53ea7327920120a1eae79f555b078f339149f7

The two files are byte-identical to the archive members `src/Launcher.cs` and `src/recognize.cs` (hashes in SOURCES.sha256,
verified by `build.py` before every build). The same archive holds the v0.1.0 `build.py`, `tests/smoke.py` and
`tests/bootstrap.py`; they are kept unchanged under `legacy-v0.1.0/` for history only: they target the v0.1 module layout
(`advisor.rank`, `refresh.MAX_AGE`) and cannot build or test 2.x. The 2.x build is `build.py` in the project root.

What this proves: the sources in this folder compile (with the pinned toolchain) to executables whose normalised hashes equal
both the executables shipped in this candidate and the ones inside the archived v0.1.0 release package. What it does not:
that the archive itself is the publisher's authentic release (local provenance, not signed), or that the code is free of defects.

Native contract (unchanged from v0.1.0, enforced by `relic.parse_helper`): `recognize.exe catalog.txt band.bmp` prints one JSON
line with exactly FOUR slot records (`slot` 1..4, `raw`, `label`, `item`, `quantity`), blank slots included. A 2560x64 band is
required; `geometry.band()` places the n detected cards in slots 1..n.
