# 知识库操作手册（递归改进版）

> 读者：下一次来改这个知识库的人，或者 agent 自己。
> 目标：读完能独立跑完一轮「发现问题 → 补内容 → 过门禁 → 重建索引 → 复测 → 记录」，
> 并且知道什么时候该改这本手册本身。
> 版本与改动见文末「手册变更记录」。本文件以 `_` 开头，不参与检索。

## 1. 两套语料，两条入库路径

| | `~/ctf-kb`（宿主语料） | `pi-kernel/kb/`（本项目语料） |
|---|---|---|
| 定位 | 6.2 GB 的大语料：上游仓库 + 技法卡 + run DIGEST | 随仓库发货的小语料：方法层 + 案例层 |
| 版本控制 | **没有 git**，靠 `INDEX.md` / `KNOWLEDGE_INDEX.txt` / `_commits.tsv` / 扫描报告留痕 | git 仓库，随 Worker 镜像和 CI 走 |
| 内容单位 | `<run>/DIGEST.md`、`cards/*.yaml`、上游仓库 | `method/<域>/*.md`（5 节）、`challenge/<域>/*.md`（4 节） |
| 谁写 | 从 run 证据手写（DIGEST + 卡片） | `kb-capture.py` / `import-writeups.py` 生成草稿，人工补「为什么」 |
| 脱敏 | flag/token/cookie/账号/UUID/容器地址一律占位或删除 | 同上，且**不写宿主绝对路径**（`/home/<user>`） |
| 门禁 | `scan_injection.py scan` + `sign`（每题必过） | 人工 review + 脚本（YAML/fence/grep） |
| 索引 | `pi-kernel/rag/install.sh` 的 `ctf-kb` 语料 | 同一脚本的 `project-kb` 语料 |
| 可见范围 | 只在这台机器 | 随镜像进入每个 Worker |

两条路径**不要混**：ctf-kb 的卡片 id（`t001`、`r103`、`c016`…）在 project-kb 里只是文本引用，
不是可点的本地链接；project-kb 的方法笔记也不要整段抄进 ctf-kb，方法层和卡片层各自成立。

### 1.1 ctf-kb 入库流程（无 git，改动不可撤销）

1. 建目录：`~/ctf-kb/misc/<run 或主题>/`，写 `DIGEST.md`（按 `misc/ctf2/RUN-0033.md`
   的 8 节格式）与 `cards/*.yaml`（字段：`id/name/domain/signal/signal_en/distinguish/
   steps/traps/tools/keywords/confidence/review_status/reviewed_at/review_notes`）。
2. 校验 YAML：`python3 -c 'import yaml,glob; [yaml.safe_load(open(f)) for f in glob.glob(".../*.yaml")]'`。
3. 注入门禁：
   ```bash
   python3 -I ~/ctf-kb/_refs/scan_injection.py scan misc/<dir> --target <dir>
   python3 -I ~/ctf-kb/_refs/scan_injection.py sign \
     --report _refs/scan/<dir>-<ts>.json --verdict pass --note "<核对依据>"
   ```
   `review` 不一定是问题：中文关键词（`密码`/`secret`/`泄露`）会误报，逐条看报告再签；
   签字必须写清为什么 pass。
4. 记账（四件套，缺一不可）：
   - `KNOWLEDGE_INDEX.txt`：**追加**新增的文本路径（不重排原有行；`_` 开头与二进制不进）；
   - `INDEX.md`：更新第 3 行变更句、第 4 行索引路径总数、第 5 行物理文件数、第 6 行体量、
     目录表的 `misc` 行、`misc/` 小节清单，以及合计脚注；
   - `AGENTS.md`：本地语料列表与对应章节的一句话说明；
   - `_commits.tsv`：`misc/<dir>\tlocal:<来源>\t<日期>`，前面加一行 `#` 注释。
5. 重建索引：`cd ~/muteki-pi && sh pi-kernel/rag/install.sh`（只重建有变化的语料）。
6. 验证：用测过的 query 或探针文件跑 `kb-replay.py` / `kb-probe.py --corpus ctf-kb`。

> 没有 git 意味着**误删不可恢复**：改 `INDEX.md` / `KNOWLEDGE_INDEX.txt` / `_commits.tsv`
> 之前先 `cp` 一份带日期的备份（目录里已有 `.bak` / `.pre-batch-*` 的先例）。

### 1.2 project-kb 入库流程（有 git，随镜像发布）

