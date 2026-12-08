#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
products.json → Shopify 商品インポートCSV 変換

仕様:
  - Title : brand + model を主に、生titleのSKUコードを [コード] で補助。
            model無しはクリーンしたraw、最終フォールバックは brand + type。
  - 価格  : price_jpy + 2000円。price_jpy が無い商品は除外。
  - 購入リンク: メタフィールド列 + Body(HTML) の両方へ出力。

使い方:
  python shopify_export.py                # 全商品 → shopify_all.csv
  python shopify_export.py --seller kdi220 -o shopify_french_fish.csv
"""
import json, re, csv, argparse, sys, urllib.parse
from pathlib import Path

# 購入リンクの出どころ。2026-12-08 に Kakobuy から Oopbuy へ入れ替えた。
import oopbuy

ROOT = Path(__file__).parent
PRICE_MARKUP = 2500  # 元値(JPY)への加算額

# 配送保証オプション
INS_NAME = "配送保証"
INS_NO = "保証なし"
INS_YES = "保証あり（+10%）"
INS_RATE = 0.10                  # 商品全体額に対する加算率
INS_MAX_VARIANTS = 100           # Shopifyのバリアント上限（2倍してこれを超える商品はスキップ）
# あり複製時に空欄化する商品レベル列（先頭行にのみ載るべき項目）
_PRODUCT_FIELDS = [
    "Title", "Body (HTML)", "Vendor", "Product Category", "Type", "Tags",
    "Published", "Status", "Image Src", "Image Position", "Image Alt Text",
    "Metafield: custom.weidian_url [single_line_text_field]",
    "Metafield: custom.oopbuy_url [single_line_text_field]",
    "Metafield: custom.yupoo_url [single_line_text_field]",
]

# Shopify標準インポート列 + カスタムメタフィールド
COLUMNS = [
    "Handle", "Title", "Body (HTML)", "Vendor", "Product Category", "Type",
    "Tags", "Published",
    "Option1 Name", "Option1 Value", "Option2 Name", "Option2 Value",
    "Option3 Name", "Option3 Value",
    "Variant SKU", "Variant Inventory Tracker", "Variant Inventory Qty",
    "Variant Inventory Policy", "Variant Fulfillment Service",
    "Variant Price", "Variant Requires Shipping", "Variant Taxable",
    "Image Src", "Image Position", "Image Alt Text", "Variant Image",
    "Status",
    "Metafield: custom.weidian_url [single_line_text_field]",
    "Metafield: custom.oopbuy_url [single_line_text_field]",
    "Metafield: custom.yupoo_url [single_line_text_field]",
]

_issued_handles = set()

def slugify(s):
    s = (s or "").lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "item"

def get_item_id(p):
    """itemID を purchase → kakobuy(URLデコード) の順に抽出。

    **oopbuy.source_of に寄せないこと。** これは make_handle が使う。
    ハンドルが変わると、すでに Shopify に出ている商品と別物になり、
    再インポートで重複する。従って親切に見えても統合してはいけない。

    対応: weidian itemID= / /weidian/<id> / taobao・1688 の ?id=・&id=。
    weidian形式を優先し、無ければ taobao系 id= を拾う。
    """
    for field in ("purchase", "kakobuy"):
        url = p.get(field, "") or ""
        if field == "kakobuy" and "url=" in url:
            url = urllib.parse.unquote(url)
        m = re.search(r"itemID=(\d+)", url)
        if m:
            return m.group(1)
        m = re.search(r"/weidian/(\d+)", url)
        if m:
            return m.group(1)
        m = re.search(r"[?&]id=(\d+)", url)      # taobao / 1688 形式
        if m:
            return m.group(1)
    return ""

def make_handle(p):
    """seller + itemID で一意なハンドル。重複は実際に未使用になるまで連番付与。"""
    item_id = get_item_id(p)
    base = slugify(f"{p.get('seller','')}-{item_id}" if item_id
                   else f"{p.get('brand','')}-{p.get('title','')}")[:80]
    h = base
    i = 1
    while h in _issued_handles:        # 連番付与後の値も衝突しないまでループ
        i += 1
        h = f"{base}-{i}"
    _issued_handles.add(h)
    return h

def extract_code(raw):
    """生titleからSKUらしいコードを抽出 (例: FV8425, TH3541)。"""
    if not raw:
        return None
    m = re.findall(r"[A-Z]{1,4}\d{3,6}[A-Z]?", raw.upper())
    return m[0] if m else None

CJK = r"぀-ヿ㐀-䶿一-鿿豈-﫿"  # 日中文字

def clean_raw(raw):
    """生titleから価格表記・括弧・CJK・記号を除去。"""
    if not raw:
        return ""
    t = raw
    t = re.sub(r"price\s*[:：]?\s*[\d.,]+\s*(cny|yuan|rmb)?", " ", t, flags=re.I)  # price：318CNY
    t = re.sub(r"[\d.,]+\s*(cny|yuan|rmb|元)", " ", t, flags=re.I)   # 318CNY / 100yuan
    t = re.sub(r"[€¥$￥]\s*[\d.,\-]+", " ", t)         # 価格プレフィックス(全半角)
    t = re.sub(r"【[^】]*】", " ", t)                   # 【…】まるごと
    t = re.sub(r"[【】\[\]（）()]", " ", t)             # 残り括弧(全半角)
    t = re.sub(r"[" + CJK + r"]+", " ", t)            # 中国語・日本語を除去
    t = re.sub(r"^[\s\d\-/、,，.]+", "", t)            # 先頭の連番/記号 (1-, 2-, 1/V)
    t = re.sub(r"[、，]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t

def _is_junk_model(model):
    return bool(re.search(r"その他|シリーズ|\+", model or ""))

def build_title(p):
    brand = (p.get("brand") or "").strip()
    model = p.get("model")
    model = model.strip() if isinstance(model, str) and model not in ("", "None") else None
    if model and _is_junk_model(model):
        model = None
    raw   = p.get("title") or ""
    code  = extract_code(raw)

    if model:
        title = f"{brand} {model}".strip()
        if code and code.upper() not in model.upper():
            title += f" [{code}]"
        return title

    # model無し → クリーンしたraw を補助に
    cleaned = clean_raw(raw)
    if cleaned:
        # ブランド名の重複を排除 (raw が既にブランド名で始まる場合)
        if cleaned.lower().startswith(brand.lower()):
            return cleaned[:120].strip()
        if re.search(r"[A-Za-z0-9]", cleaned):
            return f"{brand} {cleaned}".strip()[:120]
    if code:
        return f"{brand} [{code}]"
    return f"{brand} {p.get('type','')}".strip()

def esc_html(s):
    return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

# ── 商品説明(Body HTML) リッチテンプレート ───────────────────────────
PD_CSS = """<style>
  @import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&display=swap');
  .pd-wrap{font-family:'Space Grotesk',sans-serif;color:#e2e8f0;background:#000;max-width:680px;line-height:1.7;padding:4px 0}
  .pd-hero{position:relative;background:#000;border:1px solid rgba(124,92,252,0.4);border-radius:16px;padding:28px 24px;margin-bottom:16px;overflow:hidden}
  .pd-hero::before{content:'';position:absolute;top:-60px;right:-60px;width:200px;height:200px;background:radial-gradient(circle,rgba(124,92,252,0.15) 0%,transparent 70%);pointer-events:none}
  .pd-hero-tag{display:inline-flex;align-items:center;gap:6px;background:rgba(124,92,252,0.12);border:1px solid rgba(124,92,252,0.35);border-radius:6px;padding:4px 10px;font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:600;color:#a78bfa;letter-spacing:0.1em;text-transform:uppercase;margin-bottom:14px}
  .pd-hero-dot{width:6px;height:6px;background:#22c55e;border-radius:50%;animation:blink 1.8s infinite}
  @keyframes blink{0%,100%{opacity:1}50%{opacity:0.2}}
  .pd-hero-title{font-size:22px;font-weight:700;color:#fff;margin-bottom:6px;line-height:1.3}
  .pd-hero-title span{color:#7c5cfc}
  .pd-hero-sub{font-size:12px;color:#94a3b8;font-family:'JetBrains Mono',monospace}
  .pd-badges{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
  .pd-badge{display:inline-flex;align-items:center;background:rgba(34,197,94,0.08);border:1px solid rgba(34,197,94,0.25);border-radius:6px;padding:4px 10px;font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:600;color:#22c55e;letter-spacing:0.05em}
  .pd-label{display:flex;align-items:center;gap:10px;font-family:'JetBrains Mono',monospace;font-size:10px;font-weight:600;letter-spacing:0.18em;text-transform:uppercase;color:#7a8a9e;margin:28px 0 12px}
  .pd-label::after{content:'';flex:1;height:1px;background:linear-gradient(to right,rgba(124,92,252,0.3),transparent)}
  .pd-label-accent{color:#7c5cfc;margin-right:2px}
  .pd-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
  .pd-stat{background:#080808;border:1px solid rgba(255,255,255,0.06);border-radius:12px;padding:16px 12px;text-align:center;position:relative;overflow:hidden}
  .pd-stat::before{content:'';position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,#7c5cfc,#a78bfa)}
  .pd-stat-num{font-family:'JetBrains Mono',monospace;font-size:18px;font-weight:600;color:#7c5cfc;line-height:1.1;margin-bottom:5px}
  .pd-stat-label{font-size:11px;color:#7a8a9e;line-height:1.4}
  .pd-cat-grid{display:flex;flex-wrap:wrap;gap:8px}
  .pd-cat-tag{display:flex;align-items:center;gap:6px;background:#0c0c18;border:1px solid rgba(124,92,252,0.2);border-radius:8px;padding:8px 14px;font-size:13px;color:#cbd5e1;font-weight:500}
  .pd-cat-tag span{font-size:16px}
  .pd-price-card{background:#080600;border:1px solid rgba(245,158,11,0.25);border-radius:14px;padding:20px;position:relative;overflow:hidden}
  .pd-price-card::before{content:'';position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,#f59e0b,#fbbf24)}
  .pd-price-main{font-family:'JetBrains Mono',monospace;font-size:18px;font-weight:600;color:#fbbf24;margin-bottom:8px}
  .pd-price-note{font-size:12px;color:#a8a29e;line-height:1.7}
  .pd-contents{display:flex;flex-direction:column;gap:6px}
  .pd-content-row{display:flex;align-items:flex-start;gap:14px;background:#080808;border:1px solid rgba(255,255,255,0.05);border-radius:10px;padding:14px 16px;font-size:14px;color:#cbd5e1;line-height:1.6}
  .pd-content-row a{color:#a78bfa;text-decoration:none}
  .pd-content-icon{font-size:18px;flex-shrink:0;margin-top:1px}
  .pd-content-sub{font-size:11px;color:#7a8a9e;margin-top:3px;font-family:'JetBrains Mono',monospace}
  .pd-steps{display:flex;flex-direction:column;position:relative}
  .pd-steps::before{content:'';position:absolute;left:15px;top:24px;bottom:24px;width:1px;background:linear-gradient(to bottom,#7c5cfc,transparent)}
  .pd-step{display:flex;align-items:flex-start;gap:16px;padding:12px 0}
  .pd-step-num{width:32px;height:32px;background:#080808;border:1px solid rgba(124,92,252,0.5);color:#7c5cfc;border-radius:50%;font-family:'JetBrains Mono',monospace;font-size:11px;font-weight:600;display:flex;align-items:center;justify-content:center;flex-shrink:0;position:relative;z-index:1}
  .pd-step-text{font-size:14px;color:#cbd5e1;line-height:1.6;padding-top:5px}
  .pd-caution{background:#080000;border:1px solid rgba(239,68,68,0.2);border-radius:14px;padding:18px 20px}
  .pd-caution-item{display:flex;gap:10px;font-size:12px;color:#94a3b8;line-height:1.6;margin-bottom:8px;font-family:'JetBrains Mono',monospace}
  .pd-caution-item:last-child{margin-bottom:0}
  .pd-caution-item strong{color:#ef4444}
  .pd-caution-dash{color:#ef4444;flex-shrink:0}
  .pd-guard{position:relative;background:linear-gradient(135deg,#06231a 0%,#0a0f0c 100%);border:1px solid rgba(16,185,129,0.45);border-radius:14px;padding:20px 22px;overflow:hidden}
  .pd-guard::before{content:'';position:absolute;top:-50px;right:-30px;width:160px;height:160px;background:radial-gradient(circle,rgba(16,185,129,0.22) 0%,transparent 70%);pointer-events:none}
  .pd-guard-top{display:flex;align-items:center;gap:10px;margin-bottom:10px}
  .pd-guard-ico{font-size:24px}
  .pd-guard-ttl{font-size:16px;font-weight:700;color:#fff;line-height:1.3}
  .pd-guard-ttl b{color:#34d399}
  .pd-guard-sub{font-size:12px;color:#94a3b8;line-height:1.7;margin-bottom:12px}
  .pd-guard-item{display:flex;gap:10px;font-size:13px;color:#cbd5e1;line-height:1.6;margin-bottom:8px}
  .pd-guard-item:last-child{margin-bottom:0}
  .pd-guard-check{color:#34d399;flex-shrink:0;font-weight:700}
  .pd-guard-item strong{color:#34d399}
  .pd-info{position:relative;background:linear-gradient(135deg,#231a06 0%,#0f0d0a 100%);border:1px solid rgba(251,191,36,0.4);border-radius:14px;padding:20px 22px;overflow:hidden}
  .pd-info::before{content:'';position:absolute;top:-50px;right:-30px;width:160px;height:160px;background:radial-gradient(circle,rgba(251,191,36,0.18) 0%,transparent 70%);pointer-events:none}
  .pd-info-top{display:flex;align-items:center;gap:10px;margin-bottom:10px}
  .pd-info-ico{font-size:24px}
  .pd-info-ttl{font-size:16px;font-weight:700;color:#fff;line-height:1.3}
  .pd-info-ttl b{color:#fbbf24}
  .pd-info-item{display:flex;gap:10px;font-size:13px;color:#cbd5e1;line-height:1.6;margin-bottom:8px}
  .pd-info-item:last-child{margin-bottom:0}
  .pd-info-dot{color:#fbbf24;flex-shrink:0;font-weight:700}
  .pd-info-item strong{color:#fbbf24}
  .pd-yupoo{display:block;position:relative;background:linear-gradient(135deg,#1a1030 0%,#0c0c18 100%);border:1px solid rgba(124,92,252,0.5);border-radius:14px;padding:20px 22px;text-decoration:none;overflow:hidden;margin-bottom:4px}
  .pd-yupoo::before{content:'';position:absolute;top:-50px;right:-30px;width:160px;height:160px;background:radial-gradient(circle,rgba(124,92,252,0.25) 0%,transparent 70%);pointer-events:none}
  .pd-yupoo-top{display:flex;align-items:center;gap:10px;margin-bottom:8px}
  .pd-yupoo-ico{font-size:26px}
  .pd-yupoo-ttl{font-size:16px;font-weight:700;color:#fff;line-height:1.3}
  .pd-yupoo-ttl b{color:#a78bfa}
  .pd-yupoo-sub{font-size:12px;color:#94a3b8;line-height:1.6;margin-bottom:14px}
  .pd-yupoo-btn{display:inline-flex;align-items:center;gap:8px;background:linear-gradient(90deg,#7c5cfc,#a78bfa);color:#fff;font-family:'JetBrains Mono',monospace;font-size:13px;font-weight:600;letter-spacing:0.05em;padding:11px 20px;border-radius:8px;box-shadow:0 4px 18px rgba(124,92,252,0.4)}
  @media (max-width:480px){.pd-stats{grid-template-columns:repeat(2,1fr)}}
</style>"""

TYPE_EMOJI = {
    "T-SHIRTS": "👕", "SHIRTS": "👔", "HOODIES": "🧥", "SWEATERS": "🧶",
    "JACKETS": "🧥", "PANTS": "👖", "JEANS": "👖", "SHORTS": "🩳",
    "SNEAKERS": "👟", "BAGS": "👜", "WALLETS": "👛", "BELTS": "🪢",
    "HATS": "🧢", "ACCESSORIES": "💍", "GLASSES": "🕶️", "WATCHES": "⌚",
    "JEWELRY": "💍", "BLANK": "⬜",
}

def build_body(p):
    """個別商品向けリッチ説明HTML（提供テンプレートの見た目を踏襲）。"""
    brand  = esc_html(p.get("brand", ""))
    title  = esc_html(build_title(p))
    typ_raw = p.get("type", "") or ""
    typ    = esc_html(typ_raw)
    seller = esc_html(p.get("seller", ""))
    wd = esc_html(p.get("purchase", "") or "")
    # 2026-12-08 までは kakobuy のリンクをそのまま載せていた
    ob = esc_html(oopbuy.buy_link(p))
    yp = esc_html(p.get("yupoo", "") or "")
    emoji = TYPE_EMOJI.get(typ_raw.upper(), "🏷️")
    try:
        price = int(round(float(p.get("price_jpy")))) + PRICE_MARKUP
    except (TypeError, ValueError):
        price = None
    price_txt = f"¥{price:,}" if price else "—"

    # CONTENTS の購入リンク行
    content_rows = ""
    if ob:
        content_rows += f"""<div class="pd-content-row"><span class="pd-content-icon">🔎</span><div><div><a href="{ob}" target="_blank" rel="nofollow noopener">Oopbuy参考リンク（価格比較用）</a></div><div class="pd-content-sub">単品だと送料割高 — 当店はセラー直仕入れで送料を圧縮</div></div></div>"""
    if wd:
        content_rows += f"""<div class="pd-content-row"><span class="pd-content-icon">🔗</span><div><div><a href="{wd}" target="_blank" rel="nofollow noopener">工場直売リンク（Weidian）</a></div><div class="pd-content-sub">仕入れ元の商品ページ</div></div></div>"""
    content_rows += """<div class="pd-content-row"><span class="pd-content-icon">💬</span><div><div>限定Discordコミュニティ招待</div><div class="pd-content-sub">情報共有 · 質問対応 · 商品検索BOT提供</div></div></div>"""

    # Yupoo 誘導 CTA（目立たせる。全画像は載せきれないため実物確認はこちらへ）
    yupoo_cta = ""
    if yp:
        yupoo_cta = f"""<a class="pd-yupoo" href="{yp}" target="_blank" rel="nofollow noopener">
<div class="pd-yupoo-top"><span class="pd-yupoo-ico">📸</span><div class="pd-yupoo-ttl">実物の<b>品質確認画像</b>をすべて見る</div></div>
<div class="pd-yupoo-sub">掲載しきれない大量の実物写真をYupooで公開中。購入前に縫製・素材・カラーをじっくりチェックできます。</div>
<span class="pd-yupoo-btn">▶ Yupooで全画像を見る</span>
</a>"""

    return PD_CSS + f"""<div class="pd-wrap">
<div class="pd-hero">
<div class="pd-hero-tag"><span class="pd-hero-dot"></span>SELLER · ONLINE</div>
<div class="pd-hero-title"><span>1:1 {brand}</span><br>{title}</div>
<div class="pd-hero-sub">// セラー: {seller} · 直売リンク + 品質確認画像</div>
<div class="pd-badges">
<span class="pd-badge">✓ 1:1 クオリティ</span> <span class="pd-badge">✓ {typ}</span> <span class="pd-badge">✓ 品質確認画像あり</span>
</div>
</div>
{yupoo_cta}
<div class="pd-label"><span class="pd-label-accent">//</span> PRODUCT INFO</div>
<div class="pd-stats">
<div class="pd-stat"><div class="pd-stat-num">{price_txt}</div><div class="pd-stat-label">販売価格</div></div>
<div class="pd-stat"><div class="pd-stat-num">{emoji}</div><div class="pd-stat-label">{typ}</div></div>
<div class="pd-stat"><div class="pd-stat-num" style="font-size:13px">{brand}</div><div class="pd-stat-label">ブランド</div></div>
</div>
<div class="pd-label"><span class="pd-label-accent">//</span> CATEGORY</div>
<div class="pd-cat-grid">
<div class="pd-cat-tag"><span>{emoji}</span>{typ}</div>
</div>
<div class="pd-label"><span class="pd-label-accent">//</span> PRICE</div>
<div class="pd-price-card">
<div class="pd-price-main">{price_txt} <span style="font-size:12px;color:#a8a29e">(税込)</span></div>
<div class="pd-price-note">
<strong style="color:#fbbf24">✓ 仕入れ手数料は たったの ¥500 のみ</strong><br>
中間マージンを極限までカット。余計な代行マージンは乗せません。<br><br>
<strong style="color:#fbbf24">✓ セラー直接仕入れで送料を大幅節約</strong><br>
セラーから直接発送することで送料を大きく圧縮。
</div>
</div>
<div class="pd-label"><span class="pd-label-accent">//</span> CONTENTS</div>
<div class="pd-contents">
{content_rows}
</div>
<div class="pd-label"><span class="pd-label-accent">//</span> AFTER PURCHASE</div>
<div class="pd-steps">
<div class="pd-step"><div class="pd-step-num">01</div><div class="pd-step-text">決済完了後、運営者はセラーと連絡を取り、買い付けを行います</div></div>
<div class="pd-step"><div class="pd-step-num">02</div><div class="pd-step-text">買い付け終了後、順次発送を行います</div></div>
<div class="pd-step"><div class="pd-step-num">03</div><div class="pd-step-text">商品が発送され次第、追跡番号を提供します</div></div>
</div>
<div class="pd-label"><span class="pd-label-accent">//</span> IF UNAVAILABLE</div>
<div class="pd-info">
<div class="pd-info-top"><span class="pd-info-ico">⚠️</span><div class="pd-info-ttl">買い付けができなかった場合</div></div>
<div class="pd-info-item"><span class="pd-info-dot">—</span><div>在庫不足などでセラーからの買い付けができなかった場合は、<strong>即時に全額返金</strong>いたします。</div></div>
<div class="pd-info-item"><span class="pd-info-dot">—</span><div>複数商品をご注文の場合は、<strong>メールにてご連絡</strong>し、一部返金・代替などの対応について確認を取らせていただきます。</div></div>
</div>
<div class="pd-label"><span class="pd-label-accent">//</span> SHIPPING PROTECTION</div>
<div class="pd-guard">
<div class="pd-guard-top"><span class="pd-guard-ico">🛡️</span><div class="pd-guard-ttl">配送保証（<b>オプション</b>）</div></div>
<div class="pd-guard-sub">ご注文時に「保証あり」を選択いただくと、配送中のあらゆるトラブルによる損失を全額補償します。商品代金の10%でご利用いただけます。</div>
<div class="pd-guard-item"><span class="pd-guard-check">✓</span><div><strong>税関による押収・没収</strong>に対応 — 差し止め・破棄された場合も全額補償</div></div>
<div class="pd-guard-item"><span class="pd-guard-check">✓</span><div><strong>輸送中の紛失・破損</strong>をカバー</div></div>
<div class="pd-guard-item"><span class="pd-guard-check">✓</span><div>補償は<strong>再発送 または 全額返金</strong>でご対応</div></div>
<div class="pd-guard-item"><span class="pd-guard-check">✓</span><div>安心してお受け取りいただくための任意オプションです</div></div>
<div class="pd-guard-sub" style="margin-top:12px;margin-bottom:0">※ 税関による押収の場合、補償には<strong style="color:#34d399">押収通知書など押収を証明する書類のご提出</strong>が必要です。</div>
</div>
<div class="pd-label"><span class="pd-label-accent">//</span> NOTICE</div>
<div class="pd-caution">
<div class="pd-caution-item"><span class="pd-caution-dash">—</span><strong>購入後のキャンセル・返金はできません</strong></div>
<div class="pd-caution-item"><span class="pd-caution-dash">—</span>提供内容はセラーにより随時アップデートされます</div>
<div class="pd-caution-item"><span class="pd-caution-dash">—</span>在庫や価格は外部要因の影響を受けることをご確認ください</div>
</div>
</div>"""

def _blank():
    return {c: "" for c in COLUMNS}

def _insurance_rows(vrows, price, n_opts):
    """バリアント行(保証なし)に配送保証オプションを付与し、保証あり複製行を返す。

    2倍して上限超になる商品は付与せず []（呼び出し側で保証なしのまま）。
    """
    if not vrows or len(vrows) * 2 > INS_MAX_VARIANTS:
        return []
    ins_idx = n_opts + 1 if n_opts >= 1 else 1   # n_opts=0(One Size)はOption1を保証に置換
    ins_price = price + int(round(price * INS_RATE))
    yes_rows = []
    for vr in vrows:
        vr[f"Option{ins_idx} Name"] = INS_NAME
        vr[f"Option{ins_idx} Value"] = INS_NO
        yr = dict(vr)                            # 「保証あり」複製
        for f in _PRODUCT_FIELDS:                # 商品レベル列は先頭行のみ → 複製では空欄
            yr[f] = ""
        yr[f"Option{ins_idx} Value"] = INS_YES
        yr["Variant Price"] = ins_price
        base_sku = vr.get("Variant SKU") or ""
        yr["Variant SKU"] = (base_sku + "-INS") if base_sku else ""
        yes_rows.append(yr)
    return yes_rows


def to_rows(p, insurance=False):
    """1商品 → Shopify行リスト（色×サイズのバリアントを複数行で展開）。

    insurance=True で「配送保証(なし/あり)」を最後のオプションとして付与。
    保証あり＝全体額×(1+INS_RATE)。2倍で上限超の商品は保証なしのまま。
    """
    price_jpy = p.get("price_jpy")
    if not price_jpy:                      # 価格欠損は除外
        return []
    try:
        price = int(round(float(price_jpy))) + PRICE_MARKUP
    except (TypeError, ValueError):
        return []

    img = p.get("image")
    img = img if img and img != "null" else ""
    item_id = get_item_id(p)
    handle = make_handle(p)
    # SKU基底はhandle（itemIDを内包しつつ商品間で必ず一意。共有listingは連番付与済み）
    sku_base = handle
    title = build_title(p)
    body = build_body(p)
    tags = ", ".join([t for t in [p.get("brand"), p.get("type"), p.get("seller"),
                      p.get("batch") if p.get("batch") not in (None, "None") else None] if t])

    def product_fields(r):
        r["Title"] = title
        r["Body (HTML)"] = body
        r["Vendor"] = p.get("brand", "")
        r["Type"] = p.get("type", "")
        r["Tags"] = tags
        r["Published"] = "TRUE"
        r["Status"] = "active"
        r["Metafield: custom.weidian_url [single_line_text_field]"] = p.get("purchase", "")
        r["Metafield: custom.oopbuy_url [single_line_text_field]"] = oopbuy.buy_link(p)
        r["Metafield: custom.yupoo_url [single_line_text_field]"] = p.get("yupoo", "")

    skus = p.get("skus") or []
    colors = p.get("colors") or []
    color_img = {c["name"]: c.get("img", "") for c in colors if c.get("name")}
    vrows, grows = [], []                  # バリアント行 / ギャラリー画像行
    n_opts = 0                             # 実オプション次元数(0=OneSize,1,2)

    if skus:
        distinct_colors = {s.get("color") for s in skus if s.get("color")}
        has_color = len(distinct_colors) > 1     # 単色(カラーウェイ)は色オプション無し
        has_size = any(s.get("size") for s in skus)
        n_opts = (1 if has_color else 0) + (1 if has_size else 0)
        for vi, s in enumerate(skus):
            r = _blank()
            r["Handle"] = handle
            if vi == 0:
                product_fields(r)
            oi = 1
            if has_color:
                r[f"Option{oi} Name"] = "カラー"; r[f"Option{oi} Value"] = s.get("color") or "ー"; oi += 1
            if has_size:
                r[f"Option{oi} Name"] = "サイズ"; r[f"Option{oi} Value"] = s.get("size") or "ー"; oi += 1
            if oi == 1:
                r["Option1 Name"] = "Title"; r["Option1 Value"] = "Default Title"
            stock = s.get("stock") or 0
            r["Variant SKU"] = f"{sku_base}-{vi}"
            r["Variant Inventory Tracker"] = "shopify"
            r["Variant Inventory Qty"] = str(stock)
            r["Variant Inventory Policy"] = "deny"      # 在庫管理する（0で売り切れ）
            r["Variant Fulfillment Service"] = "manual"
            r["Variant Price"] = price
            r["Variant Requires Shipping"] = "TRUE"
            r["Variant Taxable"] = "TRUE"
            if vi == 0 and img:
                r["Image Src"] = img; r["Image Position"] = "1"; r["Image Alt Text"] = title
            vimg = color_img.get(s.get("color"), "")
            if vimg:
                r["Variant Image"] = vimg
            vrows.append(r)
        # 色画像をギャラリーに追加（Variant Image 解決用）
        pos = 2
        seen = {img}
        for c in colors:
            ci = c.get("img", "")
            if ci and ci not in seen:
                seen.add(ci)
                r = _blank(); r["Handle"] = handle
                r["Image Src"] = ci; r["Image Position"] = str(pos); pos += 1
                grows.append(r)
    else:
        # サイズ未取得 → One Size 単一バリアント
        r = _blank(); r["Handle"] = handle
        product_fields(r)
        r["Option1 Name"] = "Title"; r["Option1 Value"] = "Default Title"
        r["Variant SKU"] = f"{sku_base}-0"
        r["Variant Inventory Qty"] = "0"
        r["Variant Inventory Policy"] = "continue"   # 在庫不明なので販売可
        r["Variant Fulfillment Service"] = "manual"
        r["Variant Price"] = price
        r["Variant Requires Shipping"] = "TRUE"; r["Variant Taxable"] = "TRUE"
        if img:
            r["Image Src"] = img; r["Image Position"] = "1"; r["Image Alt Text"] = title
        vrows.append(r)

    ins_rows = _insurance_rows(vrows, price, n_opts) if insurance else []
    return vrows + ins_rows + grows

def _safe_filename(name):
    """ブランド名を安全なファイル名に変換。"""
    name = (name or "").strip() or "_no_brand"
    name = re.sub(r'[\\/:*?"<>|]', "_", name)      # Windows禁止文字
    name = re.sub(r"\s+", "_", name).strip("._")
    return (name or "_no_brand")[:80]


def _write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seller", help="特定sellerのみ出力")
    ap.add_argument("--brand", help="特定brandのみ出力")
    ap.add_argument("-o", "--out", default="shopify_all.csv")
    ap.add_argument("--limit", type=int, help="最大件数(動作確認用)")
    ap.add_argument("--split-by-brand", metavar="DIR",
                    help="ブランドごとに別CSVを DIR 配下へ1パスで書き出す")
    ap.add_argument("--max-products", type=int, default=0, metavar="N",
                    help="1ファイルあたり商品数の上限。超過ブランドは _part2.. に分割（0=無制限）")
    ap.add_argument("--insurance", action="store_true",
                    help="配送保証(なし/あり)オプションを付与。あり＝全体額+10%")
    args = ap.parse_args()

    data = json.loads((ROOT / "products.json").read_text(encoding="utf-8"))
    products = data["products"]
    if args.seller:
        products = [p for p in products if p.get("seller") == args.seller]
    if args.brand:
        products = [p for p in products if p.get("brand") == args.brand]

    if args.split_by_brand:
        from collections import OrderedDict
        outdir = ROOT / args.split_by_brand
        outdir.mkdir(parents=True, exist_ok=True)
        groups = OrderedDict()      # brand -> [product_rows, ...]（商品単位の行グループ）
        skipped = 0
        ins_skipped = 0
        for p in products:
            rs = to_rows(p, insurance=args.insurance)
            if not rs:
                skipped += 1
                continue
            if args.insurance and not any(r.get("Option1 Value") == INS_YES
                                          or r.get("Option2 Value") == INS_YES
                                          or r.get("Option3 Value") == INS_YES for r in rs):
                ins_skipped += 1
            brand = (p.get("brand") or "").strip() or "(空)"
            groups.setdefault(brand, []).append(rs)

        cap = args.max_products if args.max_products and args.max_products > 0 else None
        used = {}                   # 同名ファイル衝突回避（Prada/PRADA等）
        summary = []
        nfiles = 0
        for brand, prod_groups in groups.items():
            base = _safe_filename(brand)
            if base.lower() in used:
                used[base.lower()] += 1
                base = f"{base}_{used[base.lower()]}"
            else:
                used[base.lower()] = 0
            # 商品数上限でパート分割
            chunks = ([prod_groups] if not cap
                      else [prod_groups[i:i+cap] for i in range(0, len(prod_groups), cap)])
            multi = len(chunks) > 1
            for ci, chunk in enumerate(chunks, 1):
                rows = [r for pg in chunk for r in pg]
                name = f"{base}_part{ci}.csv" if multi else f"{base}.csv"
                _write_csv(outdir / name, rows)
                summary.append((brand, len(chunk), len(rows), name))
                nfiles += 1
        summary.sort(key=lambda x: -x[1])
        print(f"ブランド別CSV: {nfiles}ファイル / {len(groups)}ブランド → {outdir}"
              f"  (除外(価格欠損): {skipped}件)")
        if args.insurance:
            print(f"  配送保証: 付与あり / 上限超でスキップ: {ins_skipped}商品")
        for brand, nprod, nrows, name in summary:
            print(f"  {nprod:6d}商品 / {nrows:7d}行  {name}")
        return

    rows, skipped, nprod, ins_skipped = [], 0, 0, 0
    for p in products:
        if args.limit and nprod >= args.limit:
            break
        rs = to_rows(p, insurance=args.insurance)
        if not rs:
            skipped += 1
        else:
            if args.insurance and not any(r.get("Option1 Value") == INS_YES
                                          or r.get("Option2 Value") == INS_YES
                                          or r.get("Option3 Value") == INS_YES for r in rs):
                ins_skipped += 1
            rows.extend(rs)
            nprod += 1

    out = ROOT / args.out
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)

    print(f"商品: {nprod}件  出力行: {len(rows)}行（バリアント含む）  除外(価格欠損): {skipped}件")
    if args.insurance:
        print(f"配送保証: 付与あり / 上限超でスキップ: {ins_skipped}商品")
    print(f"→ {out}")
    if rows:
        print("\n--- サンプル(先頭12行) ---")
        for r in rows[:12]:
            opt = " / ".join([v for v in [r['Option1 Value'], r['Option2 Value'],
                                          r['Option3 Value']] if v])
            inv = r['Variant Inventory Qty']
            print(f"  {(r['Title'] or '〃')[:28]:28} [{opt:24}] 在庫{inv:>4}  ¥{r['Variant Price']}")

if __name__ == "__main__":
    main()
