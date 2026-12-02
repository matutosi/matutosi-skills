"""書いていない漢字を，書いた字と書いた部品から組み立てる．
python -I compose.py [--targets <字の一覧>] [--no-ref]
対象: 既定は data/ の段の字の一覧 (stage1.txt・stage2.txt・追加の段) の漢字のうち，
      書いていない字・評価で使えるとして固定した字 (out/cells/approved) でない字・
      組み立てないことにした字 (data/compose_skip.txt) でない字．
出力: out/cells/composed/U+XXXX.bmp，out/composed_report.txt (字ごとの組み立て方)
組み立てた字は評価するまで使わない前提で，trace_font.py は「固定した字・書いた字」を優先して重ねる．
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402
import composelib as L  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def default_targets():
    out = []
    for s in K.written_stages():
        for c in K.read_charlist(K.DATA / f"{s}.txt"):
            if ord(c) >= 0x4E00 and c not in out:
                out.append(c)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--targets", help="組み立てる字の一覧のファイル (省略すると段の字の一覧から)")
    ap.add_argument("--no-ref", action="store_true", help="手本の字の配置を使わない")
    a = ap.parse_args()
    comp, written, parts, tparts = L.setup(use_ref=not a.no_ref)
    targets = K.read_charlist(a.targets) if a.targets else default_targets()
    skip = K.read_charset(K.DATA / "compose_skip.txt")
    approved = K.chars_in("approved")
    targets = [c for c in targets if c not in written and c not in approved and c not in skip]
    out_dir = K.CELLS / "composed"
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in out_dir.glob("U+*.bmp"):
        f.unlink()
    done, fail = [], []
    for ch in targets:
        comp.last = ""
        img = comp.compose(ch)
        if img is None or img.sum() < 200:
            fail.append(ch)
            continue
        K.write_bmp(K.cell_path("composed", ch), L.drop_specks(img))
        done.append(ch)
    rep = [f"書いた字 {len(written)}・切り出した部品 {len(parts)} 組・書いた部品 {len(tparts)} 個・線の太さ {L.PEN} 画素",
           f"組み立てた {len(done)} 字・できなかった {len(fail)} 字 (対象 {len(targets)} 字．固定 {len(approved)}・外す {len(skip)})",
           "できなかった字: " + "".join(fail), ""]
    rep += [f"{ch}\t{comp.how.get(ch, '')}" for ch in done]
    (K.ROOT / "out" / "composed_report.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("\n".join(rep[:2]))


if __name__ == "__main__":
    main()
