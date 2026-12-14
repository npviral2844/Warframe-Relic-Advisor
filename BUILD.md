# Build from source

Use Windows x64, standard CPython 3.13 x64 with Tcl/Tk, .NET Framework 4.8 Framework64 csc, and System32 WinMetadata. Verified build toolchain: Python 3.13.17. No pip dependencies or paid services.

From a fresh extraction of this source archive:

    py -3.13 -B tests/smoke.py
    py -3.13 -B tests/bootstrap.py
    py -3.13 -B build.py

The build refuses an existing Relic Advisor output directory. It compiles the tray host and Windows OCR helper, generates an original icon and packages a private interpreter. Outputs are Relic Advisor.zip, the Relic Advisor folder and Source candidate.zip. The build is offline and requires no data snapshots. First run requires an internet connection to fetch public reward and pricing data.

The original project code is MIT. Third-party components and documentation imagery have separate terms (NOTICES.md). The package relies on the system-installed current Visual C++ v14 x64 runtime rather than copying the two standalone Microsoft runtime DLLs. No runtime installer is bundled. Read RUNTIME-TERMS.md and the included Python Windows binary license in runtime/LICENSE.txt before use or redistribution.

The synthetic smoke and bootstrap tests do not establish OCR accuracy. Actual saved-frame and native-window validation evidence is private; supported limitations are in README.md.
