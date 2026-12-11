---
name: pcb-art-board
description: 把角色线稿或插画做成可直接下单打样的双面丝印 PCB 艺术板（默认 100×70 mm，尺寸/线宽/矩形/椭圆/按图自动生成人形剪影/任意 SVG-DXF 轮廓可调）：提线 → 自动排版 → 矢量化 → 导出 5 个嘉立创可直传的 Gerber 文件，外加 DXF/SVG/1-bit PNG、正反面预览和墨量校验，并给出下单参数；需要走 EDA 专用券时可另出嘉立创 EDA 专业版工程脚本。用户提到 PCB 艺术板、把图片或角色做成电路板、丝印线稿打板、生日卡/纪念卡 PCB、线稿出 Gerber、嘉立创打板、异形板、心形或剪影外形、EDA 专用券、Gerber 直传下单时使用。
---

# PCB 丝印艺术板

一张线稿进，5 个 Gerber 出，直接丢嘉立创下单。整条链路是确定性的图像处理，不用手工描线，也不进 EDA。

依赖：Python 3.9+ 与 `pip install -r requirements.txt`（opencv-python / numpy / pillow）。缺依赖时脚本会直接提示这条命令，不会甩 traceback。第一次用可以拿 `examples/` 里的原创线稿跑一遍：`python examples/make_sample.py`，再用 `examples/lineart_front.png` 与 `lineart_back.png` 出板。

## 流程

1. **拿到能用的线稿**：白底、黑线、线条闭合、长边 ≥1200 px、无姓名/日期/二维码。彩色插画先用 `references/lineart-prompt.md` 里的提示词转成白底黑线，再进下一步；已经是线稿就跳过。
2. **跑脚本**：

```bash
python scripts/make_board.py --front 正面左.png 正面右.png --back 背面.png --out out
```

正面多张按顺序横向均分，背面单张居中，背面丝印由脚本自动镜像（`x → 板宽 − x`），不要自己翻。

想要异形板就多给一个轮廓文件，板边直接变成那条曲线：

```bash
python scripts/make_board.py --front a.png --back b.png --outline heart.svg --out out
```

轮廓要求：一条**闭合**路径，`.svg`（path / polygon / 基本形状，带 mm 宽高最省心）或 `.dxf`（LWPOLYLINE / POLYLINE）。可以带镂空内环（面积大的当外轮廓、小的自动挖空），镂空槽最小 1.0 mm 宽。给了 `--outline` 就不再需要 `--shape`；`--size` 变成外接框上限（等比缩放，不拉伸），不给就用轮廓自己的尺寸。

想让板子直接跟着人物剪影走（人形板），不用任何轮廓文件，只给一张正面图：

```bash
python scripts/make_board.py --front a.png --back b.png --shape silhouette --size 100x100 --out out
```

这时轮廓是从图片内容算出来的：墨线闭运算连成块 → 填掉内孔 → 取最大连通域的外轮廓当板形 → 按 `--silhouette-pad` 外扩，原图再按同一比例落回剪影内，正面线条不会被切。三个约束：只能给**一张**正面图（多张会切出互不相连的板）、原图四周要留白（线贴到图边那一侧会被切成直线，报告会提示）、发丝和飘带这类细长突出会被简化削短。

