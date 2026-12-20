#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""サイトの作りの検査。壊れていたら終了コード1。

    python check_site.py           ローカルだけを見る（push 前はこちら）
    python check_site.py --live    本番の配信も見る（push とデプロイのあと）

なぜこれが必要か:
  2026-12-06、題名から日本語が消えるという不具合を出した。原因は
  「2文字以上の漢字の並びを消す」という同じ規則が build_static.py /
  catalog.html / index.html の3箇所に写してあり、1箇所だけ直したこと。
  しかも正規表現の書き方が微妙に違っていたので grep でも見つからなかった。
  「財布」1,766件が検索で0件になっていた。

  同じ型の事故を機械で止めるための検査をここに集める。
  ビルド後・コミット前に走らせる。
"""
import glob
import io
import json
import os
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.abspath(__file__))

# \uXXXX の形を組む。そのまま書くと編集スクリプトで潰れる
def u(*cps):
    return "".join(chr(92) + "u" + c for c in cps)
os.chdir(ROOT)

NG = []
OK = 0
LIVE = "--live" in sys.argv          # 本番を取りに行くのは明示したときだけ。
SITE = "https://pandora-doj.pages.dev/"


def ok(msg):
    global OK
    OK += 1
    print("  OK   %s" % msg)


def ng(msg):
    NG.append(msg)
    print("  ★NG  %s" % msg)


def read(p):
    return io.open(p, encoding="utf-8", errors="replace").read()


# PC 側の拡縮の定義。fluid_css.py の SCALE_W と揃える。
# **1920 ではない。** 1600 にした理由は fluid_css.py の SCALE_W の注を読むこと。
# 3箇所（product.css・生成ページ・fluid_css 本体）で見るので1つにまとめてある。
# 写し取ると、一部だけ直して残りが黙ってすり抜ける。
_UNIT_PC = "min(1px,100vw/1600)"


# 2026-12-13、商品ページの CSS を /product.css へ外に出した。
# ページの中だけ見ると「配色が無い」と誤報するので、
# <link> を辿った先も含めた文字列で見る。
def read_with_css(path):
    t = read(path)
    for href in re.findall(r'<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"', t):
        f = href.lstrip("/")
        if os.path.exists(os.path.join(ROOT, f)):
            t += read(f)
    return t


# カタログを見せる面。ツール系（独自配色）は含めない
SURFACES = ["index.html", "catalog.html", "search.html"]
GENERATED = ["popular/index.html", "luxury/index.html",
             "category/sneakers/index.html", "brand/nike/index.html"]



def page_script(s):
    """ページ自身のインライン <script>（init() を持つもの）の match を返す。

    head に配色用の <script> が増えたので、最初の <script> を取ると
    そちらに当たる。init() を持つ方だと明示して狙う。
    """
    for m in re.finditer(r"<script>\n(.*?)\n</script>", s, re.S):
        if "function init(" in m.group(1):
            return m
    return None


_JS_CACHE = []


def page_js():
    """ページが <script src="/x.js"> で読み込む JS を、出た順に集める。

    **ファイル名を直書きしないこと。** 項目5（定義のない関数）と項目10（構文）が
    どちらも `catalog-ui.js` を名指ししていたせいで、共有ファイル
    /oopbuy-link.js を足したとき両方が取りこぼした（項目5 は誤検知で落ち、
    項目10 は新しいファイルを一度も見なかった）。読み込み元から引くこと。
    """
    if _JS_CACHE:
        return _JS_CACHE
    for p in sorted(glob.glob("*.html")) + GENERATED:
        if not os.path.exists(p):
            continue
        for src in re.findall(r'<script[^>]+src="/([^"?]+\.js)"', read(p)):
            if src not in _JS_CACHE:
                _JS_CACHE.append(src)
    return _JS_CACHE

# ───────────────────────────────────────────────
print("\n[1] 題名から日本語を消す規則が残っていないか")
# ───────────────────────────────────────────────
# 探すのは「漢字の範囲指定を含む文字クラス」。価格表記の中の単独の「元」は
# 範囲ではないので引っかからない。表記揺れ（一 形式 / 生の文字）の両方を見る
KANJI_RANGE_SRC = ("一-鿿", "㐀-䶿", "豈-﫿", "぀-ヿ",
                   "u4e00-", "u3400-", "4E00-9FFF", "4e00-9fff")


def strips_kanji_run(frag):
    """漢字の範囲を含む文字クラスが入っていれば True。"""
    return any(k in frag for k in KANJI_RANGE_SRC)
for p in ["build_static.py", "catalog-ui.js"] + SURFACES:
    if not os.path.exists(p):
        continue
    s = read(p)
    hits = []
    for m in re.finditer(r"(?:\.replace\(|re\.sub\(|\bsub\()([^\n]{0,120})", s):
        frag = m.group(1)
        if strips_kanji_run(frag):
            hits.append(frag[:80])
    if hits:
        ng("%s に漢字を消す操作が %d 件: %s" % (p, len(hits), hits[0]))
    else:
        ok("%s — 漢字を消す操作なし" % p)


# ───────────────────────────────────────────────
print("\n[2] 題名の整形が日本語を保つか（3つの実装すべて）")
# ───────────────────────────────────────────────
SAMPLES = [
    ("Louis Vuitton 財布 M13901-1", "財布"),
    ("ROLEX 腕時計 自動巻き", "腕時計"),
    ("NIKE 帽子 刺繍ロゴ", "帽子"),
]
# build_static.py の clean_title
try:
    sys.path.insert(0, ROOT)
    import importlib.util
    spec = importlib.util.spec_from_file_location("_bs", "build_static.py")
    _bs = importlib.util.module_from_spec(spec)
    _bs.__name__ = "_bs"
    spec.loader.exec_module(_bs)
    bad = [(raw, w) for raw, w in SAMPLES if w not in _bs.clean_title(raw)]
    if bad:
        ng("build_static.py clean_title が落とす語: %s" % bad)
    else:
        ok("build_static.py clean_title — 日本語を保つ")
except Exception as e:
    ng("build_static.py を読み込めない: %s" % e)


# ───────────────────────────────────────────────
print("\n[3] 絞り込みUIの部品が各ページに揃っているか")
# ───────────────────────────────────────────────
CONTROLS = {
    "chips": "カテゴリ chips",
    "modes": "並べ方のモード", "mode-hint": "モードの説明文",
    # 価格（p1 / p2）と QC写真の枚数（qc）は 2026-12-08 に利用者の指示で消した。
    # 消した部品を「無い」と言わないよう、ここからも外してある。
    # 戻すときは catalog-ui.js の getFiltered / pinFirst / resetFilters と
    # 変更の束ね（['ch','so']）、test_ui.js の CASES / BASELINE も一緒に戻す。
    "br": "ブランド", "ch": "仕入先",
    "se": "セラー", "so": "並び",
    "count": "件数", "grid": "グリッド", "search": "検索語の保持",
}
for p in ("index.html", "catalog.html"):
    s = read(p)
    miss = [v for k, v in CONTROLS.items() if ('id="%s"' % k) not in s]
    if miss:
        ng("%s に無い部品: %s" % (p, "・".join(miss)))
    else:
        ok("%s — %d 個の部品すべてあり" % (p, len(CONTROLS)))
    if 'class="rst"' not in s:
        ng("%s にリセットボタンが無い" % p)

# catalog-ui.js が読む要素が両ページに在るか。
# 共有JSは document.getElementById('x').value のようにそのまま使うことが
# あり、部品を1つ消して JS 側を直し忘れるとそこで TypeError になって
# 一覧が丸ごと白くなる。2026-12-08 に価格（p1/p2）と QC枚数（qc）を
# 消したときに入れた検査。
#
# 2026-12-11 に「使い方で分ける」形に変えた。スマホの絞り込み引き出し
# （filt-btn / bar-rest / sheet-ov / filt-badge / filt-n）は catalog.html
# だけの部品で、index.html は .drawer の別実装を持っている。以前の形は
# 「JS が読む id は両ページに在れ」だったので、片方だけの部品を足すと
# 必ず落ちた。免除の一覧を手で持つと今度は本当の抜けも免除してしまう。
#
# そこで JS の書き方から機械的に決める:
#   getElementById('x'). と直に点を続けている  → 無いと即 TypeError。両方に必須
#   いったん変数に受けている                   → 門番を書けるので片方でよい
# 直に点を続けている 8 個（br/ch/chips/count/grid/se/search/so）は今も
# 両ページに在るので、この変更で緩むものは無い。変数に受けた側も、
# どちらのページにも無ければ綴り間違いとして落とす。
# 門番そのものは (c4) で関数ごとに見ている。
# JS が自分で作るので HTML に書かれていない。無くて当たり前。
# tabbar-fab は tabbar.js（全ページ共通の1本）が組み立てる。markup を
# 各ページに焼くと商品ページ 19,217枚で 80MB 増えるのでそうしていない。
MADE_BY_JS = {"load-more-wrap", "tabbar-fab"}
if os.path.exists("catalog-ui.js"):
    js = read("catalog-ui.js")
    js = re.sub(r"/\*[\s\S]*?\*/", " ", js)
    js = re.sub(r"(?m)//.*$", "", js)
    every = set(re.findall(r"getElementById\('([^']+)'\)", js)) - MADE_BY_JS
    direct = set(re.findall(r"getElementById\('([^']+)'\)\s*\.", js)) - MADE_BY_JS
    stored = sorted(every - direct)
    pages = {p: read(p) for p in ("index.html", "catalog.html") if os.path.exists(p)}
    for p, s in pages.items():
        gone = [i for i in sorted(direct) if ('id="%s"' % i) not in s]
        if gone:
            ng("catalog-ui.js が直に使う要素が %s に無い: %s（消すなら JS も直す）"
               % (p, "・".join(gone)))
        else:
            ok("%s — catalog-ui.js が直に使う %d 個の要素はすべて在る"
               % (p, len(direct)))
    nowhere = [i for i in stored
               if not any(('id="%s"' % i) in s for s in pages.values())]
    if nowhere:
        ng("catalog-ui.js が探す要素がどのページにも無い: %s（綴り違いか消し忘れ）"
           % "・".join(nowhere))
    else:
        ok("変数に受けている %d 個も、少なくとも片方のページに在る" % len(stored))


# ───────────────────────────────────────────────
print("\n[4] 旧レイアウトの残骸が markup に無いか")
# ───────────────────────────────────────────────
OLD = {"sidebar": 'class="sidebar', "drawer": 'id="drawer"',
       "view-toggle": "view-toggle", "cat-bar": 'class="cat-bar',
       "brand-az": 'id="brand-az', "active-filters": 'id="active-filters"',
       "card-tags": 'class="card-tags"'}
for p in ("index.html", "catalog.html"):
    s = read(p)
    body = re.sub(r"<style>.*?</style>", "", s, flags=re.S)
    left = [k for k, v in OLD.items() if v in body]
    if left:
        ng("%s の markup に旧レイアウト: %s" % (p, left))
    else:
        ok("%s — 旧レイアウトなし" % p)

# モデル（シリーズ）別の「帯」。2026-05-18 に作り、2026-12-07 に利用者の
# 指示で削除し、2026-12-11 に利用者の指示で復元した。
# 復元の理由は利用者の言葉で「帯があるのはスニーカーのみだから、スニーカーに
# 絞り込みを行った際に帯で表示しなければ非常に使いにくい」。
#
# 2026-12-07 に消したときの理由は2つあり、どちらも復元のときに対処した。
# ここはその対処が消えていないかを見る（＝また消される理由を作らない）。
#   1. 「列の途中に横長の帯が挟まって並びが断ち切られる」
#      → カード/帯 のトグルを戻した。#views と setView が要る
#   2. 「件数表示とタイルの数が合わない（19,264 対 17,434）」
#      → 件数は商品の実数 pageItems.length のまま（それは正しかった）。
#        タイルを数える pageGroups.length にすり替えてはいけない。
#        代わりに #band-note で畳んだ内訳を併記する
ui = read("catalog-ui.js")
flat_ui = ui.replace(" ", "")
bad = []
for fn in ("makeModelGroupCard", "buildPageGroups", "bandSummary",
           "buildViewBar", "setView", "restoreView"):
    if ("function %s(" % fn) not in ui:
        bad.append("%s が無い" % fn)
if "VIEWS={" not in flat_ui:
    bad.append("VIEWS の定義が無い")
if "DEFAULT_VIEW='groups'" not in flat_ui:
    bad.append("既定が帯(groups)でない")
if "pdra_view" not in ui:
    bad.append("選んだ並べ方を localStorage に残していない")
# appendPage はタイルを pageGroups から出す（pageItems から出すと帯が消える）
m = re.search(r"^function appendPage\(grid\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("appendPage が無い")
elif "pageGroups.slice" not in m.group(1).replace(" ", ""):
    bad.append("appendPage が pageGroups を並べていない（帯が出ない）")
# applyFilters: viewMode で pageGroups を作り、件数は pageItems の数を出す
m = re.search(r"^function applyFilters\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("applyFilters が無い")
else:
    b = m.group(1).replace(" ", "")
    if "bandsOn()?buildPageGroups" not in b:
        bad.append("applyFilters が bandsOn() を見て帯を作っていない")
    if "count').textContent=pageItems.length" not in b:
        bad.append("件数が商品の実数(pageItems.length)でない")
    if "pageGroups.length.toLocaleString()" in b:
        bad.append("件数がタイルの数(pageGroups.length)になっている")
    if "band-note" not in b or "bandSummary" not in b:
        bad.append("帯で畳んだ内訳(#band-note)を出していない")
# トグルと併記欄の受け皿が両ページにあるか
for pg in ("index.html", "catalog.html"):
    h = read(pg)
    if 'id="views"' not in h:
        bad.append("%s に カード/帯 のトグル(#views)が無い" % pg)
    if 'id="band-note"' not in h:
        bad.append("%s に #band-note が無い" % pg)
if bad:
    ng("モデル別の帯: %s" % "・".join(bad))
else:
    ok("モデル別の帯 — トグルあり・件数は商品の実数・畳んだ内訳を併記")

# 帯は「絞り込んでいるとき」だけ出す。2026-12-12 の利用者の指示
# 「帯は絞り込みをしていない状態で表示しないでください」。
# 絞り込まずに眺めている最中に横長の帯が列に挟まると並びが断ち切られる。
# それは 2026-12-07 に帯ごと消されたときの理由1そのものだった。
# 絞り込んでいなければ カード/帯 のトグルも押す意味が無いので出さない。
bad = []
m = re.search(r"^function hasFilter\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("hasFilter() が無い")
else:
    body = m.group(1)
    for need, why in (("selCats", "カテゴリ"), ("selBrands", "ブランド"),
                      ("selSellers", "仕入先"), ("'search'", "検索語"),
                      ("'ch'", "仕入先の経路")):
        if need not in body:
            bad.append("hasFilter が%sを見ていない" % why)
    # 並び(#so)は絞り込みではない。数えると「並べ替えただけで帯が出る」
    if "'so'" in body:
        bad.append("hasFilter が並び(#so)を数えている")
m = re.search(r"^function bandsOn\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("bandsOn() が無い")
else:
    b = m.group(1).replace(" ", "")
    if "viewMode==='groups'" not in b:
        bad.append("bandsOn が カード/帯 の選択を見ていない")
    if "hasFilter()" not in b:
        bad.append("bandsOn が絞り込みの有無を見ていない")
m = re.search(r"^function syncViewBar\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("syncViewBar() が無い")
elif "hidden=!hasFilter()" not in m.group(1).replace(" ", ""):
    bad.append("syncViewBar が hidden を絞り込みの有無から決めていない")
m = re.search(r"^function applyFilters\(\)\{(.*?)^\}", ui, re.M | re.S)
if m and "syncViewBar()" not in m.group(1):
    bad.append("applyFilters が syncViewBar を呼んでいない（トグルが残る）")
m = re.search(r"^function pinFirst\(items\)\{(.*?)^\}", ui, re.M | re.S)
if m and "hasFilter()" not in m.group(1):
    bad.append("pinFirst が hasFilter を使っていない（同じ3条件の書き写しが戻った）")
# hidden 属性だけでは .views の display:inline-flex に負ける
for pg in ("index.html", "catalog.html", "build_static.py"):
    if ".views[hidden]{display:none}" not in read(pg):
        bad.append("%s に .views[hidden]{display:none} が無い" % pg)
if bad:
    ng("帯は絞り込み中だけ: %s" % "・".join(bad))
else:
    ok("帯は絞り込んでいるときだけ出る（トグルもそのときだけ出す）")

# スマホで帯のモデル名が読めるか。2026-12-12、390px で実測したら
# .model-band-name に渡っていた幅が 0〜20px しか無く（「XLシリーズ+その他」が
# 消え、「Air Max」が切れていた）、利用者から
# 「どのモデルか判別できません」と指摘された。
# 直し方は「見出しの文字側を .model-band-text でひとまとめにして、
# スマホだけ折り返す」。1段目がブランドとモデル名、2段目がバッジと矢印。
# 幅そのものは node measure_ui.mjs が測る。ここは何が効いているかを見る。
def _rule(text, sel, nth=-1):
    """sel{ … } の中身を返す。nth=-1 で最後のもの（= スマホの上書き）"""
    idx = [mm.start() for mm in re.finditer(re.escape(sel) + r"\{", text)]
    if not idx:
        return None
    i = idx[nth]
    return text[i:text.index("}", i)]

bad = []
# 文字列が「どこかに有る」だけでは通してはいけない。コメントに
# .model-band-text と書いただけで通る検査になっていた（わざと壊して発見）。
# makeModelGroupCard が実際に組む markup だけを見る。
m = re.search(r"^function makeModelGroupCard\(.*?\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("makeModelGroupCard が無い")
else:
    _code = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)
    _code = re.sub(r"(?m)^\s*//.*$", "", _code)
    if '<div class="model-band-text">' not in _code:
        bad.append("makeModelGroupCard が .model-band-text で包んでいない")
    elif "</div></div>" not in _code:
        bad.append("makeModelGroupCard が .model-band-text を閉じていない")
for pg in ("index.html", "catalog.html", "build_static.py"):
    t = read(pg)
    pc = _rule(t, ".model-band-text", 0)
    if pc is None:
        bad.append("%s に .model-band-text が無い" % pg)
        continue
    # PC は今までと同じ1行。display:flex と flex:1 が無いと見出しが崩れる
    if "display:flex" not in pc or "flex:1" not in pc:
        bad.append("%s の .model-band-text が1行の並びでない" % pg)
    sp = _rule(t, ".model-band-text", -1)
    if sp is pc or "flex-wrap:wrap" not in sp:
        bad.append("%s のスマホで見出しが折り返さない" % pg)
    nm = _rule(t, ".model-band-name")
    if nm is None or "white-space:normal" not in nm:
        bad.append("%s のスマホでモデル名が1行固定のまま" % pg)
    elif "-webkit-line-clamp:2" not in nm:
        bad.append("%s のスマホでモデル名が2行まで折り返せない" % pg)
    mt = _rule(t, ".model-band-meta")
    if mt is None or "flex:1 1 100%" not in mt:
        bad.append("%s のスマホでバッジが別の段に降りない" % pg)
    ar = _rule(t, ".model-band-arrow")
    if ar is None or "margin-left:auto" not in ar:
        bad.append("%s のスマホで矢印が右端へ寄らない" % pg)
if bad:
    ng("スマホの帯の見出し: %s" % "・".join(bad))
else:
    ok("スマホでも帯のモデル名に幅が渡る（見出しを2段にして1段目を明け渡す）")

# 「未分類」の帯。2026-12-12 の利用者の指示
# 「シリーズ分けされていないスニーカーは帯表示に切り替えた際に浮いて
#   しまいます。新たに未分類という帯を作成し、一番下に表示してください」
# 帯が1本も無いとき（バッグ・財布など model を持たないカテゴリ）は作らない。
# 作ると帯が1本あるだけで商品が1つも見えない画面になる。
bad = []
if "REST_BAND='未分類'" not in ui.replace(" ", ""):
    bad.append("REST_BAND='未分類' が無い")
m = re.search(r"^function buildPageGroups\(items\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("buildPageGroups が無い")
else:
    b = m.group(1).replace(" ", "").replace("\n", "")
    if "rest.push(p)" not in b:
        bad.append("シリーズの無い商品を取り分けていない")
    if "groups.push({type:'group',name:REST_BAND,items:rest,rest:true})" not in b:
        bad.append("「未分類」の帯を作っていない")
    elif b.index("items.forEach") > b.index("name:REST_BAND"):
        bad.append("「未分類」を並びの途中に入れている（一番下に置くこと）")
    # 1件しかない model はシリーズではない（「NB530 1件」の帯を作らない）
    if "if(v.length>1)folded+=v.length" not in b:
        bad.append("1件しかない model をシリーズとして数えている")
    if "if(g&&g.length>1)" not in b:
        bad.append("1件しかない model を帯にしている（未分類へ入れること）")
    # シリーズに入る商品の方が少なければ畳まない。Tシャツ 2,985件のうち
    # シリーズは6件しかないので、畳むと「帯1本 + 未分類2,979件」になる
    if "if(folded<items.length-folded)" not in b:
        bad.append("シリーズが少数でも畳んでいる（商品が1つも見えない画面になる）")
    if "returnitems.map(p=>({type:'item',product:p}))" not in b:
        bad.append("畳まないときにふつうのカードへ戻していない")
m = re.search(r"^function bandSummary\(groups\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("bandSummary が無い")
else:
    b = m.group(1).replace(" ", "")
    if "g.rest" not in b or "rest+=" not in b:
        bad.append("bandSummary が「未分類」を別に数えていない")
    if "series++" in b and "if(g.rest)" not in b:
        bad.append("「未分類」をシリーズとして数えている")
m = re.search(r"^function appendPage\(grid\)\{(.*?)^\}", ui, re.M | re.S)
if m and "makeModelGroupCard(g.name,g.items,g.rest)" not in m.group(1).replace(" ", ""):
    bad.append("appendPage が「未分類」の印を渡していない")
m = re.search(r"^function makeModelGroupCard\(.*?\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("makeModelGroupCard が無い")
else:
    b = m.group(1).replace(" ", "")
    if "isRest" not in b:
        bad.append("makeModelGroupCard が「未分類」を区別していない")
    if "if(!isRest&&rep.image" not in b:
        bad.append("「未分類」にサムネイルを出そうとしている（寄せ集めの1枚になる）")
    if "brand=isRest?'':" not in b:
        bad.append("「未分類」にブランドタグを出そうとしている")
    if "if(isRest)return;" not in b:
        bad.append("「未分類」にバッチの切り替えを出そうとしている")
    # 中のカードは開いたときに作る。未分類を足してタイルが 1,290→14 になり、
    # 48件ずつの無限スクロールが効かなくなったので、先に全部作ると
    # 最初の描画で 709〜1,277枚を組むことになる
    if "if(open&&!filled)fill();" not in b:
        bad.append("帯の中のカードを開いたときに作っていない")
    if "if(firstBatch){bItems.forEach" in b:
        bad.append("帯の中のカードを先に全部作っている（最初の描画が重くなる）")
m = re.search(r"^function applyFilters\(\)\{(.*?)^\}", ui, re.M | re.S)
if m and "b.rest" not in m.group(1):
    bad.append("#band-note に「未分類」の件数を併記していない")
for pg in ("index.html", "catalog.html", "build_static.py"):
    t = read(pg)
    if ".model-group-rest .model-band-header{border-style:dashed}" not in t:
        bad.append("%s に「未分類」の帯の見分け（破線）が無い" % pg)
    # 開いたときは実線。破線の見出しに実線の本体がぶら下がると雑に見える
    if ".model-group-rest.open .model-band-header{border-style:solid}" not in t:
        bad.append("%s で開いた「未分類」の枠が破線のまま" % pg)
    if ".model-batch-bar:empty{display:none}" not in t:
        bad.append("%s で空のバッチ欄が場所を取る" % pg)
if bad:
    ng("「未分類」の帯: %s" % "・".join(bad))
else:
    ok("シリーズの無い商品は「未分類」の帯にまとめて一番下に置く（中身は開いたときに作る）")

# コスパの並び。2026-12-13。
# 点（QC写真1枚あたりの価格）の高い順にそのまま並べていたので、
# 8回開いても 23種類しか出ず、うち22種類は毎回出ていた（実測）。
# モードは localStorage に覚えるので、一度コスパを選んだ人は
# 以後ずっと同じ24枚を見続けることになっていた。
bad = []
m = re.search(r"if\(MODES\[uiMode\]\.randomOrder\)\{(.*?)\n  \}", ui, re.S)
if not m:
    bad.append("品質優先のランダムが無くなった")
_i = ui.find("const sc=p=>{")
_tail = ui[_i:_i + 1400] if _i >= 0 else ""
if _i < 0:
    bad.append("コスパの点の出し方が無い")
else:
    flat = _tail.replace(" ", "").replace("\n", "").replace("\r", "")
    # 点の順にそのまま並べると、毎回同じ24枚しか出ない
    if "sa!==sb" in flat or "sb-sa" in flat:
        bad.append("点の順にそのまま並べている（毎回同じ24枚になる）")
    if "Math.pow(Math.random(),1/" not in flat:
        bad.append("抽選になっていない")
    if "constscored=[],rest=[]" not in flat:
        bad.append("点のある商品と無い商品を分けていない")
    # 点が無いほうも固定だった（価格の昇順）。そちらも抽選にする
    if "1000/Math.max(Number(p.price_jpy)" not in flat:
        bad.append("点が無い商品の並びが固定のまま")
if bad:
    ng("コスパの並び: %s" % "・".join(bad))
else:
    ok("コスパは点が高いほど前に出やすい抽選（実測 23種類→85種類／毎回出る 22→1件）")

# 商品ページの CSS を外に出したこと。2026-12-13。
# 19,217枚に同じ 6,936バイトを埋めていて、重複だけで 127MB あった。
# 213MB → 85MB。以後 CSS を直すのに全ビルドが要らない。
bad = []
_bs2 = read("build_static.py")
if not re.search(r'^PRODUCT_CSS = """', _bs2, re.M):
    bad.append("PRODUCT_CSS が無い")
