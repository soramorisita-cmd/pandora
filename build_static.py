# -*- coding: utf-8 -*-
"""
build_static.py — PR1 SSG ビルドスクリプト

生成物:
  products/{album_id}.html     個別商品ページ（全件）
                               ※URLは /products/{album_id}（Pagesが拡張子を除く）
  category/{type}/index.html   カテゴリ別ランディングページ
  brand/{slug}/index.html      ブランド別ランディングページ
  data/cat/{type_slug}.json    カテゴリ別分割JSON（PR10 lazy load用）
  data/cats_meta.json          カテゴリ一覧メタ（件数のみ）
  sitemap.xml                  全URL列挙
  robots.txt                   クローラー指示
  _headers                     Cloudflare Cache-Control
  index.html                   トップ12商品を静的埋め込み済みに更新

使い方:
  python build_static.py
  python build_static.py --domain https://example.com  # 独自ドメイン指定
"""

import json, re, sys, io, os, argparse, time
from pathlib import Path
from urllib.parse import urlparse, parse_qs, quote

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT   = Path(__file__).parent
DOMAIN = "https://pandora-doj.pages.dev"

# ── CSS（全ページ共通） ──────────────────────────────────────────────
SHARED_CSS = """
:root{color-scheme:light;--bg:#f6f6f8;--s1:#ffffff;--s2:#f6f6f8;--s3:#e6e6ec;--border:#e6e6ec;--border2:#d5d5e0;--text:#17171c;--muted:#6e6e7a;--muted2:#4a4a56;--accent:#4f39d9;--accent2:#3f2cb5;--accent-dark:#4f39d9;--accent-soft:#f0eefc;--qc:#4f39d9;--r:14px;--on-accent:#ffffff}
html[data-theme=dark]{color-scheme:dark;--bg:#0f0f13;--s1:#1a1a21;--s2:#15151b;--s3:#23232c;--border:#2a2a34;--border2:#3a3a48;--text:#f2f2f5;--muted:#9b9baa;--muted2:#c9c9d6;--accent:#8b78ff;--accent2:#a493ff;--accent-dark:#8b78ff;--accent-soft:#221d3d;--qc:#8b78ff;--on-accent:#14102e;--gold:#e3c35a;--gold2:#f0cc5a;--gold-bg:rgba(227,195,90,.10);--gold-border:rgba(227,195,90,.3)}
.theme-btn{appearance:none;font:inherit;font-size:14px;line-height:1;cursor:pointer;flex:0 0 auto;padding:6px 11px;border-radius:999px;border:1px solid var(--border);background:var(--s1);color:var(--muted2)}.theme-btn:hover{color:var(--accent);border-color:var(--accent)}.theme-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
*{box-sizing:border-box;margin:0;padding:0}
body{font:15px/1.5 system-ui,-apple-system,'Segoe UI','Hiragino Sans','Noto Sans JP',sans-serif;background:var(--bg);color:var(--text);min-height:100vh}
a{color:inherit;text-decoration:none}
nav{position:sticky;top:0;z-index:200;background:var(--s1);border-bottom:1px solid var(--border);box-shadow:0 1px 8px rgba(0,0,0,.04)}
.nav-inner{max-width:1500px;margin:0 auto;padding:0 14px;height:58px;display:flex;align-items:center;gap:9px;overflow-x:auto;scrollbar-width:none}
.nav-inner::-webkit-scrollbar{display:none}
.nav-logo{font-weight:800;font-size:19px;letter-spacing:.06em;white-space:nowrap;color:var(--text);flex-shrink:0;margin-right:5px}
.nav-logo span{color:var(--accent)}
.nav-link{flex:0 0 auto;font-size:13px;color:var(--muted2);padding:7px 14px;border-radius:999px;border:1px solid var(--border);background:var(--s1);white-space:nowrap;transition:border-color .15s,color .15s}
.nav-link:hover{color:var(--accent);border-color:var(--accent)}
.nav-luxury{color:#8a6a00!important;border-color:rgba(212,175,55,.45)!important}html[data-theme=dark] .nav-luxury{color:var(--gold)!important}
.nav-luxury:hover{color:#6f5500!important;border-color:rgba(212,175,55,.8)!important}
.wrap{max-width:1500px;margin:0 auto;padding:24px 14px 60px}
footer{text-align:center;padding:24px;font-size:12px;color:var(--muted)}
footer a{color:var(--accent)}
@media(max-width:600px){
  .nav-inner{gap:6px;padding:0 12px;height:54px}
  .nav-logo{font-size:17px}
  .nav-link{font-size:12px;padding:6px 11px}
}
"""

NAV_HTML = """\
<nav>
  <div class="nav-inner">
    <a class="nav-logo" href="/">PANDORA<span>REPS</span></a>
    <a class="nav-link" href="/catalog">全商品</a>
    <a class="nav-link" href="/popular/">人気</a>
    <a class="nav-link nav-luxury" href="/luxury/">LUXURY</a>
    <a class="nav-link" href="/search">商品検索</a>
    <a class="nav-link" href="/tools">ツール</a>
    <a class="nav-link" href="https://www.kakobuy.com/?affcode=a235412" target="_blank" rel="noopener">Kakobuy</a>
    <button class="theme-btn" id="theme-btn" type="button" onclick="toggleTheme()" aria-label="配色を切り替える">🌙</button>
  </div>
</nav>"""

FOOTER_HTML = '<footer>PANDORA &nbsp;·&nbsp; <a href="https://www.kakobuy.com/?affcode=a235412" target="_blank" rel="noopener">Kakobuy で購入</a></footer>\n<script src="/click-tracker.js" defer></script>'

CAT_JA = {
    "Other": "その他",
    "SNEAKERS": "スニーカー", "HOODIES": "パーカー", "T-SHIRTS": "Tシャツ",
    "JACKETS": "ジャケット", "JEANS": "ジーンズ", "PANTS": "パンツ",
    "SHORTS": "ショーツ", "SWEATERS": "スウェット", "TOPS": "トップス",
    "SHIRTS": "シャツ", "BAGS": "バッグ", "BELTS": "ベルト", "ACCESSORIES": "アクセサリー",
    "HATS": "ハット", "SOCKS": "ソックス", "OTHER": "その他",
    "WALLETS": "財布", "CARDHOLDERS": "カードホルダー",
    "JEWELRY": "ジュエリー", "SCARVES": "スカーフ", "SUNGLASSES": "サングラス",
    "BLANK": "ブランク",
}

FONTS = ''

# ── ユーティリティ ───────────────────────────────────────────────────
def esc(s):
    return str(s or "").replace("&","&amp;").replace('"',"&quot;").replace("<","&lt;").replace(">","&gt;")

def abs_img(img):
    """相対パス 'images/xxx' を '/images/xxx' に変換する"""
    if img and img != "null" and not img.startswith(("http", "/")):
        return "/" + img
    return img or ""

def slugify(s):
    s = re.sub(r"[^\w\s-]", "", str(s or "")).strip()
    return re.sub(r"[\s_-]+", "-", s).lower() or "unknown"

def album_id_from_yupoo(url):
    m = re.search(r"/albums/(\d+)", str(url or ""))
    return m.group(1) if m else None

def product_uid(p):
    """商品ページ/ルックアップ用の一意キー。yupoo album_id 優先、無ければ pid（非yupoo商品）。"""
    return album_id_from_yupoo(p.get("yupoo","")) or (p.get("pid") or None)

def qc_link(p):
    """QCボタンのURL。yupooがあればyupoo、無ければUUFinds(qc)。どちらも無ければ空。"""
    return (p.get("yupoo") or "").strip() or (p.get("qc") or "").strip()

