# 入库待办（backlog）

> 口径：一次「已完成会话」= `.state/graphs/run-*` 里的一次 muteki run（或桌面端一次有产出
> 的会话）。「已入库」= 在 `~/ctf-kb` 有 DIGEST/卡片，**或**在本仓库 `kb/challenge|method`
> 有对应案例/方法笔记。两项都没有 = 未入库，进下面的队列。
> 本文件以 `_` 开头，不参与索引。每完成一项就把它移到「已完成」并写一句证据链接。

## 1. run 覆盖核对（2026-12-13 删除前终审）

`.state/graphs/` 现存 12 个 run。下表同时收录 graph 已不在、但知识已落盘的旧 run；
「已入」均指对应目录/文件实际存在，不是计划。

| run | 现存证据 | 落点 | 状态 | 备注 |
|---|---|---|---|---|
| run-0007 | graph 已不在 | `ctfplus-learning/`：12 卡 + PLATFORM/TRAPS/P2/BATCH2 | 已入 | 学习端首轮 |
| run-0009 | 2 obs | `ctfplus-run0009/`：DIGEST + 18 卡 + PLATFORM/TRAPS | 已入 | |
| run-0015 | graph 已不在 | `ctf2/DIGEST.md` 主篇 + t001–t036 | 已入 | CTF² 练习场批量 |
| run-0019 | 41 obs | `ctf2/RUN-0019.md` + STEP-INDEX | 已入 | |
| run-0021 | 11 obs | `ctf2/RUN-0021.md`；案例 `last-qso` | 已入 | |
| run-0023 | 10 obs | 案例 `space-sound`；`wxjxxw-2026/` 平台篇 | 已入 | 音频链进案例，SessionStore/submitLog 进平台篇 |
| run-0025 | 35 obs | — | **跳过** | 用户定：最后未解出，不入库 |
| run-0027 | graph 已不在 | `wxjxxw-2026/DIGEST.md`（40 题矩阵）+ w001–w014 | 已入 | 与 run-0035 合并消化 |
| run-0031 | graph 已不在 | `ctf2/RUN-0031.md` + t037–t049（13 卡） | 已入 | |
| run-0033 | 360 obs | `ctf2/RUN-0033.md` + t050–t056（7 卡）+ 4 篇案例 | 已入 | |
| run-0035 | graph 已不在 | `wxjxxw-2026/RUN-0035.md` + w015–w021（6 卡） | 已入 | |
| run-0041 | 14 obs | `ctfplus-run0041/`：DIGEST + 6 卡 | 已入 | |
| run-0043 | 532 obs | `ctfplus-run0043/`：DIGEST + 11 卡 | 已入 | 246 道容器题按一条流水线消化 |
| run-0045 | 497 obs | `ctfplus-run0045/`：DIGEST + 16 卡 | 已入 | |
| run-0047 | 3 obs + `shared/` | `ctfplus-run0047/`：DIGEST + 2 卡；案例 `ez-ssrf` | 已入 | graph 只记了 3 条，但 `winner.json`/`access.md` 证明已解，按完整利用链补消化 |
| run-0049 | 10 obs + `shared/` | `ctfplus-run0049/`：DIGEST + 1 卡；案例 `yaklang-jwt` | 已入（WP 来源） | flag 来自官方题解；本地前半链实测，实例 502 未在线复核 |
| run-0051 | 1 obs | — | **记录级** | UNICTF2025「Subgroup-Scribe」：32-bit 分组、四重旋转/四腔迭代、双输入差分相关 ⇒ 差分/DPA；启动即停，未解 |
| run-0053 | 4,829 events + `shared/` | `ctfplus-run0053/`：DIGEST + 1 卡；案例 `unictf-jit-jmp-chain` | 已入 | UNICTF2025「什么？我不是汇编高手吗？」：mmap 自写代码 + 每 5 字节强制 E9，4 字节窗口拼 `0x4011f6`；在线解出 |
| run-0055 | 22,645 events + `shared/` | `ctfplus-run0055/`：DIGEST + 7 卡；方法笔记补学习端接入/容器/提交语义与 PHP/Java 支线 | 已入 | ctfplus 学习端 Web 批量：P9189/P9292/P4699 三道 `isCorrect=true` 回执；run 级 gen2 判 no verified flag；4 小时复盘 |
| run-0059 | 6,685 events + `shared/` | `ctfplus-run0059/`：DIGEST + 3 卡；案例 `securedoc-xfa-xxe` | 已入（WP 来源） | UNICTF2025 SecureDoc：PDF /XFA XXE；题面标注镜像丢失，gen1 solved=true、gen2 no verified flag；flag 来自多题 WP 的 SecureDoc 小节 |
| run-0061 | 9,812 events + `shared/` | `ctfplus-run0061/`：DIGEST + 4 卡；案例 `osint-location`；平台/载体方法笔记各补一节 | 已入 | ctfplus 全库批量只收 1 flag：P5931 OSINT 位置题；停止原因是 `expected_flags=1` 单 flag 契约，不是崩溃；导入题静态答案会重生成 |
| run-0063 | 67,694 events + `shared/` | `ctfplus-run0063/`：DIGEST + 7 卡；案例 P4344/P8222/P6786；平台/crypto/web/misc 方法笔记更新 | 已入 | ctfplus 学习端 12 小时长跑 4 flags（P8222 前端 disabled、P6786 APNG、P5717 计数、P4344 ECB oracle）；`multi_flag=true, expected_flags=1` 开放式收集；平台接口逐字段修正；P8103 JavaMix 黑名单绕过但未成链 |
| run-0065 | 16,797 events + `shared/` | `ctfplus-run0065/`：DIGEST + 3 卡；案例 `ctfplus-flag-ledger`；平台方法笔记补本地账本/多 flag 语义 | 已入 | 「累计收集 50 个 flag」：`blackboard submit-flag` 本地账本把 72 条历史/旧 run flag 记为 captured，无新解；4 次 `goal_complete_rejected flags_incomplete`；`solved=true, reason="coordinator: no verified flag"` |

