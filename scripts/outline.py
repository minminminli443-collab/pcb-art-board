"""读取任意闭合轮廓：SVG（path / polygon / 基本形状）与 DXF（LWPOLYLINE / POLYLINE）。

统一输出：若干闭合环，单位毫米，坐标系原点左上、y 向下（和板面一致）。
外轮廓可以带镂空内环；嵌套深度按面积交替判定（面积大的先填，小的挖空）。
"""

import math
import re
from pathlib import Path

import numpy as np

_NUM = r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?"
_TOKEN = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|(" + _NUM + r")")
_NUMBER = re.compile(_NUM)
_UNIT_MM = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72, "pc": 25.4 / 6, "px": 25.4 / 96, "": 1.0}


def _tokens(d):
    return [(m.group(1), m.group(2)) for m in _TOKEN.finditer(d)]


def _arc(p0, rx, ry, phi, large, sweep, p1, steps=28):
    x1, y1 = p0
    x2, y2 = p1
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [p1]
    cos_a, sin_a = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p = cos_a * dx + sin_a * dy
    y1p = -sin_a * dx + cos_a * dy
    lam = (x1p ** 2) / (rx ** 2) + (y1p ** 2) / (ry ** 2)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    den = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    cx = cos_a * cxp - sin_a * cyp + (x1 + x2) / 2
    cy = sin_a * cxp + cos_a * cyp + (y1 + y2) / 2

    def angle(ux, uy, vx, vy):
        d = (ux * vx + uy * vy) / (math.hypot(ux, uy) * math.hypot(vx, vy))
        a = math.acos(max(-1.0, min(1.0, d)))
        return -a if ux * vy - uy * vx < 0 else a

    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    t1 = angle(1, 0, ux, uy)
    dt = angle(ux, uy, vx, vy)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    if sweep and dt < 0:
        dt += 2 * math.pi
    out = []
    for k in range(1, steps + 1):
        t = t1 + dt * k / steps
        out.append((
            cx + rx * math.cos(t) * cos_a - ry * math.sin(t) * sin_a,
            cy + rx * math.cos(t) * sin_a + ry * math.sin(t) * cos_a,
        ))
    return out


def _cubic(p0, c1, c2, p3, steps=24):
    out = []
    for k in range(1, steps + 1):
        t = k / steps
        u = 1 - t
        out.append((
            u ** 3 * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * p3[0],
            u ** 3 * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * p3[1],
        ))
    return out


def _quad(p0, c, p1, steps=20):
    out = []
    for k in range(1, steps + 1):
        t = k / steps
        u = 1 - t
        out.append((
            u * u * p0[0] + 2 * u * t * c[0] + t * t * p1[0],
            u * u * p0[1] + 2 * u * t * c[1] + t * t * p1[1],
        ))
    return out