def clean_title(raw):
    s = str(raw or "").strip()
    # 行頭の価格表記 (+¥165, 209¥ 等) を除去
    s = re.sub(r"^[+\s]*[¥￥]?\s*\d[\d,\.]*\s*[¥￥]?\s*(cny|CNY|rmb|usd|USD|yuan|元)?\s*", "", s)
    s = re.sub(r"^(ON SALE\s*)?[¥￥][\d,.\s]+(cny|CNY|usd|USD)?\s*", "", s, flags=re.IGNORECASE)
    # ブラケット類（【】[]（））をすべて除去
    stripped = re.sub(r"[（【\[][^）\]】]*[）\]】]", "", s)
    # 中国語除去はここでは行わない。題名は clean_titles.py で日本語化済みで、
    # 漢字の並びを消すと「財布」「刺繍」「腕時計」まで一緒に落ちる
    # 残った単独の価格記号・縦棒を整理
    stripped = re.sub(r"[¥￥][\d,]+|[\d,]+[¥￥]", "", stripped)
    stripped = re.sub(r"\s*[｜|]\s*", " ", stripped)
    stripped = re.sub(r"\s{2,}", " ", stripped).strip().strip("-+").strip()
    if len(stripped) > 2:
        return stripped
    # フォールバック: ブラケット内の最後の有用コンテンツを使用
    inner = re.findall(r"[（【\([]([^）\]】\)]+)[）\]】\)]", s)
    for text in reversed(inner):
        t = re.sub(r"^\s*\d+\s*[¥￥yuan元cny]*\s*$", "", text.strip(), flags=re.IGNORECASE).strip()
        t = re.sub(r"^[A-Z\s]{1,5}$", "", t).strip()
        t = re.sub(r"[｜|]", " ", t)
        t = re.sub(r"\s{2,}", " ", t).strip()
        if len(t) > 2:
            return t
    # 最終フォールバック: 原文を返す（上と同じ理由で漢字は消さない）
    fb = re.sub(r"\s{2,}", " ", str(raw)).strip()
    return fb or raw[:50]

def fmt_price(p):
    jpy = p.get("price_jpy")
    if jpy and str(jpy) not in ("None","null",""):
        try:
            return f"¥{int(float(str(jpy))):,}"
        except Exception:
            pass
    cny = p.get("price_cny")
    if cny:
        try:
            return f"¥{int(float(str(cny)) * 23.15):,}"
        except Exception:
            pass
    return ""

def fmt_cny(p):
    cny = p.get("price_cny")
    if cny and str(cny) not in ("None","null",""):
        try:
            n = int(float(str(cny)))
            if n > 0:
                return f"{n}元"
        except Exception:
            pass
    return ""

GENDER_FILTER_CSS = """
.gender-bar{display:flex;gap:8px;margin:14px 0 4px;flex-wrap:wrap}
.gf-btn{font-size:10px;font-weight:800;letter-spacing:1.2px;text-transform:uppercase;
  padding:5px 14px;border-radius:999px;border:1px solid var(--border);
  background:var(--s1);color:var(--muted2);cursor:pointer;transition:.15s}
.gf-btn:hover{background:var(--s2)}
.gf-btn.active{background:var(--accent);color:var(--on-accent);border-color:var(--accent2)}
.card.g-hidden{display:none}
.tag-women{background:rgba(236,72,153,.09);color:#be185d;border-color:rgba(236,72,153,.25)}
.tag-men{background:rgba(59,130,246,.09);color:#1d4ed8;border-color:rgba(59,130,246,.25)}
"""

GENDER_FILTER_JS = """<script>
(function(){
  var btns = document.querySelectorAll('.gf-btn');
  btns.forEach(function(btn){
    btn.addEventListener('click', function(){
      btns.forEach(function(b){b.classList.remove('active')});
      this.classList.add('active');
      var g = this.dataset.g;
      document.querySelectorAll('.card').forEach(function(card){
        var cg = card.dataset.gender || '';
        var hide = false;
        if(g === 'all') hide = false;
        else if(g === 'UNISEX') hide = (cg !== '' && cg !== 'UNISEX');
        else hide = (cg !== g);
        card.classList.toggle('g-hidden', hide);
      });
    });
  });
})();
</script>"""

GENDER_FILTER_HTML = """<div class="gender-bar">
  <button class="gf-btn active" data-g="all">ALL</button>
  <button class="gf-btn" data-g="WOMEN">♀ WOMEN</button>
  <button class="gf-btn" data-g="MEN">♂ MEN</button>
  <button class="gf-btn" data-g="UNISEX">UNISEX</button>
</div>"""

def card_css():
    return GENDER_FILTER_CSS + """
a{color:inherit;text-decoration:none}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(176px,1fr));gap:14px;margin-top:20px}
.card{background:var(--s1);border:1px solid var(--border);border-radius:var(--r);overflow:hidden;display:flex;flex-direction:column;transition:transform .12s,box-shadow .12s}
.card:hover{transform:translateY(-2px);box-shadow:0 6px 20px rgba(0,0,0,.09)}
.card-ph{position:relative;display:block;aspect-ratio:1/1;background:var(--s2);overflow:hidden}
.card-img{width:100%;height:100%;object-fit:cover;display:block}
.card-noimag{width:100%;height:100%;display:flex;align-items:center;justify-content:center;font-size:10px;letter-spacing:1px;color:var(--muted);text-transform:uppercase;font-weight:700}
.brb{position:absolute;left:7px;top:7px;background:var(--accent);color:var(--on-accent);font-size:10px;font-weight:700;padding:3px 7px;border-radius:999px;max-width:88%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chb{position:absolute;right:7px;top:7px;background:rgba(255,255,255,.92);color:#333;font-size:10px;font-weight:600;padding:3px 6px;border-radius:5px;max-width:50%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.qcb{position:absolute;left:7px;bottom:7px;background:rgba(0,0,0,.76);color:#fff;font-size:11px;font-weight:600;padding:3px 7px;border-radius:999px;backdrop-filter:blur(3px)}
.card-body{padding:9px 10px 10px;flex:1;display:flex;flex-direction:column;gap:6px}
.card-title{font-size:12.5px;line-height:1.38;height:3.45em;overflow:hidden;color:var(--text)}
.card-price{font-size:17px;font-weight:800;color:var(--text);letter-spacing:-.01em;display:flex;align-items:baseline;gap:5px}
.card-price-cny{font-size:11px;font-weight:600;color:var(--muted);letter-spacing:0}
.card-weight{font-size:10.5px;color:var(--muted);letter-spacing:0;display:flex;align-items:center;gap:3px;overflow:hidden;white-space:nowrap}
.card-weight svg{opacity:.55;flex:0 0 auto}
.card-actions{display:flex;gap:6px;margin-top:auto}
.btn-buy{flex:1;text-align:center;padding:7px 0;border-radius:8px;font-size:12px;font-weight:700;background:var(--accent);color:var(--on-accent)}
.btn-buy:hover{filter:brightness(1.12)}
.btn-qc{flex:0 0 auto;text-align:center;padding:7px 11px;border-radius:8px;font-size:12px;font-weight:700;background:var(--accent-soft);color:var(--accent)}
.btn-qc:hover{filter:brightness(.95)}
@media(max-width:768px){.grid{grid-template-columns:repeat(2,1fr);gap:10px}.card-title{font-size:12px}.card-price{font-size:15px}}
"""

def make_card_html(p, link_to_product=True):
    title  = clean_title(p.get("title",""))
    price  = fmt_price(p)
    cny    = fmt_cny(p)
    buy    = esc(p.get("kakobuy") or p.get("purchase") or "#")
    qc_url = qc_link(p)
    qc     = esc(qc_url)
    brand  = esc(p.get("brand",""))
    ptype  = esc(p.get("type",""))
    gender = p.get("gender","")
    img    = abs_img(p.get("image",""))
    weight_g  = p.get("weight_g")
    volume_cm = p.get("volume_cm","")
    aid    = product_uid(p)
    prod_url = f"/products/{aid}" if aid and link_to_product else None

    if img and len(img) > 4:
        img_html = f'<img class="card-img" src="{esc(img)}" alt="{esc(title)}" loading="lazy" referrerpolicy="no-referrer">'
    else:
        img_html = '<div class="card-noimag">NO IMAGE</div>'

    # 画像の上にバッジを重ねる（ブランド＝左上/紫、カテゴリ＝右上、QC＝左下）
    badges = ''
    if brand and brand != 'Other':
        badges += f'<div class="brb">{brand}</div>'
    if ptype:
        badges += f'<div class="chb">{esc(CAT_JA.get(p.get("type",""), ptype))}</div>'
    # QC写真の枚数は uufinds 由来の商品だけが持つ。無い場合は枚数を出さない
    qc_n = p.get("qc_photos") or 0
    # 枚数はボタンと重複しない情報なので、数が分かるものだけバッジにする
    if qc_url and qc_n:
        badges += f'<div class="qcb">QC {qc_n:,}枚</div>'

    ph_inner = f'{img_html}{badges}'
    if prod_url:
        img_html = f'<a class="card-ph" href="{prod_url}">{ph_inner}</a>'
    else:
        img_html = f'<div class="card-ph">{ph_inner}</div>'

    title_html = f'<a href="{prod_url}">{esc(title)}</a>' if prod_url else esc(title)
    cny_html   = f'<span class="card-price-cny">/ {cny}</span>' if cny else ''

    # メタ行。性別・重量・寸法をまとめる（デザインの .mt にあたる枠）
    meta = []
    if gender == 'WOMEN':
        meta.append('♀ レディース')
    elif gender == 'MEN':
        meta.append('♂ メンズ')
    elif gender == 'UNISEX':
        meta.append('兼用')
    if weight_g:
        vol_str = volume_cm.replace("*", "×") if volume_cm else ""
        meta.append(f'{weight_g}g' + (f' {vol_str}cm' if vol_str else ''))
    weight_html = f'<div class="card-weight">{" · ".join(meta)}</div>' if meta else ''

    gender_attr = f' data-gender="{esc(gender)}"' if gender else ''

    return f"""<div class="card"{gender_attr}>
  {img_html}
  <div class="card-body">
    <div class="card-title">{title_html}</div>
    {f'<div class="card-price">{price}{cny_html}</div>' if price else ''}
    {weight_html}
    <div class="card-actions">
      <a class="btn-buy" href="{buy}" target="_blank" rel="noopener">購入</a>
      {f'<a class="btn-qc" href="{qc}" target="_blank" rel="noopener">QC写真</a>' if qc_url else ''}
    </div>
  </div>
</div>"""

