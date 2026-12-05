# 工单 015 · V2.0 交付总报告

**V2.0 概念工程稿 · 公开规格建模 · 待卡尺实测后冻结加工**

初版交付日期为 2026-12-02。最近更新于 2026-12-03 00:30 +08:00，纳入工单 015b。作业根目录为 `F:\课外\挑战杯`，硬件产物位于 `硬件设计方案/V2.0`。新图供概念方案评审、装配复核与展示排版使用。

## P0 工具门禁

| 工具 | 实际路径 | 版本及结果 |
|---|---|---|
| KiCad CLI | `C:\Program Files\KiCad\10.0\bin\kicad-cli.exe` | 10.0.8，`--version` 退出 0 |
| Blender | `C:\Program Files\Blender Foundation\Blender 5.3\blender.exe` | 5.3.0，`--version` 退出 0；Cycles 探测到 RTX 5060 Laptop GPU |
| Graphviz | `C:\Program Files\Graphviz\bin\dot.exe` | 16.1.2，`-V` 退出 0；SVG 探针生成 1391 字节 |
| FreeCADCmd | `C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe` | 1.1.4，`--version` 退出 0；TechDraw 投影探针通过 |
| 项目 Python | `F:\课外\挑战杯\.work\hw_v2_env\Scripts\python.exe` | Python 3.14.5；build123d 0.13.0、WireViz 0.4.1、Pillow 13.0.0、trimesh 5.2.2、CairoSVG 2.9.1 全部导入；1×2×3 实体体积为 6 mm³ |

在用户技能目录和项目预装源码核对 KiSkill、kicad-happy、schematic-humanizer、text-to-cad、blender-skills 及 FreeCAD 工作流。KiCad 和 FreeCAD 的实际位置由当前用户安装记录与可执行探测确认。

## P1 公开规格与电气设计判断

已记录 vivo V2458A 的官方外廓，后摄圆环位置依据 vivo 官方外观图比例估读。实际镜头凸起、单颗镜头光轴、CPL 料号和模块尺寸保持待测。电气采用单独的外接 USB-C 数据端，原板 USB 和稳压路径须依到货修订隔离。灯珠用共轨 SN74LV1T34 缓冲。双红光器件和启用支路默认 DNP，主原型以非主动方式定标。[P1 尺寸表](../01_P1器件与尺寸锁定表.md) · [电气前审](electronics_pre_review.md)

## P2 电气交付

- [KiCad 原生工程](../electronics/water_flow_sync_v2.kicad_pro) · [E-01 至 E-04 合集](../electronics/E-01–E-04%20原理图.pdf) · [分图 SVG](../electronics/svg/) · [原生网表](../electronics/water_flow_sync_v2.net) · [BOM CSV](../electronics/BOM.csv)
- [E-05 WireViz 线束图](../electronics/E-05_harness_interconnect.pdf) · [线路定义](../electronics/E-05_harness_interconnect.yml) · [线束 BOM](../electronics/E-05_harness_interconnect.bom.tsv)
- KiCad ERC 共 **0 条违规**，无排除规则。原生网表比对覆盖 **32 组网络、164 个 Ref/Pin 归属、55 个唯一实体参考号**。kicad-happy 单独报告 3 条 error、1 条 warning、34 条 info；逐条说明见审计。分析范围为模块图纸和网表。[ERC](erc_report.json) · [电气审计](electronics_audit.md)

## P3 机械交付与数值复核

