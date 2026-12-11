"""线稿/原图 → 双面丝印 PCB 艺术板。

提线 → 自动排版 → 矢量化 → 导出 Gerber / DXF / SVG / 1-bit PNG + 预览 + 报告。

用法：
  python make_board.py --front 正面.png --back 背面.png --out out
  python make_board.py --front a.png b.png --size 100x70 --line 0.25 --shape ellipse
  python make_board.py --front 正面.png --no-frame --cut-watermark

产物（--out 目录下）：
  gerber/ art-F_Silkscreen.gto  art-B_Silkscreen.gbo  art-F_Cu.gtl  art-B_Cu.gbl  art-Edge_Cuts.gm1
  gerber.zip  下单包：上面 5 个文件平铺在 zip 根目录，直接传嘉立创
  正面_1bit.png  背面_1bit.png  背面_镜像_1bit.png  预览.png  报告.txt
  正面.svg  背面.svg  板框.dxf  正面.dxf  背面_镜像.dxf
"""

import argparse
import math
import zipfile
from pathlib import Path

try:
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw
except ModuleNotFoundError as exc:  # 新手最常见的一步坑
    raise SystemExit(
        f"缺依赖：{exc.name}\n"
        f"装一下就好：  pip install -r requirements.txt\n"
        f"（或单独装：pip install opencv-python numpy pillow）"
    ) from None

import outline

DPI = 400
PX_PER_MM = DPI / 25.4


# ---------------------------------------------------------------- 几何


class Board:
    def __init__(self, w_mm=100.0, h_mm=70.0, shape="rect", radius=2.0,
                 line_mm=0.20, margin_mm=2.5, gap_mm=4.0, eps_mm=0.06, frame=True):
        self.w, self.h = float(w_mm), float(h_mm)
        self.shape = shape
        self.radius = float(radius)
        self.line = float(line_mm)
        self.margin = float(margin_mm)
        self.gap = float(gap_mm)
        self.eps = float(eps_mm)
        self.frame = frame
        self.W = round(self.w * PX_PER_MM)
        self.H = round(self.h * PX_PER_MM)
        k = max(1, round(self.line * PX_PER_MM))
        self.kernel = k if k % 2 else k + 1

    def rounded_rect(self, x, y, w, h, radius):
        r = max(0.0, min(radius, w / 2, h / 2))
        pts = []
        corners = [
            (x + w - r, y + r, -90),
            (x + w - r, y + h - r, 0),
            (x + r, y + h - r, 90),
            (x + r, y + r, 180),
        ]
        for cx, cy, start in corners:
            for angle in np.linspace(start, start + 90, 8):
                rad = math.radians(angle)
                pts.append((cx + r * math.cos(rad), cy + r * math.sin(rad)))
        return pts

    def ellipse_pts(self, inset=0.0, n=240):
        cx, cy = self.w / 2, self.h / 2
        rx, ry = self.w / 2 - inset, self.h / 2 - inset
        return [(cx + rx * math.cos(t), cy + ry * math.sin(t))
                for t in np.linspace(0, 2 * math.pi, n, endpoint=False)]

    def outline_pts(self, inset=0.0):
        if self.shape == "ellipse":
            return self.ellipse_pts(inset)
        return self.rounded_rect(inset, inset, self.w - 2 * inset,
                                 self.h - 2 * inset, max(0.0, self.radius - inset))

    def solid_rings(self, inset=0.0):
        """板面实心区域的内缩轮廓：返回 (外环列表, 内孔列表)，毫米。"""
        return ([self.outline_pts(inset)], [])

    def to_px(self, points):
        return np.array([(round(x * PX_PER_MM), round(y * PX_PER_MM)) for x, y in points], np.int32)

    def area_mask(self, inset=0.0):
        outers, holes = self.solid_rings(inset)
        area = np.zeros((self.H, self.W), np.uint8)
        for ring in outers:
            cv2.fillPoly(area, [self.to_px(ring)], 255)
        for ring in holes:
            cv2.fillPoly(area, [self.to_px(ring)], 0)
        return area

    def clip(self, mask, inset=0.30):
        area = self.area_mask(inset)
        return np.where(area > 0, mask, 255).astype(np.uint8)

    def cells(self, n):
        x0, y0 = self.margin, self.margin
        w = self.w - 2 * self.margin
        h = self.h - 2 * self.margin
        if self.shape == "ellipse":
            # 椭圆板：画面收进内接矩形，避免图形被外形裁掉
            w /= math.sqrt(2)
            h /= math.sqrt(2)
            x0 = (self.w - w) / 2
            y0 = (self.h - h) / 2
        if n <= 1:
            return [(x0, y0, w, h)]
        cw = (w - self.gap * (n - 1)) / n
        return [(x0 + i * (cw + self.gap), y0, cw, h) for i in range(n)]

    def frame_path(self):
        return {
            "points": self.outline_pts(self.margin),
            "closed": True,
            "filled": False,
            "width": self.line,
            "group": "border",
        }


