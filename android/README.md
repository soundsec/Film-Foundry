# Film Foundry Android

[中文使用指南](../docs/MOBILE_GUIDE.md) · [English guide](../docs/MOBILE_GUIDE.en.md) · [翻译与移植指南](TRANSLATING.md)

Film Foundry Android **0.2.2** 适用于 **Android 8.0+**。手机通过独立的降阶内核处理影像，与桌面端共享潜影和光学介质 NPZ 格式，支持 `FFC2:` 完整配方码和 `FFS2:` 离线短码，可读取旧 `FFS1:`。应用分为拍摄、胶卷库、图库和设置四页。[下载 Android 0.2.2](https://github.com/soundsec/Film-Foundry/releases/tag/PC-V0.5.3%26Android-V0.2.2)

---

## 编译与打包

构建环境要求：**JDK 17**（请勿使用 Android Studio 内置的 JBR 25）与 **Android SDK 37**。将 `JAVA_HOME` 指向 JDK 17，通过 `ANDROID_HOME` 或本机 `android/local.properties`（不提交源码）配置 SDK 路径。

请保留完整仓库的目录结构。Android 构建会读取同级的 `film_foundry/assets/`、`docs/images/fruit-and-leaves.jpg` 和 `third_party_licenses/`，用于短码还原、片边字形、感光数据、选材预览与许可声明。缺少文件时，按构建提示从同一版本的源码补齐。

### 构建调试 APK

在 `android/` 目录下执行：

```powershell
# Windows
.\gradlew.bat :app:assembleDebug
```

macOS / Linux 可直接用 JDK 17 调用仓库内置的 Gradle Wrapper，无需另装 Gradle：

```bash
java -classpath gradle/wrapper/gradle-wrapper.jar org.gradle.wrapper.GradleWrapperMain :app:assembleDebug
```

> 首次构建需联网拉取 Gradle 与依赖；后续使用设备检查脚本的 `--build` 离线模式前，请先完成一次上述常规构建。当前 Wrapper 使用国内镜像加速，若不可达可将本机 `distributionUrl` 换为官方同版本 `https://services.gradle.org/distributions/gradle-9.6.0-bin.zip`。

### 按架构拆分 APK

```powershell
.\gradlew.bat :app:assembleDebug -PsplitApks=true
```

产物位于 `app/build/outputs/apk/debug/`，每个包均可独立安装（并非需要组合安装的 App Bundle 分片）：

| 文件后缀 | 适用架构 |
| --- | --- |
| `arm64-v8a` | 64 位 ARM Android 设备（当前实机验证范围） |
| `armeabi-v7a` | 32 位 ARM Android 设备 |
| `x86_64` | 64 位 x86 模拟器或设备 |
| `x86` | 32 位 x86 模拟器或设备 |
| `universal` | 包含全部四种 ABI（不确定架构时选用） |

---

## 正式签名与依赖许可

Release 签名从当前进程环境变量读取以下四项（源码与仓库不保存私钥或密码，缺任一项将明确构建失败，不会回退调试签名）：

| 环境变量 | 说明 |
| --- | --- |
| `FILM_RELEASE_STORE_FILE` | 本地 JKS 或 PKCS12 密钥库路径 |
| `FILM_RELEASE_STORE_PASSWORD` | 密钥库密码 |
| `FILM_RELEASE_KEY_ALIAS` | 密钥别名 |
| `FILM_RELEASE_KEY_PASSWORD` | 密钥密码 |

配置完成后在 `android/` 目录运行：

```powershell
.\gradlew.bat --no-daemon --no-configuration-cache :app:assembleRelease -PsplitApks=true
```

### 同签名升级到 Android 0.2.2

应用包名为 `com.filmfoundry.mobile`。升级时选用与已安装版本相同的签名渠道。

- **同签名覆盖升级**：从 0.2.1 正式版升级时，选用同签名的 0.2.2 APK。主流 64 位 ARM 手机选 `arm64-v8a`，不确定架构选 `universal`。开发机同渠道升级可使用 `adb -s DEVICE install -r APK`（[Android 应用签名](https://developer.android.com/studio/publish/app-signing#considerations) · [ADB 安装选项](https://developer.android.com/tools/adb#pm)）。
- **跨签名渠道切换**：若手机此前安装的是调试签名包而准备改用正式签名包（反之亦然），Android 系统不允许直接覆盖。由于应用私有胶卷与底片不参与系统自动备份，卸载重装前请务必先手动导出重要的原片、潜影、光学底片与成片（参见[手机资源导出](../docs/MOBILE_GUIDE.md)）。

**第三方依赖与许可核对**：运行时依赖清单与原始许可正文见[Android 许可目录](../third_party_licenses/android/README.md)，并内置于 APK 的「设置 → 关于软件 → 开源许可与第三方声明」中。变更依赖后请依次执行：

```powershell
.\gradlew.bat :app:exportReleaseDependencyInventory
python tools/collect_runtime_notices.py
```

---

## 隔离设备检查

在仓库根目录配置 `JAVA_HOME`（JDK 17）与 `ANDROID_HOME`，将 `DEVICE` 替换成专用测试设备的 ADB 序列号。脚本会安装调试版和测试包，检查使用合成数据，结果保存在 `.test_artifacts/`。请先完成正在运行的冲洗任务。

**安装范围**：调试版与发行版包名相同，签名不同。请选用空白模拟器或安装了同签名调试版的测试设备，保留已有发行版及数据。

```powershell
# 扫描手势、精调刻度、抽屉布局、多指取消与对照图回收检查
python android/tools/run_device_tests.py --serial DEVICE --build --scan-ui

# 取景与拍摄界面合成检查
python android/tools/run_device_tests.py --serial DEVICE --build --capture-ui

# 合成 YUV 画面与倾斜姿态，检查实景浮雕、银版和观片界面，无需相机或运动传感器
python android/tools/run_device_tests.py --serial DEVICE --build --viewer-ui
```

---

## 跨端材料字段与采集原片

- **共享状态词表**：维护桌面与手机共有的材料状态字段时，请先更新 [material_state_fields.json](../film_foundry/contracts/material_state_fields.json)。其中 `terms` 登记各字段物理含义，胶片潜影分必需/可选数组与标量，七类单张材料按当前可交换版本登记（`scalar` 为 H×W，`rgb` 为 H×W×3，`layers` 为 H×W×层数）。桌面 pytest 与 Android `PhoneExperimentalMaterialsTest` 共同校验此词表。
- **DNG 原片采集**：入卷的 DNG 原片与拍摄回执共同保存，形成潜影时按窗口解码并记录模型与位深。支持未压缩无符号 8 / 16 位 Bayer DNG（按有效区起点确定相位解马赛克）与三通道交错 LinearRaw DNG（逐平面定标并按标定组 1 转入线性工作 RGB）；不支持压缩 DNG 或非常规校正时会明确报错。旧版 `stored_sensor_dng_v1` 回执重冲时保持原算法。

---

## Android 0.2.2 能力概览

胶卷取景默认使用简易模式，支持点按对焦测光、EV 与白平衡；打开[专业控制](../docs/MOBILE_GUIDE.md#默认拍摄模式)可使用 Auto、S、M 档与竖向手动对焦环。

七类单张材料在拍摄首页各有独立页面，支持分盒计数、后台排队与材料堆叠。新增专用材料与配套工艺选择、实景浮雕、静态反射扫描、片边排版和独立字号。配方短码超过 400 个字符时，可将全部所选内容保存为一个 `.ffc2` 文件。[Android 0.2.2 更新记录](../docs/CHANGELOG.md#android-022)

- **预设与跨端同步**：手机装卷页提供 17 款日常胶卷和 5 款扩展变体。更新常规胶片预设后，可在仓库根目录运行以下命令，再构建 APK：
  ```powershell
  python android/tools/sync_phone_presets.py
  ```
- **胶片形成与版本冻结**　Android 0.2.2 新装卷默认使用轻量模型 `phone_formation_fast_v7`，详细档使用 `phone_formation_detailed_v4`。两档的曝光光学模型均为 `phone_exposure_optics_v2`。旧卷、已有潜影和已保存任务按各自记录的版本回放，包括 `phone_formation_fast_v6` 和 `phone_formation_detailed_v3`。
- **材料与曝光**　轻量档共用一组颗粒样本，各感光层独立响应。按材料 H-D 曲线、乳剂最低密度与密度跨度形成潜影与底片，支持显式时间响应（储存失速/生雾、单次快门互易律、潜影等待、残盐受光）以及配方声明的邻接效应与 DIR 层间抑制。支持编辑与交换胶片层表、`FFPL2:` 自由厂印排版、整卷反装、半格双拼及固定片门日期打印。
- **GLES 3.1 连续药浴加速**：轻量胶片顺序药浴已接入可选 OpenGL ES 3.1 计算路径，经边界样本精度核对且计入传输仍快于 CPU 时启用，失败自动回退 CPU（硬件自测已包含连续药浴项）。颗粒、空间场、预览与单张材料形成仍由 CPU 执行。
- **分级存储精度**：胶片潜影、化学库存与权威光学母版保持 FP32；单张材料的部分独立外观字段默认采用标准 IEEE binary16 存储（`MaterialStoragePrecision.Policy.FULL` 可选全 FP32 保留），守恒化学池保持 FP32，不启用 FP8。
- **相机音效与退卷动画**：内置快门、反光板、过片上弦、卷片马达、倒片马达五条合成提示音，设置页支持试听、逐条替换为自定义音频或恢复内置（自动过片播马达、手动过片播上弦声，慢门按实际快门速度分离前后帘）；封卷提供可跳过的退卷退出动画。

## English summary

Build with **JDK 17** and **Android SDK 37** using `.\gradlew.bat :app:assembleDebug`. Add `-PsplitApks=true` for per-ABI and universal APKs. Release builds read signing credentials from the four `FILM_RELEASE_*` environment variables.

[Android 0.2.2](../docs/CHANGELOG.en.md#android-022) adds dedicated camera pages for seven material families, independent pack counters, background processing, print stacks, paired stock and process selection, live relief and reflective scans, independent text scaling and ASCII `FFS2:` codes. If the short code exceeds 400 characters, the full selection can be saved in one `.ffc2` file. The roll camera defaults to Simple. [Pro controls](../docs/MOBILE_GUIDE.en.md#default-shooting-mode) add Auto, S, M, and a vertical focus ring.

New rolls in Android 0.2.2 use `phone_formation_fast_v7` by default or `phone_formation_detailed_v4` in detailed mode. Both use `phone_exposure_optics_v2`. Existing rolls, latent images and saved jobs retain the recorded models, including `phone_formation_fast_v6` and `phone_formation_detailed_v3`.

The app supports optional GLES 3.1 acceleration with CPU fallback and uncompressed Bayer and three-channel LinearRaw DNG decoding. Shared fields are defined in `film_foundry/contracts/material_state_fields.json`.
