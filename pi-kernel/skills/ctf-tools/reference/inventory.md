# 工具清单（2026-12-01 本机实测；2026-12-03 补装 bkcrack/php/yara/john jumbo）

根目录 `/home/luyx/ctf-tools/`。入口分四处：

| 位置 | 数量 | 说明 |
|---|---|---|
| `bin/` | 58 | wrapper / 二进制 / 软链，转发到 `ctf-env/`、`tools/` 或 `john/` |
| `go/bin/` | 37 | Go 静态二进制 |
| `ctf-env/bin/` | 338 个 pip 包 | Python console scripts（pwntools、impacket、sqlmap…） |
| 宿主 | — | `~/.local/bin`、`~/.dsh/redteam/toolkit`（rizin、hashcat、nmap、hydra…；`john` 已改由 `bin/john` 提供 jumbo） |

使用前 `source /home/luyx/ctf-tools/activate.sh`。版本随安装更新，精确值以 `--version` / `-V` 实测为准。

---

## `bin/`：58 个入口

| 入口 | 实际执行 | 实测版本 / 备注 |
|---|---|---|
| `ghidra` | `tools/ghidra/ghidra_12.2_PUBLIC/ghidraRun` | 12.2，GUI，JDK 25 |
| `ghidra-analyze` | 同上 `support/analyzeHeadless` | 12.2，headless；`-scriptPath` 指本 skill 的 `scripts/` |
| `jadx` | `~/.local/bin/jadx`（宿主旧包装器） | 1.5.7 |
| `dex2jar` | 转发 `d2j-dex2jar` | dex-tools 2.4 |
| `d2j-dex2jar` | `tools/dex2jar/dex-tools-v2.4/d2j-dex2jar.sh` | 2.4 |
| `burpsuite` | `tools/kali-debs/burpsuite/.../burpsuite.jar` | 2026.11.2，GUI，首次需接受许可 |
| `zaproxy` | `tools/zaproxy/**/zap.sh` | 2.17.1，GUI |
| `radare2` / `r2` | `tools/radare2/bin/radare2`（自动设 `LD_LIBRARY_PATH`） | 6.2.6，源码构建 |
| `feroxbuster` | `tools/feroxbuster/feroxbuster` | 2.14.0 |
| `stegseek` | `tools/stegseek/usr/local/bin/stegseek` | 0.6 |
| `outguess` | `tools/outguess/bin/outguess` | 0.4 |
| `zsteg` | gems `zsteg`（`GEM_HOME=ctf-env/share/rubygems`） | gem 0.2.14；`--version` 自报 unknown |
| `one_gadget` | gems `one_gadget` | 2.1.1 |
| `seccomp-tools` | gems `seccomp-tools` | 1.7.1 |
| `pwninit` | `tools/pwninit` | 3.3.3 |
| `ropper` | `ctf-env/bin/ropper`（wrapper 设 `CONDA_PREFIX`） | 1.13.13 |
| `pycdc` | `tools/pycdc/build/pycdc` | 源码构建，反编译 Python 字节码 |
| `pycdas` | `tools/pycdc/build/pycdas` | 源码构建，反汇编 |
| `RsaCtfTool` | `ctf-env/bin/RsaCtfTool` | 源码安装 |
| `jwt_tool` | `ctf-env/bin/python tools/jwt_tool/jwt_tool.py` | 2.3.0 |
| `ysoserial` | `java -jar tools/ysoserial/ysoserial.jar` | 需先激活（要 env 的 JDK） |
| `whatweb` | `ctf-env/bin/ruby tools/whatweb/whatweb` | 0.6.4 |
| `searchsploit` | `tools/exploitdb/searchsploit` | ExploitDB 2026-11-24 快照 |
| `bkcrack` | 预编译二进制（GitHub v1.8.1，Linux x86_64） | 1.8.1；ZipCrypto 已知明文攻击，`-C/-c/-p` 与 `-k/-D` 已实测 |
| `php` / `php8.3` | 静态构建（static-php-cli 8.3.32） | 8.3.32，含 openssl、zip、pdo_sqlite、redis、gd、gmp 等扩展 |
| `yara` / `yarac` | Debian 4.5.2 解包，rpath 指向 `/home/luyx/ctf-tools/yara/usr/lib/x86_64-linux-gnu` | 4.5.2；规则编译与扫描已实测 |
| `john` | 解包 Kali `john` + `john-data`，wrapper 选 `john-avx2-omp` 并加载本地 `john/etc/john.local.conf` | 1.9.0-jumbo-1+bleeding-ea6b98c（AVX2/OMP）；`~/.local/bin/john` 仍是非 jumbo 1.9.0 |
| `zip2john` / `rar2john` / `keepass2john` / `bitlocker2john` / `dmg2john` / `hccap2john` / `putty2john` / `racf2john` / `uaf2john` / `vncpcap2john` / `wpapcap2john` | 同一 jumbo 二进制的 argv0 分发 wrapper | 与 `john` 同版本；`zip2john` 生成 `$pkzip$` 哈希并交给 `john` 已实测 |
| `responder` | 先 `cd /home/luyx/ctf-kb/exploits/responder`，再 `ctf-env/bin/python Responder.py` | 3.2.2.0（源码在 KB） |
| `medusa` | `tools/medusa/bin/medusa` | 2.3；SSH 模块未启用，用 `hydra` |
| `dc3dd` | `tools/kali-debs/dc3dd/usr/bin/dc3dd` | 自报 7.2.646（Kali 包 7.3） |
| `pspy32` / `pspy64` | `tools/pspy/pspy*` | 无版本号 |
| `gdb-gef` | `ctf-env/bin/gdb -ex source tools/gdb/gef.py` | GDB 18.1 + GEF |
| `gdb-peda` | `ctf-env/bin/gdb -ex source tools/gdb/peda/peda.py` | GDB 18.1 + PEDA |
| `gdb-pwndbg` | `~/.local/bin/gdb-pwndbg` → env 内 gdb + pwndbg `gdbinit.py` | 2026.10.28；`.venv` 已按 Python 3.12 重建（156 包），加载 200 条命令 |
| `certipy` | `tools/venvs/certipy/bin/certipy` | 5.1.0，独立 venv |
| `libc-add` / `libc-download` / `libc-dump` / `libc-find` / `libc-get` / `libc-identify` | wrapper：cd 到 `ctf-kb/pwn/tooling/libc-database` 后 exec 对应脚本 | 调用正常；但 `db/`、`libs/` 为空，检索前需 `libc-add` 或拉数据 |
| `glibc-download` | wrapper：`cd ctf-kb/pwn/tooling/glibc-all-in-one/legacy && exec ./download` | 可用；无参数时打印 `Usage: ... id` |

