#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
第2段階: 日本語化 + 円換算 + カテゴリ分類 + ブランド抽出 → スプレッドシート用CSV

方針（実測に基づく）:
  * タイトルは14,968件すべて英語（中国語は0件）なので英→日のみ
  * ブランドは「直接書かれている分」だけ採用。特徴語からの推論は +1.8% しか増えず
    誤判定も混ざるため、精度の高いパターンに限定する
  * カテゴリ分類は85%判定できるので、コスパタブの整理軸はブランドではなくカテゴリ
  * 人気度の指標は qcImgQuantity のみ（saleVolume は常に空）
"""
import csv, io, json, os, re, sys, urllib.parse
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
BASE = "C:/Users/soram/uufinds"

# ---- 設定 ----
# CNY→JPY。**3つ目のレート源**で、ここだけ手で書き換える運用になっている。
# merge_uufinds.py が price_jpy を作るときに使う（あちらでは N.RATE）。
# サイト本体は fx_rate.py が実レートを取る（取れなければ中止する）。ここは取らない。
# この値を変えると次の merge で uufinds 商品の円価格が動くので、
# 値上げ・値下げの判断を伴う。独断で変えないこと。
# 2026-12-08 時点: ここは 23.32 / 実レートは 24.09。
# 既存の全商品（yupoo 側も含む）の含意レート中央値も 23.32 で揃っている。
RATE    = 23.32
AFFCODE = "a235412"      # kakobuy のアフィリエイトコード。空ならリンクに付けない
MIN_QC  = 0       # QC枚数の下限。品質重視なら 10 や 100 に上げる
OUT_CSV = BASE + "/uufinds_sheet.csv"

NOISE = re.compile(
    r"\b(cross-?border|foreign trade|in stock|factory direct|wholesale|"
    r"original factory|new arrival|hot sale|dropshipping|source factory|"
    r"top version|pure original|top original|best version|god version|oem|"
    r"free shipping|same style|ins style|trendy brand|high[- ]quality|"
    r"european and american|spring and summer|autumn and winter|"
    r"spring and autumn|aliexpress|amazon)\b", re.I)

CATS = [
 ("スマホアクセサリ", r"iphone|airpods|phone ?case|screen protector|tempered glass|charger|charging|power bank|type-?c|magsafe|earbud"),
 ("電子機器",      r"earphone|headphone|headset|speaker|bluetooth|smart ?watch|camera|drone|keyboard|\bmouse\b|monitor|console|projector|\busb\b|flashlight|tripod"),
 ("フィギュア/玩具", r"bearbrick|be@rbrick|\bfigure|figurine|action fig|building block|lego|model kit|plush|\bdoll\b|squishy|stress relief|blind box|labubu|pop ?mart|gundam"),
 ("トレカ/コレクション", r"pok(e|é)mon|\bptcg\b|\btcg\b|booster|trading card|yu-?gi-?oh|one piece card"),
 ("スポーツ用品",   r"\bgolf\b|putter|racket|racquet|dumbbell|yoga mat|fishing|skateboard|\bski\b|snowboard|helmet"),
 ("スニーカー",    r"sneaker|shoes?\b|trainer|footwear|boots?\b|sandal|slipper|slide|loafer|dunk|air force|air max|air zoom|vomero|aj\d|jordan|samba|gazelle|campus|cortez|blazer|ultraboost|yeezy|runner|\baf1\b|high-?top|low-?top"),
 ("フーディ/スウェット", r"hoodie|hooded|sweatshirt|sweater|crewneck|pullover|cardigan|\bknit"),
 ("ジャケット/コート", r"jacket|\bcoat\b|parka|windbreaker|puffer|\bdown\b|bomber|trench"),
 ("Tシャツ/シャツ",  r"t-?shirt|\btees?\b|short[- ]?sleeve|\bshirts?\b|\bpolo\b|\bvest\b|jersey|tank top"),
 ("パンツ",       r"pants|trousers|jeans|denim|shorts|sweatpants|joggers|cargo|leggings"),
 ("バッグ",       r"\bbags?\b|backpack|handbag|tote|crossbody|shoulder bag|duffel|pouch|clutch|luggage|suitcase"),
 ("財布/小物",    r"wallet|card ?holder|card ?case|purse|key ?chain|keyring|cardholder|lanyard|shoehorn"),
 ("ベルト",       r"\bbelts?\b"),
 ("帽子",        r"\bcaps?\b|\bhats?\b|beanie|bucket hat|snapback|visor|headband"),
 ("靴下",        r"\bsocks?\b|stocking|tights"),
 ("下着",        r"underwear|boxer|\bbrief|panties|\bbra\b|thong|lingerie"),
 ("時計",        r"\bwatch|\bga-?\d{4}|casioak|submariner|daytona|datejust|nautilus|royal oak"),
 ("アクセサリー",  r"bracelet|necklace|\brings?\b|earring|pendant|jewel|\bchains?\b|brooch|anklet|cuff ?link|\bpatch\b|\bbadge\b"),
 ("サングラス/眼鏡", r"sunglass|glasses|eyewear|goggle"),
 ("香水/美容",    r"perfume|fragrance|cologne|eau de|lipstick|lip liner|cosmetic|skincare|shampoo|powder|\blash\b|curler|makeup|mascara|foundation"),
 ("スカーフ/手袋", r"scarf|scarves|glove|mitten|shawl|\btie\b|bow ?tie"),
 ("セットアップ",  r"\bsets?\b|\bsuits?\b|tracksuit|two-?piece"),
 ("スカート/ワンピース", r"skirt|\bdress\b|gown"),
 ("日用品/雑貨",  r"tumbler|\bmug\b|bottle|\bcups?\b|towel|blanket|pillow|\brug\b|carpet|umbrella|sticker|tattoo|lighter|storage|organizer|bedding|curtain|\bpens?\b|notebook|keyboard"),
]
CATS = [(nm, re.compile(p, re.I)) for nm, p in CATS]

BRAND_DIRECT = {
 "Nike":r"\bnike\b|\bnk\b", "Jordan":r"\bjordan\b|\baj[1-9]\b|jumpman", "Adidas":r"\badidas\b",
 "Yeezy":r"\byeezy\b", "Dior":r"\bdior\b", "Louis Vuitton":r"louis vuitton|\blv\b",
 "Gucci":r"\bgucci\b", "Balenciaga":r"balenciaga|\bblcg\b", "Supreme":r"\bsupreme\b",
 "Off-White":r"off-?white", "Stussy":r"\bst(u|ü)ssy\b",
 "Fear of God":r"fear of god|\bessentials?\b", "Calvin Klein":r"calvin klein",
 "Casio":r"\bcasio\b|g-?shock", "Lacoste":r"\blacoste\b", "Prada":r"\bprada\b",
 "Burberry":r"\bburberry\b", "Chrome Hearts":r"chrome hearts",
 "Moncler":r"\bmoncler\b", "The North Face":r"north face|\btnf\b", "Carhartt":r"\bcarhartt\b",
 "Ralph Lauren":r"ralph lauren|\bpolo ralph\b", "Tommy":r"tommy hilfiger",
 "Champion":r"\bchampion\b", "Vans":r"\bvans\b", "Converse":r"\bconverse\b",
 "New Balance":r"new balance|\bnb\d{3}\b", "Asics":r"\basics\b", "Puma":r"\bpuma\b",
 "Crocs":r"\bcrocs\b", "UGG":r"\bugg\b", "Canada Goose":r"canada goose",
 "Arc'teryx":r"arc'?teryx", "Stone Island":r"stone island", "Palm Angels":r"palm angels",
 "Amiri":r"\bamiri\b", "Rhude":r"\brhude\b", "Bape":r"\bbape\b|a bathing ape",
 "Hermes":r"herm(e|è)s", "Chanel":r"\bchanel\b", "Rolex":r"\brolex\b",
 "Cartier":r"\bcartier\b", "Van Cleef":r"van cleef", "Celine":r"c(e|é)line",
 "Fendi":r"\bfendi\b", "Versace":r"\bversace\b", "Loewe":r"\bloewe\b",
 "Bottega Veneta":r"bottega", "Saint Laurent":r"saint laurent|\bysl\b",
 "Givenchy":r"\bgivenchy\b", "Trapstar":r"\btrapstar\b", "Corteiz":r"\bcorteiz\b|\bcrtz\b",
 "Denim Tears":r"denim tears", "Hellstar":r"\bhellstar\b", "Sp5der":r"sp5der",
 "Gallery Dept":r"gallery dept", "Nocta":r"\bnocta\b",
 "Thom Browne":r"thom browne", "Zegna":r"\bzegna\b", "Loro Piana":r"loro piana",
 "Rick Owens":r"rick owens", "Needles":r"\bneedles\b", "Kapital":r"\bkapital\b",
}
# 精度が確認できた特徴語のみ（テストで誤判定が出たパターンは除外した）
BRAND_INFER = {
 "Nike":r"tech fleece|swoosh|air force ?1|\baf1\b|air max|air zoom|vomero|dunk low|dunk high",
 "Adidas":r"trefoil|three ?stripes?|\bsamba\b|\bgazelle\b|campus 00s|stan smith|ultraboost",
 "Prada":r"triangle (chest )?logo|saffiano|re-?nylon",
 "Gucci":r"double ?g|interlocking g|horsebit",
 "Louis Vuitton":r"monogram|damier|empreinte|pochette",
 "Dior":r"\boblique\b|\bb(22|23|27|30)\b|book tote",
 "Balenciaga":r"triple ?s|track ?3|speed trainer",
 "Burberry":r"nova check|vintage check",
 "Versace":r"\bmedusa\b|\bgreca\b",
 "Bape":r"shark (hoodie|head)|ape head|abc camo",
 "Van Cleef":r"four-?leaf clover|alhambra",
 "Rolex":r"submariner|daytona|datejust",
 "Casio":r"\bga-?2100\b|casioak",
 "The North Face":r"\bnuptse\b",
 "Canada Goose":r"expedition parka",
}
BRAND_DIRECT = {k: re.compile(v, re.I) for k, v in BRAND_DIRECT.items()}
BRAND_INFER  = {k: re.compile(v, re.I) for k, v in BRAND_INFER.items()}

# ---- 辞書の読み込み ----
terms = {k.lower(): v for k, v in
         json.load(io.open(BASE + "/terms.json", encoding="utf-8")).items()
         if not k.startswith("_")}
MAXLEN = max(len(k.split()) for k in terms)

# 英数字を分離しない（iPhone16 / AJ1 / GA2100 / TSF01 を保つ）
WORD = re.compile(r"[A-Za-z][A-Za-z0-9'’-]*|\d+[A-Za-z]*")
# 訳さずに落とす語
STOP = {"with", "and", "for", "the", "of", "a", "an", "in", "on", "no",
        "to", "by", "or", "at", "is", "it", "s", "ins"}


def translate(title):
    """語単位の最長一致で置換。辞書に無い語（ブランド名・型番）は原文のまま残す。"""
    s = NOISE.sub(" ", title)
    parts = WORD.findall(s)
    out, i, hit, tot = [], 0, 0, 0
    while i < len(parts):
        matched = False
        for ln in range(min(MAXLEN, len(parts) - i), 0, -1):
            key = " ".join(parts[i:i+ln]).lower()
            for cand in (key, key[:-1] if key.endswith("s") else None,
                         key[:-2] if key.endswith("es") else None):
                if cand and cand in terms:
                    out.append(terms[cand]); hit += ln; tot += ln; i += ln
                    matched = True
                    break
            if matched:
                break
        if not matched:
            w = parts[i]
            if w.lower() in STOP:
                tot += 1          # 落とした語も分母に入れる
            else:
                out.append(w); tot += 1
            i += 1
    txt = re.sub(r"\s{2,}", " ", " ".join(out)).strip(" -,/")
    return txt, hit, tot


def classify(t):
    return next((nm for nm, p in CATS if p.search(t)), "その他")


def brand_of(t):
    for k, p in BRAND_DIRECT.items():
        if p.search(t):
            return k, "直接"
    for k, p in BRAND_INFER.items():
        if p.search(t):
            return k, "推論"
    return "", ""


def agent_link(src):
    if not src:
        return ""
    u = "https://www.kakobuy.com/item/details?url=" + urllib.parse.quote(src, safe="")
    return u + ("&affcode=" + AFFCODE if AFFCODE else "")


def main():
    data = json.load(io.open(BASE + "/uufinds_popular.json", encoding="utf-8"))
    rows, hit_sum, tot_sum = [], 0, 0
    cat_cnt, brand_cnt, src_cnt = Counter(), Counter(), Counter()

    for rid, x in data.items():
        t = x.get("subject") or ""
        qc = x.get("qcImgQuantity") or 0
        if qc < MIN_QC:
            continue
        ja, hit, tot = translate(t)
        hit_sum += hit; tot_sum += tot
        cat = classify(t)
        br, how = brand_of(t)
        cat_cnt[cat] += 1
        if br: brand_cnt[br] += 1
        src_cnt[how or "不明"] += 1
        price = x.get("price")
        rows.append({
            "商品名": ja,
            "ブランド": br,
            "ブランド判定": how,
            "カテゴリ": cat,
            "価格(円)": round(price * RATE) if isinstance(price, (int, float)) else "",
            "価格(CNY)": price,
            "仮価格の疑い": "要確認" if x.get("price_suspect") else "",
            "QC枚数": qc,
            "QCリンク": "https://www.uufinds.com/goodItemDetail/qc/" + rid,
            "購入リンク": agent_link(x.get("sourceLink")),
            "画像": x.get("majorImg") or "",
            "ショップ": x.get("shopName") or "",
            "登録日": (x.get("createTime") or "")[:10],
            "channel": x.get("channel") or "",
            "元リンク": x.get("sourceLink") or "",
            "原タイトル": t,
        })

    # カテゴリ順 → QC枚数の多い順
    order = [nm for nm, _ in CATS] + ["その他"]
    rows.sort(key=lambda r: (order.index(r["カテゴリ"]), -r["QC枚数"]))

    with io.open(OUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        wr.writeheader(); wr.writerows(rows)

    n = len(rows)
    print("出力 %s 件 → %s\n" % (format(n, ","), OUT_CSV))
    print("日本語化: 全 %s 語のうち %s 語を置換 (%.1f%%)"
          % (format(tot_sum, ","), format(hit_sum, ","), 100.0*hit_sum/tot_sum))
    print("  残った英語は主にブランド名・型番（意図的に原文のまま）")
    print("\nカテゴリ分布:")
    for nm, c in cat_cnt.most_common():
        print("  %-18s %5d (%5.1f%%)" % (nm, c, 100.0*c/n))
    nb = sum(brand_cnt.values())
    print("\nブランド判定: %d 件 (%.1f%%)   直接 %d / 推論 %d"
          % (nb, 100.0*nb/n, src_cnt["直接"], src_cnt["推論"]))
    print("  上位:", "  ".join("%s(%d)" % (k, v) for k, v in brand_cnt.most_common(12)))
    print("\n--- 変換サンプル 12件 ---")
    for r in rows[:4] + rows[n//3:n//3+4] + rows[-4:]:
        print("  %s" % r["原タイトル"][:66])
        print("    → %s  [%s] %s円 QC%s" % (r["商品名"][:52], r["カテゴリ"],
              format(r["価格(円)"], ",") if r["価格(円)"] != "" else "?", format(r["QC枚数"], ",")))


if __name__ == "__main__":
    main()
