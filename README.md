# pcb-art-board

把一张线稿变成能直接下单打样的**双面丝印 PCB 艺术板**：一条命令出 5 个 Gerber，不用开 EDA、不用手工描线。

```bash
python scripts/make_board.py --front 正面.png --back 背面.png --out out
# out/gerber/ 里的 5 个文件平铺打 zip → 丢进嘉立创下单助手 → 尺寸自动读出
```

整条链路是确定性的图像处理：提线 → 自动排版 → 矢量化 → 出 Gerber。同一张图每次跑出来的结果完全一样，不存在"再生成一次试试"。

## 能出什么

每块板固定 5 层，正好是丝印艺术板需要的全部：

| 文件 | 层 | 作用 |
| --- | --- | --- |
| `art-F_Silkscreen.gto` | 顶层丝印 | 正面图案 |
| `art-B_Silkscreen.gbo` | 底层丝印 | 背面图案，已自动镜像 |
| `art-F_Cu.gtl` / `art-B_Cu.gbl` | 双面铜 | 铺铜，让板面反光统一 |
| `art-Edge_Cuts.gm1` | 外形 | 板边，唯一的切割层 |

外加 `预览.png`（正反面一眼看效果）、`报告.txt`（墨量校验，2%~30% 之外会直接报错）、`正面.svg` / `板框.dxf`（要改图时用）。

## 三种板形

- **矩形 / 椭圆**：`--shape rect`（默认，可给 `--radius`）或 `--shape ellipse`，尺寸用 `--size 100x70` 指定。
- **任意轮廓**：`--outline heart.svg`，`.svg` 或 `.dxf` 里的一条闭合路径当板边，支持镂空内环。
- **人物剪影**：`--shape silhouette`，不给任何轮廓文件，直接从线稿内容推出人形板边。只能给一张正面图，原图四周要留白。

```bash
python scripts/make_board.py --front a.png --back b.png --shape silhouette --size 100x100 --out out
```

## 为什么不用 EDA

艺术板只有外形、丝印、铺铜，没有网络、没有焊盘、没有钻孔——EDA 里这些全是手工劳动。这里把排版和矢量化的规则写死在脚本里，省掉的是绘图时间，不是工艺要求。

代价是必须守住工艺红线，脚本会在报告里替你检查：

- 丝印线宽 ≥ 0.20 mm（0.30 mm 更耐刮）
- 墨量 2%~30%，低于 2% 说明图丢了，高于 30% 大面积上墨会印不匀
- 丝印离板边 ≥ 0.5 mm
- 镂空槽 ≥ 1.0 mm 宽，内角 ≤ R0.4 的尖角做不出来
- 外形不要有 2 mm 以下的尖细突出，锣边会断
- 异形小件用邮票孔拼板，不要 V-cut（V-cut 只走直线）

## 安装成一个 Agent Skill

仓库根目录的 `SKILL.md` 就是技能定义，把整个目录放进 skill 根目录即可：

```
<skill 根>/
└── pcb-art-board/
    ├── SKILL.md
    ├── scripts/make_board.py
    ├── scripts/outline.py
    └── references/lineart-prompt.md
```

之后把线稿交给 Agent 并说"做成 PCB 艺术板"，它会自己跑脚本、看预览、核对墨量。

## 素材从哪来

`references/lineart-prompt.md` 里是一段把彩色插画转成白底黑线的提示词（含阈值自检），适合手里只有彩图的情况。已经是线稿的直接用。

## 结构

```
├── SKILL.md                     # 技能定义：流程、参数、工艺红线、下单参数
├── scripts/
│   ├── make_board.py            # 主脚本：提线 / 排版 / 矢量化 / 导出
│   └── outline.py               # SVG、DXF 闭合轮廓解析
└── references/
    └── lineart-prompt.md        # 彩图转白底黑线的提示词
```

## 依赖

Python 3.9+、`opencv-python`、`numpy`、`pillow`。

## 许可

MIT。素材版权归原作者，本仓库不带任何角色图片。