def largest_rect(mask, max_side=420):
    """在二值掩膜里找最大内接矩形，降采样后逐行直方图 + 单调栈。"""
    h, w = mask.shape
    step = max(1, int(math.ceil(max(h, w) / max_side)))
    small = (mask[::step, ::step] > 0)
    rows, cols = small.shape
    heights = [0] * cols
    best, best_area = (0, 0, 1, 1), 0
    for y in range(rows):
        row = small[y]
        for x in range(cols):
            heights[x] = heights[x] + 1 if row[x] else 0
        stack = []
        for x in range(cols + 1):
            cur = heights[x] if x < cols else 0
            start = x
            while stack and stack[-1][1] > cur:
                sx, sh = stack.pop()
                area = sh * (x - sx)
                if area > best_area:
                    best_area, best = area, (sx, y - sh + 1, x - sx, sh)
                start = sx
            stack.append((start, cur))
    x, y, ww, hh = best
    return x * step, y * step, ww * step, hh * step


class RingBoard(Board):
    """任意闭合轮廓做板外形（心形、剪影、自定义 SVG/DXF）。"""

    def __init__(self, rings, line_mm=0.20, margin_mm=2.5, gap_mm=4.0, eps_mm=0.06,
                 frame=True, width_mm=0.0, height_mm=0.0):
        self.shape = "custom"
        self.rings = [np.asarray(r, float) for r in rings]
        self.radius = 0.0
        self.line = float(line_mm)
        self.margin = float(margin_mm)
        self.gap = float(gap_mm)
        self.eps = float(eps_mm)
        self.frame = frame
        self.w = float(width_mm or max(r[:, 0].max() for r in self.rings))
        self.h = float(height_mm or max(r[:, 1].max() for r in self.rings))
        self.W = round(self.w * PX_PER_MM)
        self.H = round(self.h * PX_PER_MM)
        k = max(1, round(self.line * PX_PER_MM))
        self.kernel = k if k % 2 else k + 1

    def _base_mask(self):
        mask = np.zeros((self.H, self.W), np.uint8)
        ordered = sorted(self.rings, key=lambda r: abs(cv2.contourArea(r.astype(np.float32))), reverse=True)
        value = 255
        for ring in ordered:
            cv2.fillPoly(mask, [self.to_px(ring)], value)
            value = 0 if value else 255
        return mask

    def solid_rings(self, inset=0.0):
        mask = self._base_mask()
        if inset > 0:
            dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
            mask = (dist >= inset * PX_PER_MM).astype(np.uint8) * 255
        found, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if hierarchy is None:
            return [], []
        hierarchy = hierarchy[0]
        outers, holes = [], []
        eps = 0.12 * PX_PER_MM  # 抹掉栅格化的台阶，0.12 mm 远小于丝印精度
        for index, contour in enumerate(found):
            simple = cv2.approxPolyDP(contour, eps, True).reshape(-1, 2)
            if len(simple) < 3:
                continue
            ring = [(float(x) / PX_PER_MM, float(y) / PX_PER_MM) for x, y in simple]
            (holes if hierarchy[index][3] >= 0 else outers).append(ring)
        return outers, holes

    def outline_pts(self, inset=0.0):
        outers, _ = self.solid_rings(inset)
        if not outers:
            return [(0.0, 0.0), (self.w, 0.0), (self.w, self.h), (0.0, self.h)]
        return max(outers, key=lambda r: abs(cv2.contourArea(np.asarray(r, np.float32))))

    def frame_path(self):
        # 自定义外形本身已是视觉边界，边框只做很浅的内缩，避免把凹形处填平
        return {
            "points": self.outline_pts(min(self.margin, 1.2)),
            "closed": True,
            "filled": False,
            "width": self.line,
            "group": "border",
        }

    def cells(self, n):
        fixed = getattr(self, "fixed_cells", None)
        if fixed and len(fixed) == n:
            return fixed
        x, y, ww, hh = largest_rect(self.area_mask(self.margin))
        x, y = x / PX_PER_MM, y / PX_PER_MM
        ww, hh = ww / PX_PER_MM, hh / PX_PER_MM
        # 内接矩形通常偏方，留 6% 呼吸空间
        pad_x, pad_y = ww * 0.03, hh * 0.03
        x, y, ww, hh = x + pad_x, y + pad_y, ww - 2 * pad_x, hh - 2 * pad_y
        if n <= 1:
            return [(x, y, ww, hh)]
        cw = (ww - self.gap * (n - 1)) / n
        return [(x + i * (cw + self.gap), y, cw, hh) for i in range(n)]


