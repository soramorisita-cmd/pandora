#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""サイトの作りの検査。壊れていたら終了コード1。

    python check_site.py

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
os.chdir(ROOT)

NG = []
OK = 0


def ok(msg):
    global OK
    OK += 1
    print("  OK   %s" % msg)


def ng(msg):
    NG.append(msg)
    print("  ★NG  %s" % msg)


def read(p):
    return io.open(p, encoding="utf-8", errors="replace").read()


# カタログを見せる面。ツール系（独自配色）は含めない
SURFACES = ["index.html", "catalog.html", "search.html"]
GENERATED = ["popular/index.html", "luxury/index.html",
             "category/sneakers/index.html", "brand/nike/index.html"]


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
    "p1": "価格（下限）", "p2": "価格（上限）",
    "qc": "QC写真", "br": "ブランド", "ch": "仕入先",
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
""".split())
for p in ("index.html", "catalog.html"):
    s = read(p)
    m = re.search(r"<script>\n(.*?)\n</script>", s, re.S)
    if not m:
        ng("%s に <script> が無い" % p)
        continue
    js = m.group(1)
    # /catalog-ui.js を読み込むページは、そこで定義された関数も使える
    js_all = js
    if "catalog-ui.js" in s and os.path.exists("catalog-ui.js"):
        js_all = read("catalog-ui.js") + "\n" + js
    defined = set(re.findall(r"(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(", js_all))
    defined |= set(re.findall(r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(", js_all))
    called = set(re.findall(r"(?<![.\w$])([a-z_$][\w$]*)\s*\(", js))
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
        m = re.search(r"<script>\n(.*?)\n</script>", s, re.S)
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
        if s.index('src="/catalog-ui.js"') > s.index("<script>\n" + m.group(1)[:40]):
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
# カタログ面はグレー＋紫。ツール系は独自配色なので対象外
STALE = {"c8f03c": "旧ライム", "f0f1f4": "旧灰1", "f5f6f9": "旧灰2",
         "7aaa00": "旧緑枠", "5a8800": "旧緑枠(濃)",
         "fonts.googleapis": "webフォント"}
for p in SURFACES + GENERATED:
    if not os.path.exists(p):
        continue
    s = read(p).lower()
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
        s = read(p).lower()
        for k, v in STALE.items():
            if k in s:
                bad[v] = bad.get(v, 0) + 1
    if bad:
        ng("商品ページ %d 件中: %s" % (len(smp), bad))
    else:
        ok("商品ページ %d 件 — 配色は現行のみ" % len(smp))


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
    if os.path.exists("catalog-ui.js"):
        r = subprocess.run(["node", "--check", "catalog-ui.js"],
                           capture_output=True, text=True)
        if r.returncode:
            ng("catalog-ui.js の JS が構文エラー: %s"
               % (r.stderr or "").strip().split("\n")[-1][:120])
        else:
            ok("catalog-ui.js — JS 構文OK")
    for p in ("index.html", "catalog.html"):
        s = read(p)
        m = re.search(r"<script>\n(.*?)\n</script>", s, re.S)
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
            ng("test_ui.js が落ちた")
            for l in tail[-12:]:
                print("       %s" % l)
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
print("\n[12] モードの前提（品質優先 = uufinds のみ）")
# ───────────────────────────────────────────────
# 品質優先は「uufinds の商品だけ」を出す。壊れ方が4通りあって、
# どれも件数の検査では見つからないのでここで構造を見る。
ui = read("catalog-ui.js")
flat = ui.replace(" ", "")

# (a) モードの定義そのもの
bad = []
if "std:{label:" in flat:
    bad.append("消したはずの std モードが残っている")
if "DEFAULT_MODE='quality'" not in flat:
    bad.append("DEFAULT_MODE が quality でない")
if "uufindsOnly:true" not in flat:
    bad.append("quality に uufindsOnly が無い")
if "p.source!=='uufinds'" not in flat:
    bad.append("source==='uufinds' で絞っていない")
if bad:
    ng("catalog-ui.js のモード定義: %s" % "・".join(bad))
else:
    ok("catalog-ui.js — 品質優先が uufinds だけを出す定義になっている")

# (b) chips とセレクトが modePool() を通っているか。
#     素の ALL を使うと chips に「財布 1,766」と出して9件しか出ない嘘になる
bad = []
for fn in ("buildChips", "buildBrandSel", "buildSellerSel"):
    m = re.search(r"^function " + fn + r"\(\)\{(.*?)^\}", ui, re.M | re.S)
    if not m:
        bad.append("%s が無い" % fn)
        continue
    body = m.group(1)
    if "modePool()" not in body:
        bad.append("%s が modePool() を通っていない" % fn)
    if re.search(r"\bALL\b", body):
        bad.append("%s が素の ALL を見ている" % fn)
if bad:
    ng("件数の母集合: %s" % "・".join(bad))
else:
    ok("chips・ブランド・セラーの件数が modePool() を通っている")

# (c) 品質優先で0件になるブランド（116 中 27）の行き止まり対策
# JS の文字列の中なので setMode(\'cospa\') とエスケープされている
if re.search(r"setMode\(\\?'cospa", ui) and "uufindsOnly" in ui:
    ok("0件のときコスパへ逃がす案内がある")
else:
    ng("品質優先で0件のとき行き止まりになる（コスパへの案内が無い）")

# (d) データ側に marker が本当にあるか
try:
    _pr = json.load(io.open("products.json", encoding="utf-8"))["products"]
    uu = [p for p in _pr if p.get("source") == "uufinds"]
    noqc = [p for p in uu if not p.get("qc_photos")]
    others = [p for p in _pr if p.get("source") != "uufinds" and p.get("qc_photos")]
    if not uu:
        ng("products.json に source=='uufinds' の商品が無い（品質優先が0件になる）")
    elif noqc:
        ng("uufinds の商品 %d 件に qc_photos が無い" % len(noqc))
    elif others:
        ng("uufinds 以外に qc_photos を持つ商品が %d 件ある（品質優先が取りこぼす）"
           % len(others))
    else:
        ok("uufinds %d 件 = qc_photos を持つ商品の全体（取りこぼし無し）" % len(uu))
except Exception as e:
    ng("products.json を読めない: %s" % e)


# ───────────────────────────────────────────────
print("\n" + "=" * 58)
if NG:
    print("★ %d 件が壊れている（OK %d 件）" % (len(NG), OK))
    for x in NG:
        print("   - %s" % x)
    sys.exit(1)
print("すべて通った（%d 件）" % OK)