**删除前的结论**：CTF 知识已全部落盘。会随 graph 删除而消失的只有 0051 的
题面原文（无解法、无新技法）；0047/0049 已按完整利用链入库。run-0025 按用户决定跳过。
`shared/` 工作目录此前已清理，本次删除的是 observation/graph 本身。

删除后新增的 run-0053、run-0059、run-0055、run-0061、run-0063、run-0065 已按同一口径入库（DIGEST + 卡 + 项目案例/方法笔记），见上表最后几行。

## 2. 桌面端会话核对（2026-12-13 复核，10 个）

| 会话 | cwd | 性质 | 是否需入库 |
|---|---|---|---|
| 消化数据、KB搭建 | `~/ctf-kb` | 建库过程会话 | 产物就是 ctf-kb，已入 |
| muteki 与 DSH 单内核 Agent 架构、Muteki 项目设置 (fork)、Muteki 项目 (fork, archived) | `~/muteki*` | 架构/配置 | 产物是仓库代码与提交，已入 |
| 停止 run-0033 并恢复 run-0027 | `~/muteki` | 运维 | 409 `stop_pending` 结论本次补进 `pi-kernel/README.md` |
| skill.tar.gz 导入、Mamba 环境搭建、Deepseek harness 启动脚本、问候 | `~/ctf-skills` 等 | 环境/琐事 | 无 CTF 知识 |

结论：没有「解了题但没入库」的桌面端会话。

## 3. 其它待办（与 run 无关，按优先级）

- **P1｜run-0007 的 5 条未成卡技法**：H5（套娃/伪加密 zip 的实际提取步骤）、H12（Excel
  取证的筛选与去重脚本）、J4（平坦化去混淆工具链）、J5（pyc 游戏）、J6（VBS/驱动）。
  当时报告只留了题名/元数据；graph 已不在，等新 run 证据再从 `BATCH2.md` 升卡。
- **P2｜方法层 crypto 的空白**：目前只有 `RSA-判别树` 与 `对称与伪随机`；格（LLL/CVP）、
  ECC、签名（DSA/ECDSA nonce）还没有方法笔记。至少要三篇，写之前把探针补进 `_probes.txt`。
- **P2｜ctf-kb 卡片与 project-kb 的交叉引用**：现在方法笔记里的 `r103`、`t001` 是文本引用；
  可以在 ctf-kb 的卡里反向写「本仓库方法层见 …」，两边检索都能落地。
- **P3｜Worker 镜像重建**：容器里的 Worker 仍用旧索引，新笔记只在宿主可见；重建用
  `docker/worker/build.sh muteki-worker`（会重新打包 pi 与 KB 索引）。

## 4. 已完成（累计）

