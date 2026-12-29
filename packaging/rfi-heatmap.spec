# PyInstaller spec shared by the Windows and AppImage builds.
import glob
import os
import sys

ROOT = os.path.dirname(SPECPATH)
PREFIX = sys.prefix
WIN = sys.platform == "win32"
LIB = os.path.join(PREFIX, "Library") if WIN else PREFIX

modules = glob.glob(os.path.join(LIB, "lib", "SoapySDR", "modules*", "*.dll" if WIN else "*.so"))
if len(modules) < 4:
    raise SystemExit(f"SoapySDR driver modules not found under {LIB}: {modules}")
binaries = [(m, "soapy-modules") for m in modules]
for tool in ("hackrf_sweep", "hackrf_info"):
    exe = os.path.join(LIB, "bin", tool + (".exe" if WIN else ""))
    if not os.path.exists(exe):
        raise SystemExit(f"missing {exe}")
    binaries.append((exe, "."))

a = Analysis(
    [os.path.join(ROOT, "packaging", "launcher.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=[(os.path.join(ROOT, "rfi_heatmap", "static"), "rfi_heatmap/static"),
           (os.path.join(ROOT, "config.example.yaml"), "."),
           (os.path.join(ROOT, "LICENSE"), "."),
           (os.path.join(ROOT, "packaging", "THIRD-PARTY.md"), ".")],
    hiddenimports=["SoapySDR", "_SoapySDR"],
    excludes=["tkinter", "matplotlib", "PIL", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="rfi-heatmap", console=True, upx=False,
          icon=os.path.join(ROOT, "packaging", "windows", "rfi-heatmap.ico") if WIN else None)
coll = COLLECT(exe, a.binaries, a.datas, name="rfi-heatmap", upx=False)
