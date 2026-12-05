# 015 电气前置审查

**V2.0 概念工程稿 · 公开规格建模 · 待卡尺实测后冻结加工**

## 1. 单一 USB-C 路径与 SuperMini 隔离

采用交接规范中的外接面板口方案。J1 是装配态唯一 USB-C 从设备口，CC1、CC2 各以 5.1 kΩ ±1% 接地。A6/B6、A7/B7 分别合并，USBLC6-2SC6 与其 VBUS 参考放在 J1 侧。GPIO18/19 接 SuperMini 原 USB 数据焊盘，按差分对短直走线、同一参考地，与 CC 和供电走线分开。常见 SuperMini 板的针排不引出 GPIO18/19。

待到货确认板卡修订、Type-C 和稳压器路径。移除原板 USB-C 母座，复核原 Rd 焊接点及数据路径，隔离原 VBUS 与外接电源，并隔离板载 LDO 输出后由外部 3V3_SYS 供电。5V 针排留空。外部 J1 的 Rd 为装配态唯一下拉。量测源端到板侧的 D± 贯通、两路 CC 阻值、板载 5V 与外部 3V3_SYS 隔离，取得证据后进入接机。若该批次无法确认可改造焊盘，则该批次暂停装配。GPIO2/8/9 外部留空，保留板载 BOOT 功能。GPIO20/21 经矩阵分配给 UART1，验收时检查启动期间 GPIO21 的输出与协议影响。