# ── ラグジュアリーブランド定義 ───────────────────────────────────────
LUXURY_BRANDS = {
    # ファッションハウス
    "Balenciaga", "Gucci", "Dior", "Louis Vuitton", "Celine", "Prada",
    "Hermes", "Moncler", "Lanvin", "Maison Margiela", "Givenchy",
    "Saint Laurent", "Bottega Veneta", "Valentino", "Loewe",
    # ラグジュアリーストリート
    "Off-White", "Amiri", "Purple Brand", "Chrome Hearts", "Vetements",
    "WE11DONE", "Gallery Dept", "Rhude", "Fear of God",
    # コンテンポラリーラグジュアリー
    "Ami Paris", "Jacquemus", "Casablanca", "Acne Studios",
    "A-Cold-Wall*", "Rick Owens",
}

# ── 1. 商品個別ページ ────────────────────────────────────────────────
def select_product_pages(products, limit):
    """商品ページを作る対象を選ぶ。

    Cloudflare Pages は 1 サイトのファイル数に上限がある（無料 20,000 / 有料 100,000）。
    全商品分を作ると上限を超えるので、Yupoo 商品（batch/SKU/色まで揃った中核）を優先し、
    残り枠を uufinds 商品の QC 写真が多い順（＝実際に売れている順）で埋める。
    limit を 0 以下にすると無制限。
    """
    yupoo, other = [], []
    for p in products:
        if not product_uid(p):
            continue
        if album_id_from_yupoo(p.get("yupoo", "")):
            yupoo.append(p)
        else:
            other.append(p)
    # ブランドが分かっている商品を先に。ブランドページと検索が流入口なので、
    # brand=Other の商品にページを作っても SEO 上の価値がほとんど無い。
    other.sort(key=lambda p: (0 if (p.get("brand") and p["brand"] != "Other") else 1,
                              -(p.get("qc_photos") or 0)))
    if not limit or limit <= 0:
        return yupoo + other
    sel  = yupoo[:limit]
    room = limit - len(sel)
    if room > 0:
        sel += other[:room]
    return sel


def build_product_pages(products, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    made = set()
    for p in products:
        aid = product_uid(p)
        if not aid:
            continue
        title  = clean_title(p.get("title",""))
        brand  = p.get("brand","")
        ptype  = p.get("type","")
        price  = fmt_price(p)
        buy    = p.get("kakobuy") or p.get("purchase") or ""
        qc     = qc_link(p)
        qc_label = "Yupoo" if (p.get("yupoo") or "").strip() else "UUFinds"
        img    = abs_img(p.get("image",""))
        desc   = f"{brand} {ptype} レプリカ — {title[:60]}"

        og_img = img if img else ""
        price_val = ""
        if p.get("price_jpy"):
            try: price_val = str(int(float(p["price_jpy"])))
            except: pass

        jsonld = json.dumps({
            "@context": "https://schema.org",
            "@type": "Product",
            "name": title,
            "brand": {"@type": "Brand", "name": brand},
            "description": desc,
            "image": og_img or "",
            "offers": {
                "@type": "Offer",
                "priceCurrency": "JPY",
                "price": price_val or "0",
                "availability": "https://schema.org/InStock",
                "url": f"{DOMAIN}/products/{aid}"
            }
        }, ensure_ascii=False)

        html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} | PANDORA</title>
<meta name="description" content="{esc(desc)}">
<meta property="og:title" content="{esc(title)} | PANDORA">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:type" content="product">
<meta property="og:url" content="{DOMAIN}/products/{aid}">
{f'<meta property="og:image" content="{esc(og_img)}">' if og_img else ''}
<meta name="twitter:card" content="summary_large_image">
<link rel="canonical" href="{DOMAIN}/products/{aid}">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<style>{SHARED_CSS}
.product-wrap{{max-width:800px;margin:40px auto;padding:0 24px 60px;display:flex;gap:32px;align-items:flex-start}}
.product-img{{width:380px;flex-shrink:0;border-radius:var(--r);overflow:hidden;background:var(--s1);border:1px solid var(--border)}}
.product-img img{{width:100%;aspect-ratio:4/3;object-fit:cover;display:block}}
.product-img .noimag{{width:100%;aspect-ratio:4/3;display:flex;align-items:center;justify-content:center;font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:1px}}
.product-info{{flex:1;min-width:0}}
.product-tags{{display:flex;gap:6px;margin-bottom:12px;flex-wrap:wrap}}
.tag{{font-size:9px;font-weight:800;letter-spacing:.8px;text-transform:uppercase;padding:3px 9px;border-radius:999px;border:1px solid var(--border)}}
.tag-brand{{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}}
.tag-type{{background:var(--s2);color:var(--muted2);border-color:var(--border)}}
.product-title{{font-size:20px;font-weight:700;line-height:1.4;margin-bottom:12px;color:var(--text)}}
.product-price{{font-size:30px;font-weight:800;color:var(--text);margin-bottom:20px;letter-spacing:-.01em}}
.btn-primary{{display:block;text-align:center;font-size:15px;font-weight:700;color:var(--on-accent);background:var(--accent);padding:13px 20px;border-radius:8px;margin-bottom:10px}}
.btn-primary:hover{{filter:brightness(1.12)}}
.btn-secondary{{display:block;text-align:center;font-size:13px;font-weight:700;color:var(--accent);background:var(--accent-soft);padding:11px 20px;border-radius:8px;margin-bottom:24px}}
.back-link{{font-size:12px;color:var(--muted2);}}
.back-link:hover{{color:var(--accent)}}
@media(max-width:640px){{.product-wrap{{flex-direction:column}}.product-img{{width:100%}}}}
</style>
<script type="application/ld+json">{jsonld}</script>
</head>
<body>
{NAV_HTML}
<div class="product-wrap">
  <div class="product-img">
    {f'<img src="{esc(img)}" alt="{esc(title)}" loading="eager" referrerpolicy="no-referrer">' if img else '<div class="noimag">NO IMAGE</div>'}
  </div>
  <div class="product-info">
    <div class="product-tags">
      {f'<span class="tag tag-brand">{esc(brand)}</span>' if brand else ''}
      {f'<span class="tag tag-type">{esc(ptype)}</span>' if ptype else ''}
    </div>
    <h1 class="product-title">{esc(title)}</h1>
    {f'<div class="product-price">{price}</div>' if price else ''}
    {f'<a class="btn-primary" href="{esc(buy)}" target="_blank" rel="noopener">Kakobuyで見る →</a>' if buy else ''}
    {f'<a class="btn-secondary" href="{esc(qc)}" target="_blank" rel="noopener">QC写真を見る ({qc_label})</a>' if qc else ''}
    <a class="back-link" href="/catalog?cat={esc(ptype)}">&larr; {esc(ptype)} を全部見る</a>
  </div>
