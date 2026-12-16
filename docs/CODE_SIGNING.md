# Code signing policy

**当前状态**　星原序曲现有的公开发行版和默认构建均未签名。项目尚未获得 SignPath Foundation 批准。以下政策说明申请获批后的签名范围与责任。

[隐私政策 · Privacy policy](../PRIVACY.md) · [下载与卸载](../README.md#开始使用) · [源代码](https://github.com/Gilgamesh99/Promilia-Prelude) · [自动构建](https://github.com/Gilgamesh99/Promilia-Prelude/actions/workflows/windows.yml)

## 签名范围与审批

- 仅对本仓库公开源码经可验证的自动构建生成的自有 Windows 程序申请签名。首批申请范围为已公开提供下载的单文件便携程序。
- 不为游戏、官方启动器、运行库或其他上游组件申请签名。依赖项保留各自的许可和原始签名。
- 每次签名前须核对源代码、依赖、构建脚本、工作流、测试结果、产品名和版本号。团队成员须对源码托管与签名账号启用多因素认证。外部贡献须经维护者审核，每个签名请求均须人工批准。
- 用户可以在 Windows 文件属性的「数字签名」页核对签名人或使用 `Get-AuthenticodeSignature`。请以实际文件为准。下载摘要用于核对文件内容，不能代替发布者签名。

## Roles and approvals

| Role | Responsible maintainer |
| --- | --- |
| Author and committer | [Gilgamesh99](https://github.com/Gilgamesh99) |
| Reviewer for external changes, including build and workflow changes | [Gilgamesh99](https://github.com/Gilgamesh99) |
| Approver for each release signing request | [Gilgamesh99](https://github.com/Gilgamesh99) |

**Signing status.** The public release and default builds are unsigned. SignPath Foundation has not approved the project. The following attribution applies only to future releases signed through the program if accepted.

> Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/)

Only the project’s own executables built from public source by a verifiable GitHub Actions workflow are eligible. The initial request covers the single-file portable launcher. Third-party binaries and game files are outside the signing scope. Each request requires manual approval after checking source changes, workflow inputs, tests, the expected product name (`星原序曲 · Promilia Prelude`) and matching product versions. All team members must use multi-factor authentication on the repository and signing service. The maintainer will assist with investigation of reported policy violations.

Read the [privacy policy](../PRIVACY.md#english) for automatic network requests, local storage, offline use and removal.
