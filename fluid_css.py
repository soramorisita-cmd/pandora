# -*- coding: utf-8 -*-
"""uufinds と同じ比例拡縮（--ui-unit）・配色・寸法を 1 箇所で持つ。

実測の根拠と全数値は
  C:\\Users\\soram\\Downloads\\_uufinds_レイアウト実測_2026-12-08.md
にある。ここはその実装。

── なぜ CSS で持つか ───────────────────────────────────────────
uufinds 自身は JS で resize ごとに
    html.style.setProperty("--ui-unit", unit(innerWidth) + "px")
を呼んでいる（index.js の cde）。同じ値は CSS だけで出せるので、こちらは
CSS で持つ。初回描画のちらつきが無く、resize 監視も要らず、JS が無効でも効く。

    unit(w) = w < 768 ? clamp(0.82, w/390, 1.15) : min(1, w/1920)

100vw も window.innerWidth もスクロールバーを含むので値は一致する。

── 変換の規則（uufinds の mJe と同じ考え方） ──────────────────
mJe = e => String(e).includes("--ui-unit") ? e
        : String(e).replace(/(-?(?:\\d*\\.)?\\d+)px\\b/g,
                            (m,n)=>`calc(${n} * var(--ui-unit, 1px))`)

これに実測で確認した例外を足す。

* ヘアライン（border / outline の太さ）は拡縮しない。
  実測: `border:1px solid #FFE6D4;border-radius:calc(10 * var(--ui-unit,1px))`
  — 角丸だけ unit 化され、罫線は 1px のまま
* 字の大きさには px の下限が付く。
  実測: max(14px,15u) / max(14px,20u) / max(12px,13u) / max(12px,12u) / max(14px,14u)
  下限は概ね min(N,14)px。13→12 だけ外れるが、ここでは min(N,14) で統一する
  （下限が無いと 1366px の画面で 15px の本文が 10.7px になって読めない）
* 0px と、丸める用の番兵（999px / 9999px）はそのまま。
  「999 以上は全部そのまま」にすると 1430px（コンテンツ幅）まで巻き込むので、
  値が完全に一致するものだけ除外する
* @media の条件式は declaration ではないので触らない
* CSS 変数の定義（--foo:...）はそのまま。使う側で calc するため

冪等。既に `--ui-unit` を含む値は再変換しない。check_site.py の検査項目が
「もう一度かけても変わらない」ことを確かめている。
"""

import re

# ── uufinds の設計値（index.js より） ────────────────────────────
DESIGN_W   = 1920   # t2
DESIGN_W_M = 390    # ode
BREAKPOINT = 768    # Xw

#: <head> の最初に置く。全ページ共通。
UI_UNIT_CSS = (
    "/* uufinds と同じ比例拡縮。unit(w)=w<768?clamp(.82,w/390,1.15):min(1,w/1920) */\n"
    ":root{--ui-unit:min(1px,100vw/%d)}\n"
    "@media(max-width:%s){:root{--ui-unit:clamp(.82px,100vw/%d,1.15px)}}\n"
) % (DESIGN_W, f"{BREAKPOINT - 0.02:g}px", DESIGN_W_M)

#: 配色。すべて uufinds の実測値。--gold 系は LUXURY ページが使うので残す。
TOKENS_CSS = """\
:root{color-scheme:light;--bg:#ffffff;--s1:#ffffff;--s2:#fafafa;--s3:#f5f5f5;--border:#f5f5f5;--border2:#dcdcdc;--text:#333333;--muted:#666666;--muted2:#4a4a4a;--accent:#1260ff;--accent2:#3774ff;--accent-dark:#1260ff;--accent-soft:#f2f5ff;--qc:#1260ff;--pill:#ebecec;--r:15px;--r2:10px;--on-accent:#ffffff}
html[data-theme=dark]{color-scheme:dark;--bg:#191a1a;--s1:#252626;--s2:#202121;--s3:#2d2e2e;--border:#2d2e2e;--border2:#3a3b3b;--text:#f7f9f9;--muted:#b3b4b4;--muted2:#d4d5d5;--accent:#69a7ff;--accent2:#8fbdff;--accent-dark:#69a7ff;--accent-soft:#202d42;--qc:#69a7ff;--pill:#343535;--on-accent:#191a1a;--gold:#e3c35a;--gold2:#f0cc5a;--gold-bg:rgba(227,195,90,.10);--gold-border:rgba(227,195,90,.3)}
"""