# ---------------------------------------------------------------- 提线


def load_ink(path, cut_watermark=False, thr=205, sat=95, min_area=4, pad=12):
    data = np.fromfile(str(path), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise SystemExit(f"读不到图片：{path}")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        alpha = img[:, :, 3:4].astype(np.float32) / 255.0
        img = (img[:, :, :3].astype(np.float32) * alpha + 255 * (1 - alpha)).astype(np.uint8)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    ink = ((gray < thr) & (hsv[:, :, 1] < sat)).astype(np.uint8) * 255
    if cut_watermark:
        h, w = ink.shape
        ink[round(h * 0.91):, round(w * 0.68):] = 0
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    keep = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] >= min_area]
    ink = np.isin(labels, keep).astype(np.uint8) * 255
    ys, xs = np.where(ink > 0)
    if not len(xs):
        raise SystemExit(f"{path} 没提出墨线：图太淡或阈值不合适，可试 --thr 225")
    x0, x1 = max(0, xs.min() - pad), min(ink.shape[1], xs.max() + 1 + pad)
    y0, y1 = max(0, ys.min() - pad), min(ink.shape[0], ys.max() + 1 + pad)
    return ink[y0:y1, x0:x1]


def contours_of(ink, eps_mm):
    found, hierarchy = cv2.findContours(ink, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return []
    hierarchy = hierarchy[0]
    out = []
    for index, contour in enumerate(found):
        if cv2.contourArea(contour) < 3:
            continue
        depth, parent = 0, int(hierarchy[index][3])
        while parent >= 0:
            depth += 1
            parent = int(hierarchy[parent][3])
        simplified = cv2.approxPolyDP(contour, eps_mm * PX_PER_MM, True).reshape(-1, 2)
        if len(simplified) < 3:
            continue
        out.append({"points": [tuple(map(int, p)) for p in simplified], "depth": depth})
    return out


def place(board, ink, cell):
    x_mm, y_mm, w_mm, h_mm = cell
    scale = min(w_mm * PX_PER_MM / ink.shape[1], h_mm * PX_PER_MM / ink.shape[0])
    tw = max(1, round(ink.shape[1] * scale))
    th = max(1, round(ink.shape[0] * scale))
    ox = x_mm + (w_mm - tw / PX_PER_MM) / 2
    oy = y_mm + (h_mm - th / PX_PER_MM) / 2
    resized = cv2.resize(ink, (tw, th), interpolation=cv2.INTER_AREA)
    resized = np.where(resized > 127, 255, 0).astype(np.uint8)
    resized = cv2.morphologyEx(resized, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8), iterations=1)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(resized)
    keep = [i for i in range(1, count)
            if stats[i, cv2.CC_STAT_AREA] >= 2
            and max(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]) >= 2]
    resized = np.isin(labels, keep).astype(np.uint8) * 255
    resized = cv2.dilate(resized, np.ones((board.kernel, board.kernel), np.uint8), iterations=1)
    shapes = contours_of(resized, board.eps)
    return {
        "contours": [
            {"points": [(ox + px / PX_PER_MM, oy + py / PX_PER_MM) for px, py in s["points"]],
             "depth": s["depth"]}
            for s in shapes
        ]
    }


