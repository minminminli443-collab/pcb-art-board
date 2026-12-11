"""把同一套排版结果写进嘉立创 EDA 专业版工程（走「EDA 专用券」那条路）。

    python eda_project.py --front 正面.png --back 背面.png --out eda-out
    # 生成 eda-out/eda_front.js、eda_back.js、eda_frame.js

    python eda_project.py --front a.png --back b.png --out eda-out \
        --invoke --session <会话id>
    # 装好 lceda-pro CLI 时直接落笔，不用手动 invoke

几何全部复用 make_board 的排版与轮廓逻辑，所以和 Gerber 那条路的坐标、
比例、镜像完全一致：同一张图两条路出来的板子是同一块。

要求：Windows + 嘉立创 EDA 专业版 v4.x（自带 lceda-pro CLI），本机用 `lceda-pro doctor` 自检。
"""

import argparse
import shutil
import subprocess
from pathlib import Path

import make_board as mb

MM_PER_MIL = 0.0254

SILK_JS = r"""
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const LAYER = __LAYER__;
const WIDTH_MIL = __WIDTH__;
const RINGS = __RINGS__;

const boards = await eda.dmt_Board.getAllBoardsInfo();
if (!boards || !boards.length) { await eda.dmt_Board.createBoard(); await sleep(2000); }
const all = await eda.dmt_Board.getAllBoardsInfo();
const board = await eda.dmt_Board.getBoardInfo(all[0].name);
const pcbUuid = board && board.pcb && board.pcb.uuid;
if (!pcbUuid) throw new Error('拿不到 PCB 文档 uuid');

const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
await eda.dmt_EditorControl.activateDocument(tabId);
await sleep(1000);

let removed = 0;
const ids = await eda.pcb_PrimitiveFill.getAllPrimitiveId();
for (const id of ids || []) {
  try {
    const p = await eda.pcb_PrimitiveFill.get(id);
    if (p && p.getState_Layer() === LAYER) { await eda.pcb_PrimitiveFill.delete(id); removed++; }
  } catch (e) {}
}

const complex = eda.pcb_MathPolygon.createComplexPolygon(RINGS);
if (!complex) throw new Error('createComplexPolygon 返回 undefined');
const fill = await eda.pcb_PrimitiveFill.create(LAYER, complex, '', 0, WIDTH_MIL, false);
if (!fill) throw new Error('填充创建失败');
await eda.pcb_Document.save();
return { layer: LAYER, rings: RINGS.length, removed: removed, fillId: fill.getState_PrimitiveId() };
"""

FRAME_JS = r"""
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const OUTLINE = __OUTLINE__;
const COPPER = __COPPER__;
const OLW = __OLW__;

const boards = await eda.dmt_Board.getAllBoardsInfo();
if (!boards || !boards.length) { await eda.dmt_Board.createBoard(); await sleep(2000); }
const all = await eda.dmt_Board.getAllBoardsInfo();
const board = await eda.dmt_Board.getBoardInfo(all[0].name);
const pcbUuid = board && board.pcb && board.pcb.uuid;
if (!pcbUuid) throw new Error('拿不到 PCB 文档 uuid');

const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
await eda.dmt_EditorControl.activateDocument(tabId);
await sleep(1000);

let dropped = 0;
try {
  const olds = await eda.pcb_PrimitivePolyline.getAllPrimitiveId();
  for (const id of olds || []) {
    const p = await eda.pcb_PrimitivePolyline.get(id);
    if (p && p.getState_Layer() === 11) { await eda.pcb_PrimitivePolyline.delete(id); dropped++; }
  }
} catch (e) {}

const poly = eda.pcb_MathPolygon.createPolygon(OUTLINE);
if (!poly) throw new Error('板框路径创建失败');
const outline = await eda.pcb_PrimitivePolyline.create('', 11, poly, OLW, false);
if (!outline) throw new Error('板框创建失败');

let removed = 0;
const ids = await eda.pcb_PrimitiveFill.getAllPrimitiveId();
for (const id of ids || []) {
  try {
    const p = await eda.pcb_PrimitiveFill.get(id);
    const l = p && p.getState_Layer && p.getState_Layer();
    if (l === 1 || l === 2) { await eda.pcb_PrimitiveFill.delete(id); removed++; }
  } catch (e) {}
}

const cx = eda.pcb_MathPolygon.createComplexPolygon([COPPER]);
if (!cx) throw new Error('铺铜路径创建失败');
const top = await eda.pcb_PrimitiveFill.create(1, cx, '', 0, 4, false);
const bottom = await eda.pcb_PrimitiveFill.create(2, cx, '', 0, 4, false);

await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
await eda.pcb_Document.save();
return {
  outline: outline.getState_PrimitiveId(),
  droppedOutline: dropped,
  top: top && top.getState_PrimitiveId(),
  bottom: bottom && bottom.getState_PrimitiveId(),
  copperRemoved: removed,
  drcPassed: drcPassed
};
"""


def mil(value):
    return f"{round(value / MM_PER_MIL, 3):g}"


def ring_expr(points):
    """一个闭合环 → EDA 复杂多边形源码：点之间必须有 'L'，首点重复一次。"""
    pts = [(round(x, 4), round(y, 4)) for x, y in points]
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    out = [mil(pts[0][0]), mil(pts[0][1]), "'L'"]
    for i in range(1, len(pts)):
        out += [mil(pts[i][0]), mil(pts[i][1])]
        if i + 1 < len(pts):
            out.append("'L'")
    return "[" + ",".join(out) + "]"


def path_expr(points):
    """一条不闭合的折线路径（板框）。"""
    pts = [(round(x, 4), round(y, 4)) for x, y in points]
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    out = []
    for i, (x, y) in enumerate(pts):
        out += [mil(x), mil(y)]
        if i + 1 < len(pts):
            out.append("'L'")
    return "[" + ",".join(out) + "]"


