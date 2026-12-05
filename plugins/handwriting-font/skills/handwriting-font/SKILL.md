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
   **スキャンはカラーかグレースケールで (300〜400 dpi)．白黒 (2 値) にしない**．スキャナが 2 値にすると，薄い見本や枠の線が黒く残ったり，細い払いが途切れたりする．2 値化はこちらで行う．
- 補助線 (枠の中の点線の十字) がスキャンで字に残るときは，`make_template.py --no-guides` で補助線の無いテンプレートを作り直す (枠とベースラインは残る)．
**ここで一度止め，スキャンを待つ** (質問で終わらず「待っている」と伝える)．

## 4. 取り込んで TTF にする

**書いた段は `ingest.py` 1 本で取り込む** (どの段も同じ．届いたファイルのパスを渡す)．

```
python -I ${CLAUDE_SKILL_DIR}/scripts/ingest.py --stage stage1 --scan <届いた PDF か画像フォルダ> [--name MyHand] [--move] [--skip-unwritten]
```

- 行うこと: `scans/<段>.pdf` へ写す → 切り出し (`extract_cells.py`) → 組み立て直し (`compose.py`．部品のデータがあるとき) →
  TTF (`trace_font.py`) → 仕上げ (`polish_font.py --tight`．FontForge があるとき) → 字ごとの状態の集計 (`status.py --summary`)．
- `--move`: 写したあと元のファイルを消す (受け渡しの置き場を片づける)．
- `--skip-unwritten`: その段で書かなかった字を不要 (`data/skip.txt`) にする．**ユーザが「書かなかった字は要らない」と言ったときに付ける**．
- **テンプレートの PDF にタブレットのペンで直接書いた** (Ink 注釈がある) ときは，自動で**線のデータから**切り出す．
  線の色を問わず，位置合わせも要らない．枠の外へ出た線の先も欠けず，はみ出す字は枠に収まるだけ縮める (縮めた字と割合が出る)．
- `out/qa/<stage>_pNN.png` に切り出しの一覧ができる．**ユーザと見て，はみ出し・欠けた字・位置ずれを確かめる** (直すのは書き直しか，その枠だけ別の紙)．
- 書いていない字は「未記入」として一覧に出て，フォントには入らない．後の段が先の段を上書きする．
- 出力は `out/MyHand.ttf` (仕上げると `out/MyHand_ff.ttf`・`.otf`)．
- 1 つずつ回すときは `extract_cells.py --stage <段> --scan <ファイル>` → `trace_font.py [--name MyHand]`．
- **2 値化のしきい値**はページごとに大津法で決める (110〜170 に収める．使った値が出る)．薄い鉛筆で線が切れる・紙の汚れが残るときは `extract_cells.py --thresh <値>` で固定する (以前の既定は 135)．
- `trace_font.py` は字の画像を 2 倍に拡大してから輪郭にする (縁の段差が減る．`--upscale 1` で元の大きさのまま)．
- **大きさ・位置の寄せ**: 書いたかな・漢字のうち，大きさ・中心が同じ種類の中央値から外れた字 (大きさ ±25%・中心 120 単位．見本の書体での字ごとの本来の大きさ (「口」は小さい・濁点で右に寄るなど) は差し引く) だけを，中央値へ**半分**寄せる．全部をそろえると手書きのばらつきが消えるため．一覧は `out/size_outliers.tsv`，`status.py` の印は「大きさの外れ」．`--no-normalize` で寄せない．
  大きさが中央値の 50% 未満・160% 超の字は切り出しの不具合を疑って**動かさず**「要確認」の印を付ける．`out/qa` で切り出しを見て，ユーザに書き直すかを聞く．
- できるフォントは和文の寸法 (OS/2 の USE_TYPO_METRICS と BASE 表．仮想ボディの下端 -120・欧文のベースライン 0) を持つ．アプリによって行の高さや欧文との並びがずれないため．

**字ごとの状態**は `status.py` で見る (フォントに入る形と，外した・書く候補・不要・未記入・大きさの外れ・要確認の印)．場当たりのスクリプトで調べない．

