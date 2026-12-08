#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""購入リンクの単一の出どころ。Weidian / Taobao / 1688 の商品URLを Oopbuy のリンクに直す。

2026-12-08、購入リンクを Kakobuy から Oopbuy に総入れ替えしたときに作った。

── なぜ「包む」のではなく「組み立てる」のか ──────────────────────────
Kakobuy は元URLを丸ごと包むだけだった:
    https://www.kakobuy.com/item/details?url=<元URLをURLエンコード>&affcode=a235412
だから元URLの形を一切気にせず機械的に変換できた。短縮リンクでも通った。

Oopbuy にその入口は無い。oopbuy.com の配信 JS（DRviewNH.index.*.js）の
ルーター定義を読んで確かめた実測:

    {path:"product", children:[{path:":channel/:spuNo", name:"goods-details-seo-friends"}]}
    {path:"foundry", children:[{path:":channel/:spuNo", name:"foundry-details-seo-friends"}]}

商品ページ側（BL-X7QFp.goods-details.*.js）はこう読んでいる:

    init(){ this.detailQuery.spuNo   = this.$route.params.spuNo;
            this.detailQuery.channel = E[this.$route.params.channel] || this.$route.params.channel; }

E は同じ束の中にある対応表で、両方向ある:

    {0:"1688", 1:"TAOBAO", 2:"WEIDIAN", 3:"JD"}      (URL の値 → API の値)
    {1688:"0", TAOBAO:"1", WEIDIAN:"2", JD:"3"}      (API の値 → URL の値)

つまり /product/2/<ID> でも /product/WEIDIAN/<ID> でも同じページに着く。
`|| params.channel` の方（名前）を採った。利用者が示した見本が名前形
（/foundry/OFFICIAL/...）だったのと、名前は API の列挙値そのものだから。

**商品IDが必須**。だから元URLから取り出せない商品は変換できない。
取れないものを推測で埋めない — 存在しないIDのリンクを2万件に混ぜることになる。

── /foundry/ は使えない ────────────────────────────────────────────
利用者が示した見本:
    https://oopbuy.com/foundry/OFFICIAL/261208296698?&inviteCode=...
これは Oopbuy 自社在庫（channel が OFFICIAL / VIPS / OUTLETS。aikucun 系）の
商品で、ID は Oopbuy が自分で振った spuNo。PANDORA が持っているのは
Weidian / Taobao / 1688 の商品URLなので、そこから OFFICIAL の spuNo は導けない。
見本の **クエリ文字列はそのまま使い、パスだけ /product/<プラットフォーム>/ にした**。

── クエリ文字列を一字も変えない理由 ──────────────────────────────
見本の `?&inviteCode=` は `?` の直後に `&` があって、空のパラメータが1個挟まる
形になっている。Oopbuy 側は名前で読む（goods-details の getQueryString）ので
消しても動くはずだが、**報酬がかかっているので見本どおりにする**。
goodsInviteCode は商品ページで読まれていて、これがあるかどうかで
クリックが「リンク報酬の共有」として記録される（実測: goods-details.js の
`is_link_commission_shareuser: d("goodsInviteCode")?"是":"否"`）。
つまり inviteCode だけでは足りない。両方必要。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

# ── 利用者から受け取った値。ここだけが出どころ ──────────────────────
INVITE_CODE = "LAWWFQBZ7"

# 見本のクエリ文字列。先頭の & も含めて一字も変えない（上のコメント参照）
OOPBUY_QUERY = (
    "&inviteCode=%s&goodsInviteCode=%s&sourceChannel=41&idp=1" % (INVITE_CODE, INVITE_CODE)
)
OOPBUY_HOME = "https://oopbuy.com/?" + OOPBUY_QUERY
OOPBUY_ITEM = "https://oopbuy.com/product/%s/%s?" + OOPBUY_QUERY

# Oopbuy のルーターが受ける channel の名前。1688 は名前も "1688"
WEIDIAN, TAOBAO, ALI1688 = "WEIDIAN", "TAOBAO", "1688"

# 絞り込み（仕入先）用の1文字。Tmall は Oopbuy では TAOBAO に畳まれるが、
# 絞り込みの選択肢には残っているので、ここで別に覚えておく。
CH_LETTER = {"weidian": "w", "tmall": "m", "taobao": "t", "1688": "a"}

ROOT = Path(__file__).parent
_SHORTLINKS: dict | None = None


