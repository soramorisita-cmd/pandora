"""Kakobuy 商品ページから価格(CNY)を読み取り price_cny/price_jpy を付与する。
taobao直接スクレイプが失敗するセラー(unionkingdom等)向け。Kakobuyセッション利用。
"""
import asyncio, re, json, argparse
from pathlib import Path
from playwright.async_api import async_playwright
from fetch_prices import fetch_rates, price_stamp

ROOT = Path(__file__).parent
PRODUCTS = ROOT / "products.json"
AUTH = ROOT / "kakobuy_auth.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"

JS_PRICE = r"""
() => {
  const cand = [];
  for (const s of ['.sku-price','.price','.detail-price','.item-price','.product-price']) {
    const e = document.querySelector(s);
    if (e) cand.push(e.innerText || '');
  }
  for (const txt of cand) {
    const m = txt.match(/[¥￥]\s?([\d][\d,\.]*)/);
    if (m) { const v = parseFloat(m[1].replace(/,/g,'')); if (v > 0) return v; }
  }
  return null;
}
"""

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seller", required=True)
    ap.add_argument("--concurrency", type=int, default=2)
    args = ap.parse_args()

    rate = fetch_rates()
    print(f"[rate] 1 CNY = {rate:.2f} JPY")
    data = json.loads(PRODUCTS.read_text(encoding="utf-8"))
    targets = [p for p in data["products"]
               if p.get("seller") == args.seller and not p.get("price_jpy") and p.get("kakobuy")]
    print(f"対象 {len(targets)} 件 / 並列 {args.concurrency}")

    q = asyncio.Queue()
    for p in targets:
        q.put_nowait(p)
    stats = {"ok": 0, "ng": 0, "n": 0}

    async def worker(ctx):
        pg = await ctx.new_page()
        while not q.empty():
            p = await q.get()
            stats["n"] += 1
            cny = None
            try:
                await pg.goto(p["kakobuy"], wait_until="load", timeout=45000)
                for _ in range(12):              # 価格は遅延ロード → 最大~12秒ポーリング
                    await asyncio.sleep(1.0)
                    cny = await pg.evaluate(JS_PRICE)
                    if cny:
                        break
            except Exception:
                cny = None
            if cny:
                p["price_cny"] = round(cny, 2)
                p["price_jpy"] = round(cny * rate)
                p["price_updated"] = price_stamp()
                stats["ok"] += 1
                print(f"[{stats['n']}/{len(targets)}] OK ¥cny{cny} -> ¥{p['price_jpy']} {p.get('title','')[:34]}")
            else:
                stats["ng"] += 1
                print(f"[{stats['n']}/{len(targets)}] -- 価格読めず {p.get('title','')[:34]}")
            if stats["n"] % 10 == 0:
                PRODUCTS.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        await pg.close()

    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=True)
        ctx = await b.new_context(user_agent=UA, locale="zh-CN", storage_state=str(AUTH))
        await asyncio.gather(*[worker(ctx) for _ in range(args.concurrency)])
        await b.close()

    PRODUCTS.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\n完了: 価格取得 {stats['ok']} / 失敗 {stats['ng']} / 計 {len(targets)}")

if __name__ == "__main__":
    asyncio.run(main())
