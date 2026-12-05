"""unionkingdom 各商品の Yupoo アルバム説明欄から taobao 商品リンクを抽出し、
purchase / kakobuy を taobao ベースに張り替える。価格・在庫を後段で取得可能にする。
"""
import asyncio, re, json, urllib.parse
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).parent
PRODUCTS = ROOT / "products.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
AFFCODE = "a235412"

def kakobuy_wrap(taobao_url: str) -> str:
    enc = urllib.parse.quote(taobao_url, safe="")
    return f"https://www.kakobuy.com/item/details?url={enc}&affcode={AFFCODE}"

async def main():
    data = json.loads(PRODUCTS.read_text(encoding="utf-8"))
    targets = [p for p in data["products"] if p.get("seller") == "unionkingdom" and p.get("yupoo")]
    print(f"対象 {len(targets)} 件")
    ok = miss = 0
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=True)
        pg = await (await b.new_context(user_agent=UA, locale="zh-CN")).new_page()
        for i, p in enumerate(targets, 1):
            try:
                await pg.goto(p["yupoo"], wait_until="domcontentloaded", timeout=45000)
                await asyncio.sleep(2.2)
                html = await pg.content()
            except Exception as e:
                print(f"[{i}/{len(targets)}] ERR {str(e)[:40]}"); miss += 1; continue
            m = re.findall(r'https?://item\.taobao\.com/item\.htm[^\s"\'<>]*id=\d+', html)
            if not m:
                miss += 1
                print(f"[{i}/{len(targets)}] -- taobaoリンクなし: {p.get('title','')[:40]}")
                continue
            tb = m[0].replace("&amp;", "&")
            p["purchase"] = tb
            p["kakobuy"] = kakobuy_wrap(tb)
            p["price_cny"] = None
            p["price_jpy"] = None
            p.pop("sku_fetched", None)   # 在庫を取り直せるように
            p.pop("skus", None)
            ok += 1
            print(f"[{i}/{len(targets)}] OK id={re.search(r'id=(\d+)', tb).group(1)}")
            if i % 10 == 0:
                PRODUCTS.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        await b.close()
    PRODUCTS.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\n完了: taobao紐付け {ok} 件 / 失敗 {miss} 件")

if __name__ == "__main__":
    asyncio.run(main())
