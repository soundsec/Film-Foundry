Film Foundry 0.5.0 | Windows x64

中文
把基础包完整解压到一个新文件夹，双击 FilmFoundry.exe 打开图库。
第一次使用请打开 docs/Quickstart.zh.pdf，一页走完选图、选材和扫描。程序中按 F1 可查看当前页面的操作说明。

本版更新
- 选材时可固定两款材料，对比它们在人像、风光和建筑中的表现。
- 支持半格双拼、反装曝光，以及黑白撕拉片的负片回收与刷洗。
- 命令行支持 JSON API；NVIDIA CUDA 加速作为单独组件提供。

成片默认保存在 outputs/。升级或迁移前请备份 outputs/ 和 user_presets/，并保留原图和另存的工作文件。
移动程序时请一起复制 _internal/。使用可选加速时，关闭程序，把整个 FilmFoundry-CUDA/ 放在 FilmFoundry.exe 旁，在「全局设置 → 计算」选择 CUDA 后重启。

English
Extract the entire base ZIP into a new folder and open FilmFoundry.exe.
Open docs/Quickstart.en.pdf for a one-page guide to your first scan. Press F1 in the app for help with the current page.

What's new
- Pin two materials and compare their results on portraits, landscapes and architecture.
- Pair half frames, expose film through the base, or recover and brush-clean a black-and-white peel-apart negative.
- The CLI supports a JSON API. NVIDIA CUDA acceleration is available as a separate download.

Scans are saved under outputs/ by default. Before upgrading or moving, back up outputs/ and user_presets/ and keep your original photos and saved work files.
Keep _internal/ with the executables. To add GPU acceleration, close the app, place the whole FilmFoundry-CUDA/ folder beside FilmFoundry.exe, select CUDA in Settings → Compute and restart.

命令行 / CLI                  FilmFoundryCLI.exe --help
项目仓库 / Repository         https://github.com/soundsec/Film-Foundry
完整更新记录 / Release notes  https://github.com/soundsec/Film-Foundry/releases
许可 / License                GPL-3.0-or-later | LICENSE, COPYING, licenses/
