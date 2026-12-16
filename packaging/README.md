# 构建与打包 / Building Film Foundry

日常使用无需阅读本目录。此处集中保留从公开源码构建 **Windows x64 便携版 EXE**、**可选 CUDA 加速组件** 与 **Android APK** 所需的脚本、配置与随包说明模板，不含任何签名私钥、密码或开发机路径。

> 当前构建版本为 **Windows 0.5.3** 和 **Android 0.2.2**。桌面构建锁定 DNG、TIFF、Ultra HDR 与色彩管理运行库。

---

## 1. Windows x64 · 桌面便携版与可选 CUDA 组件

在 Windows PowerShell 中，从仓库根目录执行以下命令（需已安装 Conda；以下命令创建独立构建环境，不影响现有开发或运行环境）：

```powershell
# 1) 创建并激活独立构建环境
conda env create -f packaging/environment-build.yml
conda activate film-foundry-build
python -m pip install -r packaging/requirements-build.txt

# 2a) 仅构建默认 CPU 基础包
.\packaging\build_windows_exe.ps1 -Python (Get-Command python).Source

# 2b) 或：安装可选 CUDA 依赖后，同时构建基础包 + 独立 CUDA 加速组件
python -m pip install -e ".[cuda]"
.\packaging\build_windows_exe.ps1 -Python (Get-Command python).Source -WithCudaComponent
```

### 产物结构与分发方式

Windows 基础包和 CUDA 组件分别使用 ZIP 容器和 XZ 压缩。建议用 7-Zip 完整解压到新目录。

