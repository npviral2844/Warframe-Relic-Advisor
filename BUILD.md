# Build from source

Windows x64, the CPython and .NET Framework `csc.exe` pinned in `build/toolchain.json`. No pip packages, no network.

    py -3.13 -I -B -m unittest discover -s tests          # set LOCALAPPDATA to a scratch folder first
    py -3.13 -I -B tests\passive_audit.py                  # the tests under audit hooks
    py -3.13 -I -B build.py --out D:\Temp\ra-build         # build into an empty folder
