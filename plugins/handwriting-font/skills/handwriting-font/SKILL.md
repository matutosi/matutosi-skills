---
name: handwriting-font
description: 自分の筆跡から手書きフォント (TTF・OTF) を作るスキル．最初に「何に使うフォントか」と「使う文章の資料」を聞き，そこに出る漢字・かな・英数・記号だけを選んで書く文字の表を作る．A4 のテンプレート (枠・見本・位置合わせの印つき) を作り，ユーザが手書きしてスキャンした画像から 1 字ずつ切り出し，potrace で輪郭にして TTF にし，FontForge で仕上げる．処理はすべて手元で行い，筆跡を外部に送らない．ユーザーが「手書きフォントを作りたい」「自分の字のフォントを作って」「筆跡から TTF を作って」「手書き風の文字で PDF に書き込みたい」などと言ったときに使う．
---

# handwriting-font

自分の筆跡からフォントを作る．**書く文字は目的に合わせて選ぶ** (常用漢字 2,140 字をすべて書かなくてよい)．
流れは **質問 → 文字表 → テンプレート → (ユーザが書いてスキャン) → 切り出し → TTF → 仕上げ** の順．

## Claude Code 以外で使うとき

スクリプトの `${CLAUDE_SKILL_DIR}` は，このスキルのフォルダの絶対パスに読み替える．

## 準備

- Python 3.9 以降．`pip install reportlab opencv-python numpy pymupdf fonttools pillow`
- **`potrace`** (PATH に置く．Windows は `scoop install potrace`，Mac は `brew install potrace`，Linux は `apt install potrace`)．
- 仕上げ (任意) に **FontForge** (`ffpython`．Windows は `scoop install fontforge`)．無くても TTF はできる．
- 見本に使う日本語フォントは自動で探す．見つからなければ環境変数 `HANDFONT_SAMPLE_FONT` にフォントのパスを入れる．
- **作業フォルダを 1 つ決め，そこへ `cd` してからスクリプトを実行する** (`data/`・`templates/`・`scans/`・`out/` はそこにできる)．
  スクリプトは `python -I ${CLAUDE_SKILL_DIR}/scripts/<名前>.py` の形で呼ぶ．
- **筆跡の画像は個人情報**なので，作業フォルダを Dropbox・GitHub に上げない．

## 1. 最初に質問する (必ず．文字を選ぶ前に)

次を，番号を振ってユーザに聞く．**答えが無い項目は仮定を 1 行で書いて進める**．

1. **何に使うフォントか** (例: PDF への朱書き・ポスターの見出し・手紙・名前の署名)．目的で文字の範囲が決まる．
2. **使う文章の資料はあるか**．過去に書いた文書・これから書く文面のサンプル (テキスト・Markdown．フォルダでもよい)．
   **そこに出る漢字を多い順に先に書く**ので，資料が多いほど書く字が減る．Word・PDF しか無ければ，テキストに書き出してもらう．
3. **どの文字を書くか**: ひらがな・カタカナ / 英数字 / 記号 / 資料に出ない常用漢字 (段 2) の要否．
   資料に無くても必ず入れたい字 (名前の珍しい字・特別な記号) があれば聞く．
4. **書く手段**: 紙に書いてスキャン (推奨．300〜400 dpi) か，スマホの写真か．ペンは黒の太め (0.5〜0.7 mm)．
5. **フォント名** (既定 `MyHand`)．

## 2. 文字表を作る

```
python -I ${CLAUDE_SKILL_DIR}/scripts/chars.py --freq-text <資料のファイルかフォルダ> [...] [--extra-chars "龍☆"] [--no-kana] [--no-alnum] [--no-symbols] [--no-stage2]
```

- 段 1 = かな・英数・記号 + 資料に出た常用漢字 (多い順)．段 2 = 残りの常用漢字．**1 ページ 120 字**．
- `data/chars_report.txt` に字数とページ数が出る．**ユーザに見せ，多すぎれば `--no-stage2`・`--no-kana` などで絞る**．
  目安: 資料に出る漢字を段 1 に入れれば，ほとんどの文面は書ける．段 2 を書かなくても，足りない字は代わりのフォントで補える．
- 資料が個人情報を含むときは，資料の中身を報告に書かない (字数と上位の漢字だけ)．

## 3. テンプレートを作って渡す

```
python -I ${CLAUDE_SKILL_DIR}/scripts/make_template.py
```

`templates/stage1.pdf` (と `stage2.pdf`) ができる．ユーザに伝える:
1. **A4・等倍 (拡大縮小なし) で印刷**する．四隅の黒い四角は隠さない・切らない．
2. 枠の中の薄い灰色の字は見本 (なぞらず自分の字形で書いてよい)．水色の線はスキャンで消える．
3. 英字・数字は，枠の下の太い水色の線 (ベースライン) に底をそろえ，枠の高さの 3/4 くらいまで大きく書く．
4. 書き損じは修正液か，別の紙に書き直す．
5. **真上から，影を出さずにスキャン**し，ページ順の 1 つの PDF か，ページ順に名前を付けた画像にして `scans/` に入れる．
**ここで一度止め，スキャンを待つ** (質問で終わらず「待っている」と伝える)．

## 4. 切り出して TTF にする

```
python -I ${CLAUDE_SKILL_DIR}/scripts/extract_cells.py --stage stage1 --scan scans/stage1.pdf   # 画像フォルダでもよい
python -I ${CLAUDE_SKILL_DIR}/scripts/trace_font.py [--name MyHand]
```

- `out/qa/<stage>_pNN.png` に切り出しの一覧ができる．**ユーザと見て，はみ出し・欠けた字・位置ずれを確かめる** (直すのは書き直しか，その枠だけ別の紙)．
- 書いていない字は「未記入」として一覧に出て，フォントには入らない．
- 段 2 を書いたら `--stage stage2` も同じように切り出し，もう一度 `trace_font.py` を回す (後の段が先の段を上書きする)．
- 出力は `out/MyHand.ttf`．

## 5. 仕上げ (任意) と確認

```
ffpython ${CLAUDE_SKILL_DIR}/scripts/polish_font.py --tight      # out/MyHand_ff.ttf と .otf
python -I ${CLAUDE_SKILL_DIR}/scripts/sample.py --font out/MyHand_ff.ttf --text "手書きの確認|二行目" --out out/sample.png
```

- `polish_font.py` は重なりの除去・点の整理・向きの修正をし，`--tight` でかな・漢字を可変幅 (字の幅 + 左右 80，最低 700) にする．字間は `--side`・`--min-adv` で調整．
- `sample.py` の `|` は改行．ユーザに見てもらい，字間・大きさ・読みにくい字を直す (その字を書き直して 4 をやり直す)．
- インストールは TTF を右クリック → インストール．PDF に書き込むときは PyMuPDF でこのフォントを埋め込む．

## 動作確認

`python tests/test_handwriting_font.py` (偽の筆跡でテンプレートから TTF まで通す．`potrace` などが無ければ通しの試験は飛ばす)．

## スクリプト

`chars.py` (文字表)・`make_template.py`・`extract_cells.py`・`trace_font.py`・`polish_font.py`・`sample.py`・`make_fake.py` (試験用の偽の筆跡)．
`data/joyo.txt` は常用漢字 2,140 字 (Unicode の Unihan データベースの `kJoyoKanji`)．
