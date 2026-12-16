# 星原序曲隐私政策 · Privacy policy

[English](#english) · [返回项目主页](https://github.com/Gilgamesh99/Promilia-Prelude)

本说明适用于星原序曲 Windows 启动器。标注「主分支」的功能在 v0.0.1 正式版中尚不可用。

**使用前可以选择是否联网。** 主分支普通版和便携版都无需安装。若只想使用本机内容，先完全退出已运行的星原序曲，再在程序目录中运行 `.\PromiliaPrelude.exe --offline`。也可以把 ` --offline` 加到 Windows 快捷方式目标的结束引号后。此选项仅对本次启动生效，关闭新闻、远程封面、官网背景、游戏版本查询、更新下载和安装。仍可查看本地记录、使用本地背景、清除下载缓存和恢复中断的安装。自行打开的网页、游戏、官方启动器以及系统组件仍可按各自设置联网。

## 哪些内容留在本机

- 启动器在本机读取安装信息、版本索引、目录、磁盘空间和相关进程状态，用于定位游戏、展示素材和防止安装冲突。截图、选定的美术目录和背景文件用于显示、缩略图及导出。导出的原图可能保留拍摄元数据。
- 本地数据库保存设置、路径、档案名称、选填的区服和 UID、备注、游玩时间、导入的记录、收藏及自定义网址。删除档案后，历史游玩会话仍可保留当时的名称和本地编号。备份 JSON 可能包含这些信息及网址中的参数。数据库和备份未做应用层加密，请只在可信位置存放。
- 界面与本机服务通过 `127.0.0.1` 通信。日志可能记录本机路径和异常信息。项目没有账号服务器、内置行为统计或自动崩溃上报，不会把档案、游玩记录、截图、备份或日志自动传给维护者。

## 何时访问外部服务

下列服务可看到来源 IP、请求时间、请求路径和相应的请求头。即使没有点击新闻或更新按钮，默认启动也可能发出请求。

| 场景 | 接收方和请求内容 |
| --- | --- |
| 新闻 | 主分支在进入「新闻」页时加载列表，v0.0.1 在首页也会加载。向 `api-grp.manjuu.com` 请求新闻列表，失败时可能访问 `www.taptap.cn` 的官方动态页。请求可能包含语言和程序版本。界面也可能从 `manjuu.com` 和 `tapimg.com` 及其子域加载封面。 |
| 自动选择、恢复或预览背景 | 需要官网素材时，会从 `webstatic.manjuu.com` 获取图片、海报或视频。请求携带客户端标识和官网来源页。 |
| 版本检查（主分支） | 定位游戏和官方启动器后，打开窗口、唤起、重新联网、定时或手动检查时，使用已安装的官方组件向 `api-grp.manjuu.com` 查询版本。请求含启动器标识、版本、应用、渠道、语言、平台、时间戳及签名。每次查询新生成一个随机标识用于设备和追踪字段，玩家 `uid` 字段为空。 |
| 游戏更新（主分支） | 自动检查只获取版本信息。主动开始或继续下载后才从 `syncstation.manjuu.com` 或 `l2-syncstation.manjuu.com` 获取索引和差异文件，续传包含字节范围。确认安装后会替换游戏文件、更新本地索引，并同步匹配的现有注册表版本值。 |
| 外部链接和软件 | 点击新闻、工具或自定义网址时，默认浏览器打开目标页面。游戏、官方启动器、浏览器和系统 WebView2 组件各自独立运行，请参阅对应服务的政策。 |

第三方说明包括[游戏隐私政策](https://policy.manjuu.com/protocol-page/09605344894b61c89e2b688d7a16a771/privacy)、[TapTap 隐私政策](https://www.taptap.cn/privacy-policy)、[WebView2 数据与隐私](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/data-privacy)及 [GitHub 隐私声明](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)。访问项目页面、下载程序和提交反馈时，GitHub 会按其政策处理数据。

## 数据保留和卸载

1. 在「资源与设置 → 数据与备份」打开实际数据目录。需要保留记录时请先导出备份。自定义背景原图、游戏文件和截图不在 JSON 中，请单独保存。
2. 主分支如有未完成的安装，请先恢复，再在「游戏版本管理」清除下载缓存。游戏目录下的 `.prelude-update` 可能含回滚副本，切勿在安装中断时直接删除。卸载启动器不会还原已安装的游戏更新。
3. 完全退出游戏和启动器，删除星原序曲程序及普通版配套的 `runtime`。移除程序不会自动清除本地数据库、新闻缓存、日志、背景缓存或 WebView2 配置。它们可在本机保留至被替换或手动清除。
4. 如需彻底清除，请只删除确认属于星原序曲的工作区数据。通常位于 `%LOCALAPPDATA%\PromiliaPrelude`，也可能在程序旁的 `PromiliaPreludeData` 或 `--data-dir` 指定的位置。单文件版的 `Runtime` 缓存可能单独留在默认目录。不要删除共用目录、游戏目录或原始截图。另存的文件、浏览器和第三方服务的数据需单独处理。

## English

Promilia Prelude is a portable Windows launcher. It keeps profiles, optional player IDs, play history, imported records, paths, bookmarks and settings on your PC. Screenshots and artwork are read locally. The UI uses a loopback service at `127.0.0.1`. The project does not receive your profiles, play history, screenshots, logs or backups. It has no built-in analytics or automatic crash reporting. The local database and JSON backups are not encrypted by the app. Deleting a profile may leave its name and local ID in past play sessions.

Artwork may load automatically from Manjuu and its content servers. Main-branch builds request news when you open the News page. The v0.0.1 release also loads news on the home screen. TapTap serves as a news fallback. Main-branch builds check game versions automatically through the installed official launcher components. Requests include launcher and channel details, a timestamp, a signature and a fresh random request identifier. The player UID field is empty. Only a user-initiated download requests game files. Installation requires confirmation and updates game files and matching existing registry version values. Remote services see the IP address, request time, paths and headers. The table above lists the hosts and links to the [game privacy policy](https://policy.manjuu.com/protocol-page/09605344894b61c89e2b688d7a16a771/privacy), [TapTap](https://www.taptap.cn/privacy-policy), [WebView2](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/data-privacy) and [GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).

To prevent these launcher requests before first use, run a main-branch build with `--offline` after closing any running instance. This opt-out applies to that launch only. External links you open, the game, the official launcher and system components have independent network behavior. The published v0.0.1 predates this option and the game update feature.

To uninstall, export any data you need, recover interrupted installations before clearing the update cache, close the game and launcher, and remove the executable and its accompanying `runtime` folder. Data can remain until replaced or removed. Check the workspace location in Settings before removing app-owned files in `%LOCALAPPDATA%\PromiliaPrelude`, `PromiliaPreludeData` or your custom data directory. Remove exported copies separately. Never remove a shared directory or game installation to uninstall the launcher.

隐私问题可在 [GitHub Issues](https://github.com/Gilgamesh99/Promilia-Prelude/issues) 提出。公开反馈前请移除 UID、账号信息、个人路径和网址中的密钥。Please redact private data from public reports.
