---
title: JWT 弱密钥 + 四文件拼口令 + 缓存竞态：admin 上传后抢 /flag 窗口
category: web
source_run: run-0049
date: 2026-12-13
tags: [JWT, HS256, 弱密钥, 越权, 上传, CSRF, 缓存竞态, PHP]
---

## 题目特征

登录页把一个「计算器/文件管理」式的 Yaklang 应用挡在后面。首页 HTML 注释泄露：

```
访客密码  password 123456
/flag?pass=123456
```

但 `123456` 只是登录口令，直接打 `/flag?pass=123456` 返回 400「验证失败呀！」——这是
诱饵。登录后 `/upload` 页面提示：

```
管理员为了保护 flag 不被发现，将密码设置为 4 个文件内容相连....
文件系统每隔一段时间会清空文件...
```

也就是说，`/flag` 的口令不是某个固定字符串，而是**管理员命名空间下 4 个缓存文件的内容
拼接**。攻击面因此从「猜口令」变成「以 admin 身份写 4 个文件，并在缓存清空前打
`/flag?pass=`」。

> 本题的最终并发链来自 YakProject 官方题解；本地只把前半链（JWT 爆破、admin 伪造、
> 上传命名、缓存清空）跑通，实例在最后阶段 502，flag 未在线复核。

## 关键步骤

### 1. 登录与 JWT 爆破

`POST /login` 只收 JSON；`guest/123456` 返回 200 并下发 `jwt-token`。JWT 是 HS256，
payload 只有 `username/exp`。用 guest 的 token 跑：

```bash
hashcat -m 16500 jwt.txt /usr/share/wordlists/rockyou.txt
```

本题密钥就是 `123456`（和访客口令相同）。改 payload 保留原签名、或 `alg=none`，都会
400；用密钥重签 `{"username":"admin","exp":...}` 后，`/upload`、`/file-list`、
`/new-csrf-token` 全部从 401 变 200。

### 2. 上传链路：CSRF + 命名规则

- `GET /new-csrf-token`（带 admin JWT）返回 88 B token，并下发 `yak_csrf` cookie，
  `Max-Age=10`；表单里的 `yak-token` 与它同值。
- `POST /upload` 是 multipart：文件字段名必须是 `filename`，另有 `yak-token` 字段。
  成功返回「上传成功」；字段名改 `file` → 500；CSRF 不对 → 403。
- 服务端自己决定保存名：`cname` 是全局递增的 `%03d.key`，保存名是
  `<JWT 里的 username>-<cname>`。客户端传 `cname/name/path` 都被忽略。
- `username` 未过滤：`../trav` 能写到缓存目录的父目录（`a/b` 因目标子目录不存在而
  500）。本题不需要路径穿越。

### 3. 写 4 个文件并抢窗口

用 admin JWT，循环做：

```
GET /new-csrf-token        -> yak_csrf + body token
POST /upload               -> 文件内容 1
GET /flag?pass=1111        -> 四个 1 相连
```

四个文件内容都设为 `1`，所以**不用管拼接顺序**，`1111` 是唯一候选。文件系统约每 30 秒
清空一次；单线程「上传 4 个再打」经常在窗口外。官方题解用 Yakit 序列，20 并发、循环
500 次；Python 等价是 20–30 个 worker，每个 worker 循环 `token→upload→flag`，命中即停。

## 可复用命令

```bash
P=http://127.0.0.1:7897
H='http://<CHALLENGE_HOST>'
J=jar.txt

# 1) 登录
curl -s -x $P -c $J -X POST "$H/login" \
  -H 'Content-Type: application/json' \
  -d '{"username":"guest","password":"123456"}'

# 2) 从 cookie 取 jwt-token，爆破 HS256
hashcat -m 16500 jwt.txt /usr/share/wordlists/rockyou.txt

# 3) 伪造 admin（自写 HS256 重签脚本）
python3 jwt.py admin > admin.jwt

# 4) 取 CSRF 并上传
T=$(curl -s -x $P -b $J -c $J "$H/new-csrf-token")
printf 1 > 1.txt
curl -s -x $P -b $J -c $J -F 'filename=@1.txt' -F "yak-token=$T" "$H/upload"

# 5) 立刻打口令
curl -s -x $P "$H/flag?pass=1111"
```

并发骨架：

```python
# 20-30 workers; each loop: GET /new-csrf-token -> POST /upload (content b"1")
# -> GET /flag?pass=1111; stop on a non-400 body
```

## 踩坑 / 失败路径

- **把 `123456` 当 flag 口令**：它只用于登录；`/flag?pass=123456` 固定 400。
- **只伪造 admin 不写文件**：`/flag` 读的是 admin 命名空间下的 4 个文件，空目录只会
  400；先上传再打。
- **CSRF 复用**：`yak-token` 约 10 秒失效，必须每次上传前重新取。
- **把 `/file-list` 的 500 当权限错**：空目录/不可读都返回
  `Failed to read cache directory`；缓存清空后这就是正常状态。
- **用 guest 看 admin 文件**：目录按用户隔离；guest 的 `/file-list` 看不到 admin-*。
- **单线程上传+猜**：缓存清空周期约 30 秒，单线程容易在窗口外；用并发，但并发过高
  会把实例打到 502。
- **把 WP 的 flag 当在线验证**：本题最终链来自官方题解，实例在并发阶段 502；写报告
  时必须标 provenance，不能写成 `result:true`。
- **去 GitHub 找源码**：`yaklang/yaklang/tree/geek2023` 已 404；`repo_tree.json` 只是
  GitHub API 的 rate limit 报错，不是源码树。

相关方法：[[Web-从信号到入口]]（登录页/注释/上传链路的入口路由）。
