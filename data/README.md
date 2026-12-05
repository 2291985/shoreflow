# 数据来源与复现索引

仓库内的参考数据集中在本目录。大体积视频和数据集原始归档通过下方来源取得。下载后可解压到 `data/external/<数据集名>/`，保留原作者的目录结构和许可文件。该路径已加入 Git 忽略规则。

| 数据来源 | 仓库内容或获取方式 | 可作何种对照 |
| --- | --- | --- |
| VGC2020，Bodart、Le Coz、Jodeau、Hauet，2023 | [控制点、测深和断面流量表](third-party/vgc2020)，[原始发布页](https://entrepot.recherche.data.gouv.fr/dataset.xhtml?persistentId=doi%3A10.57745%2FKVNIHX) | Video 8 为手机斜拍，另有岸基、其他便携及无人机视频。`q_ref` 是断面流量参考（m³/s），表格还含参赛者的 Fudaa-LSPIV 处理参数及流量结果。 |
| DTU UAS PIV / ADCP，Bandini 等，2021 | [MAT 与原说明](third-party/dtu-uas-piv)，[Zenodo 视频包](https://zenodo.org/records/5149856) | 无人机俯视。按站点提供 ADCP 或 OTT MFpro 参考，并有部分雷达数据和 PIV 算法结果。使用前按原说明对齐测线、仪器量和坐标。 |
| NTNU 明渠实验，Meier 等，2022 | [流速与水位 CSV](third-party/ntnu-open-channel)，[Zenodo 三机位视频包](https://zenodo.org/records/5833864) | 实验明渠，Vectrino 表面流速时间序列（m/s），另有超声水位。按文件起始时刻匹配。 |
| PyOpenRiverCam，Ngwerere 与 Geul | [PyORC 样例目录](https://github.com/localdevices/pyorc/tree/main/examples) · [官方文档](https://localdevices.github.io/pyorc/) | 岸边固定斜拍，配套 GCP、相机配置、断面，以及 Ngwerere 的 PyORC PIV 结果，可作跨方法比较。 |
| River Sheaf / Calder，Perks 等，2022 | [Zenodo](https://zenodo.org/records/6553739)，Sheaf 样例可选 `Sheaf_20190124.zip` | 岸基长时段、水深、断面流量估计和图像波谱。 |
| Synthetic river flow videos，Bodart 等，2022 | [Zenodo v1](https://zenodo.org/records/6257392)，`DATA_synthetic_river_flow_videos.zip` | 数值模拟视频与已知参考速度，可评估算法性能。 |
| FluViSat 水面航拍，Everard、Randall，2024 | [英国 EIDC](https://catalogue.ceh.ac.uk/documents/d62347ba-0173-4857-b3fc-b7238988f0d8) | 多地无人机视频，用于水面观测和图像算法扩展测试。 |
| Aalto 固定热红外 / RGB 河道数据，Heiskanen 等，2025 | [Zenodo v1](https://zenodo.org/records/15744754)，原站另提供后续版本 | 芬兰河道，配有 ADCP、摄影测量模型、表面速度结果及流量时间序列。 |
| Deep Optical Flow 样例，Khan、Young，2026 | [Zenodo](https://zenodo.org/records/21047541)，`Example_videos.zip` | 固定相机样例，支持图像测速与流量工作流比较。 |
| River Dart | [Newcastle 数据仓库的图像测速输入](https://doi.org/10.25405/data.ncl.19762027) · [历史测流记录](https://doi.org/10.25405/data.ncl.28741436) | 岸基图像测速输入及断面测流记录。 |
| RIVeR 与 OpyFlow | [RIVeR](https://github.com/oruscam/RIVeR) · [OpyFlow](https://github.com/groussea/opyflow) | 案例和软件来源，可对照标定、测区与光流流程。 |
| Floodwater | [数据集配套论文](https://doi.org/10.1109/JSTARS.2026.3729310) | 斜拍无人机洪水影像的掩膜，适合水域分割比较。 |
| USGS IVyTools STIV 对照结果 | [USGS ScienceBase 数据发布](https://doi.org/10.5066/P13RF37Q) | VGC2020 的 STIV 跨方法结果。 |
| 项目自采白马航电河工模型 | [2026-12-04 至 05 的现场与离线结果](field/README.md) | 现场操作和静水拒测、浅水、岸基补偿、短距离示踪参考。 |

## 文件核对

| 发布源原始文件 | MD5 |
| --- | --- |
| `VGC2020 (dataset).zip` | `e9bbf12edccc21925e2a4ac554540978` |
| `Data_repository.zip`（DTU） | `4ada7cf7fc933dac146cd88d9c5c4aac` |
| `Sheaf_20190124.zip` | `5598b87571b910c40983899107d490e0` |
| `DATA_synthetic_river_flow_videos.zip` | `e312c84cfe420d1bb1ba779a16ee4625` |
| `velocity.csv`（NTNU） | `a7e222c1548588b56ae5ab58b3c1d4ec` |
| `waterlevel.csv`（NTNU） | `657c5f1d70af695c80e5b4bf692551ed` |

DTU、NTNU 和 VGC2020 分目录列出精确署名及入库范围。合成回归帧由项目生成，保存在 [锁定的桌面 fixtures](../water_surface_prototype/desktop_eval/fixtures) 与 [Android 回放资源](../water_surface_prototype/android_app/app/src/main/assets/golden)，供测试从原路径加载。

## 许可与署名

VGC2020 参考文件和渲染中的片段按 [Etalab 2.0](https://spdx.org/licenses/etalab-2.0.html) 使用。DTU 和 NTNU 转载的原始文件按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 使用。通过外部链接取得的资料适用原发布页的条款。项目合成回放资料随软件采用 MIT。白马河工模型的现场结果为项目自采汇总。