</div>
{FOOTER_HTML}
</body>
</html>"""
        (out_dir / f"{aid}.html").write_text(html, encoding="utf-8")
        made.add(aid)

    # 前回のビルドで作られ、今回は対象外になったページを消す。
    # 残すと sitemap に載らない孤立ページになり、ファイル数上限も無駄に圧迫する。
    # out_dir は build_static.py 専用の出力先で、中身は全て生成物。
    stale = [f for f in out_dir.glob("*.html") if f.stem not in made]
    for f in stale:
        f.unlink()
    if stale:
        print(f"  [products] 対象外になった古いページ {len(stale):,} 件を削除")

    print(f"  [products] {len(made)} ページ生成")
    return made

# ── 2. カテゴリページ ────────────────────────────────────────────────
def pick_featured(items, n=24):
    """カテゴリ/ブランドページの注目枠を選ぶ。品質モードとコスパモードを混ぜる。

    以前は gender の有無を第一キーに並べていた。しかし gender は
    Yupoo 36% / uufinds 13% しか持たないため、gender 付きの Yupoo 商品が
    24枠を埋め尽くし、uufinds（コスパモード）の商品が一切出なかった。
    カテゴリページの静的部分＝Googleが見る部分に、安価な選択肢が出ない状態。

    qc_photos で並べ替えるのも駄目で、これは uufinds にしか無い
    （Yupoo 0% / uufinds 100%）ので、逆に uufinds だけになる。

    どちらの指標も公平に使えないので、両モードから明示的に取る。
    枠の割り当てを変えたいときは下の n // 4 を変える。
    """
    ok = [q for q in items if q.get("image") and q["image"] != "null"] or list(items)
    ok.sort(key=lambda q: 0 if q.get("price_jpy") else 1)   # 価格のあるものを先に
    quality = [q for q in ok if q.get("source") != "uufinds"]
    budget  = [q for q in ok if q.get("source") == "uufinds"]
    take_b  = min(len(budget), n // 4)        # 24枠なら最大6枠をコスパモードに
    out = quality[: n - take_b] + budget[:take_b]
    return (out or ok)[:n]


def build_category_pages(products, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    from collections import defaultdict
    by_cat = defaultdict(list)
    for p in products:
        if p.get("type"):
            by_cat[p["type"]].append(p)

    CAT_DESC = {
        "SNEAKERS":"最新バッチのレプリカスニーカーを網羅。Nike、Jordan、Adidas、New Balanceなど人気モデルを厳選。",
        "HOODIES":"高品質レプリカのパーカー・フーディー。Supreme、Stussy、Palace、Off-Whiteなど。",
        "T-SHIRTS":"レプリカTシャツ。ストリートブランドからラグジュアリーまで幅広く取り揃え。",
        "JACKETS":"レプリカジャケット・コート。秋冬コレクション多数。",
        "JEANS":"レプリカジーンズ・デニムパンツ。Amiri、Purple Brand、Denim Tearsなど人気ブランドを厳選。",
        "PANTS":"レプリカパンツ・スウェット・ジョガーパンツ。",
        "SHORTS":"レプリカショーツ・ショートパンツ。",
        "SWEATERS":"レプリカスウェット・ニット・クルーネック。",
        "TOPS":"レプリカトップス・ベスト・ポロシャツ。",
        "SHIRTS":"レプリカシャツ・フランネル・ワークシャツ。",
        "BAGS":"レプリカバッグ・トート・バックパック。",
        "BELTS":"レプリカベルト。Louis Vuitton・Gucci・Hermesなど高級ブランドのベルトを厳選。",
        "ACCESSORIES":"レプリカアクセサリー・キャップ・ソックス。",
        "WALLETS":"レプリカ財布・長財布・コンパクトウォレット。Louis Vuitton・Dior・Goyardなど。",
        "CARDHOLDERS":"レプリカカードホルダー・カードケース・パスケース。薄型小型のカード収納アイテム。",
        "JEWELRY":"レプリカジュエリー・ネックレス・ブレスレット・リング。",
        "SCARVES":"レプリカスカーフ・ストール・シルクスカーフ。",
        "SUNGLASSES":"レプリカサングラス・アイウェア。",
        "BLANK":"無地・ブランクアイテム。プリントやロゴのないベース向けアイテムを取り揃え。",
    }

    count = 0
    for cat, items in by_cat.items():
        slug = slugify(cat)
        cat_dir = out_dir / slug
        cat_dir.mkdir(parents=True, exist_ok=True)
        desc = CAT_DESC.get(cat, f"PANDORAのレプリカ {cat} コレクション。厳選セラーから仕入れた高品質アイテム。")
        featured = pick_featured(items, 24)
        cards = "\n".join(make_card_html(p) for p in featured)
        has_gender = any(p.get("gender") for p in items)
        jsonld = json.dumps({
            "@context":"https://schema.org","@type":"CollectionPage",
            "name":f"{cat} レプリカ | PANDORA",
            "description":desc,
            "url":f"{DOMAIN}/category/{slug}/"
        }, ensure_ascii=False)
        html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(CAT_JA.get(cat,cat))} レプリカ — 厳選{len(items)}点 | PANDORA</title>
<meta name="description" content="{esc(desc[:150])}">
<meta property="og:title" content="{esc(CAT_JA.get(cat,cat))} レプリカ | PANDORA">
<meta property="og:description" content="{esc(desc[:150])}">
<meta property="og:type" content="website">
<meta property="og:url" content="{DOMAIN}/category/{slug}/">
<link rel="canonical" href="{DOMAIN}/category/{slug}/">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<style>{SHARED_CSS}{card_css()}
h1{{font-size:28px;font-weight:800;letter-spacing:-.015em;margin-bottom:6px}}
.sub{{font-size:13px;color:var(--muted2);margin-bottom:4px}}
.more-link{{display:inline-block;margin-top:28px;font-size:12px;font-weight:700;color:var(--accent-dark);border:1px solid rgba(79,57,217,.25);padding:8px 18px;border-radius:6px}}
</style>
<script type="application/ld+json">{jsonld}</script>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>{esc(CAT_JA.get(cat,cat))}</h1>
  <p class="sub">{esc(desc)}</p>
  <p class="sub">{len(items)}点のアイテム</p>
  {GENDER_FILTER_HTML if has_gender else ''}
  <div class="grid">{cards}</div>
  <a class="more-link" href="/catalog?cat={esc(cat)}">全{len(items)}点を見る &rarr;</a>
</div>
{FOOTER_HTML}
{GENDER_FILTER_JS if has_gender else ''}
</body>
</html>"""
        (cat_dir / "index.html").write_text(html, encoding="utf-8")
        count += 1
    print(f"  [category] {count} ページ生成")

