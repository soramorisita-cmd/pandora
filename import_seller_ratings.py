"""優秀セラーリスト（xlsx）→ data/seller-ratings.json

    python import_seller_ratings.py "D:\\ダウンロード\\優秀セラーリスト by Pandora Reps.xlsx"

xlsx は zip + XML なので標準ライブラリだけで読む（openpyxl を入れない）。
Cloudflare Pages のビルド環境に追加の依存を持ち込まないため、
build_static.py 側もこの JSON を読むだけにしてある。

シート構成（2026-12-19 の版で実測）:
    シート1  B=商品タイプ絵文字 C=セラー名 D=Yupoo(ハイパーリンク) E=人気カテゴリ
             F=品質評価 G=価格評価 H=総合評価 I=セラー情報      … 11行目から99件
    日本セラー  国内転売ヤーの寸評4件。**こちらは読まない。**
             実在の業者を名指しで批判する文面で、公開すると名誉毀損になりうる。
             載せる判断をしたときに、別の取り込み口を作る。

**セラー名は屋号ではなく表示名**（"Reps Master" / "CND ISALAND（Baymax）"）なので、
PANDORA 側の seller（= Yupoo のサブドメイン）とは一致しない。
突き合わせは Yupoo URL のサブドメインでやる。これが products.json の
seller と同じ値になる（repsmaster / tiger-official / 2335499519 …）。
"""
import json
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

M = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'

ROOT = Path(__file__).parent
OUT  = ROOT / "data" / "seller-ratings.json"

# 商品タイプの絵文字 → カタログ側の type。表示は絵文字のままだが、
# あとで /catalog?cat= に繋ぐときのためにここで決めておく。
TYPE_OF = {"👕": "apparel", "👟": "shoes", "👜": "bags"}


def _cells(z, sheet):
    """1シートを {'C11': '値'} の辞書と、{'D11': 'https://…'} のリンク表にする。"""
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        for si in ET.fromstring(z.read('xl/sharedStrings.xml')):
            shared.append(''.join(t.text or '' for t in si.iter(M + 't')))

    rel = {}
    relpath = f'xl/worksheets/_rels/{sheet}.rels'
    if relpath in z.namelist():
        for e in ET.fromstring(z.read(relpath)):
            rel[e.get('Id')] = e.get('Target')

    sh = ET.fromstring(z.read(f'xl/worksheets/{sheet}'))
    cells = {}
    for c in sh.iter(M + 'c'):
        t, v, isel = c.get('t'), c.find(M + 'v'), c.find(M + 'is')
        if t == 's' and v is not None:
            text = shared[int(v.text)]
        elif isel is not None:
            text = ''.join(x.text or '' for x in isel.iter(M + 't'))
        elif v is not None:
            text = v.text
        else:
            continue
        if text:
            cells[c.get('r')] = text

    links = {}
    for h in sh.iter(M + 'hyperlink'):
        links[h.get('ref')] = rel.get(h.get(R + 'id'), h.get('location', ''))
    return cells, links


def _slug_from_yupoo(url):
    """https://repsmaster.x.yupoo.com/albums → 'repsmaster'

    products.json の seller はこのサブドメインそのもの。URL が Yupoo でない
    （Instagram など）ときは突き合わせようがないので空で返す。
    """
    if not url:
        return ""
    host = urlparse(url).netloc.lower()
    if "yupoo.com" not in host:
        return ""
    return host.split(".")[0]


def _num(s):
    """'95.0' → 95。空や非数値は None。評価が無い行を 0点 と誤表示しないため。"""
    try:
        return int(round(float(s)))
    except (TypeError, ValueError):
        return None


def parse(xlsx_path):
    z = zipfile.ZipFile(xlsx_path)

    # シート名から対象を選ぶ。位置（sheet1.xml）で決め打ちすると、
    # 利用者がシートを並べ替えたときに黙って別のシートを読む。
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    rels = {e.get('Id'): e.get('Target')
            for e in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    target = None
    for s in wb.iter(M + 'sheet'):
        name = s.get('name')
        if name == "日本セラー":        # 名指しの寸評。取り込まない（冒頭の注を見ること）
            continue
        rid = s.get(R + 'id')
        target = rels.get(rid, '').split('/')[-1]
        break
    if not target:
        sys.exit("対象シートが見つかりません")

    cells, links = _cells(z, target)

    rows = []
    for ref in sorted(cells, key=lambda k: (int(re.sub(r'\D', '', k) or 0), k)):
        m = re.fullmatch(r'C(\d+)', ref)
        if not m:
            continue
        r = m.group(1)
        if int(r) < 11:                 # 10行目は見出し、それより上は装飾
            continue
        name = cells[ref].replace("\n", " ").strip()
        if not name:
            continue
        yupoo = links.get(f'D{r}', '')
        rows.append({
            "name":  name,
            "slug":  _slug_from_yupoo(yupoo),
            "type":  TYPE_OF.get((cells.get(f'B{r}') or "").strip(), ""),
            "icon":  (cells.get(f'B{r}') or "").strip(),
            "cat":   (cells.get(f'E{r}') or "").replace("\n", " ").strip(),
            "q":     _num(cells.get(f'F{r}')),
            "p":     _num(cells.get(f'G{r}')),
            "total": _num(cells.get(f'H{r}')),
            "note":  (cells.get(f'I{r}') or "").replace("\n", "").strip(),
            "yupoo": yupoo,
        })

    # 総合評価の高い順。同点は品質優先。評価の無い行は最後。
    rows.sort(key=lambda d: (-(d["total"] or -1), -(d["q"] or -1), d["name"]))
    return rows


def main():
    if len(sys.argv) < 2:
        sys.exit(f"使い方: python {Path(__file__).name} <優秀セラーリスト.xlsx>")
    rows = parse(sys.argv[1])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps({"sellers": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    matched = sum(1 for r in rows if r["slug"])
    print(f"[ratings] {len(rows)} セラー → {OUT}")
    print(f"  Yupoo URL から屋号を取れたもの: {matched} / {len(rows)}")
    print(f"  取れなかったもの: {[r['name'] for r in rows if not r['slug']] or 'なし'}")


if __name__ == "__main__":
    main()