def rings_of(paths):
    rings = []
    for item in paths:
        for contour in item.get("contours", []):
            if len(contour["points"]) >= 3:
                rings.append(contour["points"])
    return rings


def build_board(args):
    size = None
    if args.size:
        size = tuple(float(v) for v in args.size.lower().replace("*", "x").split("x"))
        if len(size) != 2:
            raise SystemExit("--size 格式应为 100x70")
    front_inks = [mb.load_ink(p, args.cut_watermark, args.thr, args.sat) for p in args.front]
    back_inks = [mb.load_ink(p, args.cut_watermark, args.thr, args.sat) for p in args.back]

    if args.outline:
        rings, (w_mm, h_mm) = mb.outline.load_rings(args.outline, target=size)
        board = mb.RingBoard(rings, args.line, args.margin, args.gap, args.eps,
                             False, width_mm=w_mm, height_mm=h_mm)
    elif args.shape == "silhouette":
        if len(front_inks) != 1:
            raise SystemExit("剪影板只接受一张正面图")
        rings, (w_mm, h_mm), art_box = mb.silhouette_ring(
            front_inks[0], args.silhouette_close, args.eps, args.silhouette_pad, size)
        board = mb.RingBoard(rings, args.line, args.margin, args.gap, args.eps,
                             False, width_mm=w_mm, height_mm=h_mm)
        board.fixed_cells = [art_box]
    else:
        w_mm, h_mm = size or (100.0, 70.0)
        board = mb.Board(w_mm, h_mm, args.shape, args.radius, args.line,
                         args.margin, args.gap, args.eps, False)
    return board, front_inks, back_inks


def art_paths(board, inks):
    paths = []
    for ink, cell in zip(inks, board.cells(len(inks))):
        paths.append(mb.place(board, ink, cell))
    return paths


def main():
    ap = argparse.ArgumentParser(description="线稿 → 嘉立创EDA 专业版工程脚本（JS）")
    ap.add_argument("--front", nargs="+", required=True)
    ap.add_argument("--back", nargs="*", default=[])
    ap.add_argument("--out", default="eda-out")
    ap.add_argument("--size", default="")
    ap.add_argument("--shape", default="rect", choices=["rect", "ellipse", "silhouette"])
    ap.add_argument("--outline", default="")
    ap.add_argument("--silhouette-pad", type=float, default=2.5)
    ap.add_argument("--silhouette-close", type=float, default=0.012)
    ap.add_argument("--radius", type=float, default=2.0)
    ap.add_argument("--line", type=float, default=0.20)
    ap.add_argument("--margin", type=float, default=2.5)
    ap.add_argument("--gap", type=float, default=4.0)
    ap.add_argument("--eps", type=float, default=0.06)
    ap.add_argument("--thr", type=int, default=205)
    ap.add_argument("--sat", type=int, default=95)
    ap.add_argument("--cut-watermark", action="store_true")
    ap.add_argument("--copper-inset", type=float, default=0.30)
    ap.add_argument("--invoke", action="store_true", help="生成后直接调 lceda-pro 落笔")
    ap.add_argument("--session", default="", help="lceda-pro 会话 id，配合 --invoke")
    args = ap.parse_args()

    board, front_inks, back_inks = build_board(args)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    width_mil = round(args.line / MM_PER_MIL, 3)
    front = art_paths(board, front_inks)
    back = mb.mirrored(board, art_paths(board, back_inks)) if back_inks else []

    jobs = []
    jobs.append(("eda_front.js", SILK_JS.replace("__LAYER__", "3")
                 .replace("__WIDTH__", str(width_mil))
                 .replace("__RINGS__", "[" + ",".join(ring_expr(r) for r in rings_of(front)) + "]")))
    if back:
        jobs.append(("eda_back.js", SILK_JS.replace("__LAYER__", "4")
                     .replace("__WIDTH__", str(width_mil))
                     .replace("__RINGS__", "[" + ",".join(ring_expr(r) for r in rings_of(back)) + "]")))
    jobs.append(("eda_frame.js", FRAME_JS
                 .replace("__OUTLINE__", path_expr(board.outline_pts(0.0)))
                 .replace("__COPPER__", path_expr(board.outline_pts(args.copper_inset)))
                 .replace("__OLW__", str(round(0.10 / MM_PER_MIL, 3)))))

    for name, js in jobs:
        (out / name).write_text(js, encoding="utf-8")
        print(f"{name}: {len(js)} bytes")

    print(f"板尺寸 {board.w:g} x {board.h:g} mm，丝印线宽 {board.line:.2f} mm")
    print("先开 EDA 专业版，再按顺序 invoke：front → back → frame（frame 会顺带跑 DRC）")

    if not args.invoke:
        return
    cli = shutil.which("lceda-pro") or shutil.which("lceda-pro.exe")
    if not cli:
        raise SystemExit("找不到 lceda-pro，确认装了 EDA 专业版 v4.x，或手动 invoke 生成的 js")
    if not args.session:
        subprocess.run([cli, "session", "list"], check=False)
        raise SystemExit("缺 --session，用上面列出的会话 id 重跑")
    for name, _ in jobs:
        cmd = [cli, "invoke", "--session", args.session,
               "--code-file", str(out / name), "--timeout", "300000"]
        print("$", " ".join(cmd))
        done = subprocess.run(cmd, capture_output=True, text=True)
        print((done.stdout or "").strip()[-2000:])
        if done.returncode != 0:
            print((done.stderr or "").strip()[-2000:])
            raise SystemExit(f"{name} 执行失败")


if __name__ == "__main__":
    main()
