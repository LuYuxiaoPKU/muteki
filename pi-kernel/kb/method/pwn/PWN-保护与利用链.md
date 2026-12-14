---
title: PWN 主线：先看保护与 glibc 版本，再决定利用链
category: method/pwn
source_runs: run-0007, run-0033, run-0043, run-0045, run-0053
date: 2026-12-13
tags: [pwn, checksec, ret2libc, rop, fsop, orw, seccomp, canary, one_gadget, 容器]
---

## 适用信号

- 题目给 `nc <host> <port>` 或先起容器才给地址；
- 附件是 ELF，带菜单（1. add 2. edit 3. show 4. delete）或直接 `Input:`；
- 题面提到 `libc`、`sandbox`、`flag`、`seccomp`、`kernel`；
- `main` 里出现 `mmap` 一页 + `printf("%p")` + `call` 该页，或输入被按固定步长改写成跳转
  （每 5 字节强制 `E9`）——这是 JIT/自写代码题（`challenge/pwn/2026-12-13-unictf-jit-jmp-chain.md`）。

## 30 秒判断

1. **保护**：`checksec` 一次看全（canary/NX/PIE/RELRO）。RELRO=Full 时 GOT 不可写，ret2dlresolve 也基本判死（`r408-pwn-ret2dlresolve-bindnow`）。
2. **版本**：`strings libc.so.6 | grep 'GNU C Library'` 或 `pwn libcdb` / `libc-database` 查 offset；glibc 版本决定堆利用面（`t080-glibc-version-dispatch`）。
3. **输入函数与偏移**：`gets/read/fgets/scanf` 决定是否截断 `\x00`；`cyclic` 找偏移，先确认覆盖到 RIP/RET 的最小长度。
4. **是不是 JIT/自写代码**：`main` 里 `mmap` 一页、打印地址、最后 `call` 该页时，先看输入怎么落进那页；若每 N 字节强制写一个跳转，就是固定宽度窗口题，算清窗口宽度再选指令（`r504`）。
5. **有没有直接后门**：`win`/`system`/`/bin/sh` 字符串在不在；有就 ret2text，没有才上泄露 → libc → ROP。
6. **容器题先确认能读到 flag 吗**：`NoNewPrivs=1` + `CapEff=0` + `/flag` 0400 root 时，拿到 shell 也读不到，要先找 SUID 或环境变量（`t046-nonewprivs-setuid-deadend`）。

## 标准流程

1. **侦察**：`checksec`、`file`、`readelf -sW`（找 `win`/`main`/危险函数）、`one_gadget libc`、`ROPgadget`。
2. **选原语**：
   - 栈溢出 + 无 canary：ret2text / ret2libc / ret2csu；
   - 有 canary：先泄露（`puts` 未初始化栈、格式串、`__stack_chk_fail` 前覆盖），或爆破（fork 服务）；
   - 格式化字符串 / 格式串：任意读写，常考「格式化字符串 改 GOT」，先泄 libc 再改 `__free_hook`/`_IO_2_1_stdout_`；
   - 堆：先判版本再选 tcache/fastbin/unsorted/house-of-*（`t081-heap-attack-matrix`）；
   - seccomp：ORW（`t013-orw-seccomp`），注意 32 位 `int 0x80` 与 x64 的 `syscall` 编号不同；
   - 无 free / 无可控 FILE：FSOP 或栈迁移（`t103-fsop-io-file`、`t091-stack-pivot-leave-ret`）；
   - JIT/自写代码：只有固定宽度的小窗口时，用窗口内短指令拼寄存器再 `jmp`；不要指望强制跳转直达 `.text`（`r504`）。
3. **泄露 → 定基址 → 二次利用**：一次交互往往不够，写循环读输出，用 `pwntools` 的 `recvuntil` 对齐菜单。
4. **取 flag**：优先 `system("cat /flag")`；stdout 被 close 时写 stderr（`cat flag >&2`）；fd0 还是 socket 时 `>&0`；ORW 直接 open/read/write。
5. **记录偏移与 libc**：把 `libc` 的 build id、各 gadget 偏移写进笔记，下次同版本可复用。

## 常见岔路与误判

- **静态导入的旧 PWN 当可做**：run-0007 对 53 道 container-required 题提交 74+ 个字面 flag，命中 0；先确认题目类型与答案来源（`r006-static-pwn-imported-dead-end`）。
- **canary 泄露后忘了栈对齐**：`one_gadget` 常要求 `rsp` 16 字节对齐，不满足时插一个 `ret`（`r409-pwn-canary-onegadget-align`）。
- **ret2dlresolve 在 BIND_NOW 下必挂**：先看 `readelf -d` 的 `BIND_NOW`/`FLAGS`，再决定是否放弃（`r408-pwn-ret2dlresolve-bindnow`）。
- **以为拿到 shell 就结束**：容器里 flag 可能只在环境变量、SUID、或另一个用户的 home 里（`r301-ctf2-container-flag-pipeline`）。
- **printf 的 `%n` 被 seccomp 拦**：先 `seccomp-tools dump` 看允许的 syscall，再决定 ORW 还是纯 ROP。
- **端口写死**：容器每次 `start` 端口都变，脚本从回执里解析地址（`r002-ctfplus-container-lifecycle`）。
- **把 `ALREADY_SOLVED` 当 flag 正确**：平台层不校验，见 `r401-ctf2-submit-receipts`。
- **`mprotect` 的 prot 看错**：`mprotect(page, n, 5)` 是 `R|X`，不是 `RWX`；把 stage2 `read` 回同一页会缺页。JIT 题先确认页在执行前/后还能不能写（`r504`）。

## 命令清单

```bash
# 保护与版本
checksec --file=./pwn
file ./pwn && readelf -hW ./pwn | head
readelf -d ./pwn | grep -E 'BIND_NOW|FLAGS'
strings -a ./libc.so.6 | grep 'GNU C Library'

# 偏移与 gadget
python3 -c 'from pwn import *; print(cyclic(200))' | ./pwn
ROPgadget --binary ./pwn --only 'pop|ret' | grep -E 'pop rdi|pop rsi|pop rdx'
one_gadget ./libc.so.6

# 交互骨架（端口从 start 回执解析）
python3 - <<'PY'
from pwn import *
context.log_level='debug'
p=remote('<HOST>', <PORT>)
p.recvuntil(b'Input: ')
p.sendline(flat(b'A'*40, p64(0x4011f6)))
p.interactive()
PY

# seccomp 与容器侧检查
seccomp-tools dump ./pwn
cat /proc/self/status | grep -E 'NoNewPrivs|CapEff'
ls -la /flag /usr/bin/* | grep -E '^...s'
```

## 相关卡片与案例

- 栈：`t010-ret2libc`、`t090-canary-bypass`、`t091-stack-pivot-leave-ret`、`t014-one-gadget`、`r308-pwn-stack-basics-batch`。
- 堆与 FSOP：`t080-glibc-version-dispatch`、`t081-heap-attack-matrix`、`t086-tcache-poisoning`、`t087-fastbin-attack`、`t103-fsop-io-file`、`r407-pwn-fsop-glibc223`。
- 沙箱与取旗：`t013-orw-seccomp`、`r014-orw-shellcode-stage`、`r301-ctf2-container-flag-pipeline`、`t046-nonewprivs-setuid-deadend`。
- 杂项：`n007-ieee754-double-shellcode`、`w009-pwn-small-recipes`、`r408-pwn-ret2dlresolve-bindnow`、`r409-pwn-canary-onegadget-align`、`r504-jit-jmp-chain-4byte-window`。
