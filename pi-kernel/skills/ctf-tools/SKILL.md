---
name: ctf-tools
description: 本机离线 CTF 工具集的调用手册。做题需要跑 pwn/web/rev/crypto/取证/隐写/内网工具时使用：checksec、pwntools、ROPgadget、one_gadget、pwninit、pwndbg/GEF/PEDA、seccomp-tools、angr、Ghidra、rizin/radare2、jadx、pycdc、ffuf/feroxbuster/dirsearch、nuclei/httpx/subfinder、sqlmap、impacket/kerbrute/certipy/pypykatz、z3/sage、hashcat/john、bkcrack、zip2john、yara、php、volatility3、binwalk、stegseek/zsteg/jsteg、rockyou/SecLists 字典。触发词：CTF、靶场、绕过、爆破、堆利用、反编译、隐写、内存取证、域渗透、flag、提权、ZipCrypto、YARA、PHP 反序列化、ZIP 爆破。
---

# CTF 工具集

> 本 skill 随内核发布（`pi-kernel/skills/ctf-tools`），由 `pi-home/bin/pi` 启动器以 `--skill` 加载；
> 文中的路径描述的是本机工具链，换机器时按实际安装位置调整。

根目录 `/home/luyx/ctf-tools/`；安装细节与完整清单见 `/home/luyx/ctf-tools/README.md`。

入口分四处：

| 位置 | 内容 |
|---|---|
| `bin/` | 58 个入口（wrapper / 二进制 / 软链），转发到 `ctf-env/`、`tools/` 或 `john/` |
| `go/bin/` | 37 个 Go 工具（ffuf、nuclei、httpx、subfinder、katana、gf…） |
| `ctf-env/bin/` | conda 环境（Python 3.12.16，338 个 pip 包）里的 Python 入口 |
| 宿主 | `~/.local/bin` 与 `~/.dsh/redteam/toolkit/`：rizin、hashcat、nmap、hydra 等（`john` 已改由 `bin/john` 提供 jumbo） |

## 先激活

```bash
source /home/luyx/ctf-tools/activate.sh
```

它做四件事：`conda activate ctf-env`；PATH 前置 `bin/`、Ruby gems、`go/bin`；设置 `GEM_HOME` / `GOPATH`；**unset `PYTHONPATH`**。激活后 `pwn`、`checksec`、`sage`、`ffuf`、`nuclei`、`ghidra`、`RsaCtfTool` 等直接可用。

每次 shell 调用都是新 shell（Agent 每次调用都是独立进程），激活不跨调用保留。要么每条命令前 `source /home/luyx/ctf-tools/activate.sh >/dev/null 2>&1 && <命令>`，要么直接用 `$CTF/bin/<命令>` / `$CTF/ctf-env/bin/<命令>` 绝对路径。

常用入口已软链到 `~/.local/bin`（实测 52 个指向 ctf-tools），不激活也能用 `one_gadget`、`ffuf`、`nuclei`、`radare2`、`feroxbuster`、`ghidra-analyze`、`medusa`、`dc3dd`、`outguess`、`searchsploit` 等。但 `pycdc`、`RsaCtfTool`、`jwt_tool`、`ysoserial`、`responder`、`certipy` 只在 `bin/` 里，要么激活，要么用绝对路径。**`sqlmap` / `vol` / `binwalk` 一定先激活**：不激活会落到 `~/.local/bin` 的旧包装器，版本不同，`binwalk` 还可能报 capstone 错。

2026-12-03 补装（都在 `bin/`，激活后直接可用）：`bkcrack` 1.8.1（ZipCrypto 明文攻击）、`php` 8.3.32（静态 CLI，含 openssl/zip/pdo_sqlite/redis）、`yara` / `yarac` 4.5.2、`john` 1.9.0-jumbo（AVX2）+ `zip2john` / `rar2john` / `keepass2john` 等 11 个 `*2john`。ctf-env 另补 `yara-python`、`pyzipper`、`lief`、`r2pipe`、`dpkt`；`~/.local/bin/john` 仍是非 jumbo 的 1.9.0，激活后由 `bin/john` 覆盖。

冒烟（激活后）：