1. 选层：**方法层**回答「拿到这类信号先做什么」，**案例层**回答「这一次是怎么解的」。
   一道题的方法写进方法层，证据与命令放案例层，用一行 `[[method/...]]` 回链。
2. 生成草稿：
   - 从 run 的证据：`python3 pi-kernel/scripts/kb-capture.py run-00XX --dry-run`；
   - 从历史 writeup：`python3 pi-kernel/scripts/import-writeups.py <根目录> --dry-run`。
   两者都只摘证据、不编解释；草稿必须人工补「为什么」和「哪一步是关键判断」。
3. 写作规范：
   - 方法层五节固定：`## 适用信号`、`## 30 秒判断`、`## 标准流程`、`## 常见岔路与误判`、`## 命令清单`；
   - 案例层四节固定：`## 题目特征`、`## 关键步骤`、`## 可复用命令`（没有就省略）、
     `## 踩坑 / 失败路径`（没有就省略）；
   - 小标题写人能搜的词（`走 TOC`、`XTEA`、`IDAT`），bm25 的 heading 权重是 4.0；
   - 一篇只讲一件事；命令用 `shared/...` 相对路径，不写宿主绝对路径。
4. 脱敏自查（`import-writeups.py` 已内置大部分，手写时逐条过）：
   - flag 值（含中间态/置换态/base64 态）、token、cookie、账号 id、容器地址；
   - `/home/<user>`、非回环 IP、`~/ctf-work` 之类宿主路径；
   - 真实 flag 只保留形状与验证方式。
5. 索引与复测：
   ```bash
   sh pi-kernel/rag/install.sh
   python3 pi-kernel/scripts/kb-probe.py pi-kernel/kb/_probes.txt
   ```
   探针 MISS 就回第 3 步；HIT 但 top-1 不是预期笔记 = 标题/正文缺关键词。
6. 提交：`git add pi-kernel/kb pi-kernel/scripts`，提交信息自包含（不加工具署名）。
   镜像要重建才会带上新笔记；宿主索引只影响宿主。

## 2. 递归改进闭环（六步）

**触发**：一次 run 结束；一次检索该答没答上；一次平台拒绝正确值；一次人工发现笔记与事实不符。

1. **量**：先跑探针，记录 `HIT/MISS` 与 top-1；run 刚结束时另跑
   `python3 pi-kernel/scripts/kb-replay.py --runs run-00XX` 看真实查询的 `zero-hit` / `gated-out`。
2. **选**：只修「下一题会用到」的缺口，优先级：方法层判断缺失 > 案例层证据缺失 >
   卡片重复/措辞；一轮最多 3 处，多了无法归因。
3. **写**：方法层补判断与步骤，案例层补证据与命令，卡片层补信号/陷阱；引用已有卡片 id，
   不复制卡片正文。
4. **门禁**：ctf-kb 走扫描 + 签字；project-kb 走 YAML/fence 校验、flag 与路径 grep、
   链接目标存在性检查。
5. **索引 + 复测**：重建索引，用**同一组探针**复测，把 before/after 写进记录。
   没修好就回第 3 步；修好了但 top-1 不对，是关键词问题，不是内容问题。
6. **记录**：manual 的变更记录 + （ctf-kb）`INDEX.md`/`_commits.tsv` + git 提交信息；
   记下「触发事件」，否则下一个人不知道这条规则为什么存在。

**什么时候不写**：一次性事实（题号、某次回执）、代码/git 已记录的结构、没有证据的技法、
任何真实 flag。**宁可缺一条，不可编一条。**

## 3. 手册自身的递归改进

这本手册也要按同一套逻辑迭代，规则如下：

1. **每条规则都要有触发事件**：哪次 run、哪个查询、哪次误判暴露了它。没有触发事件的规则
   是猜测，下一次复盘时删掉或降级为「建议」。
2. **规则三态**：新增 / 修订 / 废弃。修订要写清「旧说法错在哪」；废弃要写清「被什么取代」。
3. **复发升级**：同一类错误出现两次，就不要只改文字——把它变成脚本或门禁
   （`scan_injection.py`、`import-writeups.py` 的脱敏、`kb-probe.py` 的探针、CI 检查）。
   手册只留需要判断的部分。
4. **长度预算**：本手册不超过 220 行。超出时先合并重复条目、删掉不再触发的条目，
   而不是继续追加。
5. **月度复盘**（每月一次，或每 10 个 run 一次）：
   - 用当月 run 的 `zero-hit` 列表对照探针，补新探针、删已失效探针；
   - 统计每条规则这月是否触发；连续两个月没触发的规则删除或合并；
   - 检查手册里的命令是否还能跑（平台改版后命令会失效）。