# ── 2.5 人気商品ページ /popular/ ──────────────────────────────────────
def build_popular_page(products, out_dir):
    """
    /popular/ - 人気商品ページ
    - /api/popular?limit=100 から動的にデータ取得 (D1 経由)
    - フォールバック: lookup を使って候補商品を出す
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    desc = "PANDORAでクリック数の多い人気商品ランキング。リアルタイム集計（過去のクリック数ベース）。"
    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>人気商品ランキング | PANDORA</title>
<meta name="description" content="{esc(desc[:150])}">
<meta property="og:title" content="人気商品ランキング | PANDORA">
<meta property="og:description" content="{esc(desc[:150])}">
<link rel="canonical" href="{DOMAIN}/popular/">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<style>{SHARED_CSS}{card_css()}
h1{{font-size:28px;font-weight:800;letter-spacing:-.015em;margin-bottom:6px}}
.sub{{font-size:13px;color:var(--muted2);margin-bottom:4px}}
.rank{{position:absolute;top:8px;left:8px;background:var(--accent);color:var(--on-accent);font-size:14px;font-weight:800;width:32px;height:32px;border-radius:50%;display:flex;align-items:center;justify-content:center;z-index:2;box-shadow:0 2px 6px rgba(0,0,0,.18)}}
.rank.top1{{background:#FFD700}}
.rank.top2{{background:#C0C0C0}}
.rank.top3{{background:#CD7F32;color:#fff}}
.click-badge{{position:absolute;top:8px;right:8px;background:rgba(0,0,0,.7);color:#fff;font-size:10px;font-weight:700;padding:3px 8px;border-radius:999px;z-index:2}}
.card{{position:relative}}
.brb{{top:auto;bottom:7px;left:auto;right:7px;max-width:62%}}
.empty{{text-align:center;padding:80px 24px;color:var(--muted)}}
.empty h2{{font-size:20px;margin-bottom:12px;color:var(--muted2)}}
.period-tabs{{display:flex;gap:8px;margin:10px 0 14px;flex-wrap:wrap}}
.ptab{{font-size:12px;font-weight:800;letter-spacing:1px;padding:7px 16px;border-radius:999px;border:1px solid var(--border);background:var(--s1);color:var(--muted2);cursor:pointer;transition:.15s}}
.ptab:hover{{background:var(--s2)}}
.ptab.active{{background:var(--accent);color:var(--on-accent);border-color:var(--accent2)}}
</style>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>人気商品ランキング</h1>
  <div class="period-tabs" id="period-tabs">
    <button class="ptab active" data-period="all">全期間</button>
    <button class="ptab" data-period="today">今日</button>
    <button class="ptab" data-period="week">今週</button>
    <button class="ptab" data-period="month">今月</button>
  </div>
  <p class="sub" id="status">読み込み中...</p>
  <div class="grid" id="popular-grid"></div>
</div>
{FOOTER_HTML}
<script>
const POP_LOOKUP = {{ data: null }};
async function getLookup(){{
  if(POP_LOOKUP.data) return POP_LOOKUP.data;
  const r = await fetch('/data/popular-lookup.json');
  POP_LOOKUP.data = await r.json();
  return POP_LOOKUP.data;
}}
async function renderPopular(period){{
  const grid = document.getElementById('popular-grid');
  const status = document.getElementById('status');
  status.textContent = '読み込み中...';
  grid.innerHTML = '';
  try {{
    const [popRes, byId] = await Promise.all([
      fetch('/api/popular?limit=100&period=' + encodeURIComponent(period)),
      getLookup(),
    ]);
    if(!popRes.ok) throw new Error('popular api failed');
    const pop = await popRes.json();

    if(!pop.items || pop.items.length === 0){{
      const noData = period === 'all' ? 'まだクリックデータがありません' : 'この期間のクリックデータがまだありません';
      grid.innerHTML = '<div class="empty" style="grid-column:1/-1"><h2>' + noData + '</h2><p>カタログから商品を見て、Kakobuy・QCリンクをクリックするとランキングに反映されます。</p></div>';
      status.textContent = '';
      return;
    }}

    status.textContent = '集計件数: ' + pop.items.length + '件';

    let html = '';
    pop.items.forEach((row, idx) => {{
      const id = row.yupoo_id;
      const item = byId[id];
      if(!item) return;
      const rank = idx + 1;
      const rankClass = rank === 1 ? 'top1' : rank === 2 ? 'top2' : rank === 3 ? 'top3' : '';
      const img = item.i || '';
      const img_abs = img.startsWith('http') || img.startsWith('/') ? img : ('/' + img);
      const title = item.t || '';
      const price = item.p ? '¥' + Number(item.p).toLocaleString() : '';
      const buy = item.k || '#';
      const qc = item.y || '#';
      const brand = item.b || '';
      const total = (row.clicks || 0) + (row.qc_clicks || 0);
      html += '<div class="card" data-yupoo="' + id + '">'
        + '<span class="rank ' + rankClass + '">' + rank + '</span>'
        + '<span class="click-badge">' + total + ' pt</span>'
        + '<div class="card-ph">'
        +   (img ? '<img class="card-img" src="' + img_abs + '" alt="" loading="lazy" referrerpolicy="no-referrer">' : '<div class="card-noimag">NO IMAGE</div>')
        +   (brand ? '<div class="brb">' + brand + '</div>' : '')
        + '</div>'
        + '<div class="card-body">'
        +   '<div class="card-title">' + title + '</div>'
        +   (price ? '<div class="card-price">' + price + '</div>' : '')
        +   '<div class="card-actions">'
        +     '<a class="btn-buy" href="' + buy + '" target="_blank" rel="noopener">購入</a>'
        +     '<a class="btn-qc" href="' + qc + '" target="_blank" rel="noopener">QC写真</a>'
        +   '</div>'
        + '</div>'
        + '</div>';
    }});
    grid.innerHTML = html || '<div class="empty" style="grid-column:1/-1"><h2>表示できる商品がありません</h2></div>';
  }} catch(e) {{
    console.error(e);
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1"><h2>データを取得できませんでした</h2><p>D1データベースが未設定の可能性があります。</p></div>';
    status.textContent = '';
  }}
}}
(function(){{
  const tabs = document.getElementById('period-tabs');
  tabs.addEventListener('click', (e) => {{
    const btn = e.target.closest('.ptab');
    if(!btn) return;
    tabs.querySelectorAll('.ptab').forEach(b => b.classList.toggle('active', b === btn));
    renderPopular(btn.dataset.period);
  }});
  renderPopular('all');
}})();
</script>
</body>
</html>"""
    (out_dir / "index.html").write_text(html, encoding="utf-8")
    print(f"  [popular] /popular/ ページ生成")


# ── 3. ブランドページ ────────────────────────────────────────────────
def build_brand_pages(products, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    from collections import defaultdict
    by_brand = defaultdict(list)
    for p in products:
        if p.get("brand"):
            by_brand[p["brand"]].append(p)

    count = 0
    for brand, items in by_brand.items():
        slug = slugify(brand)
        b_dir = out_dir / slug
        b_dir.mkdir(parents=True, exist_ok=True)
        desc = f"{brand} のレプリカアイテム一覧。PANDORAが厳選したセラーから{len(items)}点を掲載。"
        featured = pick_featured(items, 24)
        cards = "\n".join(make_card_html(p) for p in featured)
        has_gender = any(p.get("gender") for p in items)
        html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(brand)} レプリカ | PANDORA</title>
<meta name="description" content="{esc(desc[:150])}">
<link rel="canonical" href="{DOMAIN}/brand/{slug}/">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<style>{SHARED_CSS}{card_css()}
h1{{font-size:28px;font-weight:800;letter-spacing:-.015em;margin-bottom:6px}}
.sub{{font-size:13px;color:var(--muted2);margin-bottom:4px}}
.more-link{{display:inline-block;margin-top:28px;font-size:12px;font-weight:700;color:var(--accent-dark);border:1px solid rgba(79,57,217,.25);padding:8px 18px;border-radius:6px}}
</style>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>{esc(brand)}</h1>
  <p class="sub">{esc(desc)}</p>
  {GENDER_FILTER_HTML if has_gender else ''}
  <div class="grid">{cards}</div>
  <a class="more-link" href="/catalog?brand={quote(brand)}">{esc(brand)}をすべて見る（セラー別に絞込可） &rarr;</a>
  <a class="more-link" href="/catalog" style="margin-left:8px">全カタログへ</a>
</div>
{FOOTER_HTML}
{GENDER_FILTER_JS if has_gender else ''}
</body>
</html>"""
        (b_dir / "index.html").write_text(html, encoding="utf-8")
        count += 1
    print(f"  [brand] {count} ページ生成")

# ── 4. ラグジュアリーページ ──────────────────────────────────────────
def build_luxury_page(products, out_dir):
    from collections import defaultdict
    out_dir.mkdir(parents=True, exist_ok=True)

    luxury_products = [p for p in products if p.get("brand") in LUXURY_BRANDS]
    if not luxury_products:
        print("  [luxury] 対象商品なし（スキップ）")
        return

    by_brand = defaultdict(list)
    for p in luxury_products:
        by_brand[p["brand"]].append(p)

    # ブランドカード HTML
    brand_cards_html = ""
    for brand, items in sorted(by_brand.items(), key=lambda x: -len(x[1])):
        slug = slugify(brand)
        thumb = next((abs_img(p["image"]) for p in items if p.get("image") and p["image"] != "null"), "")
        thumb_html = (f'<img src="{esc(thumb)}" alt="{esc(brand)}" loading="lazy" referrerpolicy="no-referrer">'
                      if thumb else f'<div class="brand-noimag">{esc(brand)}</div>')
        brand_cards_html += f"""<a class="brand-card" href="/brand/{slug}/">
  <div class="brand-thumb">{thumb_html}</div>
  <div class="brand-info">
    <div class="brand-name">{esc(brand)}</div>
    <div class="brand-count">{len(items)} items</div>
  </div>
