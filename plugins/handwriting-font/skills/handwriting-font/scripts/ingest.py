"""書いたテンプレート (スキャンか，ペンで書いた PDF) を取り込み，フォントまで作り直す．
python -I ingest.py --stage <段> --scan <PDF か画像フォルダ> [--name MyHand] [--move] [--skip-unwritten]
                    [--no-compose] [--no-polish] [--no-align] [--raster]

順に行うこと:
1. スキャンを作業フォルダの scans/ に写す (scans/<段>.pdf か scans/<段>/)．--move なら元を消す (受け渡しの置き場を片づける)．
2. extract_cells.py で 1 字ずつ切り出す (ペンで書いた PDF は線のデータから)．
   --skip-unwritten なら，この段で書かなかった字を不要 (data/skip.txt) にする．
3. compose.py で組み立て直す (書いた字は部品の出どころにもなる)．部品のデータ (data/ext/ids.txt) が無ければ飛ばす．
4. trace_font.py で TTF を作り直す．
5. polish_font.py --tight で仕上げる．FontForge (ffpython) が無ければ飛ばす．
6. status.py で字ごとの状態の集計を出す．
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402

HERE = Path(__file__).resolve().parent


def run(cmd):
    print("$", " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], cwd=K.ROOT)
    if r.returncode != 0:
        raise SystemExit(f"失敗したので止めた: {Path(str(cmd[2] if len(cmd) > 2 else cmd[0])).name}")


def py(script, *args):
    run([sys.executable, "-I", HERE / script, *args])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, help="段の名前 (data/layout.json にある段．例: stage1・extra1・parts)")
    ap.add_argument("--scan", required=True, help="書いたテンプレートの PDF か，ページ順の画像のフォルダ")
    ap.add_argument("--name", default="MyHand", help="フォントの名前 (out/<名前>.ttf)")
    ap.add_argument("--move", action="store_true", help="scans/ に写したあと，元のファイルを消す")
    ap.add_argument("--skip-unwritten", action="store_true",
                    help="この段で書かなかった字を不要 (data/skip.txt) にする．以後，書く字の候補に出さない")
    ap.add_argument("--no-compose", action="store_true")
    ap.add_argument("--no-polish", action="store_true")
    ap.add_argument("--no-align", action="store_true", help="extract_cells.py に渡す")
    ap.add_argument("--raster", action="store_true", help="extract_cells.py に渡す")
    a = ap.parse_args()
    if a.stage not in K.layout():
        raise SystemExit(f"段 {a.stage} が data/layout.json に無い (テンプレートを作った段か確かめる)")
    src = Path(a.scan).resolve()
    if not src.exists():
        raise SystemExit(f"見つからない: {src}")
    scans = K.ROOT / "scans"
    scans.mkdir(exist_ok=True)
    dst = scans / (a.stage if src.is_dir() else a.stage + src.suffix.lower())
    if src != dst.resolve():
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copyfile(src, dst)
        print(f"写した: {src} → {dst}")

    extra = (["--no-align"] if a.no_align else []) + (["--raster"] if a.raster else [])
    py("extract_cells.py", "--stage", a.stage, "--scan", dst, *extra)
    if a.skip_unwritten:
        lay = K.layout()[a.stage]
        blank = [cell["ch"] for page in lay["pages"] for cell in page["cells"] if not K.cell_path(a.stage, cell["ch"]).exists()]
        n = K.add_chars(K.DATA / "skip.txt", blank)
        print(f"この段で書かなかった {len(blank)} 字を不要 (data/skip.txt) にした (新しく {n} 字)")
    if not a.no_compose and (K.DATA / "ext" / "ids.txt").exists():
        py("compose.py")
    elif not a.no_compose:
        print("部品のデータ (data/ext/ids.txt) が無いので組み立ては飛ばす (fetch_data.py で取れる)")
    ttf = K.ROOT / "out" / f"{a.name}.ttf"
    py("trace_font.py", "--name", a.name, "--out", ttf)
    ff = shutil.which("ffpython")
    if not a.no_polish and ff:
        run([ff, HERE / "polish_font.py", "--in", ttf, "--out", K.ROOT / "out" / f"{a.name}_ff", "--tight"])
    elif not a.no_polish:
        print("FontForge (ffpython) が無いので仕上げは飛ばす")
    py("status.py", "--summary")

    if a.move and src != dst.resolve():
        if src.is_dir():
            shutil.rmtree(src)
        else:
            src.unlink()
        print(f"元を消した: {src}")


if __name__ == "__main__":
    main()
