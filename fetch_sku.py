#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kakobuy から 各商品の (色 × サイズ) と在庫を取得し products.json に追記。

前提: kakobuy_auth.json（ログインセッション）が必要。
      → 無ければ `python kakobuy_login.py` で作成。

取得結果は各商品に以下を追記:
  "colors": [{"name": "レトロブラック", "img": "https://..."}],
  "sizes":  ["XS","S","M","L","XL"],
  "skus":   [{"color": "レトロブラック", "size": "M", "stock": 200}],
  "sku_fetched": "2026-06-24T..."  (取得済みマーカー)

使い方:
  python fetch_sku.py --limit 5                 # 動作確認(5件)
  python fetch_sku.py --category HOODIES        # カテゴリ指定
  python fetch_sku.py --seller kdi220
  python fetch_sku.py --concurrency 3           # 並列数
  python fetch_sku.py --headful                 # ブラウザ表示(デバッグ)
"""
import asyncio, json, argparse, time, sys, re
from pathlib import Path
from datetime import datetime
from playwright.async_api import async_playwright

ROOT = Path(__file__).parent
PRODUCTS = ROOT / "products.json"
AUTH = ROOT / "kakobuy_auth.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# サイズ展開があるカテゴリ（服・靴）。他(バッグ/財布/小物)は One Size 扱いで対象外。
SIZE_CATEGORIES = {
    "T-SHIRTS", "HOODIES", "JACKETS", "PANTS", "JEANS", "SWEATERS",
    "SHORTS", "TOPS", "SHIRTS", "SNEAKERS",
}

SIZE_LABEL = re.compile(r"サイズ|尺[码碼]|size", re.I)
COLOR_LABEL = re.compile(r"[色色]|颜色|カラー|color", re.I)
CODE_RE = re.compile(r"[A-Za-z]{1,3}\d{3,6}[A-Za-z]?")

def extract_code(title):
    """商品タイトルから型番/カラーコード(例 FV8425, TH3541)を抽出。"""
    if not title:
        return None
    m = CODE_RE.findall(title)
    return m[0] if m else None

# ページ内: 各SKUグループ(行)の構造を取得
JS_GROUPS = r"""
() => {
  const groups = [];
  document.querySelectorAll('.item-props .row').forEach(row => {
    const label = (row.querySelector('.title') ? row.querySelector('.title').innerText : '').trim();
    const opts = [];
    row.querySelectorAll('.spec').forEach((e, i) => {
      const img = e.querySelector('img');
      opts.push({
        idx: i,
        name: (e.getAttribute('title') || (e.innerText || '').trim() || '').trim(),
        img: img ? img.src : '',
        disabled: /disabled|no-?stock|sold|sellout/i.test(e.className),
      });
    });
    groups.push({label, opts});
  });
  return groups;
}
"""

# 在庫(ストック)読み取り: 数量inputのmax属性 or 「ストック :N」テキスト
JS_STOCK = r"""
() => {
  const inp = document.querySelector('.count input, input[type=number]');
  let mx = null;
  if (inp && inp.max) { const v = parseInt(inp.max); if (!isNaN(v)) mx = v; }
  let txt = null;
  const sc = document.querySelector('.sku-content');
  if (sc) {
    const m = (sc.innerText || '').match(/(?:ストック|库存|在庫|stock)\s*[:：]\s*(\d+)/i);
    if (m) txt = parseInt(m[1]);
  }
  return {max: mx, txt: txt};
}
"""


JS_DISMISS = r"""
() => {
  // 同意ダイアログ「に同意」をクリック
  document.querySelectorAll('button, .el-button, span').forEach(e => {
    const t = (e.innerText || '').trim();
    if (t === 'に同意' || t === '同意' || /^(agree|accept)$/i.test(t)) e.click();
  });
  // Risk Reminder 等のモーダルを閉じる
  document.querySelectorAll('.ant-modal-close, .ant-modal-close-x, .el-dialog__headerbtn, .el-dialog__close').forEach(e => e.click());
}
"""

async def dismiss_modals(page):
    """Risk Reminder / 同意ダイアログ等の妨害モーダルを閉じる。"""
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass
    try:
        await page.evaluate(JS_DISMISS)
    except Exception:
        pass


async def scrape_one(page, product):
    """1商品の colors/sizes/skus を返す。失敗時は None。

    タイトルの色コードが kakobuy の色名にマッチすれば、その色のみを選択して
    サイズ別在庫を取得（カラーウェイ別商品の重複・バリアント爆発を防ぐ）。
    マッチしなければ 色×サイズ の全組合せ（真の複数色商品）。
    """
    url = product.get("kakobuy") or ""
    await page.goto(url, wait_until="load", timeout=45_000)
    try:
        await page.wait_for_selector(".item-props", timeout=12_000)
    except Exception:
        return None
    await asyncio.sleep(2)
    await dismiss_modals(page)      # 妨害モーダルを閉じる
    await asyncio.sleep(0.5)

    groups = await page.evaluate(JS_GROUPS)
    if not groups:
        return None

    size_g = next((g for g in groups if SIZE_LABEL.search(g["label"])), None)
    color_g = next((g for g in groups if COLOR_LABEL.search(g["label"]) and g is not size_g), None)

    sizes = [o["name"] for o in size_g["opts"]] if size_g else []
    colors = [{"name": o["name"], "img": o["img"]} for o in color_g["opts"]] if color_g else []

    rows = await page.query_selector_all(".item-props .row")
    row_specs = [await row.query_selector_all(".spec") for row in rows]
    size_ri = next((i for i, g in enumerate(groups) if g is size_g), None)
    color_ri = next((i for i, g in enumerate(groups) if g is color_g), None)

    size_opts = size_g["opts"] if size_g else [None]
    color_opts = color_g["opts"] if color_g else [None]

    # ── タイトル色コードで対象カラーを1色に絞る ──
    code = extract_code(product.get("title", ""))
    color_indices = list(range(len(color_opts)))
    matched_single = False
    if color_g and code:
        norm = code.upper().replace(" ", "")
        m = [i for i, o in enumerate(color_g["opts"])
             if norm in (o["name"] or "").upper().replace(" ", "")]
        if not m:
            # 数字部分でフォールバック（例 FX0494 ⇄ FZ0494 を 0494 で照合）
            digits = re.sub(r"\D", "", code)
            if len(digits) >= 4:
                m = [i for i, o in enumerate(color_g["opts"])
                     if digits in re.sub(r"\D", "", o["name"] or "")]
        if m:
            color_indices = [m[0]]
            matched_single = True

    # 爆発ガード: 色が多く(>3)マッチしない場合はサイズのみ出力。
    # ただし在庫は色+サイズ両方を選ばないと表示されないため、代表として
    # 「最初の有効な色」を選択して在庫を読む（出力skusの色はNoneのまま）。
    guard_size_only = False
    if color_g and not matched_single and len(color_opts) > 3:
        first_ci = next((i for i, o in enumerate(color_opts)
                         if o and not o.get("disabled")), 0)
        color_indices = [first_ci]   # 在庫読み取り用に1色だけ選択
        colors = []                  # 色オプションは出さない（サイズのみ）
        guard_size_only = True

    skus = []
    for ci in color_indices:
        copt = color_opts[ci] if ci is not None else None
        rec_color = None if guard_size_only else (copt["name"] if copt else None)
        if color_ri is not None and copt is not None and ci < len(row_specs[color_ri]):
            try:
                await row_specs[color_ri][ci].click(timeout=2500)
                await asyncio.sleep(0.5)
            except Exception:
                pass
        for si, sopt in enumerate(size_opts):
            if sopt is not None and sopt.get("disabled"):
                skus.append({"color": rec_color,
                             "size": sopt["name"], "stock": 0})
                continue
            if size_ri is not None and sopt is not None and si < len(row_specs[size_ri]):
                try:
                    await row_specs[size_ri][si].click(timeout=2500)
                except Exception:
                    pass
            await asyncio.sleep(0.45)
            st = await page.evaluate(JS_STOCK)
            stock = st["max"] if st["max"] is not None else st["txt"]
            skus.append({
                "color": rec_color,
                "size": sopt["name"] if sopt else None,
                "stock": stock if stock is not None else 0,
            })

    # 単色マッチ時は colors もその1色に絞る（Shopifyはサイズのみバリアントに）
    if matched_single:
        colors = [{"name": color_opts[color_indices[0]]["name"],
                   "img": color_opts[color_indices[0]]["img"]}]

    return {"colors": colors, "sizes": sizes, "skus": skus, "matched_color": matched_single}


async def worker(name, queue, context, results, stats):
    page = await context.new_page()
    try:
        while True:
            try:
                idx, p = queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            title = (p.get("title", "") or "")[:36]
            try:
                data = await asyncio.wait_for(scrape_one(page, p), timeout=120)
            except Exception as e:
                data = None
            if data and (data["skus"]):
                results[idx] = data
                stats["ok"] += 1
                instock = sum(1 for s in data["skus"] if (s["stock"] or 0) > 0)
                print(f"[{stats['ok']+stats['ng']}/{stats['total']}] OK  {title:36} "
                      f"colors={len(data['colors'])} sizes={len(data['sizes'])} "
                      f"skus={len(data['skus'])} (在庫あり{instock})", flush=True)
            else:
                stats["ng"] += 1
                print(f"[{stats['ok']+stats['ng']}/{stats['total']}] --  {title:36} (取得なし)", flush=True)
    finally:
        await page.close()


def load_products():
    return json.loads(PRODUCTS.read_text(encoding="utf-8"))


def save_products(data):
    PRODUCTS.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--category")
    ap.add_argument("--seller")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--headful", action="store_true")
    ap.add_argument("--refetch", action="store_true", help="取得済みも再取得")
    ap.add_argument("--refetch-zero", action="store_true",
                    help="取得済みのうち全SKU在庫0の商品だけ再取得")
    ap.add_argument("--all-categories", action="store_true", help="サイズ対象カテゴリ以外も含める")
    args = ap.parse_args()

    if not AUTH.exists():
        print("✗ kakobuy_auth.json がありません。先に `python kakobuy_login.py` を実行してください。")
        sys.exit(1)

    data = load_products()
    products = data["products"]

    # 対象抽出
    targets = []
    for i, p in enumerate(products):
        if not p.get("kakobuy"):
            continue
        if args.category and p.get("type") != args.category:
            continue
        if args.seller and p.get("seller") != args.seller:
            continue
        if not args.all_categories and p.get("type") not in SIZE_CATEGORIES:
            continue
        if p.get("sku_fetched") and not args.refetch:
            if args.refetch_zero:
                sk = p.get("skus") or []
                if not (sk and all((s.get("stock") or 0) <= 0 for s in sk)):
                    continue          # 在庫ありは対象外（全0のみ再取得）
            else:
                continue
        targets.append((i, p))
    if args.limit:
        targets = targets[:args.limit]

    if not targets:
        print("対象商品なし（全て取得済みかフィルタで0件）")
        return

    print(f"対象 {len(targets)} 件 / 並列 {args.concurrency} / "
          f"カテゴリ={'全' if args.all_categories else 'サイズ対象のみ'}")

    queue = asyncio.Queue()
    for t in targets:
        queue.put_nowait(t)
    results = {}
    stats = {"ok": 0, "ng": 0, "total": len(targets)}

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=not args.headful)
        context = await browser.new_context(user_agent=UA, locale="zh-CN",
                                            storage_state=str(AUTH))
        # チェックポイント保存タスク
        async def checkpoint():
            while stats["ok"] + stats["ng"] < stats["total"]:
                await asyncio.sleep(30)
                _apply_and_save(data, products, results)
        cp = asyncio.create_task(checkpoint())

        workers = [asyncio.create_task(worker(f"w{i}", queue, context, results, stats))
                   for i in range(args.concurrency)]
        await asyncio.gather(*workers)
        cp.cancel()
        await browser.close()

    _apply_and_save(data, products, results)
    print(f"\n完了: 成功 {stats['ok']} / 失敗 {stats['ng']} / 合計 {stats['total']}")


def _apply_and_save(data, products, results):
    now = datetime.now().isoformat(timespec="seconds")
    for idx, d in results.items():
        products[idx]["colors"] = d["colors"]
        products[idx]["sizes"] = d["sizes"]
        products[idx]["skus"] = d["skus"]
        products[idx]["sku_fetched"] = now
    save_products(data)


if __name__ == "__main__":
    asyncio.run(main())
