# v0.2.0 回放基线

从工程根运行 `python -B desktop_eval/freeze_cases.py verify`。可加 `--backend python` 离线验证标准库后端。双后端验证使用本机冻结环境 Python 3.14.5、OpenCV 5.1.0、NumPy 2.4.6。

`legacy_v0_2_0/manifest.json` 列出每个用例和 SHA-256。每个用例包含来源、时间、标定、逐帧哈希、两套后端的完整稳定输出，以及已知缺陷的修正预期。帧文件解压后是按帧顺序连接的紧凑 Y8 原字节。使用同一组灰度帧的不同时间和标定用例共享帧文件。验证工具只读取已冻结字节，根据指定后端重跑，逐字段比较；计算耗时与服务会话 ID 属于运行元数据。

正常、零速和各拒因的往返复放与故障输入分开标注。周期纹理为局部窗口诊断，图像整段的观测列在其他用例。持久化合成会话同时保存历史原件的文件摘要和实际后端。

新做一次冻结请指定空的新路径，例如 `python -B desktop_eval/freeze_cases.py freeze --dir desktop_eval/fixtures/legacy_candidate`。冻结过程校验历史会话，写入后整体提交目录。现有冻结包视为只读。