6. **收敛判定**：连续两轮改进没有新增 MISS，视为本轮收敛，转为按月检查；
   一旦出现新的 MISS 或 platform 变更，重新进入六步闭环。
7. **元规则**：手册里的命令必须可复制执行；不能执行的写成「判断项」并说明判据。

## 4. 当前状态（2026-12-15）

- 已完成：run-0041/0043/0045 的 DIGEST 与 33 张卡，以及 run-0047/0049/0053/0055/0059/0061/0063/0065
  的 DIGEST 与卡片；31 篇历史 writeup 脱敏导入 `challenge/`；方法层覆盖
  `web`/`reverse`/`pwn`/`misc`/`crypto` 与 `platform` 平台笔记（含
  `Misc-马赛克与像素化还原.md`）；ctf-kb 记账与扫描签字；两库索引重建；探针 68/68。
- 已知缺口（按优先级）：
  1. **Worker 镜像未重建**：容器里的 Worker 仍用旧索引，新笔记只在宿主可见；重建用
     `docker/worker/build.sh muteki-worker`（会重新打包 pi 与 KB 索引）。
  2. run-0025 按用户决定**跳过**（打码图，未解出）：既没有 ctf-kb DIGEST，也没有
     project-kb 案例。run-0023 只有 project-kb 案例 `space-sound` 与 ctf-kb 的
     `wxjxxw-2026/` 平台篇，没有独立 ctf-kb DIGEST。run-0047 已补 ctf-kb DIGEST + 2 卡
     与项目案例 `ez-ssrf`。
  3. run-0007 有 5 条技法明确不成卡（H5 套娃/伪加密 zip、H12 Excel 取证、J4 平坦化、
     J5 pyc 游戏、J6 VBS 驱动），要等新 run 的证据。
  4. 方法层 crypto 只有 RSA 与对称/PRNG 两篇；格、ECC、签名类还没有方法笔记。
  5. ctf-kb 卡片 id 在 project-kb 中是文本引用，跨库检索命中后要回 ctf-kb 查正文。
- 探针集：`pi-kernel/kb/_probes.txt`（68 条，覆盖 Web/PWN/Reverse/Misc/Crypto 与平台）。
  新增方法笔记时同步加探针；探针 MISS 是下一轮闭环的输入。
- 入库待办：`pi-kernel/kb/_BACKLOG.md` 是活的队列（run 覆盖表、桌面会话核对、P0–P3）。
  每轮闭环开始前先看它，完成后把条目移到「已完成」并写证据链接。

## 5. 手册变更记录

| 版本 | 日期 | 改动 | 触发 |
|---|---|---|---|
| v1.0 | 2026-12-13 | 首版：两套入库路径、六步闭环、手册自迭代规则、当前缺口 | run-0041/0043/0045 入库 + 31 篇 writeup 导入完成，需要把流程固定下来 |
| v1.1 | 2026-12-13 | 探针首测 24/30 → 补方法层六处（云元数据、上传 handler、流量专用解码、USB HID、蓝牙 OBEX、半收敛子）→ 30/30；扩到 36 条后 34/36 → 再补平台笔记两节（两套账本、静态池清点）→ 36/36 | 首测 6 条 MISS，扩测又出 2 条；全部是方法层缺章节，不是检索门禁问题 |
| v1.2 | 2026-12-13 | 新增 `_BACKLOG.md` 作为活队列（run 覆盖表与桌面会话核对），本手册 §4 指向它 | 用户要求核查「已完成但未入库的会话」；核查出 run-0025 未入、0023 部分、0047/0049 记录级 |
| v1.3 | 2026-12-14 | 校正 §4 旧账：run-0025 按用户决定跳过（不存在 project-kb 打码图案例）；run-0023 仅有 `space-sound` 案例与平台篇；run-0047 已补 DIGEST；已完成补到 run-0061 与马赛克方法笔记；探针 36→58；§1.1 明确 INDEX.md 第 4 行索引路径总数与第 5 行物理文件数；Worker 镜像重建命令改为 `docker/worker/build.sh` | 马赛克 KB 会话发现手册仍写旧状态；用户「把 _OPERATIONS.md 的旧账修了」 |
| v1.4 | 2026-12-15 | run-0063/0065 入库：完成后补到 run-0063/0065，探针 58→68；平台方法笔记按实测修正（`answer` 字段、内部 19 位 id、搜索/容器/讨论区接口），crypto/web/misc 补新分支与 4 篇案例 | 用户「继续消化63 65」 |
