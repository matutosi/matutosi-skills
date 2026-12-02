---
name: handwriting-font
description: 自分の筆跡から手書きフォント (TTF・OTF) を作るスキル．最初に「何に使うフォントか」と「使う文章の資料」を聞き，そこに出る漢字・かな・英数・記号だけを選んで書く文字の表を作る．A4 のテンプレート (枠・見本・位置合わせの印つき) を作り，ユーザが手書きしてスキャンした画像から 1 字ずつ切り出し，potrace で輪郭にして TTF にし，FontForge で仕上げる．処理はすべて手元で行い，筆跡を外部に送らない．ユーザーが「手書きフォントを作りたい」「自分の字のフォントを作って」「筆跡から TTF を作って」「手書き風の文字で PDF に書き込みたい」などと言ったときに使う．
---

# handwriting-font

自分の筆跡からフォントを作る．**書く文字は目的に合わせて選ぶ** (常用漢字 2,140 字をすべて書かなくてよい)．
流れは **質問 → 文字表 → テンプレート → (ユーザが書いてスキャン) → 切り出し → TTF → 仕上げ** の順．
書く字をさらに減らしたいときは，**部品から組み立て (6) → サブエージェントとユーザで評価 (7) → 崩れる字・画数の少ない字・よく使う字を書き足す (8)** を回す．

## Claude Code 以外で使うとき

スクリプトの `${CLAUDE_SKILL_DIR}` は，このスキルのフォルダの絶対パスに読み替える．

## 準備

- Python 3.9 以降 (組み立ての `eval_compose.py` は 3.8 以降の構文を使う)．`pip install reportlab opencv-python numpy pymupdf fonttools pillow`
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
4. **書く手段**: 紙に書いてスキャン (推奨．300〜400 dpi) か，スマホの写真か，**テンプレートの PDF にタブレットのペンで直接書く**か．
   ペンは黒の太め (0.5〜0.7 mm．PDF なら 2 pt 前後)．PDF に直接書いたときは切り出しに `--no-align` を付ける．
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
2. 枠の中の薄い灰色の字は見本 (なぞらず自分の字形で書いてよい)．枠と補助線の薄い線はスキャンで消える．
3. 英字・数字は，枠の下の太めの線 (ベースライン) に底をそろえ，枠の高さの 3/4 くらいまで大きく書く．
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

## 6. 書く字を減らす: 部品から組み立てる (任意)

段 1 を書いたあと，書いていない漢字を，書いた字と部品から組み立てられる．
**左右に分かれる字 (偏 + 旁) は使える字が多いが，上下に重なる字・囲みの字は崩れやすい**．
組み立ては「書く字を減らす補助」とし，崩れる字は手で書く (7・8)．

```
python -I ${CLAUDE_SKILL_DIR}/scripts/fetch_data.py            # IDS・画数・頻度のデータを data/ext/ に取る (同梱しない)
python -I ${CLAUDE_SKILL_DIR}/scripts/make_parts_template.py   # 部品のテンプレート templates/parts.pdf
python -I ${CLAUDE_SKILL_DIR}/scripts/extract_cells.py --stage parts --scan scans/parts.pdf
python -I ${CLAUDE_SKILL_DIR}/scripts/compose.py               # out/cells/composed/ と out/composed_report.txt
```

- **部品のテンプレート**: 枠の上に黒で「部品・位置」(例: 「氵 左」「艹 上」「辶 囲」)，枠の中に薄い例字．
  **例字の中のその部品だけを，例字の中の位置と大きさで書く**．「囲」は外側だけ．ユーザにこの書き方を伝えて止める．
- 組み立ては，部品を**手本の字 (見本のフォント) の配置**に置き，部品の候補は手本の部分と形の近いものを選ぶ．
  形の近い候補が無い字は作らない (崩れた字より，ほかのフォントの字のほうがよい)．
- 部品の中身が例字と違う (例: 「莫」に艹しか書いていない) と，その部品を使う字がみな欠ける．
  見つけたら `data/tparts_bad.txt` に `部品<タブ>位置` を書いて使わないようにし，その字は手で書く．
- `make_parts_template.py` は，部品を書いたあとは作り直さない (書いた部品との対応が切れる)．

## 7. 組み立てた字を評価する (サブエージェント → ユーザ)

**ユーザに評価を頼む前に，サブエージェントに見比べさせて明らかに崩れた字を外す**．ユーザの手間を減らすため．

```
python -I ${CLAUDE_SKILL_DIR}/scripts/review.py sheet                   # out/review/check_NN.png (上: 組み立て，下: 手本) と .txt
python -I ${CLAUDE_SKILL_DIR}/scripts/review.py reject --chars "字…"     # サブエージェントが NG とした字を外す
python -I ${CLAUDE_SKILL_DIR}/scripts/review.py pdf --out review.pdf    # 残りをユーザが印を付ける PDF に
python -I ${CLAUDE_SKILL_DIR}/scripts/review.py read review.pdf         # 印を読む: 使える字は固定，使えない字は外す
```

