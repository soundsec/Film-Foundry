Film Foundry 0.5.1 | Windows x64

中文
把基础包完整解压到一个新文件夹，双击 FilmFoundry.exe 打开图库。
第一次使用请打开 docs/Quickstart.zh.pdf，一页走完选图、选材和扫描。程序中按 F1 可查看当前页面的操作说明。

本版更新
- 新增蓝凤凰 D55 彩负材料，可搭配标准彩负冲洗。
- 修正自排五浴成品的观察方向和旧成色黑白潜影的材料身份。

成片默认保存在 outputs/。升级或迁移前请备份 outputs/ 和 user_presets/，并保留原图和另存的工作文件。
移动程序时请一起复制 _internal/。使用可选加速时，关闭程序，把整个 FilmFoundry-CUDA/ 放在 FilmFoundry.exe 旁，在「全局设置 → 计算」选择 CUDA 后重启。

English
Extract the entire base ZIP into a new folder and open FilmFoundry.exe.
Open docs/Quickstart.en.pdf for a one-page guide to your first scan. Press F1 in the app for help with the current page.

What's new
- Select Blue Phoenix D55 for standard color negative processing.
- Restores viewing polarity for custom five-bath masters and material identity for older chromogenic monochrome latents.

Scans are saved under outputs/ by default. Before upgrading or moving, back up outputs/ and user_presets/ and keep your original photos and saved work files.
Keep _internal/ with the executables. To add GPU acceleration, close the app, place the whole FilmFoundry-CUDA/ folder beside FilmFoundry.exe, select CUDA in Settings → Compute and restart.

命令行 / CLI                  FilmFoundryCLI.exe --help
项目仓库 / Repository         https://github.com/soundsec/Film-Foundry
完整更新记录 / Release notes  https://github.com/soundsec/Film-Foundry/releases
许可 / License                GPL-3.0-or-later | LICENSE, COPYING, licenses/
