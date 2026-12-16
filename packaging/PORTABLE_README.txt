Film Foundry 0.5.3 | Windows x64

中文
将基础包完整解压至新文件夹，运行 FilmFoundry.exe 打开图库。
初次使用可查阅 docs/Quickstart.zh.pdf（涵盖选图、选材与扫描流程）。程序中按 F1 可查看当前页面的操作说明。

本版更新
- 在片材制备中配置图案、预曝光与片边，支持分别设定两侧齿孔、边字与条码，并在当前工作中临时覆盖。
- 在药浴工作台拖动节点，点击连线放置探针并展开预览；原有顺序列表保留可用。
- 扫描前先选择透射或反射光路并设定照明，再调整扫描器增益；支持在斜射光下观察对应材料的乳剂浮雕。
- 设置页提供中文、英语及标为 AI 翻译的日语、法语、德语界面。

在「全局设置 → 个人资料与备份」中可分别指定设置与预设目录、缩略图缓存目录。默认资料位于 %LOCALAPPDATA%\FilmFoundry\user_presets。升级时可沿用原目录，或导出 .ffbackup 在其他设备恢复。原图、工作文件和 outputs/ 成片需另行备份。
移动程序时请一并保留 _internal/、languages/ 和 docs/。如需启用可选 GPU 加速，关闭程序后将整个 FilmFoundry-CUDA/ 文件夹置于 FilmFoundry.exe 同级，在「全局设置 → 计算」中选择 CUDA 并重启。

English
Extract the entire base ZIP into a new folder and open FilmFoundry.exe.
Open docs/Quickstart.en.pdf for a one-page guide to your first scan. Press F1 in the app for help with the current page.

What's new
- Set patterns, pre-exposure and film edges during preparation. Design perforations, labels and barcodes for each edge and override the preset in your current work.
- Arrange baths on the canvas. Click a connection to place a probe, then click its eye to preview that stage. The ordered list remains available.
- Choose transmission or reflection and set the light before adjusting scanner gain. On supported materials, angled light can reveal emulsion relief.
- Choose Chinese, English or one of the AI translations in Japanese, French and German.

In Global settings → Personal data & backup, choose separate folders for settings and presets, and for thumbnail caches. The default profile is %LOCALAPPDATA%\FilmFoundry\user_presets. Reuse an existing profile after an upgrade, or export an .ffbackup to restore on another computer. Keep original photos, saved work files and outputs/ separately.
Keep _internal/, languages/ and docs/ with the executables. To add GPU acceleration, close the app, place the whole FilmFoundry-CUDA/ folder beside FilmFoundry.exe, select CUDA in Settings → Compute and restart.

命令行 / CLI                  FilmFoundryCLI.exe --help
项目仓库 / Repository         https://github.com/soundsec/Film-Foundry
完整更新记录 / Release notes  https://github.com/soundsec/Film-Foundry/releases
许可 / License                GPL-3.0-or-later | LICENSE, COPYING, licenses/