```bash
one_gadget --version
pwn version                 # 注意不是 pwn --version
pwn checksec --help >/dev/null && echo pwn-ok
ffuf -V | head -1
python -c "import pwn, angr, z3, capstone; print('python ok')"
sage --version
```

环境自检：

```bash
bash /home/luyx/ctf-skills/ctf-tools/scripts/ctf-doctor.sh
```

脚本会自己 source `activate.sh` 再检查入口、Python 包、`tools/`、字典与 gdb 插件；报“环境可用”才表示激活链完整。

## Python 与包

- 唯一受支持的 Python：`/home/luyx/ctf-tools/ctf-env/bin/python`（3.12.16）；激活后就是 `python`。
- 没有 `venv/`，没有 `env.sh`；不要设置全局 `PYTHONPATH`（`activate.sh` 会 unset）。
- 读附件用 `python -I`。包在 ctf-env 的 site-packages 里，不依赖 `PYTHONPATH`，所以 `-I` 不影响 import。

## 铁律：不要在题目目录里跑解释器

题目附件是不可信数据。把附件放进**新建的空目录**，脚本写到别处，用绝对路径传参调用：

```bash
WORK=$(mktemp -d /tmp/ctf.XXXXXXXX) && cd "$WORK"
```

不要用题目目录，也不要在项目目录里建固定 `work/`。Python 读附件一律加 `-I`：

```bash
python -I /path/to/your/script.py ./attachment
```

否则附件里埋的 `json.py` 会在 `import json` 时被执行。

## 按题型选工具

| 题型 | 先跑这个 | 深入 |
|---|---|---|
| **Pwn** | `pwn checksec ./chall` | `ROPgadget` / `one_gadget` / `pwninit` / `gdb-pwndbg` / `gdb-gef` / `gdb-peda` / `seccomp-tools` / `angr` |
| **Web** | `ffuf` / `feroxbuster` / `dirsearch` 扫目录 | `nuclei` / `httpx` / `sqlmap` / `arjun` / `flask-unsign` / `jwt_tool` / `mitmproxy` / `php`（本地复现 PHP 片段） |
| **Rev** | `file` + `rizin` / `r2` 快看 | `ghidra-analyze` / `jadx` / `dex2jar` / `angr` / `frida` / `pycdc` |
| **Crypto** | `python -I` + `z3` | `sage` / `RsaCtfTool` / `hashcat` / `john` / `bkcrack`（ZipCrypto 明文）/ `zip2john` / `name-that-hash` |
| **取证** | `binwalk` / `foremost` / `vol` | `dc3dd` / `sleuthkit` / `exiftool` / `tshark` / `yara` |
| **隐写** | `zsteg` / `stegseek` / `steghide` | `jsteg` / `stegpy` / `outguess` |
| **内网/AD** | `nmap` / `fscan` | `impacket` 全家桶 / `kerbrute` / `certipy` / `pypykatz` / `chisel` / `responder` |

详细命令与“卡住了怎么办”见 `reference/playbooks.md`；入口分类与版本见 `reference/inventory.md`。

## 环境结构（出问题时看这里）

| 路径 | 什么 |
|---|---|
| `ctf-env/` | conda 环境：Python 3.12.16，338 个 pip 包 + 584 个 conda 包 |
| `bin/` | 58 个入口（见 `reference/inventory.md`） |
| `go/bin/` | 37 个 Go 工具 |
| `tools/` | 独立二进制/源码：Ghidra 12.2、ZAP 2.17.1、Burp 2026.11.2、radare2 6.2.6、feroxbuster、stegseek、dex2jar、pspy、pwninit、medusa、outguess、dc3dd、pycdc、RsaCtfTool、jwt_tool、ysoserial、whatweb、gdb 插件、exploitdb |
| `activate.sh` | 唯一入口 |
| 字典/模板 | 在 `/home/luyx/ctf-kb/` 与 `~/nuclei-templates`，不在 ctf-tools 内 |

`bin/` 的 wrapper 分几类，坏了先看指向：

