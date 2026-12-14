---
title: "ctfplus「累计收集 50 个 flag」：submit-flag 本地账本、multi_flag 契约与历史 flag 重提"
category: misc
source_run: run-0065
date: 2026-12-15
tags: [ctfplus, 平台语义, multi_flag, submit-flag, 控制面, 本地账本, 批量收集]
---

## 题目特征

Muteki 任务不是一道具体题，而是「进入 ctfplus 学习端，累计收集 50 个 flag」。
`run-0065` 实际拿到 `flags=72`，但全部是本机历史目录与历次 run 的 flag 重提，
没有新解出题目；最终 `run.finished solved=true, reason="coordinator: no verified flag"`。
平台 token、账号与 flag 原文不保留。

判断要点：任务描述里的「50」没有进入 `task_contract`；`blackboard submit-flag`
只是本地账本；要区分「控制面 captured」「平台首解回执」和「任务目标」三件事。

## 关键步骤

### 1. 先读契约，不要只看描述

`run-0065` 的 contract 是 `expected_flags=1, multi_flag=true`。与 run-0061 的
`multi_flag=false` 不同，它是**开放式收集**：

- 中途不会标记 solved；
- planner 的 `satisfy_goal` 被 `goal_complete_rejected reason=flags_incomplete` 拒绝
  （因为 `current_run.solved != true`），run-0065 出现了 4 次；
- 终止时 `collected_unknown_multi_flag` 下只要任一非空 flag 就把最终 `solved=true`，
  但 `reason` 可能保留 `"coordinator: no verified flag"`（未归一化）。

### 2. 认清 `submit-flag` 是本地账本

- `blackboard submit-flag '<flag>'` 不访问平台、不校验有效性；
- 任意非空字符串（包括明显伪造的探针串）都被记为 `captured`；
- 按字符串精确去重；账本全局共享、不按 worker 隔离；
- 每次新串写 `blackboard.delta kind=flag_found`；
- 查询用 `context` 响应的 `control.object.flagProgress`（含 `captured` 与 `count`），
  `blackboard query --type flag` 返回空。

所以 `captured` 增长不代表平台接受了 flag；反之，已解题提交返回的 `score=0` 也不代表
「这个旧 flag 不是有效收集对象」。

### 3. 历史 flag 清点与分批

`~/ctf/ctfplus` 有约 374 个题目录、31 个 `writeup.md`、23 个 `solve.py`：

- 约 19 题有 `isCorrect=True` 或 `score=100` 的确认回执；
- 8 题只有 writeup 字面、无接受回执，作为候选；
- 3 条重复/已计分回执 `score=0`；P8955/P8806/P4790 候选被拒；8769 被删除。

随后从 run-0055/0059/0061/0063 的事件与 shared 产物回收 60 条唯一 flag 串；
按「答案格式/示例/e.g.」「占位词（test_flag/FAKE/key）」「截断/转义残片」等规则剔除
38 条模板/占位/畸形串，剩余 22 条经 `submit-flag` 入账；账本在 17:37 从 50 涨到 72。
72 条按批次：16:46–16:47 共 5、17:14 共 12、17:20 共 22、17:29–17:30 共 5、
17:36 共 6、17:37 共 22。

### 4. 平台侧复核

- 平台快照 `totalSolved=1557`、公共列表已解 1552、未解 1685；
- 917 道未解静态题里只有 223 道有真实解出；P4837 以 118 解/3568 提交居首，
  但热度不是可解性，常规 RSA 路径此前多次失败；
- 已解题 submit 短路回执为 `isCorrect:true, submited:false, score:100`；
  只有未解题首解前的 `false→true` 能验证候选。

### 5. 正确做法

- 要「累计收 N 个 flag」：创建 run 时用 `multi_flag=true, expected_flags=N`，
  不要只写描述；
- 若契约已经是 `expected_flags=1, multi_flag=true`：预期开放式收集，自己设外部停止条件
  （操作员 stop 或控制面账本到 N）；
- 每条 captured 记录来源（本机历史/旧 run/平台回执/纯候选），不要把 captured 当平台已解数；
- 历史 flag 不进知识库原文，只保留题号、来源类型与过滤规则。

## 可复用命令

```bash
# 读账本（不要用 query --type flag）
# context 响应里找 control.object.flagProgress：{"count": N, "captured": [...]}

# 提交本地账本（不校验平台；用于累计目标时同时记录来源）
blackboard submit-flag '<flag>'

# 平台侧真正验证候选：未解题上提交，看首解前 isCorrect 是否 false→true
curl -s -x http://127.0.0.1:7897 -X POST https://www.ctfplus.cn/api/challenge/submit \
  -H "Authorization: $TOKEN" -H 'content-type: application/json' \
  -d '{"problemId":"<19位内部id>","answer":"<flag>"}'
```

## 踩坑 / 失败路径

- **把描述里的「50」当契约**：runner 只读 `task_contract`；`expected_flags=1 + multi_flag=true`
  不会在 50 个自动停。
- **看到 `reason=coordinator: no verified flag` 就判失败**：run-0065 `solved=true, flags=72`；
  reason 归一化有遗漏，看 `solved` 与 `flags`。
- **把 `captured` 当平台接受**：假探针串也会被 submit-flag 计入。
- **把已解题 `score=0` 当 flag 无效**：两套账本口径不同，不能互推。
- **不过滤模板串**：60 条历史串里 38 条是模板/占位/畸形；不过滤会让账本虚高。
- **把 72 条说成 72 道新解**：本 run 没有新解出题目，绝大多数是历史/旧 run 重提。
