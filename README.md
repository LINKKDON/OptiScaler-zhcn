# OptiScaler 简体中文汉化

给 [OptiScaler](https://github.com/optiscaler/OptiScaler) 的游戏内菜单加上简体中文的**社区汉化补丁**（Windows x64）。

> **非官方汉化，与 OptiScaler 上游作者无关，也不是 fork。**
> 本仓库不含上游源码，只有汉化工具、GitHub Actions 工作流和文档。每次构建时现拉上游源码、现注入汉化、现编译。

- [下载与安装](#下载与安装)
- [汉化范围与已知限制](#汉化范围与已知限制)
- [工作原理](#工作原理)
- [上游更新了怎么办](#上游更新了怎么办)
- [工作流](#工作流)
- [本地构建](#本地构建)
- [工具与自检](#工具与自检)
- [目录结构](#目录结构)
- [设计取舍](#设计取舍)
- [许可证](#许可证) · [字体许可](#字体许可)

---

## 下载与安装

1. 先装好上游官方 OptiScaler（把官方包解压到游戏目录）。
2. 到 [Releases](../../releases) 下载最新的 `zh-cn-` 开头的 `.7z`。
3. 解压，用里面的两个文件覆盖游戏目录里的同名文件。覆盖前先备份，想回退时换回来即可。

| 文件 | 说明 |
| --- | --- |
| `OptiScaler.dll` | 汉化后重新编译的主文件，内嵌中文字体子集，运行时合并进菜单字体 |
| `OptiScaler.ini` | 配置文件。**配置项与上游完全一致**，只有注释译成了中文 |

这是**覆盖补丁**，不是完整安装包，不能单独使用。

### 两种 Release

| tag 前缀 | 来自 | 区别 |
| --- | --- | --- |
| `zh-cn-OptiScaler_…` | `Build Chinese (Auto)`：每天检查上游，有新提交才构建 | 未签名 |
| `zh-cn-signed-OptiScaler_…` | `Build Chinese (Signed)`：手动触发 | 自签名 |

两个前缀刻意不重叠，签名版发布后，未签名工作流不会误以为同一个上游 commit 已经发过而跳过。

**关于签名版**：证书是构建时临时生成的自签名证书（`CN=OptiScaler-zhcn (community build)`，有效期 2 年），私钥只存在于当次构建的 runner 上，构建结束即销毁。Windows 会显示「未知发布者」，SmartScreen 也可能拦一下，这是自签名证书的正常表现，不是文件损坏。想确认文件出自本仓库：核对 Release 页面的 SHA256，或运行 `Get-AuthenticodeSignature .\OptiScaler.dll` 看签名者。

每个 Release 还附带 GPL-3.0 要求的对应源码指针，见[许可证](#许可证)。

---

## 汉化范围与已知限制

- **菜单**：翻译 `OptiScaler/menu/*.cpp` 里的 UI 字面量。当前覆盖率 **71.6%**（1393 / 1946，上游 master `c8603e5`）。上游新增的文字要等字典跟上，没跟上的显示英文。
- **运行时填进去的内容译不了**：格式串本身可以翻译（如 `std::format("{} Doesn't support more than {}x", ...)`），但 `{}` / `%s` 处运行时填入的内容（FG 后端名、自定义 DLSSG 名等）仍是英文；用 `+` 在运行时拼起来的串只能逐段翻译。
- **`OptiScaler.ini` 只译注释**：key、`[Section]`、取值一律不动。注释字典覆盖上游全部 909 条注释（696 个唯一 key）。这是另一套统计口径，和菜单的 71.6% 不能相加或换算。
- **overlay 提示、后端日志**没有翻译。
- **FPS overlay 缺字**：游戏或用户给 overlay 换了字体时，中文不在那个字体里，会显示方块。内置字体子集只保证本补丁自己创建的字体 atlas 里有字。
- **构建历史 tag 时汉化不完整**：字典按 master 的措辞维护，旧版本里措辞不同的条目保留英文。Release 说明会自动加一段提示。
- 只支持 Windows x64（`Release|x64`）。

---

## 工作原理

```
optiscaler/OptiScaler   上游，GPL-3.0，构建输入
        │  构建时 checkout 到 src/（含约 1.49 GB 子模块）
        ▼
LINKKDON/OptiScaler-zhcn  本仓库：tools_cn/ + .github/ + 文档
        │  注入汉化 → 编译 → 校验 →（签名）→ 打包
        ▼
Release：OptiScaler.dll + OptiScaler.ini，外加源码指针与汉化补丁
```

上游源码**不进**本仓库，汉化在构建期注入。上游更新时不需要同步任何源码，重新跑一次工作流即可；只有菜单文字或代码结构变了，才需要改字典或工具。

一次构建依次做这些事：

1. **拉上游**：`optiscaler/OptiScaler`，默认 `master`，带子模块。
2. **生成字体头**：`build_font.py` 按字典和菜单源码里出现的字符，从 `tools_cn/msyh_cjk.ttf` 再做一次子集化，stb 压缩成 `CJK_Compressed.h`（约 513 KB）。
3. **覆盖率护栏**（注入前）：字典还能命中多少上游字面量，跟基线比，掉太多就停。同时生成漂移报告和待翻译草稿 `todo.json`。
4. **注入**：`localize.py` 替换菜单字面量，在 `menu_common.cpp` 的两个锚点处插入字体 include 和合并代码，然后从磁盘读回自检；顺带写出本次注入的中文清单 `injected-strings.json`。
5. **ini 注释**：`localize_ini.py` 翻译注释并 `--check`。
6. **编译**：`msbuild`，`CL=/utf-8`（上游工程没有 `/utf-8`，不加的话中文会按 ANSI 代码页编成乱码）。
7. **产物校验**：`--verify` 再确认一次源码状态；`verify_binary.py` 拿注入清单去 DLL 里找 UTF-8 字节，命中率不低于 90% 才算通过。
8. **签名**（仅签名版）：自签名，然后用 `Get-AuthenticodeSignature` 和 `verify_signature.py` 两道检查。
9. **发布**：打包、写源码指针、生成 Release 说明、发布 Release。
10. **失败跟踪**：失败时上传诊断 artifact，并打开或更新失败 Issue；下次成功发布后自动关闭。

---

## 上游更新了怎么办

上游大改时，问题会被下面几道防线挡住，并自动生成一份待办清单。正常情况下维护者只需要补译文。

| 防线 | 什么时候跑 | 发现什么 | 发现后 |
| --- | --- | --- | --- |
| 每日检测 `upstream-watch.yml` | 每天 05:00 UTC，Ubuntu，只稀疏克隆菜单源码（约 5 MB），不编译 | 目录结构变了、覆盖率掉了、字体锚点没了、字体缺字、ini 对不上 | 打开或更新 Issue（标签 `upstream-drift`），附 `todo.json`；全部恢复后自动关闭 |
| 覆盖率护栏 | 每次构建，注入前 | translated 比基线少超过 20 条 | 构建失败 |
| 注入后自检 | 注入后 | 锚点缺失或重复、合并代码落进注释或 `#if 0` | 构建失败 |
| 产物校验 | 编译后 | 乱码构建、注入被跳过 | 构建失败 |
| 失败 Issue | 构建失败时 | — | 打开或更新 Issue（标签 `build-failure`），附诊断 artifact；下次成功发布后自动关闭 |

同一个问题只会有一个 Issue。正文每次都会刷新（编辑正文不发通知），只有下面这些变化才追加评论、让订阅者收到通知：

- `build-failure`：失败时的上游 commit 变了。同一个 commit 上换了失败步骤，只更新正文。
- `upstream-drift`：失败的检查项或已译条数变了。上游有新提交但结果不变，只更新正文。

构建旧 tag（`upstream_ref`）时不碰这些 Issue。

### 跟进步骤

1. **看 Issue**：表格里写着哪一项失败，下面附日志尾部和漂移报告。
2. **补译文**：下载那次运行的 artifact（每日检测叫 `upstream-watch`，构建失败叫 `diagnostics-*`），打开 `todo.json`。key 已经填好，值留空。翻译后把填好的条目追加到 `tools_cn/dict_v10.json` 末尾，没填的删掉（空值过不了 `--check-dict`）。漂移报告里「疑似被上游改写」那一节给出了旧译文和新原文的对照，多数可以改改沿用。
3. **本地验证**：不用拉完整上游，稀疏克隆就够：

   ```powershell
   git clone --depth 1 --filter=blob:none --sparse https://github.com/optiscaler/OptiScaler.git up
   git -C up sparse-checkout set OptiScaler/menu
   python tools_cn/localize.py --check-dict --tools tools_cn
   python tools_cn/localize.py --repo up --tools tools_cn --coverage --baseline tools_cn/coverage-baseline.json --drift-report drift.md --todo-json todo.json
   python tools_cn/localize.py --repo up --tools tools_cn --dry-run
   python tools_cn/build_font.py --check --repo up
   ```

   `build_font.py --check` 报缺字时，重新生成字体子集（见[本地构建](#本地构建)）并一起提交。
4. **重录基线**：确认覆盖率的变化是上游造成的，就更新 `tools_cn/coverage-baseline.json`：新的 `upstream_sha`、`translated`、`total`、`recorded_at`，`note` 写清原因。commit message 里也要说明。
5. **推送**：push 会触发 CI；之后等下一次 Auto 构建，或手动触发签名构建。构建成功后，失败 Issue 自动关闭；每日检测下次全部通过后，它的 Issue 也会关闭。

**字体锚点失效**（`inject` 失败、报 `anchor ... not found`）说明上游改了 `menu_common.cpp` 的字体加载代码。这时要改 `localize.py` 里的 `FONT_INCLUDE_ANCHOR`、`FONT_BLOCK_ANCHOR` 或 `FONT_MERGE_BLOCK`，并同步更新夹具 `tools_cn/selftests/menu_common_fixture.cpp`，否则锚点漂移自测会失败。

### 字典怎么写

`tools_cn/dict_v10.json` 是一个 JSON 对象：key 是上游源码里的英文原文（C 转义解码后的值），value 是译文。

- **整句 key**：上游常把一句话拆成几行相邻字面量（`"a\n" "b\n" "c"`，C++ 会把它们拼成一个字符串）。key 可以直接写拼起来的整句。注入时先按整句替换：第一段换成整句译文，其余段换成 `""`，行数不变；剩下的字面量再逐段替换。漂移报告和 `todo.json` 里的未翻译条目已经按整句列出。
- **格式符**：`%s`、`%d`、`%.1f`、`{}` 等要原样保留，数量和顺序与原文一致。原文会被当作格式串使用时（例如 `ShowTooltip` 内部调用 `ImGui::Text(tip)`），译文里的字面 `%` 要写成 `%%`。
- **失效 key 不删**：上游改掉的旧原文留着，构建旧 tag 时还用得上。
- **字体名、配置键、文件名不要翻译**：`todo.json` 只做了粗过滤，`Segoe UI`、`Consolas` 这类字体名可能混在里面，直接删掉即可。
- **只追加，不改动已有条目的顺序**，方便审查 diff。
- 大小写不同的近重复 key（`ON` / `On` 这类）对应不同上下文，`--check-dict` 只报警告；加 `--strict-case-dup` 可改成报错。

### 覆盖率护栏

构建在**注入之前**运行：

```
python self/tools_cn/localize.py --repo src --tools self/tools_cn --coverage \
  --coverage-json dist/coverage.json --baseline self/tools_cn/coverage-baseline.json \
  --drift-report dist/drift-report.md --todo-json dist/todo.json
```

输出一行 `coverage: translated=1393 total=1946 percent=71.6 baseline=1393 delta=0 ...`，再按 `delta`（translated − 基线）判定：

| `delta` | 结果 |
| --- | --- |
| `>= 0` | 通过 |
| `-20 <= delta < 0` | `::warning::`，构建继续（每日检测会把它记进 Issue） |
| `delta < -20` | `::error::`，构建失败 |

- 覆盖率百分比下降但 `delta >= 0`，说明上游新增了未翻译的文字，只发警告。
- 填了 `upstream_ref` 构建旧 tag 时只报告、不拦截：基线跟着 master 记录，旧 tag 本来就低于它。
- 一条整句 key 按它覆盖的段数计数，所以把片段 key 合并成整句 key 不会改变 `translated`。
- **必须在注入前测**：注入后源码里的英文 key 已经换成中文，再数命中率就不成立了。
- 基线是「不许悄悄倒退」的锚，不是「必须持平」的锁。上游删掉文字导致 `translated` 变小是正常的，人工确认后重录即可。

数字会写进 Step Summary 和 Release 说明的「汉化覆盖率」一节，漂移报告也附在 Step Summary 里。

---

## 工作流

| 工作流 | 触发 | 作用 |
| --- | --- | --- |
| `upstream-watch.yml`（Upstream watch） | 每天 05:00 UTC；可手动 | 轻量检测，结果同步到 `upstream-drift` Issue。不编译、不发布 |
| `build_zhcn.yml`（Build Chinese (Auto)） | 每天 06:00 UTC；可手动 | 上游有新提交就编译、发布未签名 Release；已发过就跳过 |
| `build_zhcn_signed.yml`（Build Chinese (Signed)） | 仅手动 | 同上，外加自签名 |
| `ci-check.yml`（CI） | 本仓库 push / PR | 离线自检：语法、各项自测、字典和 ini 校验、基线格式、YAML、无 TAB/BOM/CRLF。不拉上游，几十秒跑完 |

### 手动触发的两个输入

两个构建工作流都有：

| 输入 | 留空 | 填值 |
| --- | --- | --- |
| `upstream_ref` | 构建 `master` 最新提交（夜间测试版） | 构建指定的上游 tag，如 `v0.9.4` |
| `force` | 这个上游 commit 已经发过 Release 就跳过 | 强制重建 |

- `upstream_ref` 留空时，版本号从上游 `resource.h` 的四个宏读出，跟着上游走（现在是 `v10.0.0-pre1`）。填了 tag 就直接用 tag 名。
- **`v10.0.0-pre1` 不是 tag**，只是 master 上宏拼出来的版本号。上游的 tag 是 `v0.9.4`、`v0.9.3` 这类。填错会在第一步就失败并给出提示，不会等到 checkout。

### 自动维护的 Issue

| 标签 | 标题 | 谁维护 |
| --- | --- | --- |
| `upstream-drift` | 上游变化需要跟进汉化（每日检测） | `upstream-watch.yml` |
| `build-failure` | 构建失败：Build Chinese (Auto) | `build_zhcn.yml` |
| `build-failure` | 构建失败：Build Chinese (Signed) | `build_zhcn_signed.yml` |

标签不存在时会自动创建。逻辑在 `tools_cn/report_issue.py`，按「标签 + 标题」找到唯一一个 open 的 Issue。

### 权限与费用

- **不需要任何 secret**。只用默认的 `GITHUB_TOKEN`：`contents: write` 用于发布 Release，`issues: write` 用于维护上面的 Issue。
- 公开仓库使用标准 GitHub 托管 runner 不计费。仓库改成私有、或者改用 larger runner，就会开始按分钟收费。
- 公开仓库 60 天没有任何活动，GitHub 会自动停用定时工作流，停用前会发邮件。收到后在 Actions 页面重新启用即可。

---

## 本地构建

### 依赖

- Windows 10/11 x64
- Visual Studio 2022，「使用 C++ 的桌面开发」工作负载（MSVC v143 + Windows SDK）
- Python 3.10+，`pip install fonttools`
- 7-Zip（`7z` 在 `PATH` 里）
- 字体：`tools_cn/msyh_cjk.ttf` 已随仓库提交（592 KB，984 码位），不需要另外准备

### 步骤

```powershell
# 1) 取上游源码
git clone --depth 1 --recurse-submodules https://github.com/optiscaler/OptiScaler.git src

# 2) 生成内嵌字体头 -> src/OptiScaler/menu/font/CJK_Compressed.h
python tools_cn/build_font.py --out src/OptiScaler/menu/font

# 3) 注入汉化字面量与字体合并代码，并写出注入清单
python tools_cn/localize.py --repo src --tools tools_cn --manifest dist/injected-strings.json

# 4) 汉化 ini 注释
python tools_cn/localize_ini.py --ini src/OptiScaler.ini --dict tools_cn/dict_ini.json --out src/OptiScaler.ini --report

# 5) 编译（/utf-8 必须加）
$env:CL = "/utf-8"
msbuild src/OptiScaler.sln /m /p:Configuration=Release /verbosity:minimal

# 6) 校验产物
python tools_cn/verify_binary.py --dll src/x64/Release/a/OptiScaler.dll --expect-from dist/injected-strings.json

# 7) 打包
7z a OptiScaler-zhcn_local.7z .\src\x64\Release\a\OptiScaler.dll .\src\x64\Release\a\OptiScaler.ini
```

`localize.py` 和 `localize_ini.py` 都是幂等的：重复运行不会叠加改动，第二次 `Total keys translated` 为 0。

**字体**：`build_font.py` 按三级顺序找字体源：`tools_cn/msyh_cjk.ttf` → `C:\Windows\Fonts\msyh.ttc` → 报错并提示怎么生成。CI 走的是第一级，因为 `windows-latest` 不保证装有微软雅黑，所以**不要把 `tools_cn/msyh_cjk.ttf` 加进 `.gitignore`**。字典新增了子集里没有的字（`build_font.py --check` 会报缺字），或者想换字体时，重新生成子集：

```powershell
python tools_cn/build_font.py --source C:\Windows\Fonts\msyh.ttc --ttf-out tools_cn/msyh_cjk.ttf
```

---

## 工具与自检

```powershell
# 字典与字体
python tools_cn/localize.py --check-dict --tools tools_cn          # 字典格式与内容校验
python tools_cn/build_font.py --check [--repo src]                  # 字体子集是否覆盖全部所需字符
python tools_cn/build_font.py --selftest                            # stb 压缩/解压往返

# 对一份上游源码（只读）
python tools_cn/localize.py --repo src --tools tools_cn --coverage --baseline tools_cn/coverage-baseline.json
python tools_cn/localize.py --repo src --tools tools_cn --drift-report drift.md --todo-json todo.json
python tools_cn/localize.py --repo src --tools tools_cn --dry-run   # 注入演练，不改文件
python tools_cn/localize.py --repo src --tools tools_cn --verify    # 已注入的源码是否完整

# 产物
python tools_cn/verify_binary.py --dll <OptiScaler.dll> --expect-from <injected-strings.json>
python tools_cn/verify_signature.py --pe <OptiScaler.dll> --expect-subject "CN=OptiScaler-zhcn (community build)"

# ini
python tools_cn/localize_ini.py --ini <上游 OptiScaler.ini> --report     # 还有多少注释未译
python tools_cn/localize_ini.py --ini <上游 OptiScaler.ini> --lint-dict  # 字典里有没有多余或过期的键

# 自测（CI 都会跑）
python tools_cn/selftests/run_drift_selftest.py   # 字体锚点漂移，11 例
python tools_cn/selftests/run_units_selftest.py   # 整句 key、覆盖率口径、漂移报告、注入清单
python tools_cn/selftests/run_issue_selftest.py   # Issue 开/更新/关闭逻辑（不联网）
```

`localize_ini.py --lint-dict` 要求字典里的每个键都出现在传入的 ini 里，所以不进 CI（仓库里只有 20 行的样本 ini），是发布前的手工命令。

---

## 目录结构

```
.github/
  workflows/
    upstream-watch.yml       每日轻量检测 + upstream-drift Issue
    build_zhcn.yml           未签名构建 + 发布
    build_zhcn_signed.yml    签名构建 + 发布
    ci-check.yml             本仓库离线自检
  release-notes-auto.md      Release 说明模板（未签名版）
  release-notes-signed.md    Release 说明模板（签名版）
tools_cn/
  localize.py              菜单字面量替换、字体合并代码注入；--verify / --coverage / --drift-report / --manifest
  build_font.py            字体子集化 → stb 压缩 → CJK_Compressed.h
  localize_ini.py          只翻译 OptiScaler.ini 的注释
  verify_binary.py         产物校验：DLL 里是否有注入的 UTF-8 中文
  verify_signature.py      产物校验：PE 安全目录与签名者
  report_issue.py          打开 / 更新 / 关闭自动维护的 Issue
  render_notes.py          用环境变量填充 Release 说明模板
  dict_v10.json            菜单字典（1604 条，可含整句 key）
  dict_ini.json            ini 注释字典
  coverage-baseline.json   覆盖率基线（上游 SHA + translated/total + note）
  msyh_cjk.ttf             字体子集（592 KB，984 码位）
  sample_OptiScaler.ini    CI 用的小样本
  selftests/
    menu_common_fixture.cpp  锚点漂移自测用的最小夹具
    run_drift_selftest.py    11 例：完好、幂等、漂移、半注入、--verify、重缩进、死代码锚点
    run_units_selftest.py    整句 key、覆盖率口径、漂移报告、注入清单
    run_issue_selftest.py    Issue 维护逻辑
MIGRATION.md               从旧 fork 迁过来的原因与过程
```

---

## 设计取舍

- **为什么没有 push 触发构建**：改文档、改字典不该触发一次完整编译。Auto 构建每天比对上游 commit，已经发过的直接跳过。跳过判定读的是已有 Release 说明里的 `upstream-sha:` 一行（通过 `gh api .../releases` 取回，因为 `gh release list` 不返回正文）。
- **为什么不缓存子模块**：上游子模块合计约 1.49 GB（`intel/xess` ≈660 MB、`FidelityFX-SDK` ≈554 MB、`nvapi` ≈120 MB、`Vulkan-Headers` ≈92 MB）。缓存 `src/.git/modules` 看起来能省掉这部分，但 `actions/checkout` 发现目标目录有 `.git` 却没有可用的 `remote.origin.url` 时会清空目录，恢复的缓存随即被删；按 `run_id` 生成的 key 又永远命不中。真要缓存得改成 `submodules: false` 加手动 `git submodule update`，会引入只能在真实 runner 上验证的新失败点，暂时不做。
- **为什么每日检测单独一个工作流**：它只需要菜单源码，稀疏克隆约 5 MB，在 Ubuntu 上几十秒跑完，可以每天跑。把它塞进构建工作流，就得先拉 1.49 GB。
- **产物校验为什么用清单而不是固定句子**：固定句子一旦被上游删掉，校验会在编译完之后误报失败。清单跟着本次实际注入的内容走。实测 2026-12-14 的 Release：1170 条探测串命中 1168 条，漏掉的两条是被链接器裁掉的函数里的格式串；乱码构建命中 0 条。少于 9 字节（三个汉字）的串不参与统计，太短的字节序列可能在 30 MB 的 DLL 里碰巧出现。
- **`GH_REPO` 为什么到处都设**：工作目录里同时有 `self/`（本仓库）和 `src/`（上游）两个 git 仓库，`gh` 会猜错。删旧 tag 一律用 `gh release delete <tag> --yes --cleanup-tag`，不用 git 侧命令。
- **签名的几个细节**：
  - PFX 只存在于当次 runner 的 `dist/`，签完立即删除；密码通过 `$GITHUB_OUTPUT` 在步骤之间传递，不写文件。
  - 不加时间戳（`/tr`）：自签名证书加时间戳没有收益，还要联网。
  - `Get-AuthenticodeSignature` 的 `NotTrusted` / `UnknownError` 是自签名的正常状态，放行；`NotSigned`、`HashMismatch`、`NotSupported` 或没有签名者判失败。
  - 另用 `verify_signature.py` 直接解析 PE 安全目录，确认证书表存在、结构合法、含有我们的 subject。它不依赖 Windows 信任库，所以能在 Ubuntu 的 CI 里用合成文件自测。
  - 早先用 SignPath，需要 API token 和后台的 trusted-build 绑定，本仓库都没有，签名工作流因此每次失败，后来改成现在的方案。
- **换行符**：`.gitattributes` 设了 `* text=auto eol=lf`，二进制扩展名标 `binary`。CI 最后一步还会扫描 TAB、BOM 和 CRLF，那一步才是真正的防线。

---

## 许可证

### 本仓库

脚本、工作流与文档以 **GNU General Public License v3.0** 发布，与上游一致。全文见 [LICENSE](LICENSE) 或 <https://www.gnu.org/licenses/gpl-3.0.txt>。

### 产物

OptiScaler 以 GPL-3.0 发布，**版权归上游作者所有**。本仓库产出的 `OptiScaler.dll` 是上游源码的衍生作品，同样以 GPL-3.0 发布。

按 GPL-3.0 第 6 条，每个 Release 都附上对应源码的指针与汉化补丁：

- `SOURCE.md`：上游仓库地址、构建所用 commit、9 个递归子模块各自的仓库地址与 pinned commit，以及从零复现的步骤
- `overlay.patch`：构建期注入的汉化补丁（`git diff --binary <upstream-sha> <overlay-commit>`），在上游 commit 上 `git apply --binary` 即可得到编译所用的源码
- `submodules.txt`：构建开始时 `git submodule status --recursive` 的原样输出
- `submodule-shas.txt`：实际参与构建的每个子模块路径与提交；与上游记录不一致时标注 `(recorded …, checked out …)`
- `upstream-sha.txt`：构建所用的上游 commit

**为什么是指针而不是源码快照**：早期附过一个 `corresponding-source.zip`，实测 565 MB，其中约 500 MB 是 `xess/bin/*.dll`、FidelityFX SDK 的 `signedbin/*.dll` 和两个 `docs/` 目录，全是预编译二进制和文档，不参与编译。上游仓库公开、commit 内容寻址，任何人都能按 `SOURCE.md` 取到同一份源码，所以改用指针加补丁：体积从 565 MB 降到几 KB，合规性不变。如果哪天上游删除或强推掉了那个 commit，构建会改回附完整快照。

本仓库只提供汉化补丁，**不主张对上游作品的任何额外权利**。

---

## 字体许可

内嵌进 `OptiScaler.dll` 的中文字体子集来自 **Microsoft YaHei（微软雅黑）**，仅作为本补丁的一部分随附分发，用于显示中文菜单。

- 仓库里只保存 984 码位的子集（`tools_cn/msyh_cjk.ttf`，约 592 KB），**不保存**原始的 `msyh.ttc`（29905 码位，其内嵌许可不随文件转移）。
- 编译时把子集再做一次子集化、stb 压缩后放进 `CJK_Compressed.h`（约 513 KB），所以 Release 分发的是补丁产物，不是可用的字体文件。
- 子集的 name 表仍指向微软雅黑（`OS/2 fsType = 0x0008`，允许可编辑嵌入）。如果你所在地区对随附分发有额外限制，请换成开源字体（推荐**思源黑体 / Noto Sans CJK**，SIL OFL）后重新构建：

  ```powershell
  python tools_cn/build_font.py --source C:\path\to\SourceHanSans.ttc --ttf-out tools_cn/msyh_cjk.ttf
  ```

---

## 相关

- 上游项目：<https://github.com/optiscaler/OptiScaler>
- 从旧 fork 迁移的说明：[MIGRATION.md](MIGRATION.md)
- GPL-3.0 全文：<https://www.gnu.org/licenses/gpl-3.0.txt>
