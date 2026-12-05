# 015 原理图与线束审计

**V2.0 概念工程稿 · 公开规格建模 · 待卡尺实测后冻结加工**

## 验证证据

| 项目 | 实际结果 | 证据 |
|---|---|---|
| KiSkill 几何验证 | 四页全部通过；按页为 56 / 36 / 55 / 36 段线和 7 / 0 / 7 / 1 个结点 | [原理图生成器](../electronics/generate_schematics.py) |
| KiCad 10.0.8 ERC | 四页，命令退出 0，共 0 条违规、0 条排除 | [原始 ERC](erc_report.json) |
| 原生 XML 网表比对 | 32 组网络、164 个 Ref/Pin 归属逐组一致；55 个唯一实体参考号 | [自动核验](delivery_checks.json) · [声明网络](electrical_declared_nets.json) · [XML](../electronics/water_flow_sync_v2.xml) |
| kicad-happy 原理图分析 | 退出 0，报告保留 3 条 error、1 条 warning、34 条 info，见下文 | [原始分析](kicad_happy_analysis.json) |
| kicad-happy EMC 查看 | 退出 0，工具报 0 条 finding。输入仅有原理图 | [原始分析](kicad_happy_emc.json) |
| 图面复核 | 查看了 E-01 至 E-04 各页及 USB/供电、输入 RC 和可选支路。移开共线标签、地符号及稳压器文字后重导出 | [E-01](E-01_schematic_visual.png) · [E-02](E-02_schematic_visual.png) · [E-03](E-03_schematic_visual.png) · [E-04](E-04_schematic_visual.png) |
| E-05 | WireViz 正常退出。PH 针号 1:1；USB-C 依逻辑信号；TRS Tip/Ring 在 J3 盒内同节点，按钮端 Ring 悬空 | [YAML](../electronics/E-05_harness_interconnect.yml) · [图](../electronics/E-05_harness_interconnect.pdf) |

## 静态审计发现

| 规则 | 处置 |
|---|---|
| `DS-001` | 通用模块没有已冻结批次和 MPN。厂家公开资料列于前置审查，并据此核对 IC 及模块引脚。实际 SuperMini、GY-521、OLED、USB-C 连接器的板级料号与针位仍待确认。 |
| `SS-001` | BOM 为概念原理图清单。DNP 和可选支路可识别，通用模块与无源器件的采购料号待复核。 |
| `UC-004` | J1 入口电容为 100 nF，5V_SYS 另有退耦。保持较小入口电容以便首轮控制浪涌。接机前核对模块附加电容、插入瞬态和 TF-Luna 起动电流。 |
| `VM-001` | 规则未识别 U6 为电平转换缓冲。网表中 `STATUS_RGB` 仅连接 U2 的 GPIO10 与 U6 的 A。U6 的 Y 经 330 Ω 接 D4 的 DIN，U6 与 D4 使用同一 5V_SYS。电气门槛依据 TI 数据表，实装后核对高低电平和边沿。 |

## 逐网复核重点

- J1 A5/B5 各独立连接 5.1 kΩ Rd。D+/D− 分别合并双面触点，并按 USBLC6-2SC6 的两个直通通道配置同网。严禁同时装配第二个 USB-C 数据端。
- 5V_OR 经过 PPTC，3V3_SYS 由外部 LDO 输出。箱内板载 LDO 及原有 USB 路径的隔离点须按到货板确认。
- U2 的 GPIO2/8/9 为外部 NC。TF-Luna Pin 5/6 为 NC。红光支路及相关启用件为 DNP。
- E-05 的 0.22 m PH 成品目标包含端接和服务留量。CAD 的活动路径中心线约 190.12 mm，USB-C 对应 151.26 mm。成品实际公差、装配与插拔手感待核对。

V1 输入为文字与矢量示意。此次等同性比对使用明确声明的 V2 引脚归属和原生导出网表。没有 V1 原生网表可做跨版原生比对。当前分析范围为模块原理图，PCB、EMC 实测、温升及台架实测均留至装机阶段。