---

## `go/bin/`：37 个 Go 工具

| 用途 | 工具 |
|---|---|
| Web 发现 / 爆破 | `ffuf`、`gobuster`、`katana`、`hakrawler`、`getJS`、`jsluice`、`gf`、`qsreplace`、`dalfox`、`crlfuzz`、`sourcemapper`、`unfurl` |
| 资产 / 侦察 | `subfinder`、`assetfinder`、`amass`、`dnsx`、`naabu`、`httpx`、`httprobe`、`tlsx`、`cdncheck`、`asnmap`、`alterx`、`cloudlist`、`mapcidr`、`uncover`、`gau`、`waybackurls`、`notify` |
| 漏洞扫描 | `nuclei` 3.11.1、`interactsh-client`、`gowitness`、`gitleaks` |
| 内网 | `fscan`、`chisel`、`kerbrute` |
| 隐写 | `jsteg` |

`ffuf -V` 自报 `2.1.0-dev`；其余版本以 `<tool> -version` 为准。

---

## `ctf-env/`：Python 入口（338 个 pip 包）

| 类别 | 入口与版本 |
|---|---|
| Pwn | `pwn` / `checksec` / `cyclic` / `asm` / `disasm` / `shellcraft`（pwntools 4.15.1）、`pwncli` 1.6、`ROPgadget`、`angr` 10.0.7、`z3` 5.3.3.0 |
| 逆向 | `frida` / `frida-trace` 14.13.2、`uncompyle6` / `decompyle3` 3.9.3、`pydisasm` 6.1.3、`pyinstxtractor-ng`、`xortool` |
| Web | `sqlmap` 1.10.11、`arjun`、`flask-unsign`、`mitmproxy` / `mitmdump` / `mitmweb` 12.3.1、`dirsearch` 0.5.0、`binwalk` 3.1.0、`wafw00f` |
| Crypto | `sage` 10.10、`fpylll`、`pari` / `gp`、`sympy` 1.14.0、`gmpy2` 2.3.2、`hashid`、`name-that-hash` 1.11.0、`factordb-pycli` |
| 取证 | `vol` 2.28.2、`pypykatz` 0.6.13、`oletools` |
| 隐写 | `stegcracker` 2.1.0、`stegpy`、`stegano-lsb`、`stegano-red`（**没有** `steganography` 命令） |
| 内网 / AD | impacket 0.13.1 全家桶（`secretsdump.py`、`psexec.py`、`wmiexec.py`、`ntlmrelayx.py`、`GetUserSPNs.py` 等 17 个）、`pypykatz`、`ldd2bloodhound` |
| 基础 | `python` 3.12.16、`pip` 26.2.2、`java` 25.0.2、`ruby` 4.0.10 |

