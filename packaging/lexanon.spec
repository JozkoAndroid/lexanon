# PyInstaller spec: Lexanon as one folder (fast start; the installer compresses it).
#   python -m PyInstaller packaging/lexanon.spec --noconfirm --clean
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent  # noqa: F821  (SPECPATH is set by PyInstaller)

datas = [
    (str(ROOT / "lexanon" / "ui"), "lexanon/ui"),              # window + fonts used in output files
    (str(ROOT / "models" / "ner"), "models/ner"),              # name recognition model (ONNX)
    (str(ROOT / "vendor" / "tessdata"), "tessdata"),           # OCR data, accurate
    (str(ROOT / "vendor" / "tessdata_fast"), "tessdata_fast"), # OCR data, fast (must sit next to tessdata)
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "THIRD_PARTY.md"), "."),
]
for need in ("models/ner/model.onnx", "vendor/tessdata/slk.traineddata", "vendor/tessdata_fast/slk.traineddata"):
    if not (ROOT / need).exists():
        raise SystemExit(f"missing {need}: run packaging/export_model.py and packaging/fetch_tessdata.py first")

datas += collect_data_files("webview")          # WebView2 loader DLLs and the JS bridge
binaries = collect_dynamic_libs("pillow_heif")  # libheif for iPhone photos

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "run_lexanon.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["webview.platforms.edgechromium", "webview.platforms.winforms", "clr", "pillow_heif"],
    excludes=["tkinter", "torch", "transformers", "matplotlib", "IPython", "pytest", "webview.platforms.qt",
              "webview.platforms.gtk", "webview.platforms.cocoa", "webview.platforms.android"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Lexanon",
    console=False,
    upx=False,
    # icon: none yet (waiting for the owner's decision on an app icon)
)
coll = COLLECT(exe, a.binaries, a.datas, name="Lexanon", upx=False)  # noqa: F821
