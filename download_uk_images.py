"""unionkingdom の Yupoo画像のみを R2 へ移送し products.json の image を R2 URL に更新。
既存 download_images.download_image(Yupoo DL→R2アップ→R2 URL返却) を再利用。
"""
import json
from pathlib import Path
from download_images import download_image

PRODUCTS = Path("products.json")
d = json.loads(PRODUCTS.read_text(encoding="utf-8"))
targets = [p for p in d["products"]
           if p.get("seller") == "unionkingdom"
           and isinstance(p.get("image"), str)
           and "photo.yupoo" in p["image"]]
print(f"対象 {len(targets)} 件")
ok = ng = 0
for i, p in enumerate(targets, 1):
    r2 = download_image(p["image"])
    if r2:
        p["image"] = r2
        ok += 1
        print(f"[{i}/{len(targets)}] OK -> {r2.split('/')[-1]}")
    else:
        ng += 1
        print(f"[{i}/{len(targets)}] -- 失敗 {p['image'][:60]}")
    if i % 15 == 0:
        PRODUCTS.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
PRODUCTS.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(f"\n完了: R2移送 {ok} / 失敗 {ng}")