# ---------------------------------------------------------------- 渲染


def render(board, paths):
    mask = np.full((board.H, board.W), 255, np.uint8)
    for item in paths:
        if "contours" in item:
            for contour in sorted(item["contours"], key=lambda c: c["depth"]):
                points = board.to_px(contour["points"])
                color = 0 if contour["depth"] % 2 == 0 else 255
                cv2.drawContours(mask, [points], -1, color, thickness=cv2.FILLED, lineType=cv2.LINE_8)
            continue
        points = board.to_px(item["points"])
        if item.get("filled"):
            cv2.drawContours(mask, [points], -1, 0, thickness=cv2.FILLED, lineType=cv2.LINE_8)
        else:
            thickness = max(1, math.ceil(item["width"] * PX_PER_MM))
            cv2.polylines(mask, [points], item["closed"], 0, thickness=thickness, lineType=cv2.LINE_8)
    return board.clip(mask)


def mirrored(board, paths):
    result = []
    for item in paths:
        if "contours" in item:
            result.append({**item, "contours": [
                {**c, "points": [(board.w - x, y) for x, y in c["points"]]} for c in item["contours"]
            ]})
        else:
            result.append({**item, "points": [(board.w - x, y) for x, y in item["points"]]})
    return result


def write_png(board, mask, folder, stem, transparent=False):
    if transparent:
        rgba = np.zeros((board.H, board.W, 4), np.uint8)
        rgba[:, :, 3] = np.where(mask == 0, 255, 0)
        Image.fromarray(rgba, "RGBA").save(folder / f"{stem}_透明.png", dpi=(DPI, DPI), optimize=True)
    else:
        img = Image.fromarray(np.where(mask == 0, 0, 255).astype(np.uint8)).convert("1")
        img.save(folder / f"{stem}_1bit.png", dpi=(DPI, DPI), optimize=True)


def write_svg(board, paths, folder, filename):
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{board.w:g}mm" height="{board.h:g}mm" '
        f'viewBox="0 0 {board.w:g} {board.h:g}">',
        '<g fill="none" stroke="#000" stroke-linecap="round" stroke-linejoin="round">',
    ]
    for item in paths:
        if "contours" in item:
            d = " ".join(
                "M " + " L ".join(f"{x:.4f},{y:.4f}" for x, y in c["points"]) + " Z"
                for c in item["contours"]
            )
            lines.append(f'<path d="{d}" fill="#000" fill-rule="evenodd" stroke="none"/>')
            continue
        d = "M " + " L ".join(f"{x:.4f},{y:.4f}" for x, y in item["points"])
        if item["closed"]:
            d += " Z"
        lines.append(f'<path d="{d}" fill="none" stroke="#000" stroke-width="{item["width"]:.3f}"/>')
    lines.extend(["</g>", "</svg>"])
    (folder / filename).write_text("\n".join(lines), encoding="utf-8")


