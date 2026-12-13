---
title: "P8354 — attachment.exe"
category: reverse
source_run: ctfplus-archive
date: 2026-11-28
tags: ["P8354"]
---

## 题目特征

- ctfplus 题库 P8354（reverse）；本篇来自赛后 writeup，flag 值已隐藏。

`attachment.exe` 是 PE32+ GUI，窗口里直接画 `Your flag is ...`；校验链藏在窗口过程 `0x401b4b`，并用 `IsDebuggerPresent` 分叉出真/诱饵两套结构体（key 分别是 0xGame2026 / 0xGame2025）。

## 关键步骤

### 分析
`attachment.exe` 是 PE32+ GUI，绘制 `Your flag is <flag>`。

窗口过程 `0x401b4b` 在 `0x401bc3` 调 `fcn_00401768`，该函数用 `IsDebuggerPresent` 选择结构体：

- 有调试器：`0x4050c0`，`{data=0x405070,len=0x1f,key=0x405048,keylen=0x0a}`，key=`0xGame2026`
- 无调试器：`0x405120`，`{data=0x405090,len=0x1d,key=0x405058,keylen=0x0a}`，key=`0xGame2025`

随后 `fcn_004018a2` 先用 FNV-1a(`ShedaLight`) 初始化 xorshift32，按 Fisher-Yates 逆序洗牌；`fcn_00401620` 再做标准 RC4。

两个分支分别解出：

- debugger 分支：`0xGame{<FLAG>}` ← 真 flag
- no-debugger 分支：`0xGame{<FLAG><FLAG>!!???}` ← 诱饵


### 结果
- flag: `0xGame{<FLAG>}`
- 提交: `isCorrect=True score=100`

## 可复用命令

### 复现
```bash
python3 solve.py
```

关键点：洗牌第二层的下标是 `j = perm[var_28]`（不是 `perm[idx]`），`var_28` 从 `len-2` 递减到 0，`idx = len-var_28-1`。

[[method/reverse/逆向-壳与校验器]]
