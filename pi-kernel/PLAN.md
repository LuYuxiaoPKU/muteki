# muteki-pi：muteki 架构 + pi 单一内核

> **状态（执行后补记）** 这是执行前的计划书，保留作决策记录。实际落地与本文的
> 差异以 `MANIFEST.md` 为准，主要有三处：
>
> 1. **没有做 `patches/` + apply-patches.sh**：改成了 `deletions.txt` +
>    `scripts/replay-deletions.sh`（记录删除）加 `MANIFEST.md`（记录改动），
>    因为合并时真正需要机器重放的是删除，改动逐条看清单更快。
> 2. **`vendor/upstream-tcode` 没有裁剪**（`MANIFEST.md` N1）：它是第三个上游，
>    裁剪只换来编译期整洁，却留下永久合并成本。
> 3. **pi 已从 1.7.0 升到 1.8.0**：走的是本文设计的门禁流程（`pi-sync.sh` →
>    `probe.sh` → `smoke.sh` → `compat/e2e.py`），过程记在 `compat/VERSIONS.md`。
> 4. **pi 自源码构建、并完全内置**（`MANIFEST.md` K3/K4/K5）：源码 vendor 在
>    `vendor/upstream-pi`（pin 到 tag/commit），由 `scripts/pi-build.sh` 构建进
>    `pi-home`；内核引擎不再回落到 PATH 上的 pi；每个 pi 子进程都拿到
>    `PI_CODING_AGENT_DIR` 下的自有目录；发布包（web / macOS）携带运行时，
>    `scripts/pi-node.sh` 可把 Node 也一并纳入。

> 目标仓库：`/home/luyx/muteki-pi`　源仓库：`/home/luyx/muteki/muteki`

## 0. 勘察结论（已验证，非推测）

| 项 | 结论 |
|---|---|
| 源码位置 | `/home/luyx/muteki/muteki`（不是 `muteki/` 顶层，顶层只是外壳） |
| git | `origin=LuYuxiaoPKU/muteki`、`upstream=FishCodeTech/muteki`，分支 `main` 干净，HEAD `91aca69` |
| 工作树 | 14G，其中 `.state`/`.cache` ≈ 12G，git 跟踪内容 1.4G + `.git` 71M |
| 规模 | Rust 415 文件 / 32.3 万行；`crates/server/src` 14M；前端 React+TSX（`apps/frontend`） |
| 内核 pi | **已存在**：`vendor/upstream-tcode/crates/agent/src/pi.rs`（2416 行），`ProviderKind::Pi`，走 `pi --mode rpc` JSONL stdio 持久会话 |
| 引擎抽象 | descriptor 驱动：`crates/server/src/agent_runtime/descriptors.json` 共 **11 个引擎**：codex / claude / cursor / grok / opencode / **pi** / kimi / omp / devin / droid / agy |
| 引擎接入层 | `native_drivers.rs` + `native_drivers/*`（agy/cursor_sdk/droid/kimi/omp/opencode）、`catalog.rs`、`translate.rs`、`credentials.rs`、`host_login.rs`、`version_policy.rs` |
| vendored 上游 | `vendor/upstream-tcode`（Tryanks/tcode 的 agent/core/protocol/term）、`vendor/upstream-nsh`，被 git 跟踪（698 文件） |
| 本机 pi | **1.7.0**，托管安装 `/home/luyx/.pi/agent/install/releases/1.7.0`，包 `@earendil-works/pi-coding-agent` 28M，带 `dist/index.js` SDK 与 `./rpc-entry` |

结论：内核 pi 不需要再造，要做的三件事是 **① 单一引擎化 ② 接入指向内部 pi ③ 让两条上游的跟进成本降下来**。

## 1. 目标拆解

- **A 落地**：把源仓库整份复制到 `/home/luyx/muteki-pi`，保留 `.git`、完整历史、双 remote。
- **B 单一内核**：只留 pi，删掉其余 agent 的接入入口与实现。
- **C 双上游低摩擦**：`LuYuxiaoPKU/muteki ← FishCodeTech/muteki` 与 `pi 1.x` 都能低成本跟进。

### 约束（决定方案形态）

1. 对上游 muteki 的 diff 必须**少而集中**，否则每次 `git merge upstream/main` 都要重新解冲突。
2. 因此把所有改动分成两类，分别用不同手段管理：
   - **补丁型**（改上游已有文件）→ 逐条登记进 `pi-kernel/MANIFEST.md`，冲突时按登记重打。
   - **删除型**（删上游文件）→ merge 时天然不冲突或可用 `git rm` 脚本重放，做成可重放脚本。
3. 不引入新语言、不换构建系统，沿用 cargo workspace + Vite。

## 2. 目录与分支

```
/home/luyx/muteki-pi/
├── .git/                     # 完整历史，origin/upstream 双 remote
├── (muteki 原样内容)
└── pi-kernel/                # 新增：我们自己的全部资产（不碰上游目录）
    ├── README.md             # 架构说明 + 为什么这样切
    ├── MANIFEST.md           # 改动登记表：每条补丁/删除的理由与重放方式
    ├── UPSTREAM.md           # 两条上游的同步 runbook
    ├── pi.lock.json          # pin 的 pi 版本 / tarball sha256 / rpc 协议版本
    ├── patches/              # 冲突高危补丁的原样副本（可 git apply 重放）
    ├── scripts/              # pi-sync.sh / replay-deletions.sh / verify-single-engine.sh
    └── compat/               # pi rpc 协议探针 + 版本兼容矩阵
```

分支：`main` 保持上游镜像（不提交），`pi-kernel` 为工作分支。

## 3. 执行阶段

