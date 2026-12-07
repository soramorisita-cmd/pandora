# -*- coding: utf-8 -*-
"""
add_product.py
──────────────
【scanモード】YupooカテゴリURLをスキャンしてブランド別JSONに保存
  python add_product.py scan "https://angelking47.x.yupoo.com/categories/5098470"

【importモード】data/フォルダのJSONを選んでサイトに反映
  python add_product.py import
  python add_product.py import --no-images
  python add_product.py import --no-push
"""

import argparse, json, re, subprocess, time, asyncio
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, urlparse, parse_qs, unquote

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from fx_rate import fetch_cny_rates

# ─────────────────── 設定 ───────────────────
DATA_DIR      = Path(__file__).parent / "data"
PRODUCTS_JSON = Path(__file__).parent / "products.json"
AFFCODE       = "a235412"
KAKOBUY_BASE  = "https://www.kakobuy.com/item/details"
CNY_TO_JPY    = None     # fetch_rates() が入れる。未取得のまま使うと require_rate() が止める
CNY_TO_USD    = 0.138

DATA_DIR.mkdir(exist_ok=True)

PURCHASE_DOMAINS = [
    "taobao.com", "1688.com", "weidian.com",
    "tmall.com", "detail.tmall.com", "pinduoduo.com", "jd.com",
]

# ─────────────────── 商品タイプ分類 ───────────────────
PRODUCT_TYPES = [
    ("SNEAKERS",     ["sneaker","shoe","jordan","dunk","air force","yeezy","kobe","lebron","vomero","samba","campus","ultraboost","foam runner","スニーカー","球鞋","运动鞋","篮球鞋","跑鞋","aj","nike air","new balance"]),
    ("HOODIES",      ["hoodie","hoody","hooded","zip hoodie","连帽卫衣","连帽","パーカ"]),
    ("JACKETS",      ["jacket","coat","shell","puffer","wind","ジャケット","外套","夹克","棉服","羽绒","棒球"]),
    ("SWEATERS",     ["sweater","crewneck","crew neck","knit","sweatshirt","pullover","圆领","卫衣","针织","毛衣"]),
    ("T-SHIRTS",     ["tee","t-shirt","t shirt","tank top","short sleeve","tシャツ","短袖","t恤"]),
    ("TOPS",         ["top","vest","polo","rugby","football","トップス","背心"]),
    ("SHIRTS",       ["shirt","flannel","oxford","button","シャツ","衬衫"]),
    ("SHORTS",       ["short","ショーツ","短裤","sweatshort","soccer short"]),
    ("PANTS",        ["pant","jogger","sweatpant","trouser","denim","jeans","卫裤","长裤","工装裤","运动裤"]),
    ("BAGS",         ["bag","tote","backpack","pack","pouch","バッグ","背包","挎包","包"]),
    ("ACCESSORIES",  ["cap","hat","beanie","sock","glove","keychain","belt","scarf","帽","袜","手套","钥匙","围巾"]),
]

# Yupooサブカテゴリ名 → PANDORAタイプ マッピング（小文字で比較）
SUBCATEGORY_MAP = {
    "tee": "T-SHIRTS", "t-shirt": "T-SHIRTS", "t shirt": "T-SHIRTS",
    "short sleeve": "T-SHIRTS", "jersey": "T-SHIRTS",
    "hoodie": "HOODIES", "hoody": "HOODIES", "zip hoodie": "HOODIES",
    "zip hood": "HOODIES", "hood": "HOODIES",
    "sweater": "SWEATERS", "crewneck": "SWEATERS", "crew": "SWEATERS",
    "sweatshirt": "SWEATERS", "knit": "SWEATERS",
    "jacket": "JACKETS", "coat": "JACKETS", "shell tracksuit": "JACKETS",
    "shell": "JACKETS", "puffer": "JACKETS", "windbreaker": "JACKETS",
    "bottoms": "PANTS", "pants": "PANTS", "jogger": "PANTS",
    "trousers": "PANTS", "jeans": "PANTS",
    "shorts": "SHORTS", "short": "SHORTS", "short tracksuit": "SHORTS",
    "tracksuit": "SWEATERS", "track": "SWEATERS",
    "shirt": "SHIRTS",
    "top": "TOPS", "vest": "TOPS", "polo": "TOPS",
    "bag": "BAGS", "backpack": "BAGS", "tote": "BAGS",
    "accessories": "ACCESSORIES", "wear accessories": "ACCESSORIES",
    "accessory": "ACCESSORIES", "cap": "ACCESSORIES", "hat": "ACCESSORIES",
    "beanie": "ACCESSORIES", "sock": "ACCESSORIES", "glove": "ACCESSORIES",
    "keychain": "ACCESSORIES",
    # スニーカー系
    "sneaker": "SNEAKERS", "sneakers": "SNEAKERS",
    "shoe": "SNEAKERS", "shoes": "SNEAKERS",
    "jordan": "SNEAKERS", "dunk": "SNEAKERS", "force": "SNEAKERS",
    "yeezy": "SNEAKERS", "boost": "SNEAKERS",
    "new balance": "SNEAKERS", "nb": "SNEAKERS",
    "kobe": "SNEAKERS", "lebron": "SNEAKERS",
    "slide": "SNEAKERS", "foam runner": "SNEAKERS",
    "sacai": "SNEAKERS", "vomero": "SNEAKERS",
    "campus": "SNEAKERS", "samba": "SNEAKERS", "sambas": "SNEAKERS",
    "ultraboost": "SNEAKERS", "ultra boost": "SNEAKERS",
    "balenciaga": "SNEAKERS", "runner": "SNEAKERS",
    "air max": "SNEAKERS", "airmax": "SNEAKERS",
}

