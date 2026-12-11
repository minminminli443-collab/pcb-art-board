"""生成两张无版权示例线稿（自绘，纯几何），用来跑通并展示整条链路。

    python examples/make_sample.py
    python scripts/make_board.py --front examples/lineart_front.png \\
        --back examples/lineart_back.png --out examples/sample-board

设计原则：只用圆、椭圆、弧和线段拼，没有外部素材，没有字体，任何人都能重跑出一模一样的图。
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw

W, H = 1600, 1200
LW = 5  # 线宽，约等于 0.3 mm


def star(d, cx, cy, r, turn=0.0):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + turn + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.42
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    d.line(pts + [pts[0]], fill=0, width=LW, joint="curve")


def cat(d):
    # 头
    d.ellipse((610, 250, 990, 590), outline=0, width=LW)
    # 耳朵
    d.line([(628, 330), (600, 168), (742, 268), (628, 330)], fill=0, width=LW, joint="curve")
    d.line([(972, 330), (1000, 168), (858, 268), (972, 330)], fill=0, width=LW, joint="curve")
    # 眼睛
    for cx in (700, 900):
        d.ellipse((cx - 34, 396, cx + 34, 464), outline=0, width=LW)
        d.ellipse((cx - 12, 420, cx + 12, 444), fill=0)
    # 鼻子与嘴
    d.line([(800, 470), (776, 494), (824, 494), (800, 470)], fill=0, width=LW, joint="curve")
    d.arc((770, 470, 830, 520), 20, 160, fill=0, width=LW)
    # 胡须
    for dy in (-16, 8, 32):
        d.line([(700, 500 + dy), (560, 486 + dy)], fill=0, width=LW)
        d.line([(900, 500 + dy), (1040, 486 + dy)], fill=0, width=LW)
    # 身体
    d.ellipse((660, 560, 940, 980), outline=0, width=LW)
    # 前爪
    d.arc((700, 900, 780, 1000), 0, 180, fill=0, width=LW)
    d.arc((820, 900, 900, 1000), 0, 180, fill=0, width=LW)
    # 尾巴
    d.line([(930, 900), (1080, 940), (1150, 860), (1100, 780)], fill=0, width=LW, joint="curve")
    # 胸口花纹
    d.arc((760, 600, 840, 700), 200, 340, fill=0, width=LW)


def moon_and_stars(d):
    # 月牙：外弧 + 内弧
    cx, cy, r = 780, 600, 300
    outer = [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a)))
             for a in range(60, 301, 4)]
    ix, iy, ir = 900, 600, 300
    inner = [(ix + ir * math.cos(math.radians(a)), iy + ir * math.sin(math.radians(a)))
             for a in range(300, 59, -4)]
    d.line(outer + inner + [outer[0]], fill=0, width=LW, joint="curve")
    # 星星
    stars = [(430, 320, 70), (1210, 360, 54), (1180, 880, 80), (400, 860, 46), (800, 1050, 38)]
    for i, (x, y, r0) in enumerate(stars):
        star(d, x, y, r0, turn=i * 0.3)


def main():
    out = Path(__file__).resolve().parent
    for name, painter in (("lineart_front.png", cat), ("lineart_back.png", moon_and_stars)):
        img = Image.new("L", (W, H), 255)
        painter(ImageDraw.Draw(img))
        img.save(out / name)
        print(f"{name}: {W}x{H}")


if __name__ == "__main__":
    main()