if "def build_product_css(" not in _bs2:
    bad.append("build_product_css が無い")
if not re.search(r'^[ \t]*_css_n = build_product_css\(ROOT / "product\.css"\)', _bs2, re.M):
    bad.append("main が呼んでいない（次のビルドで古いまま残る）")
if not os.path.exists(os.path.join(ROOT, "product.css")):
    bad.append("product.css が無い")
else:
    _pc = read("product.css")
    # 中身が本物か。空ファイルを置いても気づけるように芯を見る
    for need, why in (("--ui-unit:" + _UNIT_PC, "拡縮の定義"),
                      ("html[data-theme=dark]", "配色の切り替え"),

                      (".btn-primary{", "購入ボタン")):
        if need not in _pc:
            bad.append("product.css に%sが無い" % why)
    # .product-wrap は @media の中にもある。1箇所だけ残っていても気づけるよう数で見る
    if _pc.count(".product-wrap{") < 2:
        bad.append("product.css に商品ページ固有の並べ方が無い"
                   "（%d 箇所しか無い）" % _pc.count(".product-wrap{"))
    # 素の px を数えるのは筋が悪い。--ui-unit の定義や
    # max(14px,...) の下限は正しい px だ。
    # 正本どおりかどうかは、fluidize を通して変わらない
    # ことで見る（冪等なので二度通しても同じ）。
    try:
        sys.path.insert(0, ROOT)
        from fluid_css import fluidize as _fl
        if _fl(_pc) != _pc:
            bad.append("product.css が unit 形式になっていない"
                       "（build_product_css を通さずに書いた）")
    except ImportError:
        pass
# 抜き取って、埋め込みに戻っていないこと
_smp = sorted(glob.glob("products/*.html"))[:60]
_inline = [p for p in _smp if "<style>" in read(p)]
_nolink = [p for p in _smp if 'href="/product.css"' not in read(p)]
if _inline:
    bad.append("%d/%d 枚がまだ CSS を埋め込んでいる" % (len(_inline), len(_smp)))
if _nolink:
    bad.append("%d/%d 枚が product.css を読んでいない" % (len(_nolink), len(_smp)))
if bad:
    ng("商品ページの CSS: %s" % "・".join(bad))
else:
    _sz = sum(os.path.getsize(f) for f in glob.glob("products/*.html")) / 1048576
    ok("商品ページの CSS は /product.css 1本（%d枚で合計 %.0fMB。前は 213MB）"
       % (len(glob.glob("products/*.html")), _sz))

# ヘッダーが横に送れることを見せる。2026-12-13。
# 390px で 6本中3本（商品検索・ツール・Oopbuy）と配色ボタン、
# 計 282px 分が画面の外に居るのに、合図が何も無かった。
bad = []
_ct = read("click-tracker.js")
if "nav-inner" not in _ct:
    bad.append("click-tracker.js が印を付けていない")
else:
    for need, why in (("classList.toggle('sc-right'", "右端の印"),
                      ("classList.toggle('sc-left'", "左端の印"),
                      ("max - x > 4", "末尾まで送っても薄いまま")):
        if need not in _ct:
            bad.append("%sが無い" % why)
    if "addEventListener('scroll', mark)" not in _ct:
        bad.append("送っている最中に付け替えていない")
for where in ("build_static.py", "index.html"):
    if ".nav-inner.sc-right{" not in read(where):
        bad.append("%s に右端を薄くする規則が無い" % where)
# 生成ページに届いているか
_smp2 = sorted(glob.glob("products/*.html"))[:20]
_miss2 = [p for p in _smp2 if ".nav-inner.sc-right{" not in read_with_css(p)]
if _miss2:
    bad.append("生成ページ %d/%d 枚に届いていない" % (len(_miss2), len(_smp2)))
if bad:
    ng("ヘッダーを横に送れること: %s" % "・".join(bad))
else:
    ok("ヘッダーも送れる側の端が薄くなる（スマホで 282px 分が外に居た）")

# 出品の消えた商品を外す。2026-12-13 の UX 監査。
# build_static.py の main() は「Taobao の購入リンクがあるのに価格が無い」
# 1,505件 を除いてから生成ページを作っていたのに、/catalog と / は
# products.json をそのまま読んでいたので、生成ページに無い商品が
# カタログに出ていた（商品ページの無いカード 1,471枚はこれが全部）。
# 2つの条件がずれると件数が食い違うので、両方を見る。
bad = []
if "function isDeadListing(" not in ui:
    bad.append("isDeadListing が無い")
else:
    m = re.search(r"^function isDeadListing\(p\)\{(.*?)^\}", ui, re.M | re.S)
    code = (m.group(1) if m else "").replace(" ", "")
    if "if(p.price_jpy)returnfalse" not in code:
        bad.append("価格があるものまで消しかねない")
    if "taobao.com" not in code:
        bad.append("Taobao を見ていない")
    if "includes('taobao.com')" not in code:
        bad.append("部分一致になっていない（build_static.py は netloc の部分一致）")
if "function dropDeadListings(" not in ui:
    bad.append("dropDeadListings が無い")
for pg in ("index.html", "catalog.html"):
    if "dropDeadListings(data.products" not in read(pg):
        bad.append("%s が通していない" % pg)
# build 側の条件。片方だけ直すと件数が食い違う
_bs = read("build_static.py")
if '"taobao.com" in urlparse(url).netloc.lower()' not in _bs:
    bad.append("build_static.py の _is_taobao が変わった（JS 側も直すこと）")
if not re.search(r'if not \(_is_taobao\(p\.get\("purchase", ""\)\) and not p\.get\("price_jpy"\)\)', _bs):
    bad.append("build_static.py の除外条件が変わった（JS 側も直すこと）")
# 実データで突き合わせる。生きている商品は全部ページがあるはず
import json as _json
from urllib.parse import urlparse as _up
_items = _json.loads(read("products.json"))["products"]
def _dead(p):
    u = p.get("purchase", "")
    return bool(u) and "taobao.com" in _up(u).netloc.lower() and not p.get("price_jpy")
_live = [p for p in _items if not _dead(p)]
_pages = set(f[:-5] for f in os.listdir(os.path.join(ROOT, "products"))
             if f.endswith(".html"))
def _uid(p):
    m = re.search(r"/albums/(\d+)", str(p.get("yupoo") or ""))
    return m.group(1) if m else (str(p["pid"]) if p.get("pid") else None)
_miss = sum(1 for p in _live if _uid(p) and _uid(p) not in _pages)
if _miss:
    bad.append("生きているのに商品ページが無い商品が %d 件" % _miss)
if bad:
    ng("出品の消えた商品: %s" % "・".join(bad))
else:
    ok("出品の消えた商品 %d 件を外している（残り %d 件は全部ページがある）"
       % (len(_items) - len(_live), len(_live)))

# 価格の出ないカード。2026-12-13。
# 行ごと消えるとボタンが上に詰まり、0円なのか未取得なのか分からなかった。
bad = []
if "card-price-na" not in ui:
    bad.append("catalog-ui.js が印を付けていない")
if "価格未取得" not in ui:
    bad.append("「価格未取得」と書いていない")
if re.search(r"\n    :'';", ui):
    bad.append("まだ空で返している")
for pg in ("index.html", "catalog.html"):
    if ".card-price-na{" not in read(pg):
        bad.append("%s に配色が無い" % pg)
if ".card-price-na{" not in read("build_static.py"):
    bad.append("build_static.py の card_css に無い（次の全ビルドで消える）")
if bad:
    ng("価格の出ないカード: %s" % "・".join(bad))
else:
    ok("価格が取れていないカードは場所を空けて「価格未取得」と書く（415件）")

# 為替の但し書き。2026-12-13。
# 「1 CNY = 21 円で散算」… 21 は嘘（実際の中央値は 23.32、23.12〜23.87）で、
# 「散算」は「換算」の誤字だった。単一のレートは名乗れない。
_cat = read("catalog.html")
if "CNY = 21" in _cat:
    ng("為替の但し書き: まだ 1 CNY = 21 円 と書いている（実際の中央値は 23.32）")
elif "散算" in _cat or u("6563","7b97") in _cat:
    ng("為替の但し書き: 「散算」のまま（「換算」の誤字）")
elif ("換算した参考値" not in _cat
      and u("63db","7b97","3057","305f","53c2","8003","5024") not in _cat):
    ng("為替の但し書きが無い")
else:
    ok("為替は単一のレートを名乗らない（商品ごとに仕入時が違う）")

# ヒーローの死んだ数字。2026-12-13。
_idx = read("index.html")
if "stat-count" in _idx:
    ng("ヒーロー: 手書きの 8,015 が残っている（実数 19,779）")
elif "8,015" in _idx:
    ng("ヒーロー: 8,015 がどこかに残っている")
else:
    ok("ヒーローに誰も更新しない手書きの件数が無い")

# 横に送れる列の端を薄くする。2026-12-13 の UX 監査。
# .chips は overflow-x:auto で横に送れるが scrollbar-width:none で
# つまみを消してあるので、続きがあることが画面から分からなかった。
# 1440px の PC でカテゴリ20本のうち7本（759px 分）が画面の外に居て、
# その中に 財布1,757件・ジーンズ764件・ソックス626件 があった。
bad = []
if "function markScrollers(" not in ui:
    bad.append("markScrollers が無い")
else:
    m = re.search(r"^function markScrollers\(\)\{(.*?)^\}", ui, re.M | re.S)
    code = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S) if m else ""
    flat = code.replace(" ", "").replace("\n", "").replace("\r", "")
    if "classList.toggle('sc-right'" not in flat:
        bad.append("右端の印を付けていない")
    if "classList.toggle('sc-left'" not in flat:
        bad.append("左端の印を付けていない")
    # 端まで送ったら消すこと（いつも薄いと「送れる」の合図にならない）
    if "max-x>4" not in flat:
        bad.append("末尾まで送っても右端が薄いまま")
if "markScrollers();" not in ui:
    bad.append("buildChips が markScrollers を呼んでいない")
if "addEventListener('scroll',markScrollers)" not in ui.replace(" ", ""):
    bad.append("送っている最中に付け替えていない")
for pg in ("index.html", "catalog.html"):
    t = read(pg)
    if ".chips.sc-right{" not in t:
        bad.append("%s に右端を薄くする規則が無い" % pg)
    if ".chips.sc-left{" not in t:
        bad.append("%s に左端を薄くする規則が無い" % pg)
    # 覆いではなく mask。隣の絞り込みボタンにかぶらないため
    if ".chips.sc-right{-webkit-mask-image:linear-gradient" not in t:
        bad.append("%s が mask ではない" % pg)
    # 素の px を書かない（正本は fluid_css.py）
    if re.search(r"\.chips\.sc-right\{[^}]*\b28px\b", t):
        bad.append("%s が素の px を書いている" % pg)
if bad:
    ng("横に送れる列の端: %s" % "・".join(bad))
else:
    ok("横に送れる列は端が薄くなる（送れる側だけ。PC でカテゴリ7本が隠れていた）")

# 日本語で引けること。2026-12-13 の UX 監査。
# それまで検索は cleanTitle(title)+type+brand+seller の素の includes で、
# データはブランドもモデルも Latin。日本語のサイトなのに
#   ナイキ 0件 / NIKE 1,789件   ジョーダン 0件   シュプリーム 0件
#   ダンク 0件 / DUNK 144件     エアフォース 0件  黒 0件 / black 486件
# だった。商品タイトルの42%（8,992件）は日本語を1文字も含まない。
bad = []
for name in ("normQuery", "searchTerms"):
    if ("function %s(" % name) not in ui:
        bad.append("%s が無い" % name)
if "constJA_ALIAS={" not in ui.replace(" ", ""):
    bad.append("JA_ALIAS が無い")
else:
    m = re.search(r"const JA_ALIAS=\{(.*?)\n\};", ui, re.S)
    n = len(re.findall(r"'[^']+':'", m.group(1))) if m else 0
    if n < 100:
        bad.append("別名が %d 語しか無い（ブランドだけで116種ある）" % n)
# getFiltered の中身で見る。コメントに同じ字があっても通らないように
m = re.search(r"^function getFiltered\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("getFiltered が無い")
else:
    code = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)
    code = re.sub(r"(?m)^\s*//.*$", "", code)
    flat = code.replace(" ", "").replace("\n", "").replace("\r", "")
    if "constterms=searchTerms(" not in flat:
        bad.append("getFiltered が searchTerms を使っていない")
    if "terms.some(t=>hay.includes(t))" not in flat:
        bad.append("別名のどれかに当たるかを見ていない")
    if "CAT_JA[p.type]" not in flat:
        bad.append("日本語のカテゴリ名を探していない（「スニーカー」が0件になる）")
    if "(p.model||'')" not in flat:
        bad.append("model を探していない（「AF1」が3件になる）")
    # 1打ごとに組み直さない（21,284回 × 6連結で 43ms かかっていた）
    if "p._hay||(p._hay=" not in flat:
        bad.append("探す文字列を持ち回っていない（1打ごとに組み直すと 43ms）")
if bad:
    ng("日本語の検索: %s" % "・".join(bad))
else:
    ok("カナ・ひらがな・全角でも引ける（別名表＋日本語のカテゴリ名＋model）")

# 一覧のカードから商品ページへ行けること。2026-12-13 の UX 監査。
# それまで /catalog と / のカードは <div> で、中のリンクは Oopbuy（外部）と
# QC（外部）の2本だけだった。19,217枚ある商品ページがサイトの導線から
# 一度も参照されず、カードを押しても何も起きなかった。生成ページ
# （/category/ など）のカードは最初からリンクだったので、同じ見た目の
# カードが場所によって押せたり押せなかったりしていた。
#
# どの商品にページがあるかは JS では計算できない（select_product_pages が
# --product-page-limit で選ぶ）。実ファイルから作った一覧に載っているものだけ
# をリンクにする。一覧が実態とずれると 404 を量産するので、ここで突き合わせる。
bad = []
for name in ("productUid", "productUrl", "loadProductPages"):
    if ("function %s(" % name) not in ui:
        bad.append("%s が無い" % name)
if "PAGE_IDS" not in ui:
    bad.append("PAGE_IDS が無い")
# ページがあると分かっているものだけをリンクにする
if "PAGE_IDS.has(u)" not in ui.replace(" ", ""):
    bad.append("ページの有無を見ずにリンクしている（404 を作る）")
# 一覧が届く前にリンクを作らない
if "PAGE_IDS=null" not in ui.replace(" ", ""):
    bad.append("PAGE_IDS の初期値が null でない")
# 届いたあとに描き直す
if "if(renderedCount)applyFilters()" not in ui.replace(" ", ""):
    bad.append("一覧が遅れて届いたときに描き直していない")
# makeCard の中身で見る。コメントに同じ字があっても通らないように
m = re.search(r"^function makeCard\(p,i\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("makeCard が無い")
else:
    code = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)
    code = re.sub(r"(?m)^\s*//.*$", "", code)
    if 'a class="card-ph" href=' not in code:
        bad.append("makeCard が写真をリンクにしていない")
    if "constpurl=productUrl(p)" not in code.replace(" ", ""):
        bad.append("makeCard が productUrl を使っていない")
    if '<div class="card-title">${titleHtml}</div>' not in code:
        bad.append("makeCard が題名をリンクにしていない")
    # リンクにできないときは今までどおり div のまま
    if "'<div class=\"card-ph\">'" not in code:
        bad.append("ページが無い商品まで <a> にしている")
# 生成する側
bs = read("build_static.py")
if "def build_product_index(" not in bs:
    bad.append("build_static.py に build_product_index が無い")
if not re.search(r'^[ 	]*build_product_index\(ROOT / "products"', bs, re.M):
    bad.append("build_static.py が build_product_index を呼んでいない")
# 一覧の中身が products/ の実ファイルと一致しているか
idx = os.path.join(ROOT, "data", "product-pages.json")
if not os.path.exists(idx):
    bad.append("data/product-pages.json が無い（python -c \"import build_static as b;"
               " b.build_product_index(b.ROOT/'products', b.ROOT/'data'/'product-pages.json')\"）")
else:
    try:
        listed = set(json.load(io.open(idx, encoding="utf-8"))["ids"].split(","))
    except Exception as e:
        listed = set()
        bad.append("data/product-pages.json が読めない（%s）" % e)
    actual = set(os.path.basename(f)[:-5]
                 for f in glob.glob(os.path.join(ROOT, "products", "*.html")))
    if listed and listed != actual:
        bad.append("一覧が products/ とずれている（一覧にだけある %d 件・"
                   "ファイルにだけある %d 件）"
                   % (len(listed - actual), len(actual - listed)))
if bad:
    ng("カードから商品ページへ: %s" % "・".join(bad))
else:
    ok("一覧のカードは写真も題名も商品ページへのリンク"
       "（ページがある %s 件だけ。生成ページのカードと同じ形）"
       % format(len(glob.glob(os.path.join(ROOT, "products", "*.html"))), ","))


