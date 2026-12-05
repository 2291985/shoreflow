# 岸测流场 · ShoreFlow

岸测流场是一套便携式水面图像测速原型。手机或岸边相机采集水面影像，软件用岸边静止参照检查相机运动，经水面平面标定后估计局部表面速度和方向。项目提供浏览器原型、Android App、C++17 算法核，以及可选同步设备的可编辑设计。

![V2.0 装置概念渲染](hardware/v2.0/renders/R-06_tripod_full_rig.png)

上图是 V2.0 装置概念渲染。屏幕中的公开数据片段来源见 [VGC2020 署名](data/third-party/vgc2020/README.md)。

## 下载 Android APK

[**直接下载 FlowVis v0.9 评审版 APK**](https://github.com/2291985/shoreflow/releases/download/v0.9-review/flowvis-v0.9-arm64-debug.apk) · [查看发布页和更新记录](https://github.com/2291985/shoreflow/releases)

适用于 **Android 8.0（API 26）及以上的 ARM64 手机**。也可以在发布页展开 **Assets**，选择 `flowvis-v0.9-arm64-debug.apk`。下载后在手机的文件管理器中打开 APK。如果系统提示需要授权，可为打开 APK 的浏览器或文件管理器临时启用「允许安装未知应用」。打开 App 后按提示授予相机权限。评审版支持手机离线演示。

如果系统提示签名冲突，请先导出旧版测量记录，再卸载旧包并安装。相同签名的后续版本可以覆盖升级。团队打包、签名和发版步骤见 [Android 迭代与发布](water_surface_prototype/android_app/RELEASING.md)。

## 从合成样例开始

在仓库根目录运行以下命令。Python 3.10 或更新版本即可启动本地 Web 服务。

```bash
cd water_surface_prototype
python server.py
```

打开终端输出的完整地址。默认端口为 `8765`。在主页可导入本机视频或进入实时采集，打开 `/lab` 可运行合成样例。Windows 可双击 `start_local.cmd`。

使用自己的视频时，先固定机位，选择静止岸边参照，在同一水面平面上布设已知坐标的标定点，再选取水域。程序会记录有效覆盖率、时序和拒测原因。手机和电脑可通过同一局域网访问 Python 服务。浏览器实时调用相机需要安全上下文，手机实时采集可直接使用 Android App。详见 [实时版操作说明](water_surface_prototype/实时版使用说明.md)。

## 软件

| 组件 | 用途 |
| --- | --- |
| [`web/`](water_surface_prototype/web) 与 [`server.py`](water_surface_prototype/server.py) | 实时测量、离线视频操作、本地采样和导出 |
| [`core_cpp/`](water_surface_prototype/core_cpp) | C++17 核，包含 NCC、正射网格、KLT-PTV 和 PTV/PIV 融合等版本化算法配置 |
| [`desktop_eval/`](water_surface_prototype/desktop_eval) | 桌面回放、JSON Schema、冻结基线与逐格一致性比较 |
| [`android_app/`](water_surface_prototype/android_app) | CameraX、离线 WebView、JNI、USB-CDC `frame-v1` 接入和回放测试 |

软件构建与回归命令见 [构建说明](water_surface_prototype/README.md)。

## 硬件与数据

- [硬件设计](hardware/README.md) 提供 V2.0 概念装配和 V2.1 KiCad 工程、Gerber、BOM/CPL、STEP/STL、ESP32-C3 固件及 Wokwi 验帧资料。
- [数据目录](data/README.md) 汇总河工模型现场结果、公开基准、逐项来源、许可证和视频获取入口。回归需要的合成定标样例随软件提供。

现场记录用于说明原型在指定条件下的测量和拒测表现。白马河工模型的 1 m 示踪记录来自三个局部轨迹。断面流量估计还需断面几何、深度和垂向速度假设。V2.1 处于样机设计阶段，整机装配、公差与实水条件下的硬件同步仍待验证。

## 许可证

项目原创软件（含固件和仿真程序）采用 [MIT](LICENSE)。原创硬件设计及其交付文件采用 [CERN-OHL-P-2.0](hardware/LICENSE)。第三方材料按 [数据署名及许可](data/README.md#许可与署名) 与 [第三方声明](THIRD_PARTY_NOTICES.md) 使用。
