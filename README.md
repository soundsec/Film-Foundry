# Film Foundry

**中文** · [English](README.en.md)　|　[中文文档](docs/README.md) · [English guides](docs/README.en.md)

开源的银盐材料与暗房流程模拟软件。曝光、药浴冲洗与观察扫描互相分离，支持手机端拍摄、桌面端多工艺冲洗、光学底片重扫以及相纸或其他感光材料的二次印相。

[下载](#download) · [更新](#updates) · [样张](#process) · [桌面](#darkroom) · [手机](#mobile) · [互通](#exchange) · [CLI](#developers)

![檐铃和蓝天居中，左边是红果的扫描与负片，右边是田间和城市夜景。](docs/images/darkroom-cover.jpg)

<details>
<summary>封面用片 · 四张实拍，五格影像</summary>

中央的檐铃选用蓝凤凰 Phoenix II D55，曝光补偿为 −0.55 EV。左上红果和右下夜景分别用 `warm_consumer_negative` 和 `vivid_balanced_negative`。这三格由 Film Foundry 0.5.3重新冲扫，采用标准彩负工艺和 `chrome_saturated_scan` 扫描预设。

左下的红果负片取自[同一份潜影的三次冲洗](#process)。右上是 Kodachrome 64 风格的田间样片，可在[近期版本更新](#updates)中展开 0.5.2 查看原片。

片框、齿孔和编号为封面排版。

</details>

<a id="download"></a>

## 下载与安装

| 公开发行版 | 第一次使用 |
| --- | --- |
| [**Windows 0.5.3**](https://github.com/soundsec/Film-Foundry/releases/tag/PC-V0.5.3%26Android-V0.2.2) | x64 便携版，Alpha，未签名。完整解压基础包，运行 `FilmFoundry.exe`。[桌面工作台说明](docs/DESKTOP_GUIDE.md#workbench) |
| [**Android 0.2.2**](https://github.com/soundsec/Film-Foundry/releases/tag/PC-V0.5.3%26Android-V0.2.2) | Android 8.0 及以上。多数设备选择 `arm64-v8a`，不确定时选择 `universal`。[装卷与拍摄流程](docs/MOBILE_GUIDE.md#从装卷到成片) |

**历史发行与镜像**　[GitHub Releases](https://github.com/soundsec/Film-Foundry/releases) · [百度网盘镜像](https://pan.baidu.com/s/1twJiU7B5h_2-19-T_KrehA?pwd=u6fh)（提取码 `u6fh`） · [Google Drive 镜像](https://drive.google.com/drive/folders/1aMLlaL3N_q7zjFuBW73jR7osw5X__h5Y?usp=drive_link)

<details>
<summary>升级桌面版、迁移预设与启用 NVIDIA 加速</summary>

保留原来的个人资料目录，新版可继续使用已有预设。换盘前可先[备份个人资料](docs/DESKTOP_GUIDE.md#profile-backup)。桌面默认用 CPU。需要 GPU 加速时，下载同版本的可选组件，把整个 `FilmFoundry-CUDA` 文件夹放在程序旁，在计算设置中选择 CUDA 并重启。

</details>

<a id="updates"></a>

### 近期版本更新

[完整更新记录](docs/CHANGELOG.md) · [源码更新记录](docs/DEVELOPMENT_SNAPSHOT.md)

<details>
<summary><strong>Windows 0.5.3</strong> · 药浴工作台与反射扫描</summary>

工作台支持在药浴连线上放置探针，查看当前步骤结束时的密度与银像，并可从同一节点另开分支（例如保留金属银）。扫描支持背板反射、可调入射与接收角度及乳剂浮雕观察。

[0.5.3 更新记录](docs/CHANGELOG.md#windows-053) · [药浴与节点预览](docs/DESKTOP_GUIDE.md#冲洗积木与节点预览)

</details>

<details>
<summary><strong>Android 0.2.2</strong> · 胶卷相机、七类材料与转印堆叠</summary>

胶卷相机默认自动设置 ISO 和快门，点按画面可对焦测光。打开[专业控制](docs/MOBILE_GUIDE.md#默认拍摄模式)可选 Auto、S 或 M 档，按住对焦格上下滑动调焦，双击恢复 AF。

在拍摄首页左右滑动可切换撕拉片、拍立得、银版、相纸、湿版、蓝晒与铂钯七类单张材料。同一张负片转印至不同材料后归入同一图库堆叠。正负双片保留母版时，可单独扫描或转印回收的银负片。

[0.2.2 更新记录](docs/CHANGELOG.md#android-022) · [转印与材料堆叠](docs/MOBILE_GUIDE.md#直接出正像或留负片再转印)

</details>

<details>
<summary><strong>Windows 0.5.2</strong> · 柯达克罗姆风格反转片</summary>

新增 11 款 Kodachrome-like 反转片与七套配套工艺。以下三组样片按各材料推荐曝光指数曝光，统一采用中性正片扫描，用于对照白布高光、阴影层次与植被绿色。

![从左到右、从上到下依次为自摄原片、Kodachrome 64、Type F 和 64 碳背试片。](docs/images/desktop-0.5.2/kodachrome-comparison.jpg)

[0.5.2 更新记录](docs/CHANGELOG.md#windows-052)

</details>

<details>
<summary><strong>Windows 0.5.1 / Android 0.2.1</strong> · 蓝凤凰</summary>

桌面与手机均已收录 HARMAN Phoenix II D55。以下为桌面端曝光包围对照，固定标准彩负工艺与中性负片扫描，仅改变曝光量，用于观察高饱和红色与天空过渡。

![电塔与警示牌的自摄原片，以及蓝凤凰在 −1 EV、0 EV、+1 EV 下的扫描。](docs/images/desktop-0.5.2/blue-phoenix-bracket.jpg)

[0.5.1 与 0.2.1 更新记录](docs/CHANGELOG.md#patch051021)

</details>

<a id="process"></a>

## 处理流程

**曝光 → 潜影 → 药浴冲洗 → 底片 → 扫描或放大印相**

![上排是三种冲洗得到的胶片透射外观，下排是各自的扫描成片。从左到右是常规彩负、逆冲去色罩和留银。](docs/images/shared-process.jpg)

**同一份潜影，三次冲洗。** 上排为底片透射外观，下排为对应扫描成片。从左到右依次为常规彩负、逆冲去色罩与跳过漂白的留银工艺。

[查看自摄原片](docs/images/fruit-and-leaves.jpg) · [冲洗配方与扫描设置](docs/SHOWCASE.md#shared-process)

- **重复冲洗**　同一份保存的潜影可按不同显影时间、药液或漂白步骤多次冲洗。
- **只读扫描**　扫描只观察已冲洗底片，光源与调色调整不改写既有介质。
- **光学转印**　将已冲洗底片投影至相纸或另一感光材料，形成下一次曝光。

[胶片感色对照](docs/SHOWCASE.md#film-stocks)　·　[场景与配方对照](docs/SHOWCASE.md#recipes)

<a id="darkroom"></a>

## 主要功能

### 药浴编排与节点检查

从图库选定照片、材料与推荐工艺后，可通过 `Ctrl+T` 生成曝光或工艺试条。在药浴工作台中点击任意工序后的连线并展开探针预览，可查看该步骤结束时的金属银、染料或卤化银分布，便于对照漂白前后的阴影与密度变化。

顺序列表、纵向积木与可缩放工作台共用同一草稿。支持从已执行工序或药浴检查点新建分支并保留原结果，亦可在整卷冲洗后选取单格设定投影倍率、遮挡与加光。

[药浴与节点预览](docs/DESKTOP_GUIDE.md#冲洗积木与节点预览)　·　[桌面工作台截图](docs/images/desktop-0.5.3/workbench.zh.png)

### 材料制备与片边定义

支持从片基与分层乳剂出发，配置各层感色曲线、颗粒与光晕。片材制备可将局部区域设为无乳剂裸基、片基印花或预曝光，以对照不同制备方式在冲洗后的透光与反射差异。

片边可基于 135 或 120 模板起步，独立设置两侧齿孔、边距与过片磨损，并可在边字中纳入光圈、快门、焦距或底片尺寸。配置可保存为制备预设，并在单个工作中临时覆盖。

[片材制备与片边](docs/DESKTOP_GUIDE.md#preparation)　·　[乳剂分层对照](docs/SHOWCASE.md#coatings)　·　[颗粒与光晕局部](docs/SHOWCASE.md#details)

### 七类非胶卷材料

除常规银盐胶卷外，桌面端内置撕拉片、一体式拍立得、达盖尔银版、银盐相纸、湿版玻璃负片、蓝晒与铂钯印相七类材料。以下为同一自摄原图在桌面端经七类材料输出的对照样本。

![上排为原图、撕拉片、拍立得、银版。下排为湿版玻璃负片、银盐相纸、蓝晒和铂钯印相。](docs/images/seven-materials.jpg)

[查看材料与观察条件](docs/SHOWCASE.md#materials)　·　[彩色胶片与滤镜](docs/SHOWCASE.md#lens-filters)　·　[黑白胶片与色镜](docs/SHOWCASE.md#silver-filters)

### 透射、反射与自由布光

透明负片与反转片支持透射与背板反射两种观察光路，不透光材料采用反射光路。扫描流程先设定光源亮度、色温与灯位，再调整扫描器增益。开启乳剂浮雕后，可通过掠射入射角与接收角观察表面起伏；需要均匀查看纸面层次时，可切换为无影均匀光。

[自由布光、平行片与浮雕](docs/DESKTOP_GUIDE.md#scan-light)　·　[扫描与输出](docs/DESKTOP_GUIDE.md#output)

<a id="mobile"></a>

## 移动端

**胶卷拍摄**　装卷前设定材料、画幅、卷长与采集格式，支持手动过片、多重曝光与半格双拼。封卷后再选定工艺，同一卷可保留多次冲洗结果。

**单张拍摄与转印**　在拍摄首页左右切换七类单张材料，支持逐张试印或后台排队出片。同一张负片（例如湿版玻璃负片）可分别转印至相纸或蓝晒，同源印相在图库中按材料堆叠归组。正负双片保留母版时，可单独扫描回收的银负片。

[手机指南](docs/MOBILE_GUIDE.md)　·　[转印与材料堆叠](docs/MOBILE_GUIDE.md#直接出正像或留负片再转印)　·　[观片与扫描](docs/MOBILE_GUIDE.md#观片与扫描)

<a id="exchange"></a>

## 跨端互通

| 方向 | 用途与格式 |
| --- | --- |
| 双向 | **材料、工艺与片边**　离线短码使用 `FFS2:`，完整配方使用 `FFC2:`。短码超过 400 个字符时，将全部所选内容保存为一个 `.ffc2` 文件。单独分享片边排版使用 `FFPL2:`。 |
| 手机 → 桌面 | **整卷潜影重冲**　将 `.ffroll.json` 清单与同批潜影 NPZ 置于同一目录，在桌面导入电子胶卷。 |
| 手机 → 桌面 | **光学底片重扫**　导出已冲洗的光学底片 NPZ，在桌面直接进入只读扫描与重新布光。 |

[分享配方](docs/DESKTOP_GUIDE.md#preset-sharing)　·　[手机接收与转发](docs/MOBILE_GUIDE.md#冲洗与配方)　·　[导出文件](docs/MOBILE_GUIDE.md#保存与导出)

<a id="developers"></a>

## 源码运行与批处理

<details>
<summary>从源码启动桌面端，或使用命令行处理随附样图</summary>

建议使用 Python 3.11 或更新版本，在仓库根目录运行。

```bash
python -m pip install -r requirements.txt
python run_film_foundry_launcher.py
```

安装依赖后，也可直接应用示例配方。

```bash
python -m film_foundry.app.cli full docs/images/fruit-and-leaves.jpg outputs/example.png --preset film_foundry/presets/generic_color_negative.json --format png --progress
```

批处理时分别指定输入照片目录和输出目录。用 `--session` 重放已导出的桌面会话，或用 `--preset` 载入完整配置。便携版提供 `FilmFoundryCLI.exe`。

</details>

[命令行与批处理](docs/DESKTOP_GUIDE.md#cli)　·　[JSON API](docs/DESKTOP_GUIDE.md#external-api)　·　[Python 脚本](docs/DESKTOP_GUIDE.md#scripts)　·　[构建与打包](packaging/README.md)　·　[Android 源码](android/README.md)

## 文档与适用范围

[文档总览](docs/README.md)　·　[桌面指南](docs/DESKTOP_GUIDE.md)　·　[手机指南](docs/MOBILE_GUIDE.md)　·　[样张与配方](docs/SHOWCASE.md)　·　[技术参考](docs/REFERENCE.md)　·　[更新记录](docs/CHANGELOG.md)

**材料与设备**　模拟结果取决于材料参数、工艺和观察条件。同名配方适合比较胶片的成像特征，具体批次仍需实测标定。手机采用独立的降阶模型，按设备能力分批支持桌面工艺。接收方缺少短码基准时可改发完整配方，手机无法执行的工序仍可原样转发。[模型与参数](docs/REFERENCE.md#model)

**输入与显色**　桌面支持 JPEG、PNG、TIFF、BMP、WebP、Ultra HDR JPEG 和 DNG。要保留原厂 RAW 显色，可先在原厂软件导出带 sRGB 配置的 16 位 TIFF。[解码依赖与许可](THIRD_PARTY_NOTICES.md#desktop-050-input-codecs)

**语言**　两端预装中文、英语和标为 AI 翻译的日语、法语、德语。文档提供中文和英文。[制作语言包](docs/TRANSLATING.md)

## 致敬与许可

感谢 spektrafilm、Fotufilm、Smits 的光谱研究及各开源依赖的作者。[致敬与借鉴说明](docs/REFERENCE.md#acknowledgements)列出设计参考与实际采用的算法。开发过程使用 AI 工具辅助。首页对照样张均来自项目自摄照片与软件实际输出。

**[soundsec](https://github.com/soundsec/Film-Foundry)**　·　[GPL-3.0-or-later](LICENSE)　·　[第三方署名与许可](THIRD_PARTY_NOTICES.md)　·　[源码状态](docs/REFERENCE.md#source)　·　其他授权请联系作者