```
python -I ${CLAUDE_SKILL_DIR}/scripts/status.py --summary        # 状態ごとの字数
python -I ${CLAUDE_SKILL_DIR}/scripts/status.py --chars "字…"    # 字ごとの状態 (どの段の字か・固定か・未評価か)
python -I ${CLAUDE_SKILL_DIR}/scripts/status.py --list 書く候補   # その状態の字
```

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
python -I ${CLAUDE_SKILL_DIR}/scripts/review.py pdf --out review.pdf    # 残りをユーザが印を付ける PDF に (使える字に ◯・使えない字に ×)
python -I ${CLAUDE_SKILL_DIR}/scripts/review.py read review.pdf         # 印を読む: ◯ は固定，× は外す，印なしは決めずに残す
```

1. サブエージェント (general-purpose) に `check_NN.png` を **1 枚ずつ順に**見せ，`NG:` と `OK:` の一覧を返させる．
   **基準は厳しめにする**．試作では，サブエージェントが OK とした 87 字のうちユーザが使えるとしたのは 20 字だった．
   「人が手で書いた字として自然か」「部分の大きさの釣り合い・位置・欠け・太さの違い・全体が平たい」を挙げ，迷ったら NG と伝える．
   あわせて，**ゴミ (浮いた切れ端・点)・突き抜け (画が止まるべき画を越える．旁が偏へ食い込む)・離れ (接するべき画が離れる)** を，
   字と場所で挙げさせる．`compose.py` はゴミと左右の食い込みを自動で除くが，残ったものは手で書く字に回す．
2. NG を `reject` で外し，OK だけを `pdf` にしてユーザに渡す．印の付け方を必ず伝える:
   既定 (`--mark both`) は**使える字を ◯ で囲み，使えない字に × を書く**．PDF の見出しにも書かれる．PDF にペンで書いて上書き保存してもらう．
   **評価のたびに印の付け方を変えない** (丸の意味を取り違えると，使える字を外し，使えない字を固定してしまう)．
   `--mark ok` (使える字だけに ◯．印なしは使えない)・`--mark ng` (使えない字だけに ×．印なしは使える) も選べる．
3. `read` で読む．**丸と × は線の形で見分ける** (まっすぐな線が × の画．端の開いた丸や，丸に書き足した弧も丸)．
   × は `--mark ok` でも使えないとする．丸と × の両方がある字は使えないとし，報告に出るので PDF で確かめる．
   both では印の無い字は決めずに残す．**印が 1 つも無いページは「まだ見ていない」として飛ばす**．
   使える字は `out/cells/approved/` に写して**固定**する (部品が増えて組み立て直しても形が変わらない)．
   使えない字は `data/compose_skip.txt` (以後組み立てない) と `data/to_write.txt` (手で書く候補) に入る．
   **使えるとして固定した字でも，明らかなゴミ・突き抜け・離れが見つかれば直す** (ユーザの指示)．
   固定した字は `out/cells/approved/` から消せば，次の `compose.py` で組み直される．
4. 結果は `data/eval/` に残る．**評価が済んだ PDF は消してよい** (ユーザが書いた手書きの PDF は残す)．

規則を直したいときは `eval_compose.py` で測る (書いた字を 1 字ずつ隠して組み立て，その字の手書きと比べる)．
点の低い字の見比べ `out/review/loo_NN.png` をサブエージェントに見せ，違いの型と直し方を出させ，直して測り直す．
**数回で点が伸びなくなったら止め，その字は手で書く** (試作では 3 回で 3% ほどしか伸びなかった)．
直し方の案がユーザの指示 (例: 冠の置き方) と食い違うときは，ユーザの指示を採る．

## 7.5 AI (MX-Font) で候補を作る (任意．GPU があると速い)

組み立てで使えなかった字 (外した字) や書く候補を，学習済みの few-shot のフォント生成 MX-Font で作り，**同じ評価の PDF で選ぶ**．
試作では，組み立てで崩れた字 20 字のうち 13 字で MX-Font のほうが良く，悪いのは 1 字だった．
一方，組み立てで使えた字と比べると良いのは 20 字中 5 字で，画数の多い字は線が詰まる．**組み立ての代わりではなく，その次の手**として使う．
処理は手元だけで，筆跡は外へ送らない．

1. 準備 (1 回だけ．ユーザの了承を得てから): `git clone https://github.com/clovaai/mxfont` (MIT．学習済みの重み `generator.pth` を含む)．
   別の仮想環境に torch・torchvision (GPU があれば CUDA 版)・`sconf`・その README の依存と，`opencv-python-headless`・`pymupdf`・`pillow`・`numpy` を入れる．
2. 候補を作る (その環境の Python で．作業フォルダで実行):
   ```
   <venv の python> -I ${CLAUDE_SKILL_DIR}/scripts/ml_generate.py --mxfont <clone したフォルダ> [--from 外した,書く候補] [--chars "字…"] [--refs 8]
   ```
   - 字の形は見本の書体 (`HANDFONT_SAMPLE_FONT`．日本の字体) から，書きぶりは書いた漢字 `--refs` 字 (4〜16 で差はほとんど無い) から取る．
   - 出力は 128px なので，灰色のまま拡大してから 2 値にし，線の太さ・大きさ・位置を書いた漢字の中央値に合わせて `out/cells/ml/` に書く．
   - 書いた字・固定した字・評価で × にした字 (`data/ml_skip.txt`) は作らない．