### 阶段 1 · 仓库落地
1. `rsync` 复制，排除 `.state/ .cache/ node_modules/ target/ dist/ .muteki/ .playwright-cli/`
2. `git checkout -b pi-kernel`
3. 建立 `pi-kernel/` 骨架与三份文档

**验收**：`git status` 干净、`git remote -v` 有 origin+upstream、`git log` 历史完整。

### 阶段 2 · 单一引擎门（行为层：产品上只剩 pi）
这是"接入入口"的正面命中点，改动最小、收益最大。

1. `descriptors.json`：只保留 `pi` 一个 descriptor
2. `descriptors.rs`：
   - `binary()` 的 match 收敛到 `pi`（删除 10 个分支）
   - `native()` 收敛到 `pi.rpc`
   - `CustomTransport` 枚举删除、`NativeTransport::Custom` 分支收敛
3. **护栏**：新增单测断言「已加载引擎集合 == `["pi"]`」——上游 merge 若把引擎带回来，测试立刻红，而不是悄悄恢复多引擎。
4. 前端：引擎列表来自 descriptor，先实测是否还有硬编码（已定位 17 个文件提及 opencode，逐个判定是否需要改）

**验收**：server 编译通过并能启动；引擎列表接口返回 `["pi"]`；前端选择器只剩 pi。

### 阶段 3 · 实现层删除（物理裁剪）
1. 删 `crates/server/src/agent_runtime/native_drivers/{agy,agy_children,cursor_sdk,droid_events,kimi,omp_events,opencode,opencode_session}.rs`
2. 删 `vendor/upstream-tcode/crates/agent/src/{acp,acp_session,acp_vendor,claude*,codex*,cursor*,grok*}.rs`，`lib.rs` 收敛为 pi + process + 共用类型
3. `vendor/upstream-tcode/crates/core`：`ProviderKind` 收敛到 `Pi`（tcode 上游文件 → 登记为 patch）
4. 删 `packages/cursor-sdk-worker`
5. 修所有调用点，直到 `cargo check` 通过；前端 `tsc` 通过
6. **每删一块独立 commit**，便于上游新增引擎时按块重放

> 兜底：若某个模块删除后牵连面过大（例如 `translate.rs` 里 claude/codex 的事件翻译被共用），则保留代码但用 descriptor 门挡住，登记进 `MANIFEST.md` 标为「保留未接入」。**不为了删而破坏可编译性**。

**验收**：`cargo check -p muteki-server` 干净；`grep` 确认无其它引擎的可达入口。

### 阶段 4 · 内部 pi（接入只指向内部 pi）
1. `pi-kernel/pi.lock.json`：pin 版本 `1.7.0` + npm 包名 + tarball sha256 + 我们依赖的 rpc 消息集
2. `pi-kernel/pi-home/`（`.gitignore`）：provision 出来的托管安装（自带 node，不依赖系统 PATH）
3. `descriptors.rs` 的 `BinarySpec` 解析顺序改写：
   `pi-kernel/pi-home/bin/pi` → `MUTEKI_PI_BIN` → `known_good` → `PATH`
4. `pi-sync.sh <version>`：安装指定版本到 `pi-home` 并原子切换 `current`
5. **协议探针** `pi-kernel/compat/probe`：spawn `pi --mode rpc`，校验 `get_state` / `get_available_models` / 一轮最小 prompt 的字段形状；作为版本升级的闸门

**验收**：在**没有** `~/.local/bin/pi` 的环境假设下，server 仍能解析到 `pi-kernel/pi-home/bin/pi` 并跑通一次会话。

### 阶段 5 · 验证与文档
1. `cargo check` / 关键单测
2. 前端 build
3. 冒烟：启动 server → 一次 pi 会话
4. `UPSTREAM.md` 的两条流程各自配套一个可执行脚本

## 4. 双上游同步策略（本方案的核心价值）

**muteki 上游**（`git merge upstream/main`）
- 冲突面被刻意压到 4 处：`descriptors.json`、`descriptors.rs`、`vendor/.../agent/src/lib.rs`、`vendor/.../core/src/{lib,settings,provider_colors}.rs`
- 开启 `git rerere`，并用 `pi-kernel/patches/` 存档这 4 处补丁；冲突时 `git checkout --theirs` + `scripts/apply-patches.sh` 重打
- 删除型改动用 `scripts/replay-deletions.sh`（判定文件存在即删），merge 后跑一次

**pi 上游**（版本升级）
- 改 `pi.lock.json` → `pi-sync.sh` → 跑 `compat/probe`
- 探针绿 → 直接提交；探针红 → 在 `compat/VERSIONS.md` 记下差异，在 adapter 加兼容分支，**不阻塞**主流程

**为什么这样能"更有效"**：把"接受上游更新"从「手工重解一遍大改」变成「跑 3 个脚本 + 看一个测试红绿灯」。

## 5. 风险与对策

| 风险 | 对策 |
|---|---|
| 阶段 3 删除面过大，一天内无法收敛 | 分块 commit，随时停在可编译状态；不达标模块降级为「保留未接入」并登记 |
| 上游 merge 把删掉的引擎带回来 | 阶段 2.3 的单测护栏 + `replay-deletions.sh` |
| pi rpc 协议随版本漂移 | 阶段 4.5 协议探针 + 兼容矩阵，先测后升 |
| 14G 工作树复制耗时/占盘 | 只复制 git 跟踪内容 + `.git`，排除 `.state/.cache/node_modules/target` |
| 本机已有 `~/.local/bin/pi`，掩盖"内部 pi"未生效 | 验收时用隔离 PATH 验证解析优先级 |

## 6. 立刻开始的第一步

阶段 1（复制 + 分支 + 骨架）→ 阶段 2（单一引擎门）。这两步当天可完成并可验收；阶段 3/4 按块推进。
