#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""products.json のタイトルを整える。Yupooセラー由来の生テキストが対象。

    python -I clean_titles.py --dry-run    件数とサンプルだけ出す
    python -I clean_titles.py              products.json を書き換える

何を直すか（実測値、19,264件に対して）:

  44.9% (8,643件) がSKUコードと価格だけで商品名が無い
      「P220(67848-1)」「€22.32 TH5455」「￥189  L27628-H15」
  18.1% に価格表記が混入
      「¥128##RRL shorts」「1V checkered printed polo shirt（399¥）」
  10.5% に【OK】【TG】のような出品者向けマーカー
   9.9% にロット番号【230Y】【CI1184-146】

商品名が無いものは brand と type から日本語タイトルを合成する。
SKUコードは残す（「Lacoste Tシャツ」だけでは8,000件が同じ名前になるため）。

uufinds 由来（source == "uufinds"）は normalize.py で既に日本語化済みなので触らない。

再実行しても結果は変わらない（合成後のタイトルには商品名が含まれるので、
二度目は「商品名あり」と判定されて合成経路に入らない）。
"""
import argparse
import datetime
import io
import json
import os
import random
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.abspath(__file__))

# ── 取り除くもの ──────────────────────────────────────────────
# 価格: ¥128 / ￥~66 / €23.1 / （399¥） / 【290yuan】 / price：318cny / 318元
PRICE = re.compile(
    r"[¥￥€$]\s*~?\s*\d+(?:\.\d+)?"
    r"|（\s*\d+(?:\.\d+)?\s*[¥￥€$]\s*）"
    r"|\bprice\s*[:：]\s*\d+(?:\.\d+)?\s*(?:cny|yuan|元)?"
    r"|\b\d+(?:\.\d+)?\s*(?:cny|yuan|rmb)\b"
    r"|【\s*\d+\s*(?:y|yuan|元|yen)?\s*】"
    r"|\b\d+\s*元(?![一-鿿])"
    # 「P500A(...)」「P270(...)」の P### は価格（元）を表す出品者の記法。
    # 品番ではないので落とす（残すと価格を品番として表示してしまう）
    r"|(?:^|\s)P\d{2,4}[A-Z]?(?=\s*[(（]|\s|$)"
    # 数字の付かない裸の通貨記号。「￥ REPRESENT T-shirt」のように
    # 値段を書き忘れた出品が実測12件あった
    r"|[¥￥€]+",
    re.I,
)
# 出品者向けマーカーとロット番号: 【OK】【TG】【CI1184-146】【330Y0】[OK]
# 2つ目の規則は中身が英数だけの長いコード向け。Balenciaga の
# 【542023W1GB11000】 は15文字を超えるので {0,14} では拾えなかった（実測42件）。
# 日本語や説明語を含む【】は残したいので、長さではなく中身で分けている。
MARKER = re.compile(
    r"【[^】]{0,14}】"
    r"|【[A-Za-z0-9\s./\-_]{1,28}】"
    r"|\[[A-Za-z0-9\-_/ ]{0,14}\]")
# 煽り文句
HYPE = re.compile(
    r"\b(?:best|top|high|original|perfect|god)\s+(?:quality|version|batch)\b"
    r"|\bquality\s+ever\b|\b1\s*[:：/]\s*1\b|\bOK\s+version\b|\breps?\b",
    re.I,
)
# 在庫マーカー
STOCK = re.compile(r"\bsold\s*out\b|売り切れ|在庫なし|\bin\s*stock\b", re.I)
# 罫線・装飾
DECO = re.compile(r"[—–‒―]{2,}|-{3,}|\*{2,}|={3,}|#{2,}|~{2,}|、{2,}")
# 絵文字
EMOJI = re.compile(r"[\U0001F300-\U0001FAFF☀-➿️⭐❤]+")
# 出品者の着用メモ。常に末尾なので、そこから後ろを全部落とす
#   「(im 185CM 68KG iwear size XL in the photo)」
WEAR = re.compile(r"[（(]?\s*(?:im|i'm|iwear|i\s*wear|model)\b.*$", re.I | re.S)
# 商品名らしさの判定
WORDY = re.compile(r"[A-Za-z]{3,}")
JA = re.compile(r"[ぁ-んァ-ヶー]")
CJK = re.compile(r"[一-鿿]")
# SKU候補（長いものを優先して拾う）
SKU = re.compile(r"\b[A-Za-z]{0,4}\d{2,}[A-Za-z0-9\-]*\b")
# サイズ表記。品番として拾ってはいけない
#   「Balenciaga 3XL Strap」の 3XL を品番にすると77件が同じ題名になった
SIZE_TOKEN = re.compile(
    r"^(?:\d?X{1,4}[SL]|XS|[SML]|\d{1,2}XL|F|FREE|ONESIZE"
    r"|\d{2,3}CM|\d{2,3}KG|\d{1,2}[MYZ])$", re.I)

TYPE_JA = {
    "SNEAKERS": "スニーカー", "T-SHIRTS": "Tシャツ", "HOODIES": "パーカー",
    "JACKETS": "ジャケット", "JEANS": "ジーンズ", "PANTS": "パンツ",
    "SHORTS": "ショートパンツ", "SWEATERS": "ニット", "TOPS": "トップス",
    "SHIRTS": "シャツ", "BAGS": "バッグ", "BELTS": "ベルト",
    "ACCESSORIES": "アクセサリー", "WALLETS": "財布",
    "CARDHOLDERS": "カードケース", "JEWELRY": "ジュエリー",
    "SCARVES": "スカーフ", "SUNGLASSES": "サングラス", "HATS": "帽子",
    "SOCKS": "ソックス", "BLANK": "無地アイテム", "Other": "アイテム",
}


def deobfuscate(s):
    """絵文字でブランド名を伏せた語をほどく。

    出品者はプラットフォームの検知を避けるため「N🔥K🔥HOODIE」「ST🔥S🔥Y」
    「CH🔥OM🔥 HE🔥RTS」のように絵文字で字を置き換える（実測3,002件）。
    伏せられた字は復元できないので、絵文字で分断された短い断片は捨て、
    商品名として意味のある4文字以上の断片だけ残す。
    ブランド名は brand 欄から正しい表記を前に付けるので失われない。
    """
    out = []
    for tok in s.split():
        if not EMOJI.search(tok):
            out.append(tok)
            continue
        keep = [frag for frag in EMOJI.split(tok) if len(frag.strip("-_.")) >= 4]
        out.extend(keep)
    return " ".join(out)


# 中国語の衣料語。中国語の塊を落とす規則は2文字以上しか見ないので、
# 「T恤」「POLO衫」のように1文字で残るものはここで日本語に置き換える。
CN_WORDS = (
    (re.compile(r"[Tt]\s*恤"), "Tシャツ"),
    (re.compile(r"(?:POLO|polo|Polo)\s*衫"), "ポロシャツ"),
    (re.compile(r"衬\s*衫"), "シャツ"),
    (re.compile(r"卫\s*衣"), "スウェット"),
    (re.compile(r"外\s*套"), "ジャケット"),
    (re.compile(r"裤\s*子|长\s*裤"), "パンツ"),
    (re.compile(r"短\s*裤"), "ショートパンツ"),
    (re.compile(r"挎\s*包|双\s*肩\s*包"), "バッグ"),
    (re.compile(r"钱\s*包"), "財布"),
    (re.compile(r"[毛针]\s*织"), "ニット"),
)
# 自前で足した種類名のうち、かなを含まないもの（漢字だけ）。
# これが入っている題名は「中国語が残っている」ではなく「日本語化済み」。
# ただし「帽子」は中国語でもあるので、前後が漢字でない＝独立した語のときだけ
# 自分の出力と見なす（「玫瑰金线绣花帽子」の帽子を自分の出力と誤認していた）。
TYPE_KANJI = re.compile(r"(?<![一-鿿])(?:財布|帽子)(?![一-鿿])")


def strip_noise(t):
    """価格・マーカー・煽り・装飾・着用メモを取り除く。商品名は残す。"""
    s = t or ""
    s = WEAR.sub(" ", s)          # 着用メモから後ろは丸ごと落とす
    # 「K*onseal15L」「H*ELIAD」のアスタリスクは字の間に挟んだだけで
    # 字を置き換えていない（Konseal / HELIAD はどちらも実在のモデル名）。
    # 絵文字と違って取り除けば元に戻るので、先に落とす。
    s = re.sub(r"(?<=[A-Za-z])\*+(?=[A-Za-z])", "", s)
    s = deobfuscate(s)            # 絵文字の難読化をほどく
    for rx in (PRICE, MARKER, HYPE, STOCK, DECO):
        s = rx.sub(" ", s)
    s = EMOJI.sub(" ", s)         # 残った単独の絵文字
    s = re.sub(r"[()（）\[\]{}]", " ", s)
    s = re.sub(r"[\s/|_,;:·・]+", " ", s)
    # 「元々日本語だったか」を対訳の前に決めておく。
    # 対訳は「POLO衫 → ポロシャツ」のようにかなを作るので、置換した後に
    # かなの有無を見ると「日本語済み」と誤判定して中国語除去を飛ばしてしまう
    # （実測: 「伦敦刺绣 黑色 ポロシャツ」が残った）。
    was_ja = bool(JA.search(s)) or bool(TYPE_KANJI.search(s))
    # 残った中国語の衣料語は日本語にする。「T恤」は中国語のTシャツ。
    # 下の除去規則は2文字以上しか見ないので、1文字で残るものを先に片付ける
    for pat, rep in CN_WORDS:
        s = pat.sub(rep, s)
    # かなが無かったタイトルの中国語は落とす（build_static.py の clean_title と同じ方針）。
    # 自前で足した種類名（財布・帽子）は漢字だけでかなを含まないので、
    # かなの有無だけで判定すると再実行時に自分の出力を中国語として消してしまう。
    if not was_ja:
        s = re.sub(r"[一-鿿]+[^\x00-\x7f]*", " ", s)
        s = re.sub(r"\s{2,}", " ", s)
    return s.strip(" -–—.,")


STOPWORDS = {"xxl", "xxxl", "size", "col", "ver", "pcs", "set", "new", "pcs"}


def has_name(s):
    """商品名と呼べる語が残っているか。

    「2ESWS006-1」の ESWS のように英数コードに埋まった字の並びは
    商品名ではない。独立した語（前後が英数でない）だけを見る。
    """
    for m in re.finditer(r"[A-Za-z]{3,}", s):
        a, b = m.start(), m.end()
        if a > 0 and s[a - 1].isalnum():
            continue                      # 直前が英数 → コードの一部
        if b < len(s) and s[b].isdigit():
            continue                      # 直後が数字 → コードの一部
        if m.group(0).lower() in STOPWORDS:
            continue
        return True
    return len(JA.findall(s)) >= 1 or len(CJK.findall(s)) >= 2


def pick_sku(original):
    """元タイトルから一番それらしいコードを選ぶ。無ければ空。

    先に価格を落としてから探す。そうしないと「12-￥248」の 248 を
    品番として拾ってしまう（価格をSKUとして出すのは誤りになる）。
    アンダースコアは語の区切りとして扱う（「€29.5_SH2105」の SH2105 を拾うため）。
    """
    s = PRICE.sub(" ", original or "")
    # strip_noise と同じ扱いにする。字の間のアスタリスクは取り除いて繋ぐ
    # （区切りに変えると「K*onseal15L」の先頭の K を落としてしまう）
    s = re.sub(r"(?<=[A-Za-z])\*+(?=[A-Za-z0-9])", "", s)
    s = re.sub(r"[_／*]+", " ", s)
    # 正規表現で探すのではなく語に切ってから判定する。
    # 「2ESCA458-1」のように数字で始まるコードは \b 付きの照合では
    # 途中に単語境界が立たず拾えなかった（実測で品番を落としていた）。
    cands = []
    for c in re.split(r"[^A-Za-z0-9\-]+", s):
        c = c.strip("-")
        if len(c) < 3:
            continue
        if SIZE_TOKEN.match(c):
            continue                            # サイズは品番ではない
        has_a = bool(re.search(r"[A-Za-z]", c))
        has_d = bool(re.search(r"\d", c))
        if has_a and has_d:
            cands.append(c)                     # 英字＋数字 → 品番らしい
        elif has_d and len(re.sub(r"\D", "", c)) >= 5:
            cands.append(c)                     # 数字だけなら5桁以上に限る
        # 英字だけの語は商品名の可能性があるので品番には採らない
    if not cands:
        return ""
    cands.sort(key=lambda c: (-len(c), c))
    best = cands[0]
    return best.upper() if len(best) <= 16 else best[:16].upper()


def uid_of(p):
    """商品ページのURLに使われるID。Yupooアルバムidが無ければ pid。"""
    m = re.search(r"/albums/(\d+)", p.get("yupoo") or "")
    return m.group(1) if m else (p.get("pid") or "")


def clean(p):
    """1商品のタイトルを返す。変える必要がなければ元のまま返す。"""
    orig = (p.get("title") or "").strip()
    brand = (p.get("brand") or "").strip()
    ptype = p.get("type") or "Other"

    s = strip_noise(orig)

    if has_name(s):
        # 商品名はある。ブランド名が出ていなければ前に付ける
        if brand and brand != "Other":
            flat = re.sub(r"[^a-z0-9]", "", s.lower())
            bflat = re.sub(r"[^a-z0-9]", "", brand.lower())
            # 略称でも出ていると見なす（stu→Stussy, chr hearts→Chrome Hearts）
            if bflat and bflat not in flat and bflat[:4] not in flat:
                s = "%s %s" % (brand, s)
        s = re.sub(r"\s{2,}", " ", s)
        return s.strip(" !?！？。、.,-–—:：;")[:120]

    # 商品名が無い。brand + 種類 + 識別子 で組み立てる
    parts = []
    if brand and brand != "Other":
        parts.append(brand)
    parts.append(TYPE_JA.get(ptype, TYPE_JA["Other"]))
    sku = pick_sku(orig)
    if sku:
        parts.append(sku)
    # 品番が拾えないものはここでは何も足さない。
    # 「NIKE スニーカー」のような題名の重複は disambiguate() で後からまとめて解く
    # （全件を見ないと、実際にぶつかっているものだけにIDを足せない）。
    return " ".join(parts)[:120]


def disambiguate(items, key="_new_title"):
    """題名がぶつかっているものだけにカタログIDを添えて一意にする。

    重複したページ題名はSEOで不利になる。かといって全件にIDを足すと
    綺麗な題名まで「#218944033」で汚れる。そこで実際に衝突している組
    だけを選び、その全員にIDを足す（組の中の1件だけ残すと、どれが
    どれだか分からないままになる）。
    """
    groups = {}
    for p in items:
        groups.setdefault((p.get(key) or "").strip().lower(), []).append(p)
    n_items, n_groups = 0, 0
    for _, members in groups.items():
        if len(members) < 2:
            continue
        n_groups += 1
        for p in members:
            uid = uid_of(p)
            if uid:
                p[key] = ("%s #%s" % (p[key], uid))[:120]
                n_items += 1
    return n_items, n_groups


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="書き換えずに結果だけ見る")
    ap.add_argument("--samples", type=int, default=20, help="表示するサンプル数")
    args = ap.parse_args()

    path = os.path.join(ROOT, "products.json")
    doc = json.load(io.open(path, encoding="utf-8"))
    prods = doc["products"]
    target = [p for p in prods if p.get("source") != "uufinds"]
    print("対象（Yupooセラー由来）: %s 件" % format(len(target), ","))
    print("（uufinds の %s 件は normalize.py で日本語化済みなので触らない）"
          % format(len(prods) - len(target), ","))
    print()

    changed, synth, pairs = 0, 0, []
    for p in target:
        before = (p.get("title") or "").strip()
        after = clean(p)
        if after != before:
            changed += 1
            if not has_name(strip_noise(before)):
                synth += 1
            pairs.append((before, after))
        p["_new_title"] = after

    # ぶつかっている題名だけを一意にする
    dis_items, dis_groups = disambiguate(target)
    changed = sum(1 for p in target
                  if p["_new_title"] != (p.get("title") or "").strip())

    print("変更あり   : %s 件 (%.1f%%)" % (format(changed, ","), 100 * changed / len(target)))
    print("  うち合成 : %s 件（商品名が無くbrand+種類+SKUで組み立てた）" % format(synth, ","))
    print("  うち整形 : %s 件（商品名を残して価格・マーカーを除去）"
          % format(changed - synth, ","))
    print("題名の衝突 : %s 件 / %s 組にカタログIDを添えて一意にした"
          % (format(dis_items, ","), format(dis_groups, ",")))
    print()

    random.seed(1)
    print("=== サンプル（変更前 → 変更後）===")
    for b, a in random.sample(pairs, min(args.samples, len(pairs))):
        print("  %-42s → %s" % (b[:40], a[:60]))
    print()

    # 品質の前後比較
    def metrics(get):
        t = [get(p) for p in target]
        return (
            100 * sum(1 for x in t if JA.search(x)) / len(t),
            100 * sum(1 for x in t if not has_name(strip_noise(x))) / len(t),
            100 * sum(1 for x in t if PRICE.search(x)) / len(t),
            len({x.strip().lower() for x in t}),
        )

    b_ja, b_junk, b_price, b_uniq = metrics(lambda p: (p.get("title") or ""))
    a_ja, a_junk, a_price, a_uniq = metrics(lambda p: p["_new_title"])
    print("=== 品質 ===")
    print("  %-26s %8s → %8s" % ("日本語を含む", "%.1f%%" % b_ja, "%.1f%%" % a_ja))
    print("  %-26s %8s → %8s" % ("商品名が無い", "%.1f%%" % b_junk, "%.1f%%" % a_junk))
    print("  %-26s %8s → %8s" % ("価格が混入", "%.1f%%" % b_price, "%.1f%%" % a_price))
    print("  %-26s %8s → %8s" % ("一意なタイトル数",
                                 format(b_uniq, ","), format(a_uniq, ",")))

    if args.dry_run:
        for p in target:
            p.pop("_new_title", None)
        print("\n--dry-run なので書き換えませんでした")
        return 0

    for p in target:
        p["title"] = p.pop("_new_title")
    doc["count"] = len(prods)
    doc["updated"] = datetime.datetime.now().replace(microsecond=0).isoformat()
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    print("\n書き込み: products.json  %.1f MB" % (os.path.getsize(path) / 1048576))
    return 0


if __name__ == "__main__":
    sys.exit(main())