def map_subcategory(name: str) -> str:
    """サブカテゴリ名をPANDORAタイプに変換（前方一致・部分一致）"""
    nl = name.lower().strip()
    # 完全一致優先
    if nl in SUBCATEGORY_MAP:
        return SUBCATEGORY_MAP[nl]
    # 前方一致（長いキーから試す）
    for key in sorted(SUBCATEGORY_MAP.keys(), key=len, reverse=True):
        if nl.startswith(key) or key in nl:
            return SUBCATEGORY_MAP[key]
    return None  # マッチなし → classify()にフォールバック

TYPE_COLORS = {
    "HOODIES":"FFF2CC","JACKETS":"FFE6CC","SWEATERS":"DDEBF7",
    "T-SHIRTS":"D9EAD3","TOPS":"EAD1DC","SHIRTS":"CCE5FF",
    "SHORTS":"D0E4F5","PANTS":"E6CCFF","BAGS":"D9D9D9",
    "ACCESSORIES":"F4CCCC","Other":"FFFFFF",
}

def classify(title: str) -> str:
    tl = title.lower()
    for ptype, keywords in PRODUCT_TYPES:
        for kw in keywords:
            if kw in tl:
                return ptype
    return "Other"

# ─────────────────── 為替レート ───────────────────
# 取得は fx_rate.py に集約した。取れなければ中止する（既定値へ落ちない）。
# 以前は except で定数 21.5 を使っていたため、API 障害中に商品を追加すると
# その商品だけ円価格が約1割安く入り、しかも警告1行しか出なかった。
# 同じ実装が fetch_prices.py にも写してあったので1本にまとめた。
# 経緯は fx_rate.py の docstring を見ること。
def fetch_rates():
    global CNY_TO_JPY, CNY_TO_USD
    rates = fetch_cny_rates()
    CNY_TO_JPY = rates["JPY"]
    if rates["USD"]:
        CNY_TO_USD = rates["USD"]
    print(f"💱 為替: 1CNY = {CNY_TO_JPY:.1f}円 / {CNY_TO_USD:.4f}USD")

def require_rate() -> float:
    """price_jpy を作る直前に呼ぶ。レート未取得なら書かずに止める。"""
    if CNY_TO_JPY is None:
        raise SystemExit(
            "[ABORT] 為替レートを取得しないまま price_jpy を作ろうとしました。"
            " fetch_rates() を先に呼ぶこと。"
        )
    return CNY_TO_JPY

def price_stamp() -> str:
    """価格を取得した日（UTC, YYYY-MM-DD）。fetch_prices.py と同じ形式。"""
    return time.strftime("%Y-%m-%d", time.gmtime())

# ─────────────────── URL処理 ───────────────────
def extract_purchase_url(url: str) -> str:
    if "yupoo.com/external" in url:
        parsed = urlparse(url)
        raw = parse_qs(parsed.query).get("url", [""])[0]
        return unquote(unquote(raw)).replace("&amp;", "&")
    return url

def to_kakobuy(url: str) -> str:
    return f"{KAKOBUY_BASE}?url={quote(url, safe='')}&affcode={AFFCODE}" if url else ""

