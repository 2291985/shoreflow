# 跨端回放契约 v1

会话 JSON 描述一个同时间域的完整片段。各帧以独立文件存储紧凑 Y8 字节，图像坐标原点为左上角像素中心，x 向右、y 向下。掩膜与分析帧同尺寸，每像素一个字节，值取 0 或 1。运行时 C++ 视图可带步长。归档时去掉填充，计算结果仍与同一个分析坐标系绑定。

标定使用四个有向控制点。origin、x、xy、y 对应世界矩形左下、右下、右上、左上；在原型历史数据中需将左上起始的角点逆序转换。相机镜头、裁剪、旋转、镜像或预处理改变时，新建标定版本。已知独立长度可放入 check_distances。标定缺失时 calibration 为 null，允许像素结果。

时间以整数纳秒存储。配对输出保留两个帧 ID 和原始有符号时间差。同时间值或回退属于测量层拒测，仍可归档进会话。JSON 数字在 Android 和 C++ 直接读为 64 位整数，JavaScript 回放器须使用支持大整数的解析方式。

结果以帧对为单位。候选格按行、列排序，速度为平面速度分量，单位 m/s。真零速度用 [0,0] 表示，方向为空。掩膜分别记录是否符合空间候选条件、是否得到图像位移、是否得到米制结果。汇总覆盖率使用 eligible_cells 作分母。逐格拒码、帧对拒码与汇总拒码分别保存。若同时有多个原因，将其他已知原因留在 flags。

文件摘要使用 SHA-256。摘要覆盖未压缩 Y8 原字节或完整外部文件。帧对 input_sha256 覆盖按配对顺序串接的两张紧凑分析灰度帧。算法配置摘要覆盖 algorithm 中除 config_sha256 以外的字段，按键名字典序用紧凑 UTF-8 JSON 序列化。调用方应在归档时写入配置，不依赖后端默认值。

运行 `python -B desktop_eval/check_contracts.py` 可检查模式、拒码和一次有数据文件的往返。该命令依赖 Python jsonschema。

### 固定机位实水候选的片段回放

在原型根目录运行以下桌面命令。输入为同一个标定和时钟域的 session-v1，以及采集控制点时、经过相同裁剪缩放的紧凑 Y8 参考图。命令先校验会话、掩膜和帧文件摘要，从原始 PTS 选择帧对，调用已有 C++ 回放程序。使用新的输出文件名。

```powershell
python -B desktop_eval/realwater.py session.json --exe <flow_replay.exe> --calibration-frame <标定参考帧.y8> --output clip.json
```

默认候选 `v1_realwater_candidate` 使用 24 像素窗、±16 像素全搜索和 NCC 0.65。独立消融可显式传入 `--profile v1_realwater_ablation_ncc055`。会话中的原配置保留供复算，当前片段使用的具体匹配参数、摘要和调度策略记录在结果中。适用范围是桌面离线验证。

每个结束帧至多贡献一次观测，优先取最近三个前帧中满足 18–300 ms 门槛的最短间隔。可用 `--preferred-lag 2` 或 `3` 检验较长间隔。长帧对通过机位门控后，若可放下当前窗口的格中至少一半因低相关或搜索触边失败，重算该结束帧的最短合法间隔，并在本片段余下部分优先短间隔。记录各次尝试，只有最后选中的帧对进入统计。采集时已经跳过的帧无法在回放中恢复。

片段首帧须通过标定参考姿态门控，失败时整段撤下米制输出。后续候选帧及其间隔内的输入帧也须通过。桌面 CLI 默认 `--pose bank_similarity_v1`，在干岸区域分格取角点，使用具有正反向检查的金字塔 LK 与 RANSAC 相似拟合。要求至少 8 个内点分布于至少 4 桶，内点比例 ≥65%、拟合 RMS ≤0.5 px，并检查内点横纵跨度。与锚帧相比，尺度变化超过 1% 或转角超过 0.5° 时拒测；水域包围盒与锚帧、配对两帧间的最大相对位移均须 ≤0.75 px。`--pose single_window_v1` 可复算原桌面模式，直接调用 `run_clip` 未给 `pose_id` 时也复用该模式。

