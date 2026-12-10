# Film Foundry

![原图、常规彩负、反转片、负片逆冲与冲洗事故](docs/images/showcase.jpg)

## 项目说明

Film Foundry 是一款围绕**成像材料与工艺过程**组织的影像创作工具。曝光留下潜影，材料与药浴共同形成介质，灯台与扫描只读呈现最终成片。同一份材料可以尝试不同工艺，自由组合交叉冲洗、留银与冲洗事故。

**当前公开下载 · Windows 0.5.2 · Android 0.2.1** · [English](README.en.md) · [命令行与批处理](docs/DESKTOP_GUIDE.md#cli) · [参数脚本](docs/DESKTOP_GUIDE.md#scripts) · [更新记录](docs/CHANGELOG.md#windows-052)

[Windows 0.5.2](https://github.com/soundsec/Film-Foundry/releases/tag/PC-V0.5.2) · [Android 0.2.1](https://github.com/soundsec/Film-Foundry/releases/tag/Android-V0.2.1)

**历史发行与镜像**　[GitHub Releases](https://github.com/soundsec/Film-Foundry/releases) · [百度网盘镜像](https://pan.baidu.com/s/1twJiU7B5h_2-19-T_KrehA?pwd=u6fh)（提取码 `u6fh`） · [Google Drive 镜像](https://drive.google.com/drive/folders/1aMLlaL3N_q7zjFuBW73jR7osw5X__h5Y?usp=drive_link)

- **Windows x64 便携版（Alpha，未签名）**：完整解压基础包后双击 `FilmFoundry.exe` 即可使用（默认 CPU）；如需 NVIDIA GPU 加速，将可选组件 `FilmFoundry-CUDA` 文件夹放到 EXE 同级目录并在计算设置中开启。
- **Android 手机版（0.2.1）**：支持 Android 8.0 及以上系统，主流 64 位 ARM 手机安装 `arm64-v8a`，不确定架构时选 `universal`。

本版还支持记录胶卷和药液的保存史、整包备份设置与预设，并按药浴实际供银量计算事故沉银。[Windows 0.5.2 更新记录](docs/CHANGELOG.md#windows-052)

## 柯达克罗姆 · Kodachrome-like 反转片

Windows 0.5.2 收录了 11 款 Kodachrome-like 反转片和七套冲洗工艺。三张样片取自同一张自摄田间照片，分别按推荐 EI 曝光并以中性正片扫描。可以对照白衬衫的亮部、草帽下的阴影和菜叶的绿色。

| Kodachrome 64 · EI 64 | Kodachrome Type F · EI 12 | Kodachrome 64 碳背试片 · EI 64 |
| --- | --- | --- |
| ![Kodachrome 64 扫描的田间人像](docs/images/desktop-0.5.2/64.jpg) | ![Type F 扫描的同一场景](docs/images/desktop-0.5.2/type_f.jpg) | ![64 碳背试片扫描的同一场景](docs/images/desktop-0.5.2/64_remjet.jpg) |
| K-14-like | K-11-like | K-14M-like |

## 蓝凤凰 · HARMAN Phoenix II D55

这张自摄照片里，警示牌的红字和黄框与远处的灰蓝天空形成对照。样片由 Windows 0.5.2 使用蓝凤凰、标准彩负冲洗和中性负片扫描生成。Android 版也可选用这款材料。

<img src="docs/images/desktop-0.5.2/blue-phoenix.jpg" alt="蓝凤凰扫描的电塔与黄框红字警示牌" width="380">

## 手机版

Android 有自己的发布节奏。我们先在桌面端把材料与工艺架构稳定下来，再按手机的算力和内存单独设计降阶模型，并在拍摄、预览和整卷冲洗中验证使用体验。因此，桌面新增的材料和工艺会分批适配到手机，两端的版本号各自推进。

[手机图文介绍](docs/MOBILE_SHOWCASE.md) · [手机操作指南](docs/MOBILE_GUIDE.md) · [Android 源码与编译](android/README.md)

![手机版：从装卷、拍摄到冲洗、扫描与整理的流程示意](docs/images/mobile-0.2.0/workflow.zh.svg)

装卷后可以手动或自动过片，也可以多重曝光、反装胶片或拍半格双拼。封卷冲洗后，用扫描光源和曲线调整成片。下面的样张对比了同一幅红果照片在三种材料上的颜色与层次。

| 暖日彩色撕拉片 | 浓彩拍立得 | 蓝晒 |
| --- | --- | --- |
| ![暖日彩色撕拉片](docs/images/mobile-0.2.0/peel-warm_daylight.png) | ![浓彩拍立得](docs/images/mobile-0.2.0/integral-rich_colour.png) | ![蓝晒](docs/images/mobile-0.2.0/cyanotype.png) |

## 桌面版

从图库选一张照片进入工作台，可以在人像、风光和建筑三种场景中比较材料。用试条和密度探针确定曝光，或打开涂层编辑器调整乳剂感色。

![桌面工作台](docs/images/desktop-0.5.1/workbench.zh.png)

[桌面使用指南](docs/DESKTOP_GUIDE.md) · [升级与备份个人资料](docs/DESKTOP_GUIDE.md#profile-backup) · [乳剂分层样张](docs/SHOWCASE.md#coatings)

## 主要功能

- 彩色/黑白负片与反转片共享材料与冲洗架构，支持交叉冲洗、迫冲/减冲、留银与逐层乳剂响应。
- 颗粒、乳剂 MTF、光晕、反装曝光、镜前滤镜、漏光、片门脏物、自由厂印排版、材料退化与冲洗事故。
- 潜影、已冲洗介质与扫描成片分别保存；同一介质可反复扫描、调色而不改写冲洗结果。
- 七类实验材料（撕拉片、一体式拍立得、银版、相纸、湿版、蓝晒、铂钯）、光谱曝光与观察、16-bit TIFF、制版层导出及 CLI JSON 接口。

## 同一材料，不同冲洗

同一份潜影分别经过常规彩负冲洗、彩负逆冲＋去色罩与跳过银漂白（留银）。上排为形成介质的透射外观，下排为扫描成片。

![同一潜影的三种冲洗](docs/images/shared-process.jpg)

## 同一枝红果在不同胶片上是什么样？

使用项目自摄的红果绿叶对照选材：上排为原图、彩色负片与彩色反转片；下排三种黑白银盐负片共用同一曝光、药浴与扫描，红果与叶片的明暗反差完全源于全色、正色与蓝敏乳剂对色彩的不同响应。

![同一枝红果在彩负、彩色反转、全色、正色和蓝敏胶片上的扫描](docs/images/film-stocks.jpg)

[彩卷与镜前滤镜](docs/SHOWCASE.md#lens-filters) · [黑白胶片与色镜](docs/SHOWCASE.md#silver-filters) · [即时片、版材与印相](docs/SHOWCASE.md#materials) · [颗粒、MTF 与光晕局部](docs/SHOWCASE.md#details)

## 快速开始

从源码运行建议使用 **Python 3.11 或更新版本**：

```bash
pip install -r requirements.txt
python run_film_foundry_launcher.py
```

桌面版支持 JPEG、PNG、TIFF、BMP、WebP、手机 Ultra HDR JPEG 与相机 DNG（DNG 容器由 `tifffile` 校验，经 `rawpy` / LibRaw 解码为 16 位线性数据后进入材料曝光；见[解码依赖与许可](THIRD_PARTY_NOTICES.md#desktop-050-input-codecs)）。

> **保留相机原厂显色**：如需沿用相机内置 RAW 滤镜、胶片模拟或原厂软件解码风格，请先在原厂软件中应用风格并导出带 sRGB 配置的 16 位 TIFF，再导入工作台。

### 已有配方，直接用命令行或脚本

日常选材与调参推荐使用桌面工作台；若已有现成配方，可通过 CLI（便携包内为 `FilmFoundryCLI.exe`）处理单张或整批照片。以下命令使用随附样图生成第一张扫描成片：

```bash
python -m film_foundry.app.cli full docs/images/fruit-and-leaves.jpg outputs/example.png --preset film_foundry/presets/generic_color_negative.json --format png --progress
```

批处理时将输入改为照片目录、输出改为独立结果目录。如需在 Python 或 IDE 中固定参数运行，可直接编辑 `film_foundry/tools/run_darkroom.py` 顶部的路径与预设后执行 `python -m film_foundry.tools.run_darkroom`。[命令行与 JSON API](docs/DESKTOP_GUIDE.md#cli) · [Python 与 IDE 脚本](docs/DESKTOP_GUIDE.md#scripts)

## 使用与技术文档

| 文档 | 内容 |
| --- | --- |
| [文档总索引](docs/README.md) | 全部中英文用户指南、翻译说明与技术参考入口 |
| [更新记录](docs/CHANGELOG.md) | Windows 与 Android 更新记录及历史版本变更 |
| [桌面使用指南](docs/DESKTOP_GUIDE.md) | 图库、工作台、选材对比、分层与滤镜、试条、导出、CLI 与材料母带 |
| [命令行与 JSON API](docs/DESKTOP_GUIDE.md#cli) / [脚本](docs/DESKTOP_GUIDE.md#scripts) | 外部软件 JSON 调用、目录批处理、分阶段重扫与中断续跑 |
| [手机图文介绍](docs/MOBILE_SHOWCASE.md) / [手机指南](docs/MOBILE_GUIDE.md) | 手机工作流、界面展示、安装架构、拍摄冲扫与资源管理 |
| [效果展示与配方](docs/SHOWCASE.md) | 胶片感色、乳剂分层、镜前滤镜、即时片与印相及局部细节 |
| [技术参考](docs/REFERENCE.md) | 统一材料与工艺模型、片边形成、参数字典、光谱与性能策略 |
| [开发中源码快照](docs/DEVELOPMENT_SNAPSHOT.md) | 开发期阶段记录、兼容范围与实验边界 |
| [构建与打包](packaging/README.md) | 从公开源码构建 Windows EXE、CUDA 组件与 Android APK |

## 致敬与许可

感谢 spektrafilm、Fotufilm、Smits 光谱研究及各开源依赖的作者。[致敬与借鉴说明](docs/REFERENCE.md#acknowledgements)明确区分了设计参考与实际采用的算法；项目开发过程使用 AI 工具辅助。

[GPL-3.0-or-later](LICENSE) · [第三方署名与许可](THIRD_PARTY_NOTICES.md) · [源码状态](docs/REFERENCE.md#source)。其他授权事宜请联系作者。

作者：**soundsec** · [GitHub](https://github.com/soundsec/Film-Foundry)
