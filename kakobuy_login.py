#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kakobuy ログインセッション保存ツール（1回だけ手動実行）。

使い方:
    ! python kakobuy_login.py

ブラウザが開くので Kakobuy にログインしてください。
ログインを検出すると自動的に kakobuy_auth.json に保存します。
（手動で閉じても、検出済みなら保存されます）
"""
import asyncio, time
from pathlib import Path
from playwright.async_api import async_playwright

AUTH_FILE = Path(__file__).parent / "kakobuy_auth.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
LOGIN_COOKIE_HINT = ("token", "session", "uid", "auth", "login", "member", "user")
TIMEOUT_SEC = 420  # 7分


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=False)
        ctx = await browser.new_context(user_agent=UA, locale="zh-CN")
        page = await ctx.new_page()
        await page.goto("https://www.kakobuy.com/", wait_until="load", timeout=60_000)

        print("=" * 60)
        print(" Kakobuy にログインしてください。")
        print(" ログインを検出すると自動で kakobuy_auth.json に保存します。")
        print(" （最大 7 分待機します）")
        print("=" * 60, flush=True)

        baseline = {c["name"] for c in await ctx.cookies()}
        start = time.time()
        saved = False
        while time.time() - start < TIMEOUT_SEC:
            await asyncio.sleep(3)
            try:
                cookies = await ctx.cookies()
            except Exception:
                break  # ブラウザが閉じられた
            new_auth = [
                c for c in cookies
                if c["name"] not in baseline
                and any(h in c["name"].lower() for h in LOGIN_COOKIE_HINT)
                and len(str(c.get("value", ""))) > 8
            ]
            if new_auth:
                # ログイン直後の追加トークンも拾うため少し待って保存
                await asyncio.sleep(4)
                await ctx.storage_state(path=str(AUTH_FILE))
                print(f"\n✓ ログイン検出 → 保存しました: {AUTH_FILE}")
                print(f"  認証クッキー: {[c['name'] for c in new_auth]}", flush=True)
                saved = True
                break

        if not saved:
            # 念のため最終保存（ユーザーがログイン済みだが検出漏れの場合に備える）
            try:
                await ctx.storage_state(path=str(AUTH_FILE))
                print(f"\n△ 自動検出できませんでしたが、現状のセッションを保存しました: {AUTH_FILE}")
                print("  （ログイン済みであればこれで動作します）", flush=True)
            except Exception:
                print("\n✗ 保存できませんでした。再実行してください。", flush=True)

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
