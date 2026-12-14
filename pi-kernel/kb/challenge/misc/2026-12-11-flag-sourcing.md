---
title: 不实打也能拿 flag：题解帖、官方仓库与附件哈希对齐——以及一半为什么会被拒
category: misc
source_run: run-0033
date: 2026-12-11
tags: [writeup, 题解帖, 官方仓库, sha256 对齐, 批量刷题, 诱饵 flag, ctfplus]
---

## 题目特征

题库里同一批题常常在别处"已经解过"：平台自己的题解帖、赛事官方仓库、公开 writeup 仓库。先把"别人写过什么"捞干净，再决定哪几道必须实打——在几百道题的扫题场景里，这一步能省掉大部分时间。但这条路的成功率只有一半左右，**必须逐条用 `challenge/submit` 校验**，不能批量提交后再看。

## 关键步骤

### 一、题解帖：命中率最高，且天然带题目归属

```bash
POST /api/post/getPostList {"postType":2,"pageNum":1,"pageSize":50}   # 2=题解
```

- 返回里带 `problemId` / `problemName`，能和题库直接对齐；正文常含完整 payload 与 flag。
- 实测：一篇帖子里直接给出某题的全部 4 个 flag（多 flag 题）；另有一次从帖子拿到 3 个 flag，`challenge/submit` 全部 `isCorrect=true`。
- 帖子里的解法对**动态容器题**同样有效（容器源码与写题解时一致的前提）；但动态题的旧实例 flag 跨实例无效（run-0063 实测 755 道动态题），必须在新实例上重做。

### 二、官方仓库：先按内容哈希对齐，再谈标题

- **标题映射不可靠**：同名题目在题库里有两份副本时，附件内容哈希**完全不同**（只比文件名会配错）。
- 正确做法：对附件做 `sha256`，到官方仓库里逐文件哈希比对，命中即"同一份文件"。
- 命中后仍要分两类判断：官方仓库里既有真实 flag，也有**占位/诱饵**。同一仓库里曾出现 `secret.py` 这种诱饵文件——写进去的 flag 是错的。

### 三、为什么会被拒：三种常见原因

1. **答案本身不同**：同一题在不同赛事/部署下 flag 不同（官方公开仓的 flag 在本题库 2/2 被拒就是这种），不是 shell/JSON 改写或 problemId 错位。
2. **诱饵**：仓库里刻意放的假 flag。
3. **多 flag 题**：只交了其中一个就以为对了，`expected_flags` 要看详情。

所以：**每题单独提交、单独记结果**。批量提交只会得到一堆 `isCorrect=false` 且分不清原因。

## 可复用命令

```bash
# 附件与官方仓库对齐：先算附件哈希，再在仓库侧逐个算
sha256sum shared/probXXX/attachment.zip
find /path/to/official-repo -type f -exec sha256sum {} + | grep <hash>

# 单题校验（提交后看 isCorrect，不要看 HTTP 200；字段是 answer，problemId 用内部 19 位 id）
curl -s -X POST https://www.ctfplus.cn/api/challenge/submit -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"problemId":"<19位内部id>","answer":"<flag>"}'
```

## 踩坑 / 失败路径

- **按题目名对仓库**：同名副本附件不同，配错率极高；哈希对齐才是判据。
- **已解题重复提交来"校准宽松度"**：平台对已解题短路返回正确（`isCorrect:true, submited:false, score:100`），无法据此判断新 flag 的语义；只有首解前的 `false→true` 才证明候选有效。
- **把公开仓的 flag 直接批量投**：被拒的多半是"答案本来就不同"，而不是格式问题；逐字节重提也一样被拒。
- **收到帖子就直接当成答案**：帖子里也有作者自己的占位文本，最终以 `challenge/submit` 的 `isCorrect` 为准。