3. 評価 (7 と同じ流れ．`--source ml` を付ける):
   ```
   python -I ${CLAUDE_SKILL_DIR}/scripts/review.py pdf --source ml --out out/review/ml.pdf
   python -I ${CLAUDE_SKILL_DIR}/scripts/review.py read out/review/ml.pdf
   ```
   枠には候補を大きく，組み立ての字があれば右下に小さく添える．◯ の字は `out/cells/approved/` に固定し (組み立ての字より優先)，
   × の字は `data/ml_skip.txt` に足して候補を消す．`status.py` の印は「AI 候補」．
4. 線は本物より均一で整いすぎる (手書きの強弱・かすれは出ない)．本文に混ぜて浮かないかを `sample.py` で見てもらう．

## 8. 手で書く字を足す (追加の段)

組み立てより書くほうが速い・確かな字を，追加の段のテンプレートにする．

```
python -I ${CLAUDE_SKILL_DIR}/scripts/plan_write.py --stage extra1 --to-write --max-strokes 6   # 評価で外した字 + 6 画以下
python -I ${CLAUDE_SKILL_DIR}/scripts/plan_write.py --stage extra2 --freq                       # 残りを新聞の頻度の高い順に
python -I ${CLAUDE_SKILL_DIR}/scripts/make_template.py --stage extra1
python -I ${CLAUDE_SKILL_DIR}/scripts/ingest.py --stage extra1 --scan <届いた PDF> --move   # 書いたら (4 と同じ)
```

- **画数の少ない字 (目安 6 画以下) は組み立てずに書く**．部品を並べると部分のあいだが空き，書くほうが速い．
- **組み直しても使えない字は書く**．
- 頻度順の段は前のページほどよく使う字なので，**どこまで書くかはユーザが決める**．
  書かなかった字 (ほぼ使わない字) は `data/skip.txt` に入れると，以後どの選び方でも出てこない．
- 書いた字は，その字の組み立てより優先してフォントに入る．書いた字は部品の出どころにもなるので，`ingest.py` は組み立ても回し直す．
  組み直して新しく組めた字は `review.py pending` に出るので，7 の評価に回す．
- フォントは弱い順に重ねる: 組み立て (未評価) → 固定した字 → 書いた字．未評価の組み立ての字を入れたくなければ `trace_font.py --no-pending`．
- **書いた字も点検する**: ゴミ (浮いた点)・突き抜け (枠の端で切れた線)・離れ (本体から離れた画) を `out/qa/` の一覧とフォントの試し刷りで見る．

## 進め方の注意 (試作で分かったこと)

- **PDF にタブレットのペンで直接書いた** (Ink 注釈) ときは，切り出しが線のデータを使う (画像にしない)．
  画像にすると，黒以外の色 (緑など) の線は薄くて拾えず，枠の外へ出た線の先が切れる．画像で切り出す (`--raster`) なら `--no-align` を付ける
  (四隅の印を探すと，書いた線を印と取り違えてページ全体がずれることがある)．
- ユーザは評価の PDF の枠の外 (字の右など) に，書き直した字を書き添えることがある．読み取りの結果と合わない字があれば PDF を見て確かめる．
- テンプレートや評価の PDF は**色で区別しない**．白黒の画面や印刷で見る人がいる．明るさ (薄い字・黒い字) か線の太さで分ける．
- 評価や書き込みを頼むときは，**何に印を付けるか (使える字か，使えない字か)** と，保存したら知らせてほしいことを伝えて止める．

## 動作確認

`python tests/test_handwriting_font.py` (偽の筆跡でテンプレートから TTF まで通す．小さな IDS で組み立てと評価の読み取りも試す．`potrace` などが無ければ通しの試験は飛ばす)．

## スクリプト

- 文字表とテンプレート: `chars.py`・`make_template.py`・`plan_write.py` (追加の段の字)・`make_parts_template.py`
- 取り込みと状態: `ingest.py` (取り込みからフォントまで 1 本)・`status.py` (字ごとの状態)
- 切り出しとフォント: `extract_cells.py`・`trace_font.py`・`polish_font.py`・`sample.py`
- 組み立てと評価: `fetch_data.py`・`compose.py`・`composelib.py`・`review.py`・`eval_compose.py`
- AI の候補 (任意): `ml_generate.py` (MX-Font．別の環境で動かす．MX-Font 本体と重みは含まない)
- 共通・試験: `common.py`・`make_fake.py` (試験用の偽の筆跡)

`data/joyo.txt` は常用漢字 2,140 字 (Unicode の Unihan データベースの `kJoyoKanji`)．
`fetch_data.py` で取るデータ (作業フォルダの `data/ext/`．フォントには含まれない):
cjkvi-ids の `ids.txt` (CHISE 由来．GPL v2)・Unihan の `Unihan_IRGSources.txt` (総画数)・KANJIDIC2 (EDRDG．CC BY-SA 4.0．新聞の頻度)．