---

## `tools/`：独立二进制 / 源码

| 目录 | 内容 |
|---|---|
| `ghidra/` | Ghidra 12.2 PUBLIC |
| `zaproxy/` | OWASP ZAP 2.17.1 |
| `kali-debs/` | Burp 2026.11.2、dc3dd、medusa 等 Kali 包解包 |
| `radare2/` | radare2 6.2.6（源码构建） |
| `feroxbuster/` | 2.14.0 |
| `stegseek/` | 0.6 |
| `dex2jar/` | dex-tools 2.4 |
| `pycdc/` | pycdc + pycdas（源码构建） |
| `pwninit/` | 3.3.3 |
| `medusa/` | 2.3（SSH 模块未启用） |
| `outguess/` | 0.4 |
| `RsaCtfTool/`、`jwt_tool/`、`ysoserial/`、`whatweb/` | 对应工具源码/JAR |
| `exploitdb/` | ExploitDB 2026-11-24 + `searchsploit` |
| `gdb/` | `gef.py`、`peda/` |
| `venvs/certipy/` | Certipy 5.1.0 独立 venv |
| `pspy/` | pspy32 / pspy64 |

---

## 宿主工具（不在 `bin/`）

| 工具 | 实测版本 | 说明 |
|---|---|---|
| `rizin` | 0.9.1 | `.dsh/redteam/toolkit`，无 decompiler，反编译走 Ghidra |
| `hashcat` | 6.2.6 | `.dsh` 包装器 |
| `john` | 1.9.0-jumbo-1+bleeding | `bin/john`（Kali 包解包 + 本地 config）；`~/.local/bin/john` 旧版非 jumbo |
| `nmap` | 7.95 | |
| `hydra` | 9.5 | SSH 爆破用它（medusa 的 SSH 模块未启用） |
| `sqlmap` | 1.9.6 | `~/.local/bin` 旧包装器；激活后用 ctf-env 的 1.10.11 |
| `vol` | 2.28.2 | `~/.local/bin` 旧包装器；激活后用 ctf-env 的同一版本 |
| `binwalk` | — | `~/.local/bin` 旧 Python 包装器，可能报 capstone 错；激活后用 3.1.0 |
| `tshark` / `tcpdump`、`exiftool` 13.64、`foremost`、`sleuthkit`（`fls`/`icat`/`mmls`）、`steghide`、`ffmpeg` 9.0.0、`pngcheck` 4.0.1、`sox`、`ddrescue`、`imagemagick`、`patchelf`、`upx`、`qemu-user-static` | — | 取证 / 隐写 / 杂项 |

---

## 已知缺口

| 缺项 | 影响 | 替代 |
|---|---|---|
| `libc-database` 数据 | `db/`、`libs/` 为空；`libc-find` / `identify` 无符号可查 | 先 `./add` 本地 libc，或拉上游 db |
| `medusa` SSH 模块 | 未启用（系统 libssh2 为 OpenSSL 构建，缺 GnuTLS 线程安全支持） | `hydra` |
| `crackmapexec` / `nxc` | 未安装 | impacket 全套 + `certipy` |
| `bulk_extractor` / `jphide` / `mp3stego` | 未安装 | `foremost` + `dc3dd` + sleuthkit；隐写用 zsteg/stegseek/outguess |
| `steganography` 命令 | 新版 stegano 包只提供 `stegano-lsb` / `stegano-red` | 用这两个 |
| Volatility Windows 符号 | 首次分析 Windows 镜像需联网拉 PDB | 离线只能做 Linux 镜像 |
| `amass` libpostal 数据 | 地址转写缺失 | 不影响子域枚举 |
| `pwn --version` | 不是有效参数 | `pwn version` |
