<p align="center">
  <img src="web/icon.svg" width="80" height="80" alt="星原序曲 Promilia Prelude 图标">
</p>

<h1 align="center">星原序曲　Promilia&nbsp;Prelude</h1>

<p align="center">《蓝色星原：旅谣》国服开源启动器</p>

<p align="center">
  <a href="https://github.com/Gilgamesh99/Promilia-Prelude/releases/latest/download/PromiliaPrelude.exe"><strong>下载 Windows 版</strong></a> ·
  <a href="CHANGELOG.md">更新日志</a> ·
  <a href="PRIVACY.md">隐私政策</a> ·
  <a href="docs/CODE_SIGNING.md">Code signing policy</a> ·
  <a href="https://github.com/Gilgamesh99/Promilia-Prelude/issues">问题反馈</a>
</p>

[![主分支首页，背景铺满窗口，右下角显示游戏版本和启动按钮][home]][home]

在首页右下角启动游戏。左侧图标可以直接切换页面，鼠标悬停时不会弹出菜单名称。点击左上角的三横线可展开或收起文字，桌面窗口会记住选择。进入「账号」可以查看最近游玩记录。

上图为[主分支测试版](#主分支测试版)。图片和视频按原比例铺满窗口，首页会自动避开壁纸的透明留边。点击左侧的山景图标打开「背景库」，选择「调整取景」即可拖动预览、保存焦点。播放动态背景时，下方的播放按钮可以暂停或继续。

## 开始使用

便携版适用于 **Windows 10 / 11 x64**。[最新发行页](https://github.com/Gilgamesh99/Promilia-Prelude/releases/latest)提供程序和 [SHA-256 校验清单](https://github.com/Gilgamesh99/Promilia-Prelude/releases/latest/download/SHA256SUMS.txt)。

**下载前请注意**　当前公开版本未签名。项目计划申请 SignPath Foundation 提供的开源签名服务，详情见 [Code signing policy](docs/CODE_SIGNING.md)。v0.0.1 启动时可能联网加载新闻和官网背景。主分支启动时可能加载官网背景并检查游戏版本，进入「新闻」后才请求列表，也可在启动前选择离线模式。见[隐私政策](PRIVACY.md)。

1. 双击 `PromiliaPrelude.exe` 即可运行。若系统缺少 WebView2 运行时，界面会在默认浏览器中打开。
2. 如果首页显示「定位游戏」，点击后选择包含 `AzurPromilia.exe` 的文件夹，再点「保存设置」。
3. 如需记录游玩时长，先在「账号」中新建并选中本地档案。回到首页，点击「启动游戏」。

切换档案不会切换游戏登录账号。首次安装游戏或修复损坏的客户端时，点击启动按钮旁的箭头，选择「官方启动器」。

### 主分支测试版

如果 v0.0.1 报错 `Could not create temporary directory!`，可以使用[最近一次成功构建](https://github.com/Gilgamesh99/Promilia-Prelude/actions/workflows/windows.yml?query=branch%3Amain+is%3Asuccess)中的测试版。登录 GitHub 后，打开成功的构建记录，在页面底部下载并解压 `PromiliaPrelude-Windows-x64`。

| 版本 | 打开方式 |
| --- | --- |
| 普通版 | 完整解压里面的 `PromiliaPrelude-Windows-x64.zip`，双击 `PromiliaPrelude.exe`。移动时请带上同级的 `runtime` 文件夹，可单独创建桌面快捷方式。 |
| 单文件便携版 | 直接运行 `preview/PromiliaPrelude.exe`。首次打开会在本机准备运行文件。以后会逐个校验，缺失或损坏时重新解包。 |

两种版本都包含游戏更新所需的运行组件。系统临时目录不可写时，星原序曲会改用数据目录下的 `Temp`，不会改变系统设置。便携版按构建内容保存 `Runtime` 缓存。退出所有启动器窗口后可以删除这份缓存，下次打开时会重新生成。

### 离线使用与卸载

主分支测试版可在程序目录中运行 `.\PromiliaPrelude.exe --offline`，本次启动不加载新闻和官网背景，也不检查、下载或安装游戏更新。切换模式前请完全退出原来的窗口。自行打开的网站、游戏和官方启动器仍可联网。

卸载前请先恢复中断的游戏安装、清除不需要的下载缓存，然后退出启动器。删除程序和普通版配套的 `runtime` 即可。档案和缓存会留在本机，若需一并移除，请先备份并按[数据清除说明](PRIVACY.md#数据保留和卸载)操作。

## 游戏更新和预下载

此功能已加入主分支，尚未收录在 v0.0.1 发行版中。请保留国服官方启动器，星原序曲需要它的本地组件来读取版本和资源清单。

每次打开星原序曲，首页都会自动检查游戏版本。重新唤起已有窗口或恢复联网时也会检查。自动检查只读取版本信息，不会开始下载或安装。

- **更新游戏**　有正式版更新时，首页优先显示「更新游戏」。点击后开始下载。完成后退出游戏和官方启动器，再点击「安装更新」并确认。
- **预下载**　官方开放预下载后，「启动游戏」旁会显示「预下载」。下载期间仍可游玩当前版本。正式版发布后，启动器会在下一次自动检查时识别可复用的文件，准备好后直接显示「安装更新」。
- **暂停和继续**　可随时暂停下载。重新打开星原序曲后，点击「继续下载」即可接着下载。若安装意外中断，先点击「恢复游戏文件」。

点击首页的版本号，或进入「资源与设置 → 游戏版本管理」，可以查看下载进度、清除缓存或手动复查。

更新缓存保存在游戏目录下的 `.prelude-update` 文件夹中。安装时会保留缓存和原文件，请额外预留一份变更文件所需的磁盘空间。更新成功后自动清理本次缓存。

## 功能与截图

按 <kbd>Ctrl</kbd> + <kbd>K</kbd> 打开「快速前往」，输入「图鉴」「观测」或「背景库」，按回车即可跳转。在任意页面展开侧栏，点击「界面外观」即可切换浅色、深色或跟随系统，也可选择磨砂或实色。

桌面版各页共用右上角的窗口按钮。拖动顶部空白处可移动窗口，双击可最大化或还原。高对比度模式或不支持自定义拖动区域时，保留系统标题栏。

| 工具与攻略 | 截图库 |
| :---: | :---: |
| [![工具页的地图、星结模拟和攻略卡片][tools]][tools] | [![深色模式下按日期分组的截图库][gallery]][gallery] |
| 搜索地图、图鉴和配队攻略。内置 15 个网站入口，支持收藏和自行收录。 | 按日期浏览或按文件名搜索。打开图片后可用方向键翻页，也可定位或另存原图。 |

| 观测统计 | 背景库 |
| :---: | :---: |
| [![观测统计中的七日趋势、稀有度分布和各池五星履历][observations]][observations] | [![在背景库中选择原画并调整首页取景][backgrounds]][backgrounds] |
| 登记或导入记录，打开「观测 → 统计分析」查看七日趋势、稀有度分布和各池五星履历。 | 选择静态或动态背景。在「调整取景」中拖动预览，为每个背景单独保存位置。 |

点击截图可查看大图。图中的档案、游玩时长和观测记录均为演示数据。

## 数据与备份

档案和游玩记录保存在本机，启动器不会自动上传。点击左下角的文件盒图标（展开侧栏后显示「本地工作区」）可打开数据目录，默认位置为 `%LOCALAPPDATA%\PromiliaPrelude`。

主分支测试版首次建档时，如果默认位置不可写，会尝试使用程序旁的 `PromiliaPreludeData`。已有档案优先留在原目录。移动程序前可在「本地工作区」确认实际位置。

换电脑前，在「资源与设置 → 数据与备份」导出 JSON 备份。档案、游玩时长、各项记录、自定义网站、收藏和界面设置都可以随备份迁移。游戏文件、截图和背景原图需要单独复制。

**恢复备份会覆盖当前数据。** 建议先导出一份当前备份。

## 开发

<details>
<summary>从源码运行、测试和构建两种 Windows 版本</summary>

使用带 Tk 的 Python 3.10 或更高版本。源码版的游戏更新功能还需要在系统路径中提供 Node.js 22 或更高版本。两种 Windows 构建均已内置所需运行时。以下命令以 Python 3.12 为例，在项目根目录执行。

```powershell
py -3.12 -m pip install -r requirements.txt
py -3.12 launcher.py
```

用 `--data-dir` 指定独立的数据目录。`--no-browser` 只启动本机服务并输出访问地址。未构建桌面窗口时，源码版会使用默认浏览器。

在 Windows x64 上安装 64 位 Python 3.12 后，可双击 `build-windows.cmd` 完成依赖安装、测试和打包，也可以手动执行以下命令。

```powershell
py -3.12 -m pip install -r requirements-build.txt
py -3.12 -m unittest discover -s tests -v
node --test tests/updates.test.mjs tests/web_performance.test.mjs
py -3.12 build.py
py -3.12 tests/check_windows_package.py
```

首次构建需要联网下载依赖、WebView2 SDK 和 [Node.js](https://nodejs.org/) Windows 运行时。构建脚本核对运行时的 SHA-256 后，将其和许可文件一并打包。普通版入口位于 `dist/PromiliaPrelude.exe`，对应的完整分发包为 `dist/PromiliaPrelude-Windows-x64.zip`。单文件便携版位于 `dist/preview/PromiliaPrelude.exe`。可在 `dist` 下使用 `SHA256SUMS.txt` 核对两个分发包。

在已安装 Microsoft Edge 的 Windows 上，可运行桌面布局测试。测试使用本机模拟数据，检查壁纸边缘渐变、跨页主题和窗口按钮、目录打开失败后的重试、启动与更新按钮、侧栏和键盘焦点、新闻分类、相册和游玩记录。

```powershell
py -3.12 -m pip install "playwright>=1.50,<2"
py -3.12 tests/check_desktop_layout.py
```

</details>

<details>
<summary>Windows 发行签名与验证</summary>

默认构建未签名。文件属性中的产品名和版权信息用于识别项目，无法证明发布者身份。只有 Windows 验证通过的数字签名才能确认签名人。即使已签名，新发布的文件仍可能触发 [Microsoft Defender SmartScreen 信誉提示](https://learn.microsoft.com/zh-cn/windows/apps/package-and-deploy/smartscreen-reputation)。

发行方可安装 Windows SDK 的 x64 SignTool，使用已获授权且带私钥的受信任代码签名证书。在当前构建进程设置以下环境变量后运行 `py -3.12 build.py`。

| 变量 | 用途 |
| --- | --- |
| `PRELUDE_SIGN_THUMBPRINT` | 证书的 40 位十六进制指纹，仅用于选取证书 |
| `PRELUDE_TIMESTAMP_URL` | RFC 3161 时间戳服务的 HTTPS 地址 |
| `PRELUDE_SIGN_STORE` | 可选，个人证书库所在位置为 `CurrentUser`（默认）或 `LocalMachine` |

构建先签署核心、窗口与普通入口，再生成运行文件清单并封装便携版，最后签署便携版并计算分发包摘要。签名和时间戳均使用 SHA-256。配置不完整、签名或验签失败时，构建中止，保留原来的分发包。可用 `Get-AuthenticodeSignature .\dist\PromiliaPrelude.exe` 查看签名状态和证书。

</details>

## 许可与声明

星原序曲是非官方项目，代码采用 [MIT 许可](LICENSE)。[Noto Serif SC](web/fonts/OFL-NotoSerifSC.txt) 和 [Noto Sans SC](web/fonts/OFL-NotoSansSC.txt) 字体子集遵循 SIL Open Font License 1.1。运行时组件保留各自的分发许可。游戏名称、美术、新闻和商标归各自权利人所有。

[home]: docs/screenshots/home.webp
[tools]: docs/screenshots/tools.webp
[gallery]: docs/screenshots/gallery.webp
[observations]: docs/screenshots/observations.webp
[backgrounds]: docs/screenshots/backgrounds.webp
