"""ホーム画面用アイコンを作る（1回だけ動かせばよい）。色を変えたいときは C1/C2 を書き換える。"""
import math
from pathlib import Path
from PIL import Image, ImageDraw

C1, C2 = (31, 111, 235), (210, 153, 34)  # 青→金
OUT = Path(__file__).resolve().parent.parent / "oshikatsu" / "assets"


def icon(size: int) -> Image.Image:
    big = size * 4
    img = Image.new("RGB", (big, big))
    px = img.load()
    for y in range(big):
        for x in range(big):
            t = (x + y) / (2 * big)
            px[x, y] = tuple(int(C1[i] + (C2[i] - C1[i]) * t) for i in range(3))
    d = ImageDraw.Draw(img)
    cx, cy, r1, r2 = big / 2, big * 0.52, big * 0.32, big * 0.13
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        r = r1 if i % 2 == 0 else r2
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    d.polygon(pts, fill=(255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


OUT.mkdir(parents=True, exist_ok=True)
for s in (180, 192, 512):
    icon(s).save(OUT / f"icon-{s}.png", optimize=True)
print("saved to", OUT)
