Film Foundry 0.5.0 · Windows x64 可选 CUDA 加速组件说明
项目仓库：https://github.com/soundsec/Film-Foundry

本组件为 Film Foundry 0.5.0 Windows x64 便携版提供可选的 NVIDIA GPU（CUDA）加速，桌面主程序（FilmFoundry.exe）与命令行（FilmFoundryCLI.exe）共用同一份组件。

系统要求：
- 已解压同版本的 Film Foundry 0.5.0 Windows x64 基础包
- NVIDIA 显卡及支持 CUDA 12 的显卡驱动

安装与启用步骤：
1. 若 Film Foundry 正在运行，请先完全关闭程序。
2. 将与本说明并排的 FilmFoundry-CUDA 整个文件夹复制到基础包根目录（即与 FilmFoundry.exe 同级的位置）。请保持文件夹名称为 FilmFoundry-CUDA，不要拆散内部文件，也不要放入 _internal 目录。
3. 启动 FilmFoundry.exe，打开「全局设置 → 计算」，将计算后端切换为 CUDA，保存并重启程序。
4. 如需停用或卸载，先关闭程序，再将整个 FilmFoundry-CUDA 文件夹移出即可（程序会自动回退至 CPU）。

正确的放置目录结构：
  FilmFoundry/
    FilmFoundry.exe
    FilmFoundryCLI.exe
    _internal/
    FilmFoundry-CUDA/
      component.json
      COPYING
      runtime/         （CuPy、CUDA Runtime、NVRTC 及 *.dist-info 原始许可）
      licenses/        （windows-native/ 原生库清单与通知）

----------------------------------------------------------------------------------------------------

Film Foundry 0.5.0 · Optional CUDA Acceleration Add-on (Windows x64)
Repository: https://github.com/soundsec/Film-Foundry

This optional add-on enables NVIDIA GPU (CUDA) acceleration for the Film Foundry 0.5.0 Windows x64 portable build, shared by both FilmFoundry.exe and FilmFoundryCLI.exe.

Requirements:
- Extracted Film Foundry 0.5.0 Windows x64 base portable folder
- NVIDIA GPU with a CUDA 12 compatible driver

Installation & Activation:
1. Close Film Foundry completely if it is running.
2. Copy the entire FilmFoundry-CUDA folder (located next to this README) into your base FilmFoundry folder—directly alongside FilmFoundry.exe. Keep the folder name FilmFoundry-CUDA intact; do not unpack its contents loose or place it inside _internal.
3. Launch FilmFoundry.exe, open Global settings → Compute, select CUDA, save, and restart the application.
4. To remove the add-on, close the application and move the FilmFoundry-CUDA folder out (the app will automatically fall back to CPU).

Expected folder layout after copying:
  FilmFoundry/
    FilmFoundry.exe
    FilmFoundryCLI.exe
    _internal/
    FilmFoundry-CUDA/
      component.json
      COPYING
      runtime/         (CuPy, CUDA Runtime, NVRTC, and *.dist-info wheel notices)
      licenses/        (windows-native/ binary inventory)
