# 入库待办（backlog）

> 口径：一次「已完成会话」= `.state/graphs/run-*` 里的一次 muteki run（或桌面端一次有产出
> 的会话）。「已入库」= 在 `~/ctf-kb` 有 DIGEST/卡片，**或**在本仓库 `kb/challenge|method`
> 有对应案例/方法笔记。两项都没有 = 未入库，进下面的队列。
> 本文件以 `_` 开头，不参与索引。每完成一项就把它移到「已完成」并写一句证据链接。

## 1. run 覆盖核对（2026-12-13）

| run | obs | ctf-kb | project-kb | 状态 | 下一步 |
|---|---:|---|---|---|---|
| run-0007 | — | 无单篇 DIGEST；`misc/ctfplus-learning/` 的 PLATFORM/TRAPS/P2/BATCH2 + 12 卡覆盖 | — | 已入 | — |
| run-0009 | 2 | `misc/ctfplus-run0009/` 18 卡 | `challenge/web/...fat-free...` | 已入 | — |
| run-0019 | 41 | `misc/ctf2/RUN-0019.md` | — | 已入 | — |
| run-0021 | 11 | `misc/ctf2/RUN-0021.md` | `challenge/misc/...last-qso...` | 已入 | — |
| run-0023 | 10 | 无 DIGEST | `challenge/misc/...space-sound...` | **部分** | 补一页 3 行 DIGEST 指向案例（P2） |
| run-0025 | 35 | 无 | 无 | **未入** | 做「打码图定量取证」DIGEST + 1–2 张卡（P0） |
| run-0031 | — | `misc/ctf2/RUN-0031.md` + 13 卡 | — | 已入 | — |
| run-0033 | 360 | `misc/ctf2/RUN-0033.md` + 7 卡 | 4 篇案例 | 已入 | — |
| run-0041 | 14 | `misc/ctfplus-run0041/` 6 卡 | — | 已入 | — |
| run-0043 | 532 | `misc/ctfplus-run0043/` 11 卡 | — | 已入 | — |
| run-0045 | 497 | `misc/ctfplus-run0045/` 16 卡 | — | 已入 | — |
| run-0047 | 3 | 无 | 无 | **记录级** | 只有「题目信息/KB 检索/代理可达」三条，不成 DIGEST；在 ctf-kb `INDEX.md` 记一行（P1） |
| run-0049 | 1 | 无 | 无 | **记录级** | 只有题目信息，启动即停；同上记一行（P1） |

## 2. 桌面端会话核对

`mcp__ccd_session_mgmt__list_sessions` 列出的 9 个会话逐个看过：

- `消化数据`、`KB搭建`（cwd `~/ctf-kb`）：建库过程会话，产出就是 ctf-kb 本身，已入；
- `muteki 与 DSH 单内核 Agent 架构`、`Muteki 项目设置`、`停止 run-0033 并恢复 run-0027`：
  架构/运维会话，产物是仓库代码与运维脚本，不是 CTF 知识；
- `skill.tar.gz 导入`、`Mamba 环境搭建`、`Deepseek harness 启动脚本`、`问候`：环境/琐事。

结论：没有「解了题但没入库」的桌面端会话。真正未入的只有上面的 run-0025（以及两件记录级）。

## 3. 其它待办（与 run 无关，按优先级）

- **P1｜run-0007 的 5 条未成卡技法**：H5（套娃/伪加密 zip 的实际提取步骤）、H12（Excel
  取证的筛选与去重脚本）、J4（平坦化去混淆工具链）、J5（pyc 游戏）、J6（VBS/驱动）。
  当时报告只留了题名/元数据，等新 run 证据再从 `BATCH2.md` 升卡。
- **P2｜方法层 crypto 的空白**：目前只有 `RSA-判别树` 与 `对称与伪随机`；格（LLL/CVP）、
  ECC、签名（DSA/ECDSA nonce）还没有方法笔记。至少要三篇，写之前把探针补进 `_probes.txt`。
- **P2｜ctf-kb 卡片与 project-kb 的交叉引用**：现在方法笔记里的 `r103`、`t001` 是文本引用；
  可以在 ctf-kb 的卡里反向写「本仓库方法层见 …」，两边检索都能落地。
- **P3｜Worker 镜像重建**：容器里的 Worker 仍用旧索引，新笔记只在宿主可见；重建命令见
  `pi-kernel/scripts/pi-build.sh`。

## 4. 已完成（本次）

- run-0041 / run-0043 / run-0045：DIGEST + 33 张卡，扫描均 `clean` 并签字。
- 31 篇历史 writeup：脱敏导入 `challenge/`（含置换态/base64 态 flag 的清除）。
- 方法层四篇（web/reverse/pwn/misc）+ 平台笔记补两节；探针 36/36。
- ctf-kb 记账：`KNOWLEDGE_INDEX.txt` / `INDEX.md` / `AGENTS.md` / `_commits.tsv` 全部更新。

## 变更记录

| 日期 | 改动 | 触发 |
|---|---|---|
| 2026-12-13 | 首版：run 覆盖表、桌面会话核对、P0–P3 队列 | 用户要求「检查已完成的会话是否未入库」 |