3. **看结果再交付**：
   - `out/gerber.zip` 脚本已经打好（5 个文件平铺在 zip 根目录，不套文件夹），直接丢进嘉立创下单助手，尺寸会被自动读出；要单独某个层才去 `out/gerber/` 拿
   - `out/预览.png` 给用户看正反面，确认没颠倒、没糊
   - `out/报告.txt` 的墨量必须落在 2%~30%，超出就调线宽或图片数量
   - `out/正面.svg`、`out/板框.dxf` 留给要改图的人

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--size 100x70` | 100x70 | 板尺寸 mm，写 `90x90` 就是方板；配合 `--outline` 时是外接框上限 |
| `--shape rect\|ellipse\|silhouette` | rect | 椭圆收进内接矩形；silhouette 按图片内容生成剪影板，只能用一张正面图 |
| `--outline heart.svg` | 无 | 任意闭合轮廓（.svg / .dxf），给了就压过 `--shape` |
| `--silhouette-pad 2.5` | 2.5 | 剪影板四周留白 mm，也是丝印离板边的余量 |
| `--silhouette-close 0.012` | 0.012 | 剪影闭合强度（占长边比例），断线多导致剪影破碎就加大；太大反而糊成一片 |
| `--radius 2.0` | 2.0 | 矩形四角半径 mm |
| `--line 0.20` | 0.20 | 丝印线宽 mm，0.20 精线、0.30 抗断 |
| `--margin 2.5` | 2.5 | 边框内缩 mm，也是丝印离板边的安全距离 |
| `--gap 4.0` | 4.0 | 正面多张图之间的间隙 mm |
| `--eps 0.06` | 0.06 | 折线简化容差 mm，越大线条越简 |
| `--thr 205` / `--sat 95` | 205 / 95 | 提线阈值，图偏淡就 `--thr 225` |
| `--no-frame` | 关 | 不画边框 |
| `--cut-watermark` | 关 | 切掉右下角水印区（高 91%、宽 68% 之后） |

## 工艺红线

- 线宽 **≥ 0.20 mm**，0.30 mm 更耐刮；细于 0.15 mm 工厂印不出来
- 墨量 **2%~30%**：低于 2% 说明图丢了，高于 30% 大面积上墨会附着不匀、板面发黄
- 丝印离板边留 **0.5 mm 以上**（脚本默认 2.5 mm）
- 背面必须镜像后再出 Gerber，脚本已处理，实物翻过来看才是正的
- 只给外形 + 双面丝印 + 双面铺铜，**不要加阻焊开窗**：一开窗铜就露出来变金属色，线稿就没了
- 不给钻孔层、钢网层：这块板没有孔、没有贴片
- 外形层只能有一个，闭合、不自交；镂空内环最小 **1.0 mm** 宽，太窄工厂锣不出来
- 内直角做不出来（铣刀有直径，内角必留 R≥0.4 mm 的圆角），需要直角配合时给圆角或加让位孔
- 外形不要有 2 mm 以下的尖细突出（发丝、枝丫），锣边会断
- 板子小于 10×10 mm 或异形不好拿时用邮票孔拼板，**不要 V-cut**（V-cut 只走直线）

## 下单参数

| 项 | 值 |
| --- | --- |
| 板材 / 层数 | FR-4 / 2 层 |
| 板厚 | 1.6 mm |
| 尺寸 | 由外形层自动读出，不用手填 |
| 阻焊颜色 | 白（配黑丝印）或黑（配白丝印） |
| 丝印颜色 | 与阻焊反色，**不能同色** |
| 表面处理 | 无铅喷锡 |
| 阻焊开窗 / 半孔 / 阻抗 / 盲埋孔 | 全部无 |
| 板边工艺 | 无 |

## 走 EDA 专用券这条路（可选）

只在两种情况下需要：嘉立创下单页要求**嘉立创 EDA 工程**而不是纯 Gerber，或者要用 EDA 专用券。其余情况都走上面的 Gerber 流程，更短更稳。

```bash
python scripts/eda_project.py --front 正面.png --back 背面.png --out eda-out
```

产出三个 JS：`eda_front.js`（顶丝印，层 3）、`eda_back.js`（底丝印，层 4，已镜像）、`eda_frame.js`（板框 11 层 + 正反面铺铜 + DRC）。几何复用 `make_board.py` 的同一套排版与轮廓代码，所以两条路出来的板子是同一块，不存在“EDA 里位置对不上”。

落笔需要本机有嘉立创 EDA 专业版 v4.x 自带的 CLI，并且 EDA 已经打开：

```bash
lceda-pro doctor                     # 连通自检
lceda-pro session list               # 拿到会话 id
python scripts/eda_project.py --front 正面.png --back 背面.png --out eda-out \
    --invoke --session <会话id>       # 按 front → back → frame 顺序自动跑
```

手动跑也行，顺序不能变，frame 必须最后（它顺带跑 DRC）：

```bash
lceda-pro invoke --session <id> --code-file eda-out/eda_front.js --timeout 300000
lceda-pro invoke --session <id> --code-file eda-out/eda_back.js  --timeout 300000
lceda-pro invoke --session <id> --code-file eda-out/eda_frame.js --timeout 300000
```

写完在 EDA 里看一眼、确认 DRC 通过，再点「一键下单」。

五个已经踩过的坑，改脚本时别重犯：

1. `createProject` 之后必须 `openProject(uuid)`，否则 `createBoard` 返回 `undefined`。
2. 写图元前要走完 `openDocument` → `waitForDocumentReady` → `activateDocument`，少一步就静默失败。
3. `createComplexPolygon` 的数组必须有 `'L'` 分隔符，并且每个环要显式闭合（首点重复一次）。
4. `pcb_PrimitiveLine.create` 会报内部错，线条走 `pcb_PrimitivePolyline.create`，画面走填充。
5. EDA 自带的图片描摹 `convertImageToComplexPolygon` 比例不可信，别用它转线稿。

图层 ID：1 顶铜 / 2 底铜 / 3 顶丝印 / 4 底丝印 / 11 板框 / 12 多层。

## 边界

- 需要异形轮廓但用户没给文件时，可以自己写一条 SVG 闭合 path（`<path d="M ... Z"/>`，宽高写 mm），比让用户开 CAD 快；只要板边贴合人物本身时优先用 `--shape silhouette`。
- 涉及真人照片、姓名、二维码这类可识别信息时，提醒用户别上板：实物会长期流通，印上去收不回来。
- 素材版权归原作者，公开成品图前先确认授权；不要把用户的原图塞进交付 zip 或公开仓库。
- 用户明确要「用 EDA 专用券下单」时才走 EDA 原生工程那条路：`scripts/eda_project.py`（生成 `eda_front.js` / `eda_back.js` / `eda_frame.js`，配 `lceda-pro` CLI 落笔），见上面「走 EDA 专用券这条路」。单纯出 Gerber 不需要 EDA。
- EDA 那条路依赖 Windows 上的嘉立创 EDA 专业版，脚本只负责算几何和拼 JS；没有 CLI 的环境只能生成 JS，不能落笔。