# 太さを拡縮しないプロパティ。ヘアラインが 0.7px になって消えるのを防ぐ。
NO_SCALE_PROPS = {
    "border", "border-width", "border-top", "border-right", "border-bottom",
    "border-left", "border-top-width", "border-right-width",
    "border-bottom-width", "border-left-width", "border-block", "border-inline",
    "outline", "outline-width", "outline-offset",
    # font 一括指定は <font-size>[/<line-height>] の文法が崩れやすいので対象外。
    # 代わりに font-family と font-size を分けて書く（body がそうなっている）。
    "font",
}

# 字の大きさを持つプロパティ。px の下限を付ける。
FONT_PROPS = {"font-size"}

# 「とても大きい」を表す番兵。拡縮しても意味が無いのでそのまま置く。
PILL_SENTINELS = {999.0, 9999.0}

_PX = re.compile(r"(?<![\w.#-])(-?(?:\d+\.?\d*|\.\d+))px\b")


def _num(x):
    """1.0 → '1'、12.5 → '12.5'。CSS に余計な .0 を出さない。"""
    return f"{x:g}"


def _scaled(n):
    return f"calc({_num(n)} * var(--ui-unit,1px))"


def _fluid_value(prop, val):
    if "--ui-unit" in val or "var(--ui-unit" in val:
        return val                      # 既に変換済み
    if prop.startswith("--"):
        return val                      # 変数の定義はそのまま
    if prop in NO_SCALE_PROPS:
        return val

    if prop in FONT_PROPS:
        def f(m):
            n = float(m.group(1))
            if n == 0:
                return m.group(0)
            return f"max({_num(min(n, 14))}px,{_scaled(n)})"
        return _PX.sub(f, val)

    def g(m):
        n = float(m.group(1))
        if n == 0 or abs(n) in PILL_SENTINELS:   # 0 と丸める用の番兵はそのまま
            return m.group(0)
        return _scaled(n)
    return _PX.sub(g, val)


def _fluid_decls(text):
    out = []
    for decl in text.split(";"):
        if ":" not in decl:
            out.append(decl)
            continue
        prop, val = decl.split(":", 1)
        out.append(prop + ":" + _fluid_value(prop.strip().lower(), val))
    return ";".join(out)


def fluidize(css: str) -> str:
    """CSS の declaration だけを unit 形式に直す。冪等。

    「{ } の中で、さらに { を含まないところ」が declaration。
    @media の条件式や選択子は declaration ではないので触らない。
    """
    out = []
    i = 0
    depth = 0
    buf_start = 0
    # 走査して { } の位置を取り、ブロックの中身を再帰的に扱う
    while i < len(css):
        c = css[i]
        if c == "{":
            if depth == 0:
                out.append(css[buf_start:i + 1])    # 選択子ごと出す
                buf_start = i + 1
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                body = css[buf_start:i]
                out.append(fluidize(body) if "{" in body else _fluid_decls(body))
                out.append("}")
                buf_start = i + 1
        i += 1
    out.append(css[buf_start:])
    return "".join(out)


_STYLE = re.compile(r"(<style>)([\s\S]*?)(</style>)")


def fluidize_html(html: str) -> str:
    """手書きページの <style> を変換する。冪等。"""
    return _STYLE.sub(lambda m: m.group(1) + fluidize(m.group(2)) + m.group(3), html)