def write_dxf(paths, folder, filename, layer="SILKSCREEN"):
    out = [
        "0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1015",
        "9", "$INSUNITS", "70", "4", "9", "$MEASUREMENT", "70", "1",
        "0", "ENDSEC",
        "0", "SECTION", "2", "TABLES",
        "0", "TABLE", "2", "LTYPE", "70", "1",
        "0", "LTYPE", "2", "CONTINUOUS", "70", "0", "3", "Solid line", "72", "65", "73", "0", "40", "0",
        "0", "ENDTAB",
        "0", "TABLE", "2", "LAYER", "70", "1",
        "0", "LAYER", "2", layer, "70", "0", "62", "7", "6", "CONTINUOUS",
        "0", "ENDTAB",
        "0", "ENDSEC",
        "0", "SECTION", "2", "BLOCKS", "0", "ENDSEC",
        "0", "SECTION", "2", "ENTITIES",
    ]
    for item in paths:
        if "contours" in item:
            rings = [c["points"] for c in item["contours"] if c["depth"] % 2 == 0]
        elif item.get("filled"):
            rings = [item["points"]]
        else:
            rings = []
            out.extend([
                "0", "LWPOLYLINE", "100", "AcDbEntity", "8", layer,
                "100", "AcDbPolyline", "90", str(len(item["points"])),
                "70", "1" if item["closed"] else "0", "43", f'{item["width"]:.3f}',
            ])
            for x, y in item["points"]:
                out.extend(["10", f"{x:.5f}", "20", f"{y:.5f}"])
        for ring in rings:
            out.extend([
                "0", "HATCH", "100", "AcDbEntity", "8", layer,
                "100", "AcDbHatch", "10", "0", "20", "0", "30", "0",
                "2", "SOLID", "70", "1", "75", "1", "76", "0",
                "90", "1", "92", "0", "93", str(len(ring)), "72", "0", "73", "1",
            ])
            for x, y in ring:
                out.extend(["10", f"{x:.5f}", "20", f"{y:.5f}"])
    out.extend(["0", "ENDSEC", "0", "EOF"])
    (folder / filename).write_text("\n".join(out), encoding="utf-8")


def gx(value):
    return f"{round(value * 1_000_000)}"


def gerber_header(function):
    return [
        "%TF.GenerationSoftware,pcb-art-board,1.0*%",
        f"%TF.FileFunction,{function}*%",
        "%TF.FilePolarity,Positive*%",
        "%FSLAX46Y46*%",
        "%MOMM*%",
        "%LPD*%",
        "G01*",
    ]


def gerber_region(lines, points):
    if len(points) < 3:
        return
    x0, y0 = points[0]
    lines.append("G36*")
    lines.append(f"X{gx(x0)}Y{gx(y0)}D02*")
    for x, y in points[1:]:
        lines.append(f"X{gx(x)}Y{gx(y)}D01*")
    lines.append(f"X{gx(x0)}Y{gx(y0)}D01*")
    lines.append("G37*")


def write_gerber(paths, folder, filename, function):
    darks, holes, strokes = [], [], []
    for item in paths:
        if "contours" in item:
            for c in item["contours"]:
                (darks if c["depth"] % 2 == 0 else holes).append(c["points"])
        elif item.get("filled"):
            darks.append(item["points"])
        else:
            strokes.append(item)
    body = []
    for points in darks:
        gerber_region(body, points)
    if holes:
        body.append("%LPC*%")
        for points in holes:
            gerber_region(body, points)
        body.append("%LPD*%")
    apertures, codes = [], {}
    for item in strokes:
        key = round(item["width"], 4)
        if key not in codes:
            codes[key] = 10 + len(codes)
            apertures.append(f"%ADD{codes[key]}C,{key:.4f}*%")
    for item in strokes:
        points = item["points"]
        if len(points) < 2:
            continue
        body.append(f"D{codes[round(item['width'], 4)]}*")
        x0, y0 = points[0]
        body.append(f"X{gx(x0)}Y{gx(y0)}D02*")
        for x, y in points[1:]:
            body.append(f"X{gx(x)}Y{gx(y)}D01*")
        if item["closed"]:
            body.append(f"X{gx(x0)}Y{gx(y0)}D01*")
    lines = gerber_header(function) + apertures + body + ["M02*"]
    (folder / filename).write_text("\n".join(lines), encoding="utf-8")


