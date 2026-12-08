#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Weidian の短縮リンク（k.youshop10.com/xxxx）を実URLへ展開して shortlinks.json に保存する。

なぜ必要か。
  Kakobuy の購入リンクは ?url=<元URL> を包むだけだったので、短縮リンクでも
  そのまま通った（Kakobuy 側が開いて解決していた）。Oopbuy は
  /product/<プラットフォーム番号>/<商品ID> という形で **商品IDを要求する** ため、
  短縮リンクのままでは変換できない。展開は1回でよく、結果は commit しておく。

使い方:
    python resolve_shortlinks.py           # products.json の未解決分だけ取りに行く
    python resolve_shortlinks.py --all     # 既に解決済みのものも取り直す
    python resolve_shortlinks.py --check   # 取りに行かず、不足件数だけ報告する

products.json は書き換えない。purchase を直接書き換えると、Yupoo の再スクレイプ
（add_seller.py / merge_data.py）が元の短縮リンクを書き戻したときに黙って失われる。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).parent
PRODUCTS = ROOT / "products.json"
MAP_FILE = ROOT / "shortlinks.json"

# 短縮されていて商品IDが読めないホスト
SHORT_HOSTS = ("k.youshop10.com",)

UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

TIMEOUT = 20
WORKERS = 8


def is_short(url: str) -> bool:
    if not url or not url.startswith("http"):
        return False
    try:
        host = urlparse(url).netloc.lower()
    except ValueError:
        return False
    return any(h in host for h in SHORT_HOSTS)


def collect(products: list) -> list:
    """products.json に出てくる短縮リンクを重複なしで集める。"""
    from oopbuy import inner_url  # 変換側と同じ取り出し方を使う

    found = []
    seen = set()
    for p in products:
        for u in (p.get("purchase", ""), inner_url(p.get("kakobuy", ""))):
            if is_short(u) and u not in seen:
                seen.add(u)
                found.append(u)
    return found


def resolve(url: str) -> str:
    """リダイレクトを追って最終URLを返す。取れなければ空文字。

    「取れなければ空」を守る。推測で weidian の URL を組み立てると、
    存在しない商品IDのリンクを19,000件の中に混ぜることになる。
    """
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.geturl() or ""
    except urllib.error.HTTPError as e:
        # 3xx 以外の HTTPError でも最終URLは分かることがある
        return getattr(e, "url", "") or ""
    except Exception:
        return ""


def main() -> int:
    args = set(sys.argv[1:])
    data = json.loads(PRODUCTS.read_text(encoding="utf-8"))
    products = data["products"]

    old = {}
    if MAP_FILE.exists():
        old = json.loads(MAP_FILE.read_text(encoding="utf-8"))

    shorts = collect(products)
    print("短縮リンク %d 件（重複なし）" % len(shorts))

    todo = shorts if "--all" in args else [u for u in shorts if not old.get(u)]
    print("未解決 %d 件" % len(todo))

    if "--check" in args:
        return 1 if todo else 0
    if not todo:
        print("取りに行くものがない")
        return 0

    got = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for i, (u, res) in enumerate(zip(todo, ex.map(resolve, todo)), 1):
            # 短縮リンクのまま返ってきた（= 解決できていない）ものは捨てる
            if res and not is_short(res):
                got[u] = res
            if i % 50 == 0 or i == len(todo):
                print("  %d/%d  解決 %d" % (i, len(todo), len(got)))

    merged = dict(old)
    merged.update(got)
    MAP_FILE.write_text(
        json.dumps(merged, ensure_ascii=False, indent=0, sort_keys=True),
        encoding="utf-8",
    )
    print("解決 %d / 失敗 %d → %s（合計 %d 件）"
          % (len(got), len(todo) - len(got), MAP_FILE.name, len(merged)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
