Film Foundry 0.5.0 · Windows x64 便携版使用说明
作者：soundsec
项目仓库：https://github.com/soundsec/Film-Foundry

快速上手：请先完整解压整个 FilmFoundry 文件夹，双击 FilmFoundry.exe 即可打开图库与暗房工作台（无需另装 Python）。

v0.5.0 主要更新：
- 模块化运行与加速：基础包默认使用 CPU 开箱即用；NVIDIA CUDA 加速拆分为独立可选组件，桌面界面与命令行共用。
- 材料库与三景审片：日常胶片扩充至 16 款（新增柔肩人像、纪实中调、正色与蓝敏银盐负片），七类非胶卷实验材料扩充至 32 款预设；选材窗内置 94 项出厂预览，支持固定 A/B 对比与人像、风光、建筑三场景联看。
- 乳剂分层与特种拍摄：可编辑各层乳剂的感色曲线与滤光夹层，支持反装胶片曝光（含 HARMAN RED 125 参考配方）、镜前可见光滤镜、18×24 mm 半格双拼、FFPL2 自由厂印排版，以及黑白撕拉片负片回收刷洗与印相预估。
- 暗房分析与崩溃保险：提供一维／二维试条、多孔径密度与曝光落点探针、实测灰阶特性曲线、100% 局部正式尺度预览，以及仅存参数与来源引用的自动保险恢复。
- 界面排版与外部调用：图库支持图墙、网格与列表视图；「全局设置 → 外观与布局」提供标准／大字号与社区语言包（languages/ 随包附日语、法语各 170 条试译，未译项回退英语）；FilmFoundryCLI.exe 新增 api run 单次调用与 api serve 常驻会话 JSON 接口。

完整更新记录见 docs/CHANGELOG.md，详细操作说明见 docs/DESKTOP_GUIDE.md。

目录与使用说明：
1. _internal/ 保存桌面和命令行共用的运行库，移动程序时请复制整个 FilmFoundry 文件夹。
2. 可选 NVIDIA CUDA 加速：关闭程序后，将另行下载的 FilmFoundry-CUDA 整个文件夹放到 FilmFoundry.exe 同级目录，打开「全局设置 → 计算」选择 CUDA 并重启程序。如需卸载加速组件，关闭程序后移走 FilmFoundry-CUDA 文件夹即可。
3. 基础包目录：
   - input_images/  默认输入图片目录
   - outputs/       默认成片与介质输出目录
   - user_presets/  个人预设、收藏与界面配置（升级或迁移前请备份此目录）
   - languages/     社区 JSON 语言包目录（详见 languages/README.md）
   - docs/          随包离线中英文文档
   - licenses/      本项目与随附依赖、原生运行库的许可证及第三方声明
4. 命令行与外部集成：在当前目录打开 PowerShell，运行 .\FilmFoundryCLI.exe --help 查看批处理命令，运行 .\FilmFoundryCLI.exe api info 查看 JSON API 能力。外部软件调用示例见 docs/DESKTOP_GUIDE.md「从其他软件调用桌面引擎」。

注意事项：
1. 高像素原图与高质量完整模型需要较多内存与计算时间；建议先在小尺寸预览下确定配方，再输出原尺寸成片。
2. 支持常见位图（JPEG / PNG / TIFF / BMP / WebP）、相机 DNG 以及手机 Ultra HDR 增益图 JPEG；其他厂商私有 RAW 请先用原厂软件导出为 16 位 TIFF 或转换 DNG。
3. 本包为未代码签名的 Windows x64 Alpha 测试版，首次启动若出现 Windows SmartScreen“未知发布者”提示，点击“更多信息 → 仍要运行”即可；源码运行步骤见仓库首页。

开源协议：GPL-3.0-or-later
你可以按照 GNU GPL 第 3 版或后续版本使用、研究、修改和分发本软件。二次分发时请遵守相应协议，保留项目源码获取方式及随附依赖的许可证与第三方声明（见 LICENSE、COPYING 与 licenses/ 目录）。