def _flatten_path(d):
    """把 SVG path 的 d 采样成若干折线环。"""
    toks = _tokens(d)
    i, cmd = 0, None
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    ctrl = None
    pts, rings = [], []

    def take(n):
        nonlocal i
        vals = []
        while len(vals) < n:
            if i >= len(toks) or toks[i][0]:
                raise ValueError("path 参数不足")
            vals.append(float(toks[i][1]))
            i += 1
        return vals

    while i < len(toks):
        if toks[i][0]:
            cmd = toks[i][0]
            i += 1
            if cmd in "Zz":
                if len(pts) >= 3:
                    rings.append(pts)
                pts, cur, ctrl = [], start, None
                continue
        if cmd is None:
            i += 1
            continue
        rel = cmd.islower()
        kind = cmd.upper()
        if kind == "M":
            x, y = take(2)
            if rel:
                x, y = x + cur[0], y + cur[1]
            if len(pts) >= 3:
                rings.append(pts)
            cur = start = (x, y)
            pts = [cur]
            cmd = "l" if rel else "L"
            ctrl = None
            continue
        if kind == "L":
            x, y = take(2)
            cur = (x + cur[0], y + cur[1]) if rel else (x, y)
            pts.append(cur)
            ctrl = None
        elif kind == "H":
            (x,) = take(1)
            cur = (x + cur[0] if rel else x, cur[1])
            pts.append(cur)
            ctrl = None
        elif kind == "V":
            (y,) = take(1)
            cur = (cur[0], y + cur[1] if rel else y)
            pts.append(cur)
            ctrl = None
        elif kind == "C":
            x1, y1, x2, y2, x, y = take(6)
            if rel:
                x1, y1, x2, y2, x, y = x1 + cur[0], y1 + cur[1], x2 + cur[0], y2 + cur[1], x + cur[0], y + cur[1]
            c1, c2, p = (x1, y1), (x2, y2), (x, y)
            pts.extend(_cubic(cur, c1, c2, p))
            ctrl, cur = c2, p
        elif kind == "S":
            x2, y2, x, y = take(4)
            if rel:
                x2, y2, x, y = x2 + cur[0], y2 + cur[1], x + cur[0], y + cur[1]
            c1 = (2 * cur[0] - ctrl[0], 2 * cur[1] - ctrl[1]) if ctrl else cur
            c2, p = (x2, y2), (x, y)
            pts.extend(_cubic(cur, c1, c2, p))
            ctrl, cur = c2, p
        elif kind == "Q":
            x1, y1, x, y = take(4)
            if rel:
                x1, y1, x, y = x1 + cur[0], y1 + cur[1], x + cur[0], y + cur[1]
            c, p = (x1, y1), (x, y)
            pts.extend(_quad(cur, c, p))
            ctrl, cur = c, p
        elif kind == "T":
            x, y = take(2)
            if rel:
                x, y = x + cur[0], y + cur[1]
            c = (2 * cur[0] - ctrl[0], 2 * cur[1] - ctrl[1]) if ctrl else cur
            p = (x, y)
            pts.extend(_quad(cur, c, p))
            ctrl, cur = c, p
        elif kind == "A":
            rx, ry, rot, large, sweep, x, y = take(7)
            p = (x + cur[0], y + cur[1]) if rel else (x, y)
            pts.extend(_arc(cur, rx, ry, rot, bool(large), bool(sweep), p))
            cur = p
            ctrl = None
        else:
            raise ValueError(f"不支持的 path 命令：{cmd}")
    if len(pts) >= 3:
        rings.append(pts)
    return rings


def _matrix(text):
    """解析 transform，返回 2×3 仿射矩阵。支持 matrix/translate/scale/rotate。"""
    m = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    for name, args in re.findall(r"(matrix|translate|scale|rotate)\s*\(([^)]*)\)", text or ""):
        vals = [float(v) for v in _NUMBER.findall(args)]
        if name == "matrix" and len(vals) >= 6:
            step = np.array([vals[0:3], vals[3:6]])
        elif name == "translate" and vals:
            step = np.array([[1.0, 0.0, vals[0]], [0.0, 1.0, vals[1] if len(vals) > 1 else 0.0]])
        elif name == "scale" and vals:
            step = np.array([[vals[0], 0.0, 0.0], [0.0, vals[1] if len(vals) > 1 else vals[0], 0.0]])
        elif name == "rotate" and vals:
            a = math.radians(vals[0])
            step = np.array([[math.cos(a), -math.sin(a), 0.0], [math.sin(a), math.cos(a), 0.0]])
        else:
            continue
        m = np.array([
            [step[0][0] * m[0][0] + step[0][1] * m[1][0], step[0][0] * m[0][1] + step[0][1] * m[1][1],
             step[0][0] * m[0][2] + step[0][1] * m[1][2] + step[0][2]],
            [step[1][0] * m[0][0] + step[1][1] * m[1][0], step[1][0] * m[0][1] + step[1][1] * m[1][1],
             step[1][0] * m[0][2] + step[1][1] * m[1][2] + step[1][2]],
        ])
    return m


def _apply(ring, m):
    pts = np.array(ring, float)
    out = np.empty_like(pts)
    out[:, 0] = pts[:, 0] * m[0][0] + pts[:, 1] * m[0][1] + m[0][2]
    out[:, 1] = pts[:, 0] * m[1][0] + pts[:, 1] * m[1][1] + m[1][2]
    return out


def _attrs(text):
    return dict(re.findall(r'([\w:-]+)\s*=\s*"([^"]*)"', text))