def write_outline_gerber(board, folder, filename, width=0.10):
    if getattr(board, "shape", "") == "custom":
        # 自定义轮廓走解析点，保持曲线平滑；Profile 层按线中心切割，直接用原轮廓
        rings = [np.asarray(r, float) for r in board.rings]
    else:
        outers, holes = board.solid_rings(width / 2)
        rings = [np.asarray(r, float) for r in list(outers) + list(holes)]
    lines = gerber_header("Profile,NP")
    lines.append(f"%ADD10C,{width:.6f}*%")
    lines.append("D10*")
    for ring in rings:
        x0, y0 = ring[0]
        lines.append(f"X{gx(x0)}Y{gx(y0)}D02*")
        for x, y in ring[1:]:
            lines.append(f"X{gx(x)}Y{gx(y)}D01*")
        lines.append(f"X{gx(x0)}Y{gx(y0)}D01*")
    lines.append("M02*")
    (folder / filename).write_text("\n".join(lines), encoding="utf-8")


def write_pour_gerber(board, folder, filename, function, inset=0.30):
    outers, holes = board.solid_rings(inset)
    body = []
    for ring in outers:
        gerber_region(body, ring)
    if holes:
        body.append("%LPC*%")
        for ring in holes:
            gerber_region(body, ring)
        body.append("%LPD*%")
    lines = gerber_header(function) + body + ["M02*"]
    (folder / filename).write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- 主流程


def ink_ratio(mask):
    return float((mask == 0).sum()) / mask.size * 100


def preview(board, front_mask, back_mask, folder, note):
    scale = 0.62
    pw, ph = int(board.W * scale), int(board.H * scale)
    canvas = Image.new("RGB", (pw * 2 + 160, ph + 150), "white")
    draw = ImageDraw.Draw(canvas)
    area = board.area_mask(0)
    for mask, x, title in [(front_mask, 60, "FRONT"), (back_mask, pw + 100, "BACK / MIRRORED")]:
        pixels = np.where(mask == 0, 40, 255).astype(np.uint8)
        pixels = np.where(area > 0, pixels, 205)  # 板外涂浅灰，外形一眼可见
        panel = Image.fromarray(pixels).convert("RGB").resize((pw, ph), Image.Resampling.LANCZOS)
        canvas.paste(panel, (x, 90))
        draw.text((x, 45), title, fill="black")
        draw.text((x, 68), note, fill="black")
    canvas.save(folder / "预览.png", dpi=(150, 150))