`--pose bank_stabilized_v1` 是显式实验分支。通过尺度、角度与拟合门控，且图像角点最大偏移 ≤12 px 的图像会用相似变换逆采样至参考坐标。此假设适用于局部近刚性相机抖动，干岸内点残差只反映干岸拟合，水面仍可能有视差及插值误差。两种多点模式均输出逐帧 `pose_diagnostics`，包含特征、轨迹、内点数、内点比例、`rms_px`、`scale`、`angle_deg` 与拒因。

`--preprocess` 默认为 `raw_y8_v1`。两种可选预处理要求多点机位质控。对连续时间、姿态合格且至少 5 帧的子段，`temporal_median_v1` 从每帧减去同子段逐像素时间中位数，再乘 2、加 128 并截为 Y8。`temporal_median_dog_v1` 在增益和量化前多一步空间高通（相减的两个高斯尺度为 0.8 和 3.0 px）。使用完整子段，属于离线试验。视频姿态估计使用未滤波图。被消为低纹理的真静水会按 `LOW_TEXTURE` 拒测，对应位置没有米制零速；需要保留有纹理真零速的任务可使用默认原图。结果记录 `preprocess_id` 与包含配对、匹配、姿态和预处理设置的 `replay_settings_sha256`。

多点模式通过姿态检查之后，才调用桌面回放器的 `--pose-checked` 路径。该路径采用调用方的姿态判定，核心仍执行时间、空间候选、匹配、FB 和投影校验。

片段聚合结果采用独立 JSON 格式。空间分母为原 24 像素格距、边距 16 像素可容纳的格数，放不下大窗的格记入 `WINDOW_MARGIN`。有效格需在全部结束帧中获得至少一半支持（向上取整且至少两次），速度按两个分量分别取时间中位数。至少 4 格且覆盖率 ≥40% 时输出整体中位速度。至少 12 格且覆盖率在 [15%, 40%) 时，`coverage_grade=partial`、`summary_reason=400`，整体 `median_speed_m_s` 为空；局部统计在 `local_valid_median_m_s`，并附 `coverage_warning`。其余不足情况只保留已通过的格和拒因。逐帧记录的外层诊断字符串只用于该片段格式，数值 400 沿用 v1 汇总拒码。


### 正射系综回放

在会话的 `algorithm.version` 中显式设置 `ortho_ensemble_nmt_v1`，使用同一水面标定与锚帧水掩膜。帧可附带 `anchor_to_frame: [a,b,tx,ty]`，表示由标定锚帧到该帧的相似变换 `(a*x-b*y+tx, b*x+a*y+ty)`。在调用方已核验姿态并把帧配准到锚帧时，可用 `--pose-checked`。会话顶层的可选 `water_depth_m` 由调用方提供。

```powershell
flow_replay session.json --pose-checked --final-only --timing
```

默认每个结束帧输出一次。 `--final-only` 只输出末帧，适合衡量单批端点耗时。 `--timing` 为原有 profile 生成分析耗时 `processing_ms`，正射回放始终带该字段。正射结果保留最新两个帧 ID 的时间差 `frame_pair.dt_ns`，将系综基准间隔和候选对数写在 `ensemble_reference_dt_ns` 与 `ensemble_pair_count`。逐格采用的间隔与响应支持数分别见 `diagnostics.match_dt_ns` 和 `diagnostics.temporal_support`。 `position_px` 与 `displacement_px` 使用锚帧分析像素，正反残差 `diagnostics.fb_error_px` 使用正射栅格像素。 `position_m` 采用笛卡尔世界坐标。

`flow_regime` 是二维表面流态。涡量、散度单位为 s⁻¹，旋转判据单位为 s⁻²。缺任一正交方向邻格时，这三个局部量为空。缺有效深度或汇总速度被撤数时，`froude_number` 和 `hydraulic_regime` 均为空。 `--final-only` 单端点运行无历史流场，`turbulence_intensity` 可为空。NMT 拒因是 `309`（`NMT_OUTLIER`）。