- [装配 STEP](../mechanical/assembly_v2_concept.step) · [爆炸 STEP](../mechanical/assembly_v2_exploded.step) · [单零件多实体 STEP](../mechanical/assembly_v2_multibody.step) · [参数化源](../mechanical/assembly_v2.py)
- [分件 STEP](../mechanical/parts/) · [分件 STL](../mechanical/meshes/) · [M-01 至 M-07 工程图](../mechanical/drawings/) · [模型清单](../mechanical/assembly_manifest.json)
- 76 个概念零件形体均有效，分件 STL 全部通过水密和面方向检查，其中 6 件标记为打印件。随主体装配 STEP 输出 61 个实体，未计入展示三脚架。按包围盒筛出的 90 对候选执行布尔交集，阈值 0.00001 mm³，结果为 0 对干涉。总装外廓 **223.85 × 167.00 × 45.30 mm**。承力结构测了 9 个固定截面，最薄 **2.80 mm**。两盲封实验位中心距 **50.00 mm**。
- CPL 安装面距概念镜头玻璃 **1.22 mm**，与后摄圆环共轴。按偏心 14.8 mm、入瞳半径 2 mm、轴向缩进 1.5 mm 和半视场角 60° 的假设，滤镜面及前孔径径向余量分别为 **1.27 mm** 与 **1.13 mm**。这是一组概念光线净空条件。主摄单镜头中心和手机实际超广角视场仍须辨识和实测，白墙试装才可判断是否出现暗角。
- PH 与 USB-C 两条线束中心线分别约 190.12 和 151.26 mm，各两处 R15 圆弧。线夹拆卸路径、插拔力、热熔嵌件及承力需经装机复核。
- 三个 STEP 经 build123d 读回复核，FreeCAD 1.1.4 独立读入原始整机 STEP 的 61 个实体，并以 TechDraw 计算 25 个投影。原始整机 STEP 为 ISO 10303 AP214，SHA-256 为 `8d0e8be23d0c73923d3306606b73ffa5b2ac4066efe3ff8e3471789577af58c0`。
- 本机 **SOLIDWORKS Visualize Professional 2025** 直接导入原始整机 STEP，完整几何可见，预览显示 7,548 个多边形。**SOLIDWORKS 2025 SP1.1** 进入装配读取并开始加载子件，随后逐件提示“默认模板不可用”。保持用户已有模板设置，原始装配的完整导入待在已配置有效零件和装配模板的环境复核。单零件多实体 STEP 保留 61 个实体和相同外廓，已通过几何读回。

[机械校验](mechanical_checks.json) · [STL 拓扑核验](mesh_checks.json) · [TechDraw 投影数据](techdraw_projections.json)

## P4 同源渲染目视核验

采用 Blender 5.3.0 无头 Cycles，RTX 5060 Laptop GPU OptiX，1920 × 1440，80 样本上限，OpenImageDenoise，AgX。Blender 导入参数化装配对应的高精度分件网格。R-03 以同一组装配拆解偏移生成，R-04 为同源局部剖开。原始 HUD 贴图和工程内截图的 SHA-256 一致，OLED 贴图由 Pillow 生成，128 × 64 基础点阵并整数倍放大。

| 图片 | 打开后复核结果 |
|---|---|
| [R-01 镜头侧](../renders/R-01_lens_side_studio.png) | 浅青滤镜下可辨三枚镜头。滤镜与居于后盖短轴中线的后摄圆环对合，左 PH 与右 USB-C 各有明确端点。 |
| [R-02 操作侧](../renders/R-02_operator_side_studio.png) | 原 APK HUD 正向，文字及流矢量可辨。OLED 显示示意读数，三键、三灯、硬开关和 TRS 口可见。 |
| [R-03 爆炸装配](../renders/R-03_exploded_assembly.png) | 可辨顶盒、滤镜和手机、兔笼、同步盒、嵌件及球台。展示态移开线束以显露装配件。 |
| [R-04 同步盒剖视](../renders/R-04_sync_box_cutaway.png) | 剖开处可辨板件占位和支承。上嵌件、三键、OLED、红色滑块及 3.5 mm 口均显示。 |
| [R-05 河岸合成](../renders/R-05_riverside_composite.png) | 沿用既有内部部署示意，底图为 VGC2020 Video_8 第 0 帧。镜头以 36.9° 概念姿态指向河面，轴向箭头来自投影，底图红色标记来自原视频。正式实景照片计划于 2026-12-04 周五实水实验拍摄。 |
| [R-06 三脚架](../renders/R-06_tripod_full_rig.png) · [透明底](../renders/R-06_tripod_full_rig_rgba.png) | 球台与三脚支撑完整展示，线束两端接入相应接口；透明版本的 alpha 范围为 0–255。 |

[渲染设置](../renders/render_facts.json) · [贴图来源和 HUD 哈希](../renders/textures/sources.json)

## 复现命令与实际退出码

下列以任务根目录为起点。版本探测和执行均在本机完成。KiSkill 来源路径在 `.work/hw_v2_skills_src/KiSkill`，先置入 `PYTHONPATH`。WireViz 运行前将 Graphviz 的 `bin` 放入当前 PowerShell 的 PATH。

