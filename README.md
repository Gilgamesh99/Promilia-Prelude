# 星原序曲 · Promilia Prelude

面向《蓝色星原：旅谣》国服 PC 版的第三方 Windows 启动器。可以直接启游、查看官方动态和本地截图，也可以为不同账号整理观测、活动及日渡尘影记录。

[下载 Windows x64 便携版](https://github.com/Gilgamesh99/Promilia-Prelude/releases/latest/download/PromiliaPrelude.exe) · [发行说明与校验值](https://github.com/Gilgamesh99/Promilia-Prelude/releases/latest)

![星原序曲桌面启动器的启程大厅](docs/home.webp)

## 开始使用

1. 在 Windows 10 或 11 上双击下载的 `PromiliaPrelude.exe`。程序使用微软 WebView2 打开独立窗口，缺少运行时会在系统默认浏览器打开。发行包内含 Python 运行环境。
2. 在「启程大厅」查看安装状态。需要调整时，到「资源与设置」选择游戏目录、官方启动器目录或截图目录。游戏目录中应有 `AzurPromilia.exe`。
3. 点「启动游戏」开始游玩。需要下载、修复或更新游戏时，点启动按钮右侧的箭头，选择「官方启动器」。这里也能打开游戏目录。
4. 在大厅打开「背景库」，可以跟随当前版本，也可以选定一张原画或一段循环影像。
5. 在「账号档案」创建本地档案，再到观测、活动或日渡尘影页登记或导入记录。账号档案也用于标记从星原序曲启动的游玩时长。游戏登录由官方客户端处理。

## 功能

| 页面 | 可进行的操作 |
| --- | --- |
| 启程大厅 | 查看安装状态、启动游戏、打开官方启动器或游戏目录，切换背景、回顾新闻、截图和游玩时长。 |
| 官方新闻 | 浏览官网资讯与活动动态、打开原文、刷新列表。官网列表暂不可用时使用游戏官方团队的 TapTap 动态，离线时显示上次成功获取的列表。 |
| 截图库 | 自动定位或指定截图目录、按名称搜索、查看大图、通过方向键翻页、打开图片所在位置、另存原图。 |
| 观测记录 | 按账号和卡池整理观测，识别已核对的角色和灵子，查看稀有度分布及上次五星后的已登记抽数。支持手动登记及星原档案室 `yoyo-data` v1 导入，支持 JSON 导出。 |
| 活动记录 | 记录活动日期、完成状态和备注，按账号回顾并迁移。 |
| 日渡尘影 | 按期次保存关卡、星数、分数和战果，支持从已有档案导入有依据的挑战成绩。 |
| 账号档案 | 新建、编辑、切换本地档案，以别名、区服和可选 UID 区分数据。 |
| 资源与设置 | 检查主要运行库和资源目录、查看磁盘可用空间，重新定位游戏，备份和恢复个人数据。 |

## 版本背景

大厅和「资源与设置」都能打开背景库。自动模式优先展示当前安装的官方启动器画面。手选的场景会随窗口重开而保留，在新闻、截图和旅途档案之间切换时也会继续显示。

![在背景库中选择游戏官网的涂山小玉原画](docs/backgrounds.webp)

| 素材来源 | 显示方式 |
| --- | --- |
| 官方启动器 | 从本机媒体缓存与当前安装版本的 Electron ASAR 读取主画面和更新页背景，相同画面在库中只出现一次。 |
| 游戏本体 | 从本机 PC 安装读取可识别的横屏纹理和普通美术资源。已在游戏 `1.0.0.30` 验证 1250×780 的「剧情界面 · 灰阶渐影」，可手选为低干扰背景。 |
| 游戏官网 | 可选公测 4K 海报与约 15 秒的 4K 循环影像、涂山小玉、源千代、阿比三张 4K 角色原画，以及 1920×1080 的文明地图。官网原件按需下载，已缓存的素材可以离线使用。[游戏官网](https://azurpromilia.manjuu.com/) |
| 本机素材目录 | 使用「关联素材目录」选择已解包的目录。支持至少 960×540 的横向 PNG、JPEG、WebP、MP4 和 WebM。取消关联后，原件仍在所选目录。 |

动态背景静音循环，可以暂停。系统开启「减少动态效果」时会先显示静态画面，仍可手动播放。默认按窗口比例铺满，在大厅点放大按钮可看完整构图。启动器从原安装读取美术，解出的图像和下载的官网原件缓存到数据目录的 `Backgrounds` 子目录，关联目录中的图像和影片直接从原处打开。JSON 备份包含背景偏好和目录位置，换机后可以重新关联。

## 界面与操作

- **让出画面中心。** Starward 用 56 DIP 的导航栏和边缘渐变给原画留出空间。星原序曲将桌面导航收窄，标题与启动按钮靠近画面下沿，新闻和截图放在下方独立的阅读面板。[Starward 主视图](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/ViewHost/MainView.xaml) · [背景遮罩](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/Background/AppBackground.xaml)
- **让颜色有分工。** Starward 会从背景取色并限制饱和度。星原序曲在原画或影片就绪时采样，把颜色用于导航选中标记与局部底色。启动按钮保持香槟金，正文使用固定的高对比度配色。[Starward 取色实现](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/Background/AccentColorHelper.cs)
- **把反馈放在操作发生的位置。** Starward 的启动控件高 44 DIP，按钮底色过渡为 83 毫秒。星原序曲把定位、启动中和运行中状态放在同一个主按钮上。旁边的菜单支持方向键、Home、End 和 Esc。页面切换和背景淡入遵循系统的减少动态效果偏好。[Starward 启动控件](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/GameLauncher/StartGameButton.xaml) · [按钮视觉状态](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/GameLauncher/GameButtonStyle.xaml)

## 数据与迁移

默认数据目录为 `%LOCALAPPDATA%\PromiliaPrelude`，可在侧栏直接打开。目录偏好、账号、记录、游玩时长保存在本机 SQLite 数据库中。游戏截图保留在原目录。新闻只缓存公开信息，启动器无需游戏密码或会话凭据。

在「资源与设置」导出完整 JSON 备份即可迁移账号、各类记录、游玩历史及目录偏好。恢复会整库替换上述数据，校验失败时原档案会保留。原始截图和游戏文件请单独迁移。换机后可重新定位游戏目录。

观测和挑战记录可以从用户选择的导出文件导入。各卡池历史的覆盖范围取决于该文件。数据齐全时按观测批次和奖励序号计算抽数。同秒批次、十连缺项等情况用区间或「待核」表示。[星原档案室导入协议](https://promilia.wiki/help/data-import)

## 从源码运行

需要 Python 3.10+ 和 Tk。直接运行源码时会使用系统默认浏览器。完成下方 Windows 构建后，源码启动也会使用已编译的原生窗口。

```powershell
py -3.12 launcher.py
```

`--data-dir` 可以指定独立的数据目录。`--no-browser` 只启动本机回环服务并在终端显示地址，适合使用自选浏览器或进行集成测试。

### 测试与构建

在 Windows x64 与 64 位 Python 3.12 环境中运行以下命令。构建会校验固定版本的微软 WebView2 SDK，通过系统自带的 .NET Framework 4.x C# 编译器生成窗口宿主，再打包成 `dist/PromiliaPrelude.exe`。

```powershell
py -3.12 -m unittest discover -s tests -v
py -3.12 -m pip install pyinstaller==6.22.3
py -3.12 build.py
```

## 为什么使用 Python 与 C#

星原序曲当前的主要工作是读写本地文件、维护 SQLite 档案、处理 JSON、缓存官方资讯与美术，并跟踪游戏进程。Python 标准库已覆盖这些工作。保留经过测试的导入与备份实现，可让老版本数据和每个新版本共用一套校验规则。

发行版也使用 C#。一个小型 WinForms 宿主管理原生窗口、DPI、WebView2 生命周期与导航。界面由 HTML/CSS 绘制，图片和视频交给 WebView2 解码、合成。Python 在本机回环地址提供数据和视频字节区间。便携包内置 Python，用户双击即可运行。

Starward 采用 C#、WinUI 与 Windows App SDK，直接用 XAML 构建背景层、主题资源和游戏启动控件。这个方案适合需要深入 Windows 合成器、原生控件或系统组件的桌面应用。星原序曲目前的取舍是复用已有数据层，同时承担内置解释器、启动本机服务和 WebView2 进程的开销。如果以原生 Windows 界面或更低的启动开销为主要目标，C# / WinUI 是值得重新评估的选择。[Starward 工程配置](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Starward.csproj) · [Starward 背景视图](https://github.com/Scighost/Starward/blob/826a5de2c28cc7a0d9e2870c901c755ba8e7110c/src/Starward/Features/Background/AppBackground.xaml)

## 来源与许可

本项目代码以 MIT 许可发布。便携包附带的微软 WebView2 SDK 组件按微软随附的许可和声明分发。星轨应用图标为本项目绘制。游戏名称、商标、官方美术、视频和新闻素材的权利归原权利人所有。背景库从本机安装和官网读取作品，MIT 许可适用于启动器代码。[MIT 许可](LICENSE)

启动器的资源管理、截图、观测记录和游玩计时参考了 Starward。游戏动态与美术来自《蓝色星原：旅谣》官方渠道。[Starward](https://github.com/Scighost/Starward) · [游戏官方网站](https://azurpromilia.manjuu.com/)
