"""書いていない漢字の候補を，学習済みの MX-Font (few-shot のフォント生成) で作る (任意)．
<MX-Font を入れた環境の python> -I ml_generate.py --mxfont <MX-Font のフォルダ> [--from 外した,書く候補] [--chars "字…"] [--refs 8]

- 字の形は見本の書体 (テンプレートの見本と同じ．HANDFONT_SAMPLE_FONT) から，書きぶりは書いた漢字 --refs 字から取る．
- 出力は 128px なので，灰色のまま拡大してから 2 値にし，線の太さ・大きさ・位置を書いた漢字の中央値に合わせる．
- 出力: out/cells/ml/U+XXXX.bmp (候補．フォントには入らない)．review.py --source ml で評価し，◯ の字だけを固定する．
- 作る字の既定は「外した」(組み立てが使えなかった字) と「書く候補」．書いた字・固定した字は作らない．
- --variant: 書いた字の**異体**を作る (かな・英数・よく使う漢字など．--chars で字を指定)．大きさと位置は
  その字の書いた形 (1 つ目の形) に合わせ，out/cells/alt_ml/ に書く (異体の段．trace_font.py が私用領域に入れる)．
- MX-Font は https://github.com/clovaai/mxfont (MIT．学習済みの重み generator.pth を含む)．
  torch・torchvision・sconf などはそのリポジトリの手順で入れる．GPU が無くても動く (遅い)．
"""
import argparse
import random
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
SIZE = 128


def is_kanji(ch):
    cp = ord(ch)
    return 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0xF900 <= cp <= 0xFAFF


def stroke(ink):
    """線の太さ (2 x 面積 / 輪郭の長さ．細長い線なら幅になる)．ink: 1=墨"""
    ink = ink.astype(np.uint8)
    cnts, _ = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    per = sum(cv2.arcLength(c, True) for c in cnts)
    return 2 * float(ink.sum()) / per if per else 0.0