</a>"""

    # 注目商品（画像あり・各ブランドから均等に・ブランド横断インターリーブ・最大96件）
    FEATURED_MAX = 96
    pools = {}
    for brand, items in by_brand.items():
        pool = [p for p in items if p.get("image") and p["image"] != "null" and p.get("kakobuy")]
        if pool:
            pools[brand] = pool
    order = sorted(pools, key=lambda b: -len(pools[b]))  # 件数の多いブランド順
    featured = []
    while len(featured) < FEATURED_MAX:
        progressed = False
        for brand in order:
            if pools[brand]:
                featured.append(pools[brand].pop(0))
                progressed = True
                if len(featured) >= FEATURED_MAX:
                    break
        if not progressed:
            break
    cards_html = "\n".join(make_card_html(p) for p in featured)

    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LUXURY — ハイブランドレプリカ | PANDORA</title>
<meta name="description" content="Balenciaga・Off-White・Amiri・Chrome Hearts など厳選ハイブランドのレプリカを掲載。{len(luxury_products)}点のラグジュアリーアイテム。">
<meta property="og:title" content="LUXURY | PANDORA">
<meta property="og:type" content="website">
<meta property="og:url" content="{DOMAIN}/luxury/">
<link rel="canonical" href="{DOMAIN}/luxury/">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<style>{SHARED_CSS}{card_css()}
:root{{--gold:#d4af37;--gold2:#f0cc5a;--gold-bg:rgba(212,175,55,.08);--gold-border:rgba(212,175,55,.25)}}
.luxury-hero{{background:linear-gradient(160deg,#111 0%,#1a1500 100%);border-bottom:1px solid var(--gold-border);padding:56px 24px 48px;text-align:center}}
.luxury-hero h1{{font-size:42px;font-weight:800;letter-spacing:.04em;color:var(--gold);line-height:1}}
.luxury-hero p{{color:var(--muted2);font-size:14px;margin-top:12px;letter-spacing:1px}}
.luxury-hero .total{{display:inline-block;margin-top:16px;font-size:11px;font-weight:700;letter-spacing:2px;color:var(--gold);border:1px solid var(--gold-border);padding:6px 18px;border-radius:999px;background:var(--gold-bg)}}
.section-title{{font-size:22px;font-weight:800;letter-spacing:-.01em;color:var(--gold);margin:40px 0 16px}}
.brand-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;margin-bottom:48px}}
.brand-card{{background:var(--s1);border:1px solid var(--gold-border);border-radius:10px;overflow:hidden;display:flex;flex-direction:column;transition:border-color .2s}}
.brand-card:hover{{border-color:var(--gold)}}
.brand-thumb{{aspect-ratio:4/3;overflow:hidden;background:var(--s2)}}
.brand-thumb img{{width:100%;height:100%;object-fit:cover;display:block}}
.brand-noimag{{width:100%;height:100%;display:flex;align-items:center;justify-content:center;font-size:9px;font-weight:800;letter-spacing:1px;color:var(--gold);text-transform:uppercase;text-align:center;padding:8px}}
.brand-info{{padding:10px 12px}}
.brand-name{{font-size:12px;font-weight:800;letter-spacing:.5px;color:var(--text)}}
.brand-count{{font-size:10px;color:var(--gold);margin-top:3px;font-weight:600}}
.tag-brand{{background:rgba(212,175,55,.1);color:var(--gold);border-color:var(--gold-border)}}
</style>
</head>
<body>
{NAV_HTML}
<div class="luxury-hero">
  <h1>LUXURY</h1>
  <p>厳選ハイブランド・レプリカコレクション</p>
  <span class="total">{len(luxury_products)} ITEMS · {len(by_brand)} BRANDS</span>
</div>
<div class="wrap">
  <div class="section-title">BRANDS</div>
  <div class="brand-grid">{brand_cards_html}</div>
  <div class="section-title">FEATURED</div>
  <div class="grid">{cards_html}</div>
  <div style="text-align:center;margin-top:28px">
    <a href="/catalog" style="font-size:12px;font-weight:700;color:var(--gold);border:1px solid var(--gold-border);padding:10px 24px;border-radius:6px;display:inline-block">全カタログを見る &rarr;</a>
  </div>
</div>
{FOOTER_HTML}
</body>
</html>"""
    (out_dir / "index.html").write_text(html, encoding="utf-8")
    print(f"  [luxury] {len(by_brand)} ブランド / {len(luxury_products)} 件")

# ── 5. sitemap.xml ───────────────────────────────────────────────────
def build_sitemap(products, out_path: Path, uids=None):
    today = time.strftime("%Y-%m-%d")
    urls = [
        f"  <url><loc>{DOMAIN}/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>",
        f"  <url><loc>{DOMAIN}/catalog</loc><changefreq>daily</changefreq><priority>0.9</priority></url>",
        f"  <url><loc>{DOMAIN}/luxury/</loc><changefreq>weekly</changefreq><priority>0.9</priority></url>",
    ]
    # カテゴリ
    cats = {p["type"] for p in products if p.get("type")}
    for cat in sorted(cats):
        urls.append(f'  <url><loc>{DOMAIN}/category/{slugify(cat)}/</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>')
    # ブランド
    brands = {p["brand"] for p in products if p.get("brand")}
    for brand in sorted(brands):
        urls.append(f'  <url><loc>{DOMAIN}/brand/{slugify(brand)}/</loc><changefreq>weekly</changefreq><priority>0.7</priority></url>')
    # 商品
    seen_aid = set()
    for p in products:
        # 実際に生成したページだけを載せる（存在しないURLを申告しないため）。
        # 1つの Yupoo アルバムに複数商品が入ることがあるので重複も排除する。
        aid = product_uid(p)
        if aid and (uids is None or aid in uids) and aid not in seen_aid:
            seen_aid.add(aid)
            urls.append(f'  <url><loc>{DOMAIN}/products/{aid}</loc><lastmod>{today}</lastmod><changefreq>monthly</changefreq><priority>0.6</priority></url>')

    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    xml += "\n".join(urls) + "\n</urlset>"
    out_path.write_text(xml, encoding="utf-8")
    print(f"  [sitemap] {len(urls)} URL → sitemap.xml")

# ── 5. robots.txt ────────────────────────────────────────────────────
def build_robots(out_path: Path):
    out_path.write_text(
        f"User-agent: *\nAllow: /\nSitemap: {DOMAIN}/sitemap.xml\n",
        encoding="utf-8"
    )
    print("  [robots] robots.txt 生成")

