# PyInstaller spec: StudentFlow.app (macOS) / StudentFlow\StudentFlow.exe (Windows). Run from the repo root:
#   cd frontend && npm run build && cd .. && uv run --project backend --with pyinstaller pyinstaller packaging/studentflow.spec
# Only the built frontend, config/ and samples/ go in; data/ and .env never do (packaging/check_bundle.py).
import os
import sys
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))  # noqa: F821 - set by PyInstaller
sys.path.insert(0, os.path.join(ROOT, "backend", "src"))
from studentflow import __version__  # noqa: E402

datas = [(os.path.join(ROOT, *src.split("/")), src) for src in ("frontend/dist", "config", "samples")]
binaries, hidden = [], collect_submodules("studentflow") + collect_submodules("uvicorn")
for pkg in ("pm4py", "duckdb", "keyring", "hdbcli"):
    d, b, h = collect_all(pkg)
    datas, binaries, hidden = datas + d, binaries + b, hidden + h

a = Analysis([os.path.join(SPECPATH, "launch.py")], pathex=[os.path.join(ROOT, "backend", "src")], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=["tkinter", "pytest", "IPython", "jupyter"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="StudentFlow", console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="StudentFlow", upx=False)
if sys.platform == "darwin":
    app = BUNDLE(coll, name="StudentFlow.app", bundle_identifier="de.studentflow.app", version=__version__,
                 info_plist={"CFBundleShortVersionString": __version__, "LSUIElement": False})
