# -*- coding: utf-8 -*-
"""fx_rate.py — CNY→JPY の為替レートを1箇所で取る。

なぜ分けたか:
  fetch_prices.py と add_product.py が同じ fetch_rates() を別々に持っていて、
  どちらも「API が失敗したら定数 21.5 を使う」実装だった。
  21.5 は 2026-12-07 の実レート 24.09 に対して 10.8% 低い。
  price_jpy を書き換えるコードなので、API 障害中に走ると
  19,000件以上の円価格が一斉に1割下がる。

  さらに悪いことに、旧実装は

      rate = r.json()["rates"].get("JPY", CNY_TO_JPY)

  だったため、JPY が欠けた応答でも例外にならず
  「[rate] 1 CNY = 21.50 JPY」と**成功したように表示**していた。
  黙って壊れるので気づけない。

  同じ実装が2ファイルに写してあるのは、CLAUDE.md が警告している
  「一部だけ直して残りが古いまま」の形そのものなので1本にまとめた。

方針:
  **取れなかったら書かない。** 既定値へ落ちない。疑わしい値も受け取らない。
  レートが分かっているときは呼び出し側から override で渡す
  （`fetch_prices.py --rate 24.09`）。
"""

API_URL = "https://api.exchangerate-api.com/v4/latest/CNY"

# 妥当な範囲。外れたら API の仕様変更か障害と判断して中止する。
# 実績: サイトの既存価格の含意レートは 23.32
#       （price_jpy/price_cny 19,364組の中央値。範囲 23.12〜23.87 と非常に均一）
#       2026-12-07 の実レートは 24.09。
# 為替の実変動では踏まない広さにし、1.0 や 2409 のような壊れ方だけを捕まえる。
RATE_MIN, RATE_MAX = 15.0, 35.0


def _check(rate, where: str) -> float:
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        raise SystemExit(f"[ABORT] {where} のレート {rate!r} が数値ではありません。")
    if not (RATE_MIN <= rate <= RATE_MAX):
        raise SystemExit(
            f"[ABORT] {where} のレート {rate} が妥当な範囲 "
            f"{RATE_MIN}〜{RATE_MAX} の外です。"
            " 価格を誤って書き換えないため中止します。"
        )
    return rate


def fetch_cny_rates(override_jpy: float | None = None) -> dict:
    """{"JPY": float, "USD": float|None} を返す。JPY が取れなければ中止する。"""
    if override_jpy is not None:
        return {"JPY": _check(override_jpy, "--rate で指定"), "USD": None}

    # requests はここで読む。requirements.txt はスクレイパー用で、
    # この機械には入っていないことがある（build_static.py は純標準ライブラリ）。
    # 関数の外で import すると --rate 指定だけで済む場合にも落ちるし、
    # check_site.py から範囲判定を試せなくなる。
    try:
        import requests
    except ImportError:
        raise SystemExit(
            "[ABORT] requests が入っていないため為替レートを取得できません。"
            " この機械で動かすなら pip install requests、"
            " レートが分かっているなら --rate 24.09 のように明示してください。"
        )

    try:
        r = requests.get(API_URL, timeout=10)
        r.raise_for_status()
        rates = r.json()["rates"]
        jpy = rates["JPY"]          # 欠けていれば KeyError → 下で中止する
        usd = rates.get("USD")
    except Exception as e:
        raise SystemExit(
            f"[ABORT] 為替レートを取得できませんでした（{type(e).__name__}: {e}）。"
            " 誤ったレートで price_jpy を書き換えないため中止します。"
            " レートが分かっているなら --rate 24.09 のように明示してください。"
        )

    return {"JPY": _check(jpy, "API"), "USD": usd}