def get_base_url(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"

def parse_yupoo_url(url: str) -> dict:
    m = re.match(r"https?://([^.]+)\.x\.yupoo\.com/(categories|albums)/(\d+)", url)
    if not m:
        raise ValueError(f"YupooのURLではありません: {url}")
    return {"seller": m.group(1), "url_type": m.group(2), "id": m.group(3)}

def brand_to_filename(brand: str) -> str:
    safe = re.sub(r'[\\/*?:"<>|]', "", brand).strip().replace(" ", "_")
    return safe + ".json"

# ─────────────────── スクレイパー ───────────────────
def extract_batch_from_title(title: str) -> str | None:
    """
    タイトルからバッチ名を抽出する。
    パターン1: 【PK】【M版】など 【】 内
    パターン2: 「G batch」「PK batch」など 【】 外のバッチ表記
    """
    # パターン1: 【バッチ名】
    brackets = re.findall(r'【([^】]+)】', title)
    for b in brackets:
        b = b.strip()
        # 価格パターン: 数字のみ、または 数字+yuan/元/Y/¥
        if re.match(r'^[\d,.\s]+(yuan|元|Y|¥|￥)?$', b, re.IGNORECASE): continue
        if re.match(r'^[¥￥][\d,.\s]+', b): continue
        if re.search(r'pre|order|sale', b, re.IGNORECASE): continue
        if re.match(r'^[A-Z]{1,3}\d{4,6}(-\d{1,4})?$', b): continue
        if re.match(r'^\d{4,}-', b): continue
        if len(b) > 15: continue
        return b

    # パターン2: 「XX batch」「XX Batch」形式（【】外）
    m = re.search(r'\b([A-Za-z0-9]+(?:\s+[A-Za-z0-9]+)?)\s+[Bb]atch\b', title)
    if m:
        candidate = m.group(1).strip()
        if not re.match(r'^[\d,]+$', candidate):
            return candidate + ' batch'

    return None

def scrape_subcategories(category_url: str, ctx, model: str = None) -> list[dict]:
    """
    カテゴリページのメインコンテンツに表示されているバッチボタンを取得する。
    'categories__box-right-category-item' クラスのリンクがページ固有のバッチ。
    フォールバック: yupoo-collapse-item の href で絞り込み。
    """
    base_url = get_base_url(category_url)
    parent_id_m = re.search(r"/categories/(\d+)", category_url)
    if not parent_id_m:
        return []
    parent_id = parent_id_m.group(1)

    page = ctx.new_page()
    try:
        page.goto(category_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        js = """
        (parentId) => {
            // 優先: メインコンテンツのバッチボタン（ページ固有）
            const mainButtons = Array.from(
                document.querySelectorAll('a.categories__box-right-category-item')
            );
            if (mainButtons.length > 0) {
                return mainButtons.map(a => ({
                    name: a.textContent.trim(),
                    href: a.getAttribute('href')
                }));
            }

            // フォールバック: yupoo-collapse-item の href で親IDを探す
            const items = Array.from(document.querySelectorAll('.yupoo-collapse-item'));
            const target = items.find(el =>
                (el.getAttribute('href') || '').includes('/categories/' + parentId)
            );
            if (!target) return [];
            const box = target.querySelector('.yupoo-collapse-content-box');
            if (!box) return [];
            return Array.from(box.querySelectorAll('a.yupoo-collapse-content-item'))
                .map(a => ({ name: a.textContent.trim(), href: a.getAttribute('href') }));
        }
        """
        results = page.evaluate(js, parent_id)
        print(f"   バッチ検出: {len(results)}件")
        for r in results[:5]:
            print(f"   → {r['name']}")
    except Exception as e:
        print(f"  ⚠ バッチ取得エラー: {e}")
        results = []
    finally:
        page.close()

    subcats = []
    seen = set()
    for item in results:
        href = item.get("href", "")
        name = item.get("name", "").strip()
        if not name or href in seen:
            continue
        seen.add(href)
        full_url = (base_url + href) if href.startswith("/") else href
        ptype = map_subcategory(name)
        subcats.append({"name": name, "url": full_url, "type": ptype})

    return subcats

def scrape_albums(category_url: str, ctx) -> list[dict]:
    albums = []
    base_url = get_base_url(category_url)
    page_num = 1
    while True:
        url  = f"{category_url}?page={page_num}" if page_num > 1 else category_url
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            time.sleep(2)
            html = page.content()
        finally:
            page.close()
        soup  = BeautifulSoup(html, "html.parser")
        links = soup.find_all("a", href=re.compile(r"/albums/\d+"))
        if not links:
            break
        seen = set()
        items = []
        for a in links:
            href = a.get("href", "")
            m    = re.search(r"/albums/(\d+)", href)
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            title   = a.get("title", "") or a.get_text(strip=True) or ""
            alb_url = base_url + href if href.startswith("/") else href
            items.append({"album_id": m.group(1), "title": title, "yupoo_url": alb_url})
        if not items:
            break
        albums.extend(items)
        print(f"   ページ{page_num}: {len(items)}件 (累計 {len(albums)}件)")
        pages_text = soup.find(string=re.compile(r"共\d+页"))
        if pages_text:
            total = re.search(r"共(\d+)页", str(pages_text))
            if total and page_num >= int(total.group(1)):
                break
        else:
            break
        page_num += 1
        if page_num > 20:
            break
    return albums

def scrape_taobao_link(album_url: str, ctx, retries=3):
    for attempt in range(1, retries+1):
        page = ctx.new_page()
        try:
            page.goto(album_url, wait_until="domcontentloaded", timeout=40000)
            time.sleep(2)
            html = page.content()
            soup = BeautifulSoup(html, "html.parser")
            for a in soup.find_all("a", href=True):
                h = a["href"]
                if "yupoo.com/external" in h:
                    return extract_purchase_url(h)
                if any(d in h for d in PURCHASE_DOMAINS):
                    return extract_purchase_url(h)
            pat = re.compile(
                r'https?://[^\s\'"<>]*(?:' +
                '|'.join(d.replace('.', r'\.') for d in PURCHASE_DOMAINS) +
                r')[^\s\'"<>]*'
            )
            found = pat.findall(soup.get_text())
            if found:
                return extract_purchase_url(found[0])
            hrefs = page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
            for h in hrefs:
                if "yupoo.com/external" in h:
                    return extract_purchase_url(h)
                if any(d in h for d in PURCHASE_DOMAINS):
                    return extract_purchase_url(h)
            return None
        except:
            if attempt < retries:
                time.sleep(attempt * 3)
        finally:
            page.close()
    return None


async def fetch_album_async(browser, alb: dict, sem: asyncio.Semaphore, idx: int, total: int):
    """非同期で1アルバムの購入リンクと画像を取得する"""
    async with sem:
        ctx = await browser.new_context()
        page = await ctx.new_page()
        try:
            await page.goto(alb["yupoo_url"], wait_until="domcontentloaded", timeout=40000)
            await asyncio.sleep(1.5)
            html = await page.content()
            soup = BeautifulSoup(html, "html.parser")

            # 購入リンク取得
            taobao = None
            for a in soup.find_all("a", href=True):
                h = a["href"]
                if "yupoo.com/external" in h:
                    taobao = extract_purchase_url(h); break
                if any(d in h for d in PURCHASE_DOMAINS):
                    taobao = extract_purchase_url(h); break
            if not taobao:
                pat = re.compile(
                    r'https?://[^\s\'"<>]*(?:' +
                    '|'.join(d.replace('.', r'\.') for d in PURCHASE_DOMAINS) +
                    r')[^\s\'"<>]*'
                )
                found = pat.findall(soup.get_text())
                if found:
                    taobao = extract_purchase_url(found[0])
            if not taobao:
                hrefs = await page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
                for h in hrefs:
                    if "yupoo.com/external" in h:
                        taobao = extract_purchase_url(h); break
                    if any(d in h for d in PURCHASE_DOMAINS):
                        taobao = extract_purchase_url(h); break

            alb["purchase"] = taobao or ""
            alb["kakobuy"]  = to_kakobuy(taobao) if taobao else ""

            # 画像取得
            if not alb.get("image"):
                hrefs_img = await page.eval_on_selector_all(
                    "img", "els => els.map(e => e.getAttribute('data-src') || e.src || '')"
                )
                for src in hrefs_img:
                    if src and ("photo.yupoo" in src or "uvd.yupoo" in src):
                        alb["image"] = src; break

            print(f"   [{idx:03d}/{total}] ✓ {alb['title'][:40]}", end="\r")
        except Exception as e:
            alb["purchase"] = ""
            alb["kakobuy"]  = ""
            print(f"   [{idx:03d}/{total}] ❌ {str(e)[:30]}", end="\r")
        finally:
            await page.close()
            await ctx.close()


async def fetch_all_albums_async(albums: list, workers: int = 5):
    """全アルバムを並列取得する（workers=同時接続数）"""
    from playwright.async_api import async_playwright
    sem = asyncio.Semaphore(workers)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        tasks = [
            fetch_album_async(browser, alb, sem, i+1, len(albums))
            for i, alb in enumerate(albums)
        ]
        await asyncio.gather(*tasks)
        await browser.close()


def scrape_purchase_product_name(purchase_url: str, ctx) -> str:
    """Taobao/Weidian/1688のページから商品名を取得してOther再分類に使用"""
    if not purchase_url:
        return ""
    page = ctx.new_page()
    try:
        page.goto(purchase_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)
        html = page.content()
        soup = BeautifulSoup(html, "html.parser")

        # ① <title>タグから取得（最も信頼性が高い）
        title_el = soup.find("title")
        if title_el:
            title = title_el.get_text(strip=True)
            # サイト名部分を除去（例: "商品名-淘宝网" → "商品名"）
            for sep in [" - 淘宝网", "-淘宝网", " - 微店", "- 微店", " | 1688"]:
                title = title.split(sep)[0]
            if len(title) > 3:
                return title.strip()

        # ② og:title メタタグから取得
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            return og["content"].strip()

        return ""
    except:
        return ""
    finally:
        page.close()


def reclassify_other(album: dict, ctx) -> str:
    """
    Otherに分類された商品をTaobao/Weidianの商品名で再分類する。
    既存カテゴリにマッチしない場合はOtherのまま返す。
    """
    purchase_url = album.get("purchase", "")
    if not purchase_url:
        return "Other"

    product_name = scrape_purchase_product_name(purchase_url, ctx)
    if not product_name:
        return "Other"

    new_type = classify(product_name)
    if new_type != "Other":
        return new_type

    return "Other"

def scrape_first_image(album_url: str, ctx) -> str:
    """アルバムの1枚目画像URLを取得"""
    page = ctx.new_page()
    try:
        page.goto(album_url, wait_until="networkidle", timeout=40000)
        time.sleep(2)

        # JS実行後のsrcを取得（lazy load対応）
        hrefs = page.eval_on_selector_all(
            "img",
            "els => els.map(e => e.getAttribute('data-src') || e.src || '')"
        )
        for src in hrefs:
            if src and ("photo.yupoo" in src or "uvd.yupoo" in src):
                return src

        # フォールバック: BeautifulSoup
        html = page.content()
        soup = BeautifulSoup(html, "html.parser")
        for img in soup.find_all("img"):
            src = img.get("data-src") or img.get("src") or ""
            if "photo.yupoo" in src or "uvd.yupoo" in src:
                return src
        return ""
    except:
        return ""
    finally:
        page.close()

# ─────────────────── ブランドJSON ───────────────────
def load_brand_json(brand: str) -> dict:
    path = DATA_DIR / brand_to_filename(brand)
    if path.exists():
        return json.loads(path.read_text("utf-8"))
    return {"brand": brand, "seller": "", "updated": "", "products": []}

def save_brand_json(data: dict):
    path = DATA_DIR / brand_to_filename(data["brand"])
    data["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    print(f"💾 JSON保存: {path.name}")

# ─────────────────── Excel出力 ───────────────────
THIN   = Side(style="thin", color="CCCCCC")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
H_FILL = PatternFill("solid", fgColor="1F3864")
H_FONT = Font(bold=True, color="FFFFFF", name="Arial", size=10)
HEADERS    = ["No.", "商品タイプ", "アルバムタイトル", "YupooURL", "TaobaoURL", "KakobuyURL", "価格(CNY)", "価格(JPY)"]
COL_WIDTHS = [5, 14, 50, 40, 45, 65, 10, 12]

def save_brand_excel(data: dict, path: Path):
    products = data["products"]
    wb = Workbook()
    ws = wb.active
    ws.title = "全件"
    ws.append(HEADERS)
    ws.row_dimensions[1].height = 22
    for c, (_, w) in enumerate(zip(HEADERS, COL_WIDTHS), 1):
        cell = ws.cell(1, c)
        cell.font = H_FONT
        cell.fill = H_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(c)].width = w

    for i, p in enumerate(products, 1):
        color = TYPE_COLORS.get(p.get("type", "Other"), "FFFFFF")
        fill  = PatternFill("solid", fgColor=color)
        vals  = [i, p.get("type","Other"), p["title"], p["yupoo_url"],
                 p.get("purchase") or "未取得",
                 p.get("kakobuy") or "未取得",
                 p.get("price_cny") or "―",
                 p.get("price_jpy") or "―"]
        for c, v in enumerate(vals, 1):
            cell = ws.cell(i+1, c, v)
            cell.font = Font(name="Arial", size=9)
            cell.alignment = Alignment(vertical="center")
            cell.fill = fill
            cell.border = BORDER
    ws.freeze_panes = "A2"

    groups = defaultdict(list)
    for p in products:
        groups[p.get("type", "Other")].append(p)

    for ptype, items in sorted(groups.items()):
        ws2 = wb.create_sheet(ptype[:31])
        ws2.append(HEADERS)
        ws2.row_dimensions[1].height = 22
        for c, (_, w) in enumerate(zip(HEADERS, COL_WIDTHS), 1):
            cell = ws2.cell(1, c)
            cell.font = H_FONT
            cell.fill = H_FILL
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = BORDER
            ws2.column_dimensions[get_column_letter(c)].width = w
        color = TYPE_COLORS.get(ptype, "FFFFFF")
        fill  = PatternFill("solid", fgColor=color)
        for i, p in enumerate(items, 1):
            vals = [i, p.get("type","Other"), p["title"], p["yupoo_url"],
                    p.get("purchase") or "未取得",
                    p.get("kakobuy") or "未取得",
                    p.get("price_cny") or "―",
                    p.get("price_jpy") or "―"]
            for c, v in enumerate(vals, 1):
                cell = ws2.cell(i+1, c, v)
                cell.font = Font(name="Arial", size=9)
                cell.alignment = Alignment(vertical="center")
                cell.fill = fill
                cell.border = BORDER
        ws2.freeze_panes = "A2"

    wb.save(str(path))
    print(f"📊 Excel保存: {path.name}")

# ─────────────────── products.json（サイト用）───────────────────
def load_site_products() -> list[dict]:
    if PRODUCTS_JSON.exists():
        return json.loads(PRODUCTS_JSON.read_text("utf-8")).get("products", [])
    return []

def save_site_products(products: list[dict]):
    out = {"updated": time.strftime("%Y-%m-%dT%H:%M:%S"), "count": len(products), "products": products}
    PRODUCTS_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2), "utf-8")

