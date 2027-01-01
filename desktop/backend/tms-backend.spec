# -*- mode: python ; coding: utf-8 -*-
# Packages the TMS server (api/ and optimizer/) into one folder that runs with no Python installed.
# The desktop app ships that folder beside its window (see desktop/package.json, "extraResources").
#
#   pip install -r api/requirements.txt ./optimizer pyinstaller
#   pyinstaller desktop/backend/tms-backend.spec --noconfirm --distpath desktop/build/backend-dist --workpath desktop/build/backend-work
#
# The result is desktop/build/backend-dist/tms-backend/ with the program tms-backend (tms-backend.exe on Windows).
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]
API = ROOT / "api"
WORK = Path(workpath)  # noqa: F821  (set by PyInstaller)
sys.path[:0] = [str(API), str(ROOT / "optimizer")]

# The what-if lab reuses saved results only while the simulator's code is unchanged, and tells by a fingerprint of
# the source files. A packaged app has no source files, so the fingerprint is written here, at build time.
os.environ.setdefault("TMS_AUTOSTART", "0")
from app.lab.jobs import source_hash  # noqa: E402

WORK.mkdir(parents=True, exist_ok=True)
(WORK / "source.hash").write_text(source_hash())

datas = [
    (str(API / "app" / "data"), "app/data"),  # the highway graph and city positions
    (str(API / "app" / "lab" / "examples"), "app/lab/examples"),  # saved what-if examples
    (str(WORK / "source.hash"), "app/lab"),
]
datas += collect_data_files("highspy") + collect_data_files("zipcodes")
# The solvers bring their own compiled libraries. OR-Tools loads its Windows ones by path from ortools/.libs,
# which an import scan does not see, so they are gathered by folder.
binaries = collect_dynamic_libs("ortools") + collect_dynamic_libs("highspy")
hiddenimports = (
    collect_submodules("app") + collect_submodules("tms_optimizer") + collect_submodules("uvicorn")
    + ["ortools.constraint_solver.pywrapcp", "ortools.constraint_solver.routing_enums_pb2", "ortools.constraint_solver.routing_parameters_pb2"]
)

a = Analysis(
    [str(Path(SPECPATH) / "entry.py")],
    pathex=[str(API), str(ROOT / "optimizer")],  # the optimizer by folder too: an editable install hides its modules from the scan
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # Not used by the desktop app: PostgreSQL (it keeps its data in SQLite), pandas (only OR-Tools' other solvers
    # want it), and the test and notebook tools that happen to be installed beside the code.
    excludes=["psycopg", "psycopg_binary", "psycopg_pool", "pandas", "scipy", "matplotlib", "tkinter", "pytest", "IPython", "setuptools", "pip"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    # Text is UTF-8 whatever the computer's own encoding is (on Windows it is otherwise a legacy code page, and a
    # carrier or city name with an accent could then stop a file being read or a log line being written).
    [("X utf8", None, "OPTION")],
    exclude_binaries=True,
    name="tms-backend",
    console=True,  # it has no window of its own; the app starts it hidden and keeps what it prints as the log
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="tms-backend")
