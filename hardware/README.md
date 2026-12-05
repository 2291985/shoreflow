# 硬件设计

硬件由手机载具、CPL 滤镜安装座、同步盒与可选测距附件组成。手机负责图像采集和计算，ESP32-C3 采集 IMU、TF-Luna 及快门相关状态，通过 USB-CDC `frame-v1` 向 Android 发送。未接附件时可使用纯视觉路径。

| 设计 | 从哪里开始 | 当前状态 |
| --- | --- | --- |
| V2.0 概念工程 | [KiCad 工程](v2.0/electronics/water_flow_sync_v2.kicad_pro) · [线束图](v2.0/electronics/E-05_harness_interconnect.pdf) · [概念装配 STEP](v2.0/mechanical/assembly_v2_concept.step) · [图纸](v2.0/mechanical/drawings) · [渲染](v2.0/renders) | 供结构和接口评审 |
| V2.1 扩展样机设计 | [KiCad 工程](v2.1/pcb_v2_1/water_flow_sync_v2_1.kicad_pro) · [原理图 PDF](v2.1/pcb_v2_1/validation/schematic.pdf) · [Gerber、BOM/CPL](v2.1/pcb_v2_1/production) · [FDM 结构源和导出](v2.1/cad_fdm_v2_1) | 102 × 34 mm 主板。保留本地设计检查报告，实物连接器和适配公差、整机与带附件实水联调仍待确认。 |
| 100 mm 缩板试验 | [试验目录](v2.1/experiments/pcb-100mm) | 预算与机械可行性评估。生产导出属于上表的 102 × 34 mm 主板。 |

## 打开与复现

- PCB 与原理图使用 KiCad 10 打开 `.kicad_pro`。安装对应版本的官方符号和封装。再生成电路时，具体脚本在各 KiCad 工程目录，原理图脚本需将 [KiSkill](https://github.com/AvatarSD/KiSkill) 加入 `PYTHONPATH`。PCB 生成器需安装 `pcbnew` 模块。生成器会重写工作目录中的工程与导出件，建议先复制工程副本。
- V2.1 先用卡尺参数和 `00_vivo_X200s_fit_check_gauge.stl` 检查手机与滤镜安装，再使用 [组装手册](v2.1/02_小白全流程组装与调试手册.md) 和 [打印说明](v2.1/cad_fdm_v2_1/validation/print_settings_petg.md)。生产资料为样机设计记录，投板或贴装前应核对封装、物料值和方向。
- 固件可用 PlatformIO 或 Arduino IDE 打开。PlatformIO 在 `hardware/v2.1/firmware/` 执行 `pio run`。Arduino 入口与第三方依赖见 [固件目录](v2.1/firmware)。
- 在本仓库根目录执行 `python hardware/v2.1/digital_twin/verify_frame_v1.py --self-test` 检查 CRC、流式解析、坏帧恢复与时钟拟合。串口固定为 115200 baud，真实外设可加 `--port COM5` 或替换为对应设备名，串口模式需 `pyserial`。

## 许可范围

原创电子、结构、线束与制造交付设计按 [CERN-OHL-P-2.0](LICENSE) 发布。版权归 ShoreFlow 贡献者所有（2026）。V2.1 的原创固件及数字孪生程序采用 [MIT](../LICENSE)。第三方库与渲染的署名见 [第三方声明](../THIRD_PARTY_NOTICES.md)。