1. サブエージェント (general-purpose) に `check_NN.png` を **1 枚ずつ順に**見せ，`NG:` と `OK:` の一覧を返させる．
   **基準は厳しめにする**．試作では，サブエージェントが OK とした 87 字のうちユーザが使えるとしたのは 20 字だった．
   「人が手で書いた字として自然か」「部分の大きさの釣り合い・位置・欠け・太さの違い・全体が平たい」を挙げ，迷ったら NG と伝える．
   あわせて，**ゴミ (浮いた切れ端・点)・突き抜け (画が止まるべき画を越える．旁が偏へ食い込む)・離れ (接するべき画が離れる)** を，
   字と場所で挙げさせる．`compose.py` はゴミと左右の食い込みを自動で除くが，残ったものは手で書く字に回す．
2. NG を `reject` で外し，OK だけを `pdf` にしてユーザに渡す．印の付け方を必ず伝える:
   `--mark ok` (既定) は**使える字に ◯**，`--mark ng` は**使えない字に × か斜線**．PDF にペンで書いて上書き保存してもらう．
3. `read` で読む．**印が 1 つも無いページは「まだ見ていない」として飛ばす**．
   使える字は `out/cells/approved/` に写して**固定**する (部品が増えて組み立て直しても形が変わらない)．
   使えない字は `data/compose_skip.txt` (以後組み立てない) と `data/to_write.txt` (手で書く候補) に入る．
   **使えるとして固定した字でも，明らかなゴミ・突き抜け・離れが見つかれば直す** (ユーザの指示)．
   固定した字は `out/cells/approved/` から消せば，次の `compose.py` で組み直される．
4. 結果は `data/eval/` に残る．**評価が済んだ PDF は消してよい** (ユーザが書いた手書きの PDF は残す)．

規則を直したいときは `eval_compose.py` で測る (書いた字を 1 字ずつ隠して組み立て，その字の手書きと比べる)．
点の低い字の見比べ `out/review/loo_NN.png` をサブエージェントに見せ，違いの型と直し方を出させ，直して測り直す．
**数回で点が伸びなくなったら止め，その字は手で書く** (試作では 3 回で 3% ほどしか伸びなかった)．
直し方の案がユーザの指示 (例: 冠の置き方) と食い違うときは，ユーザの指示を採る．

## 8. 手で書く字を足す (追加の段)

組み立てより書くほうが速い・確かな字を，追加の段のテンプレートにする．

```
python -I ${CLAUDE_SKILL_DIR}/scripts/plan_write.py --stage extra1 --to-write --max-strokes 6   # 評価で外した字 + 6 画以下
python -I ${CLAUDE_SKILL_DIR}/scripts/plan_write.py --stage extra2 --freq                       # 残りを新聞の頻度の高い順に
python -I ${CLAUDE_SKILL_DIR}/scripts/make_template.py --stage extra1
python -I ${CLAUDE_SKILL_DIR}/scripts/extract_cells.py --stage extra1 --scan scans/extra1.pdf
```

- **画数の少ない字 (目安 6 画以下) は組み立てずに書く**．部品を並べると部分のあいだが空き，書くほうが速い．
- **組み直しても使えない字は書く**．
- 頻度順の段は前のページほどよく使う字なので，**どこまで書くかはユーザが決める**．
  書かなかった字 (ほぼ使わない字) は `data/skip.txt` に入れると，以後どの選び方でも出てこない．
- 書いた字は，その字の組み立てより優先してフォントに入る．書いた字は部品の出どころにもなるので，書いたら 6 の `compose.py` を回し直す．
- 段を足したら `trace_font.py` を回し直す (弱い順に重ねる: 組み立て (未評価) → 固定した字 → 書いた字)．
  未評価の組み立ての字を入れたくなければ `--no-pending`．

## 進め方の注意 (試作で分かったこと)

- **PDF にタブレットのペンで直接書いた** (Ink 注釈) ときは，切り出しに `--no-align` を付ける．
  四隅の印を探すと，書いた線を印と取り違えてページ全体がずれることがある．
- テンプレートや評価の PDF は**色で区別しない**．白黒の画面や印刷で見る人がいる．明るさ (薄い字・黒い字) か線の太さで分ける．
- 評価や書き込みを頼むときは，**何に印を付けるか (使える字か，使えない字か)** と，保存したら知らせてほしいことを伝えて止める．

## 動作確認

`python tests/test_handwriting_font.py` (偽の筆跡でテンプレートから TTF まで通す．小さな IDS で組み立てと評価の読み取りも試す．`potrace` などが無ければ通しの試験は飛ばす)．

## スクリプト

- 文字表とテンプレート: `chars.py`・`make_template.py`・`plan_write.py` (追加の段の字)・`make_parts_template.py`
- 切り出しとフォント: `extract_cells.py`・`trace_font.py`・`polish_font.py`・`sample.py`
- 組み立てと評価: `fetch_data.py`・`compose.py`・`composelib.py`・`review.py`・`eval_compose.py`
- 共通・試験: `common.py`・`make_fake.py` (試験用の偽の筆跡)

`data/joyo.txt` は常用漢字 2,140 字 (Unicode の Unihan データベースの `kJoyoKanji`)．
`fetch_data.py` で取るデータ (作業フォルダの `data/ext/`．フォントには含まれない):
cjkvi-ids の `ids.txt` (CHISE 由来．GPL v2)・Unihan の `Unihan_IRGSources.txt` (総画数)・KANJIDIC2 (EDRDG．CC BY-SA 4.0．新聞の頻度)．
