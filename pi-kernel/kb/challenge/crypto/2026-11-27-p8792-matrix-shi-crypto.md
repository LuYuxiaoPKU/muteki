---
title: "P8792 Matrix Shi(f)t (Crypto, 100) — 已解"
category: crypto
source_run: ctfplus-archive
date: 2026-11-27
tags: ["P8792"]
---

## 题目特征

- ctfplus 题库 P8792（crypto）；本篇来自赛后 writeup，flag 值已隐藏。

### 题目
GF(257) 上 2×2 矩阵 m（元素在 Z_n，n=pq 各 512 bit），`E=257`：
```
c0 = m^E mod n
c1 = (m+I)^E mod n
```
密钥 `key = sha256(b"MatrixShift-v1/" + b"key" + raw)`，raw = m 的 4 个元素各 128 字节大端行主序；
`stream = shake_256(b"...stream" + key + nonce)`，`sealed = flag ^ stream`，另给 hmac tag。

## 关键步骤

### 核心洞察
c0、c1 都是 m 的多项式 ⇒ 同落在交换子代数 R = Z_n[m] 里。于是

```
f(x) = x^E   - C0
g(x) = (x+1)^E - C1
```
在 R[x] 里都以 x=m 为根 ⇒ `gcd(f,g) = x - m`。**不需要分解 n**。
（`pick_matrix` 断言 `gcd(E, group_order)=1`，其中 group_order 含 p²-1、q²-1 ⇒ x↦x^E 在 GF(p²)/GF(q²) 上双射 ⇒ 根唯一，gcd 恰为一次式。）

实现要点：系数是 2×2 矩阵，长除时用 `fac = f[df] * inv(g[dg])`，`inv` 由 det 的模逆给出；若 `gcd(det, n) != 1` 反而直接拿到 n 的因子。

## 可复用命令

### 复现
```python
a, b = f, g
while pdeg(b) > 0:
    r = pmod(a, b)
    if not r: break
    a, b = b, r
inv, _ = minv(b[1]); b = [mm(x, inv) for x in b]
m = mneg(b[0])          # gcd = x + M  =>  root = -M
```
`~/ctf/ctfplus/8792/solve.py`，跑 ~6s（deg 序列 207→157→107→57→7→1，256 步）。
校验：`m^E == C0` True、`tag ok` True。

## 踩坑 / 失败路径

### 两个坑
1. 欧几里得循环里 `a,b = b, r`：当 `r == 0`（整除）时 b 被置空，**真正的 gcd 是赋值前的 b**，必须 `if not r: break`（否则 `IndexError`，看起来像"gcd 是常数"）。
2. 先在小例子（n=7, E=5, m=(0,1,1,1)）验证算法能还原 (0,1,1,1)，再上真实数据，能立刻区分"算法错"和"实现 bug"。
