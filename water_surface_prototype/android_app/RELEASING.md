# Android 迭代与发布

## 获取评审版

[下载 FlowVis v0.9 APK](https://github.com/2291985/shoreflow/releases/download/v0.9-review/flowvis-v0.9-arm64-debug.apk) · [GitHub Releases](https://github.com/2291985/shoreflow/releases)

在 ARM64 手机（Android 8.0 或更新版本）上打开下载的 APK。按系统提示允许安装，并在 App 内授予相机权限。包名为 org.waterflow。下载文件的 SHA-256 为：

    0a1f3dc0b0882231ad6b723395f3dd4cbb7d8420ee3bdd9723ee6d2d0d40d3e7

Windows 可用 Get-FileHash <APK路径> -Algorithm SHA256 核对。

## 团队发版流程

1. 从 main 新建功能分支。Android 源码在本目录的 app/src/，Web 原始资源在 ../web/，JNI 调用 ../core_cpp/。Gradle 会同步 Web 资源。构建依赖见 [软件构建说明](../README.md#android)。
2. 运行 Gradle 的 :app:assembleDebug :app:testDebugUnitTest。改动共享引擎或 Web 后，复跑各自的回归测试。在真机上检查安装、相机启动、离线回放与结果导出。涉及外设的改动加测 USB 连接和纯视觉回退。
3. 合并后打开 [Actions → FlowVis Android APK](https://github.com/2291985/shoreflow/actions/workflows/build-android-apk.yml)，选择 Run workflow 和目标分支。完成后从该次运行的 Artifacts 下载 shoreflow-arm64-debug，解压即可取得 APK。Artifact 用于团队测试，面向下载用户的文件放在 Releases。
4. 公开新版本前，在 app/build.gradle.kts 递增 versionCode 并更新 versionName。需要让用户长期覆盖升级时，用 Android Studio 的 Generate Signed Bundle / APK 创建签名 APK。由团队保管签名密钥及备份，每次使用同一签名。密钥与密码保存在仓库外。Actions 生成的调试包用于测试，跨机器生成的调试包或首个正式签名版本可能需要卸载评审版。
5. 在 [GitHub Releases](https://github.com/2291985/shoreflow/releases) 为已验证的提交新建版本标签，上传 APK，写明变更、兼容要求、SHA-256 及升级说明。预览版本选择 pre-release。更新根 README 的直链后，用手机下载一次新资产并试装。

出现签名冲突时，请先用 App 导出已有记录。Android 卸载通常会清除 App 的本地存储。
