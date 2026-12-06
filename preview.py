#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ローカルプレビュー用サーバー。Cloudflare Pages のURL挙動を再現する。

    python preview.py            → http://localhost:8000
    python preview.py 9000       → ポート指定

なぜ python -m http.server では駄目か:

  本番の Cloudflare Pages は products/199754476.html を拡張子なしの
  /products/199754476 で配信し、.html 付きのURLは 308 で拡張子なしへ
  リダイレクトする。サイト内のリンク・canonical・sitemap はすべて
  拡張子なしに揃えてあるため、拡張子を解決しない素の http.server では
  商品リンクが全部 404 になり、プレビューにならない。

このサーバーが再現するもの:
  /foo         → foo.html があればそれを返す
  /foo/        → foo/index.html
  /foo.html    → 308 で /foo にリダイレクト
  存在しないパス → index.html を 404 で返す（Pages のフォールバックと同じ）
  _headers     → Cache-Control を実際に適用する

再現しないもの: CDNキャッシュ、Pages Functions（/api/*）、D1。
"""
import os
import re
import sys
from functools import lru_cache
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import unquote, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))


@lru_cache(maxsize=1)
def header_rules():
    """_headers を (パターン, [(名前, 値)]) の列に読む。先に書かれた規則を優先する。"""
    path = os.path.join(ROOT, "_headers")
    if not os.path.isfile(path):
        return ()
    rules, pat, hdrs = [], None, []
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if not line.startswith((" ", "\t")):
                if pat:
                    rules.append((pat, hdrs))
                pat, hdrs = line.strip(), []
            elif ":" in line:
                k, v = line.split(":", 1)
                hdrs.append((k.strip(), v.strip()))
    if pat:
        rules.append((pat, hdrs))
    # /foo/* のようなグロブを正規表現にしておく
    out = []
    for pat, hdrs in rules:
        rx = re.escape(pat).replace(r"\*", ".*")
        out.append((re.compile("^" + rx + "$"), hdrs))
    return tuple(out)


def headers_for(path):
    """Pages と同じく、拡張子を除いた形でも規則に当てる。"""
    candidates = [path]
    if not path.endswith(".html"):
        candidates.append(path.rstrip("/") + ".html")
        if path.endswith("/"):
            candidates.append(path + "index.html")
    for rx, hdrs in header_rules():
        if any(rx.match(c) for c in candidates):
            return hdrs
    return []


class PagesHandler(SimpleHTTPRequestHandler):
    """Cloudflare Pages 風のパス解決。"""

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def log_message(self, fmt, *args):
        # 19,000ページ分のアクセスログは邪魔なので、エラーだけ出す
        status = args[1] if len(args) > 1 else ""
        if str(status).startswith(("4", "5")):
            sys.stderr.write("  %s %s\n" % (status, args[0] if args else ""))

    def send_head(self):
        path = unquote(urlparse(self.path).path)

        # .html 付きは拡張子なしへ 308（Pages と同じ正規化）
        if path.endswith(".html") and not path.endswith("/index.html"):
            target = path[: -len(".html")]
            q = urlparse(self.path).query
            self.send_response(308)
            self.send_header("Location", target + (("?" + q) if q else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None

        rel = path.lstrip("/")
        disk = os.path.join(ROOT, rel.replace("/", os.sep))
        resolved = None
        if path.endswith("/") or not rel:
            cand = os.path.join(disk, "index.html")
            if os.path.isfile(cand):
                resolved = cand
        elif os.path.isfile(disk):
            resolved = disk
        elif os.path.isfile(disk + ".html"):
            resolved = disk + ".html"          # ← 拡張子なしURLの解決
        elif os.path.isfile(os.path.join(disk, "index.html")):
            resolved = os.path.join(disk, "index.html")

        if resolved is None:
            # Pages は未知のパスに index.html を返す。404 として返す点だけ違う
            fb = os.path.join(ROOT, "index.html")
            if os.path.isfile(fb):
                body = open(fb, "rb").read()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return None if self.command == "HEAD" else _Bytes(body)
            return super().send_head()

        # 実体を返す
        ctype = self.guess_type(resolved)
        if ctype.startswith("text/") or ctype in ("application/json", "image/svg+xml"):
            ctype = ctype.split(";")[0] + "; charset=utf-8"
        st = os.stat(resolved)
        f = open(resolved, "rb")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(st.st_size))
        self.send_header("Last-Modified", self.date_time_string(int(st.st_mtime)))
        for k, v in headers_for(path):
            self.send_header(k, v)
        self.end_headers()
        return f


class _Bytes:
    """send_head が返すファイル風オブジェクト（404本文用）。"""

    def __init__(self, data):
        self._d = data

    def read(self, n=-1):
        d, self._d = self._d, b""
        return d

    def close(self):
        pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    n_products = 0
    pdir = os.path.join(ROOT, "products")
    if os.path.isdir(pdir):
        n_products = sum(1 for x in os.listdir(pdir) if x.endswith(".html"))

    print("ローカルプレビュー（Cloudflare Pages のURL挙動を再現）")
    print("  http://localhost:%d/" % port)
    print()
    print("  商品ページ %s 件" % format(n_products, ","))
    print("  例: http://localhost:%d/products/199754476" % port)
    print()
    print("  トップ        /            カタログ   /catalog")
    print("  カテゴリ      /category/sneakers/     ブランド   /brand/nike/")
    print("  高級          /luxury/                人気       /popular/")
    print()
    print("  Ctrl+C で終了")
    print()
    if not n_products:
        print("  ★ products/ が空です。先に python build_static.py を実行してください")
        print()
    # 単一スレッドだと、ブラウザの持続接続1本で全リクエストが詰まる
    srv = ThreadingHTTPServer(("127.0.0.1", port), PagesHandler)
    srv.daemon_threads = True
    srv.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n終了しました")
