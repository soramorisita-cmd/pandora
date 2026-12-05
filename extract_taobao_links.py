"""unionkingdom 各アルバムの説明欄から taobao 商品リンクを抽出する調査スクリプト。"""
import asyncio, re, sys, json
from playwright.async_api import async_playwright

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"

async def main(urls):
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=True)
        ctx = await b.new_context(user_agent=UA, locale="zh-CN")
        pg = await ctx.new_page()
        hit = 0
        for u in urls:
            try:
                await pg.goto(u, wait_until="domcontentloaded", timeout=45000)
                await asyncio.sleep(2.5)
                html = await pg.content()
            except Exception as e:
                print("ERR", u, str(e)[:40]); continue
            m = re.findall(r'https?://item\.taobao\.com/item\.htm[^\s"\'<>]*id=\d+', html)
            tb = m[0] if m else None
            if tb:
                hit += 1
            aid = u.split("/albums/")[1][:12] if "/albums/" in u else u[-12:]
            print(("OK " if tb else "-- "), aid, "->", (tb[:75] if tb else "taobaoリンクなし"))
        print("\n%d/%d で taobaoリンク抽出成功" % (hit, len(urls)))
        await b.close()

if __name__ == "__main__":
    urls = [l.strip() for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
    asyncio.run(main(urls))
