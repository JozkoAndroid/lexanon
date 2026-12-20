"""Downloads the OCR language data Lexanon was tested with (Tesseract tessdata 4.1.0, Apache-2.0) and checks
every file against its SHA-256. Used by the build; run it once locally too:  python packaging/fetch_tessdata.py
"""
import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "vendor"
TAG = "4.1.0"
FILES = {
    # best models: accurate, used for the document itself
    ("tessdata_best", "tessdata", "slk"): "3553e335f64408412c8741fec19e443b5fda81d88abe59aa1401cba4e8825bed",
    ("tessdata_best", "tessdata", "ces"): "d821773116d3c4e0360ea750066436c60ae45af02c39da3a840a543d761b3f41",
    ("tessdata_best", "tessdata", "deu"): "8407331d6aa0229dc927685c01a7938fc5a641d1a9524f74838cdac599f0d06e",
    ("tessdata_best", "tessdata", "eng"): "8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba",
    # fast models: orientation probe and the second reading of every saved scan
    ("tessdata_fast", "tessdata_fast", "slk"): "fbcc400a9c74c6a13d922fcb1211b655d1b165387b675ed75cd2dbd756b974a5",
    ("tessdata_fast", "tessdata_fast", "ces"): "934bcaf97ef3348413263331131c9fa7f55f30db333c711929c124fb635f7e1b",
    ("tessdata_fast", "tessdata_fast", "deu"): "19d219bbb6672c869d20a9636c6816a81eb9a71796cb93ebe0cb1530e2cdb22d",
    ("tessdata_fast", "tessdata_fast", "eng"): "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
}


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    for (repo, folder, lang), want in FILES.items():
        dest = ROOT / folder / f"{lang}.traineddata"
        if dest.exists() and sha256(dest) == want:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://raw.githubusercontent.com/tesseract-ocr/{repo}/{TAG}/{lang}.traineddata"
        print("download", url)
        with urllib.request.urlopen(url, timeout=120) as r:
            dest.write_bytes(r.read())
        if sha256(dest) != want:
            dest.unlink()
            print(f"hash mismatch: {url}", file=sys.stderr)
            return 1
    print("tessdata ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
