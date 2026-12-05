# 软件构建与回归

以下命令在 `water_surface_prototype/` 运行。请从 [项目首页](../README.md) 查看系统组成、数据与硬件。

## Web 和 Python

Python 3.10+ 可用标准库启动服务。安装 NumPy 和 `opencv-python` 后，Python 批处理可自动使用 OpenCV。启动后打开终端中的完整地址。`/lab` 含合成平移、弱纹理和相机移动三种演示。浏览器实时页面与运行方式见 [实时版说明](实时版使用说明.md)。

```bash
python server.py
python -m unittest discover -s tests -p "test_*.py" -v
node tests/live_smoke.cjs
```

端到端 HTTP 检查可从两个终端分别执行 `python server.py --token flow-research-local` 与 `python tests/http_smoke.py`。该命令使用本地测试口令。

## C++17 与桌面回放

需要 CMake 3.20+ 和 C++17 编译器。以下命令运行无 OpenCV 依赖的原生核。要启用 OpenCV 后端需要安装 OpenCV 5.1.0，并把 `FLOW_USE_OPENCV` 设为 `ON`。

```bash
cmake -S core_cpp -B ../build/core -DFLOW_USE_OPENCV=OFF
cmake --build ../build/core --config Release
ctest --test-dir ../build/core -C Release --output-on-failure
python desktop_eval/freeze_cases.py verify --backend python
```

桌面回放需要 `nlohmann/json.hpp` 和 Python 的 `numpy`、`jsonschema`。CMake 可用 `-DFLOW_JSON_INCLUDE_DIR=<include目录>` 指定头文件的父目录。以下路径示例用于生成器 Ninja 或 Unix Makefiles。Windows 的多配置生成器通常额外添加 `Release` 目录和 `.exe` 后缀。

```bash
python -m pip install numpy jsonschema
cmake -S core_cpp -B ../build/replay -DFLOW_USE_OPENCV=OFF -DFLOW_BUILD_REPLAY=ON
cmake --build ../build/replay --config Release
python desktop_eval/compare.py --exe ../build/replay/replay_cli/flow_replay
```

冻结回放样例见 [fixtures](desktop_eval/fixtures)。输出字段、失败原因和算法标识见 [JSON 契约](desktop_eval/contracts)。

## Android

[下载安装与团队发版说明](android_app/RELEASING.md)。

使用 JDK 17、Android SDK 34、Build Tools 34.0.0、NDK 26.3.11579264 和 CMake 3.22.1。设置 `ANDROID_HOME` 后，在 `android_app/` 执行下列命令。目标 ABI 为 arm64-v8a，最低 Android API 为 26。

```bash
./gradlew :app:assembleDebug :app:testDebugUnitTest
```

Windows 可执行 `gradlew.bat :app:assembleDebug :app:testDebugUnitTest`。如已安装 SDK 工具但 Google Maven 主站不可访问，可为 Gradle 加 `-PflowvisAlternateGoogleHost=true`。如果 NDK 或 SDK CMake 对非 ASCII 工作路径报错，请将项目置于纯英文路径或通过 Windows `subst` 访问。构建产物在 `app/build/outputs/apk/debug/app-debug.apk`。设备接入后可运行 `adb install -r app/build/outputs/apk/debug/app-debug.apk`，可用 `connectedDebugAndroidTest` 运行仪器测试。

## 测量记录

已有版本的检查见 [验证历史](VALIDATION.md)。公开数据、现场条件、参考量及可下载文件见 [数据索引](../data/README.md)。
