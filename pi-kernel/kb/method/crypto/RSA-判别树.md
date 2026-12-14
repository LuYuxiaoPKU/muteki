---
title: RSA 判别树：拿到 n、e、c 之后先判断是哪一类，再动手
category: method/crypto
source_runs: run-0033, run-0041, run-0043
date: 2026-12-13
tags: [RSA, 连分数, 多素数, 共享因子, LLL, Coppersmith, 低指数, 广播]
---

## 适用信号

- 附件给出 `n, e, c`（或其中几个），或者给出生成参数的脚本；
- 题目名里带 RSA / crypto / "已知 e、p、q 求 d" 这类；
- 有一批 `n` 或多个 `(n, e, c)` 三元组。

## 30 秒判断

按**参数的形状**分支，不要先写暴力脚本：

1. **e 很小（3/5/17）且消息短** → 低指数开方：`m = iroot(c, e)`；`m^e < n` 时无需模运算。
2. **同一消息、多个 `(n_i, e_i)`** → 中国剩余定理（广播攻击），只要 `m^e < ∏n_i`。
3. **一批 `n` 两两求 gcd 不为 1** → 共享素因子，直接分解（最快、最常见）。
4. **`d` 很小**（`d < n^0.25/3`）→ Wiener 连分数；若 `d ≈ n^0.25` 而 Wiener 扫完收敛子 0 命中，换**半收敛子**：对相邻收敛子枚举 `(k,d)=s·(k_{i+1},d_{i+1})+r·(k_i,d_i)`（`s` 可到上万、`r` 到百），先用 `(ed−1) % k == 0` 剪枝再验证 `m^e == c`（run-0041 在 i=157 命中，卡片 `r106-wiener-fails-semiconvergent`）。**`d < n^0.127` 且 φ 的高位可猜** → 猜 φ 高位网格 + 连分数（run-0043 的四素数题就是这一支）。
5. **`n = p²q` 且给 `hint = pow(d, e, n)`** → 把 `hint·e^e−1` 与 `n` 求 gcd 直接得 `p`：`ed ≡ 1 (mod λ)` 且 `p | λ` ⇒ `(ed)^e ≡ 1 (mod p)`（run-0041 whitegive，卡片 `r105-rsa-p2q-hint-gcd`）。
6. **n 是多个素数的乘积**（四素数等）→ φ 变成各 `(p_i-1)` 之积；上面第 4 支的连分数仍然适用，别因为"不是两个素数"就放弃。
7. **`n` 位数明显不对、`c > n`** → 题目给的可能不是真模数，先回题面核对（run-0043 出现过 154 位的"n"）。
8. **多份残片共享同一个大 `n`** → 把它们拼成同一道题看（系数/指数不同），别当独立题。
9. **RSA 与格/LWE 混在一起** → `m < n` 时左零空间法失效，改用**支撑枚举 + RANSAC**（run-0043 P9492 的解法）。
10. **密钥藏在别处**（PNG 尾部、EXIF、隐写载体）→ 先 `binwalk`/`strings` 找私钥，再当普通解密做。

## 标准流程

1. 读生成脚本：`p, q` 怎么来、`e` 怎么选、`d` 有没有上界、`m` 多长。
2. 用上表定分支；**每支的判据都能在脚本里找到对照**（d 的上界、φ 的高位、共享因子的位数）。
3. 写最小求解脚本，先验证已知明文前缀（`flag{`、赛事前缀）再交付。
4. 平台拒绝时先怀疑**答案本身**（见《find 题解而不是解题》），不要连改五种包装。

## 常见岔路与误判

- **先去因式分解 1024 位 n**：共享因子/连分数/低指数都不需要分解，暴力只会浪费时间。
- **多素数当成异常**：四素数只是 φ 的形状变了，方法没变。
- **`c > n` 还硬算**：说明参数不是你以为的那个，回题面。
- **`n=p²q` 的 hint 只算 `gcd(hint−1, n)`**：漏乘 `e^e` 拿不到因子；且 `q = n//p` 只除一次会得到 `p·q`，`λ` 要用 `lcm(p, p−1, q−1)` 把 `p` 算进去（run-0041，卡片 `r105-rsa-p2q-hint-gcd`）。
- **flag 包装反复改**：run-0043 里 CRYPTO5 解出的明文被平台五种包装全拒，最终结论是"答案不是那个"。
- **忽略附件里的脚本**：几乎每道题都附生成脚本，跳读它等于放弃判据。

## 命令清单

```bash
# 共享素因子：一批 n 两两 gcd
python3 - <<'PY'
from math import gcd
ns=[int(x) for x in open('ns.txt').read().split()]
for i in range(len(ns)):
    for j in range(i+1,len(ns)):
        g=gcd(ns[i],ns[j])
        if 1<g<ns[i]: print(i,j,g)
PY

# 低指数开方
python3 -c "from sympy import integer_nthroot; print(integer_nthroot(<c>, <e>))"

# n=p²q + hint=pow(d,e,n)：gcd(hint*e**e-1, n) 直接得 p，不需要分解
# p = gcd(hint * pow(e, e) - 1, n); q = n // (p*p); lam = lcm(p, p-1, q-1)

# Wiener / 连分数：写 60 行连分数脚本即可，别引重依赖
# d≈n^0.25 时 Wiener 不中：换半收敛子（s·(k_{i+1},d_{i+1}) + r·(k_i,d_i)），
# 先 (e*d-1)%k==0 剪枝，再 pow(c,d,n) 复算；参考卡片 r106-wiener-fails-semiconvergent
# 共享低位素因子：LLL 子集枚举（fpylll 或 sage），先确认低位共享位数再开跑
```
