<img src="web/icon.png" width="68" height="68" alt="蓝银折翼托起一颗金星的星原序曲图标">

# 星原序曲 · Promilia Prelude

星原序曲是《蓝色星原：旅谣》国服 PC 版的第三方 Windows 启动器。你可以启动游戏、查看官方动态和本地截图，也可以为不同账号整理观测、活动及日渡尘影记录。

[下载 Windows x64 便携版](https://github.com/Gilgamesh99/Promilia-Prelude/releases/latest/download/PromiliaPrelude.exe) · [发行说明与校验值](https://github.com/Gilgamesh99/Promilia-Prelude/releases/latest)

![星原序曲桌面启动器的启程大厅](docs/home.webp)

## 开始使用

1. 在 Windows 10 或 11 上双击下载的 `PromiliaPrelude.exe`。程序使用微软 WebView2 打开独立窗口，缺少运行时会在系统默认浏览器打开。发行包内含 Python 运行环境。
2. 在「启程大厅」查看安装状态。需要调整时，到「资源与设置」选择游戏目录、官方启动器目录或截图目录。游戏目录中应有 `AzurPromilia.exe`。
3. 点「启动游戏」开始游玩。需要下载、修复或更新游戏时，点启动按钮右侧的箭头，选择「官方启动器」。这里也能打开游戏目录。
4. 在「资源与设置 → 界面外观」选择深色、浅色或跟随系统。侧栏顶部的按钮可在文字导航与紧凑图标之间切换。窗口下次启动会记住选择。
5. 在大厅打开「背景库」，挑选静态或动态封面。在「封面取景」点「调整取景」，可以在预览中拖动焦点，也可以用方向键微调滑杆。点「应用取景」保存。
6. 在「账号档案」创建本地档案，再到观测、活动或日渡尘影页登记或导入记录。账号档案也用于标记从星原序曲启动的游玩时长。游戏登录由官方客户端处理。

点击窗口顶部的「快速前往」，或按 **Ctrl + K**。输入“观测”或 `guance` 可以进入观测记录，输入“备份”可直接定位本地备份操作。用上下方向键选择，按 Enter 前往，按 Esc 回到原处。

## 功能

| 页面 | 可进行的操作 |
| --- | --- |
| 启程大厅 | 查看安装状态和上次游玩、启动游戏、打开官方启动器或游戏目录，按分类阅读新闻、浏览最近截图。 |
| 官方新闻 | 浏览官网资讯与活动动态、打开原文、刷新列表。官网列表暂不可用时使用游戏官方团队的 TapTap 动态，离线时显示上次成功获取的列表。 |
| 截图库 | 自动定位或指定截图目录、按日期浏览、按名称搜索、查看大图、通过方向键翻页、打开图片所在位置、另存原图。 |
| 观测记录 | 直接核对最近一笔观测，按卡池或关键词筛选明细。在「统计分析」查看当前账号的稀有度分布及上次五星后的已登记抽数。支持手动登记及星原档案室 `yoyo-data` v1 导入，支持 JSON 导出。 |
| 活动记录 | 记录活动日期、完成状态和备注，按账号回顾并迁移。 |
| 日渡尘影 | 按期次保存关卡、星数、分数和战果，支持从已有档案导入有依据的挑战成绩。 |
| 账号档案 | 新建、编辑、切换本地档案，以别名、区服和可选 UID 区分数据。 |
| 资源与设置 | 切换界面外观、管理游戏壁纸、检查运行库和剩余磁盘空间，重新定位游戏，备份或恢复个人数据。 |

## 版本背景

大厅和「资源与设置」都能打开背景库。自动模式优先展示当前安装的官方启动器画面。封面会随窗口重开而保留。筛选或搜索可以缩小候选范围。已安装或已缓存的原画在本机生成小图，未缓存的官网素材标明下载大小。选择「载入官网预览」会获取当前筛选结果所需的静态原件，视频本体在选用时获取。

![在背景库中选择游戏官网的涂山小玉原画](docs/backgrounds.webp)

| 素材来源 | 显示方式 |
| --- | --- |
| 官方启动器 | 从本机媒体缓存与当前安装版本的 Electron ASAR 读取主画面和更新页背景，相同画面在库中只出现一次。 |
| 游戏本体 | 从本机 PC 安装读取可识别的横屏纹理和普通美术资源。已在游戏 `1.0.0.30` 验证 1250×780 的「剧情界面 · 灰阶渐影」，可手选为低干扰背景。 |
| 游戏官网 | 可选公测 4K 海报与约 15 秒的 4K 循环影像、涂山小玉、源千代、阿比三张 4K 角色原画，以及 1920×1080 的文明地图。官网原件按需下载，已缓存的素材可以离线使用。[游戏官网](https://azurpromilia.manjuu.com/) |
| 本机素材目录 | 使用「关联素材目录」选择已解包的目录。支持至少 960×540 的横向 PNG、JPEG、WebP、MP4 和 WebM。取消关联后，原件仍在所选目录。 |

动态背景静音循环，可以暂停。系统开启「减少动态效果」时会先显示静态画面，仍可手动播放。在「封面取景」中，预览使用当前大厅的实际画幅。可以分别调整水平和垂直位置，也可以恢复这张图的默认取景。在大厅或背景库点放大按钮可查看完整原画。启动器从原安装读取美术，解出的图像和下载的官网原件缓存到数据目录的 `Backgrounds` 子目录，关联目录中的图像和影片直接从原处打开。JSON 备份包含选中的背景、每张原画的取景位置、界面外观、导航宽度和目录位置。换机后可以重新关联素材。

## 界面与操作

- **封面与工具。** Starward 保留原画中央的光色，在文字和控件所在的边缘增加渐变。星原序曲把游戏名、安装状态和主启动键放在同一处，右侧人物可以保留原来的亮度。选图时可以先核对窗边会裁掉什么，再保存取景。[Starward 背景层](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/Background/AppBackground.xaml#L19) · [背景切换控件](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/Background/BackgroundSwitcher.xaml.cs#L135)
- **颜色与文字。** 深色外观采用午夜靛蓝，浅色采用雾白。冷色提示当前选中项和键盘焦点，淡金色标出主启动键。随包的 Noto Serif SC 用于品牌与游戏题名，Noto Sans SC 用于导航、列表和数字。新闻或玩家姓名中超出字体子集的字交由本机字体显示。
- **反馈与动效。** 切换封面时，上一幅画面保留到新媒体就绪，再短暂交叠淡入。系统启用「减少动态效果」时，直接切换画面。通过键盘移入工具区也能操作背景，启动按钮在原位显示定位、启动中和运行中状态。[Starward 图像过渡](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/Background/AppBackgroundImageExStyle.xaml#L44) · [启动控件](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/GameLauncher/StartGameButton.xaml#L17)
- **记录的阅读顺序。** 观测、活动和日渡尘影先列当前档案的记录，最新一笔排在前面。切到「统计分析」可核对整份档案，再回明细继续原先的筛选。首页的新闻分类使用该次获取的真实栏目，点「查看全部」可继续阅读这个分类。[Starward 统计排版](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/PlayTime/PlayTimeStatsDialog.xaml#L164)

![浅色外观下的观测明细，示例档案展示观测时间、卡池和结果](docs/observations.webp)

## 数据与迁移

默认数据目录为 `%LOCALAPPDATA%\PromiliaPrelude`，可在侧栏直接打开。界面外观、导航宽度、逐图取景、目录偏好、账号、记录和游玩时长都保存在本机 SQLite 数据库中。游戏截图保留在原目录。新闻只缓存公开信息，启动器无需游戏密码或会话凭据。

已有用户可以直接运行新版，原有档案和目录继续可用。在「资源与设置」导出完整 JSON 备份即可迁移账号、各类记录、游玩历史及外观和目录偏好。早期备份中缺少的取景位置将采用默认值，含有外观或侧栏设置的备份会恢复这些设置。恢复会整库替换上述数据，校验失败时原档案会保留。原始截图和游戏文件请单独迁移。换机后可重新定位游戏目录。

观测和挑战记录可以从用户选择的导出文件导入。各卡池历史的覆盖范围取决于该文件。数据齐全时按观测批次和奖励序号计算抽数。同秒批次、十连缺项等情况用区间或「待核」表示。[星原档案室导入协议](https://promilia.wiki/help/data-import)

## 从源码运行

需要 Python 3.10+ 和 Tk。Pillow 用于生成背景缩略图。直接运行源码时会使用系统默认浏览器。完成下方 Windows 构建后，源码启动也会使用已编译的原生窗口。

```powershell
py -3.12 -m pip install -r requirements.txt
py -3.12 launcher.py
```

`--data-dir` 可以指定独立的数据目录。`--no-browser` 只启动本机回环服务并在终端显示地址，适合使用自选浏览器或进行集成测试。

### 测试与构建

在 Windows x64 与 64 位 Python 3.12 环境中运行以下命令。构建会校验固定版本的微软 WebView2 SDK，通过系统自带的 .NET Framework 4.x C# 编译器生成窗口宿主，再打包成 `dist/PromiliaPrelude.exe`。

```powershell
py -3.12 -m pip install -r requirements.txt pyinstaller==6.22.3
py -3.12 -m unittest discover -s tests -v
py -3.12 build.py
```

## 为什么使用 Python 与 C#

星原序曲当前的主要工作是读写本地文件、维护 SQLite 档案、处理 JSON、缓存官方资讯与美术，并跟踪游戏进程。这些工作主要由 Python 标准库完成，本地图片缩放交给 Pillow。保留经过测试的导入与备份实现，可让老版本数据和每个新版本共用一套校验规则。

发行版也使用 C#。一个小型 WinForms 宿主管理原生窗口、DPI、WebView2 生命周期与导航。界面由 HTML/CSS 绘制，图片和视频交给 WebView2 解码、合成。Python 在本机回环地址提供数据和视频字节区间。便携包内置 Python，用户双击即可运行。

Starward 采用 C#、WinUI 与 Windows App SDK，直接用 XAML 构建背景层、主题资源和游戏启动控件。这个方案适合需要深入 Windows 合成器、原生控件或系统组件的桌面应用。星原序曲目前的取舍是复用已有数据层，同时承担内置解释器、启动本机服务和 WebView2 进程的开销。如果以原生 Windows 界面或更低的启动开销为主要目标，C# / WinUI 是值得重新评估的选择。[Starward 工程配置](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Starward.csproj) · [Starward 背景视图](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/Background/AppBackground.xaml)

## 来源与许可

本项目代码以 MIT 许可发布。便携包附带的微软 WebView2 SDK 组件按微软随附的许可和声明分发。便携包同时收录 Pillow 的许可声明。蓝银折翼与金色四芒星组成星原序曲的原创图标。Windows 图标文件内含 16 至 256 像素的十二个尺寸，标题栏与任务栏可以使用适合各自大小的绘制版本。游戏名称、商标、官方美术、视频和新闻素材的权利归原权利人所有。背景库从本机安装和官网读取作品，MIT 许可适用于启动器代码。[MIT 许可](LICENSE)

界面随包提供 Noto Serif SC 与 Noto Sans SC 的可变字体子集。两款字体均按 SIL Open Font License 1.1 分发，完整许可和固定版本的来源随字体附上。[衬线字体声明](web/fonts/OFL-NotoSerifSC.txt) · [无衬线字体声明](web/fonts/OFL-NotoSansSC.txt)

启动器的资源管理、截图、观测记录和游玩计时参考了 Starward。游戏动态与美术来自《蓝色星原：旅谣》官方渠道。[Starward](https://github.com/Scighost/Starward) · [游戏官方网站](https://azurpromilia.manjuu.com/)
