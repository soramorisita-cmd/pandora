#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""merge_uufinds.py — uufinds の商品を products.json に統合する（コスパモード用）

既存の Yupoo 商品（品質モード）はそのまま残し、uufinds 分を追記する。
何度実行しても二重追加にならない（source=="uufinds" を入れ替える）。

フィールドは build_static.py の設計に合わせる:
  pid   → products/<pid>.html のファイル名（product_uid が yupoo 無しのとき参照）
  qc    → QCボタンのURL（qc_link が yupoo 無しのとき参照、ラベルは "UUFinds"）
  yupoo → 付けない

使い方:
  python merge_uufinds.py              # 統合して products.json を書き換え
  python merge_uufinds.py --dry-run    # 書き換えずに結果だけ表示
"""
import argparse, datetime, io, json, os, re, sys
from collections import Counter
from urllib.parse import quote

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "uufinds"))
import normalize as N

SELLER  = "uufinds"      # 既存のセラー絞り込みがそのままモード切替になる
MIN_CNY = 5.0            # これ未満は出品者の仮価格なので除外

SRC_URL = {
    "weidian": "https://weidian.com/item.html?itemID=%s",
    "taobao":  "https://item.taobao.com/item.htm?id=%s",
    "tmall":   "https://detail.tmall.com/item.htm?id=%s",
    "alibaba": "https://detail.1688.com/offer/%s.html",
}

# 自前の24分類 → 既存サイトの19 type
BASE = {
    "スニーカー":"SNEAKERS", "フーディ/スウェット":"HOODIES", "ジャケット/コート":"JACKETS",
    "Tシャツ/シャツ":"T-SHIRTS", "パンツ":"PANTS", "バッグ":"BAGS", "財布/小物":"WALLETS",
    "ベルト":"BELTS", "帽子":"HATS", "靴下":"SOCKS", "アクセサリー":"ACCESSORIES",
    "サングラス/眼鏡":"ACCESSORIES", "スカーフ/手袋":"ACCESSORIES", "時計":"JEWELRY",
    "セットアップ":"TOPS", "下着":"Other", "スカート/ワンピース":"Other",
    "スマホアクセサリ":"Other", "電子機器":"Other", "フィギュア/玩具":"Other",
    "トレカ/コレクション":"Other", "スポーツ用品":"Other", "香水/美容":"Other",
    "日用品/雑貨":"Other",
}
# 既存サイトの細かい type を日本語タイトルから拾い直す
REFINE = [
    ("PANTS",       "JEANS",       ("ジーンズ", "デニム")),
    ("PANTS",       "SHORTS",      ("ショートパンツ", "ショーツ", "半ズボン", "ハーフパンツ")),
    ("T-SHIRTS",    "SHIRTS",      ("ワイシャツ", "シャツ")),
    ("HOODIES",     "SWEATERS",    ("セーター", "ニット", "カーディガン")),
    ("WALLETS",     "CARDHOLDERS", ("カードケース", "カードホルダー", "パスケース")),
    ("ACCESSORIES", "JEWELRY",     ("ネックレス", "リング", "指輪", "ブレスレット", "イヤリング", "ピアス")),
]
MODEL = re.compile(r"\b([A-Z]{1,3}[0-9]{3,6}(?:-[0-9]{2,4})?)\b")


# 中身が無いタイトル（4文字未満、記号と数字だけ）は商品として使えないので落とす
JUNK = re.compile(r"^[\d\W_]+$")


# タイトルから性別を拾う。既存データの gender 語彙（MEN / WOMEN / UNISEX）に合わせる。
# 既存サイトには性別フィルタ（ALL / ♀ / ♂ / U）があり、入れておくとそのまま効く。
RE_W = re.compile(r"(レディース|ウィメンズ|women|woman|female|girls?|婦人)", re.I)
RE_M = re.compile(r"(メンズ|men|man|male|boys?|紳士)", re.I)
RE_U = re.compile(r"(ユニセックス|unisex)", re.I)


def detect_gender(*texts):
    s = " ".join(t for t in texts if t)
    if RE_U.search(s):
        return "UNISEX"
    w, m = bool(RE_W.search(s)), bool(RE_M.search(s))
    if w and m:
        return "UNISEX"       # 男女どちらも書いてあるものは兼用として扱う
    if w:
        return "WOMEN"
    if m:
        return "MEN"
    return None


def is_junk_title(t):
    t = (t or "").strip()
    return len(t) < 4 or bool(JUNK.match(t))


def brand_canon_map(existing):
    """既存データのブランド表記を正とする対応表を作る。

    自前の推論は "Nike" を返すが既存データは "NIKE"。表記がずれると slugify 後に
    同じブランドページを上書きし合い、絞り込みにも二重に出てしまう。
    """
    m = {}
    for p in existing:
        b = (p.get("brand") or "").strip()
        if b:
            m.setdefault(b.lower(), b)
    return m


def brand_patterns(existing):
    """既存カタログのブランド名を、単語境界付きの正規表現にして返す。

    なぜ単語境界が必要か: 単純な部分一致だと "Full-Face UV Protection Mask" が
    ブランド "Protect" に当たってしまう（実測で86件の誤検出）。
    逆に境界付きなら "Mertra Heavyweight Sweatpants" のような実名は拾える。

    3文字以下のブランド（Ate, HUF, OVO, NBA, UGG など）は英単語や略語と
    衝突しやすいので対象外にする。それらは normalize.py 側の判定に任せる。

    長い名前から先に照合する（"Fear of God" を "God" より先に当てる）。
    """
    pats = []
    for name in sorted({(p.get("brand") or "").strip() for p in existing}):
        if not name or name == "Other":
            continue
        if len(re.sub(r"[^A-Za-z0-9]", "", name)) < 4:
            continue
        parts = [re.escape(t) for t in re.split(r"[^A-Za-z0-9]+", name) if t]
        if not parts:
            continue
        # 区切りは空白・ハイフン・無しのいずれでもよい（"OffWhite" も "Off-White" も）
        body = r"[^A-Za-z0-9]{0,2}".join(parts)
        pats.append((name, re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", re.I)))
    pats.sort(key=lambda t: -len(t[0]))
    return pats


def site_type(cat_ja, title_ja):
    t = BASE.get(cat_ja, "Other")
    for frm, to, kws in REFINE:
        if t == frm and any(k in title_ja for k in kws):
            if to == "SHIRTS" and "Tシャツ" in title_ja:
                continue
            return to
    return t


def build(existing, keep_unbranded=False):
    """uufinds の生データから、既存スキーマに沿ったレコード列を作る。"""
    canon = brand_canon_map(existing)
    bpats = brand_patterns(existing)
    seen = set()
    for x in existing:
        for k in ("purchase", "kakobuy"):
            if x.get(k):
                seen.add(x[k])

    src_path = os.path.join(ROOT, "uufinds", "uufinds_popular.json")
    uu = json.load(io.open(src_path, encoding="utf-8"))
    print("uufinds 生データ        : %s 件" % format(len(uu), ","))

    out, drop, rescued = [], Counter(), Counter()
    for rid, x in uu.items():
        cny = x.get("price")
        if not isinstance(cny, (int, float)):       drop["価格なし"] += 1;   continue
        if cny < MIN_CNY or x.get("price_suspect"): drop["仮価格"] += 1;     continue
        img = x.get("majorImg")
        if not img or len(img) < 5:                 drop["画像なし"] += 1;   continue
        ch  = x.get("channel"); spu = str(x.get("spuNo") or "")
        if ch not in SRC_URL or not spu:            drop["仕入先不明"] += 1; continue
        if not (x.get("qcImgQuantity") or 0):       drop["QC写真なし"] += 1; continue

        raw = x.get("subject") or ""
        ja, _, _ = N.translate(raw)
        ja = (ja or raw).strip()
        if not ja:                                  drop["タイトルなし"] += 1; continue
        if is_junk_title(ja):                       drop["中身のないタイトル"] += 1; continue

        src = SRC_URL[ch] % spu
        if src in seen:                             drop["既存と重複"] += 1;  continue
        seen.add(src)

        brand, _ = N.brand_of(raw)
        if brand:
            brand = canon.get(brand.lower(), brand)   # 既存の表記に合わせる
        else:
            # normalize.py が拾えなかったものを、既存ブランド名の単語境界照合で救う
            for name, rx in bpats:
                if rx.search(raw):
                    brand = name
                    rescued[name] += 1
                    break
        if not brand:
            # uufinds の人気順フィードは1688の汎用卸売品が大半で、
            # ブランド名を持たない（スマホケース、ボクサーパンツ、マウスなど）。
            # ブランドで探せない商品はレプリカカタログでは機能しないので外す。
            drop["ブランドなし（汎用卸売品）"] += 1
            if not keep_unbranded:
                continue
            brand = "Other"
        rec = {
            "pid":       rid,                       # products/<pid>.html
            "seller":    SELLER,
            "brand":     brand or "Other",
            "type":      site_type(N.classify(raw), ja),
            "title":     ja[:120],
            "qc":        "https://www.uufinds.com/goodItemDetail/qc/%s?spuNo=%s&channel=%s" % (rid, spu, ch),
            "purchase":  src,
            "kakobuy":   "https://www.kakobuy.com/item/details?url=%s&affcode=%s" % (quote(src, safe=""), N.AFFCODE),
            "image":     img,
            "price_cny": round(float(cny), 2),
            "price_jpy": int(round(float(cny) * N.RATE)),
            "qc_photos": int(x.get("qcImgQuantity") or 0),
            "source":    SELLER,
        }
        m = MODEL.search(raw)
        if m:
            rec["model"] = m.group(1)
        g = detect_gender(ja, raw)
        if g:
            rec["gender"] = g
        out.append(rec)

    out.sort(key=lambda r: -r["qc_photos"])
    print("\n除外内訳:")
    for k, v in drop.most_common():
        print("   %-22s %s 件" % (k, format(v, ",")))
    if rescued:
        print("")
        print("単語境界照合で救出したブランド: %s 件 / %d ブランド"
              % (format(sum(rescued.values()), ","), len(rescued)))
        for k, v in rescued.most_common(12):
            print("   %-22s %s 件" % (k, v))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="products.json を書き換えない")
    ap.add_argument("--keep-unbranded", action="store_true",
                    help="ブランド名を特定できない汎用卸売品も残す"
                         "（既定では除外。1688の汎用品が大半のため）")
    args = ap.parse_args()

    path = os.path.join(ROOT, "products.json")
    doc  = json.load(io.open(path, encoding="utf-8"))
    all_ = doc["products"]

    # 再実行時は前回の uufinds 分を除いてから作り直す
    keep = [p for p in all_ if p.get("source") != SELLER]
    if len(keep) != len(all_):
        print("前回の uufinds 分 %s 件を入れ替えます" % format(len(all_) - len(keep), ","))
    print("既存（Yupoo/品質モード）: %s 件" % format(len(keep), ","))

    added  = build(keep, keep_unbranded=args.keep_unbranded)
    merged = keep + added
    print("\n追加（uufinds/コスパモード）: %s 件" % format(len(added), ","))
    print("統合後: %s 件" % format(len(merged), ","))

    # ID の衝突がないことを確かめる（products/<uid>.html が上書きされないように）
    yids = set()
    for p in keep:
        m = re.search(r"/albums/(\d+)", p.get("yupoo") or "")
        if m:
            yids.add(m.group(1))
    clash = yids & {p["pid"] for p in added}
    print("pid と Yupoo album_id の衝突: %d 件" % len(clash))
    if clash:
        print("  ★衝突があるため中止します:", list(clash)[:5])
        return 1

    jp = sorted(p["price_jpy"] for p in merged if isinstance(p.get("price_jpy"), (int, float)))
    print("\n価格分布（円）: 10%%=%s / 中央=%s / 75%%=%s" %
          (format(jp[len(jp)//10], ","), format(jp[len(jp)//2], ","), format(jp[len(jp)*3//4], ",")))
    print("2,000円以下: %s 件 (%.1f%%)" %
          (format(sum(1 for v in jp if v <= 2000), ","), 100*sum(1 for v in jp if v <= 2000)/len(jp)))

    if args.dry_run:
        print("\n--dry-run なので書き換えませんでした")
        return 0

    doc["products"] = merged
    doc["count"]    = len(merged)
    doc["updated"]  = datetime.datetime.now().replace(microsecond=0).isoformat()
    doc["sources"]  = {"yupoo": len(keep), "uufinds": len(added)}
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    print("\n書き込み: products.json  %.1f MB" % (os.path.getsize(path)/1048576))
    return 0


if __name__ == "__main__":
    sys.exit(main())