# ── 6. index.html にトップ商品を埋め込み ─────────────────────────────
def patch_index(products):
    index_path = ROOT / "index.html"
    if not index_path.exists():
        print("  [index] index.html が見つかりません（スキップ）")
        return

    # カテゴリ別に均等に選んで多様性を確保
    from collections import defaultdict
    CAT_ORDER = ["SNEAKERS","HOODIES","T-SHIRTS","JACKETS","JEANS","PANTS","SHORTS","SWEATERS","TOPS","SHIRTS","BAGS","WALLETS","CARDHOLDERS","BELTS","ACCESSORIES"]
    by_cat = defaultdict(list)
    for p in products:
        t = p.get("type","")
        if p.get("image") and p["image"] != "null" and p.get("kakobuy") and t:
            by_cat[t].append(p)
    cats_sorted = [c for c in CAT_ORDER if c in by_cat] + [c for c in by_cat if c not in CAT_ORDER]
    featured = []
    used_brands = set()
    seen_ids = set()

    def take(cat, avoid_used_brands):
        """そのカテゴリから1件選ぶ。既に出したブランドは避ける。

        カテゴリだけで分散させても、products.json の先頭に並ぶセラーが
        全カテゴリの1番目を占めてトップが1ブランドだらけになる
        （実測: 12枠のうち10枠が Broken Planet だった）。
        """
        items = by_cat.get(cat, [])
        pool = [p for p in items if p.get("price_jpy")] or items
        for p in pool:
            if id(p) in seen_ids:
                continue
            if avoid_used_brands and (p.get("brand") or "") in used_brands:
                continue
            return p
        return None

    # 1周目: カテゴリごとに1件ずつ、ブランドも重ねない
    for cat in cats_sorted:
        p = take(cat, True)
        if p:
            featured.append(p)
            seen_ids.add(id(p))
            used_brands.add(p.get("brand") or "")
    # 2周目: 枠が余っていればブランドの重複を許して埋める
    for cat in cats_sorted:
        if len(featured) >= 12:
            break
        p = take(cat, False)
        if p:
            featured.append(p)
            seen_ids.add(id(p))
    featured = featured[:12]
    if not featured:
        print("  [index] 特集商品なし（スキップ）")
        return

    cards = "\n".join(make_card_html(p) for p in featured)
    static_block = f"""
<!-- SSG: 静的埋め込みコンテンツ（SEO用 / JSオフ対応） -->
<section id="static-products" aria-label="注目商品">
<style>
#static-products{{position:relative;z-index:1;max-width:1400px;margin:0 auto;padding:0 24px 48px}}
#static-products h2{{font-size:20px;font-weight:800;letter-spacing:-.01em;color:var(--muted2);margin-bottom:16px}}
{card_css()}
</style>
<h2>注目商品</h2>
<div class="grid">{cards}</div>
<div style="text-align:center;margin-top:24px">
  <a href="/catalog" style="font-size:12px;font-weight:700;color:var(--accent);border:1px solid rgba(79,57,217,.3);padding:10px 24px;border-radius:6px;display:inline-block">全カタログを見る &rarr;</a>
</div>
</section>
<!-- /SSG -->
"""

    content = index_path.read_text(encoding="utf-8")

    # 既存の埋め込みブロックを置換
    content = re.sub(
        r"<!-- SSG:.*?<!-- /SSG -->",
        static_block.strip(),
        content,
        flags=re.DOTALL
    )

    # 初回なら <footer> の直前に挿入
    if "<!-- SSG:" not in content:
        content = content.replace("<footer>", static_block + "\n<footer>", 1)

    index_path.write_text(content, encoding="utf-8")
    print(f"  [index] トップ {len(featured)} 件を index.html に埋め込み")

