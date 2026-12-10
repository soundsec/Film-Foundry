Film Foundry 0.5.2 | Windows x64

中文
把基础包完整解压到一个新文件夹，双击 FilmFoundry.exe 打开图库。
第一次使用请打开 docs/Quickstart.zh.pdf，一页走完选图、选材和扫描。程序中按 F1 可查看当前页面的操作说明。

本版更新
- 选材页新增 Kodachrome-like 族的 11 款材料。可按推荐 EI 曝光，选择推荐工艺，或换用 K-11、K-12、K-14、K-14M 等共七套风味工艺比较结果。
- 可记录胶卷和药液的保存时段与条件，给分装瓶单独续记。重新打开工作时会恢复批次记录；硬膜剂和主剂分别计算剩余活性。
- 沉银事故配方现在记录供液的银浓度和还原当量。旧文件保留沉银强度，供银浓度或还原当量为零时，片面不会形成新的沉银。

全局设置 → 个人资料与备份可分别选择设置与预设目录、缩略图缓存目录。默认资料位于 %LOCALAPPDATA%\FilmFoundry\user_presets。换版时可继续使用原目录，也可导出 .ffbackup，在另一台电脑恢复。 原图、工作文件和 outputs/ 成片请另行保留。
移动程序时请一起复制 _internal/。使用可选加速时，关闭程序，把整个 FilmFoundry-CUDA/ 放在 FilmFoundry.exe 旁，在「全局设置 → 计算」选择 CUDA 后重启。

English
Extract the entire base ZIP into a new folder and open FilmFoundry.exe.
Open docs/Quickstart.en.pdf for a one-page guide to your first scan. Press F1 in the app for help with the current page.

What's new
- Choose from 11 stocks in the Kodachrome-like family. Expose at the recommended EI and compare seven process recipes, including K-11, K-12, K-14 and K-14M.
- Record storage intervals and conditions for film and solutions, then track each split bottle separately. Saved work restores its lot history. Hardener and developing-agent activity are tracked separately.
- Silver-deposition recipes now specify silver concentration and reducing equivalents. Older files retain their deposition setting. Zero silver concentration or zero reducing equivalents yields no new surface silver.

In Global settings → Personal data & backup, choose separate folders for settings and presets, and for thumbnail caches. The default profile is %LOCALAPPDATA%\FilmFoundry\user_presets. Reuse an existing profile after an upgrade, or export an .ffbackup to restore on another computer. Keep original photos, saved work files and outputs/ separately.
Keep _internal/ with the executables. To add GPU acceleration, close the app, place the whole FilmFoundry-CUDA/ folder beside FilmFoundry.exe, select CUDA in Settings → Compute and restart.

命令行 / CLI                  FilmFoundryCLI.exe --help
项目仓库 / Repository         https://github.com/soundsec/Film-Foundry
完整更新记录 / Release notes  https://github.com/soundsec/Film-Foundry/releases
许可 / License                GPL-3.0-or-later | LICENSE, COPYING, licenses/
