#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UUFinds キーワード別ハーベスタ

実測に基づく設計（2026-12-05）:
  * カテゴリボタンは largeCategoryCode ではなく keyword を送っていた
    （categoryFrontId は送られるが結果に影響しない。付けても外しても同一結果）
  * keyword 指定時は オフセット200の壁が外れる。pageNo=50（オフセット4,900）まで到達確認
  * rankType=NEW + keyword は検索セッションに紐づき、pageSize を変えると
    "Search context changed or expired" で失敗する。POPULAR は状態を持たないので
    POPULAR を使う
  * keyword はタイトルにのみマッチする（100/100件がタイトルに語を含む）。
    タイトルにブランド名が無い商品は拾えない
  * minPrice/maxPrice は keyword と併用でき、ページ1では正確に効く
    （ページ2以降は漏れるので使わず、全件取ってローカルで絞る）
"""
import json, os, sys, time, urllib.parse, urllib.request

sys.stdout.reconfigure(encoding="utf-8")
BASE  = "C:/Users/soram/uufinds"
OUT   = BASE + "/uufinds_keyword.json"
STATE = BASE + "/harvest_kw_state.json"
API   = "https://api.uufinds.com/goods"

SLEEP      = 0.8
PAGE_SIZE  = 100
MAX_PAGES  = 10      # 1キーワードあたりの上限ページ数。増やせば件数は伸びる
TIMEOUT    = 30
RETRIES    = 2
REQUIRE_QC = True    # QC枚数0 = 誰も発注していない商品

# ブランド名。検索した語がそのままブランド列になる（タイトルに含まれることを検証する）
BRANDS = [
 "Nike", "Jordan", "Adidas", "Yeezy", "New Balance", "Asics", "Puma", "Vans",
 "Converse", "Crocs", "UGG", "Salomon", "Timberland", "Birkenstock",
 "Louis Vuitton", "Gucci", "Dior", "Prada", "Balenciaga", "Burberry", "Fendi",
 "Versace", "Celine", "Loewe", "Bottega", "Chanel", "Hermes", "Givenchy",
 "Saint Laurent", "Valentino", "Moncler", "Canada Goose", "Stone Island",
 "Arcteryx", "The North Face", "Patagonia", "Carhartt", "Supreme", "Off-White",
 "Stussy", "Bape", "Palm Angels", "Amiri", "Rhude", "Essentials", "Fear of God",
 "Trapstar", "Corteiz", "Denim Tears", "Hellstar", "Sp5der", "Gallery Dept",
 "Chrome Hearts", "Ralph Lauren", "Lacoste", "Tommy Hilfiger", "Calvin Klein",
 "Champion", "Rolex", "Cartier", "Van Cleef", "Casio", "Rick Owens", "Nocta",
 "Represent", "Thom Browne", "Loro Piana", "Zegna", "Gymshark", "Under Armour",
]

# カテゴリ語。ブランドが付かない商品を拾うための軸
CATEGORIES = [
 "Accessories", "Hoodie", "Sweatshirt", "Sweater", "T-Shirt", "Shirt", "Polo",
 "Jacket", "Coat", "Down Jacket", "Pants", "Jeans", "Shorts", "Sweatpants",
 "Sneakers", "Shoes", "Boots", "Sandals", "Bag", "Backpack", "Handbag",
 "Wallet", "Card Holder", "Belt", "Cap", "Hat", "Beanie", "Socks",
 "Underwear", "Watch", "Bracelet", "Necklace", "Ring", "Earrings",
 "Sunglasses", "Perfume", "Scarf", "Gloves", "Phone Case", "Jersey",
]

HEADERS = {
    "X-Client-Type": "web", "lang": "en", "currency": "CNY",
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
}

KEEP = ("id", "spuNo", "channel", "sourceLink", "subject", "majorImg",
        "price", "currencyCode", "qcImgQuantity", "qcImgAlbumQuantity",
        "qcVideoQuantity", "shopName", "shopId", "createTime", "listing")


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def fetch(kw, page):
    p = {"rankType": "POPULAR", "source": "web", "keyword": kw,
         "pageNo": page, "pageSize": PAGE_SIZE}
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(p), headers=HEADERS)
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
            break
        except Exception as e:
            if attempt == RETRIES:
                return [], "net: %s" % e
            time.sleep(2 * (attempt + 1))
    if not d.get("success"):
        return [], str(d.get("message"))[:60]
    return (d.get("result") or {}).get("records") or [], None


def main():
    os.makedirs(BASE, exist_ok=True)
    store = load(OUT, {})
    done  = set(load(STATE, []))

    jobs = [(kw, "brand") for kw in BRANDS] + [(kw, "category") for kw in CATEGORIES]
    total = len(jobs)
    t0, added = time.time(), 0

    print("キーワード %d 件 (ブランド%d / カテゴリ%d)" % (total, len(BRANDS), len(CATEGORIES)))
    print("1件あたり最大 %d ページ x %d 件 = 最大 %s 件" %
          (MAX_PAGES, PAGE_SIZE, format(MAX_PAGES*PAGE_SIZE, ",")))
    print("最大 %s リクエスト / 推定 %.0f 分" %
          (format(total*MAX_PAGES, ","), total*MAX_PAGES*SLEEP/60))
    print("既存 %s 件 / 完了済み %d キーワード\n" % (format(len(store), ","), len(done)))

    for n, (kw, kind) in enumerate(jobs, 1):
        if kw in done:
            continue
        low = kw.lower()
        kept = seen = 0
        err = None
        for page in range(1, MAX_PAGES + 1):
            recs, err = fetch(kw, page)
            if err:
                break
            seen += len(recs)
            for x in recs:
                if not x.get("listing"):
                    continue
                if REQUIRE_QC and not (x.get("qcImgQuantity") or 0) > 0:
                    continue
                rid = x.get("id")
                if not rid:
                    continue
                title_low = (x.get("subject") or "").lower()
                if rid in store:
                    # 既存レコードにブランドだけ追記する
                    if kind == "brand" and not store[rid].get("brand_kw") and low in title_low:
                        store[rid]["brand_kw"] = kw
                    continue
                rec = {k: x.get(k) for k in KEEP}
                rec["kw"] = kw
                # 検索語がタイトルに実際に含まれる場合のみブランドとして採用
                rec["brand_kw"] = kw if (kind == "brand" and low in title_low) else ""
                store[rid] = rec
                kept += 1
            if len(recs) < PAGE_SIZE:
                break
            time.sleep(SLEEP)

        added += kept
        done.add(kw)
        save(OUT, store)
        save(STATE, sorted(done))
        print("[%3d/%d] %-18s %-8s 取得%5d → 新規%4d  累計%7s  %s"
              % (n, total, kw, kind, seen, kept, format(len(store), ","),
                 ("STOP " + err) if err else ""))
        time.sleep(SLEEP)

    el = (time.time() - t0) / 60
    nb = sum(1 for v in store.values() if v.get("brand_kw"))
    print("\n=== 完了 %.1f 分 / 今回 +%s 件 / 総計 %s 件 ===" %
          (el, format(added, ","), format(len(store), ",")))
    print("ブランド確定: %s 件 (%.1f%%)" % (format(nb, ","), 100.0*nb/max(1, len(store))))
    print("出力: %s" % OUT)

    from collections import Counter
    bc = Counter(v["brand_kw"] for v in store.values() if v.get("brand_kw"))
    print("\nブランド上位20:")
    for k, c in bc.most_common(20):
        print("  %-18s %5d" % (k, c))


if __name__ == "__main__":
    main()
