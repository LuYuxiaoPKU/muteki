---
title: 找题解而不是解题：查询怎么写、flag 从哪来、为什么一半会被拒
category: method/platform
source_runs: run-0033, run-0043
date: 2026-12-13
tags: [writeup, 题解帖, 官方仓库, sha256 对齐, 离线 WP, 诱饵 flag]
---

## 适用信号

- 手上有一道题但更快的路可能是"别人写过"：赛事名、题名、CVE 号、产品名；
- 批量扫题，需要判断哪些必须实打、哪些可以直接取答案；
- 已经拿到一个 flag 但不确定平台收不收。

## 30 秒判断

**查询类型决定去哪找，写错了就白查：**

| 手上有什么 | 该查什么 | 去哪 |
|---|---|---|
| 赛事名 + 题名 | 题解（writeup） | 平台题解帖、离线 WP 语料、公开仓库 |
| CVE / 产品名 + 版本 | PoC / payload | ExploitDB、官方 advisory、PoC 仓 |
| 技术词（"LD_PRELOAD 钩子"） | 方法 | `project-kb` 的 method 笔记，再 `ctf-kb` |
| flag 原串 / 附件文件名 | **不要查** | 前者永远不会命中，后者几乎不命中 |

## 标准流程

1. **平台题解帖**（命中率最高、天然带题目归属）：`POST /api/post/getPostList {postType:2}`，返回里有 `problemId`/`problemName`，正文常含完整 payload 与 flag。
2. **离线 WP 语料**：本机有一批真题解文章（run-0043 用到 1049 篇），按题名或赛事名 grep；这是离线的，不受网络影响。
3. **官方仓库**：**先按内容哈希对齐，再谈文件名**——同名副本的附件哈希完全不同，名字对齐必错。
4. **公开 writeup 仓库 / 搜索**：`<赛事> <题名> writeup`；GitHub 搜索配额独立（core 5000/h、search 30/min、code_search 10/min）。
5. **逐题提交校验**：`challenge/submit` 的 `isCorrect` 才是结论；批量投只会得到一堆 false 且分不清原因。

## 常见岔路与误判

- **官方仓的 flag 被拒**：几乎总是"答案本来就不同"，不是格式问题。三种原因：部署/实例不同（同一题不同比赛 flag 不同）、仓库里放的是**诱饵**（见过 `secret.py` 里写假 flag）、**多 flag 题**只交了一个。
- **离线 WP 里的 flag 是占位**：写题解的人常把 flag 改成 `flag{xxxx}` 或删掉，直接抄一定被拒。
- **按题名对仓库**：同名不同附件，配错率极高。
- **已解题重复提交**：平台短路返回正确，据此判断"平台宽松"是假结论。
- **把 ctf2 的答案投到 ctfplus**：两个平台题库不同源（Jaccard 0.025），题目都不一样。

## 命令清单

```bash
# 离线 WP 语料按题名/赛事名找
grep -ril "ACTF_2019_message\|DASCTF 2023" ~/ctf-kb/misc ~/ctf-kb/web | head

# 附件与官方仓库按哈希对齐
sha256sum shared/probXXX/attachment.zip
find /path/to/official-repo -type f -exec sha256sum {} + | grep <hash>

# 题解帖（带 problemId，便于对齐题库）
curl -s -X POST https://www.ctfplus.cn/api/post/getPostList -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"postType":2,"pageNum":1,"pageSize":50}'
```
