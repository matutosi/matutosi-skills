"""組み立て・書く字の選び方に使う公開データを，作業フォルダの data/ext/ に取ってくる (同梱しない)．
python -I fetch_data.py [--ids] [--strokes] [--freq]   (何も付けなければ 3 つとも)

- --ids     cjkvi-ids の ids.txt (漢字の部品の分け方．CHISE 由来．GPL v2)
            https://github.com/cjkvi/cjkvi-ids
- --strokes Unicode の Unihan データベースの Unihan_IRGSources.txt (総画数 kTotalStrokes．Unicode の利用条件)
            https://www.unicode.org/Public/UCD/latest/ucd/Unihan.zip
- --freq    KANJIDIC2 (新聞での使用頻度の順位 <freq>．EDRDG．CC BY-SA 4.0)
            http://www.edrdg.org/kanjidic/kanjidic2.xml.gz
どれも作業フォルダの中で使うだけで，作ったフォントには含まれない．
"""
import argparse
import gzip
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
EXT = K.DATA / "ext"
URLS = {
    "ids": "https://raw.githubusercontent.com/cjkvi/cjkvi-ids/master/ids.txt",
    "strokes": "https://www.unicode.org/Public/UCD/latest/ucd/Unihan.zip",
    "freq": "http://www.edrdg.org/kanjidic/kanjidic2.xml.gz",
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "handwriting-font/0.2"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def main():
    ap = argparse.ArgumentParser()
    for k in URLS:
        ap.add_argument(f"--{k}", action="store_true")
    a = ap.parse_args()
    want = [k for k in URLS if getattr(a, k)] or list(URLS)
    EXT.mkdir(parents=True, exist_ok=True)
    for k in want:
        print(f"{k}: {URLS[k]}")
        data = get(URLS[k])
        if k == "ids":
            (EXT / "ids.txt").write_bytes(data)
        elif k == "strokes":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                (EXT / "Unihan_IRGSources.txt").write_bytes(z.read("Unihan_IRGSources.txt"))
        else:
            (EXT / "kanjidic2.xml").write_bytes(gzip.decompress(data))
    for p in sorted(EXT.iterdir()):
        print(f"  {p.name}  {p.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