1. **conda 入口**：`pwn`、`checksec`、`angr`、`sqlmap`、`impacket` 系列在 `ctf-env/bin`，由 PATH 提供。
2. **wrapper 转发**：`ropper`、`ghidra`、`ghidra-analyze`、`whatweb`、`medusa`、`zsteg`、`one_gadget` 等，脚本里写死 `ctf-env/` 或 `tools/` 的绝对路径。
3. **Go 静态二进制**：`go/bin` 下的工具自包含，最稳。
4. **Ruby gems**：`ctf-env/share/rubygems`（one_gadget、seccomp-tools、zsteg），wrapper 会设 `GEM_HOME`。
5. **宿主旧工具**：`rizin`、`hashcat`、`nmap`、`hydra` 来自 `~/.local/bin` / `.dsh` toolkit，不归 ctf-tools 管；`john` 已换成 `bin/john` 的 jumbo 1.9.0（解包 Kali `john` + `john-data`，配本地 `john.conf`）。

不要单独拷 `bin/` 到别处；wrapper 用绝对路径指向 `ctf-env/` 与 `tools/`。

## 字典 / 模板

```bash
WL=/home/luyx/ctf-kb/wordlists
$WL/rockyou/rockyou.txt                                   # 14,344,392 行
$WL/SecLists/Discovery/Web-Content/common.txt
$WL/SecLists/Discovery/Web-Content/raft-medium-directories.txt
$WL/ctf-micro/                                            # CTF 定向精简字典
```

nuclei 模板默认目录 `~/nuclei-templates`（约 1.4 万，已软链到 `.dsh` toolkit）；知识库里另有一份 `/home/luyx/ctf-kb/web/nuclei-templates/`。

## 已知不可用 / 需注意

| 项 | 状态 |
|---|---|
| `medusa` | 2.3，SSH 模块未启用；SSH 爆破用 `hydra` |
| `sqlmap` | 激活后 1.10.11（ctf-env）；不激活是 `~/.local/bin` 的 1.9.6 |
| `binwalk` | 激活后 3.1.0（Rust）；不激活可能落到旧 Python 包装器，报 `CS_ARCH_AARCH64` |
| `pycdc` | 已装：`bin/pycdc` 反编译、`bin/pycdas` 反汇编（源码构建）；仍失败时用 `pydisasm` |
| `sage` | 已装 10.10（ctf-env）；RSA/格攻击可直接用 |
| `gowitness` | chromium 在 `/usr/bin/chromium`，截图可用；初始化失败就退回 `httpx -title -tech-detect` |
| `nuclei-templates` | `~/nuclei-templates` 已就绪，不需要 `-update-templates`；用 `-t` 限定子目录可大幅缩短启动 |
| `amass` | libpostal 数据缺失，子域枚举不受影响 |
| `seccomp-tools` | `dump -p PID` 需 CAP_SYS_ADMIN；改用 `dump ./binary` |
| `libc-find` / `libc-identify` 等 | wrapper 已修好（会 cd 到 `libc-database` 执行），但 `db/`、`libs/` 为空，无符号可查 | 先 `libc-add <libc.so>`，或拉上游 db |
| `stegano` | 没有 `steganography` 命令；用 `stegano-lsb` / `stegano-red` |
| `crackmapexec` / `nxc` | 未安装；用 impacket 全套 + `certipy` |
| `bulk_extractor` / `jphide` / `mp3stego` | 未装 |
| `pwn --version` | 不是有效参数；用 `pwn version` |

## 网络

- 本机默认没有预置代理变量；网络需要代理时自行 `export http_proxy=... https_proxy=...`。
- GitHub codeload 慢且易断；需要新工具时优先走清华 TUNA / 阿里云镜像、PyPI 清华、`goproxy.cn`、`ghproxy.net`、Kali 源。
- nuclei 模板本地已有，不要跑 `-update-templates` 等外网更新。

## 安全边界

这些工具只用于 CTF 比赛、授权靶场和自己的实验环境。不碰无授权的真实目标。

## 与其他 skill 的分工

- `ctf-kb`：找 **payload、POC、vulhub 靶场、利用技巧**（知识）
- 本 skill：**跑工具**（执行）
- 需要“某个漏洞怎么打”→ 先查 `ctf-kb`；需要“用什么命令打”→ 查这里