def shortlinks() -> dict:
    """短縮リンク → 実URL の対応表。resolve_shortlinks.py が作る。

    k.youshop10.com/xxxx には商品IDが入っていないので、1回だけ展開して
    commit してある。無くても落ちない（その分が変換できないだけ）。
    """
    global _SHORTLINKS
    if _SHORTLINKS is None:
        f = ROOT / "shortlinks.json"
        try:
            _SHORTLINKS = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            _SHORTLINKS = {}
    return _SHORTLINKS


def inner_url(kakobuy_url: str) -> str:
    """Kakobuy リンクの ?url= に包まれていた元URLを取り出す。

    products.json には purchase が空で kakobuy だけ埋まっている商品が
    1,334 件ある（2026-12-08 時点）ので、そこからも拾う必要がある。
    """
    if not kakobuy_url or "url=" not in kakobuy_url:
        return ""
    try:
        v = parse_qs(urlparse(kakobuy_url).query).get("url", [""])[0]
    except ValueError:
        return ""
    return unquote(v) if v else ""


def normalize(url: str) -> str:
    """products.json に実在する壊れ方を直す。

    `https://https://weidian.com/item.html?itemID=...` のようにスキームが
    2 重になったものが 2 件ある（Yupoo のアルバム説明文からの取り込み事故）。
    そのままでは urlparse がホストを "https" と読むので商品IDが取れず、
    リンクとしてもブラウザで開けない。
    """
    for _ in range(3):
        m = re.match(r"^(https?://)(https?://)", url)
        if not m:
            break
        url = url[len(m.group(1)):]
    return url


def source_of(url: str):
    """商品URL → (channel の名前, 商品ID, 仕入先の1文字)。読めなければ None。"""
    if not url or not url.startswith("http"):
        return None
    url = normalize(url)
    url = shortlinks().get(url, url)  # 短縮リンクなら展開してから見る
    try:
        pu = urlparse(url)
    except ValueError:
        return None
    host, path = pu.netloc.lower(), pu.path
    try:
        q = parse_qs(pu.query)
    except ValueError:
        q = {}

    def param(*names) -> str:
        for n in names:
            for key in (n, n.lower(), n.upper()):
                v = (q.get(key) or [""])[0].strip()
                if v:
                    return v
        return ""

    if "weidian.com" in host or "youshop" in host:
        item = param("itemID", "itemId")
        if not item:
            m = re.search(r"/item/(\d+)", path)
            item = m.group(1) if m else ""
        return (WEIDIAN, item, "w") if item.isdigit() else None

    if "tmall.com" in host or "tmall.hk" in host:
        item = param("id")
        return (TAOBAO, item, "m") if item.isdigit() else None

    if "taobao.com" in host:
        item = param("id")
        return (TAOBAO, item, "t") if item.isdigit() else None

    if "1688.com" in host:
        m = re.search(r"/offer/(\d+)", path)
        item = m.group(1) if m else param("offerId", "id")
        return (ALI1688, item, "a") if item and item.isdigit() else None

    # 他社エージェントのリンクが purchase に入っている商品が 171 件ある。
    # mulebuy は ?id= と &platform= を素で持っているので読める。
    if "mulebuy.com" in host:
        item, plat = param("id"), param("platform").upper()
        letter = {"WEIDIAN": "w", "TAOBAO": "t", "1688": "a"}.get(plat, "")
        if item.isdigit() and letter:
            return (plat, item, letter)
        return None

    return None


def to_oopbuy(url: str) -> str:
    """商品URL → Oopbuy のリンク。変換できなければ空文字。"""
    got = source_of(url)
    if not got:
        return ""
    channel, item, _ = got
    return OOPBUY_ITEM % (channel, item)


def source_url(p: dict) -> str:
    """商品の元URL。purchase を優先し、無ければ kakobuy の中から取り出す。"""
    u = (p.get("purchase") or "").strip()
    if not u.startswith("http"):
        u = inner_url(p.get("kakobuy", ""))
    return normalize(u) if u else ""


def buy_link(p: dict) -> str:
    """商品の購入リンク。Oopbuy に変換できなければ元URLをそのまま返す。

    元URLに落とすのは、間違った商品に飛ばすより正しい商品に飛ばす方が
    利用者のためだから。報酬は付かないが、商品は合っている。
    両方無い商品（43件）では空文字 → 呼ぶ側がボタンを出さない。
    """
    u = source_url(p)
    return to_oopbuy(u) or u


def channel_letter(p: dict) -> str:
    """仕入先の絞り込み用の1文字（w/t/m/a）。読めなければ空文字。"""
    got = source_of(source_url(p))
    return got[2] if got else ""
