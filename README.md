# OptiScaler 简体中文汉化

给 [OptiScaler](https://github.com/optiscaler/OptiScaler) 的游戏内菜单加上简体中文的**社区汉化补丁**（Windows x64）。

> **非官方汉化，与上游作者无关，也不是 fork。**
> 本仓库只有汉化工具、工作流和文档，不含上游源码。每次构建时现拉上游、现注入汉化、现编译。

## 下载与安装

1. 先装好上游官方 OptiScaler。
2. 到 [Releases](../../releases) 下载最新的 `zh-cn-` 开头的 `.7z`。
3. 解压，用里面的 `OptiScaler.dll` 和 `OptiScaler.ini` 覆盖游戏目录里的同名文件（先备份，回退时换回）。

这是覆盖补丁，不能单独使用。`OptiScaler.ini` 的配置项与上游完全一致，只译了注释。

| tag 前缀 | 来自 | 签名 |
| --- | --- | --- |
| `zh-cn-OptiScaler_…` | `Build Chinese (Auto)`，每天检查上游，有新提交才构建 | 无 |
| `zh-cn-signed-OptiScaler_…` | `Build Chinese (Signed)`，手动触发 | 自签名 |

签名版用构建时临时生成的不可导出自签名证书（`CN=OptiScaler-zhcn (community build)`），私钥在签名后立即删除并随 runner 销毁。Windows 显示「未知发布者」是正常的；想确认文件完整性，核对 Release 附件中的 `SHA256SUMS.txt`（同时包含 `.7z` 压缩包与解压后 `OptiScaler.dll` 的 SHA256）即可。

## 汉化范围与已知限制

- **菜单**：翻译 `OptiScaler/menu/*.cpp` 的 UI 字面量，当前覆盖率 **77.3%**（1554 / 2010，上游 master `43c528c`；门禁基线 1554，见 `tools_cn/coverage-baseline.json`，分子与分母均已排除注释、`#if 0` 分支与不可计数字面量）。没跟上的显示英文。
- **运行时填入的内容**（`{}` / `%s` 处的后端名等）和用 `+` 拼接的串只能逐段翻译或保留英文。
- **ini 只译注释**，key、`[Section]`、取值不动。
- overlay 提示、后端日志不翻译；overlay 被换了字体时中文会显示方块。
- 构建旧 tag 时，措辞与 master 不同的条目保留英文。
- 只支持 `Release|x64`。

## 工作原理

```
optiscaler/OptiScaler（上游，GPL-3.0）
   │ 构建时 checkout 到 src/
   ▼
本仓库 tools_cn/：覆盖率护栏 → 注入汉化与字体 → 编译（CL=/utf-8）→ 产物校验 →（签名）→ 发布
```

上游源码不进本仓库。上游更新时重跑工作流即可，只有菜单文字或代码结构变了才需要改字典或工具。

## 上游更新了怎么办

| 防线 | 时机 | 拦什么 | 结果 |
| --- | --- | --- | --- |
| 每日检测 `upstream-watch.yml` | 每天 05:00 UTC，稀疏克隆约 5 MB，不编译 | 目录结构、覆盖率（少 1–20 条记为提醒、超过 20 条判失败）、字体锚点、缺字、ini | 开/更新 `upstream-drift` Issue，附 `todo.json`；恢复后自动关闭 |
| 覆盖率护栏 | 每次构建，注入前 | 命中数跌破基线 70%（灾难熔断） | 构建失败；普通改词（含掉超 20 条）只发警告并继续出包，未跟进文案暂以英文显示 |
| 注入后自检 | 注入后 | 锚点缺失/重复、合并代码落进注释或 `#if 0` | 构建失败 |
| 产物校验 | 编译后 | 乱码构建、注入被跳过（注入清单在 DLL 里命中不足 90%） | 构建失败 |
| 失败 Issue | 构建失败时 | — | 开/更新 `build-failure` Issue；下次成功发布后自动关闭 |

- 同一问题只有一个 Issue。正文每次刷新；上游 commit 或失败项变了才追加评论通知。
- 用 `upstream_ref` 构建旧 tag 时不碰 Issue，覆盖率用 `--report-only` 只报告不拦截，Summary 和 Release 说明里的基线标注为「对照 master，仅供参考」。

### 跟进步骤

1. **看 Issue**：哪项失败、日志尾部、漂移报告都在里面。
2. **补译文**：下载那次运行的 artifact（`upstream-watch` 或 `diagnostics-*`），打开 `todo.json`，把译好的条目追加到 `tools_cn/dict_v10.json` 末尾，没译的删掉。漂移报告的「疑似被上游改写」一节有旧译文对照，多数可改改沿用。
3. **本地验证**（稀疏克隆就够）：

   ```powershell
   git clone --depth 1 --filter=blob:none --sparse https://github.com/optiscaler/OptiScaler.git up
   git -C up sparse-checkout set OptiScaler/menu
   python tools_cn/localize.py --check-dict --tools tools_cn
   python tools_cn/localize.py --repo up --tools tools_cn --coverage --baseline tools_cn/coverage-baseline.json --drift-report drift.md --todo-json todo.json
   python tools_cn/build_font.py --check --repo up
   ```

   报缺字就重新生成字体子集（见[本地构建](#本地构建)）一起提交。
4. **重录基线**：确认覆盖率变化来自上游后，更新 `tools_cn/coverage-baseline.json`（`upstream_sha`、`translated`、`total`、`recorded_at`、`note`），commit message 写明原因。
5. **推送**：CI 通过后等下一次 Auto 构建或手动触发；成功后相关 Issue 自动关闭。

报 `anchor ... not found` 说明上游改了 `menu_common.cpp` 的字体加载代码：改 `localize.py` 里的 `FONT_*` 锚点，并同步夹具 `tools_cn/selftests/menu_common_fixture.cpp`。

### 字典怎么写

`dict_v10.json` 的 key 是上游英文原文（C 转义解码后），value 是译文。

- **整句 key**：相邻字面量（`"a\n" "b\n" "c"`）可以写成拼起来的整句。注入时第一段换成整句译文，其余段换成 `""`，行数不变；整句优先于片段。
- **格式符**原样保留、数量一致。原文会被当作格式串时（如 `ShowTooltip` 内部是 `ImGui::Text(tip)`），译文里的 `%` 写成 `%%`。`100% is` 这类百分号后接单词的写法不算格式符。
- **用词**：称呼用「你」，tracking 译「跟踪」。
- 失效 key 不删（旧 tag 还用得上）；字体名、配置键、文件名不翻译。
- 新条目追加到末尾，不调整已有顺序；改已有译文时在 commit message 里说明。

## 工作流

| 工作流 | 触发 | 作用 |
| --- | --- | --- |
| Upstream watch | 每天 05:00 UTC / 手动 | 轻量检测，维护 `upstream-drift` Issue |
| Build Chinese (Auto) | 每天 06:00 UTC / 手动 | 上游有新提交就编译并发布未签名版 |
| Build Chinese (Signed) | 手动 | 同上，外加自签名 |
| Build Chinese (Reusable) | 由以上两者调用 | 统一的构建、校验、可选签名与发布流程（`_build_zhcn_reusable.yml`） |
| CI | push / PR | 离线自检：语法、自测、字典与 ini 校验、YAML、TAB/BOM/CRLF |

两个构建工作流的手动输入：`upstream_ref` 留空构建 master，填 tag（如 `v0.9.4`）构建旧版本；`force` 强制重建已发布过的 commit。注意 `v10.0.0-pre1` 是版本号，不是 tag。

## 本地构建

依赖：Windows x64、VS 2022（C++ 桌面开发）、Python 3.10+ 与 `fonttools`、7-Zip。字体子集 `tools_cn/noto_cjk.ttf`（Noto Sans SC Regular，SIL OFL 1.1）已随仓库提交。

```powershell
git clone --depth 1 --recurse-submodules https://github.com/optiscaler/OptiScaler.git src
python tools_cn/build_font.py --out src/OptiScaler/menu/font
python tools_cn/localize.py --repo src --tools tools_cn --manifest dist/injected-strings.json
python tools_cn/localize_ini.py --ini src/OptiScaler.ini --dict tools_cn/dict_ini.json --out src/OptiScaler.ini --report
$env:CL = "/utf-8"   # 必须加，否则中文按 ANSI 代码页编成乱码
msbuild src/OptiScaler.sln /m /p:Configuration=Release /verbosity:minimal
python tools_cn/verify_binary.py --dll src/x64/Release/a/OptiScaler.dll --expect-from dist/injected-strings.json
```

注入是幂等的，重复运行不会叠加。字典新增了子集里没有的字时，重新生成子集（源字体用 Noto Sans SC Regular 静态 TTF：取 <https://github.com/google/fonts> 的 `ofl/notosanssc/NotoSansSC[wght].ttf`，用 `fontTools.varLib.instancer` 固定 `wght=400` 导出即可）：

```powershell
python tools_cn/build_font.py --source NotoSansSC-Regular.ttf --ttf-out tools_cn/noto_cjk.ttf
```

## 工具与自检

```powershell
python tools_cn/localize.py --check-dict --tools tools_cn                  # 字典校验
python tools_cn/build_font.py --check [--repo src]                          # 字体是否缺字
python tools_cn/localize.py --repo src --tools tools_cn --coverage --baseline tools_cn/coverage-baseline.json [--report-only]
python tools_cn/localize.py --repo src --tools tools_cn --drift-report drift.md --todo-json todo.json
python tools_cn/localize.py --repo src --tools tools_cn --dry-run           # 注入演练
python tools_cn/localize.py --repo src --tools tools_cn --verify            # 已注入源码是否完整
python tools_cn/localize_ini.py --ini <OptiScaler.ini> --report             # ini 未译注释
python tools_cn/selftests/run_units_selftest.py                             # 自测，CI 都会跑
python tools_cn/selftests/run_drift_selftest.py
python tools_cn/selftests/run_issue_selftest.py
python tools_cn/build_font.py --selftest
```

## 目录结构

```
.github/workflows/   upstream-watch / build_zhcn / build_zhcn_signed / ci-check
.github/release-notes-*.md   Release 说明模板
tools_cn/
  localize.py        菜单注入；--coverage / --drift-report / --manifest / --verify
  build_font.py      字体子集化 → CJK_Compressed.h
  localize_ini.py    ini 注释翻译
  verify_binary.py   DLL 内中文校验
  verify_signature.py  签名校验
  report_issue.py    维护自动 Issue
  render_notes.py    填充 Release 说明
  dict_v10.json      菜单字典
  dict_ini.json      ini 注释字典
  coverage-baseline.json  覆盖率基线
  noto_cjk.ttf       字体子集（Noto Sans SC Regular，SIL OFL 1.1）
  OFL-NotoSansSC.txt 字体子集的许可证
  selftests/         自测与夹具
```

## 许可证

本仓库的脚本、工作流与文档以 **GPL-3.0** 发布，见 [LICENSE](LICENSE)。

OptiScaler 版权归上游作者所有，本仓库产出的 `OptiScaler.dll` 是其衍生作品，同样以 GPL-3.0 发布。按 GPL-3.0 第 6 条，每个 Release 附带对应源码指针：`SOURCE.md`（上游地址、构建 commit、子模块及复现步骤）、`overlay.patch`（汉化补丁）、`submodules.txt`、`submodule-shas.txt`、`upstream-sha.txt` 与校验清单 `SHA256SUMS.txt`。本仓库不主张对上游作品的任何额外权利。

## 字体许可

DLL 内嵌的中文字体子集来自 **Noto Sans SC Regular**（SIL Open Font License 1.1），仅作为补丁的一部分随附分发。仓库只保存 1011 码位的子集（`tools_cn/noto_cjk.ttf`，与 `dict_v10.json` 实际用字一致），不保存原始字体；许可证全文见 `tools_cn/OFL-NotoSansSC.txt`。要换别的 OFL 字体（如思源黑体）重新构建：

```powershell
python tools_cn/build_font.py --source SourceHanSansSC-Regular.otf --ttf-out tools_cn/noto_cjk.ttf
```

## 相关

- 上游：<https://github.com/optiscaler/OptiScaler>
- 从旧 fork 迁移：[MIGRATION.md](MIGRATION.md)