[Espressif ESP32-C3 数据表，管脚与 Strapping](https://documentation.espressif.com/esp32-c3_datasheet_en.pdf) · [Apache NuttX SuperMini 板级说明](https://github.com/apache/nuttx/blob/master/Documentation/platforms/risc-v/esp32c3/boards/esp32c3-supermini/index.rst) · [ST USBLC6-2 数据表](https://www.st.com/resource/en/datasheet/usblc6-2.pdf)

## 2. 电源 OR-ing、压差及 USB 负载

USB VBUS 和台架 5V 各经 SS34 后合并，再经 500 mA PPTC 至 5V_SYS。0.35–0.45 V 是前期二极管压降预算，随电流、温度和批次变化。0.315 A 时，按 PPTC 25 ℃ 0.15–0.75 Ω 估算，5.00 V 输入下 5V_SYS 为 4.31–4.60 V。再以 4.75 V 输入、0.50 V 二极管压降和 0.75 Ω 估 4.01 V，保守筛查点未含接点和线损。最高侧按 5.25 V 输入校核，必须在 TF-Luna 端实测 3.7–5.2 V 全程满足，特别是起动、最低 VBUS、轻载和插拔时。相对 3.7 V 下限，低侧筛查留量约 0.31 V。

ME6211C33M5G-N 按 0.20 V 概念压差预算，4.01 V 时相对 3.50 V 门槛约有 0.51 V。掉压指标与能力按实际负载、温度与稳压器规格复核。北醒 A05 列 70 mA 平均、150 mA 峰值。未装红光支路时，按 MCU 90 mA、IMU/OLED 25 mA、RGB 36 mA、TF-Luna 150 mA 和零星负载 14 mA 合计 315 mA 作为初始筛查。若灯珠批次按全亮 60 mA，预算上调为 339 mA，在上述保守电源条件下 5V_SYS 约为 4.00 V。手机 OTG 供电及浪涌阈值待测，PPTC 额定保持电流亦随温度降额。

USB 入口与基础电路从小电容起步。预留 470 µF 及顶盒 47 µF 默认 DNP，顶盒为可拆装支路。正式接机前要核对整机等效容性负载、VBUS 上升沿及启动浪涌。若台架发现直接挂接顶盒过载，需独立通过限流缓启动验证后再挂接。首次测试仅接台架口、断开 USB 和顶盒，保持限流并监测 3V3_SYS 和启动电流。

[Vishay SS34 数据表](https://www.vishay.com/docs/88751/ss32.pdf) · [Littelfuse 1206L 数据表](https://www.littelfuse.com/assetdocs/resettable-ptcs-1206l-datasheet?assetguid=2b6a1515-d4ee-4c83-8bd4-152b4901b8f5) · [Microne ME6211 数据表](https://datasheet.lcsc.com/lcsc/1811131510_MICRONE-Nanjing-Micro-One-Elec-ME6211C33M5G-N_C82942.pdf) · [北醒 TF-Luna A05 数据表](https://ai.benewake.com/en/resources/technical-documents/tf-luna-datasheet/)

## 3. I²C 模块上拉与 CPL 扩展

GY-521 和 0.96″ SSD1306 按可能各带 4.7 kΩ 或 10 kΩ 计算。每条线并联值分别为 2.35 kΩ、3.20 kΩ、5.00 kΩ。三种情况下，按 VOL=0.4 V，灌电流分别约 1.23、0.91、0.58 mA。400 kHz 的 300 ns 上升时间上限按 tᵣ≈0.8473 RₚCᵦ计算，三种组合对应电容上限约 151、111、71 pF。两模块带上拉时，底板一对 4.7 kΩ 标为 DNP。两模块上拉均缺时，装一对并测波形。限定采购 SDA/SCL 上拉至 3.3 V 兼容电平的批次，核对 GY-521 板上稳压后实际 IMU 电源与逻辑电平。

首次联调以 100 kHz 验证地址 0x68、0x3C 后测上升时间，再验证 400 kHz。J_CPL_EXP 的 5V_SYS 供选配驱动，SDA/SCL 为 3.3 V。接入后需重新实测阻值与上升时间。AD0 接地，IMU INT 单独接 GPIO5。

[NXP UM10204 I²C 规范，Fast-mode 电气参数与上拉计算](https://www.nxp.com/docs/en/user-guide/UM10204.pdf)

## 4. WS2812B 电平兼容

按常见旧款 VIH≥0.7·VDD，4.60–4.65 V 轨的 VIH 为 3.22–3.26 V，与名义 3.3 V 的差仅 0.045–0.08 V。GPIO 高态保证值低于名义供电，直接连线缺乏保证。Worldsemi 不同后缀的阈值不同。本稿使用与灯珠共轨的 TI SN74LV1T34DBVR 缓冲，保持 330 Ω DIN 串阻和本地退耦。该器件供电范围 1.65–5.5 V，输入门限随供电变化，5 V 工况 VIH 为 2 V。台架验证最低供电、全亮时 DIN 高态和边沿。若改用 74AHCT1G125，需满足其至少 4.5 V 供电条件。

[TI SN74LV1T34 数据表](https://www.ti.com/lit/ds/symlink/sn74lv1t34.pdf) · [Worldsemi WS2812B 版本变更说明](https://www.world-semi.com/web/index.php?classid=22&id=587&lanstr=en&topclassid=19)

## 5. 顶盒连接与主动红光边界

PH2.0-6P 两端 1:1，1 为 5V_TOP、2 为 GND、3 为 TF_TX、4 为 TF_RX、5 为预留 LASER_K_SW、6 为 GND_RET，地线共参考。PH2.0 与 TF-Luna 的 GH1.25 各保留独立配对端。A05 UART 模式下 GH Pin5 悬空，Pin6 保留悬空。3.5 mm TRS 仅配套干接点快门线，Tip/Ring 在盒内同节点，Sleeve 接地，端口设 ESD 和输入 RC。USB-C 线束为有数据通路的成品线。

双红光模块与相关启用件默认 DNP。外壳仅保留两个有盲封的实验孔。可选光学辅助模块未完成人眼安全验证，主原型采用非主动定标。AO3400、串联硬开关和硬件上电指示仅为后续失效审查提供电路边界。软件 15 s 限时属于功能目标。LED 状态只能说明回路供电，不能证明发射或功率。选型、实物光功率、光束和反射风险须独立评估后才决定是否装配。测距 TF-Luna 依自己独立的 A05 规格与安装要求，主原型可关闭其能力位。

[北醒 TF-Luna 用户手册，硬件接口](https://ai.benewake.com/en/resources/technical-documents/tf-luna-user-manual/) · [JST PH 连接器](https://www.jst-mfg.com/product/index.php?lang=en&series=199)

## 6. 工程证据范围

原理图按模块级原型设计。目前均为规格核对和预算计算。到货后先确认板型、引脚、接头配对方向及保护电路，再做通断、限流上电、负载瞬态、USB 枚举和 400 kHz 波形验收。ERC 查图内可表达的规则，台架验收单独留证。