def dedup_key(p: dict) -> str:
    """重複判定キー。yupoo優先、無ければpid（非yupoo商品）、最後にpurchase。"""
    return (p.get("yupoo") or "").strip() or (p.get("pid") or "").strip() or (p.get("purchase") or "").strip()

def merge_to_site(existing: list, new_items: list) -> tuple:
    keys  = {dedup_key(p) for p in existing}
    added = 0
    for item in new_items:
        k = dedup_key(item)
        if k and k not in keys:
            existing.append(item)
            keys.add(k)
            added += 1
    return existing, added

def git_push(msg: str):
    repo = Path(__file__).parent
    for cmd in [["git","add","products.json"],["git","commit","-m",msg],["git","push"]]:
        r = subprocess.run(cmd, cwd=repo, capture_output=True, text=True)
        ok = r.returncode == 0 or "nothing to commit" in r.stdout
        print(f"  {'✓' if ok else '⚠'} {' '.join(cmd)}")

# ═══════════════════════════════════════════
#  SCAN モード
# ═══════════════════════════════════════════
def cmd_scan(url: str):
    info   = parse_yupoo_url(url)
    seller = info["seller"]

    brand = input("ブランド名を入力してください > ").strip()
    if not brand:
        print("ブランド名が空です")
        return

    model = input("モデル名を入力してください（スニーカーなど: AIR JORDAN 1 / スキップはEnter） > ").strip() or None
    if model:
        print(f"   モデル: {model} → 同モデルの商品はカタログで1枚のカードにグループ表示されます")

    fetch_rates()
    print(f"\n🔍 スキャン: {seller} / ブランド: {brand}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        )

        print("📂 サブカテゴリ確認中...")
        subcats = scrape_subcategories(url, ctx, model=model)

        if subcats:
            print(f"✅ バッチ検出: {len(subcats)}件")
            for sc in subcats:
                print(f"   {sc['name']:<25} → {sc['type'] or 'classify()'}")
            print()
            albums = []
            for sc in subcats:
                print(f"📂 [{sc['name']}] スキャン中...")
                sc_albums = scrape_albums(sc["url"], ctx)
                for a in sc_albums:
                    a["type"]  = sc["type"] or classify(a["title"])
                    a["batch"] = sc["name"]  # バッチ名はサブカテゴリ名から確実に取得
                albums.extend(sc_albums)
                print(f"   → {len(sc_albums)}件")
        else:
            print("📂 アルバム一覧取得中...")
            albums = scrape_albums(url, ctx)
            if not albums:
                print("❌ アルバムが取得できませんでした")
                browser.close()
                return
            for a in albums:
                a["type"] = classify(a["title"])

        if not albums:
            print("❌ アルバムが取得できませんでした")
            browser.close()
            return

        # 共通フィールド初期化
        for a in albums:
            a.setdefault("purchase",  None)
            a.setdefault("kakobuy",   None)
            a.setdefault("price_cny", None)
            a.setdefault("price_jpy", None)
            a.setdefault("image",     None)
            if model:
                a["model"] = model
            # バッチ未設定の場合のみタイトルから抽出（サブカテゴリ取得できなかった場合のフォールバック）
            if not a.get("batch") and not subcats:
                a["batch"] = extract_batch_from_title(a.get("title", ""))

        groups = defaultdict(list)
        for a in albums:
            groups[a["type"]].append(a)
        print(f"\n📊 自動分類結果（{len(albums)}件）:")
        for ptype, items in sorted(groups.items()):
            print(f"   {ptype:<14}: {len(items)}件")

        print(f"\n🔗 購入リンク・画像取得中（並列5件）...")
        import threading
        def run_async():
            asyncio.run(fetch_all_albums_async(albums, workers=5))
        t = threading.Thread(target=run_async)
        t.start()
        t.join()
        print()

        # Other再分類（Taobao/Weidianの商品名で再試行）
        others = [a for a in albums if a["type"] == "Other" and a.get("purchase")]
        if others:
            print(f"\n🔄 Other再分類中... ({len(others)}件)")
            reclassified = 0
            for i, alb in enumerate(others):
                print(f"   [{i+1:03d}/{len(others)}] {alb['title'][:40]}", end="\r")
                new_type = reclassify_other(alb, ctx)
                if new_type != "Other":
                    print(f"   ✅ [{new_type}] {alb['title'][:40]}")
                    alb["type"] = new_type
                    reclassified += 1
                time.sleep(0.8)
            print(f"\n   再分類成功: {reclassified}件 / Other残り: {len(others)-reclassified}件")

        ctx.close()
        browser.close()

    # ブランドJSONに保存
    data = load_brand_json(brand)
    data["brand"]  = brand
    data["seller"] = seller

    existing_ids = {p.get("album_id") for p in data["products"]}
    added = sum(1 for a in albums if a["album_id"] not in existing_ids)
    for a in albums:
        if a["album_id"] not in existing_ids:
            data["products"].append(a)

    save_brand_json(data)

    excel_path = DATA_DIR / brand_to_filename(brand).replace(".json", ".xlsx")
    save_brand_excel(data, excel_path)

    print(f"\n✅ 完了！")
    print(f"   新規: {added}件 / 合計: {len(data['products'])}件")
    print(f"   ファイル: data/{brand_to_filename(brand)}")
    print(f"\n📝 次のステップ:")
    print(f"   1. data/{excel_path.name} で分類を確認・修正")
    print(f"   2. python add_product.py import でサイトに反映")

# ═══════════════════════════════════════════
#  IMPORT モード
# ═══════════════════════════════════════════
def cmd_import(no_images: bool, no_push: bool):
    json_files = sorted(DATA_DIR.glob("*.json"))
    if not json_files:
        print(f"❌ data/ フォルダにJSONファイルがありません")
        return

    print(f"\n📂 利用可能なブランドデータ:")
    for i, f in enumerate(json_files, 1):
        data  = json.loads(f.read_text("utf-8"))
        count = len(data.get("products", []))
        print(f"  [{i}] {f.stem:<25} {count}件")
    print(f"  [A] 全て反映")

    sel = input("\n番号を選択（複数はカンマ区切り: 1,3）> ").strip().upper()

    if sel == "A":
        selected = json_files
    else:
        indices  = [int(x.strip())-1 for x in sel.split(",") if x.strip().isdigit()]
        selected = [json_files[i] for i in indices if 0 <= i < len(json_files)]

    if not selected:
        print("❌ 無効な選択")
        return

    print(f"\n📥 {len(selected)}ブランドをインポートします")
    all_new = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        )

        for f in selected:
            data     = json.loads(f.read_text("utf-8"))
            brand    = data["brand"]
            products = data["products"]
            print(f"\n🏷  {brand} ({len(products)}件)")

            for i, p in enumerate(products):
                print(f"  [{i+1:03d}/{len(products)}] {p['title'][:50]}", end="\r")
                if not no_images and not p.get("image"):
                    p["image"] = scrape_first_image(p["yupoo_url"], ctx)
                    time.sleep(0.5)

                all_new.append({
                    "seller":    data.get("seller", ""),
                    "brand":     brand,
                    "type":      p.get("type", "Other"),
                    "title":     p["title"],
                    "yupoo":     p["yupoo_url"],
                    "purchase":  p.get("purchase", ""),
                    "kakobuy":   p.get("kakobuy", ""),
                    "image":     p.get("image", ""),
                    "price_cny": p.get("price_cny"),
                    "price_jpy": p.get("price_jpy"),
                })

            data["products"] = products
            save_brand_json(data)
            print()

        ctx.close()
        browser.close()

    existing      = load_site_products()
    merged, added = merge_to_site(existing, all_new)
    save_site_products(merged)
    print(f"\n✅ {added}件追加（合計 {len(merged)}件）→ products.json")

    if added == 0:
        print("（全て重複のためスキップ）")
        return

    if not no_push:
        brands = ", ".join(f.stem for f in selected)
        print("\n📤 Git push...")
        git_push(f"add {brands}")
        print(f"\n🌐 約30秒後に反映: https://pandora-doj.pages.dev")
    else:
        print("\n反映するには: git add products.json && git commit -m 'update' && git push")