免责声明：Film Foundry 与任何胶片厂商、扫描仪厂商、相机厂商或商业胶片模拟软件均无从属、赞助、认证或官方授权关系。

----------------------------------------------------------------------------------------------------

Film Foundry 0.5.0 · Windows x64 Portable Guide
Author: soundsec
Repository: https://github.com/soundsec/Film-Foundry

Quick start: Extract the entire FilmFoundry folder and double-click FilmFoundry.exe to open the gallery and darkroom workbench (no separate Python installation required).

What's new in v0.5.0:
- Modular runtime & GPU add-on: The base package runs on CPU out of the box. NVIDIA CUDA acceleration is now an optional add-on folder shared by the desktop app and CLI.
- Expanded stock catalog & 3-scene comparison: Daily film stocks grow to 16 (adding Soft Shoulder Portrait, Documentary Midtone, Orthochromatic, and Blue-Sensitive negatives) alongside 32 presets across seven experimental material families, 94 built-in chooser previews, pinned A/B comparison, and three-scene views.
- Layered emulsions & specialty workflows: Edit per-layer spectral sensitivity and filter layers, expose through the film base (including a HARMAN RED 125 reference recipe) or lens filters, pair 18×24 mm half-frames, arrange FFPL2 factory edge plates, and brush-clean peel-apart silver negatives for contact printing.
- Darkroom metering & recovery: 1D/2D test strips, multi-aperture density and exposure probes, measured grayscale characteristic curves, 100% full-scale local grain preview, and lightweight automatic session recovery.
- UI scaling & external JSON API: Browse in wall, grid, or list gallery views; switch between Standard and Large UI text under Global settings → Appearance & Layout; try bundled 170-entry Japanese and French trial packs (with English fallback) in languages/; automate via FilmFoundryCLI.exe api run and persistent api serve JSONL sessions.

See docs/CHANGELOG.en.md for full release notes and docs/DESKTOP_GUIDE.en.md for the complete user guide.

Folders and Usage:
1. Both executables use the libraries in _internal/. To move the application, copy the whole FilmFoundry folder.
2. Optional NVIDIA CUDA add-on: Close Film Foundry, copy the entire FilmFoundry-CUDA folder beside FilmFoundry.exe, select CUDA under Global settings → Compute, and restart. To remove it, close the app and move FilmFoundry-CUDA out.
3. Folders in the base package:
   - input_images/  Default input folder
   - outputs/       Default output folder for scans and media
   - user_presets/  Custom presets, favorites, and UI preferences (back up before upgrading)
   - languages/     Community JSON language packs (see languages/README.md)
   - docs/          Offline bilingual user guides and technical reference
   - licenses/      GPL texts, bundled package metadata, and native library notices
4. Command line & external integration: In PowerShell, run .\FilmFoundryCLI.exe --help for CLI commands or .\FilmFoundryCLI.exe api info for JSON API capabilities. See “Call the desktop engine from another application” in docs/DESKTOP_GUIDE.en.md for examples.

Important Notes:
1. High-resolution photos and full-quality processing require substantial memory and time. Tune recipes in preview first, then render at native resolution.
2. Supports JPEG, PNG, TIFF, BMP, WebP, camera DNG, and Ultra HDR gain-map JPEG. Convert proprietary vendor RAW files to 16-bit sRGB TIFF or DNG first.
3. This is an unsigned Windows x64 Alpha build and may trigger a Windows SmartScreen “Unknown publisher” prompt on first launch. The repository homepage covers running from source.

License: GPL-3.0-or-later
You may use, study, modify, and distribute this software under the GNU GPL version 3 or any later version. Retain all project and third-party license notices (see LICENSE, COPYING, and licenses/) when redistributing.

Disclaimer: Film Foundry is not affiliated with, sponsored by, certified by, or officially authorized by any film, scanner, camera, or commercial film-simulation vendor.