def silhouette_ring(ink, close_frac=0.012, eps_mm=0.15, pad_mm=2.5, target=None):
    """线稿墨线闭合成实心剪影，取最大连通的**外轮廓**当板形。

    返回 (rings, (w_mm, h_mm), art_box)。art_box 让原图按同一比例落回剪影内。
    """
    h, w = ink.shape
    k = max(5, int(round(close_frac * max(h, w))))
    k += 1 - k % 2
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    closed = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, kernel)
    # 闭合后仍可能留内部空洞，从边界泛洪填掉
    flood = closed.copy()
    scratch = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(flood, scratch, (0, 0), 255)
    filled = closed | cv2.bitwise_not(flood)

    count, labels, stats, _ = cv2.connectedComponentsWithStats((filled > 0).astype(np.uint8))
    if count < 2:
        raise SystemExit("剪影提取失败：图上没找到主体")
    idx = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    blob = (labels == idx).astype(np.uint8) * 255
    found, _ = cv2.findContours(blob, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not found:
        raise SystemExit("剪影提取失败：轮廓为空")
    approx = cv2.approxPolyDP(max(found, key=cv2.contourArea), eps_mm * PX_PER_MM, True).reshape(-1, 2)
    if len(approx) < 3:
        raise SystemExit("剪影轮廓太简单，换张主体更完整的图")

    pts = approx.astype(float) / PX_PER_MM
    pts -= pts.min(axis=0)
    bw, bh = pts.max(axis=0)
    if bw <= 0 or bh <= 0:
        raise SystemExit("剪影尺寸为 0")

    pad = max(0.0, pad_mm)
    if target:
        tw, th = target
        scale = min((tw - 2 * pad) / bw, (th - 2 * pad) / bh)
        if scale <= 0:
            raise SystemExit("--size 太小：外接框要比 --silhouette-pad 宽")
    else:
        scale = 1.0
    pts = pts * scale + pad
    return [pts], (bw * scale + 2 * pad, bh * scale + 2 * pad), (pad, pad, bw * scale, bh * scale)


def main():
    ap = argparse.ArgumentParser(description="线稿 → 双面丝印 PCB 艺术板")
    ap.add_argument("--front", nargs="+", required=True, help="正面线稿，可多张（自动横向排版）")
    ap.add_argument("--back", nargs="*", default=[], help="背面线稿，留空则背面只放边框")
    ap.add_argument("--out", default="pcb-out", help="输出目录")
    ap.add_argument("--size", default="", help="板尺寸 mm，如 100x70；不给时矩形默认 100x70，自定义轮廓用自身尺寸")
    ap.add_argument("--shape", default="rect", choices=["rect", "ellipse", "silhouette"],
                    help="外形：矩形圆角 / 椭圆 / 按图自动生成人形剪影")
    ap.add_argument("--outline", default="", help="任意闭合轮廓（.svg / .dxf），给了就压过 --shape")
    ap.add_argument("--silhouette-pad", type=float, default=2.5, help="剪影板外扩留白 mm")
    ap.add_argument("--silhouette-close", type=float, default=0.012,
                    help="剪影闭合强度（占长边比例），线条断得多就加大")
    ap.add_argument("--radius", type=float, default=2.0, help="矩形四角半径 mm")
    ap.add_argument("--line", type=float, default=0.20, help="丝印线宽 mm，0.20 或 0.30 最稳")
    ap.add_argument("--margin", type=float, default=2.5, help="边框内缩 mm")
    ap.add_argument("--gap", type=float, default=4.0, help="并排图之间的间隙 mm")
    ap.add_argument("--eps", type=float, default=0.06, help="折线简化容差 mm")
    ap.add_argument("--thr", type=int, default=205, help="墨线灰度阈值")
    ap.add_argument("--sat", type=int, default=95, help="墨线饱和度阈值")
    ap.add_argument("--no-frame", action="store_true", help="不画边框")
    ap.add_argument("--cut-watermark", action="store_true", help="切掉右下角水印区（高度 91%% 之后、宽度 68%% 之内）")
    args = ap.parse_args()

    size = None
    if args.size:
        try:
            size = tuple(float(v) for v in args.size.lower().replace("*", "x").split("x"))
            if len(size) != 2:
                raise ValueError
        except ValueError:
            raise SystemExit("--size 格式应为 100x70")

    front_inks = [load_ink(p, args.cut_watermark, args.thr, args.sat) for p in args.front]
    back_inks = [load_ink(p, args.cut_watermark, args.thr, args.sat) for p in args.back]

    edge_touch = False
    if args.outline:
        rings, (w_mm, h_mm) = outline.load_rings(args.outline, target=size)
        board = RingBoard(rings, args.line, args.margin, args.gap, args.eps,
                          not args.no_frame, width_mm=w_mm, height_mm=h_mm)
    elif args.shape == "silhouette":
        if len(front_inks) != 1:
            raise SystemExit("剪影板只接受一张正面图：多张会切出互不相连的板")
        rings, (w_mm, h_mm), art_box = silhouette_ring(
            front_inks[0], args.silhouette_close, args.eps,
            args.silhouette_pad, size)
        board = RingBoard(rings, args.line, args.margin, args.gap, args.eps,
                          False, width_mm=w_mm, height_mm=h_mm)
        board.fixed_cells = [art_box]
        src = front_inks[0]
        edge_touch = bool(src[:3].any() or src[-3:].any() or src[:, :3].any() or src[:, -3:].any())
    else:
        w_mm, h_mm = size or (100.0, 70.0)
        board = Board(w_mm, h_mm, args.shape, args.radius, args.line,
                      args.margin, args.gap, args.eps, not args.no_frame)
    out = Path(args.out).resolve()
    (out / "gerber").mkdir(parents=True, exist_ok=True)

    def build(inks):
        paths = [board.frame_path()] if board.frame else []
        for ink, cell in zip(inks, board.cells(len(inks))):
            item = place(board, ink, cell)
            paths.append({"contours": item["contours"], "closed": True, "filled": True,
                          "width": 0, "group": "art"})
        return paths

    front = build(front_inks)
    back = build(back_inks) if back_inks else ([board.frame_path()] if board.frame else [])
    back_mirror = mirrored(board, back)

    front_mask = render(board, front)
    back_mask = render(board, back)
    back_mirror_mask = render(board, back_mirror)

    write_png(board, front_mask, out, "正面")
    write_png(board, front_mask, out, "正面", transparent=True)
    write_png(board, back_mirror_mask, out, "背面_镜像")
    write_svg(board, front, out, "正面.svg")
    write_svg(board, back_mirror, out, "背面_镜像.svg")
    write_dxf(front, out, "正面.dxf")
    write_dxf(back_mirror, out, "背面_镜像.dxf")
    write_dxf([{"points": board.outline_pts(0.05), "closed": True,
                "filled": False, "width": 0.1, "group": "outline"}], out, "板框.dxf", layer="EDGE")

    gdir = out / "gerber"
    write_gerber(front, gdir, "art-F_Silkscreen.gto", "Legend,Top")
    write_gerber(back_mirror, gdir, "art-B_Silkscreen.gbo", "Legend,Bot")
    write_pour_gerber(board, gdir, "art-F_Cu.gtl", "Copper,L1,Top")
    write_pour_gerber(board, gdir, "art-B_Cu.gbl", "Copper,L2,Bot")
    write_outline_gerber(board, gdir, "art-Edge_Cuts.gm1")

    # 下单包：5 个 Gerber 平铺在 zip 根目录，不套文件夹
    zpath = out / "gerber.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(gdir.iterdir()):
            if item.is_file():
                zf.write(item, item.name)

    note = f"{board.w:g} x {board.h:g} mm / {DPI} dpi / line {board.line:.2f} mm"
    preview(board, front_mask, back_mirror_mask, out, note)

    f_ratio, b_ratio = ink_ratio(front_mask), ink_ratio(back_mirror_mask)
    warn = []
    checks = [("正面", f_ratio)]
    if args.back:
        checks.append(("背面", b_ratio))
    for name, value in checks:
        if value < 2:
            warn.append(f"{name}墨量 {value:.2f}% 偏低：线可能太细或图丢了")
        if value > 30:
            warn.append(f"{name}墨量 {value:.2f}% 偏高：大面积实心会印不匀")
    if edge_touch:
        warn.append("剪影触到图边：那一侧会切成直线，原图留白更完整")
    report = [
        f"板尺寸: {board.w:g} x {board.h:g} mm ({board.shape}, 半径 {board.radius:g} mm)",
        f"丝印线宽: {board.line:.2f} mm  膨胀核: {board.kernel}x{board.kernel}",
        f"正面: 墨量 {f_ratio:.4f}%  轮廓 {sum(len(i.get('contours', [])) for i in front)} 个",
        f"背面: 墨量 {b_ratio:.4f}%  轮廓 {sum(len(i.get('contours', [])) for i in back_mirror)} 个"
        + ("" if args.back else "（仅边框，未给 --back）"),
        "Gerber: " + ", ".join(sorted(p.name for p in gdir.iterdir())),
        f"下单包: {zpath.name}（{len(list(gdir.iterdir()))} 个文件平铺在根目录，直接传嘉立创）",
        "下单: 2 层 / 1.6 mm / FR-4 / 阻焊与丝印反色 / 无铅喷锡 / 不加阻焊开窗",
        "校验: " + ("全部通过" if not warn else "; ".join(warn)),
    ]
    (out / "报告.txt").write_text("\n".join(report), encoding="utf-8")
    print("\n".join(report))
    print(f"输出目录: {out}")


if __name__ == "__main__":
    main()