# ═══════════════════════════════════════════
#  URL モード（非yupooセラー：taobao/weidian/1688 直リンクから追加）
# ═══════════════════════════════════════════
UUFINDS_API     = "https://api.uufinds.com/open/api/convertUrl"
JADESHIP_ITEM   = "https://www.jadeship.com/item/{platform}/{item_id}"
PLATFORM_PREFIX = {"weidian": "w", "taobao": "t", "1688": "o"}

def detect_platform(url: str):
    """貼り付けURLから (platform, item_id) を抽出。taobao/weidian/1688/jadeship対応。"""
    u = url.strip()
    if "weidian" in u:
        m = re.search(r'itemI[dD][=/](\d+)', u) or re.search(r'/(\d{6,})', u)
        if m: return "weidian", m.group(1)
    if "taobao" in u or "tmall" in u:
        m = re.search(r'[?&]id=(\d+)', u) or re.search(r'/(\d{6,})', u)
        if m: return "taobao", m.group(1)
    if "1688" in u:
        m = re.search(r'offer/(\d+)', u) or re.search(r'[?&]id=(\d+)', u)
        if m: return "1688", m.group(1)
    m = re.search(r'jadeship\.com/item/(weidian|taobao|1688)/(\w+)', u)
    if m: return m.group(1), m.group(2)
    return None, None