| 验证 | 实际运行的命令或入口 | 退出码／结果 |
|---|---|---|
| 四页生成 | 项目 Python `electronics/generate_schematics.py` | 0 |
| 电气规则 | `kicad-cli sch erc --format json --severity-all --exit-code-violations -o ../validation/erc_report.json water_flow_sync_v2.kicad_sch` | 0 |
| 原生导出 | `kicad-cli sch export netlist --format kicadxml` 与 `--format kicadsexpr`，`sch export bom`、`sch export svg` 和 `sch export pdf --pages` | 0 |
| 静态分析 | `analyze_schematic.py water_flow_sync_v2.kicad_sch --output ../validation/kicad_happy_analysis.json`，`analyze_emc.py --schematic ../validation/kicad_happy_analysis.json` | 0／0，工具发现详见电气审计 |
| 线束 | 项目 Python `electronics/export_harness.py`，内部运行 `wireviz -f st -o <工程暂存目录> E-05_harness_interconnect.yml` | 0 |
| B-rep 导出及验证 | 项目 Python `mechanical/assembly_v2.py`，`validation/mechanical_checks.py` | 0／0 |
| 投影和制图 | 机械目录下以 `FreeCADCmd -c` 执行 `project_techdraw.py`，再以项目 Python 运行 `make_drawings.py` | `TECHDRAW_OK 25`，制图退出 0 |
| 贴图和 Blender | 项目 Python `renders/prepare_textures.py`，`blender -b --factory-startup --python-exit-code 1 -P renders/render_v2.py`，项目 Python `renders/compose_riverside.py` | 0／0／0 |
| 文件闭环 | 项目 Python `validation/verify_deliverables.py` | 0，[机器核验](delivery_checks.json) |

## 015b 视觉与标注精修

- M-01 的 45.30 mm 尺寸移至俯视图右侧留白，M-05 的预留孔位注记移入右下框，M-07 的 USB-C 注记移向右下留白并将主视图向左移 6 mm。重导 M-01 至 M-07 的 SVG、PDF、PNG，逐张打开三处目标图确认文字、非关联轮廓和视图边框之间留有空隙。[工程图](../mechanical/drawings/)
- E-05 缩短指定端口和 W2 的说明，为相邻端口标题一并补足横向留白。打开最终图核对表头和边线，图中文字完整。对照前后 YAML 确认引脚、连接关系及其余字段一致。[线束图 PDF](../electronics/E-05_harness_interconnect.pdf) · [线束 BOM](../electronics/E-05_harness_interconnect.bom.tsv)
- R-01、R-02、R-03、R-04、R-06、R-06A 使用 85 mm 透视相机，按包围盒与两向视场角留出 6%–8% 的最小画面边距。AgX 使用 Medium High Contrast，主光与补光为 5.4 W 和 1.8 W，条形轮廓光突出机身和金属边缘。逐张打开 1920 × 1440 成图复核，R-01 可辨 CPL 下三枚镜头，R-02 保持真实 HUD，R-04 的 OLED 和丝印可读，R-06A 透明轮廓完整。[渲染设置](../renders/render_facts.json)
- 全交付校验退出 0，报告 32 组网络、164 个 Ref/Pin 归属、55 个唯一实体参考号、76 个分件形体的 STEP/STL、6 个打印设计和 7 张渲染图。R-06A 的 alpha 范围为 0–255。前后核对 8,161 个受保护文件的路径及 SHA-256，一致；其中包括 KiCad、装配和分件、原始截图、R-05 以及 015 初版回执。[机器核验](delivery_checks.json) · [015b 回执](../../../agent_handoff/codex_to_agy/015b_visual_and_annotation_polish_reply.md)

以下为 015b 从工作区根目录实际执行的复现命令，四个生成及验证入口均退出 0。

```powershell
$python = '.work/hw_v2_env/Scripts/python.exe'
$v2 = '硬件设计方案/V2.0'
& $python "$v2/mechanical/make_drawings.py"
$env:Path = 'C:\Program Files\Graphviz\bin;' + $env:Path
& $python "$v2/electronics/export_harness.py"
& 'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe' -b --factory-startup --python-exit-code 1 -P "$v2/renders/render_v2.py" -- --shots R-01,R-02,R-03,R-04,R-06,R-06A
& $python "$v2/validation/verify_deliverables.py"
```

## 待 AGY 复核

按实际 SuperMini 修订和传感模块复核引脚、供电及线束端接。请复查 SOLIDWORKS 的模板环境和 STEP 的正式装配读入，重点看 1/4″-20 承力链、冷靴接合与插拔空间。到货后量测手机和 CPL，使用白墙确认暗角，再完成限流台架上电、OTG 枚举及 400 kHz I²C 波形检查。双红光模块继续作为未装的可选实验位。四个受保护区未作为输出位置。