- run-0041 / run-0043 / run-0045：DIGEST + 33 张卡，扫描均 `clean` 并签字。
- 31 篇历史 writeup：脱敏导入 `challenge/`（含置换态/base64 态 flag 的清除）。
- 方法层四篇（web/reverse/pwn/misc）+ 平台笔记补两节（后续 run 与 2026-12-14 马赛克笔记继续扩充；当前探针 58/58）。
- 2026-12-14：马赛克/像素化还原方法笔记（Depix、Unredacter、DepixHMM、UnPixel、QR、多帧）；探针 55→58。
- ctf-kb 记账：`KNOWLEDGE_INDEX.txt` / `INDEX.md` / `AGENTS.md` / `_commits.tsv` 全部更新。
- run-0047：补做完整 DIGEST + 2 卡 + 项目案例（ez_SSRF，软 404 源码备份 + SoapClient CRLF）。
- run-0049：补做 DIGEST + 1 卡 + 项目案例（JWT 弱密钥 + 四文件拼口令 + 缓存竞态；flag 来自官方题解，实例未复核）。
- run-0053：DIGEST + 1 卡 + 项目案例 + PWN 方法笔记补 JIT 分支（mmap 自写代码 + 每 5 字节强制 E9；在线解出）。
- run-0059：DIGEST + 3 卡（XFA XXE / 多题 WP 归属 / 网关 pprof）+ 项目案例（SecureDoc；实例丢失，WP 来源未复核）。
- run-0055：DIGEST + 7 卡（源码+extract、PHP7 松散比较、CSS oracle、平台假阳性、IPv6/证书、容器槽、JavaMix）+ 平台/Web 方法笔记补两节；三道题有 `isCorrect=true` 回执。
- run-0061：DIGEST + 4 卡（OSINT 定位、导入题答案重生成、SIXEL、单 flag 契约）+ 项目案例（P5931）+ 平台方法笔记补「批量目标与单 flag 契约」「导入题静态答案会重生成」+ 载体笔记补 SIXEL；停止原因定为契约而非崩溃。
- run-0063：DIGEST + 7 卡（ECB 字节恢复 oracle、Firefox Marionette 重登、Java 反序列化黑名单、讨论区/preview/fileBlock、提交契约与答案暴露面、前端 disabled、APNG fcTL）+ 项目案例（P4344/P8222/P6786）+ 平台方法笔记按实测逐字段修正（`answer` 字段、内部 19 位 id、搜索/容器接口）、crypto/web/misc 方法笔记补新分支。
- run-0065：DIGEST + 3 卡（submit-flag 本地账本、multi_flag 开放式收集、历史 flag 重提）+ 项目案例 `ctfplus-flag-ledger` + 平台方法笔记补「批量目标与契约字段」的三种组合与 reason 归一化。
- ctf-kb 记账：`KNOWLEDGE_INDEX.txt` / `INDEX.md` / `AGENTS.md` / `_commits.tsv` 随 run-0063/0065 更新；探针 58→68。

## 变更记录

| 日期 | 改动 | 触发 |
|---|---|---|
| 2026-12-13 | 首版：run 覆盖表、桌面会话核对、P0–P3 队列 | 用户要求「检查已完成的会话是否未入库」 |
| 2026-12-13 | 删除前终审：补 run-0015/0027/0035/0051，run-0025 标跳过，桌面会话复核到 10 个 | 用户「最后确认是否都已消化，即将清除历史会话」 |
| 2026-12-13 | run-0047 从记录级升级为完整消化：DIGEST + 2 卡 + 项目案例 | 用户「下一批是继续消化 run-0047」 |
| 2026-12-13 | run-0049 补做 DIGEST + 1 卡 + 项目案例（WP 来源，实例未复核） | 用户「run-0049 加入消化」 |
| 2026-12-13 | run-0053 补做 DIGEST + 1 卡 + 项目案例，PWN 方法笔记补 JIT/自写代码分支 | 用户「run-0053 加入消化」 |
| 2026-12-14 | run-0059 补做 DIGEST + 3 卡 + 项目案例（实例丢失、WP 来源）；writeup 方法笔记补多题 WP 归属，web 方法笔记补 XFA | 用户「run-0059 消化」 |
| 2026-12-14 | run-0055 补做 DIGEST + 7 卡；平台方法笔记补学习端接入/容器槽位/提交语义，web 方法笔记补 PHP 源码/类型与 Java 支线 | 用户「run-0055 消化」 |
| 2026-12-14 | run-0061 补做 DIGEST + 4 卡 + 项目案例；平台方法笔记补单 flag 契约与导入题答案重生成，载体笔记补 SIXEL | 用户「run-0061 消化，并且判断为什么只做了1题就停止了」 |
| 2026-12-14 | 马赛克/像素化还原方法笔记 + 3 条探针；校正 `_OPERATIONS.md` 旧账（run-0025 跳过、run-0047 已入、探针 58） | 用户「扩展知识库关于马赛克逆向去码工具的知识」「把 _OPERATIONS.md 的旧账修了」 |
| 2026-12-15 | run-0063/0065 消化：ctf-kb 新增 2 个目录 14 文件（10 卡 + 2 DIGEST + 2 README），project-kb 平台/crypto/web/misc 方法笔记与 4 篇案例，探针 58→68 | 用户「继续消化63 65」 |