def _svg_rings(text):
    view = re.search(r'viewBox\s*=\s*"([^"]*)"', text)
    w_attr = re.search(r'\bwidth\s*=\s*"([^"]*)"', text)
    h_attr = re.search(r'\bheight\s*=\s*"([^"]*)"', text)

    def to_mm(value):
        m = re.match(r"\s*(" + _NUM + r")\s*([a-zA-Z%]*)", value or "")
        if not m:
            return None
        return float(m.group(1)) * _UNIT_MM.get(m.group(2).lower(), 1.0)

    rings = []
    for match in re.finditer(r"<(path|polygon|polyline|rect|circle|ellipse)\b([^>]*)>", text, re.S):
        tag, body = match.group(1), match.group(2)
        a = _attrs(body)
        m = _matrix(a.get("transform", ""))
        raw = []
        if tag == "path":
            raw = _flatten_path(a.get("d", ""))
        elif tag in ("polygon", "polyline"):
            vals = [float(v) for v in _NUMBER.findall(a.get("points", ""))]
            pts = list(zip(vals[0::2], vals[1::2]))
            if len(pts) >= 3:
                raw = [pts]
        elif tag == "rect":
            x, y = float(a.get("x", 0)), float(a.get("y", 0))
            w, h = float(a.get("width", 0)), float(a.get("height", 0))
            rx = float(a.get("rx", a.get("ry", 0)) or 0)
            if w > 0 and h > 0:
                raw = [_rect(x, y, w, h, rx)]
        elif tag in ("circle", "ellipse"):
            cx, cy = float(a.get("cx", 0)), float(a.get("cy", 0))
            rx = float(a.get("r", a.get("rx", 0)))
            ry = float(a.get("r", a.get("ry", 0)))
            if rx > 0 and ry > 0:
                raw = [[(cx + rx * math.cos(t), cy + ry * math.sin(t))
                        for t in np.linspace(0, 2 * math.pi, 180, endpoint=False)]]
        rings.extend(_apply(r, m) for r in raw if len(r) >= 3)

    if not rings:
        raise SystemExit("这个 SVG 里没找到闭合轮廓：请把外形做成一条闭合 path 或 polygon")

    if view:
        vx, vy, vw, vh = (float(v) for v in _NUMBER.findall(view.group(1))[:4])
        for r in rings:
            r[:, 0] -= vx
            r[:, 1] -= vy
        target_w = to_mm(w_attr.group(1)) if w_attr else None
        target_h = to_mm(h_attr.group(1)) if h_attr else None
        scale = None
        if target_w and vw:
            scale = target_w / vw
        elif target_h and vh:
            scale = target_h / vh
        if scale:
            for r in rings:
                r *= scale
    return [r for r in rings if len(r) >= 3]


def _rect(x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    if r == 0:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    pts = []
    for cx, cy, start in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                          (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for ang in np.linspace(start, start + 90, 10):
            rad = math.radians(ang)
            pts.append((cx + r * math.cos(rad), cy + r * math.sin(rad)))
    return pts


def _dxf_rings(text):
    lines = [line.strip() for line in text.splitlines()]
    pairs = [(lines[k], lines[k + 1]) for k in range(0, len(lines) - 1, 2)]
    rings, cur = [], []
    mode = None
    pending_x = None
    for code, value in pairs:
        if code == "0":
            tag = value.upper()
            if cur and len(cur) >= 3:
                rings.append(np.array(cur, float))
            cur, pending_x = [], None
            mode = tag if tag in ("LWPOLYLINE", "POLYLINE", "VERTEX") else None
            continue
        if mode not in ("LWPOLYLINE", "POLYLINE", "VERTEX"):
            continue
        if code == "10":
            pending_x = float(value)
        elif code == "20" and pending_x is not None:
            cur.append((pending_x, float(value)))
            pending_x = None
    if len(cur) >= 3:
        rings.append(np.array(cur, float))
    if not rings:
        raise SystemExit("这个 DXF 里没找到 LWPOLYLINE/POLYLINE 轮廓")
    return rings


def load_rings(path, target=None):
    """读入轮廓 → (rings_mm, (w_mm, h_mm))。target=(w,h) 时等比缩放并居中。"""
    p = Path(path)
    if not p.exists():
        raise SystemExit(f"轮廓文件不存在：{p}")
    text = p.read_text(encoding="utf-8", errors="ignore")
    suffix = p.suffix.lower()
    if suffix == ".dxf":
        rings = _dxf_rings(text)
    elif suffix in (".svg", ".xml"):
        rings = _svg_rings(text)
    else:
        raise SystemExit("轮廓只支持 .svg 或 .dxf（心形/剪影自己画一条闭合路径即可）")

    allpts = np.vstack(rings)
    lo, hi = allpts.min(axis=0), allpts.max(axis=0)
    for r in rings:
        r -= lo
    size = hi - lo
    if size[0] <= 0 or size[1] <= 0:
        raise SystemExit("轮廓尺寸为 0，检查文件内容")

    if target:
        tw, th = target
        scale = min(tw / size[0], th / size[1])
    else:
        scale = 1.0
    for r in rings:
        r *= scale
    # 板尺寸取缩放后的真实外接框，不补白：板边就是这条轮廓
    return rings, (size[0] * scale, size[1] * scale)