# ── 7. カテゴリ別JSON分割（PR10: lazy load用） ──────────────────────
def split_products_json(products, updated):
    """
    data/cat/{type_slug}.json を生成する。
    catalog.html が ?cat=TYPE の時だけこれをフェッチ → 初回転送量を大幅削減。
    - purchase フィールドは kakobuy と重複するため除外（-9% サイズ）
    - price_cny も除外（price_jpy に変換済み）
    """
    from collections import defaultdict
    cat_dir = ROOT / "data" / "cat"
    cat_dir.mkdir(parents=True, exist_ok=True)

    EXCLUDE = {"purchase", "price_cny"}
    by_cat = defaultdict(list)
    for p in sorted(products, key=lambda p: 0 if p.get("price_jpy") else 1):
        cat = p.get("type") or "other"
        slim = {k: v for k, v in p.items() if k not in EXCLUDE}
        by_cat[cat].append(slim)

    sizes = []
    for cat, items in by_cat.items():
        slug = cat.lower().replace("-", "_").replace(" ", "_")
        payload = json.dumps(
            {"type": cat, "count": len(items), "updated": updated, "products": items},
            ensure_ascii=False, separators=(',', ':')
        )
        out_path = cat_dir / f"{slug}.json"
        out_path.write_text(payload, encoding="utf-8")
        sizes.append((cat, len(items), len(payload) // 1024))

    # カテゴリ一覧メタ（件数のみ、nav 描画用）
    CAT_ORDER = ["SNEAKERS","HOODIES","T-SHIRTS","JACKETS","JEANS","PANTS","SHORTS",
                 "SWEATERS","TOPS","SHIRTS","BAGS","WALLETS","CARDHOLDERS","BELTS","ACCESSORIES"]
    sorted_cats = (
        [c for c in CAT_ORDER if c in by_cat] +
        sorted(c for c in by_cat if c not in CAT_ORDER)
    )
    cats_meta = [{"type": c, "count": len(by_cat[c]), "slug": c.lower().replace("-","_").replace(" ","_")} for c in sorted_cats]
    (ROOT / "data" / "cats_meta.json").write_text(
        json.dumps({"total": len(products), "categories": cats_meta}, ensure_ascii=False, separators=(',', ':')),
        encoding="utf-8"
    )

    print(f"  [split] {len(by_cat)} カテゴリ → data/cat/")
    for cat, cnt, kb in sorted(sizes, key=lambda x: -x[1])[:5]:
        print(f"    {cat}: {cnt}件 / {kb}KB")


def build_headers():
    """Cloudflare Pages 用 _headers（Cache-Control）

    注意: _headers はリクエストパスで照合する。Pages は /catalog.html を
    /catalog へ 308 するので、利用者が実際に叩くのは拡張子なしの方。
    拡張子つきの規則だけでは当たらないので両方書く。
    ここを直さずに _headers を手で書き換えても、次のビルドで消える。
    """
    headers = """\
# Cloudflare Pages Cache-Control
#
# 拡張子なしと拡張子つきの両方を書く理由は build_headers() の説明を見ること。
/
  Cache-Control: no-cache, must-revalidate
/catalog
  Cache-Control: no-cache, must-revalidate
/search
  Cache-Control: no-cache, must-revalidate
/catalog.html
  Cache-Control: no-cache, must-revalidate
/index.html
  Cache-Control: no-cache, must-revalidate
/search.html
  Cache-Control: no-cache, must-revalidate
# HTML と同じ扱いにする。長く残ると新しい HTML に古い JS が当たって壊れる
/catalog-ui.js
  Cache-Control: no-cache, must-revalidate
/click-tracker.js
  Cache-Control: no-cache, must-revalidate
/products.json
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/data/*.json
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/data/cat/*.json
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/products/*
  Cache-Control: public, max-age=86400, stale-while-revalidate=604800
/images/*
  Cache-Control: public, max-age=2592000
/category/*
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/brand/*
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/luxury/*
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
"""
    (ROOT / "_headers").write_text(headers, encoding="utf-8")
    print("  [headers] _headers 生成完了")


# ── 商品ルックアップJSON生成 ────────────────────────────────────────────
def generate_lookup_json(products: list):
    by_album = {}
    by_item  = {}
    for p in products:
        row = [
            p.get("title", "")[:80],
            p.get("brand", ""),
            p.get("type", ""),
            p.get("image", ""),
            p.get("price_cny") or "",
            p.get("price_jpy") or "",
            p.get("weight_g") or "",
            p.get("volume_cm") or "",
            p.get("kakobuy") or "",
            p.get("purchase") or "",
        ]
        yupoo = p.get("yupoo", "")
        if yupoo:
            m = re.search(r'/albums?/(\d+)', yupoo)
            if m:
                by_album[m.group(1)] = row
        purchase = p.get("purchase", "")
        if purchase:
            try:
                parsed = urlparse(purchase)
                qs     = parse_qs(parsed.query)
                netloc = parsed.netloc.lower()
                if "weidian.com" in netloc:
                    item_id = (qs.get("itemID") or qs.get("id") or [None])[0]
                    if item_id:
                        by_item[item_id] = row
                elif "taobao.com" in netloc or "tmall.com" in netloc:
                    item_id = qs.get("id", [None])[0]
                    if item_id:
                        by_item[item_id] = row
                elif "jadeship.com" in netloc:
                    # jadeship universal link: /item/{weidian|taobao|1688}/{id}
                    m = re.search(r'/item/(?:weidian|taobao|1688)/(\w+)', parsed.path)
                    if m:
                        by_item[m.group(1)] = row
            except Exception:
                pass
    lookup = {"a": by_album, "i": by_item}
    out_path = ROOT / "product-lookup.json"
    out_path.write_text(json.dumps(lookup, ensure_ascii=False, separators=(",", ":")), "utf-8")

    # /popular/ ページ用の軽量lookup（album_id → 商品データ）
    pop_lookup = {}
    for p in products:
        yupoo = p.get("yupoo", "")
        m = re.search(r'/albums?/(\d+)', yupoo)
        if not m:
            continue
        pop_lookup[m.group(1)] = {
            "t": (p.get("title","") or "")[:80],
            "b": p.get("brand","") or "",
            "i": p.get("image","") or "",
            "p": p.get("price_jpy"),
            "k": p.get("kakobuy","") or "",
            "y": yupoo,
        }
    (ROOT / "data" / "popular-lookup.json").write_text(
        json.dumps(pop_lookup, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8"
    )
    print(f"  [popular-lookup] {len(pop_lookup)} items → data/popular-lookup.json")
    print(f"  [lookup] {len(by_album)} albums / {len(by_item)} items → product-lookup.json")


# ── 商品数の注入（index.html / tools.html を実数に同期） ──────────────
def patch_counts(products):
    """表示用の商品数を index.html / tools.html に注入して全ページで一致させる。"""
    count = len(products)
    cstr = f"{count:,}"
    # 「N件超」は「それ以上ある」という言い方なので、千の位で切り捨てる。
    # 実数をそのまま入れると「19,779件超」と、超えていない数を超えたと書くことになる。
    over = f"{(count // 1000) * 1000:,}"
    # index.html / catalog.html: "X,XXX アイテム掲載中" と "X,XXX件超"
    #   「3,000件超」が meta description と og:description に残っていた。
    #   検索結果に出る文言なので実数に合わせる。
    for name in ("index.html", "catalog.html"):
        fp = ROOT / name
        if not fp.exists():
            continue
        c = fp.read_text(encoding="utf-8")
        c2 = re.sub(r"[\d,]+\s*アイテム掲載中", f"{cstr} アイテム掲載中", c)
        c2 = re.sub(r"[\d,]+\s*件超", f"{over}件超", c2)
        if c2 != c:
            fp.write_text(c2, encoding="utf-8")
    # tools.html: 商品数 + カタログ誘導サムネイル
    tp = ROOT / "tools.html"
    if tp.exists():
        c = tp.read_text(encoding="utf-8")
        c = re.sub(r"<!--COUNT-->.*?<!--/COUNT-->", f"<!--COUNT-->{cstr}<!--/COUNT-->", c, flags=re.DOTALL)
        # カテゴリごとに1枚ずつ画像付き商品を選んでサムネイル化
        from collections import defaultdict
        CAT_ORDER = ["SNEAKERS","JACKETS","T-SHIRTS","HOODIES","PANTS","BAGS","SWEATERS","ACCESSORIES"]
        by_cat = defaultdict(list)
        for p in products:
            img = p.get("image","")
            if img and img != "null" and img.startswith("http") and p.get("type"):
                by_cat[p["type"]].append(p)
        thumbs = []
        for cat in CAT_ORDER:
            pool = [p for p in by_cat.get(cat, []) if p.get("price_jpy")] or by_cat.get(cat, [])
            if pool:
                thumbs.append(esc(pool[0]["image"]))
        if thumbs:
            imgs = "".join(f'<img src="{u}" alt="" loading="lazy" referrerpolicy="no-referrer">' for u in thumbs)
            c = re.sub(r"<!--THUMBS-->.*?<!--/THUMBS-->", f"<!--THUMBS-->{imgs}<!--/THUMBS-->", c, flags=re.DOTALL)
        tp.write_text(c, encoding="utf-8")
    print(f"  [counts] 商品数 {cstr} を index.html / tools.html に注入")


# ── メイン ──────────────────────────────────────────────────────────
# Cloudflare Pages が実際に配信するファイル数。
# 生成物は .gitignore してあり、Pages 側のビルドコマンドで作り直される。
GEN_PATHS = ("products", "category", "brand", "luxury", "popular", "data/cat",
             "sitemap.xml", "robots.txt", "_headers", "product-lookup.json",
             "data/cats_meta.json", "data/popular-lookup.json")


def count_deploy_files():
    """(合計, 追跡ファイル数, 生成ファイル数) を返す。gitが使えなければ (None, None, None)。

    生成物をコミットしている構成と、.gitignore して Pages 側でビルドする構成の
    どちらでも正しく数える必要がある。追跡分と生成分は重なりうるので
    （前者の構成では完全に重なる）、単純に足すと二重計上になる。集合の和で数える。
    """
    import subprocess
    try:
        # -z にするのは、git が非ASCIIのパスを "..." でクォートして返すのを避けるため
        r = subprocess.run(["git", "-c", "safe.directory=*", "ls-files", "-z",
                            "--cached", "--others", "--exclude-standard"],
                           cwd=str(ROOT), capture_output=True, timeout=120, check=True)
    except Exception:
        return None, None, None
    tracked = {x.decode("utf-8", "replace") for x in r.stdout.split(bytes([0])) if x}

    gen = set()
    for g in GEN_PATHS:
        path = ROOT / g
        if path.is_file():
            gen.add(g)
        elif path.is_dir():
            for dirpath, _, filenames in os.walk(path):
                rel = os.path.relpath(dirpath, ROOT).replace(os.sep, "/")
                for fn in filenames:
                    gen.add(f"{rel}/{fn}")

    return len(tracked | gen), len(tracked), len(gen)


def main():
    global DOMAIN
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", default=DOMAIN, help="サイトのドメイン（例: https://example.com）")
    parser.add_argument("--product-page-limit", type=int, default=19800,
                        help="商品ページの生成上限。Cloudflare Pages 無料プランは1サイト20,000ファイルまで。"
                             "有料プラン(100,000)なら 0 を渡して無制限にできる")
    args = parser.parse_args()
    DOMAIN = args.domain.rstrip("/")

    data     = json.loads((ROOT / "products.json").read_text(encoding="utf-8"))
    products = data.get("products", [])

    # Taobao購入リンクがあるが価格未取得の商品は除外（削除済みリスティング）
    def _is_taobao(url: str) -> bool:
        return bool(url) and "taobao.com" in urlparse(url).netloc.lower()
    before = len(products)
    products = [
        p for p in products
        if not (_is_taobao(p.get("purchase", "")) and not p.get("price_jpy"))
    ]
    print(f"[build] {len(products)} 件の商品を処理中... (domain: {DOMAIN})")
    print(f"  (Taobao削除済み除外: {before - len(products)} 件)")

    targets  = select_product_pages(products, args.product_page_limit)
    skipped  = sum(1 for p in products if product_uid(p)) - len(targets)
    if skipped > 0:
        print(f"  (商品ページ上限 {args.product_page_limit} のため {skipped} 件はページ化せず"
              f"、カタログ側のみで表示)")
    made = build_product_pages(targets, ROOT / "products")
    build_category_pages(products, ROOT / "category")
    build_brand_pages(products, ROOT / "brand")
    build_luxury_page(products, ROOT / "luxury")
    build_popular_page(products, ROOT / "popular")
    build_sitemap(products, ROOT / "sitemap.xml", uids=made)
    build_robots(ROOT / "robots.txt")
    split_products_json(products, data.get("updated", ""))
    build_headers()
    patch_index(products)
    patch_counts(products)
    generate_lookup_json(products)

    # products.json をminify化（モバイルロード高速化）
    pjson_path = ROOT / "products.json"
    pjson_path.write_text(
        json.dumps(data, ensure_ascii=False, separators=(',', ':')),
        encoding="utf-8"
    )
    size_mb = pjson_path.stat().st_size / 1024 / 1024
    print(f"  [minify] products.json: {size_mb:.1f} MB")

    # Cloudflare Pages のファイル数上限（無料 20,000 / 有料 100,000）を確認する。
    # Pages はリポジトリをチェックアウトしてからビルドするので、配信されるのは
    #   「Gitが追跡しているファイル」＋「このスクリプトが生成したファイル」
    # だけ。ローカルには .gitignore 済みのファイル（images/ の24,000件など）が
    # 残っているため、単純に os.walk で数えると実際のデプロイ数と合わない。
    nfiles, n_tracked, n_gen = count_deploy_files()
    if nfiles is None:
        print("  [files] ファイル数を確認できませんでした（gitが使えない）")
        nfiles = 0
    else:
        print(f"  [files] デプロイ対象ファイル数: {nfiles:,} "
              f"（追跡 {n_tracked:,} + 生成 {n_gen:,}）")
    if nfiles >= 20000:
        print("  ★無料プランの上限 20,000 を超えています。"
              "--product-page-limit を下げるか、有料プラン（100,000）が必要です")
    elif nfiles >= 19000:
        print(f"  ▲無料プラン上限 20,000 まで残り {20000 - nfiles:,} 件。"
              f"商品を増やす前に --product-page-limit の調整か有料プランの検討が必要")
    else:
        print(f"  無料プラン上限 20,000 まで残り {20000 - nfiles:,}")

    print(f"\n[build] 完了！")

if __name__ == "__main__":
    main()
