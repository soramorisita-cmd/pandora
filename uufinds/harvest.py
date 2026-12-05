#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UUFinds ハーベスタ — ホーム画面 Popular の商品を取得する

実測に基づく設計（2026-12-05）:
  * ホーム画面の Popular は rankType=POPULAR（RankTypeEnum から静的に拾った6値には
    無かった7番目の値。/navigation/list の link が
    "/imageSearchList?rankType=POPULAR&from=home" だったことで判明）
  * POPULAR は minPrice/maxPrice と channel を受け付ける（RECOMMEND は全無視なので使わない）
  * 1クエリ オフセット200件で打ち切り。ログインしても変わらない
  * スライス（channel × 価格帯）を変えると枠がリセットされる → 掛け算で稼ぐ
  * pageSize 上限100。pageNo が正（pageNum は無視される）
  * minPrice/maxPrice はページ1にしか効かない → 取得後にローカル再フィルタ
  * currency: CNY で元の中国国内価格。JPY は非対応
  * POPULAR では saleVolume が常に0。人気度の指標は qcImgQuantity を使う
  * 認証トークンは深度上限を変えないため使わない（アカウント単位の日次カウンタを避ける）
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request

sys.stdout.reconfigure(encoding="utf-8")

OUTDIR = "C:/Users/soram/uufinds"
OUT    = OUTDIR + "/uufinds_popular.json"
STATE  = OUTDIR + "/harvest_state.json"

API       = "https://api.uufinds.com/goods"
SLEEP     = 0.8
PAGE_SIZE = 100
PAGES     = (1, 2)      # オフセット200で止まるので2ページまで
TIMEOUT   = 30
RETRIES   = 2

RANK      = "POPULAR"
EXTRA     = {"from": "home"}            # ナビのリンクに付いていたパラメータ
CHANNELS  = ["weidian", "taobao", "tmall", "alibaba"]

REQUIRE_QC   = True     # qcImgQuantity>0 = 実際に発注された証拠
STRICT_BAND  = True     # ページ2の価格フィルタ漏れを捨てる
SUSPECT_CNY  = 5.0      # これ未満は Weidian の仮価格の疑い（捨てずに印を付ける）

# CNY価格帯。安価帯を細かく刻む
BANDS = [
    (0, 3), (3, 5), (5, 7), (7, 9), (9, 12), (12, 15), (15, 18), (18, 21),
    (21, 25), (25, 30), (30, 35), (35, 40), (40, 50), (50, 60), (60, 75),
    (75, 90), (90, 110), (110, 130), (130, 160), (160, 200), (200, 250),
    (250, 300), (300, 400), (400, 600), (600, 1000),
]

HEADERS = {
    "X-Client-Type": "web",
    "lang": "en",
    "currency": "CNY",
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
}

KEEP = ("id", "spuNo", "channel", "sourceLink", "subject", "majorImg",
        "price", "currencyCode", "qcImgQuantity", "qcImgAlbumQuantity",
        "qcVideoQuantity", "saleVolume", "searchVolume", "shopName",
        "shopId", "createTime", "listing")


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


def fetch(params):
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=HEADERS)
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
        return [], str(d.get("message"))[:70]
    return (d.get("result") or {}).get("records") or [], None


def main():
    os.makedirs(OUTDIR, exist_ok=True)
    store = load(OUT, {})
    done  = set(load(STATE, []))

    slices = [(ch, lo, hi) for ch in CHANNELS for lo, hi in BANDS]
    total  = len(slices)
    t0, added = time.time(), 0

    print("rankType=%s  /  %d スライス  /  最大 %d リクエスト  /  推定 %.1f 分"
          % (RANK, total, total * len(PAGES), total * (len(PAGES) + 1) * SLEEP / 60))
    print("既存 %d 件 / 完了済みスライス %d\n" % (len(store), len(done)))

    for n, (ch, lo, hi) in enumerate(slices, 1):
        key = "%s|%s|%s-%s" % (RANK, ch, lo, hi)
        if key in done:
            continue

        kept = seen = 0
        err = None
        for page in PAGES:
            p = dict(EXTRA)
            p.update({"rankType": RANK, "channel": ch,
                      "minPrice": lo, "maxPrice": hi,
                      "pageNo": page, "pageSize": PAGE_SIZE})
            recs, err = fetch(p)
            if err:
                break
            seen += len(recs)
            for x in recs:
                if not x.get("listing"):
                    continue
                pr = x.get("price")
                if not isinstance(pr, (int, float)):
                    continue
                if STRICT_BAND and not (lo <= pr <= hi):
                    continue
                if REQUIRE_QC and not (x.get("qcImgQuantity") or 0) > 0:
                    continue
                rid = x.get("id")
                if not rid or rid in store:
                    continue
                rec = {k: x.get(k) for k in KEEP}
                # Weidian の仮価格（例: Supreme のフーディが 1.0 CNY）に印を付ける
                rec["price_suspect"] = pr < SUSPECT_CNY
                store[rid] = rec
                kept += 1
            if len(recs) < PAGE_SIZE:
                break
            time.sleep(SLEEP)

        added += kept
        done.add(key)
        save(OUT, store)
        save(STATE, sorted(done))
        print("[%3d/%d] %-8s %4s-%-4s  取得%3d → 採用%3d  累計%6d  %s"
              % (n, total, ch, lo, hi, seen, kept, len(store),
                 ("BLOCKED " + err) if err else ""))
        time.sleep(SLEEP)

    print("\n=== 完了 %.1f 分 / 今回 +%d 件 / 総計 %d 件 ===" % ((time.time()-t0)/60, added, len(store)))
    print("出力: %s" % OUT)

    ch_cnt, qc_sum, pr, susp = {}, 0, [], 0
    for v in store.values():
        ch_cnt[v["channel"]] = ch_cnt.get(v["channel"], 0) + 1
        qc_sum += v.get("qcImgQuantity") or 0
        susp += bool(v.get("price_suspect"))
        if isinstance(v.get("price"), (int, float)):
            pr.append(v["price"])
    print("channel内訳:", ch_cnt)
    if pr:
        pr.sort()
        print("価格CNY: 最小%.2f 中央%.2f 最大%.2f" % (pr[0], pr[len(pr)//2], pr[-1]))
        print("QC写真 合計 %s 枚 / 1商品平均 %.0f 枚" % (format(qc_sum, ","), qc_sum/len(pr)))
    print("仮価格の疑い（%.0f CNY未満）: %d 件" % (SUSPECT_CNY, susp))


if __name__ == "__main__":
    main()
