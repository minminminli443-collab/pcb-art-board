# pcb-art-board

把一张线稿变成能直接下单打样的**双面丝印 PCB 艺术板**：一条命令出 5 个 Gerber，默认不用开 EDA、不用手工描线；需要走 EDA 专用券时也能直写嘉立创 EDA 工程。

```bash
python scripts/make_board.py --front 正面.png --back 背面.png --out out
# out/gerber.zip 是脚本打好的下单包 → 丢进嘉立创下单助手 → 尺寸自动读出
```

整条链路是确定性的图像处理：提线 → 自动排版 → 矢量化 → 出 Gerber。同一张图每次跑出来的结果完全一样，不存在“再生成一次试试”。

## 能出什么

每块板固定 5 层，正好是丝印艺术板需要的全部：

| 文件 | 层 | 作用 |
| --- | --- | --- |
| `art-F_Silkscreen.gto` | 顶层丝印 | 正面图案 |
| `art-B_Silkscreen.gbo` | 底层丝印 | 背面图案，已自动镜像 |
| `art-F_Cu.gtl` / `art-B_Cu.gbl` | 双面铜 | 铺铜，让板面反光统一 |
| `art-Edge_Cuts.gm1` | 外形 | 板边，唯一的切割层 |

外加 `预览.png`（正反面一眼看效果）、`报告.txt`（墨量校验，2%~30% 之外会直接报错）、`正面.svg` / `板框.dxf`（要改图时用），以及已经打好的 `gerber.zip`。

## 先看一个现成的例子

`examples/` 里有一组完全原创、无版权问题的线稿（正面猫、背面月牙+星星），可以不用自己准备图就跑通全流程：

```bash
pip install -r requirements.txt
python examples/make_sample.py      # 生成 examples/lineart_front.png、lineart_back.png
python scripts/make_board.py --front examples/lineart_front.png \
    --back examples/lineart_back.png --out examples/sample-board
```

产物就是下面这张预览图（`examples/sample-board/` 里还有 `gerber.zip`、`报告.txt`、`预览.png`）：

![示例板预览](examples/sample-board/预览.png)

100×70 mm / 400 dpi / 0.20 mm 线宽，墨量校验全部通过。

## 三种板形

- **矩形 / 椭圆**：`--shape rect`（默认，可给 `--radius`）或 `--shape ellipse`，尺寸用 `--size 100x70` 指定。
- **任意轮廓**：`--outline heart.svg`，`.svg` 或 `.dxf` 里的一条闭合路径当板边，支持镂空内环。
- **人物剪影**：`--shape silhouette`，不给任何轮廓文件，直接从线稿内容推出人形板边。只能给一张正面图，原图四周要留白。

```bash
python scripts/make_board.py --front a.png --back b.png --shape silhouette --size 100x100 --out out
```

## 为什么默认不用 EDA

艺术板只有外形、丝印、铺铜，没有网络、没有焊盘、没有钻孔——EDA 里这些全是手工劳动。这里把排版和矢量化的规则写死在脚本里，省掉的是绘图时间，不是工艺要求。

代价是必须守住工艺红线，脚本会在报告里替你检查：

- 丝印线宽 ≥ 0.20 mm（0.30 mm 更耐刮）
- 墨量 2%~30%，低于 2% 说明图丢了，高于 30% 大面积上墨会印不匀
- 丝印离板边 ≥ 0.5 mm
- 镂空槽 ≥ 1.0 mm 宽，内角 ≤ R0.4 的尖角做不出来
- 外形不要有 2 mm 以下的尖细突出，锣边会断
- 异形小件用邮票孔拼板，不要 V-cut（V-cut 只走直线）

## 需要 EDA 专用券时

嘉立创下单页如果要求「嘉立创 EDA 工程」而不是纯 Gerber（常见于 EDA 专用券），另有一条路：

```bash
python scripts/eda_project.py --front 正面.png --back 背面.png --out eda-out
```

生成 `eda_front.js` / `eda_back.js` / `eda_frame.js` 三个脚本，配嘉立创 EDA 专业版自带的 `lceda-pro` CLI 在编辑器里直接落笔，几秒写完一块板（丝印填充 + 板框 + 铺铜 + DRC）。几何和 Gerber 那条路共用同一套排版代码，两条路出来的是同一块板。

```bash
lceda-pro doctor
lceda-pro session list
python scripts/eda_project.py --front 正面.png --back 背面.png --out eda-out --invoke --session <会话id>
```

需要 Windows 上的 EDA 专业版 v4.x；没有 CLI 的环境只能生成 JS，不能落笔。细节和五个踩过的坑见 `SKILL.md`。

## 安装成一个 Agent Skill

仓库根目录的 `SKILL.md` 就是技能定义，把整个目录放进 skill 根目录即可：

```
<skill 根>/
└── pcb-art-board/
    ├── SKILL.md
    ├── requirements.txt
    ├── scripts/make_board.py
    ├── scripts/outline.py
    ├── scripts/eda_project.py
    └── references/lineart-prompt.md
```

之后把线稿交给 Agent 并说“做成 PCB 艺术板”，它会自己跑脚本、看预览、核对墨量。缺依赖时脚本会直接提示装 `requirements.txt`，不会甩一段 traceback。

## 素材从哪来

`references/lineart-prompt.md` 里是一段把彩色插画转成白底黑线的提示词（含阈值自检），适合手里只有彩图的情况。已经是线稿的直接用。

## 结构

```
├── SKILL.md                     # 技能定义：流程、参数、工艺红线、下单参数、EDA 路线
├── requirements.txt             # Python 依赖
├── scripts/
│   ├── make_board.py            # 主脚本：提线 / 排版 / 矢量化 / 导出
│   ├── outline.py               # SVG、DXF 闭合轮廓解析
│   └── eda_project.py           # 嘉立创 EDA 专业版工程脚本生成（EDA 专用券路线）
├── examples/
│   ├── make_sample.py           # 自绘原创线稿（无版权素材）
│   ├── lineart_front.png        # 正面：猫
│   ├── lineart_back.png         # 背面：月牙 + 星星
│   └── sample-board/            # 跑出来的示例板（预览、报告、Gerber、zip）
└── references/
    └── lineart-prompt.md        # 彩图转白底黑线的提示词
```

## 依赖

Python 3.9+、`opencv-python`、`numpy`、`pillow`：

```bash
pip install -r requirements.txt
```

EDA 路线另需 Windows 上的嘉立创 EDA 专业版 v4.x。

## 许可

MIT。素材版权归原作者，本仓库不带任何角色图片。