def canonical_purchase_url(platform: str, item_id: str) -> str:
    return {
        "weidian": f"https://weidian.com/item.html?itemID={item_id}",
        "taobao":  f"https://item.taobao.com/item.htm?id={item_id}",
        "1688":    f"https://detail.1688.com/offer/{item_id}.html",
    }[platform]

def fetch_jadeship_meta(jade_url: str):
    """jadeship商品ページの og:title / og:image / og:description(価格) を取得。"""
    title = image = None
    price_cny = None
    try:
        r = requests.get(jade_url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        h = r.text
        def meta(prop):
            m = (re.search(r'<meta[^>]+(?:property|name)="' + re.escape(prop) + r'"[^>]*content="([^"]*)"', h)
                 or re.search(r'<meta[^>]+content="([^"]*)"[^>]*(?:property|name)="' + re.escape(prop) + r'"', h))
            return m.group(1) if m else None
        t = meta("og:title")
        if t:
            title = re.sub(r'\s*\|\s*JadeShip\.com\s*$', '', t).strip()
        image = meta("og:image")
        desc  = meta("og:description") or ""
        m = re.search(r'Price:\s*[¥￥]\s*([\d.]+)', desc)
        if m:
            price_cny = float(m.group(1))
    except Exception as e:
        print(f"   ⚠ jadeship取得失敗: {str(e)[:50]}")
    return title, image, price_cny

def fetch_uufinds_qc(original_url: str):
    """UUFinds変換APIでQCページURLとQC枚数を取得。"""
    try:
        r = requests.get(UUFINDS_API, params={"from": "pandora", "url": original_url}, timeout=20)
        j = r.json()
        if j.get("success") and j.get("result"):
            return j["result"].get("url", ""), j["result"].get("qcQuantity", 0)
    except Exception as e:
        print(f"   ⚠ uufinds取得失敗: {str(e)[:50]}")
    return "", 0

def cmd_url():
    brand = input("ブランド名 > ").strip()
    if not brand:
        print("❌ ブランド名が空です")
        return
    seller = input("セラー名（任意・Enterでスキップ） > ").strip()
    print("\n商品URLを貼り付けてください（taobao / weidian / 1688、複数行可、空行で終了）:")
    urls = []
    while True:
        try:
            line = input().strip()
        except EOFError:
            break
        if not line:
            break
        urls.append(line)
    if not urls:
        print("❌ URLがありません")
        return

    fetch_rates()
    print(f"\n🔗 {len(urls)}件を処理します（ブランド: {brand}）\n")

    new_products = []
    seen_pid = set()
    for i, u in enumerate(urls, 1):
        platform, item_id = detect_platform(u)
        if not platform:
            print(f"  [{i:03d}] ❌ 判定不可: {u[:60]}")
            continue
        pid = PLATFORM_PREFIX.get(platform, "x") + item_id
        if pid in seen_pid:
            print(f"  [{i:03d}] ⏭ 重複スキップ: {pid}")
            continue
        seen_pid.add(pid)

        jade    = JADESHIP_ITEM.format(platform=platform, item_id=item_id)
        kakobuy = to_kakobuy(jade)
        orig    = canonical_purchase_url(platform, item_id)
        title, image, price_cny = fetch_jadeship_meta(jade)
        qc_url, qc_qty = fetch_uufinds_qc(orig)

        title     = title or f"{brand} {item_id}"
        ptype     = classify(title)
        price_jpy = int(price_cny * require_rate()) if price_cny else None

        new_products.append({
            "seller":    seller,
            "brand":     brand,
            "type":      ptype,
            "title":     title,
            "yupoo":     "",
            "pid":       pid,
            "purchase":  jade,
            "kakobuy":   kakobuy,
            "qc":        qc_url,
            "qc_qty":    qc_qty,
            "image":     image or "",
            "price_cny": price_cny,
            "price_jpy": price_jpy,
            "price_updated": price_stamp() if price_cny else None,
            "model":     None,
            "batch":     None,
        })
        print(f"  [{i:03d}] ✓ [{ptype:<11}] {title[:38]:<38} ¥{price_cny or '?'} / QC:{qc_qty}")
        time.sleep(0.4)

    if not new_products:
        print("\n❌ 追加できる商品がありませんでした")
        return

    existing      = load_site_products()
    merged, added = merge_to_site(existing, new_products)
    save_site_products(merged)
    print(f"\n✅ {added}件をproducts.jsonに追加（合計 {len(merged)}件）")
    if added == 0:
        print("（全て重複のためスキップ）")
        return
    print("\n📝 次のステップ:")
    print("   1. python build_static.py で再ビルド")
    print("   2. git add -A && git commit && git push")

# ═══════════════════════════════════════════
#  エントリーポイント
# ═══════════════════════════════════════════
def main():
    parser = argparse.ArgumentParser(description="Pandora catalog tool")
    sub    = parser.add_subparsers(dest="mode")

    p_scan = sub.add_parser("scan", help="YupooURLをスキャンしてブランド別JSONに保存")
    p_scan.add_argument("url", help="YupooカテゴリURL")

    p_imp = sub.add_parser("import", help="data/のJSONを選んでサイトに反映")
    p_imp.add_argument("--no-images", action="store_true")
    p_imp.add_argument("--no-push",   action="store_true")

    sub.add_parser("url", help="taobao/weidian/1688の直リンクから追加（yupoo不要）")

    args = parser.parse_args()

    if args.mode == "scan":
        cmd_scan(args.url)
    elif args.mode == "import":
        cmd_import(getattr(args,"no_images",False), getattr(args,"no_push",False))
    elif args.mode == "url":
        cmd_url()
    else:
        parser.print_help()

if __name__ == "__main__":
    main()