- **基础包（`portable_build/FilmFoundry/`）**：内含界面主程序 `FilmFoundry.exe`、终端与外部调用入口 `FilmFoundryCLI.exe`（参见 [JSON API 说明](../docs/DESKTOP_GUIDE.md#external-api)）、共用运行库 `_internal/`、中英文单页 PDF 快速指南 `docs/Quickstart.zh.pdf` 与 `docs/Quickstart.en.pdf`、语言包目录 `languages/` 与完整许可证 `licenses/`。分发时压缩 `FilmFoundry/` 内的全部内容，解压后可在根目录找到 `FilmFoundry.exe`。
- **可选 CUDA 组件（`portable_build/CUDA-Addon/`，启用 `-WithCudaComponent` 时生成）**：目录内并列包含安装说明 `README.txt` 与组件文件夹 `FilmFoundry-CUDA/`（含 CuPy、CUDA Runtime、NVRTC 及其许可清单）。打包分发时请**同时选中这两项放在压缩包顶层**，用户解压即可看到说明并将整个 `FilmFoundry-CUDA/` 复制到 `FilmFoundry.exe` 同级。
- **防覆盖保护**：若目标输出目录已有 `FilmFoundry/`，脚本会中止。使用 `-WithCudaComponent` 时也会检查 `CUDA-Addon/`；该目录已存在时同样中止。重新构建请通过 `-OutputRoot` 指定新目录：
  ```powershell
  .\packaging\build_windows_exe.ps1 -Python (Get-Command python).Source -OutputRoot .\portable_build\next-build
  ```
- **自动自检与许可收集**：构建脚本会自动限制 DLL 解析路径（仅限所选 Python 环境与 Windows 系统目录）、收集 Python 包与 Conda 原生库原始许可（请保留 Conda 包缓存中的 `info/licenses`），并依次执行 Qt 平台插件校验、`FilmFoundry.exe --self-check`、`FilmFoundryCLI.exe api info` 及 `api serve` 管道自检。排障时可临时加 `-SkipFrozenSelfCheck` 跳过可执行文件自检，但正式分发前必须完成正常桌面环境验证。

---

## 2. Android · APK 构建与签名

Android 构建使用仓库内置的 Gradle Wrapper，要求 **JDK 17**（请勿使用 Android Studio 自带的 JBR 25）与 **Android SDK 37**。

若修改过常规胶片预设，可在仓库根目录刷新手机内置胶卷目录：

```powershell
python android/tools/sync_phone_presets.py
```

### 调试包与分架构构建

```powershell
cd android
.\gradlew.bat :app:assembleDebug -PsplitApks=true
```

`-PsplitApks=true` 会同时产出 `arm64-v8a`、`armeabi-v7a`、`x86_64`、`x86` 四个独立单架构包及一个 `universal` 通用包。

### 正式签名 Release 包

正式构建强制校验四个 `FILM_RELEASE_*` 签名环境变量，并自动核对运行时依赖图与内置许可清单（详见 [Android 构建与签名说明](../android/README.md) 与 [Android 许可目录](../third_party_licenses/android/README.md)）：

```powershell
cd android
.\gradlew.bat --no-daemon --no-configuration-cache :app:assembleRelease -PsplitApks=true
```

---

## 3. 本目录文件说明

| 文件 | 用途 |
| --- | --- |
| `build_windows_exe.ps1` / `FilmFoundry.spec` | 构建 Windows 便携版双入口 EXE、收集资源与运行冻结自检 |
| `cuda_component.py` / `CUDA_README.txt` | 从构建分析中拆分独立 CUDA 组件并附双语安装说明 |
| `PORTABLE_README.txt` | 随 Windows 基础包根目录分发的双语快速上手说明（`README.txt`） |
| `build_quickstart.py` / `Quickstart.*.pdf` | 修改指南时安装 Pillow 和 ReportLab，运行 `python packaging/build_quickstart.py --cjk-font <静态中文TrueType字体路径>`。常规构建直接复制生成好的 PDF。 |
| `environment-build.yml` / `requirements-build.txt` | 固定 Windows x64 构建环境的 Conda 原生库与 Python 依赖版本 |
| `collect_windows_licenses.ps1` / `collect_native_notices.py` | 收集随包 Python 依赖与 Conda 原生 DLL 的原始许可证及来源表 |
| `prepare_source_release.py` | 按白名单导出公开源码、同步公开文档，或向便携包复制两份 PDF 与语言包 |

按白名单导出不含开发记录、签名目录与私人素材的公开源码目录（目标路径必须不存在）：

```powershell
python packaging/prepare_source_release.py portable_build/source-release --include-android
```

### 同步公开文档

从内容较新的仓库根目录运行 `python packaging/prepare_source_release.py <目标仓库根目录> --docs-only`。目标仓库已有 `docs/public` 时，正文写入该目录，否则写入 `docs/`。图片始终放在 `docs/images/`。脚本会按目标布局转换相对链接，并更新首页、已有模块说明和 `packaging/` 下的中英文离线指南。

**覆盖范围**　同步会覆盖对应文件，不删除旧文件。运行前请确认目标仓库没有需要合并的文档修改。运行时资源、签名文件和发行包保持原样。两端内置照片文件名不同且目标已有署名文件时，保留目标的署名文件。

构建脚本随项目按 [GPL-3.0-or-later](../LICENSE) 提供，上游依赖沿用各自原始许可。

---

## English Quick Reference

The current builds target Windows 0.5.3 and Android 0.2.2. Use XZ compression in separate ZIP archives for the Windows base package and CUDA add-on. Zip the contents of `FilmFoundry/` so that `FilmFoundry.exe` is at the archive root. Extract the full archive with 7-Zip.

- **Windows x64**: Create and activate the Conda environment (`packaging/environment-build.yml`), install `packaging/requirements-build.txt`, and run `packaging/build_windows_exe.ps1` from the repository root (`FilmFoundry.exe` and `FilmFoundryCLI.exe` share `_internal/`; pass `-OutputRoot` for a fresh destination). The base package includes one-page Chinese and English PDF guides. By default, the script verifies Qt plugins, collects licenses, and runs `FilmFoundry.exe --self-check`, `FilmFoundryCLI.exe api info`, and a piped `api serve` request ([JSON API guide](../docs/DESKTOP_GUIDE.en.md#external-api)).
- **Optional CUDA add-on**: Install `python -m pip install -e ".[cuda]"` in the build environment and pass `-WithCudaComponent`. Zip the two entries inside `CUDA-Addon/` (`README.txt` and `FilmFoundry-CUDA/`) together at the archive root; users copy `FilmFoundry-CUDA/` beside `FilmFoundry.exe`.
- **Android APK**: Requires **JDK 17** and **Android SDK 37**. Build with `.\gradlew.bat :app:assembleDebug -PsplitApks=true` or `:app:assembleRelease -PsplitApks=true` (release builds require the four `FILM_RELEASE_*` signing variables and verify bundled dependency notices; see [android/README.md](../android/README.md)).

### Synchronizing public documentation

From the source repository root, run `python packaging/prepare_source_release.py <destination-root> --docs-only`. The command uses the destination’s existing `docs/public` or `docs/` layout, adjusts relative links and copies the public guides, images, existing module documentation and offline PDFs.

**Scope.** Matching documents are overwritten. Review local changes first. The command does not delete files or replace runtime assets. If the bundled photo filenames differ, the destination keeps its existing credits.