def ink_box(ink):
    ys, xs = np.nonzero(ink)
    if len(xs) < 50:
        return None
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def render_src(font, ch, pad=20):
    """MX-Font の datasets/ttf_utils.render と同じ寸法で描く (Pillow 10 以降でも動くよう getbbox で)．"""
    _, _, w, h = font.getbbox(ch)
    m = max(w, h)
    sw, sh = ((h - w) // 2 + pad, pad) if w < h else (pad, (w - h) // 2 + pad)
    img = Image.new("L", (m + pad * 2, m + pad * 2), 255)
    ImageDraw.Draw(img).text((sw, sh), ch, font=font, fill=0)
    return img.resize((SIZE, SIZE), Image.BICUBIC)


def written_kanji():
    """{字: 画像のパス} (後の段が優先)．"""
    out = {}
    for s in K.written_stages():
        for p in sorted((K.CELLS / s).glob("U+*.bmp")):
            ch = chr(int(p.stem[2:], 16))
            if is_kanji(ch):
                out[ch] = p
    return out


def written_all():
    """{字: 画像のパス} (漢字に限らない．後の段が優先)．"""
    out = {}
    for s in K.written_stages():
        for p in sorted((K.CELLS / s).glob("U+*.bmp")):
            out[chr(int(p.stem[2:], 16))] = p
    return out


def own_stats(path, stroke_w):
    """書いた字 1 字の大きさ・中心 (異体をその字と同じ大きさ・位置に置く)．線の太さは書いた漢字の中央値．"""
    ink = K.read_bmp(path)
    b = ink_box(ink)
    if not b:
        return None
    x0, y0, x1, y1 = b
    return dict(shape=ink.shape, size=float(max(x1 - x0, y1 - y0)), cx=(x0 + x1) / 2, cy=(y0 + y1) / 2, stroke=stroke_w)


def written_stats(paths):
    """書いた漢字の画像の大きさ・墨の大きさ (長い辺)・中心・線の太さの中央値．"""
    sizes, cxs, cys, ws, shape = [], [], [], [], None
    for p in paths:
        ink = K.read_bmp(p)
        shape = shape or ink.shape
        b = ink_box(ink)
        if not b:
            continue
        x0, y0, x1, y1 = b
        sizes.append(max(x1 - x0, y1 - y0))
        cxs.append((x0 + x1) / 2)
        cys.append((y0 + y1) / 2)
        ws.append(stroke(ink))
    return dict(shape=shape, size=float(np.median(sizes)), cx=float(np.median(cxs)),
                cy=float(np.median(cys)), stroke=float(np.median(ws)))


def to_ref(path, long_side, cy_frac):
    """書いた字を，見本の書体を描いたときと同じ大きさ・高さの 128px にする (MX-Font の書きぶりの見本)．"""
    ink = K.read_bmp(path)
    x0, y0, x1, y1 = ink_box(ink)
    crop = Image.fromarray(np.where(ink[y0:y1, x0:x1] > 0, 0, 255).astype(np.uint8))
    s = long_side / max(x1 - x0, y1 - y0)
    nw, nh = max(1, round((x1 - x0) * s)), max(1, round((y1 - y0) * s))
    crop = crop.resize((nw, nh), Image.LANCZOS)
    out = Image.new("L", (SIZE, SIZE), 255)
    out.paste(crop, ((SIZE - nw) // 2, int(round(cy_frac * SIZE - nh / 2))))
    return out


def post(gray, st):
    """MX-Font の出力 (128px．白地に黒) を書いた字の形式の墨の画像 (1=墨) にする．
    小さなごみを消し，灰色のまま拡大して大きさを合わせ，しきい値で線の太さを合わせる．"""
    g = gray.astype(np.float32)
    ink0 = (g < 128).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink0, connectivity=8)
    keep = np.zeros(ink0.shape, bool)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= 6:   # 隅に出る薄い点などを消す
            keep |= lab == i
    b = ink_box(keep)
    if not b:
        return None
    x0, y0, x1, y1 = b
    g[~cv2.dilate(keep.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)] = 255
    scale = st["size"] / max(x1 - x0, y1 - y0)
    big = cv2.resize(g[y0:y1, x0:x1], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    big = cv2.GaussianBlur(big, (0, 0), scale * 0.35)
    lo, hi, th = 40.0, 200.0, 128.0
    for _ in range(12):   # しきい値を下げると線が細る．書いた字の線の太さに合わせる
        th = (lo + hi) / 2
        if stroke(big < th) > st["stroke"]:
            hi = th
        else:
            lo = th
    ink = (big < th).astype(np.uint8)
    s = stroke(ink)
    if s > st["stroke"] + 1:   # しきい値で細りきらない分は，縁から削る (距離変換)
        dt = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
        thin = (dt > (s - st["stroke"]) / 2 + 0.5).astype(np.uint8)   # 縁の画素の距離は 1 なので 0.5 足す
        if thin.sum() > 0.3 * ink.sum():   # 細い線が消えるほどなら削らない
            ink = thin
    H, W = st["shape"]
    h, w = min(ink.shape[0], H), min(ink.shape[1], W)
    out = np.zeros((H, W), np.uint8)
    oy = max(0, min(H - h, int(round(st["cy"] - h / 2))))
    ox = max(0, min(W - w, int(round(st["cx"] - w / 2))))
    out[oy:oy + h, ox:ox + w] = ink[:h, :w]
    return out


def targets(a, written):
    if a.chars or a.chars_file:
        chars = list(a.chars) if a.chars else K.read_charlist(a.chars_file)
    else:
        files = {"外した": "compose_skip.txt", "書く候補": "to_write.txt"}
        chars = []
        for k in a.source_list.split(","):
            chars += sorted(K.read_charset(K.DATA / files[k.strip()]))
    done = set(written) | K.chars_in("approved") | K.read_charset(K.DATA / "ml_skip.txt")   # ml_skip: 評価で × にした候補
    out = []
    for c in chars:
        if c.isspace() or c in out:
            continue
        if c in done and not (a.chars or a.chars_file):
            continue
        out.append(c)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mxfont", required=True, help="MX-Font のフォルダ (clone したもの．generator.pth を含む)")
    ap.add_argument("--from", dest="source_list", default="外した,書く候補",
                    help="作る字の一覧 (外した・書く候補 をカンマで)．--chars・--chars-file があればそちら")
    ap.add_argument("--chars")
    ap.add_argument("--chars-file")
    ap.add_argument("--refs", type=int, default=8, help="書きぶりの見本にする書いた漢字の数 (4 で足りる．多くてもほぼ変わらない)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--weights", help="重みのファイル (既定: <mxfont>/generator.pth)")
    ap.add_argument("--variant", action="store_true",
                    help="書いた字の異体を作る (--chars の字．書いた形と同じ大きさ・位置で out/cells/alt_ml/ へ)")
    a = ap.parse_args()
    if a.variant and not (a.chars or a.chars_file):
        raise SystemExit("--variant には --chars か --chars-file で字を指定する")

    repo = Path(a.mxfont).resolve()
    sys.path.insert(0, str(repo))
    try:
        import torch
        from models import Generator
        from sconf import Config
        from torchvision import transforms
    except ImportError as e:
        raise SystemExit(f"MX-Font を動かす環境が無い ({e})．MX-Font の手順で torch などを入れた Python で実行する")

    written = written_kanji()
    if len(written) < a.refs:
        raise SystemExit(f"書いた漢字が {len(written)} 字しか無い (見本に {a.refs} 字要る)")
    chars = targets(a, written)
    own = written_all() if a.variant else {}
    if a.variant:
        no_base = [c for c in chars if c not in own]
        chars = [c for c in chars if c in own]
        if no_base:
            print(f"書いた形が無いので異体を作らない字 {len(no_base)}: {''.join(no_base)}")
    if not chars:
        print("作る字が無い (外した字・書く候補が無いか，すべて書いた・固定した)")
        return
    st = written_stats(list(written.values()))
    font = ImageFont.truetype(K.find_jp_font(), 150)
    # 見本の書体の字の大きさ・高さ (MX-Font の見本はこれに合わせる)
    longs, cys = [], []
    for ch in list(written)[:200]:
        b = ink_box(np.array(render_src(font, ch)) < 128)
        if b:
            longs.append(max(b[2] - b[0], b[3] - b[1]))
            cys.append((b[1] + b[3]) / 2 / SIZE)
    long_side, cy_frac = float(np.median(longs)), float(np.median(cys))
    refs_ch = random.Random(a.seed).sample(sorted(written), a.refs)

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    cfg = Config(str(repo / "cfgs" / "defaults.yaml"))
    cfg.g_args.dec.out = "tanh"
    tf = transforms.Compose([transforms.Resize((SIZE, SIZE)), transforms.ToTensor(), transforms.Normalize([0.5], [0.5])])
    gen = Generator(1, cfg.C, 1, **cfg.g_args).to(dev)
    w = torch.load(a.weights or str(repo / "generator.pth"), map_location=dev, weights_only=False)
    gen.load_state_dict(w.get("generator_ema", w) if isinstance(w, dict) else w)
    gen.eval()
    refs = torch.stack([tf(to_ref(written[c], long_side, cy_frac)) for c in refs_ch])

    stage = "alt_ml" if a.variant else "ml"
    out_dir = K.CELLS / stage
    out_dir.mkdir(parents=True, exist_ok=True)
    made, fail = [], []
    with torch.no_grad():
        for i in range(0, len(chars), 8):
            cs = chars[i:i + 8]
            style = refs.unsqueeze(0).repeat(len(cs), 1, 1, 1, 1).to(dev)
            src = torch.stack([tf(render_src(font, c)) for c in cs]).unsqueeze(1).to(dev)
            out = gen.gen_from_style_char(style, src)
            for img, c in zip(out, cs):
                arr = ((img.squeeze(0).clamp(-1, 1) + 1) / 2 * 255).byte().cpu().numpy()
                arr[:2, :] = arr[-2:, :] = 255   # 縁 2px を白に (MX-Font の refine と同じ)
                arr[:, :2] = arr[:, -2:] = 255
                ink = post(arr, own_stats(own[c], st["stroke"]) if a.variant else st)
                if ink is None:
                    fail.append(c)
                    continue
                img_out = np.where(ink > 0, 0, 255).astype(np.uint8)
                cv2.imencode(".bmp", img_out)[1].tofile(str(K.cell_path(stage, c)))
                made.append(c)
    print(f"MX-Font ({dev}) で{'異体' if a.variant else '候補'}を {len(made)} 字作った → out/cells/{stage}/．見本: {''.join(refs_ch)}")
    if fail:
        print(f"作れなかった字 {len(fail)}: {''.join(fail)}")
    print("評価: review.py pdf --source ml --out out/review/ml.pdf → ◯/× → review.py read out/review/ml.pdf")


if __name__ == "__main__":
    main()