# ───────────────────────────────────────────────
print("\n[5] 定義されていない関数を呼んでいないか")
# ───────────────────────────────────────────────
# 組み込み・DOM API は除く。ここに無い名前を呼んでいたら参照切れ
BUILTIN = set("""
if for while switch catch function return typeof new delete void do else try
Number String Boolean Object Array Math JSON Set Map WeakMap Date RegExp Error
Promise parseInt parseFloat isNaN encodeURIComponent decodeURIComponent
encodeURI decodeURI setTimeout setInterval clearTimeout fetch alert confirm
require eval URLSearchParams IntersectionObserver localStorage sessionStorage
console document window location history navigator Intl Symbol BigInt Proxy
Reflect Infinity NaN undefined null true false this super import export
querySelector querySelectorAll getElementById createElement appendChild
addEventListener removeEventListener forEach map filter reduce find findIndex
includes indexOf slice splice split join replace replaceAll match matchAll
test exec toLowerCase toUpperCase trim padStart padEnd toLocaleString
toFixed sort reverse push pop shift unshift concat keys values entries
has get set add delete clear from of all then catch finally json text
startsWith endsWith repeat charAt charCodeAt codePointAt normalize
scrollIntoView scrollTo focus blur click remove closest contains toggle
insertAdjacentHTML insertAdjacentElement observe disconnect open
getItem setItem removeItem stringify parse now random floor ceil round
min max abs pow sqrt sign trunc assign freeze isArray fill flat flatMap
some every at bind call apply toString valueOf hasOwnProperty
preventDefault stopPropagation getAttribute setAttribute
rgba rgb hsl hsla var calc url minmax clamp translate translateX translateY
scale rotate blur
matchMedia getComputedStyle dataset toggleTheme
""".split())
for p in ("index.html", "catalog.html"):
    s = read(p)
    m = page_script(s)
    if not m:
        ng("%s に <script> が無い" % p)
        continue
    js = m.group(1)
    # <script src="/xxx.js"> で読み込んでいるファイルの関数も使える。
    # 以前は catalog-ui.js だけを名指ししていたが、2026-12-08 に
    # oopbuy-link.js を足したとき取りこぼした（この検査が実際に落ちた）。
    # 名指しをやめて、ページが読み込んでいるものを全部見る。
    js_all = js
    for src in re.findall(r'<script[^>]+src="/([^"?]+\.js)"', s):
        if os.path.exists(src):
            js_all = read(src) + "\n" + js_all
    defined = set(re.findall(r"(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(", js_all))
    defined |= set(re.findall(r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(", js_all))
    # コメントは呼び出しではない。経緯の説明で消した関数名に触れただけで
    # 「定義のない関数を呼ぶ」と誤検知していた（2026-12-08、renderNewArrivals）。
    # 文字列リテラルは残す（onclick="..." を組み立てている箇所があるため）。
    js_code = re.sub(r"/\*[\s\S]*?\*/", " ", js)
    js_code = re.sub(r"(?m)^\s*//.*$", "", js_code)
    called = set(re.findall(r"(?<![.\w$])([a-z_$][\w$]*)\s*\(", js_code))
    # onclick= / oninput= など markup からの呼び出しも見る
    for ev in re.findall(r'on\w+="([^"]+)"', s):
        called |= set(re.findall(r"(?<![.\w$])([a-z_$][\w$]*)\s*\(", ev))
    missing = sorted(called - defined - BUILTIN)
    if missing:
        ng("%s が定義のない関数を呼ぶ: %s" % (p, missing))
    else:
        ok("%s — 参照切れなし（使える関数 %d 個）" % (p, len(defined)))


# ───────────────────────────────────────────────
print("\n[5b] ページが共有関数を上書きしていないか")
# ───────────────────────────────────────────────
# /catalog-ui.js と同じ名前をページ側で再定義すると、そのページだけ
# 挙動が変わる。重複を1箇所にまとめた意味が無くなるので止める
if os.path.exists("catalog-ui.js"):
    shared_fn = set(re.findall(r"^function ([A-Za-z_$][\w$]*)",
                               read("catalog-ui.js"), re.M))
    ok("catalog-ui.js — 共有する関数 %d 個" % len(shared_fn))
    for p in ("index.html", "catalog.html"):
        s = read(p)
        m = page_script(s)
        if not m:
            continue
        own = set(re.findall(r"^(?:async )?function ([A-Za-z_$][\w$]*)",
                             m.group(1), re.M))
        dup = sorted(own & shared_fn)
        if dup:
            ng("%s が共有関数を再定義している: %s" % (p, dup))
        else:
            ok("%s — 再定義なし（ページ固有 %d 個）" % (p, len(own)))
        if 'src="/catalog-ui.js"' not in s:
            ng("%s が /catalog-ui.js を読み込んでいない" % p)
            continue
        # トップレベルの const/let を両方で宣言すると SyntaxError になる
        # （グローバルの語彙環境はスクリプト間で共有される）

        def decls(src):
            out = set()
            for mm in re.finditer(r"^(?:const|let|var)\s+(.+?)[;=]", src, re.M):
                for part in mm.group(1).split(","):
                    nm = part.strip().split("=")[0].strip()
                    if re.match(r"^[A-Za-z_$][\w$]*$", nm):
                        out.add(nm)
            return out

        bad = []
        # インライン <script> は defer されない。共有側に defer を付けると
        # 後から実行されてページ側の init が先に走り、全部壊れる
        tag = re.search(r'<script src="/catalog-ui\.js"[^>]*>', s)
        if tag and ("defer" in tag.group(0) or "async" in tag.group(0)):
            bad.append("defer/async が付いている")
        # 読み込み順。共有が先でないと、やはりページ側が先に走る
        if s.index('src="/catalog-ui.js"') > m.start():
            bad.append("インライン <script> の方が先にある")
        clash = sorted(decls(m.group(1)) & decls(read("catalog-ui.js")))
        if clash:
            bad.append("共有側と同じ名前を宣言（SyntaxError）: %s" % clash)
        if bad:
            ng("%s の /catalog-ui.js の読み込み: %s" % (p, " / ".join(bad)))
        else:
            ok("%s — 読み込み順・defer・宣言の衝突すべて問題なし" % p)


# ───────────────────────────────────────────────
print("\n[6] nav の高さと sticky の位置が合っているか")
# ───────────────────────────────────────────────
# ずれると絞り込みバーが nav の下に潜る
for p in SURFACES + GENERATED:
    if not os.path.exists(p):
        continue
    s = read(p)
    navs = set(int(x) for x in re.findall(r"nav-inner\{[^}]*height:(\d+)px", s))
    tops = set(int(x) for x in re.findall(r"position:sticky;top:(\d+)px", s))
    tops |= set(int(x) for x in re.findall(r"\.browse\{top:(\d+)px\}", s))
    tops.discard(0)
    bad = sorted(t for t in tops if t not in navs)
    if bad:
        ng("%s: nav %s に対し sticky top %s" % (p, sorted(navs), bad))
    else:
        ok("%s — nav %s / sticky %s" % (p, sorted(navs) or "-", sorted(tops) or "-"))


# ───────────────────────────────────────────────
print("\n[7] 内部リンクに .html が残っていないか")
# ───────────────────────────────────────────────
# Cloudflare Pages は /foo.html を /foo に 308 するので無駄な往復になる。
# href="…" だけ見ると JS 文字列の中を取りこぼす
pat = re.compile(r"""(?:href=["']|["'`])(/[A-Za-z0-9_/-]+\.html)""")
tot = 0
for p in SURFACES + ["tools.html", "converter.html", "admin.html"]:
    if not os.path.exists(p):
        continue
    hits = pat.findall(read(p))
    if hits:
        ng("%s に内部 .html リンク %d 件: %s" % (p, len(hits), hits[:3]))
        tot += len(hits)
if not tot:
    ok("内部 .html リンク 0 件")


# ───────────────────────────────────────────────
print("\n[8] 旧配色・webフォントが残っていないか")
# ───────────────────────────────────────────────
# カタログ面の現行は「明度は uufinds の実測値、色相は PANDORA の紫」。
# ツール系は独自配色なので対象外。
# 世代は4つ。前の世代の色が1つでも残っていたら取りこぼし（§31.5 で実際に起きた）。
#   1. ライム         … c8f03c 系
#   2. グレー＋紫     … 地 f6f6f8 / 本文 17171c（§31）
#   3. uufinds 実測   … 地 ffffff / 本文 333333 / アクセント青 1260ff。
#                       2026-12-08 の数時間だけ。灰は無彩色だった
#   4. 現行           … 地 f6f6f8（2 と同値。利用者の指示で紫に戻した）/
#                       本文 333333（3 のまま）/ アクセント 4f39d9
# つまり f6f6f8 は 2 で使い、3 でやめ、4 で戻した。だから STALE には入れない。
# 無彩色の灰（fafafa / f5f5f5 / ebecec …）は 3 だけの値。残っていたら
# 「紫に寄せ損ねた所」なので落とす。
STALE = {"c8f03c": "旧ライム", "f0f1f4": "旧灰1", "f5f6f9": "旧灰2",
         "7aaa00": "旧緑枠", "5a8800": "旧緑枠(濃)",
         "e6e6ec": "旧罫線(紫世代)",
         "17171c": "旧本文色", "6e6e7a": "旧補助色",
         "1260ff": "旧青", "3774ff": "旧青(明)", "f2f5ff": "旧薄青",
         "69a7ff": "旧青(暗側)", "8fbdff": "旧青(暗・明)",
         "202d42": "旧青の面(暗)", "18,96,255": "旧青(rgba)",
         "fafafa": "旧灰・無彩(情報部)", "f5f5f5": "旧灰・無彩(罫線)",
         "ebecec": "旧灰・無彩(丸)", "dcdcdc": "旧灰・無彩(罫線2)",
         "191a1a": "旧灰・無彩(地・暗)", "252626": "旧灰・無彩(面・暗)",
         "202121": "旧灰・無彩(情報部・暗)", "2d2e2e": "旧灰・無彩(罫線・暗)",
         "3a3b3b": "旧灰・無彩(罫線2・暗)", "343535": "旧灰・無彩(丸・暗)",
         "fonts.googleapis": "webフォント"}


def nocomment(s):
    """CSS/JS の /* */ と HTML の <!-- --> を落とす。
    コメントに書いた色は「使っている色」ではない。経緯の説明で旧世代の値に
    触れただけで落とされた（2026-12-08、スマホの指定に uufinds の #fafafa→
    #f5f7f9 という対応を書いたとき）。項目5 で同じことをしてある。
    行コメント（//）は落とさない。URL の // と区別が付かないため。"""
    s = re.sub(r"/\*[\s\S]*?\*/", " ", s)
    return re.sub(r"<!--[\s\S]*?-->", " ", s)


for p in SURFACES + GENERATED:
    if not os.path.exists(p):
        continue
    s = nocomment(read(p).lower())
    left = [v for k, v in STALE.items() if k in s]
    if left:
        ng("%s に %s" % (p, "・".join(left)))
    else:
        ok("%s — 配色は現行のみ" % p)

# 商品ページは数が多いので無作為に
import random
fs = glob.glob("products/*.html")
if fs:
    random.seed(0)
    smp = random.sample(fs, min(200, len(fs)))
    bad = {}
    for p in smp:
        s = nocomment(read(p).lower())
        for k, v in STALE.items():
            if k in s:
                bad[v] = bad.get(v, 0) + 1
    if bad:
        ng("商品ページ %d 件中: %s" % (len(smp), bad))
    else:
        ok("商品ページ %d 件 — 配色は現行のみ" % len(smp))

# 「灰が紫がかっていること」を値そのものから見る。
# STALE は「この色が残っていたら駄目」という後ろ向きの検査で、知らない灰は
# 通ってしまう。利用者の指示は「背景のグレーを紫に」なので、地・面・丸が
# 無彩色に戻っていないかを前向きに見る。2026-12-08。
# --s1（カード面とヘッダ）と文字色は白・無彩色のままなので対象外。
import colorsys
TINTED = ["--bg", "--s2", "--s3", "--border", "--border2", "--pill"]
# 灰は色相 240°で作る（fluid_css.py の由来を見よ。明るい灰は 8bit に丸めると
# 色相が飛ぶので、R==G になる 240°しか安定して置けない）。アクセントの
# 248.25°も通す幅にしておく。
HUE_OK = (236.0, 258.0)
for p in SURFACES:
    if not os.path.exists(p):
        continue
    s = read(p)
    bad = []
    for blk in re.findall(r"(?::root|html\[data-theme=dark\])\{([^}]*)\}", s):
        for k in TINTED:
            m = re.search(re.escape(k) + r":\s*(#[0-9a-fA-F]{6})", blk)
            if not m:
                continue
            r, g, b = [int(m.group(1)[i:i + 2], 16) for i in (1, 3, 5)]
            if max(r, g, b) - min(r, g, b) < 2:
                bad.append("%s=%s が無彩色" % (k, m.group(1)))
                continue
            h = colorsys.rgb_to_hls(r / 255., g / 255., b / 255.)[0] * 360
            if not (HUE_OK[0] <= h <= HUE_OK[1]):
                bad.append("%s=%s の色相 %.0f度" % (k, m.group(1), h))
    if bad:
        ng("%s — 灰が紫から外れている: %s" % (p, "・".join(bad)))
    else:
        ok("%s — 地・面・丸が紫がかっている" % p)


# ───────────────────────────────────────────────
print("\n[9] データと生成物の整合")
# ───────────────────────────────────────────────
if os.path.exists("products.json"):
    d = json.load(io.open("products.json", encoding="utf-8"))
    prods = d.get("products", [])
    ok("products.json — %s 件 / %.1f MB"
       % (format(len(prods), ","), os.path.getsize("products.json") / 1048576))

    # 題名に日本語が残っているか（漢字除去が復活したら激減する）
    ja = sum(1 for p in prods[:4000]
             if re.search(r"[ぁ-んァ-ヶ一-鿿]", str(p.get("title") or "")))
    pct = ja * 100.0 / min(4000, len(prods))
    if pct < 30:
        ng("題名に日本語を含むのが %.1f%% しかない（30%% 未満は漢字除去の復活を疑う）" % pct)
    else:
        ok("題名に日本語を含む %.1f%%（先頭4,000件）" % pct)

    # 中国語だけの題名が混ざっていないか
    cn = [str(p.get("title")) for p in prods
          if re.search(r"[一-鿿]", str(p.get("title") or ""))
          and not re.search(r"[ぁ-んァ-ヶー]", str(p.get("title") or ""))
          and not re.search(r"[A-Za-z]", str(p.get("title") or ""))]
    if len(cn) > len(prods) * 0.01:
        ng("中国語のみの題名が %d 件（clean_titles.py 未適用を疑う）" % len(cn))
    else:
        ok("中国語のみの題名 %d 件" % len(cn))

    # ?cat= の速い経路が使うファイル
    CAT_SLUG = {}
    bs = read("build_static.py")
    m = re.search(r"CAT_SLUG\s*=\s*\{(.*?)\}", bs, re.S)
    if m:
        for k, v in re.findall(r'"([^"]+)"\s*:\s*"([^"]+)"', m.group(1)):
            CAT_SLUG[k] = v
    types = sorted({p.get("type") for p in prods if p.get("type")})
    miss = [t for t in types
            if not os.path.exists("data/cat/%s.json"
                                  % CAT_SLUG.get(t, t.lower().replace("-", "_").replace(" ", "_")))]
    if miss:
        ng("data/cat/ に無いカテゴリ: %s（全件読み込みに落ちて遅くなる）" % miss)
    else:
        ok("data/cat/ — %d カテゴリすべてあり" % len(types))

# デプロイ対象ファイル数（無料プランは 20,000）
n = sum(len(fls) for _, _, fls in os.walk(".")
        if True) if False else None
cnt = 0
for dp, dn, fn in os.walk("."):
    dn[:] = [d for d in dn if d not in (".git", "__pycache__", ".github", "node_modules")]
    cnt += len(fn)
if cnt > 19800:
    ng("デプロイ対象 %s 件 — 無料プラン上限 20,000 に近い" % format(cnt, ","))
else:
    ok("デプロイ対象 %s 件（上限 20,000 まで %s）"
       % (format(cnt, ","), format(20000 - cnt, ",")))


# ───────────────────────────────────────────────
print("\n[10] JS の構文（node があれば）")
# ───────────────────────────────────────────────
try:
    subprocess.run(["node", "--version"], capture_output=True, check=True)
    import tempfile
    # ページが読む JS を全部見る。名指しにすると新しい共有ファイルを
    # 取りこぼす（/oopbuy-link.js を足したとき実際に取りこぼした）。
    for js in page_js():
        if not os.path.exists(js):
            ng("ページが読み込む /%s がリポジトリに無い" % js)
            continue
        r = subprocess.run(["node", "--check", js], capture_output=True, text=True)
        if r.returncode:
            ng("%s の JS が構文エラー: %s"
               % (js, (r.stderr or "").strip().split("\n")[-1][:120]))
        else:
            ok("%s — JS 構文OK" % js)
    for p in ("index.html", "catalog.html"):
        s = read(p)
        m = page_script(s)
        if not m:
            continue
        fd, tmp = tempfile.mkstemp(suffix=".js")
        os.close(fd)
        io.open(tmp, "w", encoding="utf-8", newline="\n").write(m.group(1))
        r = subprocess.run(["node", "--check", tmp], capture_output=True, text=True)
        os.unlink(tmp)
        if r.returncode:
            ng("%s の JS が構文エラー: %s" % (p, (r.stderr or "").strip().split("\n")[-1][:120]))
        else:
            ok("%s — JS 構文OK" % p)
    # ───────────────────────────────────────────
    print("\n[11] 絞り込みの振る舞い（実データ）")
    # ───────────────────────────────────────────
    if os.path.exists("test_ui.js"):
        r = subprocess.run(["node", "test_ui.js"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        tail = [l for l in (r.stdout or "").strip().split("\n") if l.strip()]
        if r.returncode:
            # **stderr も出すこと。** node が例外やファイル読み取りエラーで
            # 死ぬと stdout には何も出ず、理由は stderr にしか残らない。
            # 2026-12-20、フルビルド直後に約37回中2回ここが落ちたが、
            # stderr を捨てていたため原因が特定できず、31回の再実行で
            # 「通ったからよし」にするしかなかった。CLAUDE.md が戒めている
            # 「もう一度走らせたら通った」を検査自身が招く形になっていた。
            ng("test_ui.js が落ちた（exit %s）" % r.returncode)
            for l in tail[-12:]:
                print("       %s" % l)
            err = [l for l in (r.stderr or "").strip().split("\n") if l.strip()]
            for l in err[-12:]:
                print("       [stderr] %s" % l)
            if not tail and not err:
                print("       （stdout も stderr も空。node が起動できていない）")
        else:
            # 2ページの一致表だけ見せる
            try:
                i = next(k for k, l in enumerate(tail) if "2ページの一致" in l)
                for l in tail[i:]:
                    print("       %s" % l)
            except StopIteration:
                pass
            ok("test_ui.js — index.html と catalog.html が同じ答えを返す")
    else:
        print("  --   test_ui.js が無いので飛ばす")
except (FileNotFoundError, subprocess.CalledProcessError):
    print("  --   node が無いので飛ばす")


# ───────────────────────────────────────────────
print("\n[12] モードの前提（品質優先 = Yupoo セラーの商品のみ）")
# ───────────────────────────────────────────────
# 品質優先は「もとから追加してあった Yupoo セラーの商品だけ」を出す。
# 壊れ方が4通りあって、どれも件数の検査では見つからないのでここで構造を見る。
ui = read("catalog-ui.js")
flat = ui.replace(" ", "")

# (a) モードの定義そのもの
bad = []
if "std:{label:" in flat:
    bad.append("消したはずの std モードが残っている")
if "DEFAULT_MODE='quality'" not in flat:
    bad.append("DEFAULT_MODE が quality でない")
if "yupooOnly:true" not in flat:
    bad.append("quality に yupooOnly が無い")
if "!p.yupoo" not in flat:
    bad.append("yupoo の有無で絞っていない")
if "uufindsOnly" in flat or "source!=='uufinds'" in flat:
    bad.append("uufinds で絞る古い実装が残っている")
if "randomOrder:true" not in flat:
    bad.append("quality に randomOrder が無い")
if bad:
    ng("catalog-ui.js のモード定義: %s" % "・".join(bad))
else:
    ok("catalog-ui.js — 品質優先が Yupoo の商品だけをランダムに出す定義")

# (b) ランダム順の鍵が読み込み時に固定されているか。
#     毎回 Math.random() で並べ替えると、絞り込みを変えるだけで並びが飛ぶ
bad = []
m = re.search(r"^function buildPageOrder\(.*?^\}", ui, re.M | re.S)
if not m:
    bad.append("buildPageOrder が無い")
elif "_r=Math.random()" not in m.group(0).replace(" ", ""):
    bad.append("buildPageOrder が _r を振っていない")
m = re.search(r"^function getFiltered\(.*?^\}", ui, re.M | re.S)
if m:
    body = m.group(0).replace(" ", "")
    if "randomOrder" not in body:
        bad.append("getFiltered が randomOrder を見ていない")
    if "a._r" not in body:
        bad.append("getFiltered が _r で並べていない")
    # モードの既定順で shuffle を呼ぶと毎回変わってしまう
    if re.search(r"randomOrder\)\{\s*return\s*shuffle", body):
        bad.append("randomOrder で shuffle を呼んでいる（毎回変わる）")
if bad:
    ng("ランダム順の安定性: %s" % "・".join(bad))
else:
    ok("ランダム順の鍵 _r が読み込み時に固定されている")

# (c) chips とセレクトの件数が、正しい母集合を通っているか。
#     素の ALL を使うと chips の件数が実際に出る数と食い違う。
#     2026-12-09、3つとも facetPool() 経由にした（自分以外の絞り込みを掛けた
#     残りから数える）。modePool() への追従は facetPool の中で担保している。
#     両方見ること: 「3つが自分の次元を except にして facetPool を呼ぶ」だけ、
#     あるいは「facetPool が modePool を通る」だけでは、片方を直した実装でも通る。
FACET_OF = (("buildChips", "cat"), ("buildBrandSel", "brand"),
            ("buildSellerSel", "seller"))
bad = []
for fn, dim in FACET_OF:
    m = re.search(r"^function " + fn + r"\(\)\{(.*?)^\}", ui, re.M | re.S)
    if not m:
        bad.append("%s が無い" % fn)
        continue
    body = m.group(1)
    if "facetPool('%s')" % dim not in body:
        bad.append("%s が facetPool('%s') を通っていない" % (fn, dim))
    if re.search(r"\bALL\b", body):
        bad.append("%s が素の ALL を見ている" % fn)
m = re.search(r"^function facetPool\(except\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("facetPool が無い")
elif "modePool()" not in m.group(1):
    bad.append("facetPool が modePool() を通っていない")
if bad:
    ng("件数の母集合: %s" % "・".join(bad))
else:
    ok("chips・ブランド・セラーの件数が facetPool（自分以外 + modePool）を通っている")

# (c2) 絞り込みを重ねられるか。片方を選び直したときに他方を clear() しない。
#      2026-12-09 の利用者の指摘「絞り込みをしたまま別の絞り込みを行うと、
#      最初の絞り込みがリセットされてしまう」。chips のクリックが
#      selBrands と selSellers を、ブランドの変更が selSellers を消していた。
#      振る舞いは test_ui.js の「絞り込みが重なるか」で実データで測っているが、
#      消えやすい1行なのでここでも形で見る。
#      wireUI の中で許される clear() は「自分の次元を選び直す」1回だけ。
#      3つが1回ずつでなければ、どこかで他の次元まで外している。
bad = []
m = re.search(r"^function wireUI\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("wireUI が無い")
else:
    for s in ("selCats", "selBrands", "selSellers"):
        c = m.group(1).count(s + ".clear()")
        if c != 1:
            bad.append("wireUI の %s.clear() が %d 回（自分の分の1回だけのはず）" % (s, c))
for fn, keep in (("pickBrand", ("selCats", "selSellers")),
                 ("pickCat", ("selBrands", "selSellers"))):
    m = re.search(r"^function " + fn + r"\(\w+\)\{(.*?)^\}", ui, re.M | re.S)
    if not m:
        bad.append("%s が無い" % fn)
        continue
    for o in keep:
        if o + ".clear()" in m.group(1):
            bad.append("%s がバッジから %s を外している" % (fn, o))
if bad:
    ng("絞り込みが重ならない: %s" % "・".join(bad))
else:
    ok("絞り込みは重ねられる（片方を選んでも他方を clear() しない）")

# (c3) 新着はコスパモードの商品。2026-12-11 の利用者の指示
#      「新着商品はすべてコスパモードの商品へ移動してください」。
#      それまでは2つの仕掛けで新着を品質優先にも出していた:
#        - modeFilters() が ?new=1 のときだけモードの絞りを迂回していた
#        - pinFirst() がモードの絞りより後ろで新着12件を足していた
#      どちらも戻すと「品質優先 = 選んだ Yupoo セラーの商品だけ」が崩れる。
#      振る舞いは test_ui.js で実データで測っているが、消えやすい1行なので
#      ここでも形で見る（迂回を戻す・ガードを消す・コスパ強制を消すの3通り）。
bad = []
m = re.search(r"^function modeFilters\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("modeFilters が無い")
elif "NEW_MODE" in m.group(1):
    bad.append("modeFilters が NEW_MODE で迂回している（新着が品質優先にも出る）")
m = re.search(r"^function restoreMode\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("restoreMode が無い")
elif "NEW_MODE" not in m.group(1).replace(" ", "") or      "uiMode='cospa'" not in m.group(1).replace(" ", ""):
    bad.append("restoreMode が新着でコスパから始めていない（新着が0件になる）")
m = re.search(r"^function pinFirst\(items\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("pinFirst が無い")
elif "modeFilters()" not in m.group(1):
    bad.append("pinFirst が品質優先で抜けていない（新着12件が混ざる）")
if bad:
    ng("新着とモードの関係: %s" % "・".join(bad))
else:
    ok("新着はコスパ側の商品（迂回なし・新着はコスパ開始・品質優先には混ぜない）")

# (c4) スマホで画面に貼り付く高さ。2026-12-11。
#      headless Chrome（node measure_ui.mjs）で 390x844 を実測したら、
#      catalog.html の <header> は 422.5px ＝ 画面の 51% を占めていて、
#      header 全体が position:sticky なので scrollY 0/300/900/2000 の
#      どこでも半分覆われたまま、同時に見えるカードは3〜4枚だった。
#      内訳は .top 160px（ロゴ・件数・hnav・検索が4行に折り返す）＋
#      chips 46.5px ＋ .bar 215px。
#      uufinds のスマホで貼り付くのはヘッダー70px と順位タブ1行40px の
#      2つだけ（110px ＝ 13%）。2026-12-08 の index.html の注記に
#      「chips を .bar と別の要素に分ける必要がある（マークアップの変更）」と
#      書いて先送りしてあった分を実施して 165px（20%）・カード6枚にした。
#      ここで見るのは「元に戻らないこと」。実際の寸法は measure_ui.mjs が測る。
cat_html = read("catalog.html")


def _media(src, cond="max-width:767.98px"):
    """@media(cond){...} の中身をつないで返す。入れ子の } を数える。"""
    out = []
    for m in re.finditer(r"@media\(%s\)\{" % re.escape(cond), src):
        i = m.end() - 1
        d = 0
        j = i
        while j < len(src):
            if src[j] == "{":
                d += 1
            elif src[j] == "}":
                d -= 1
                if d == 0:
                    break
            j += 1
        out.append(src[m.end():j])
    return chr(10).join(out)


bad = []
cmob = _media(cat_html)
if "flex-wrap:nowrap" not in cmob:
    bad.append(".top がスマホで1行に収まっていない")
if "height:calc(64 " not in cmob:
    bad.append("1行目が 64px でない（uufinds の実測値）")
# 2026-12-15: chips とモードはヘッダーから出してシートの中へ移した。
# ヘッダーに残っていると貼り付く高さが 64px に収まらない。
if ".tabrow{display:none}" not in cmob:
    bad.append("カテゴリの行がヘッダーに残っている（貼り付きが 64px を超える）")
if ".bar{padding:0;gap:0}" not in cmob:
    bad.append("モードの行がヘッダーに残っている")
# 引き出しは閉じているとき display:none、開いても position:fixed なので
# <header> の高さに足されない。static に戻すと開いた瞬間に画面が埋まる。
if ".bar-rest{display:none}" not in cmob:
    bad.append("絞り込みがスマホで畳まれていない")
m = re.search(r"\.bar-rest\.open\{([^}]*)\}", cmob)
if not m:
    bad.append(".bar-rest.open が無い")
elif "position:fixed" not in m.group(1):
    bad.append("引き出しが position:fixed でない（開くと貼り付く高さが増える）")
# モードと 帯/すべて は引き出しに入れない。2026-12-11 に利用者の指示で
# 戻した帯の切り替えがここにあるので、隠すと戻した意味が薄れる。
m = re.search(r'<div class="bar-primary">([\s\S]*?)</div>\s*<!--', cat_html)
if not m:
    bad.append(".bar-primary が無い")
elif 'id="modes"' not in m.group(1) or 'id="views"' not in m.group(1):
    bad.append("モードか 帯/すべて が .bar-primary の外に出た（スマホで隠れる）")
m = re.search(r'<div class="bar-rest" id="bar-rest">([\s\S]*?)\n      </div>', cat_html)
if m and ('id="modes"' in m.group(1) or 'id="views"' in m.group(1)):
    bad.append("モードか 帯/すべて が引き出しの中に入った（スマホで隠れる）")
# モードの説明は <header> の外に置く。中に戻すと貼り付いて 46px 食う。
head = cat_html[cat_html.index("<header>"):cat_html.index("</header>")]
if 'id="mode-hint"' in head:
    bad.append("モードの説明が <header> の中に戻っている（貼り付いて 46px 食う）")
if 'id="mode-hint"' not in cat_html:
    bad.append("モードの説明が無くなっている")
# PC には絞り込みボタンも覆いも出さない。
if not re.search(r"\.filt-btn,\.sheet-ov,\.sheet-head\{display:none\}", cat_html):
    bad.append("絞り込みボタン／覆いを PC で消す指定が無い")
if "display:inline-flex" not in cmob:
    bad.append("絞り込みボタンがスマホで出ない")
# 段の順番。これが実際のつまずき: 767.98px のブロックを既存の
# @media(max-width:680px)（.top{flex-wrap:wrap} を含む）より前に置いたため、
# 390px では 680px 側が勝って1行にならなかった。
iwrap = cat_html.find(".top{flex-wrap:wrap")
imine = cat_html.find(".top{flex-wrap:nowrap")
if iwrap < 0 or imine < 0:
    bad.append("段の順番を確かめられない（.top の折り返し指定が見つからない）")
elif imine < iwrap:
    bad.append("スマホの1行指定が .top{flex-wrap:wrap より前にある"
               "（後ろの指定が勝つので390pxで1行にならない）")
# JS。index.html は #filt-btn を持たない別実装なので、門番が要る。
m = re.search(r"^function applyFilters\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("applyFilters が無い")
elif m.group(1).count("syncFilterBtn()") < 2:
    bad.append("applyFilters が syncFilterBtn を呼んでいない"
               "（0件で抜ける枝も含めて2箇所。件数がボタンに出ない）")
m = re.search(r"^function toggleFilterSheet\(open\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("toggleFilterSheet が無い")
elif "if(!rest)return;" not in m.group(1).replace(" ", ""):
    # 行番号で見ていたが、注記を足すたびにずれるので中身で見る。
    bad.append("toggleFilterSheet に門番が無い（index.html で落ちる）")
m = re.search(r"^function syncFilterBtn\(\)\{(.*?)^\}", ui, re.M | re.S)
if not m:
    bad.append("syncFilterBtn が無い")
else:
    body = m.group(1)
    if "if(!b)return;" not in body.replace(" ", ""):
        bad.append("syncFilterBtn に門番が無い（index.html で落ちる）")
    if "pageItems.length" not in body:
        bad.append("ボタンに出る件数が商品の実数でない")
if bad:
    ng("スマホの貼り付き: %s" % "・".join(bad))
else:
    ok("スマホで貼り付くのは1〜3行目だけ（絞り込みは引き出し・モードと帯は出したまま）")

# (d) ブランド欄が選びやすくなっているか（116件を名前順に並べるだけだと辛い）
m = re.search(r"^function buildBrandSel\(\)\{(.*?)^\}", ui, re.M | re.S)
bad = []
if not m:
    bad.append("buildBrandSel が無い")
else:
    body = m.group(1)
    if "optgroup" not in body:
        bad.append("optgroup で分けていない")
    if "BRAND_TOP" not in body:
        bad.append("上位の件数 BRAND_TOP を使っていない")
    if "localeCompare" not in body:
        bad.append("名前順の並べ替えが無い")
if bad:
    ng("ブランド欄: %s" % "・".join(bad))
else:
    ok("ブランド欄が「商品が多い順」と「名前順」に分かれている")

# (e) 品質優先で0件になるブランドの行き止まり対策
#     JS の文字列の中なので setMode(\'cospa\') とエスケープされている
_esc = "setMode(" + chr(92) + "'cospa"      # JS 文字列の中（エスケープあり）
_raw = "setMode('cospa"                     # 素のまま書かれている場合
if (_esc in ui or _raw in ui) and "yupooOnly" in ui:
    ok("0件のときコスパへ逃がす案内がある")
else:
    ng("品質優先で0件のとき行き止まりになる（コスパへの案内が無い）")

# (f) データ側の前提
try:
    _pr = json.load(io.open("products.json", encoding="utf-8"))["products"]
    yp = [x for x in _pr if x.get("yupoo")]
    uu = [x for x in _pr if x.get("source") == "uufinds"]
    both = [x for x in _pr if x.get("yupoo") and x.get("source") == "uufinds"]
    neither = len(_pr) - len(yp) - len(uu)
    if not yp:
        ng("products.json に yupoo を持つ商品が無い（品質優先が0件になる）")
    elif both:
        ng("yupoo と uufinds の両方を持つ商品が %d 件ある（二重に数える）" % len(both))
    elif neither:
        ng("どちらにも属さない商品が %d 件ある（品質優先にもコスパの説明にも乗らない）"
           % neither)
    else:
        ok("Yupoo %s 件 + uufinds %s 件 = 全 %s 件（重なりも漏れも無し）"
           % (f"{len(yp):,}", f"{len(uu):,}", f"{len(_pr):,}"))
except Exception as e:
    ng("products.json を読めない: %s" % e)


# ───────────────────────────────────────────────
print("\n[13] 配色の切り替え（明/暗）")
# ───────────────────────────────────────────────
# 暗色は4つの面すべてに要る。1つ抜けるとそのページだけ白く光る。
SURF = {
    "index.html": "トップ",
    "catalog.html": "/catalog",
    "search.html": "/search",
    "build_static.py": "生成ページ（SHARED_CSS）",
}
for f, label in SURF.items():
    s = read(f)
    bad = []
    if "html[data-theme=dark]" not in s:
        bad.append("暗色の変数が無い")
    if "--on-accent" not in s:
        bad.append("--on-accent が無い")
    if 'id="theme-btn"' not in s:
        bad.append("切り替えボタンが無い")
    if "window.toggleTheme" not in s:
        bad.append("toggleTheme が無い")
    if "pdra_theme" not in s:
        bad.append("選択を保存していない")
    if "prefers-color-scheme" not in s:
        bad.append("OS の設定を見ていない")
    # :root より詳細度を上げないと、後から来る :root に負ける
    if "[data-theme=dark]" in s and "html[data-theme=dark]" not in s:
        bad.append("html を付けていない（後続の :root に負ける）")
    if bad:
        ng("%s（%s）: %s" % (label, f, "・".join(bad)))
    else:
        ok("%s — 暗色・ボタン・保存・OS設定がすべてある" % label)

# accent 背景の上の文字が #fff のまま残っていないか。
# 暗色では accent を明るくするので、白文字だと 3.37:1 しか取れない
ACCBG = re.compile(r"background(?:-color)?:" + chr(92) + r"s*var" + chr(92)
                   + r"(--(?:accent|accent2|accent-dark)" + chr(92) + r")")
WHITE = re.compile(r"color:" + chr(92) + r"s*#fff(?:fff)?" + chr(92) + r"b")
left = {}
for f in SURF:
    s = read(f)
    s = re.sub(r"html" + chr(92) + r"[data-theme=dark" + chr(92) + r"]" + chr(92)
               + r"{[^}]*" + chr(92) + r"}", "", s)
    n = sum(1 for m in re.finditer(r"" + chr(92) + r"{[^{}]*" + chr(92) + r"}", s)
            if ACCBG.search(m.group(0)) and WHITE.search(m.group(0)))
    if n:
        left[f] = n
if left:
    ng("accent 背景に白文字が残っている: %s"
       % "・".join("%s %d 箇所" % (k, v) for k, v in left.items()))
else:
    ok("accent 背景の文字色はすべて var(--on-accent) になっている")

# 生成ページにも入っているか（抜き取り）
pages = (glob.glob("products/*.html")[:40] + glob.glob("category/*/index.html")
         + glob.glob("brand/*/index.html")[:20]
         + [x for x in ("luxury/index.html", "popular/index.html")
            if os.path.exists(x)])
miss = [x for x in pages
        if 'id="theme-btn"' not in read(x)
        or "html[data-theme=dark]" not in read_with_css(x)]
if miss:
    ng("生成ページ %d/%d 枚に配色の切り替えが無い（例 %s）"
       % (len(miss), len(pages), miss[0]))
else:
    ok("生成ページ %d 枚すべてに配色の切り替えがある" % len(pages))


# ───────────────────────────────────────────────
print("\n[14] 為替レートの扱い（価格を黙って書き換えないか）")

# なぜこれがあるか:
#   fetch_prices.py と add_product.py が同じ fetch_rates() を別々に持っていて、
#   どちらも「API が失敗したら定数 21.5 を使う」実装だった。21.5 は 2026-12-07 の
#   実レート 24.09 に対して 10.8% 低い。price_jpy を書き換えるコードなので、
#   API 障害中に走ると 19,000件以上の円価格が一斉に1割下がる。
#   しかも旧実装は rates.get("JPY", 21.5) だったため、JPY が欠けた応答でも
#   例外にならず「1 CNY = 21.50 JPY」と成功したように表示していた。
#   取得は fx_rate.py に一本化し、取れなければ中止する形にした。

SELF = "check_site.py"          # 自分の中の正規表現を拾わないため走査から外す
PY = [f for f in sorted(glob.glob("*.py")) if f != SELF]


def code_only(p):
    """# のコメントと三重引用符の中身を外したソース。

    直した経緯を説明するために「昔の悪いコード」をコメントや docstring に
    引用してあるので、そのままだと検査が自分の説明文に反応して落ちる
    （実際に落ちた）。取りこぼす側に転ぶのは構わないが、誤検知は困る。
    """
    s = read(p)
    s = re.sub(r'"""[\s\S]*?"""', "", s)
    s = re.sub(r"'''[\s\S]*?'''", "", s)
    return re.sub(r"(?m)#.*$", "", s)

if not os.path.exists("fx_rate.py"):
    ng("fx_rate.py が無い（レート取得の一本化が消えている）")
else:
    ok("fx_rate.py がある")
    try:
        sys.path.insert(0, ROOT)
        import importlib
        import fx_rate
        importlib.reload(fx_rate)
    except Exception as e:
        fx_rate = None
        ng("fx_rate.py を読み込めない: %s" % e)

    if fx_rate:
        # override 経路なので通信しない
        passed = []
        for v in (0, 1.0, 14.9, 35.1, 2409.0, "abc", float("nan")):
            try:
                fx_rate.fetch_cny_rates(v)
                passed.append(v)
            except SystemExit:
                pass
        if passed:
            ng("妥当でないレートを受け取ってしまう: %s" % (passed,))
        else:
            ok("範囲外・非数値・NaN のレートは中止する")

        try:
            got = fx_rate.fetch_cny_rates(24.09)["JPY"]
            if got == 24.09:
                ok("--rate で渡したレートはそのまま使う（通信しない）")
            else:
                ng("--rate のレートが変わった: %r" % got)
        except SystemExit as e:
            ng("妥当なレートまで中止した: %s" % e)

# 各スクリプトが自前のフォールバック定数を持ち直していないこと
for f in ("fetch_prices.py", "add_product.py"):
    s = code_only(f)
    if "from fx_rate import" not in s:
        ng("%s が fx_rate を使っていない（レート取得が写し直されている）" % f)
        continue
    m = re.search(r"CNY_TO_JPY\s*=\s*([0-9]+(?:\.[0-9]+)?)", s)
    if m:
        ng("%s にレートの既定値 %s がある（API 失敗時に価格が狂う）" % (f, m.group(1)))
    else:
        ok("%s はレートの既定値を持たない" % f)

# JPY が欠けた応答を黙って既定値で埋める形が無いこと
silent = [f for f in PY if re.search(r"\.get\(\s*[\"']JPY[\"']\s*,", code_only(f))]
if silent:
    ng("JPY を既定値で埋めている（黙って壊れる）: %s" % "・".join(silent))
else:
    ok("JPY が無い応答を既定値で埋めている箇所は無い")

# 価格を作る側は取得日（price_updated）を残すこと
# 値を取って None かどうかを見る。`=\s*(?!None)` は \s* が0文字へ後戻りして
# `= None` にも一致してしまう（実際に誤検知した）。
WRITES = re.compile(r"\[[\"']price_jpy[\"']\]\s*=[ \t]*(\S+)")
need = ["add_product.py"]
for f in PY:
    vals = WRITES.findall(code_only(f))
    if any(v.rstrip(",)") != "None" for v in vals):
        need.append(f)
missing = sorted({f for f in need if "price_updated" not in code_only(f)})
if missing:
    ng("価格を入れているのに price_updated を残していない: %s" % "・".join(missing))
else:
    ok("価格を入れるスクリプトは price_updated を残す（%d 本）"
       % len(sorted(set(need))))


# ───────────────────────────────────────────────
print("\n[15] 比例拡縮（--ui-unit）と uufinds の実測値")
# ───────────────────────────────────────────────
# 根拠は C:\Users\soram\Downloads\_uufinds_レイアウト実測_2026-12-08.md。
# ここが守るのは「実測値から黙ってずれないこと」と
# 「同じ CSS を手で3箇所に写し直していないこと」（§32.3 の再発防止）。

if not os.path.exists("fluid_css.py"):
    ng("fluid_css.py が無い（配色と拡縮の正本が消えている）")
else:
    ok("fluid_css.py がある")

    sys.path.insert(0, os.getcwd())
    import fluid_css as FC

    # (a) unit の定義が uufinds の計算式どおりか
    #     unit(w) = w<768 ? clamp(.82, w/390, 1.15) : min(1, w/1600)
    #
    # モバイル側は uufinds の実測どおり。**PC 側の分母だけ 1600 にしてある**
    # （uufinds は 1920）。1920 に戻すと 1440 の画面でカードが 241→201px に
    # 縮み、本文が画面の 74.5% しか使わなくなる。理由は fluid_css.py の SCALE_W。
    want = [(_UNIT_PC, "PC 側 min(1,w/1600)"),
            ("clamp(.82px,100vw/390,1.15px)", "モバイル側 clamp(.82,w/390,1.15)"),
            ("767.98px", "切り替えは 768px")]
    miss = [d for frag, d in want if frag not in FC.UI_UNIT_CSS]
    if miss:
        ng("--ui-unit の定義が実測の式と違う: %s" % "・".join(miss))
    else:
        ok("--ui-unit の定義が uufinds の計算式どおり")

    # (b) 変換が冪等か。2回かけて変わるなら、ビルドするたび CSS が育つ
    for p in SURFACES:
        if not os.path.exists(p):
            continue
        s = read(p)
        if FC.fluidize_html(s) != s:
            ng("%s に素の px が残っている（fluidize を通していない）" % p)
        elif FC.fluidize_html(FC.fluidize_html(s)) != FC.fluidize_html(s):
            ng("%s で fluidize が冪等でない" % p)
        else:
            ok("%s — unit 形式で、再変換しても変わらない" % p)

    # (c) 手書きページのマーカーの中身が正本と一致するか。
    #     build_static.py の sync_shared_css() を回し忘れると落ちる
    import build_static as BS
    for p, kinds in BS.HANDWRITTEN.items():
        if not os.path.exists(p):
            continue
        s = read(p)
        bad = []
        for kind in kinds:
            beg, end = BS.MARK[kind]
            m = re.search(re.escape(beg) + r"([\s\S]*?)" + re.escape(end), s)
            if not m:
                bad.append("%s のマーカーが無い" % kind)
            elif m.group(1).strip() != BS.shared_block(kind).strip():
                bad.append("%s が正本と違う" % kind)
        if bad:
            ng("%s: %s（python build_static.py を回す）" % (p, "・".join(bad)))
        else:
            ok("%s — 配色とカードCSSが正本と一致" % p)

    # (d) uufinds の実測寸法が入っているか。数字を直接確かめる
    card = BS.card_css()
    MEASURED = [
        (r"grid-template-columns:repeat\(5,minmax\(calc\(200 ", "グリッドは固定5列・最小200px"),
        (r"gap:calc\(20 .*?\) calc\(16 ",                       "gap は 20px 16px"),
        (r"height:calc\(270 ",                                  "画像枠の高さ 270px"),
        (r"line-clamp:2",                                       "題名は2行"),
        (r"height:calc\(50 ",                                   "題名の高さ 50px"),
        (r"line-height:calc\(25 ",                              "題名の行送り 25px"),
        (r"font-size:max\(14px,calc\(18 ",                      "価格 18px"),
        (r"font-weight:700;font-size:max\(14px,calc\(18 ",      "価格は 700"),
        (r"height:calc\(36 ",                                   "購入ボタンの高さ 36px"),
        (r"repeat\(2,minmax\(calc\(100 ",                       "モバイルは2列・最小100px"),
        (r"max-width:767\.98px",                                "モバイルへの切り替えは 768px"),
        # #grid（動的一覧）は body 直下の #app の中にあり .wrap の外なので、
        # ここで中央寄せしないと画面幅いっぱいに広がって左端に張り付く。
        # auto-fill だった頃は全幅で成立していたので、固定5列にして初めて露見した。
        (r"#grid\{max-width:calc\(1430 .*?margin-left:auto;margin-right:auto",
                                                                "#grid の中央寄せ（.wrap の外にあるため）"),
    ]
    miss = [d for pat, d in MEASURED if not re.search(pat, card)]
    if miss:
        ng("カードCSSが実測値とずれている: %s" % "・".join(miss))
    else:
        ok("カードCSSが uufinds の実測寸法どおり（%d 項目）" % len(MEASURED))

    # (d2) スマホ（uufinds の実測値。2026-12-08 夕に取り直した）
    # uufinds のスマホ版で画面に貼り付くのはヘッダー（固定70px）と順位タブ1行
    # （sticky top:70px / 高さ40px）だけ。PANDORA の .browse は複数行に折り返す
    # ので、貼り付けると画面の3分の1を占める。利用者の指示で追従を外した。
    # 戻すと同じ苦情に戻るので、媒体問い合わせの中を見て確かめる。
    def media_body(src, cond="max-width:767.98px"):
        """@media(cond){...} の中身を全部つないで返す。入れ子の } を数える。"""
        out = []
        for m in re.finditer(r"@media\(%s\)\{" % re.escape(cond), src):
            i = m.end() - 1
            d = 0
            j = i
            while j < len(src):
                if src[j] == "{":
                    d += 1
                elif src[j] == "}":
                    d -= 1
                    if d == 0:
                        break
                j += 1
            out.append(src[m.end():j])
        return "\n".join(out)

    idx = read("index.html") if os.path.exists("index.html") else ""
    mob = media_body(idx)
    MOBILE = [
        (r"\.browse\{position:static",          "絞り込みバーがスマホで追従しない"),
        (r"\.nav-inner\{height:calc\(64 ",      "スマホのヘッダーは 64px"),
        (r"\.cat-bar\{top:calc\(64 ",           "カテゴリ帯はヘッダーの真下（64px）"),
        (r"\.chip\{height:calc\(40 ",           "chips は高さ 40px"),
        (r"border-radius:calc\(10 \* var\(--ui-unit,1px\)\);border-color:transparent",
                                                "chips は角丸 10px・枠なし"),
        (r"linear-gradient\(180deg,var\(--s2\),var\(--bg\)\)",
                                                "chips の地は上から下へ（uufinds の #fafafa→#f5f7f9）"),
        (r"#hero-search\{height:calc\(30 ",     "検索欄の中身 30px（枠を含めて 38px）"),
    ]
    miss = [d for pat, d in MOBILE if not re.search(pat, mob)]
    if miss:
        ng("index.html のスマホ指定が実測値とずれている: %s" % "・".join(miss))
    else:
        ok("スマホが uufinds の実測どおり（%d 項目。絞り込みは追従しない）"
           % len(MOBILE))

    # 購入ボタンと QCボタンはスマホでも横に並べる。
    # QCボタンが「QC写真」の5文字だった頃は 390px の2列に収まらず
    # .card-actions{flex-direction:column} で縦に積んでいた。uufinds の実測に
    # 合わせて虫眼鏡+「QC」の形（約49px）にしたので横に並ぶ（2026-12-08）。
    #   カード幅 175px - 左右 8px×2 = 159px / QC 49px + 右マージン 6px
    #   -> 購入ボタンに 104px（「購入」は 13px で約26px）
    # コメントは落としてから見る。上の経緯の説明に同じ文字列が出てくる。
    nc = re.sub(r"/\*[\s\S]*?\*/", " ", idx)
    nc = re.sub(r"<!--[\s\S]*?-->", " ", nc)
    if re.search(r"\.card-actions\{[^}]*flex-direction:column", nc):
        ng(".card-actions が縦積みに戻っている（スマホで購入とQCが縦に並ぶ）")
    else:
        ok("購入ボタンと QCボタンはスマホでも横並び")

    # PC では今のまま貼り付く（1430px なら絞り込みは1行に収まる）。
    # 媒体問い合わせの外で sticky が消えていたら、PC でも追従しなくなっている。
    outside = re.sub(r"@media\([^)]*\)\{", "", idx)
    if re.search(r"\.browse\{position:sticky", outside):
        ok(".browse は PC では貼り付いたまま")
    else:
        ng(".browse の PC 側の sticky が消えている")

    # ヘッダーの高さは index.html と生成ページで同じでなければならない。
    # ずれると index の .cat-bar（top:70px）が nav の下に潜る。
    bs_mob = media_body(read("build_static.py")) if os.path.exists("build_static.py") else ""
    a = re.search(r"\.nav-inner\{height:calc\((\d+) ", mob)
    # 並び順や他の指定が増えても拾えるように、高さだけを取る。
    # 前は gap と padding まで並びごと書いていたので、左右を 12→16px に
    # 直した 2026-12-15 に「生成ページ=無し」になって落ちた。
    b = re.search(r"\.nav-inner\{[^}]*?height:(\d+)px", bs_mob)
    if a and b and a.group(1) == b.group(1):
        ok("スマホのヘッダー高が index.html と生成ページで一致（%spx）" % a.group(1))
    else:
        ng("スマホのヘッダー高がずれている: index.html=%s / 生成ページ=%s"
           % (a.group(1) if a else "無し", b.group(1) if b else "無し"))

    # (e) click-tracker.js が見ているクラス名。変えるとクリック計測が黙って止まる
    if os.path.exists("click-tracker.js"):
        needed = re.findall(r"\.(card|btn-buy|btn-qc)\b", read("click-tracker.js"))
        gone = sorted({c for c in set(needed) if (".%s{" % c) not in card.replace(" ", "")})
        if gone:
            ng("click-tracker.js が使う class が カードCSS に無い: %s" % "・".join(gone))
        else:
            ok("click-tracker.js が使う class（%s）は残っている"
               % "・".join(sorted(set(needed))))

    # (e2) カードを組み立てる3箇所が同じ形か。
    # build_static.make_card_html（生成ページ）/ popular の中のインラインJS /
    # catalog-ui.js の makeCard の3つが別々に同じ markup を書いている。
    # 2026-12-08、uufinds の実測に合わせたとき popular の分だけ旧構造
    #（.card-num が無く、QCボタンが「QC写真」という文字だけ）のまま取り残され、
    # それに気づく検査が無かった。§32.3 と同じ構図。
    BUILDERS = [
        ("build_static.py (make_card_html と popular のJS)", "build_static.py"),
        ("catalog-ui.js (makeCard)",                         "catalog-ui.js"),
    ]
    WANT_IN_BUILDER = [
        ('card-num',   "価格行は .card-num で包む"),
        ('btn-qc',     "QCボタンの class"),
        ('</svg>QC<', "QCボタンは虫眼鏡 + 「QC」の文字"),
        # 2026-12-09。購入ボタンを「Oopbuy」+ マークにしたとき、ここに検査が
        # 無いと popular のJSだけ「購入」のまま取り残される（12-08 と同じ構図）
        ('btn-buy oop', "行き先が Oopbuy のときだけ付ける class"),
    ]
    bad = []
    for label, f in BUILDERS:
        if not os.path.exists(f):
            continue
        src = read(f)
        for frag, desc in WANT_IN_BUILDER:
            if frag not in src:
                bad.append(f"{label} に {desc}")
    # build_static.py は2つのビルダーを持つので、QCの文字が2回出るはず
    if os.path.exists("build_static.py"):
        src = read("build_static.py")
        n = src.count("</svg>QC<")
        if n < 2:
            bad.append(f"build_static.py のQCボタンが {n} 箇所しかない"
                       f"（make_card_html と popular のJS で2箇所）")
        n = src.count("btn-buy oop")
        if n < 2:
            bad.append(f"build_static.py の購入ボタンの出し分けが {n} 箇所しかない"
                       f"（make_card_html と popular のJS で2箇所）")
    if bad:
        ng("カードを組み立てる箇所がずれている: %s" % "・".join(bad))
    else:
        ok("カードを組み立てる3箇所（生成ページ・popular・catalog-ui.js）が同じ形")

    # (f) 生成ページにも拡縮が入っているか（無作為に抜き取る）
    fs = glob.glob("products/*.html")
    if fs:
        random.seed(1)
        smp = random.sample(fs, min(50, len(fs)))
        bad = [p for p in smp
               if "--ui-unit:" + _UNIT_PC not in read_with_css(p)]
        if bad:
            ng("生成ページに拡縮が無い: %d/%d 件" % (len(bad), len(smp)))
        else:
            ok("生成ページ %d 件すべてに拡縮の定義がある" % len(smp))




# ── 16. 購入リンク（Oopbuy 移行、2026-12-08） ────────────────────────
print("\n[16] 購入リンクが Oopbuy になっているか")

# Oopbuy の商品リンクの形。oopbuy.py / oopbuy-link.js の両方がこれを作る。
OOP_SHAPE = re.compile(
    r"^https://oopbuy\.com/product/(WEIDIAN|TAOBAO|1688)/(\d+)"
    r"\?&inviteCode=([A-Z0-9]+)&goodsInviteCode=\3&sourceChannel=41&idp=1$")

# (a) 招待コードとクエリ文字列が Python と JS で一字も違わないか。
#     ここがずれると片方のページだけ報酬が付かない。気づけない種類の事故。
try:
    pys = read("oopbuy.py")
    jss = read("oopbuy-link.js")
    m_py = re.search(r'INVITE_CODE\s*=\s*"([^"]+)"', pys)
    m_js = re.search(r"OOPBUY_QUERY\s*=\s*'([^']+)'", jss)
    m_pyq = re.search(r'OOPBUY_QUERY\s*=\s*\(\s*\n?\s*"([^"]+)"', pys)
    if not (m_py and m_js and m_pyq):
        ng("oopbuy.py / oopbuy-link.js から招待コードを読み取れない")
    else:
        code = m_py.group(1)
        py_q = m_pyq.group(1).replace("%s", code)
        js_q = m_js.group(1)
        if py_q != js_q:
            ng("クエリ文字列が Python と JS でずれている:\n"
               "       py=%s\n       js=%s" % (py_q, js_q))
        elif "goodsInviteCode=" + code not in js_q:
            # goodsInviteCode が無いとクリックが「リンク報酬」として
            # 記録されない（Oopbuy の goods-details.js の実測）
            ng("goodsInviteCode が招待コードと一致しない: %s" % js_q)
        else:
            ok("招待コードとクエリ文字列が Python と JS で一致（%s）" % code)
except FileNotFoundError as e:
    ng("購入リンクの正本が無い: %s" % e)

# (b) どのページにも kakobuy の URL が残っていないか。
#     コメントは落とす（経緯の説明で kakobuy.com に触れているため）。
#     search.html は「古い Kakobuy リンクを貼られたら読む」互換があるので、
#     判定は "kakobuy.com/" を href/建てている URL として持つかどうかで見る。
bad = []
for p in SURFACES + GENERATED + ["tools.html", "converter.html", "admin.html",
                                 "catalog-ui.js", "oopbuy-link.js", "oopbuy.py",
                                 "build_static.py"]:
    if not os.path.exists(p):
        continue
    s = nocomment(read(p))
    if p.endswith(".py"):
        # Python の docstring も落とす。oopbuy.py は移行の経緯として
        # 旧 Kakobuy の URL 形式そのものを書いているため、落とさないと
        # 自分の説明文で落ちる（この型の誤検知は今日で3度目）。
        s = re.sub(r'"""[\s\S]*?"""', " ", s)
    for m in re.finditer(r'https?://(?:www\.)?kakobuy\.com[^"\'\s<>`]*', s):
        bad.append("%s: %s" % (p, m.group(0)[:60]))
if bad:
    ng("kakobuy.com のリンクが残っている: %s" % "・".join(bad[:6]))
else:
    ok("どの面にも kakobuy.com のリンクは無い")

# (c) toOopbuyLink などを呼ぶページは /oopbuy-link.js を読み込んでいるか。
#     読み込み忘れると、商品URLを貼ったときに何も起きない（例外で止まる）。
bad = []
for p in ["index.html", "catalog.html", "search.html", "converter.html", "admin.html"]:
    if not os.path.exists(p):
        continue
    s = read(p)
    uses = re.search(r"\b(toOopbuyLink|oopbuyParse|oopbuySourceUrl|oopbuyChannelLetter)\s*\(", s)
    loads = 'src="/oopbuy-link.js"' in s
    if uses and not loads:
        bad.append("%s が %s を使うのに /oopbuy-link.js を読んでいない" % (p, uses.group(1)))
if bad:
    ng("・".join(bad))
else:
    ok("変換を使うページはすべて /oopbuy-link.js を読み込む")

# (d) 生成物の購入リンクが全部この形か。形が崩れても見た目は変わらないので
#     機械で見るしかない。19,217 枚を全部読むと遅いので抜き取りにしてある。
#     捕まえたいのは「生成側の書式がずれた」という全ページに出る壊れ方で、
#     それなら抜き取りで必ず当たる（oopbuy.py の書式を実際に崩して確認した）。
#     1 枚だけ壊れている場合は当たらないが、全ページ同じ経路で作るので
#     そういう壊れ方はしない。
pats = glob.glob("products/*.html")
if pats:
    random.seed(16)
    smp = random.sample(pats, min(120, len(pats)))
    bad, n_link = [], 0
    for p in smp:
        s = read(p)
        # class は "btn-primary oop" のように修飾が付くことがある。
        # 2026-12-09、完全一致で書いていたせいで 120 本が 0 本になり、
        # 「0 本すべて正しい」と空振りで通った。本数の下限も見ること。
        for m in re.finditer(r'class="btn-(?:buy|primary)[^"]*" href="([^"]+)"', s):
            u = m.group(1).replace("&amp;", "&")
            if "oopbuy.com" not in u:
                continue  # 変換できず元URLに落ちた商品（約0.4%）
            n_link += 1
            if not OOP_SHAPE.match(u):
                bad.append("%s: %s" % (os.path.basename(p), u[:90]))
    if bad:
        ng("生成ページの購入リンクの形が違う: %s" % "・".join(bad[:3]))
    elif n_link < len(smp) * 0.9:
        # 空振りで通るのを防ぐ。抜き取った枚数の9割は拾えるはず
        ng("生成ページから購入リンクを %d 本しか拾えなかった（%d 枚を抜き取り）。"
           "class 名か markup が変わって正規表現が当たっていない" % (n_link, len(smp)))
    else:
        ok("生成ページの購入リンク %d 本すべてが Oopbuy の形（%d 枚を抜き取り）"
           % (n_link, len(smp)))

# (e) catalog.html が読む data/cat/*.json に oopbuy と c があるか。
#     oopbuy が無いと購入ボタンのリンク先が消え、c が無いと仕入先の
#     絞り込みが黙って全件0になる（どちらも画面を見ただけでは気づかない）。
cats = glob.glob("data/cat/*.json")
if not cats:
    ng("data/cat/*.json が無い（ビルドしていない）")
else:
    tot = n_oop = n_c = 0
    kk = 0
    no_letter = []
    for f in cats:
        for it in json.loads(read(f))["products"]:
            tot += 1
            # oopbuy は「変換できなければ元URLを入れる」ので、空でないことは
            # Oopbuy のリンクである証拠にならない。ホストで見る。
            is_oop = (it.get("oopbuy") or "").startswith("https://oopbuy.com/")
            if is_oop:
                n_oop += 1
                if it.get("c"):
                    n_c += 1
                else:
                    no_letter.append(it.get("oopbuy", "")[:70])
            if "kakobuy" in it:
                kk += 1
    if kk:
        ng("data/cat に kakobuy 項目が %d 件残っている（容量の無駄）" % kk)
    elif tot == 0:
        ng("data/cat に商品が無い")
    else:
        rate = 100.0 * n_oop / tot
        # Oopbuy は商品IDを要求するので 100% にはならない。
        # 2026-12-08 の実測は 99.60%。これを大きく下回ったら
        # URL の読み取りが壊れている。
        if rate < 99.0:
            ng("購入リンクが付いた商品が %.2f%% しかない（%d/%d）。"
               "URL の読み取りが壊れていないか確かめること" % (rate, n_oop, tot))
        elif no_letter:
            ng("Oopbuy のリンクがあるのに仕入先の文字（c）が無い商品が %d 件: %s"
               % (len(no_letter), no_letter[0]))
        else:
            ok("data/cat の購入リンク %.2f%%（%d/%d）・仕入先の文字も全件"
               % (rate, n_oop, tot))

# (f) 短縮リンクの展開表が全部の短縮リンクを覆っているか。
#     足りないぶんは購入リンクが作れず元URLに落ちる（報酬が付かない）。
if os.path.exists("products.json") and os.path.exists("shortlinks.json"):
    try:
        import oopbuy as _oop
        prods = json.loads(read("products.json"))["products"]
        table = json.loads(read("shortlinks.json"))
        missing = set()
        for p in prods:
            for u in (p.get("purchase", ""), _oop.inner_url(p.get("kakobuy", ""))):
                if u and "k.youshop10.com" in u and not table.get(u):
                    missing.add(u)
        if missing:
            ng("短縮リンク %d 件が shortlinks.json に無い。"
               "python resolve_shortlinks.py を走らせること" % len(missing))
        else:
            ok("短縮リンク %d 件すべて展開済み（shortlinks.json）" % len(table))
    except Exception as e:
        ng("短縮リンクの確認に失敗: %s" % e)

# (g) 価格を取るスクリプトは kakobuy の項目を読み続けること。
#     products.json の kakobuy は「購入リンク」ではなく
#     「価格を読みに行くページ」として使っている。消すと毎日の
#     価格更新が静かに止まる。
bad = []
for p in ("fetch_prices.py", "fetch_kb_prices.py"):
    if os.path.exists(p) and 'kakobuy' not in read(p):
        bad.append(p)
if bad:
    ng("価格取得が kakobuy を見なくなっている: %s"
       "（products.json の kakobuy は価格スクレイプ用。消さない）" % "・".join(bad))
else:
    ok("価格取得は kakobuy のページを読み続けている（価格の出どころ）")

# (h) 購入ボタンのマーク（2026-12-09）。
#     ボタンが「Oopbuy」と名乗るのは行き先が Oopbuy のときだけ。
#     画像が git に無いと Cloudflare Pages はトップページの HTML を 200 で返すので、
#     壊れた画像がボタンの中に出る（項目17 と同じ罠）。
#     ファイル名は直書きせず、CSS の url(/...) から引く。
try:
    css_src = read("build_static.py") + read("search.html")
    assets = sorted(set(re.findall(r"url\(/([^)\"']+)\)", css_src)))
    if not assets:
        ng("購入ボタンのマークを指す url(/...) がどこにも無い")
    else:
        tracked = set(subprocess.run(["git", "-c", "safe.directory=*", "ls-files"],
                                     capture_output=True, text=True).stdout.split())
        missing = [a for a in assets if a not in tracked]
        if missing:
            ng("CSS が指す画像が git に入っていない: %s" % "・".join(missing))
        else:
            ok("CSS が指す画像 %d 件すべて git に入っている（%s）"
               % (len(assets), "・".join("/" + a for a in assets)))
except Exception as e:
    ng("購入ボタンのマークの確認に失敗: %s" % e)


# ───────────────────────────────────────────────
print("\n[17] ページが読む JS と画像が本当に配信されるか")
# ───────────────────────────────────────────────
# Cloudflare Pages は**存在しないパスに 404 ではなく 200 とトップページの
# HTML を返す**。だから /oopbuy-link.js が上がり損ねても 404 にはならない。
# ブラウザは HTML を JS として読み、構文エラーになり、toOopbuyLink が
# 未定義になり、カタログの購入ボタンが黙って全部死ぬ。表示は何も変わらない
# ので気づけない。変換を共有ファイル1本に寄せたことで増えた唯一の壊れ方。

JS_FILES = page_js()

# (a) git に入っているか。入っていなければ Pages には上がらない。
#     「手元にはあるがコミットされていない」が一番ありそうな落ち方。
try:
    _ls = subprocess.run(["git", "-c", "safe.directory=*", "ls-files"],
                         capture_output=True, text=True, check=True)
    tracked = set(_ls.stdout.replace("\r", "").split("\n"))
except Exception as e:
    tracked = None
    print("  --   git が読めないので飛ばす（%s）" % e)
if tracked is not None:
    missing = [j for j in JS_FILES if j not in tracked]
    if missing:
        ng("ページが読む JS が git に入っていない: %s。Pages には上がらず、"
           "404 ではなく 200 + HTML が返るので購入ボタンが黙って死ぬ"
           % "・".join("/" + m for m in missing))
    else:
        ok("ページが読む JS %d 本すべて git に入っている（%s）"
           % (len(JS_FILES), "・".join("/" + j for j in JS_FILES)))

# (b) _headers で no-cache になっているか。
#     HTML は no-cache なのに JS が長く残ると、新しい HTML に古い JS が当たる。
#     build_headers() がファイル名を直書きしていたせいで /oopbuy-link.js が
#     抜けていた。生成側は読み込み元から引くようにしたので、ここは見張り。
if os.path.exists("_headers"):
    _h = read("_headers")
    uncached = []
    for j in JS_FILES:
        m = re.search(r"^/%s\s*\n\s*Cache-Control:\s*([^\n]+)" % re.escape(j),
                      _h, re.M)
        if not m or "no-cache" not in m.group(1):
            uncached.append(j)
    if uncached:
        ng("_headers に no-cache の規則が無い JS: %s。"
           "新しい HTML に古い JS が当たる" % "・".join("/" + u for u in uncached))
    else:
        ok("ページが読む JS は _headers で全部 no-cache")

# (c) 本番が本当に JS を返しているか。--live のときだけ取りに行く。
#     ローカルの検査は push 前に走らせるものなので、既定では見ない。
if not LIVE:
    print("  --   本番の配信は見ていない（見るには --live）")
else:
    import hashlib
    import time
    import urllib.request
    # JS だけでなく、CSS が url(/...) で指す画像も見る。同じ罠にかかるため
    # （上がり損ねると 404 ではなく 200 + HTML が返り、ボタンの中に
    #  壊れた画像が出る）。ファイル名は直書きせず CSS から引く。
    _css = read("build_static.py") + (read("search.html") if os.path.exists("search.html") else "")
    LIVE_FILES = JS_FILES + [a for a in sorted(set(re.findall(r"url\(/([^)\"']+)\)", _css)))
                             if a not in JS_FILES]
    for j in LIVE_FILES:
        if not os.path.exists(j):
            continue
        # 比べる相手は**コミットされたバイト列**であって、作業ツリーの
        # ファイルではない。Windows の作業ツリーは CRLF、git と Pages は
        # LF なので、作業ツリーと比べると catalog-ui.js と click-tracker.js が
        # 毎回「本番と違う」と出る（実際に出した。本番は正しかった）。
        # ここが答えるのは「push したものが届いたか」なので HEAD が正しい。
        try:
            blob = subprocess.run(
                ["git", "-c", "safe.directory=*", "show", "HEAD:" + j],
                capture_output=True, check=True).stdout
        except Exception:
            blob = io.open(j, "rb").read()
        want = hashlib.sha256(blob).hexdigest()
        url = "%s%s?cb=%d" % (SITE, j, time.time())
        req = urllib.request.Request(url, headers={
            "User-Agent": "pandora-check/1.0",
            "Cache-Control": "no-cache"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read()
        except Exception as e:
            ng("本番の /%s が取れない: %s" % (j, e))
            continue
        if body[:400].lstrip()[:1] == b"<":
            ng("本番の /%s が中身ではなく HTML を返している"
               "（Pages の身代わりページ）。購入ボタンが死んでいる" % j)
        elif hashlib.sha256(body).hexdigest() != want:
            ng("本番の /%s がコミット済みと違う（デプロイ待ちか失敗）: 本番 %s… / コミット済み %s…"
               % (j, hashlib.sha256(body).hexdigest()[:12], want[:12]))
        else:
            ok("本番の /%s がコミット済みと一致（%s…）" % (j, want[:12]))



print("\n[18] 2026-12-14〜15 の直し（商品ページの中身・そぎ落とし・細かい所）")

_bsrc = read("build_static.py")
_jsrc = read("catalog-ui.js")
_asrc = read("admin.html")
_isrc = read("index.html")
_csrc = read("catalog.html")
_nospace = lambda t: t.replace(" ", "").replace("\t", "")

# ── 18-1 商品ページに出品情報（サイズ/カラー/対象/バッチ）が出ている ──
# 2026-12-13 に一覧のカードをここへのリンクにしたので、19,217枚が初めて
# 主導線に乗った。それまで body は 1,951バイトで、products.json の
# sizes(7,044) colors(4,221) skus(7,851) gender(7,176) batch(2,001) を
# 1つも出していなかった。
bad = []
_pj = json.load(io.open("products.json", encoding="utf-8"))["products"]
_withsz = [p for p in _pj if p.get("sizes")]
_hit = _miss = 0
for p in _withsz[:400]:
    uid = str(p.get("yupoo_id") or "").strip()
    if not uid:
        m = re.search(r"/albums/(\d+)", str(p.get("yupoo") or ""))
        uid = m.group(1) if m else ""
    f = os.path.join(ROOT, "products", uid + ".html")
    if not uid or not os.path.exists(f):
        continue
    t = read(f)
    if 'class="spec-sizes"' in t:
        _hit += 1
    else:
        _miss += 1
if _hit == 0:
    bad.append("サイズを持つ商品のページに spec-sizes が1枚も無い")
elif _miss > _hit:
    bad.append("サイズが出ていないページのほうが多い（出 %d / 無 %d）" % (_hit, _miss))
# 組み立て側が消えていないこと。コメントアウトでは通らないよう、
# 実行される行そのものを空白抜きで見る。
for need, why in (('rows.append(\'<dt>サイズ</dt><dd class="spec-sizes">%s</dd>\'%chips)', "サイズの行"),
                  ('spec=(\'<dl class="product-spec">\'+"".join(rows)+"</dl>"', "dl の組み立て"),
                  ("{spec}", "テンプレートへの差し込み")):
    if _nospace(need) not in _nospace(_bsrc):
        bad.append("build_static.py に%sが無い" % why)
if bad:
    ng("商品ページの出品情報: %s" % "・".join(bad))
else:
    ok("商品ページにサイズ/カラー/対象/バッチが出ている（%d/%d 枚で確認）" % (_hit, _hit + _miss))

# ── 18-2 在庫の数値を出さない ───────────────────────────────────────
# 仕入元の在庫表は 200 を 22,717行に入れ、最大 999,999,999、479,386 の
# ような値も並ぶ（2026-12-14 実測）。数として信用できないので
# 「在庫 N 個」とは名乗れない。0 のサイズを薄く見せるだけにしてある。
bad = []
_smp3 = sorted(glob.glob("products/*.html"))[:200]
for f in _smp3:
    t = read(f)
    if re.search(r"在庫\s*[0-9０-９]", t) or "999999999" in t or "479386" in t:
        bad.append(os.path.basename(f))
if bad:
    ng("商品ページが在庫の数値を出している（信用できない値）: %s" % bad[:3])
else:
    ok("商品ページは在庫の数値を出していない（出どころの値が 最大999,999,999）")

# ── 18-3 JSON の null が "None" と表示されていない ──────────────────
# str(p.get("batch","")) だと JSON の null が str(None)=="None" になり、
# <dd>None</dd> と出る。実際に出た（2026-12-14）。
bad = [os.path.basename(f) for f in _smp3 if "<dd>None</dd>" in read(f)]
if bad:
    ng("商品ページに <dd>None</dd> が出ている: %s" % bad[:3])
elif _nospace('str(p.get("batch") or "").strip()') not in _nospace(_bsrc):
    ng("build_static.py の batch が `or \"\"` を通っていない（null が None と出る）")
else:
    ok("JSON の null が \"None\" と表示されていない")

# ── 18-4 商品ページのタグがリンクになっている ───────────────────────
# カードのタグは押すと絞り込めるのに、商品ページでは見た目が同じまま
# 死んでいた（監査 🟡10）。
bad = []
_lnk = [f for f in _smp3[:60] if '<a class="tag tag-brand" href="/catalog?brand=' in read(f)]
_spn = [f for f in _smp3[:60] if '<span class="tag tag-brand"' in read(f)]
if len(_lnk) < 50:
    bad.append("リンクになっているのが 60枚中 %d 枚しかない" % len(_lnk))
if _spn:
    bad.append("%d 枚が span のまま" % len(_spn))
if bad:
    ng("商品ページのタグ: %s" % "・".join(bad))
else:
    ok("商品ページのタグが /catalog の絞り込みへのリンクになっている")

# ── 18-5 題名の末尾の管理番号を3実装すべてで落としている ────────────
# 同じ規則が build_static.py / catalog-ui.js / admin.html の3つにある。
# 片方だけ直すと表示が食い違う（過去に2,245件で起きた）。
bad = []
for src, name, pats in (
        (_bsrc, "build_static.py",
         (r'r"\s*#\s*\d{6,}\s*$"', r'r"\s*\d{3,}\s*#\s*$"', r'r"\s+\d{8}\s*$"')),
        (_jsrc, "catalog-ui.js",
         (r"/\s*#\s*\d{6,}\s*$/", r"/\s*\d{3,}\s*#\s*$/", r"/\s+\d{8}\s*$/")),
        (_asrc, "admin.html",
         (r"/\s*#\s*\d{6,}\s*$/", r"/\s*\d{3,}\s*#\s*$/", r"/\s+\d{8}\s*$/"))):
    for pat in pats:
        if _nospace(pat) not in _nospace(src):
            bad.append("%s に %s が無い" % (name, pat))
# admin.html だけ漢字2文字以上を丸ごと消す古い実装が残っていた
if "u4e00-" in _asrc.replace("\\", ""):
    bad.append("admin.html に漢字を丸ごと消す規則が戻っている")
# 実データで、末尾の管理番号が残っていないこと
# _bs は後の項目で別の物に上書きされるので、ここで取り直す。
import importlib.util as _ilu
_sp18 = _ilu.spec_from_file_location("_bs18", "build_static.py")
_bs18 = _ilu.module_from_spec(_sp18); _bs18.__name__ = "_bs18"
_sp18.loader.exec_module(_bs18)
_left = [t for t in (_bs18.clean_title(p.get("title", "")) for p in _pj)
         if re.search(r"#\s*\d{6,}\s*$|\s\d{8}\s*$", t)]
if _left:
    bad.append("題名 %d 件に管理番号が残っている（例 %s）" % (len(_left), _left[0][:40]))
if bad:
    ng("題名の管理番号: %s" % "・".join(bad[:4]))
else:
    ok("題名の末尾の管理番号を3実装すべてで落としている（# +6桁/3桁+#/裸の8桁）")

# ── 18-6 題名が語の切れ目で折れる ───────────────────────────────────
# break-all は「どこでも割る」ので単語の途中で切れていた（監査 🟡12）。
if "word-break:break-all" in _bsrc:
    ng(".card-title に word-break:break-all が戻っている（単語の途中で切れる）")
elif "overflow-wrap:anywhere" not in _bsrc:
    ng(".card-title に overflow-wrap:anywhere が無い")
else:
    ok("カードの題名が語の切れ目で折れる（break-all をやめた）")

# ── 18-7 人気ページの画像に alt が入っている ────────────────────────
# 98枚すべてが alt="" だった（監査 🟢）。
bad = []
if "escAttr" not in _bsrc:
    bad.append("escAttr が無い")
if _nospace("""alt="' + escAttr(title) + '\"""") not in _nospace(_bsrc):
    bad.append("人気ページの img が alt に題名を入れていない")
_pop = read("popular/index.html")
if 'class="card-img" src="\' + img_abs + \'" alt=""' in _pop:
    bad.append("生成された popular/index.html に alt=\"\" が残っている")
if bad:
    ng("人気ページの alt: %s" % "・".join(bad))
else:
    ok("人気ページの商品画像に題名の alt が入る（98枚すべて空だった）")

# ── 18-8 キーボードの居場所（focus-visible）───────────────────────
# 生成ページの focus 規則は .theme-btn 1つだけで、tab で通る要素は209個
# あった（監査 🟢）。共通CSSに置いたので全ページに届く。
bad = []
_need_focus = ("a:focus-visible", "button:focus-visible", "select:focus-visible",
               "input:focus-visible")
for n in _need_focus:
    if n not in _bsrc:
        bad.append("共通CSSに %s が無い" % n)
_fmiss = [f for f in sorted(glob.glob("products/*.html"))[:20]
          if "a:focus-visible" not in read_with_css(f)]
if _fmiss:
    bad.append("生成ページ %d/20 枚に届いていない" % len(_fmiss))
for s_, nm in ((_isrc, "index.html"), (_csrc, "catalog.html")):
    if "a:focus-visible" not in s_:
        bad.append("%s に届いていない" % nm)
if bad:
    ng("focus の規則: %s" % "・".join(bad))
else:
    ok("tab で通る要素に居場所が出る（a/button/select/input の focus-visible）")

# ── 18-9 /catalog に見出しがある ────────────────────────────────────
# 他の8ページには有るのに /catalog だけ h1〜h6 が1つも無かった（監査 🟢）。
# 見える位置に足すと貼り付きヘッダーの高さが変わるので読み上げ専用。
bad = []
if not re.search(r"<h1[ >]", _csrc):
    bad.append("catalog.html に h1 が無い")
if ".sr-only{" not in _csrc:
    bad.append("catalog.html に .sr-only の規則が届いていない")
if "position:absolute" not in re.sub(r"\s", "", _bsrc)[
        re.sub(r"\s", "", _bsrc).find(".sr-only{"):][:200].replace(" ", ""):
    bad.append("共通CSSの .sr-only が画面から外していない")
if bad:
    ng("/catalog の見出し: %s" % "・".join(bad))
else:
    ok("/catalog に見出しがある（読み上げ専用・貼り付き高は動かさない）")

# ── 18-10 順位バッジのコントラスト ──────────────────────────────────
# 3位は白文字 on ブロンズ #CD7F32 = 3.14:1 だった（監査が実測）。
# 1位・2位は色指定が無く var(--on-accent) を継ぐので、明るい配色では
# 金に白 1.4:1 / 銀に白 1.8:1 になる（監査は暗い配色だけを測った）。
bad = []
for cls, want in ((".rank.top1{{", "#3a2e00"), (".rank.top2{{", "#262626"),
                  (".rank.top3{{", "#2b1a08")):
    i = _bsrc.find(cls)
    seg = _bsrc[i:i + 80] if i >= 0 else ""
    if "color:" + want not in seg:
        bad.append("%s に color:%s が無い" % (cls.replace("{{", ""), want))
if "color:#fff}}" in _bsrc[_bsrc.find(".rank.top3{{"):_bsrc.find(".rank.top3{{") + 80]:
    bad.append("3位が白文字に戻っている（3.14:1）")
if bad:
    ng("順位バッジの文字色: %s" % "・".join(bad))
else:
    ok("順位バッジ1〜3位が配色によらない濃い文字（白だと 3.14:1 だった）")

# ── 18-11 そぎ落としたものが戻っていない ────────────────────────────
# 利用者の「いらない部分をそぎ落としていきましょう」で外したもの。
bad = []
if "trust-section" in _isrc:
    bad.append("3ステップの説明が index.html に戻っている")
if "trust-step" in _isrc:
    bad.append(".trust-step の CSS が戻っている")
# セラー（37業者の屋号）は「詳しい条件」の中。#se 自体は残すので
# ?seller= も絞り込みの重ね合わせの検査も今までどおり動く。
for s_, nm in ((_isrc, "index.html"), (_csrc, "catalog.html")):
    i = s_.find('<details class="adv">')
    if i < 0:
        bad.append("%s に「詳しい条件」が無い" % nm)
    elif 'id="se"' not in s_[i:i + 400]:
        bad.append("%s のセラーが「詳しい条件」の外に出ている" % nm)
if ".adv>summary{" not in _bsrc:
    bad.append("共通CSSに .adv の規則が無い")
if bad:
    ng("そぎ落とし: %s" % "・".join(bad))
else:
    ok("3ステップ説明は外したまま／セラーは「詳しい条件」の中（#se は残す）")

# ── 18-12 カード題名リンクの当たり判定 ──────────────────────────────
# 高さ16px しか無かった（監査 🟢）。inline のまま縦 padding を足すと
# 当たり判定だけ広がり、2行clamp と height:50px は動かない。
if _nospace(".card-title a{padding:5px 0;margin:-5px 0}") not in _nospace(_bsrc):
    ng("カード題名リンクの当たり判定を広げる規則が無い")
else:
    ok("カード題名リンクの当たり判定が 26px（箱の高さは動かさない）")



print("\n[19] 2026-12-15 スマホを uufinds に合わせた（実測して寸法を写した）")

# 2026-12-15。利用者の「スマホで閲覧しにくい。uufinds のスマホ表示を
# 徹底的に調べて適応してほしい。目標は完全コピー」に対する実測と反映。
#
# 12-08 の実測は配信されている CSS ファイルを読んだだけで、描画結果は
# 測っていなかった。今回は Chrome を 390x844・iPhone の UA・touch 有効で
# 起こし、uufinds を実際に描いて測った。uufinds は作り直されていて、
# 12-08 のクラス名（.qcfinds-mobile-rank-tabs など）はもう無い。
#
#   uufinds /imageSearchList   貼り付き 上64px + 下50px、最初の商品 y=64、
#                              1画面に出る商品 4枚、カード 169x329、
#                              外側16px・間20px、買うボタン 44px
#   PANDORA /catalog（前）      貼り付き 165px、最初の商品 y=217、
#                              1画面に出る商品 2枚、カード 175.5、間13px
#
# ここで見るのは「元に戻らないこと」。実寸は measure_ui.mjs が測る。
_b19 = read("build_static.py")
_c19 = read("catalog.html")
_i19 = read("index.html")
_s19 = read("search.html")
_u19 = read("catalog-ui.js")
_t19 = read("tabbar.js") if os.path.exists("tabbar.js") else ""
_ns = lambda t: t.replace(" ", "").replace("\t", "")

# ── 19-1 下タブバーの正本が1つで、全ページに届く ───────────────────
# 手で3ページに写すと必ずどれかが古くなる（§32.3 の失敗）。
# markup を各ページに焼くと商品ページ 19,217枚で +4,345 バイト/枚、
# 合計 95MB -> 178MB になる（2026-12-15 に実測）。script タグ1本で配る。
bad = []
if not _t19:
    bad.append("tabbar.js が無い")
else:
    for need, why in (("bar.className = 'tabbar'", "下タブバーを組んでいない"),
                      ("bt.className = 'backtop'", "「先頭へ」を組んでいない"),
                      ("document.body.appendChild(bar)", "下タブバーを置いていない")):
        if _ns(need) not in _ns(_t19):
            bad.append(why)
if """TABBAR_HTML = '<script src="/tabbar.js" defer></script>'""" not in _b19:
    bad.append("TABBAR_HTML が tabbar.js を読む1行になっていない")
if '"TABBAR": ("<!-- ==PANDORA:TABBAR:BEGIN==' not in _b19:
    bad.append("TABBAR のマーカーが登録されていない")
if _ns('if kind == "TABBAR":\n        return TABBAR_HTML') not in _ns(_b19):
    bad.append("shared_block が TABBAR を返さない")
if "+ TABBAR_HTML +" not in _b19:
    bad.append("生成ページの FOOTER_HTML に下タブバーが入っていない")
for nm, src in (("index.html", _i19), ("catalog.html", _c19), ("search.html", _s19)):
    if '/tabbar.js' not in src:
        bad.append(nm + " に下タブバーが無い")
    if "PANDORA:TABBAR:BEGIN" not in src:
        bad.append(nm + " にマーカーが無い（次の sync で消える）")
_gen = [p for p in ("popular/index.html", "luxury/index.html") if os.path.exists(p)]
_pp = glob.glob(os.path.join("products", "*.html"))[:1] if os.path.isdir("products") else []
for p in _gen + _pp:
    if '/tabbar.js' not in read(p):
        bad.append(p + " に下タブバーが届いていない")
# 1枚あたりの重さ。焼き戻すと 19,217枚で 80MB 増える。
if _pp:
    _sz = os.path.getsize(_pp[0])
    if _sz > 6000:
        bad.append("商品ページが %d バイト（markup を焼き戻していないか）" % _sz)
if bad:
    ng("下タブバー: %s" % "・".join(bad))
else:
    ok("下タブバーの正本は1つで、手書き3ページと生成ページに届いている")

# ── 19-2 下タブバーが画面の「下」に出る ────────────────────────────
# 生成ページの nav{position:sticky;top:0} が <nav class="tabbar"> にも当たる。
# top と bottom と height が同時に決まると top が勝ち、下タブが画面の
# 一番上に出てヘッダーを覆う。2026-12-15 に実測（rectTop=0）で見つけた。
# catalog.html は nav{} の写しを持たないので、そこだけ正しく見えていた。
# .tabbar{...} は2つある（PC 側の display:none と、スマホ側の本体）。
# 先頭を取ると PC 側の display:none を読んでしまい、何を壊しても
# 同じ NG が出る＝検査が実質死ぬ。中身で選ぶ。
# （2026-12-11 に .browse で同じ踏み方をしている。）
_tb = [d for d in re.findall(r"\.tabbar\{([^}]*)\}", _b19) if "bottom" in d or "fixed" in d]
bad = []
if not _tb:
    bad.append(".tabbar の本体（画面に貼り付く側）の指定が無い")
else:
    d = _tb[0]
    for need, why in (("position:fixed", "position:fixed でない"),
                      ("top:auto", "top:auto が無い（nav{top:0} に負けて上に出る）"),
                      ("bottom:0", "bottom:0 が無い"),
                      ("border-bottom:0", "border-bottom:0 が無い（nav{} の下線が出る）")):
        if need not in d:
            bad.append(why)
if bad:
    ng("下タブバーの置き場所: %s" % "・".join(bad))
else:
    ok("下タブバーは画面の下（top:auto で nav{top:0} を打ち消している）")

# ── 19-3 下タブバーの寸法が uufinds の実測どおり ───────────────────
# view.nut-tabbar height:50px / アイコン 20x20 / ラベル 10px /
# 中央だけ 44x44・border-radius:50%・左右 15px。
MEAS = [
    (r"\.tabbar\{[^}]*height:50px",            "高さ 50px"),
    (r"\.tabbar\{[^}]*justify-content:space-around", "space-around で割り付け"),
    (r"\.tabbar-ico\{[^}]*width:20px;height:20px", "アイコン 20x20"),
    (r"\.tabbar-lb\{[^}]*font-size:10px",      "ラベル 10px"),
    (r"\.tabbar-fab\{[^}]*width:44px;height:44px", "中央の丸 44x44"),
    (r"\.tabbar-fab\{[^}]*margin:0 15px",      "中央の丸の左右 15px"),
    (r"\.tabbar-fab\{[^}]*border-radius:50%",  "中央は丸"),
]
miss = [d for pat, d in MEAS if not re.search(pat, _b19)]
if miss:
    ng("下タブバーの寸法が実測とずれている: %s" % "・".join(miss))
else:
    ok("下タブバーが uufinds の実測どおり（%d 項目）" % len(MEAS))

# ── 19-4 最後の行が下タブバーに隠れない ────────────────────────────
# body に場所を空けないと、一番下のカードの購入ボタンが永久に押せない。
if not re.search(r"body\{padding-bottom:50px\}", _b19):
    ng("body に下タブバーぶんの余白が無い（最後の行のボタンが押せない）")
else:
    ok("最後の行は下タブバーに隠れない（body の下に 50px）")

# ── 19-5 /catalog で画面に貼り付くのは1行だけ ──────────────────────
# シートは下タブバー（z-index:888）より前に出さないと、下側の「並び」と
# 「リセット」がタブバーに隠れて押せない（2026-12-15 に実測で発見）。
cm19 = _media(_c19)
bad = []
if ".tabrow{display:none}" not in cm19:
    bad.append("カテゴリの行がヘッダーに残っている")
if "height:calc(64 " not in cm19:
    bad.append("1行目が 64px でない")
mo = re.search(r"\.bar-rest\.open\{([\s\S]*?)\}", cm19)
mv = re.search(r"\.sheet-ov\.open\{([^}]*)\}", cm19)
zb = re.search(r"z-index:(\d+)", mo.group(1)) if mo else None
zv = re.search(r"z-index:(\d+)", mv.group(1)) if mv else None
if not zb or int(zb.group(1)) <= 888:
    bad.append("絞り込みシートが下タブバー（z-index:888）より後ろ")
if not zv or int(zv.group(1)) <= 888:
    bad.append("シートの覆いが下タブバーより後ろ")
if bad:
    ng("/catalog のスマホ: %s" % "・".join(bad))
else:
    ok("/catalog で貼り付くのはヘッダー1行だけ・シートはタブバーより前")

# ── 19-6 カードが uufinds の実測どおり ─────────────────────────────
# .ul .content 外側16px・間20px -> .li 169px、.details padding:10px 12px、
# .name 12px/18.5px の2行=37px、買うボタン min-height:44px。
CARD = [
    (r"\.grid\{grid-template-columns:repeat\(2,minmax\(100px,1fr\)\);gap:20px", "間 20px"),
    (r"#grid\{padding:0 16px\}",                     "外側 16px"),
    (r"\.card-body\{padding:10px 12px\}",            "本文の内側 10px 12px"),
    (r"\.card-title\{[^}]*line-height:18\.5px",      "題名の行送り 18.5px"),
    (r"\.card-title\{[^}]*height:37px",              "題名2行の高さ 37px"),
    (r"\.btn-buy\{height:44px",                      "購入ボタン 44px"),
    (r"\.btn-qc\{height:44px",                       "QCボタン 44px"),
    (r"\.wrap\{padding-left:16px;padding-right:16px\}", "生成ページの中身も左右16px"),
]
miss = [d for pat, d in CARD if not re.search(pat, _b19)]
if miss:
    ng("カードが uufinds の実測とずれている: %s" % "・".join(miss))
else:
    ok("カードが uufinds の実測どおり（%d 項目・169px / 間20px / ボタン44px）" % len(CARD))

# ── 19-7 index.html のカテゴリ帯がヘッダーの真下 ───────────────────
# nav を 70->64px にしたとき .cat-bar{top:70px} を置き忘れると 6px 浮く。
mi = re.search(r"\.nav-inner\{height:calc\((\d+) ", _media(_i19))
mc = re.search(r"\.cat-bar\{top:calc\((\d+) ", _media(_i19))
if not mi or not mc:
    ng("index.html のヘッダー高かカテゴリ帯の指定が読めない")
elif mi.group(1) != mc.group(1):
    ng("index.html のカテゴリ帯がヘッダーの真下に無い: nav=%s / cat-bar=%s"
       % (mi.group(1), mc.group(1)))
else:
    ok("index.html のカテゴリ帯はヘッダーの真下（%spx）" % mi.group(1))

# ── 19-8 スマホの絞り込みは「移す」だけで、PC へ戻せる ─────────────
# DOM を動かすので、置き場所を覚えて戻せないと PC 幅へ広げたとき
# カテゴリとモードがシートの中に取り残される。
m = re.search(r"^function syncMobileFilters\(\)\{([\s\S]*?)^\}", _u19, re.M)
bad = []
if not m:
    bad.append("syncMobileFilters が無い")
else:
    body = _ns(m.group(1))
    for need, why in (("_mobHome={", "戻す場所を覚えていない"),
                      ("insertBefore(tabrow,_mobHome.tn)", "PC へ戻すときカテゴリを戻していない"),
                      ("insertBefore(prim,_mobHome.pn)", "PC へ戻すときモードを戻していない"),
                      ("max-width:767.98px", "スマホ幅の判定が無い")):
        if _ns(need) not in body:
            bad.append(why)
if "addEventListener('resize',syncMobileFilters)" not in _ns(_u19):
    bad.append("幅が変わったときに呼んでいない")
if bad:
    ng("スマホの絞り込みの移動: %s" % "・".join(bad))
else:
    ok("絞り込みはスマホでシートへ移し、PC では元の位置へ戻る")

# ── 19-9 下タブの中央が絞り込みを開き、件数を出す ──────────────────
# ヘッダーの絞り込みボタンを隠したので、効いている条件の数をここに出さないと
# 「なぜ件数が少ないのか」が画面のどこにも無くなる。
bad = []
if "toggleFilterSheet" not in _t19:
    bad.append("中央の丸が絞り込みを開かない")
if _ns("fab.classList.toggle('has-filter',n>0)") not in _ns(_u19):
    bad.append("中央の丸に絞り込みの件数が出ない")
if ".fab-badge" not in _b19:
    bad.append("件数のバッジの CSS が無い")
if bad:
    ng("下タブの中央: %s" % "・".join(bad))
else:
    ok("下タブの中央が絞り込みを開き、効いている条件の数を出す")

# ── 19-10 「先頭へ」が uufinds の実測どおり ────────────────────────
# .floating-backtop__item 44x44 / border-radius:10px /
# background:rgba(0,0,0,.45) / 親の bottom:100px。
BT = [
    (r"\.backtop\{[^}]*width:44px;height:44px", "44x44"),
    (r"\.backtop\{[^}]*border-radius:10px",     "角丸 10px"),
    (r"\.backtop\{[^}]*background:rgba\(0,0,0,\.45\)", "地 rgba(0,0,0,.45)"),
    (r"\.backtop\{[^}]*bottom:100px",           "下から 100px"),
]
miss = [d for pat, d in BT if not re.search(pat, _b19)]
if miss:
    ng("「先頭へ」が実測とずれている: %s" % "・".join(miss))
else:
    ok("「先頭へ」が uufinds の実測どおり（44x44・角丸10・下100px）")

# ── 19-11 下タブバーは PC では出さない ─────────────────────────────
# uufinds も PC には下タブバーを置いていない。媒体問い合わせの外に
# display:none が無いと、1430px でも画面の下に居座る。
outside19 = re.sub(r"@media\([^)]*\)\{[\s\S]*?\n\}", "", _b19)
if not re.search(r"\.tabbar\{display:none\}", outside19):
    ng("下タブバーが PC でも出る（媒体問い合わせの外に display:none が無い）")
else:
    ok("下タブバーはスマホだけ（PC では display:none）")


print("\n[20] 2026-12-16 スマホのホームを uufinds のホームに合わせた")

# 2026-12-16。利用者の「スマホのホーム画面を完全再現してほしい」。
# 12-15 は一覧（/catalog）だけを写し、ホームは「uufinds も最初の商品が
# y=718 で PANDORA の 730 とほぼ同じ」という理由で触っていなかった。
# 深さが同じでも**中身の作りが違う**ことを見落としていた。
#
# uufinds /qcfinds を 390x844・iPhone の UA・touch 有効で描いて測った値:
#   hero : h1 36/40（2行80px）→ 検索の丸 358x64・角丸40 → 帯 320x178・
#          角丸32（次が38px覗く）→ 近道の丸 80x88（丸60・字14/20）
#   feed : 「見出し20/400 ›」＋「すべて見る14/500」＋ 横レール
#          （カード154x222・画像154角丸20・間16・外側16）を 48px おき
#   ページ全体 5,130px（6.1画面）。絞り込みは1つも無い。
#   PANDORA（前）: hero 419px（h1が46.8pxで「入れ/る」と割れていた）→
#          絞り込み一式 243px → 平らなグリッド。全体 11,136px（13.2画面）。
#
# ここで見るのは「元に戻らないこと」。実寸は measure_ui.mjs が測る。
_h20 = read("home-rails.js") if os.path.exists("home-rails.js") else ""
_i20 = read("index.html")
_hd20 = read("_headers") if os.path.exists("_headers") else ""

# ── 20-1 正本が1つで、ホームに届く ────────────────────────────────
# レールは 13本 x 20枚 = 260枚。markup を index.html に焼くと手で直せなく
# なるうえ、12-15 に下タブバーで踏んだ「各ページに焼いて 95MB -> 178MB」と
# 同じ筋の間違いになる。組み立てはこのファイル1本に置く。
bad = []
if not _h20:
    bad.append("home-rails.js が無い")
else:
    for need, why in (("function buildHomeRails", "レールを組む関数が無い"),
                      ("window.buildHomeRails = buildHomeRails",
                       "buildHomeRails を外へ出していない"),
                      ("function railCard", "商品の札を組んでいない"),
                      ("function brandCard", "ブランドの札を組んでいない")):
        if _ns(need) not in _ns(_h20):
            bad.append(why)
if '<script src="/home-rails.js"></script>' not in _i20:
    bad.append("index.html が home-rails.js を読んでいない")
if _ns("if(typeof buildHomeRails==='function')buildHomeRails(ALL);") not in _ns(_i20):
    bad.append("index.html が buildHomeRails を呼んでいない")
if 'id="home-rails"' not in _i20:
    bad.append("レールの置き場所 #home-rails が無い")
# markup を焼き戻していないこと。CSS に .rcard が出るのは正しいが、
# class="rcard" という markup が index.html に出たら焼き戻している。
if 'class="rcard"' in _i20 or "class='rcard'" in _i20:
    bad.append("レールの markup が index.html に焼かれている")
if "/home-rails.js" not in _hd20:
    bad.append("_headers に home-rails.js の no-cache が無い")
if bad:
    ng("ホームのレール: %s" % "・".join(bad))
else:
    ok("ホームのレールの正本は home-rails.js 1本で、index.html から届いている")

# ── 20-2 近道の丸が <nav> の貼り付きを打ち消している ──────────────
# .hq は <nav> なので nav{position:sticky;top:0;z-index:200;background;
# border-bottom;box-shadow} がそのまま当たる。打ち消さないと近道の丸が
# 帯になって画面の上に貼り付く。2026-12-15 に .tabbar で踏んだのと同じ罠
# （あのときは top が bottom に勝って下タブが画面の一番上に出た）。
bad = []
_m = re.search(r"nav\.hq\{([^}]*)\}", _i20)
if not _m:
    bad.append("nav.hq の打ち消しが無い")
else:
    body = _ns(_m.group(1))
    for need, why in (("position:static", "position を静に戻していない"),
                      ("background:none", "地を消していない"),
                      ("border-bottom:0", "下の線を消していない"),
                      ("box-shadow:none", "影を消していない")):
        if need not in body:
            bad.append(why)
if bad:
    ng("近道の丸が nav の貼り付きを拾う: %s" % "・".join(bad))
else:
    ok("近道の丸は nav{position:sticky} を打ち消している")

# ── 20-3 uufinds を実測した寸法がそのまま入っている ────────────────
# 数字を変えると「完全再現」でなくなる。出どころは BUILD.md の
# 「2026-12-16 スマホのホームを uufinds に合わせた」。
bad = []
_n20 = _ns(_i20)
for need, why in (
    ("font-size:max(14px,calc(36 * var(--ui-unit,1px)));line-height:calc(40 * var(--ui-unit,1px))",
     "h1 36/40"),
    (".hero-search-bar{height:calc(64 * var(--ui-unit,1px));border-radius:calc(40 * var(--ui-unit,1px))",
     "検索の丸 64・角丸40"),
    (".hb-card{flex:0 0 calc(320 * var(--ui-unit,1px));height:calc(178 * var(--ui-unit,1px));border-radius:calc(32 * var(--ui-unit,1px))",
     "帯 320x178・角丸32"),
    # 2026-12-20 に5つ目（優秀セラー）を足したので 80px 固定は捨てた。
    # uufinds は4つなので 5x80=400px が 390px に入らない。幅だけ等分に変え、
    # 高さ88 と丸60 は実測のまま。数字を消したのではなく置き換えである。
    (".hq-i{flex:1 1 0;min-width:0;width:auto;height:calc(88 * var(--ui-unit,1px))",
     "近道 等分x88"),
    (".hq-ico{width:calc(60 * var(--ui-unit,1px));height:calc(60 * var(--ui-unit,1px))",
     "近道の丸 60"),
    (".rail{margin:calc(48 * var(--ui-unit,1px)) 0 0}", "節の間 48"),
    ("font-size:max(14px,calc(20 * var(--ui-unit,1px)));font-weight:400;line-height:calc(28 * var(--ui-unit,1px))",
     "見出し 20/400/28"),
    (".rail-track{display:flex;gap:calc(16 * var(--ui-unit,1px));padding:0 calc(16 * var(--ui-unit,1px))",
     "レールの間16・外側16"),
    (".rcard{flex:0 0 calc(154 * var(--ui-unit,1px));width:calc(154 * var(--ui-unit,1px))",
     "カード幅 154"),
    (".rcard-ph{width:calc(154 * var(--ui-unit,1px));height:calc(154 * var(--ui-unit,1px))",
     "画像 154x154"),
    ("margin-bottom:calc(8 * var(--ui-unit,1px));border-radius:calc(20 * var(--ui-unit,1px))",
     "画像の下8・角丸20"),
    (".bcard{flex:0 0 calc(240 * var(--ui-unit,1px));width:calc(240 * var(--ui-unit,1px));height:calc(293 * var(--ui-unit,1px))",
     "ブランドの札 240x293"),
):
    if _ns(need) not in _n20:
        bad.append(why)
if bad:
    ng("ホームの寸法が uufinds の実測と違う: %s" % "・".join(bad))
else:
    ok("ホームの寸法は uufinds の実測どおり（h1 36/40・検索64・帯320x178・丸60・カード154x222）")

# ── 20-3b 近道の丸が画面に収まるか ──────────────────────────────────
# 80px 固定をやめて等分にした（2026-12-20、5つ目の優秀セラー）ので、
# 増やしすぎると丸がつぶれる。390px の画面で外側16ずつを引いた 358px を
# 人数で割る。丸そのものが 60px なので、1枠が 60px を切ったら破綻。
# 5つ = 71.6px でまだ入る。6つ = 59.7px で入らない。ここで止める。
_hq_n = len(re.findall(r'<a class="hq-i"', _i20))
_hq_slot = (390 - 32) / _hq_n if _hq_n else 0
if _hq_n < 4:
    ng("近道の丸が %d つしか無い（uufinds は4つ）" % _hq_n)
elif _hq_slot < 60:
    ng("近道の丸 %d つは 390px に入らない（1枠 %.1fpx・丸は 60px）" % (_hq_n, _hq_slot))
else:
    ok("近道の丸 %d つは 390px に収まる（1枠 %.1fpx・丸 60px）" % (_hq_n, _hq_slot))

# ── 20-4 ホームからは絞り込みと平らな一覧を畳む（DOM には残す） ────
# uufinds のホームには絞り込みが1つも無い。PANDORA も同じにして
# /catalog（下タブ中央の丸が開くシート）に任せる。ただし **消さない**。
# catalog-ui.js は #chips / #se / #grid を探すし、#se を消すと ?seller=
# が死んで 2026-12-09 の絞り込み合成の検査が3次元目を失う。
bad = []
if _ns(".browse,#grid,#load-more-wrap{display:none}") not in _n20:
    bad.append("スマホで絞り込みと平らな一覧を畳んでいない")
for need, why in (('id="chips"', "#chips"), ('id="se"', "#se"), ('id="grid"', "#grid")):
    if need not in _i20:
        bad.append(why + " を DOM から消している")
if bad:
    ng("ホームの絞り込み: %s" % "・".join(bad))
else:
    ok("ホームはスマホで絞り込みを畳み、DOM には #chips/#se/#grid を残している")

# ── 20-5 レールの高さを先に取っている ─────────────────────────────
# 中身は近づいてから作る。先に高さを取っておかないと、入った瞬間に
# 下が押し下げられて、指で送っている場所がずれる。
bad = []
if _ns("min-height:calc(222 * var(--ui-unit,1px))") not in _n20:
    bad.append("商品レールの高さ 222 を取っていない")
if _ns(".rail-b .rail-track{min-height:calc(293 * var(--ui-unit,1px))}") not in _n20:
    bad.append("ブランドレールの高さ 293 を取っていない")
if bad:
    ng("レールの高さ: %s" % "・".join(bad))
else:
    ok("レールは中身を入れる前に高さを取っている（縦が動かない）")

# ── 20-6 PC のホームは 12-15 のまま ────────────────────────────────
# 帯・近道の丸・レールはスマホのホームだけのもの。1430px の並びを変えない。
_m = re.search(r"\.hb,\.hq,#home-rails,\.hero-search-ico\{([^}]*)\}", _i20)
if not _m or "display:none" not in _ns(_m.group(1)):
    ng("PC で帯・近道の丸・レールを出している（1430px の並びが変わる）")
else:
    ok("帯・近道の丸・レールはスマホだけ（PC では display:none）")

# ── 20-7 本数を抑え、近づいてから中身を作る ───────────────────────
# PANDORA の型は 22 ある。全部レールにするとホームが 11.7画面になり
# （uufinds は 6.1画面）、送っても終わりが見えない。
bad = []
if "MAXCAT" not in _h20:
    bad.append("カテゴリのレールの本数を抑えていない")
# 「IntersectionObserver」が1つでも出れば通る、では弱い。2026-12-16 の
# わざと壊す試験で、入口の判定を 1文字変えても素通りした（別の行の同じ語を
# 拾っていた）。見張りを作る・見張らせる・無いときの逃げ道の3つを見る。
if _ns("!('IntersectionObserver' in window)") not in _ns(_h20):
    bad.append("IntersectionObserver が無い環境の逃げ道が無い")
if _ns("new IntersectionObserver(") not in _ns(_h20):
    bad.append("見張りを作っていない")
if _ns("io.observe(") not in _ns(_h20):
    bad.append("レールを見張らせていない")
if "rootMargin" not in _h20:
    bad.append("先回りの余白（rootMargin）が無い")
if bad:
    ng("ホームの作り方: %s" % "・".join(bad))
else:
    ok("ホームのレールは本数を抑え、近づいてから中身を作る")

# ── 20-8 ブランドの行き先は綴りを推測しない ───────────────────────
# ブランドページの slug は build_static.py の slugify()（Python の \w は
# unicode なので aimé-leon-dore のように非 ASCII が残る）。同じものを
# ブラウザ側で組むと JS の \w が ASCII だけなので綴りを外して 404 になる。
# 確実に在る /catalog?brand= へ送る。
bad = []
if "'/catalog?brand=' + encodeURIComponent" not in _h20:
    bad.append("/catalog?brand= へ送っていない")
if "/brand/" in _h20:
    bad.append("ブランドページの slug をブラウザ側で組んでいる")
if bad:
    ng("ブランドの札の行き先: %s" % "・".join(bad))
else:
    ok("ブランドの札は /catalog?brand= へ送る（slug を推測しない）")

# ── 20-9 札の3行目はブランド（セラー名ではない） ──────────────────
# uufinds はここにセラー名を出す。PANDORA は 2026-12-15 に
# 「godmall や huskyreps は買い手に意味を持たない」として絞り込みから
# 畳んだばかりで、全部の札に出すのは前日の判断と逆になる。
if "p.brand || CJ[p.type]" not in _h20:
    ng("札の3行目がブランドでない（12-15 にセラー名を畳んだ判断と食い違う）")
elif "p.seller" in _h20:
    ng("札にセラー名を出している（12-15 に畳んだばかり）")
else:
    ok("札の3行目はブランド（セラー名は出さない）")

print("\n[21] 2026-12-16 トップの無限スクロールに上限を入れた")

# トップは 48件ずつ際限なく継ぎ足していた。品質優先の 17,759件まで続くので、
# その下にある「注目商品」とフッターへは普通のスクロールではたどり着けなかった
# （実測: 1回の継ぎ足しでページが 5,510px → 9,058px）。
# /catalog は全件を見る場所なので上限を置かない。ここで見るのは
# 「上限がトップだけに掛かっていること」と「終わりの札がスマホに漏れないこと」。
_c21 = read("catalog-ui.js")
_i21 = read("index.html")
_k21 = read("catalog.html")

# ── 21-1 上限はトップだけ・PAGE_SIZE の倍数 ──────────────────────
# 半端な数にすると最後の継ぎ足しが行き過ぎる（48件単位でしか継ぎ足さない）。
_m21 = re.search(r"window\.SCROLL_LIMIT\s*=\s*(\d+)", _i21)
_p21 = re.search(r"const PAGE_SIZE\s*=\s*(\d+)", _c21)
if not _m21:
    ng("index.html が window.SCROLL_LIMIT を置いていない（上限が消えた）")
elif "window.SCROLL_LIMIT" in _k21:
    ng("catalog.html にも上限がある（全件を見る場所なので置かない）")
elif not _p21:
    ng("catalog-ui.js の PAGE_SIZE が読めない")
elif int(_m21.group(1)) % int(_p21.group(1)):
    ng("上限 %s が PAGE_SIZE %s の倍数でない（最後の継ぎ足しで行き過ぎる）"
       % (_m21.group(1), _p21.group(1)))
else:
    ok("無限スクロールの上限はトップだけ（%s 件 = PAGE_SIZE の %d 回ぶん）"
       % (_m21.group(1), int(_m21.group(1)) // int(_p21.group(1))))

# ── 21-2 共有側が上限を見ている ──────────────────────────────────
# 置いただけで見ていなければ、画面は今までどおり際限なく伸びる。
# **注の中を数えないこと。** 最初この検査は _c21 をそのまま見ていて、
# 本体から window.SCROLL_LIMIT を外しても、上の説明の注に同じ字が
# 残っているせいで通ってしまった（2026-12-16、わざと壊して気付いた）。
_code21 = re.sub(r"/\*[\s\S]*?\*/", "", _c21)
_code21 = re.sub(r"(?m)^\s*//.*$", "", _code21)
if "window.SCROLL_LIMIT" not in _code21 or "scrollEndBlock(" not in _code21:
    ng("catalog-ui.js が上限を見ていない（置いても効かない）")
else:
    ok("catalog-ui.js の syncLoadMoreBtn が上限と scrollEndBlock を見る")

# ── 21-3 終わりの札の id は load-more-wrap のまま ─────────────────
# index.html のスマホのメディアクエリが #grid と一緒にこの id を畳んでいる。
# 別の id にすると、一覧を出さないスマホのホーム（レールと注目商品）の
# 真ん中に「全カタログを見る」が1枚だけ出る。
if "end.id='load-more-wrap'" not in _c21:
    ng("終わりの札の id が load-more-wrap でない（スマホのホームの途中に出る）")
elif "#load-more-wrap{display:none}" not in _i21:
    ng("index.html のスマホで #load-more-wrap を畳んでいない")
else:
    ok("終わりの札は id を load-more-wrap のまま（スマホでは #grid と一緒に畳む）")

# ── 21-4 引き継ぐ絞り込みは1つだけ ───────────────────────────────
# catalog.html の init が見るのは ?new= / ?brand= / ?cat= の else-if で、
# どれか1つしか効かない。2つ並べると「引き継いだ風」で効かないものが出る。
if "function catalogHref(" not in _i21:
    ng("catalogHref() が無い（絞り込みを捨てて素の /catalog へ送っている）")
elif re.search(r"'/catalog\?(?:cat|brand)=[^']*&", _i21):
    ng("catalogHref() がクエリを2つ並べている（/catalog は1つしか見ない）")
else:
    ok("全カタログへの行き先は絞り込みを1つだけ引き継ぐ")


print("\n[22] 2026-12-17 sitemap の lastmod は「本当に変わった日」")
# それまで build_sitemap は全商品の lastmod に**ビルドした日**を入れていた。
# 商品が1件も変わっていなくても、日付をまたいで1回ビルドすれば 19,217行が
# 全部書き換わる。生成物をコミットしている構成なので差分が毎回履歴に積まれ
# （.git は既に2GB）、検索エンジンにも「全商品が今日更新された」と毎日伝わる。
# いまは data/page-hashes.json に前回の指紋を持ち、変わったページだけ今日にする。
_bs22 = read("build_static.py")
# 自分で書いたコメントに同じ字が並んでいると、本体から消えても通ってしまう。
# 項目21-2 で実際にやらかしたので、先に docstring とコメントを落とす。
_code22 = re.sub(r'"""[\s\S]*?"""', "", _bs22)
_code22 = re.sub(r"(?m)^\s*#.*$", "", _code22)

bad = []
if re.search(r"/products/\{aid\}</loc><lastmod>\{today\}", _code22):
    bad.append("商品の lastmod にビルドした日をそのまま入れている")
# 定義があるだけでは意味が無い。**呼んでいる場所**を数える。
# （def page_changed( は数えない。呼び出しが 0 なら誰も比べていない）
if len(re.findall(r"(?<!def )page_changed\(", _code22)) < 1 \
        or "_HASH_BEFORE" not in _code22:
    bad.append("build_sitemap が前回の指紋と比べていない"
               "（page_changed() を呼んでいない / _HASH_BEFORE が無い）")
if not re.search(r"prev\s*=\s*dict\(re\.findall", _code22):
    bad.append("前回の sitemap.xml から lastmod を引き継いでいない")
if not re.search(r"(?m)^\s+save_page_hashes\(\)", _code22):
    bad.append("main が save_page_hashes() を呼んでいない"
               "（指紋が残らず、毎回すべて今日になる）")
if bad:
    for b in bad:
        ng("sitemap の lastmod: %s" % b)
else:
    ok("lastmod は変わったページだけ今日にして、残りは前回を引き継ぐ")

# **ページは毎回書く。** 「中身が同じなら書かない」にすると速くはなるが、
# 手で直したページがビルドで元に戻らなくなる。生成物を手で直したら次の
# ビルドで消える、という前提（CLAUDE.md）が崩れる。
_wh = re.search(r"(?s)\ndef write_html\(path, html\):.*?\n(?=\n\S|\ndef )", _bs22)
if not _wh:
    ng("write_html が見つからない")
# **字下げ4つ ＝ 関数の直下**であること。if の中に入れて「同じなら書かない」に
# すると 8 つになるので、ここで落ちる。速くはなるが、手で直したページが
# ビルドで元に戻らなくなる（CLAUDE.md の前提が崩れる）。
elif not re.search(r"(?m)^    Path\(path\)\.write_text\(out,", _wh.group(0)):
    ng("write_html が無条件に書いていない"
       "（手で直したページがビルドで戻らなくなる）")
else:
    ok("write_html はページを毎回書く（手で直した分は次のビルドで戻る）")

_ph = os.path.join(ROOT, "data", "page-hashes.json")
_files22 = {os.path.basename(f)[:-5]
            for f in glob.glob(os.path.join(ROOT, "products", "*.html"))}
if not os.path.exists(_ph):
    ng("data/page-hashes.json が無い（python build_static.py を回す）")
else:
    try:
        _hashes = _json.loads(read(os.path.join("data", "page-hashes.json")))
    except Exception as e:
        _hashes = None
        ng("data/page-hashes.json が壊れている: %s" % e)
    if _hashes is not None:
        _miss = [a for a in _files22 if "products/%s.html" % a not in _hashes]
        if _miss:
            ng("指紋に載っていない商品ページ %d 件（例 %s）" % (len(_miss), _miss[0]))
        else:
            ok("data/page-hashes.json が商品ページ %d 枚を網羅している" % len(_files22))

        # 指紋が古いままだと lastmod が動かなくなる。無作為に抜き取って照合する。
        import hashlib as _hl
        random.seed(22)
        _smp22 = random.sample(sorted(_files22), min(50, len(_files22)))
        _stale = []
        for a in _smp22:
            # **read() で開くこと。** ファイルは CRLF で書かれているが、
            # build_static は改行 \n の文字列を md5 にかけている。
            # newline="" で開くと \r が混ざって 50件とも食い違う。
            b = read(os.path.join("products", "%s.html" % a))
            if _hl.md5(b.encode("utf-8")).hexdigest()[:12] != _hashes.get("products/%s.html" % a):
                _stale.append(a)
        if _stale:
            ng("指紋が中身と合っていない %d/%d 件（例 %s）。"
               "python build_static.py を回す" % (len(_stale), len(_smp22), _stale[0]))
        else:
            ok("抜き取った %d 枚の指紋が中身と一致" % len(_smp22))

_sm = os.path.join(ROOT, "sitemap.xml")
if not os.path.exists(_sm):
    ng("sitemap.xml が無い")
else:
    _smt = read("sitemap.xml")
    _prod = re.findall(r"<loc>[^<]*/products/([^<]+)</loc>(<lastmod>[^<]*</lastmod>)?", _smt)
    _nolm = [a for a, lm in _prod if not lm]
    if _nolm:
        ng("sitemap: lastmod が無い商品URL %d 件（例 %s）" % (len(_nolm), _nolm[0]))
    else:
        ok("sitemap の商品URL %d 件すべてに lastmod がある" % len(_prod))

    import time as _t22
    _today22 = _t22.strftime("%Y-%m-%d")
    _days = sorted({re.sub(r"</?lastmod>", "", lm) for a, lm in _prod if lm})
    _future = [d for d in _days if d > _today22]
    if _future:
        ng("sitemap: 未来の lastmod がある（%s）" % "・".join(_future[:3]))
    else:
        ok("sitemap の lastmod に未来の日付が無い（%d 種類）" % len(_days))

    _locs = {a for a, lm in _prod}
    if _files22 != _locs:
        ng("sitemap と products/ が食い違う（sitemapのみ %d 件・ファイルのみ %d 件）"
           % (len(_locs - _files22), len(_files22 - _locs)))
    else:
        ok("sitemap の商品URL %d 件が products/ のページと一致" % len(_locs))



print("\n[23] 2026-12-17 セラー別のセクション（uufinds の /vdSettlement に当たるもの）")
# uufinds は1セクションに「セラー名 / Item 件数 / QC 枚数 / FOLLOW /
# BROWSE SHOP / 商品5枚」を出している。こちらが**埋められないのは3つ**:
#   QC 枚数 … qc_photos は seller=="uufinds" の 2,020件にしか無い。
#             yupoo の36業者は1件も持たないので、出せば全部 0 になる
#   FOLLOW  … 静的サイトなのでアカウントも状態も無い
#   販売数  … 持っていない
# 代わりに products.json から算出した肩書き（何屋か・中央値・ブランド数）を出す。
# **手書きの表にしないこと。** 36業者ぶん手で書くと商品が増えたとき黙って古くなる。
_bs23   = read("build_static.py")
_code23 = re.sub(r'"""[\s\S]*?"""', "", _bs23)
_code23 = re.sub(r"(?m)^\s*#.*$", "", _code23)   # 自分のコメントで通らないように
_cat23  = read("catalog.html")
# **コメントを落としてから見る。** この節の説明コメント自体に
# params.get('seller') の字が入っていて、本体を消しても通った。
_cat23c = re.sub(r"/\*[\s\S]*?\*/", "", _cat23)

# 生きているセラー（build_static.py と同じ除外をかける）
_sell23 = sorted({p["seller"] for p in _items
                  if p.get("seller") and p["seller"] != "uufinds" and not _dead(p)})

def _slug23(s):
    s = re.sub(r"[^\w\s-]", "", str(s or "")).strip()
    return re.sub(r"[\s_-]+", "-", s).lower() or "unknown"

# (a) 生成する側があること。定義だけでは誰も呼ばない
bad = []
if len(re.findall(r"(?<!def )build_seller_pages\(", _code23)) < 1:
    bad.append("main が build_seller_pages() を呼んでいない")
if not re.search(r"def seller_profile\s*\(", _code23):
    bad.append("seller_profile() が無い（肩書きを算出する所）")
# ファイル全体で探すと sitemap 側の同じ字を拾って通ってしまう。
# **一覧を作っている関数の中だけ**を見る。
_m23  = re.search(r"def build_seller_pages\([\s\S]*?\n(?=\S)", _code23)
_fn23 = _m23.group(0) if _m23 else ""
if not re.search(r'!=\s*["\']uufinds["\']', _fn23):
    bad.append("build_seller_pages が uufinds をセラー一覧から外していない"
               "（uufinds は業者の屋号ではなく、後から合流した 2,020件の出どころ）")
if bad:
    for b in bad:
        ng("セラーページ: %s" % b)
else:
    ok("セラーページを生成する側がある（uufinds は屋号ではないので外す）")

# (b) 肩書きは算出。屋号を build_static.py に並べたら負け
_hard = [s for s in _sell23 if ('"%s"' % s) in _code23 or ("'%s'" % s) in _code23]
if _hard:
    ng("セラーの屋号が build_static.py に直接書いてある（手書きの表は商品が"
       "増えると黙って古くなる。products.json から算出すること）: %s"
       % "、".join(_hard[:5]))
else:
    ok("セラーの肩書きは products.json から算出している（手書きの表が無い）")

# (c) ?seller= を catalog.html が読むこと。
#     2026-12-17 まで**読んでいなかった**。6ファイルのコメントは「動く」と
#     書いてあったが params.get('seller') がどこにも無く、/catalog?seller=godmall は
#     17,759件のまま出ていた。セラーページの「すべて見る」がここへ来る。
bad = []
if not re.search(r"params\.get\(['\"]seller['\"]\)", _cat23c):
    bad.append("catalog.html が params.get('seller') を読んでいない")
if not re.search(r"selSellers\.add\(sellerParam\)", _cat23c):
    bad.append("読んだ ?seller= を selSellers に入れていない")
if bad:
    for b in bad:
        ng("?seller=: %s（セラーページの『すべて見る』が全件になる）" % b)
else:
    ok("catalog.html が ?seller= を読んで絞り込みに入れている")

# (d) 出来上がりを数える。一覧は業者ぶんのセクションを持つこと
if not os.path.exists("seller/index.html"):
    ng("seller/index.html が無い（ビルドしていない）")
else:
    _sidx = read("seller/index.html")
    _nsec = _sidx.count('class="seller-sec"')
    if _nsec != len(_sell23):
        ng("セラー一覧のセクションが %d 本。生きている業者は %d 社"
           % (_nsec, len(_sell23)))
    else:
        ok("セラー一覧に %d 社ぶんのセクションがある" % _nsec)

    # (e) QC 枚数を出していないこと。出せば36業者すべて 0 になる
    _metas = re.findall(r'class="seller-meta">([^<]*)<', _sidx)
    _qc = [m for m in _metas if "QC" in m]
    if _qc:
        ng("セクションの見出しに QC 枚数を出している。yupoo の %d 社は"
           "qc_photos を1件も持たないので全部 0 になる: %s" % (len(_sell23), _qc[0]))
    else:
        ok("セクションの見出しに QC 枚数を出していない（全業者 0 になるため）")

    # (f) 中身が空のセクションが無いこと
    _empty = _sidx.count('<div class="grid"></div>')
    if _empty:
        ng("商品が1枚も入っていないセクションが %d 本ある" % _empty)
    else:
        ok("どのセクションにも商品が入っている")

# (g) スマホで3枚目以降を畳むこと。畳まないと 36社 x 3行 の帯になる
if "nth-child(n+3)" not in _bs23:
    ng("スマホでセクションの3枚目以降を畳んでいない"
       "（.grid は2列なので 5枚 = 3行。36社ぶんで画面が帯だらけになる）")
else:
    ok("スマホはセクションを1行に畳む（3枚目以降を出さない）")

# (h) 業者ごとのページが実在し、「すべて見る」が ?seller= へ行くこと
_miss = [s for s in _sell23 if not os.path.exists("seller/%s/index.html" % _slug23(s))]
if _miss:
    ng("セラーページが無い業者が %d 社: %s" % (len(_miss), "、".join(_miss[:5])))
else:
    ok("%d 社すべてにページがある（/seller/<slug>/）" % len(_sell23))
    _one = read("seller/%s/index.html" % _slug23(_sell23[0]))
    if "/catalog?seller=" not in _one:
        ng("セラーページの「すべて見る」が /catalog?seller= へ行っていない")
    else:
        ok("セラーページから /catalog?seller= へ送っている")

# (i) sitemap に載せること（載せないと検索から入れない）
_sm23 = read("sitemap.xml")
_nsm = len(re.findall(r"<loc>[^<]*/seller/[^<]+/</loc>", _sm23))
if "/seller/</loc>" not in _sm23 or _nsm != len(_sell23):
    ng("sitemap のセラーURLが %d 件（一覧の有無: %s）。業者は %d 社"
       % (_nsm, "有" if "/seller/</loc>" in _sm23 else "無", len(_sell23)))
else:
    ok("sitemap に一覧 1 件と業者 %d 件が載っている" % _nsm)


print("\n[24] 2026-12-19 性別の絞り込みバー（押すと0枚になるボタンを出さない）")
# 2026-12-19 まで、バーを出すかどうかを
#     has_gender = any(p.get("gender") for p in items)
# で決めていた。items はそのブランド/カテゴリの**全商品**（Dior なら
# 1,833件）なのに、ページに並ぶのは pick_featured(items, 24) の24枚だけ。
# pick_featured は gender を見ない（gender で並べると uufinds の商品が1枚も
# 出なくなるので**わざと**見ない）ので、24枚にその性別が1枚も無いことが
# ふつうに起きる。
#
# 実測: バーを出していた 72ページのうち **69ページ**に、押すと0枚になる
# ボタンがあった。10ページは3つとも0枚で、バーが飾りだった。Dior は
# ♀WOMEN を押すと商品が全部消えた（利用者の報告「絞り込みができなくなる」）。
#
# ここが見るのは**出来上がった HTML そのもの**。ボタンに書いてある件数と、
# そのページに本当にある data-gender の枚数を突き合わせる。
_bs24 = read("build_static.py")
_code24 = re.sub(r'"""[\s\S]*?"""', "", _bs24)
_code24 = re.sub(r"(?m)^\s*#.*$", "", _code24)

# (a) 生成する側がある。手で直しても次のビルドで消える
_a24 = []
if not re.search(r"def gender_bar_html\s*\(", _code24):
    _a24.append("gender_bar_html() が無い")
if "has_gender" in _code24:
    _a24.append("has_gender が残っている（全商品で判定すると 69ページが壊れる）")
if len(re.findall(r"gender_bar\s*=\s*gender_bar_html\(featured\)", _code24)) != 2:
    _a24.append("gender_bar = gender_bar_html(featured) が2箇所（カテゴリ・ブランド）無い")
if _a24:
    ng("build_static.py: " + " / ".join(_a24))
else:
    ok("バーは featured（ページに並ぶカード）から組んでいる")

# (b) JS の UNISEX は無印も拾う。Python 側の数え方と揃っていること。
#     片方だけ直すと、ボタンの件数だけが合わなくなる。
# 2026-12-19（4回目）、カテゴリのバーを足したときに JS を書き直した。
# 判定は裏返して**肯定形**になっている（隠す条件ではなく、残す条件）。
_js24 = re.search(r"GENDER_FILTER_JS\s*=\s*\"\"\"([\s\S]*?)\"\"\"", _bs24)
_fn24 = re.search(r"def gender_bar_html[\s\S]*?\n(?=\S)", _bs24)
_jsu = bool(_js24) and "return (cg === '' || cg === 'UNISEX');" in _js24.group(1)
_pyu = bool(_fn24) and 'g in ("", "UNISEX")' in _fn24.group(0)
if _jsu and _pyu:
    ok("UNISEX の数え方が JS と Python で揃っている（無印を含む）")
else:
    ng("UNISEX の扱いがずれている（JS: %s / Python: %s）" % (_jsu, _pyu))

# ── 出来上がったページを全部見る ──
_JS_MARK24 = "var gb = [].slice.call(document.querySelectorAll('.gf-btn'));"
_pages24 = []
for _kind24 in ("brand", "category"):
    _root24 = os.path.join(ROOT, _kind24)
    if not os.path.isdir(_root24):
        continue
    for _name24 in sorted(os.listdir(_root24)):
        _f24 = os.path.join(_root24, _name24, "index.html")
        if not os.path.isfile(_f24):
            continue
        _h24 = read(_f24)
        _cards24 = re.findall(r'<div class="card"([^>]*)>', _h24)
        _g24 = []
        for _c24 in _cards24:
            _m24 = re.search(r'data-gender="([^"]*)"', _c24)
            _g24.append(_m24.group(1) if _m24 else "")
        _have24 = {
            "all":    len(_g24),
            "WOMEN":  sum(1 for g in _g24 if g == "WOMEN"),
            "MEN":    sum(1 for g in _g24 if g == "MEN"),
            "UNISEX": sum(1 for g in _g24 if g in ("", "UNISEX")),
        }
        # data-label が後ろに付いた（2026-12-19 4回目）。属性を固定で読まない
        _btn24 = re.findall(
            r'<button class="gf-btn[^"]*" data-g="([^"]+)"[^>]*>([^<]*)</button>', _h24)
        _pages24.append(("%s/%s" % (_kind24, _name24), _btn24, _have24,
                         _JS_MARK24 in _h24, 'class="gender-bar"' in _h24,
                         'class="catf-bar"' in _h24))

# (c) 押すと0枚になるボタンが1つも無いこと
_dead24 = ["%s の %s" % (nm, g)
           for nm, btns, have, _js, _bar, _cbar in _pages24
           for g, _lab in btns if have.get(g, 0) == 0]
if _dead24:
    ng("押すと0枚になるボタンが %d 個（例: %s）"
       % (len(_dead24), "、".join(_dead24[:4])))
else:
    ok("押すと0枚になるボタンが無い（%d ページを見た）" % len(_pages24))

# (d) ボタンに書いてある件数が、そのページの実数と合っていること
_wrong24 = []
for nm, btns, have, _js, _bar, _cbar in _pages24:
    for g, lab in btns:
        _n24 = re.search(r"(\d+)\s*$", lab)
        if not _n24:
            _wrong24.append("%s の %s に件数が無い" % (nm, g))
        elif int(_n24.group(1)) != have.get(g, 0):
            _wrong24.append("%s の %s は %s と書いて %d 枚"
                            % (nm, g, _n24.group(1), have.get(g, 0)))
if _wrong24:
    ng("件数の表記が実際と違うボタン %d 個（例: %s）"
       % (len(_wrong24), "、".join(_wrong24[:3])))
else:
    ok("ボタンの件数がそのページの実数と合っている")

# (e) バーを出しているページだけに絞り込み JS があること。
#     バーが無いのに JS だけ残るのは、片方だけ直した印。
#     2026-12-19（4回目）からカテゴリのバー（.catf-bar）も同じ JS を使うので、
#     **どちらか1本でも出ていれば JS が要る**。性別だけで数えると、
#     カテゴリのバーしか無いブランドページ 70枚が誤って落ちる。
_mis24 = ["%s（性別:%s カテゴリ:%s JS:%s）" % (nm, bar, cbar, js)
          for nm, _b, _h, js, bar, cbar in _pages24 if (bar or cbar) != bool(js)]
if _mis24:
    ng("バーと JS が揃っていないページ %d 枚（例: %s）"
       % (len(_mis24), "、".join(_mis24[:3])))
else:
    ok("バーがあるページにだけ絞り込み JS がある（%d 枚）"
       % sum(1 for _n, _b, _h, _j, bar, cbar in _pages24 if (bar or cbar)))

# (f) ALL 以外が1つしか無いバーを出さないこと。
#     ALL と同じものしか出ないボタンは、絞り込みではない。
_thin24 = [nm for nm, btns, _h, _j, bar, _cbar in _pages24
           if bar and len([g for g, _l in btns if g != "all"]) < 2]
if _thin24:
    ng("ALL 以外が1つしか無いバーが %d 枚（例: %s）"
       % (len(_thin24), "、".join(_thin24[:3])))
else:
    ok("ALL と同じものしか出ないバーは無い")


print("\n[25] 2026-12-19 ブランド一覧（/brand/。それまで 404 だった）")
# /brand/<slug>/ は116枚あるのに索引が無く、Cloudflare は無いファイルに
# トップページの HTML を 200 で返すので、壊れていることに気づけなかった。
# ブランドページへのリンクは /luxury/ からの27本しか無く、89ブランドは
# どこからも辿れなかった。
_bs25   = read("build_static.py")
_code25 = re.sub(r'"""[\s\S]*?"""', "", _bs25)
_code25 = re.sub(r"(?m)^\s*#.*$", "", _code25)
_bi25   = os.path.join(ROOT, "brand", "index.html")

# (a) 生成する側がある。手で置いても次のビルドで消える
_m25 = re.search(r"def build_brand_pages\([\s\S]*?\n(?=\S)", _code25)
_fn25 = _m25.group(0) if _m25 else ""
if _fn25 and 'write_html(out_dir / "index.html"' in _fn25 and "BRAND_SECTIONS" in _code25:
    ok("ブランド一覧を build_brand_pages() が生成している")
else:
    ng("build_brand_pages() が /brand/index.html を生成していない")

if not os.path.isfile(_bi25):
    ng("/brand/index.html が無い（404 に戻っている）")
    _h25 = ""
else:
    _h25 = read(_bi25)
    ok("/brand/index.html がある")

# ビルドが見るのと同じ集合（Taobao削除済みを除いたもの）で数える
_bc25 = {}
for _p25 in _items:
    if _p25.get("brand") and not _dead(_p25):
        _bc25[_p25["brand"]] = _bc25.get(_p25["brand"], 0) + 1

_az25 = re.findall(r'class="az-item" href="/brand/([^/"]+)/">([^<]*)<span class="az-n">([\d,]+)<', _h25)

# (b) 116ブランドが1つ残らず載っていること
_names25 = set(x[1] for x in _az25)
_want25  = set(_bc25)
if _names25 == _want25:
    ok("一覧に %d ブランドがすべて載っている" % len(_want25))
else:
    ng("一覧のブランドが合わない（足りない: %s / 余分: %s）"
       % (sorted(_want25 - _names25)[:3] or "無", sorted(_names25 - _want25)[:3] or "無"))

# (c) 一覧に書いた点数が、そのブランドの実数と合っていること。
#     一覧に「1,897点」と書いて開いたら違った、を起こさない。
_bad25 = ["%s は %s と書いて %d 点" % (nm, cnt, _bc25.get(nm, 0))
          for _sl, nm, cnt in _az25 if int(cnt.replace(",", "")) != _bc25.get(nm, 0)]
if _bad25:
    ng("一覧の点数が実数と違うブランド %d 件（例: %s）"
       % (len(_bad25), "、".join(_bad25[:3])))
else:
    ok("一覧の点数がブランドの実数と合っている")

# (d) リンク先がすべて実在すること（404 を教えない）
_miss25 = [sl for sl, _n, _c in _az25
           if not os.path.isfile(os.path.join(ROOT, "brand", sl, "index.html"))]
if _miss25:
    ng("一覧からのリンク先が無い %d 件（例: /brand/%s/）" % (len(_miss25), _miss25[0]))
else:
    ok("一覧のリンク先 %d 件がすべて実在する" % len(_az25))

# (e) その文字のブランドが無い頭文字を押せないこと。
#     押しても何も起きない飛び先を出さないのは、性別の絞り込みバーと同じ考え。
_have25 = set()
for _n25 in _bc25:
    _c25 = _n25[0].upper()
    _have25.add(_c25 if (_c25.isascii() and _c25.isalpha()) else "#")
_on25  = set(re.findall(r'<a class="az-btn" href="#az-([^"]+)">', _h25))
_on25  = set(("#" if x == "num" else x) for x in _on25)
_off25 = set(re.findall(r'class="az-btn off"[^>]*>([^<]+)<', _h25))
if _on25 == _have25 and not (_off25 & _have25):
    ok("頭文字はブランドがある %d 文字だけ押せる" % len(_on25))
else:
    ng("頭文字ボタンが実態と合わない（押せる: %s / 実際にある: %s）"
       % ("".join(sorted(_on25)), "".join(sorted(_have25))))

# (f) 飛び先のアンカーがページにあること
_ids25 = set(re.findall(r'class="az-group" id="az-([^"]+)"', _h25))
_tgt25 = set(re.findall(r'<a class="az-btn" href="#az-([^"]+)">', _h25))
if _tgt25 and _tgt25 <= _ids25:
    ok("頭文字の飛び先がすべてページ内にある")
else:
    ng("飛び先の無い頭文字ボタンがある: %s" % sorted(_tgt25 - _ids25)[:5])

# (g) "Other" を目立つ枠に出さないこと。
#     屋号ではなく「どれにも当てはまらなかったもの」の置き場。
#     セラー一覧から "uufinds" を外したのと同じ理由。ページはあるので一覧には出す。
_sec25 = re.findall(r'class="brand-name">([^<]+)<', _h25)
if "Other" in _sec25:
    ng('"Other" をカード付きの枠に出している（屋号ではない）')
elif "Other" not in _names25:
    ng('"Other" が下の一覧からも消えている（ページはあるので載せる）')
else:
    ok('"Other" は目立つ枠に出さず、一覧には載っている')

# (h) sitemap に /brand/ があること（無いと検索から入れない）
if "/brand/</loc>" in read("sitemap.xml"):
    ok("sitemap に /brand/ が載っている")
else:
    ng("sitemap に /brand/ が無い")

# (i) 一覧の CSS を写し取っていないこと。
#     /seller/ と /brand/ は同じ形のページ。片方だけ直すと黙ってずれる。
_src25   = re.sub(r"(?m)^\s*#.*$", "", _bs25)   # 行コメントだけ落とす
_ncall25 = len(re.findall(r'_section_css\(\s*"(?:seller|brand)"\s*\)', _src25))
_ndef25  = len(re.findall(r"def _section_css\s*\(", _src25))
_copy25  = len(re.findall(r"\.(?:seller|brand)-head\{display:flex", _bs25))
if _ndef25 == 1 and _ncall25 == 2 and _copy25 == 0:
    ok("一覧のセクション CSS は1箇所から seller/brand 両方に使っている")
else:
    ng("セクション CSS が共有されていない（def %d / 呼び出し %d / 生の写し %d）"
       % (_ndef25, _ncall25, _copy25))


print("\n[26] 2026-12-19 本番の HTML ページが自分の中身を返しているか")
# ───────────────────────────────────────────────
# Cloudflare Pages は無いパスに 404 ではなく **200 とトップページの HTML** を
# 返す。項目17 はこの罠を JS と画像について見張っているが、**HTML ページは
# 1枚も見ていなかった。** /brand/ はそのせいで、いつから無かったのかも
# 分からないまま残っていた（2026-12-19 に作った。それまでブランドページへの
# リンクは /luxury/ からの27本だけで、89ブランドはどこからも辿れなかった）。
# 開くと「それらしい画面」が 200 で返るので、目で見ても気づけない。
#
# 見るページは直書きしない。手書きページの内部リンクと sitemap から引くので、
# 入口を足せば勝手に増える。商品ページのように数が多い族は1枚だけ見る
# （族が丸ごと上がり損ねたときに気づくのが目的で、全数を見るのは --live の
#  往復 19,388回になって現実的でないため）。


def _page_file(path):
    """URL のパスから、配信されるローカルのファイルを出す。
    Pages の決まりと同じ: /x/ は x/index.html、/x は x.html があればそれ。"""
    p = path.strip("/")
    if not p:
        return "index.html"
    if path.endswith("/"):
        return p + "/index.html"
    if os.path.exists(p + ".html"):
        return p + ".html"
    return p + "/index.html"


_hand26 = [f for f in ("index.html", "catalog.html", "search.html",
                       "tools.html", "converter.html") if os.path.exists(f)]
_cand26 = set()
for _f26 in _hand26:
    _cand26.update(re.findall(r'href="(/[^"#?]*)"', read(_f26)))
if os.path.exists("sitemap.xml"):
    _cand26.update(re.findall(r"<loc>[^<]*?//[^/]+(/[^<]*)</loc>",
                              read("sitemap.xml")))

_top26, _fam26 = set(), {}
for _u26 in sorted(_cand26):
    _seg26 = [s for s in _u26.split("/") if s]
    if len(_seg26) <= 1:
        _top26.add(_u26)
    else:
        _fam26.setdefault(_seg26[0], _u26)      # 族ごとに1枚
PAGES26 = sorted(_top26 | set(_fam26.values()))

# (a) 行き先がローカルに実在するか。push 前でも見る。
#     /brand/ が 404 だったのは、つまるところこれが無かったから。
#     リンクを足したのにページを作っていない・ページを消したのにリンクが
#     残っている、のどちらも here で落ちる。
_gone26 = [(u, _page_file(u)) for u in PAGES26 if not os.path.exists(_page_file(u))]
if _gone26:
    ng("リンクや sitemap の行き先が無い: %s。Pages は 404 ではなく 200 と"
       "トップの HTML を返すので、開いても気づけない"
       % "・".join("%s→%s" % (u, f) for u, f in _gone26))
else:
    ok("入口 %d 枚の行き先がすべて実在する（%s）"
       % (len(PAGES26), "・".join(PAGES26)))

# (b) 族ごとの1枚が、ちゃんとその族のものか。
#     族の取り方を間違えると (a) も (c) も素通りするので、ここで見ておく。
_want_fam26 = {"products", "category", "brand", "seller"}
_have_fam26 = set(_fam26)
if _want_fam26 - _have_fam26:
    ng("sitemap から族が引けていない: %s。族ごとの見張りが効いていない"
       % "・".join(sorted(_want_fam26 - _have_fam26)))
else:
    ok("生成ページの族 %d 系統から1枚ずつ見ている（%s）"
       % (len(_have_fam26), "・".join("%s→%s" % (k, _fam26[k])
                                      for k in sorted(_have_fam26))))

# (c) 本番が身代わりではなく自分の中身を返しているか。--live のときだけ。
if not LIVE:
    print("  --   本番の HTML は見ていない（見るには --live）")
else:
    import time
    import urllib.request

    def _fetch26(path):
        # SITE は末尾に / を持つ。cb= は Pages のキャッシュ外し（項目17 と同じ）
        url = "%s%s?cb=%d" % (SITE, path.lstrip("/"), time.time())
        req = urllib.request.Request(url, headers={
            "User-Agent": "pandora-check/1.0",
            "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()

    try:
        _topbody26 = _fetch26("/")
    except Exception as e:
        _topbody26 = None
        ng("本番のトップが取れない: %s" % e)
    if _topbody26 is not None:
        _bad26, _seen26 = [], 0
        for u in PAGES26:
            f = _page_file(u)
            try:
                body = _fetch26(u)
            except Exception as e:
                _bad26.append("%s が取れない（%s）" % (u, e))
                continue
            # 身代わりはトップの HTML そのもの。バイト列で比べれば
            # ページごとの印をいちいち決めなくても分かる。
            if u not in ("/", "") and body == _topbody26:
                _bad26.append("%s がトップの HTML を返している（Pages の身代わり）" % u)
                continue
            # 中身が「何か」ではなく「そのページ」であること。
            # 比べる相手はコミット済みのバイト列（作業ツリーではない。
            # 項目17 と同じ理由で、答えるのは「push したものが届いたか」）。
            try:
                blob = subprocess.run(
                    ["git", "-c", "safe.directory=*", "show", "HEAD:" + f],
                    capture_output=True, check=True).stdout.decode("utf-8", "replace")
            except Exception:
                blob = read(f)
            m = re.search(r"<title>(.*?)</title>", blob, re.S)
            if m and m.group(1) not in body.decode("utf-8", "replace"):
                _bad26.append("%s の題名が本番と違う（期待 %r）"
                              % (u, m.group(1)[:40]))
                continue
            _seen26 += 1
        if _bad26:
            for b in _bad26:
                ng("本番の " + b)
        else:
            ok("本番の HTML %d 枚が自分の中身を返している（身代わりなし）" % _seen26)


print("\n[27] 2026-12-19 ブランドページのカテゴリの絞り込み（2本を重ねられる）")
# ───────────────────────────────────────────────
# 利用者の報告：「luxuryセクションからブランドを指定すると絞り込みができなくなる」。
# 実測すると、LUXURY に出ている27ブランドのうち **19枚のページに絞り込む部品が
# 1つも無かった**（Dior・Louis Vuitton・Prada など）。カード24枚が並ぶだけ。
#
# 原因はこの日の朝の直しの裏側。性別バーの行き止まりを消すとき、使えるボタンが
# 1つしか残らないバーは出さないことにした。Dior は24枚中23枚が gender 無しなので
# バーごと消える。**消したのは正しいが、代わりを置いていなかった。**
#
# カテゴリなら24枚はたいてい数種類に散るので、こちらが本来の絞り込みになる。
# 性別バーと**同じ規則**で組み、**2本は重ねられる**ようにする。

_bs27 = read("build_static.py")
_code27 = re.sub(r'"""[\s\S]*?"""', "", _bs27)
_code27 = re.sub(r"(?m)^\s*#.*$", "", _code27)
_js27 = re.search(r'GENDER_FILTER_JS\s*=\s*"""([\s\S]*?)"""', _bs27)
_js27 = _js27.group(1) if _js27 else ""

# (a) 生成する側があり、バーを組む規則が1箇所にまとまっていること。
#     性別とカテゴリで写し取ると、片方だけ直して同じはずの2本が黙ってずれる。
_a27 = []
if not re.search(r"def cat_bar_html\s*\(", _code27):
    _a27.append("cat_bar_html() が無い")
if len(re.findall(r"def _facet_bar_html\s*\(", _code27)) != 1:
    _a27.append("_facet_bar_html() が1つではない")
if len(re.findall(r"_facet_bar_html\(", _code27)) != 3:   # 定義1 + 呼び出し2
    _a27.append("_facet_bar_html を性別とカテゴリの両方が使っていない")
# {btn_cls} は ALL のぶんと合わせて _facet_bar_html の中に2回出る。
# 見るのは**関数の外に直書きが無いこと**。class を直に書いたボタンがあれば、
# それは写し取りで、_facet_bar_html を直しても付いてこない。
for _hard27 in ('<button class="gf-btn', '<button class="cf-btn'):
    if _hard27 in _bs27:
        _a27.append("%s… を直書きしている（_facet_bar_html を通していない）" % _hard27)
if _a27:
    ng("build_static.py: " + " / ".join(_a27))
else:
    ok("バーを組む規則は1箇所（性別とカテゴリが同じ _facet_bar_html を通る）")

# (b) 名前がぶつかっていないこと。
#     `.cat-bar` はスマホの貼り付くカテゴリタブで、高さを index.html と
#     突き合わせている（検査項目15）。別物なので `.catf-bar` にしてある。
_h27dior = read("brand/dior/index.html")
if ".catf-bar" not in _bs27:
    ng("カテゴリバーの class が .catf-bar ではない")
elif 'class="catf-bar"' not in _h27dior:
    ng("ブランドページが .catf-bar を使っていない")
elif 'class="cat-bar"' in _h27dior:
    ng("ブランドページに .cat-bar（スマホの貼り付くタブ）が紛れている")
else:
    ok("カテゴリバーの class は .catf-bar（スマホの .cat-bar とぶつけていない）")

# ── 出来上がったページを見る ──
_bp27, _cards_no_cat27 = [], []
_broot27 = os.path.join(ROOT, "brand")
if os.path.isdir(_broot27):
    for _nm27 in sorted(os.listdir(_broot27)):
        _f27 = os.path.join(_broot27, _nm27, "index.html")
        if not os.path.isfile(_f27):
            continue
        _h27 = read(_f27)
        _cards27 = re.findall(r'<div class="card"([^>]*)>', _h27)
        _rows27 = []
        for _c27 in _cards27:
            _mc = re.search(r'data-cat="([^"]*)"', _c27)
            _mg = re.search(r'data-gender="([^"]*)"', _c27)
            _rows27.append((_mc.group(1) if _mc else "",
                            _mg.group(1) if _mg else ""))
        _btn27 = re.findall(
            r'<button class="cf-btn[^"]*" data-c="([^"]+)" data-label="([^"]*)">([^<]*)</button>',
            _h27)
        _bp27.append((_nm27, _rows27, _btn27,
                      'class="catf-bar"' in _h27, 'class="gender-bar"' in _h27))
        if _cards27 and not any(c for c, _g in _rows27):
            _cards_no_cat27.append(_nm27)

# (c) data-cat はブランドページのカードだけに付くこと。
#     既定で付けると商品ページ 19,217枚ぶんが差分になる
#     （12-15 に 95MB → 178MB を出している）。
_leak27 = []
if "def make_card_html(p, link_to_product=True, cat_attr=False):" not in _code27:
    _leak27.append("make_card_html の既定が cat_attr=False ではない")
for _d27, _s27 in (("category", "accessories"), ("seller", None)):
    _dir27 = os.path.join(ROOT, _d27)
    if not os.path.isdir(_dir27):
        continue
    _one27 = _s27 or next((x for x in sorted(os.listdir(_dir27))
                           if os.path.isfile(os.path.join(_dir27, x, "index.html"))), None)
    if _one27:
        if "data-cat=" in read(os.path.join(_dir27, _one27, "index.html")):
            _leak27.append("/%s/%s/ のカードに data-cat が付いている" % (_d27, _one27))
# 商品ページは products/<ID>.html という平たい形。<ID>/index.html ではない。
# ここを間違えると「見たつもりで1枚も見ていない」検査になる（最初そうだった）。
_pdir27 = os.path.join(ROOT, "products")
_p27 = None
if os.path.isdir(_pdir27):
    with os.scandir(_pdir27) as _it27:
        for _e27 in _it27:
            if _e27.is_file() and _e27.name.endswith(".html"):
                _p27 = _e27.path
                break
if not _p27:
    _leak27.append("商品ページが1枚も見つからない（検査が死んでいる）")
elif "data-cat=" in read(_p27):
    _leak27.append("商品ページ %s に data-cat が付いている" % os.path.basename(_p27))
if _leak27:
    ng("data-cat が要らないページにも付いている: " + " / ".join(_leak27))
elif _cards_no_cat27:
    ng("data-cat が付いていないブランドページ %d 枚（例: %s）"
       % (len(_cards_no_cat27), "、".join(_cards_no_cat27[:3])))
else:
    ok("data-cat はブランドページ %d 枚のカードだけに付いている" % len(_bp27))

# (d) 押すと0枚になるボタンが無いこと
_dead27 = ["%s の %s" % (nm, c) for nm, rows, btns, _b, _g in _bp27
           for c, _lab, _txt in btns
           if (len(rows) if c == "all" else sum(1 for rc, _rg in rows if rc == c)) == 0]
if _dead27:
    ng("カテゴリのバーに押すと0枚になるボタンが %d 個（例: %s）"
       % (len(_dead27), "、".join(_dead27[:4])))
else:
    ok("押すと0枚になるボタンが無い（%d ページを見た）" % len(_bp27))

# (e) ボタンの件数と字が、そのページの実数・data-label と合っていること
_wrong27 = []
for nm, rows, btns, _b, _g in _bp27:
    for c, lab, txt in btns:
        want = len(rows) if c == "all" else sum(1 for rc, _rg in rows if rc == c)
        m = re.match(r"^(.*?)\s+(\d+)$", txt)
        if not m:
            _wrong27.append("%s の %s に件数が無い" % (nm, c))
        elif int(m.group(2)) != want:
            _wrong27.append("%s の %s は %s と書いて %d 枚" % (nm, c, m.group(2), want))
        elif m.group(1) != lab:
            _wrong27.append("%s の %s は data-label が %r で字が %r"
                            % (nm, c, lab, m.group(1)))
if _wrong27:
    ng("カテゴリのボタンの件数・字が合わない %d 件（例: %s）"
       % (len(_wrong27), "、".join(_wrong27[:3])))
else:
    ok("カテゴリのボタンの件数と字が実数・data-label と合っている")

# (f) ALL 以外が1つしか無いバーを出さないこと
_thin27 = [nm for nm, _r, btns, bar, _g in _bp27
           if bar and len([c for c, _l, _t in btns if c != "all"]) < 2]
if _thin27:
    ng("ALL と同じものしか出ないカテゴリバー %d 枚（例: %s）"
       % (len(_thin27), "、".join(_thin27[:3])))
else:
    ok("ALL と同じものしか出ないカテゴリバーは無い（出ているのは %d 枚）"
       % sum(1 for _n, _r, _b, bar, _g in _bp27 if bar))

# (g) LUXURY の27ブランドに、絞り込みが1本も無いページを残さないこと。
#     残ってよいのは「カテゴリも性別も1種類しか無い」ページだけ
#     （そこにバーを出しても ALL と同じボタンが1つ出るだけになる）。
_lux27 = sorted(set(re.findall(r'href="/brand/([^"/]+)/"', read("luxury/index.html"))))
_by27 = {nm: (rows, cbar, gbar) for nm, rows, _b, cbar, gbar in _bp27}
_bare27 = []
for _s27 in _lux27:
    if _s27 not in _by27:
        _bare27.append("%s のページが無い" % _s27)
        continue
    rows, cbar, gbar = _by27[_s27]
    if cbar or gbar:
        continue
    ckinds = {c for c, _g in rows if c}
    gkinds = {("UNISEX" if g in ("", "UNISEX") else g) for _c, g in rows}
    if len(ckinds) > 1 or len(gkinds) > 1:
        _bare27.append("%s（カテゴリ %d 種・性別 %d 種あるのに絞り込みが無い）"
                       % (_s27, len(ckinds), len(gkinds)))
if _bare27:
    ng("LUXURY から開くと絞り込みができないページ: " + " / ".join(_bare27[:4]))
else:
    _n27 = sum(1 for s in _lux27 if s in _by27 and (_by27[s][1] or _by27[s][2]))
    ok("LUXURY の %d ブランドのうち %d 枚に絞り込みがある（残り %d 枚は1種類しか無い）"
       % (len(_lux27), _n27, len(_lux27) - _n27))

# (h) 2本は重ねられること。**片方がもう片方を消さない**（2026-12-09 の決め事）。
#     隠す class を分けてあるので、構造として消し合いようがない。
_h27c = []
if ".card.g-hidden,.card.c-hidden{display:none}" not in _bs27:
    _h27c.append("CSS が g-hidden と c-hidden の両方を隠していない")
for _need27 in ("card.classList.toggle('g-hidden', !okG(card, sel.g));",
                "card.classList.toggle('c-hidden', !okC(card, sel.c));",
                "sel[key] = this.dataset[key];"):
    if _need27 not in _js27:
        _h27c.append("JS に %s が無い" % _need27)
if len(re.findall(r"sel\s*=\s*\{", _js27)) != 1:
    _h27c.append("JS が途中で sel を作り直している（片方を消している）")
if _h27c:
    ng("2本が重ならない: " + " / ".join(_h27c))
else:
    ok("2本は別の class で隠すので重ねられる（片方が他方を消さない）")

# (h2) hover が .active を追い越さないこと。
#      2026-12-19、Dior で実測して見つけた。押せないボタンを薄くするために
#      `:hover:not(:disabled)` と書いたら、詳細度が (0,3,0) になって
#      `.active` の (0,2,0) を追い越した。**地だけ hover に奪われ、字と枠は
#      .active のまま**残るので、選んだボタンが暗い地に暗い字になって読めない。
#      押したあともマウスは乗ったままなので、必ず起きる。
#      `:not(.active)` を足して、active なボタンには hover を当てない。
_hov27 = re.findall(r"(?m)^\.(?:gf|cf)-btn:hover[^{\n,]*", _bs27)
if not _hov27:
    ng("絞り込みボタンの :hover が見つからない")
elif all(":not(.active)" in h for h in _hov27):
    ok("hover が .active を追い越さない（選んだボタンが読めなくならない）")
else:
    ng("hover に :not(.active) が無い（選んだボタンが暗い地に暗い字になる）: %s"
       % "、".join(h for h in _hov27 if ":not(.active)" not in h))

# (i) 件数を**相手を掛けた残り**から数え直すこと。
#     ♀WOMEN を押したあともカテゴリの数字が24枚ぶんのままだと、
#     「3」と書いてあるボタンを押して0枚になる。朝に消した行き止まりと同じ。
_i27 = []
for _need27 in ("recount(gb, 'g', function(card){ return okC(card, sel.c); });",
                "recount(cb, 'c', function(card){ return okG(card, sel.g); });",
                "b.disabled = (n === 0 && !b.classList.contains('active'));",
                "b.textContent = b.dataset.label + ' ' + n;"):
    if _need27 not in _js27:
        _i27.append(_need27)
if _i27:
    ng("件数を数え直す仕掛けが無い: " + " / ".join(_i27[:2]))
else:
    # 数え直しが本当に要るページがどれだけあるか（検査に歯があることの確認）
    _need_n27 = 0
    for nm, rows, btns, cbar, gbar in _bp27:
        if not (cbar and gbar):
            continue
        cs = {c for c, _g in rows if c}
        gs = {g for _c, g in rows}
        if any(not any(rc == c and rg == g for rc, rg in rows) for c in cs for g in gs):
            _need_n27 += 1
    ok("件数は相手を掛けた残りから数え直す（2本出るページ %d 枚中 %d 枚で必要）"
       % (sum(1 for _n, _r, _b, cb, gb in _bp27 if cb and gb), _need_n27))

# (j) バーが出ているページにだけ JS があること（項目24(e) のカテゴリ側）
_jsmark27 = "var cb = [].slice.call(document.querySelectorAll('.cf-btn'));"
_mis27 = [nm for nm, _r, _b, cbar, gbar in _bp27
          if (cbar or gbar) != (_jsmark27 in read(os.path.join(ROOT, "brand", nm, "index.html")))]
if _mis27:
    ng("バーと JS が揃っていないブランドページ %d 枚（例: %s）"
       % (len(_mis27), "、".join(_mis27[:3])))
else:
    ok("バーがあるブランドページにだけ絞り込み JS がある")


print("\n[28] 2026-12-19 スマホの絞り込みバッジがカテゴリを数えるか")
# ───────────────────────────────────────────────
# スマホでは絞り込みが下から出るシートの中にある。閉じると見えないので、
# 効いている条件の数を下タブバーの丸（#tabbar-fab）のバッジに出している。
#
# 2026-12-15 に syncMobileFilters() が .tabrow（＝カテゴリの chips）ごと
# シートの中へ運ぶようにしたのに、sheetFilterCount() は selCats を
# 数えないままだった。390px で実測すると、カテゴリだけ選んでシートを
# 閉じたとき **19,779件 → 4,983件** に減っているのにバッジが空。
# **なぜ件数が少ないのかが画面のどこにも出ない。**
#
# ここが見るのは「数える側」と「シートへ運ぶ側」が揃っていること。
# chips をシートの外へ戻す日が来たら、数えるのをやめる側も直す。
_cui28 = read("catalog-ui.js")
_cat28 = read("catalog.html")
_fn28 = re.search(r"function sheetFilterCount\(\)\{[\s\S]*?\n\}", _cui28)
_mf28 = re.search(r"function syncMobileFilters\(\)\{[\s\S]*?\n\}", _cui28)

# (a) 数える側
if not _fn28:
    ng("sheetFilterCount() が無い")
elif "selCats" not in _fn28.group(0):
    ng("sheetFilterCount() が selCats を数えていない"
       "（カテゴリだけ選ぶとバッジが空のままになる）")
else:
    ok("sheetFilterCount() がカテゴリ（selCats）を数えている")

# (b) 運ぶ側。chips は .tabrow の中にあり、.tabrow がシートへ入る
_b28 = []
if not re.search(r'<div class="tabrow">\s*\n\s*<div class="chips" id="chips">', _cat28):
    _b28.append("#chips が .tabrow の直下に無い")
if not _mf28:
    _b28.append("syncMobileFilters() が無い")
else:
    # **注を剥がしてから見る。** コメントアウトした行も文字列としては残る。
    # 実際、/* rest.insertBefore(tabrow,at); */ にして壊したとき、
    # 素で探していたこの検査は見つけてしまって落ちなかった（2026-12-19）。
    _mfc28 = re.sub(r"/\*[\s\S]*?\*/", "", _mf28.group(0))
    _mfc28 = re.sub(r"(?m)//.*$", "", _mfc28)
    if "rest.insertBefore(tabrow" not in _mfc28:
        _b28.append("syncMobileFilters() が .tabrow をシートへ運んでいない")
if _b28:
    ng("カテゴリがシートの中に無い: " + " / ".join(_b28)
       + "（なら sheetFilterCount は selCats を数えてはいけない）")
else:
    ok("カテゴリはスマホでシートの中へ運ばれる（閉じると見えない）")

# (c) CSS も揃っていること。外では隠し、開いたシートの中でだけ出す
if ".tabrow{display:none}" in _cat28 and ".bar-rest.open .tabrow{display:flex" in _cat28:
    ok("スマホの CSS も揃っている（外は隠し、開いたシートの中だけ出す）")
else:
    ng("スマホの CSS が揃っていない（.tabrow を隠す／開いたシートで出す）")

# (d) 検索語は数えない。ヘッダーに出たままで、シートを閉じても見えている。
#     数えると「絞り込んでいないのにバッジが出る」ことになる。
_q28 = _cat28.find('id="catalog-search"')
_r28 = _cat28.find('id="bar-rest"')
if _q28 < 0 or _r28 < 0:
    ng("catalog.html に #catalog-search か #bar-rest が無い")
elif _q28 > _r28:
    ng("検索欄がシートの中に入っている（なら sheetFilterCount も数える側へ）")
elif _fn28 and "catalog-search" in _fn28.group(0):
    ng("sheetFilterCount() が検索語を数えている（ヘッダーに出たままなので不要）")
else:
    ok("検索語は数えない（ヘッダーに出たままで、閉じても見えている）")


# 要約は必ず最後に置く。途中に置くと、それより下の検査の NG が
# 報告されないまま sys.exit(1) で打ち切られ、落ちていないときは
# 終了コードも 0 になる。項目16 を追記したとき実際にそうなった。
print("\n" + "=" * 58)
if NG:
    print("★ %d 件が壊れている（OK %d 件）" % (len(NG), OK))
    for x in NG:
        print("   - %s" % x)
    sys.exit(1)
print("すべて通った（%d 件）" % OK)
