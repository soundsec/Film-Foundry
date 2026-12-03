# 第三方许可

项目自身代码使用 [GPL-3.0-or-later](../LICENSE)。分发依赖和外部算法时，保留各自的版权、许可和声明。

## 目录

- [算法来源与设计参考](../THIRD_PARTY_NOTICES.md)：区分直接采用的算法与研究参考，并说明防色带实现替换。
- [Android实际运行时清单](android/README.md)：51个解析组件、原始POM、AAR通知、CameraX原生库及libyuv许可；APK内也保留可阅读声明。
- [Tanner Helland BSD-2-Clause](TANNER_HELLAND_BSD_2_CLAUSE.txt)：色温近似算法的原始通知。
- [lowbias32 Unlicense](HASH_PROSPECTOR_UNLICENSE.txt)：整数混合算法的上游授权。
- [Python](runtime/LICENSE_PYTHON.txt)：便携版内置解释器许可。
- [PyInstaller](runtime/PYINSTALLER_COPYING.txt)：含 bootloader 例外；使用此打包工具本身不要求应用改用 GPL。
- [随包依赖记录](runtime/dependencies/)：从本次 Windows x64 便携包复制的原始 METADATA 和许可文件，版本以各目录为准。
- [Windows 基础包清单](windows-native/README.md)记录 156 个原生文件和 10 组 Conda 包的原始通知。[可选 CUDA 组件清单](windows-cuda-native/README.md)记录另行分发的 66 个原生文件，随组件的 `runtime/` 保留上游轮包的许可。

## 本次桌面基础包依赖（0.5.0）

| 组件 | 版本 | 主要授权 |
| --- | --- | --- |
| NumPy | 2.4.4 | BSD-3-Clause；原始文件另含 OpenBLAS 等捆绑组件条款 |
| opencv-python | 4.13.0.92 | Apache-2.0；另附第三方许可汇总 |
| Pillow | 12.2.0 | 原始 LICENSE 所载的 PIL／HPND 等条款 |
| tifffile | 2026.3.3 | BSD-3-Clause（DNG 容器校验与 16 位 TIFF 读写） |
| rawpy（含 LibRaw） | 0.28.0 | rawpy 为 MIT；LibRaw 提供 LGPL-2.1 或 CDDL-1.0（正文见 `input-codecs/`） |
| imagecodecs（含 libultrahdr） | 2026.3.6 | imagecodecs 为 BSD-3-Clause；libultrahdr 为 Apache-2.0／MIT（原始许可随包保留） |
| python-lcms2 | 0.1.1 | GPLv3；与底层 LittleCMS 的许可分别对待 |
| PySide6／Essentials／Shiboken6 | 6.11.1 | 提供 LGPL／GPL 等选择；本 GPL 发行采用 GPLv3 选项，正文见 [COPYING](../COPYING) |
| pyopencl／pytools | 2026.1.4／2026.1.1 | MIT（可选 OpenCL 计算支持，随基础包 `dependencies/` 保留原始通知） |

本次 Qt 分发采用 GPLv3。请保留包内 `_internal/*.dist-info` 所附的许可。

spektrafilm、Fotufilm 等设计参考见[致敬与借鉴说明](https://github.com/soundsec/Film-Foundry/blob/main/docs/REFERENCE.md#acknowledgements)，不会仅因参考设计而成为随包依赖。

更换依赖或重新打包时，请按实际捆绑的版本更新原始通知和原生文件清单。发布二进制时还需提供适用的对应源码材料。

## English

Film Foundry's own code is GPL-3.0-or-later. External algorithms and dependencies retain their respective licenses. Keep the accompanying copyright and license notices when redistributing.

`runtime/` records the notices and package metadata collected for this Windows desktop build. This build uses the GPLv3 option for Qt, PySide6, and Shiboken. Keep the notices shipped in `_internal/*.dist-info`. PyInstaller's bootloader exception does not impose its GPL on the application merely by packaging it.

Design references are distinguished from bundled code in `THIRD_PARTY_NOTICES.md`. Updating dependencies requires collecting the matching notices again; native-library inventory and applicable corresponding-source requirements are separate work.
