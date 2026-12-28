OptiScaler 简体中文汉化补丁（社区非官方，**已签名**版本）。

本压缩包是一个**覆盖补丁**，不是完整安装包。解压后把 `OptiScaler.dll` 和 `OptiScaler.ini`
放进已经在使用的 OptiScaler 安装目录（即上游官方包解压后的那个目录）覆盖同名文件即可：

* `OptiScaler.dll` —— 已注入中文菜单与内嵌 CJK 字体子集，并已用自签名证书签名
* `OptiScaler.ini` —— 配置项与上游完全一致，只有注释被翻译成中文
* `OFL-NotoSansSC.txt` —— 内嵌字体（Noto Sans SC）的许可证，留作存档即可，不需要复制到游戏目录

覆盖前请先备份原文件。

> **签名说明**：本产物使用构建流水线内**即时生成的自签名代码签名证书**
> （`CN=OptiScaler-zhcn (community build)`，有效期 2 年，仅用于本次构建，不对外提供私钥）。
> Windows 会显示「未知发布者」，SmartScreen 也可能拦截 —— 这是自签名证书的预期行为，
> 不是文件损坏。若要确认文件完整性，请核对 Release 附件里的 `SHA256SUMS.txt`，或用
> `Get-AuthenticodeSignature` 查看签名者。如需受信任的签名，可自行用 `signtool` 重签，
> 或改用未签名的 `zh-cn-OptiScaler_*` 版本。

{{BUILD_TARGET_NOTICE}}

## 上游信息 / upstream information

| 项目 | 值 |
| --- | --- |
| upstream-repository | optiscaler/OptiScaler |
| upstream-version | `{{UPSTREAM_DESCRIBE}}` |
| upstream-sha | `{{UPSTREAM_SHA}}` |
| build-date | {{BUILD_DATE}} |
| artifact | `{{ARCHIVE}}` |

upstream-sha: {{UPSTREAM_SHA}}
upstream-version: {{UPSTREAM_DESCRIBE}}

## 汉化覆盖率 / translation coverage

{{COVERAGE}}

这是「本版字典还能命中上游多少条可译字面量」的实测值。上游改动菜单措辞后，未跟进的
条目会退回英文，所以这个数字会随上游漂移；常规构建中掉 1–{{MAX_DROP}} 条或超过 {{MAX_DROP}} 条
均只发警告、继续发布（仅在跌破基线 {{MIN_RATIO}} 灾难熔断线时阻断发布）。

## 签名 / Signature

| 项目 | 值 |
| --- | --- |
| 证书 | 构建期自签名，`CN=OptiScaler-zhcn (community build)` |
| 用途 | Code Signing（`1.3.6.1.5.5.7.3.3`），Digital Signature |
| 有效期 | 2 年（自本次构建起算） |
| 私钥 | 仅存在于本次构建的 runner 上，构建结束即销毁 |

签名步骤在 `_build_zhcn_reusable.yml`（由 `build_zhcn_signed.yml` 调用）里用
`New-SelfSignedCertificate` 生成不可导出的临时证书（存放于 `Cert:\CurrentUser\My`），
直接通过 `/sha1` 调用 Windows SDK 自带的 `signtool.exe` 签名，并在 `finally` 中连同关联私钥一并删除（`-DeleteKey`）
（不导出 `.pfx`，不传递私钥密码）。最后用 `Get-AuthenticodeSignature` 与
`verify_signature.py` 断言签名确实存在（`Status` 不得为 `NotSigned`，`SignerCertificate`
不得为空且指纹与本次临时证书一致，`Status` 不得为 `HashMismatch` / `NotSupported`）。`NotTrusted` 是自签名证书在
未安装该证书的机器上的预期状态，不判为失败。

## 许可证 / License

本产物是 OptiScaler 的衍生作品，OptiScaler 以 GNU General Public License v3.0 发布，
因此本产物同样以 GPL-3.0 发布。按 GPL-3.0 第 6 条，本 Release 同时提供对应源码的**指针**：

* `SOURCE.md` —— 说明如何用下面的 commit 与补丁重建本包的确切源码树（含 9 个子模块的
  仓库地址与提交），并列出汉化补丁涉及的文件
* `overlay.patch` —— 从上游 commit 到本包构建所用源码树的完整 diff（`git diff --binary`），
  在上游 commit 的检出上 `git apply --binary` 即可复现
* `submodules.txt` —— 递归子模块在构建开始时记录的版本（`git submodule status --recursive` 原样输出）
* `submodule-shas.txt` —— 实际参与构建的每个子模块路径与提交，
  若与上游记录的版本不一致会标注 `(recorded …, checked out …)`
* `upstream-sha.txt` —— 构建时使用的上游 commit
* `SHA256SUMS.txt` —— `.7z` 压缩包与解压后 `OptiScaler.dll` 的 SHA256 校验值

之所以用指针而不是随包附带完整源码快照：本包的全部输入都是公开、不可变的 git 对象，
按 commit + 补丁即可准确重建对应源码树（临时自签名证书、编译器版本与未固定依赖可能影响产物字节）；而完整快照有 565 MB，其中约 500 MB 是两个 FidelityFX SDK
子模块里的预编译 DLL 与文档，它们并不参与编译。若将来某个 commit 变得不可达，会改回随包
附带完整快照。

本仓库自身的脚本与工作流同样以 GPL-3.0 发布。
许可证全文：<https://www.gnu.org/licenses/gpl-3.0.txt>

## 字体 / Font

内嵌的中文字体子集取自 Noto Sans SC Regular（SIL Open Font License 1.1），仅作为本汉化
补丁的一部分随附分发，用于显示中文菜单。许可证全文见包内的 `OFL-NotoSansSC.txt`，也可在
<https://github.com/LINKKDON/OptiScaler-zhcn/blob/main/tools_cn/OFL-NotoSansSC.txt> 查看。
如需替换，用别的 OFL 字体重新生成 `tools_cn/noto_cjk.ttf` 后构建即可。

## 已知限制

* 只覆盖游戏内主菜单与部分提示文案，overlay 与后端日志文案未翻译完整
* FPS overlay 使用自定义字体时中文可能缺字
* 这是覆盖补丁，必须先有上游官方包
