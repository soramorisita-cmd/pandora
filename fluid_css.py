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
DESIGN_W   = 1920   # t2  … uufinds の PC 側の分母。下の SCALE_W も見ること
DESIGN_W_M = 390    # ode
BREAKPOINT = 768    # Xw

#: PC 側の拡縮の分母。**uufinds の 1920 ではなく 1600。**（2026-12-17）
#
# uufinds は分母 1920・本文幅 1430px なので、**どの PC 幅でも画面の 74.5% しか
# 使わない**。残り 25.5% は左右の余白になる。1920 の画面ならそれで収まるが、
# 1440 の画面では 1920 の設計を 75% に縮めて見ることになり、カードが 201px、
# 写真の枠が 186x203px まで縮む（2026-12-17 に実測）。題名は max(14px,…) の
# 下限が効いて 14px のままなので、幅が狭いほど「写真が小さく字が詰まった
# カード」になっていく。
#
# 分母を 1600 にすると、1600px 以上は uufinds の 1920 と同じ見た目（カード
# 268px）のまま、それ未満の画面では縮み方が緩くなる:
#
#     画面幅   分母1920        分母1600
#     1280     カード 178px    カード 214px
#     1440     カード 201px    カード 241px
#     1600     カード 223px    カード 268px（ここで頭打ち）
#     1920     カード 268px    カード 268px（変化なし）
#
# 本文幅は常に 1430*(w/1600) = 画面の 89% なので、**横にはみ出さない。**
# 下限を足して止める実装（clamp の第1引数で床を作るなど）にすると、狭い画面で
# 本文が画面より広くなって横スクロールが出る。分母を変えるだけにすること。
#
# **fluidize の換算には使わない。** CSS に書く数値は 1920 設計の px のままで、
# 分母は「その設計が原寸になる画面幅」だけを決める。DESIGN_W は uufinds の値の
# 記録として残してある。
#
# 変えるときは check_site.py の _UNIT_PC も揃える（検査項目15(a) が落ちる）。
SCALE_W = 1600

#: <head> の最初に置く。全ページ共通。
UI_UNIT_CSS = (
    "/* 比例拡縮。unit(w)=w<768?clamp(.82,w/390,1.15):min(1,w/%d)\n"
    "   PC の分母だけ uufinds の 1920 ではなく %d。理由は fluid_css.py の SCALE_W */\n"
    ":root{--ui-unit:min(1px,100vw/%d)}\n"
    "@media(max-width:%s){:root{--ui-unit:clamp(.82px,100vw/%d,1.15px)}}\n"
) % (SCALE_W, SCALE_W, SCALE_W, f"{BREAKPOINT - 0.02:g}px", DESIGN_W_M)

#: 配色。
#
# 明度（どれだけ明るいか）は uufinds の実測値。色相（何色か）は PANDORA の紫。
# 「寸法とレイアウトは uufinds、色は PANDORA」という構成。
#
# 経緯:
#   2026-12-08 朝 … uufinds を実測して、地・面・罫線まで実測値（無彩色の灰）に
#                    し、アクセントも uufinds の青 #1260ff にした。
#   2026-12-08 昼 … 利用者の指示でアクセントを紫 #4f39d9 に戻した。
#   2026-12-08 夕 … 「背景のグレーを紫にしてほしい」。灰そのものを紫に寄せた。
#                    見本は C:\\Users\\soram\\uufinds\\site\\index.html（調査中に
#                    こちらで作った旧テンプレート。uufinds 本物ではない）で、
#                    地が #f6f6f8。--bg はその値をそのまま採った。
#
# 灰の作り方（再現できるようにしておく。計算は scratchpad/work/tint.py）:
#   色相 240°、彩度 12%、明度は実測値のまま。
#   彩度 12% は見本の灰の実測値（#f6f6f8 は H240 S12.5 / #e6e6ec は H240 S13.6）。
#   これ以上上げると灰ではなく藤色になる。下げると紫に見えない。
#   色相は 240°。アクセント #4f39d9 の 248.25° に揃えたいところだが、
#   明度 98% で彩度 12% だと RGB の幅が 2 しか無く、8bit に丸めた時点で
#   色相が 270° に飛ぶ（実際に #faf9fb を書いて検査項目8 に落とされた）。
#   240° なら HSL→RGB が必ず R==G を返すので、丸めても色相がずれない。
#   見本の灰も R==G で、ちょうど 240° だった。
#     --bg   #ffffff -> #f6f6f8    地。白をやめたので紫が乗る（白には色が乗らない）
#     --s1   #ffffff ->  そのまま   カード面とヘッダ。見本も --card:#fff で白
#     --s2   #fafafa -> #f9f9fb    カード情報部
#     --s3   #f5f5f5 -> #f4f4f6
#     --border  同上 -> #f4f4f6
#     --border2 #dcdcdc -> #d8d8e0
#     --pill #ebecec -> #e9e9ee    #ebecec は実は青緑寄り（H180）だった
#   暗側も同じ色相・同じ彩度で、明度は実測値のまま。
#
# コントラスト（上の値で計算。前景は据え置き）:
#   白文字 / #4f39d9 ............... 7.19
#   #4f39d9 / #ffffff（カード面）... 7.19
#   #4f39d9 / #f9f9fb（情報部）..... 6.84
#   #4f39d9 / #f6f6f8（地）......... 6.66
#   #333333 / #f6f6f8（本文/地）.... 11.71
#   #666666 / #f9f9fb（補助/情報部）. 5.46
#   #8b78ff / #16161d（地・暗）..... 5.34
#   #8b78ff / #21212a（面・暗）..... 4.73  ← 最も厳しい
#   #14102e / #8b78ff（ボタン暗）... 5.45
# 面(暗)の 4.73 が最小。紫に寄せる前は 4.50 だった（AA ぎりぎり）。
# 地を紫に寄せると緑成分が減って輝度が下がるので、ここは 0.22 ぶん楽になった。
# それでも余裕は無い。下げたくなったら暗側アクセントを #9385ff にする。
#
# --gold 系は LUXURY ページが使うので残す。
TOKENS_CSS = """\
:root{color-scheme:light;--bg:#f6f6f8;--s1:#ffffff;--s2:#f9f9fb;--s3:#f4f4f6;--border:#f4f4f6;--border2:#d8d8e0;--text:#333333;--muted:#666666;--muted2:#4a4a4a;--accent:#4f39d9;--accent2:#3f2cb5;--accent-dark:#4f39d9;--accent-soft:#f0eefc;--qc:#4f39d9;--pill:#e9e9ee;--r:15px;--r2:10px;--on-accent:#ffffff}
html[data-theme=dark]{color-scheme:dark;--bg:#16161d;--s1:#21212a;--s2:#1d1d24;--s3:#282833;--border:#282833;--border2:#333342;--text:#f7f9f9;--muted:#b3b4b4;--muted2:#d4d5d5;--accent:#8b78ff;--accent2:#a493ff;--accent-dark:#8b78ff;--accent-soft:#221d3d;--qc:#8b78ff;--pill:#2e2e3b;--on-accent:#14102e;--gold:#e3c35a;--gold2:#f0cc5a;--gold-bg:rgba(227,195,90,.10);--gold-border:rgba(227,195,90,.3)}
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
