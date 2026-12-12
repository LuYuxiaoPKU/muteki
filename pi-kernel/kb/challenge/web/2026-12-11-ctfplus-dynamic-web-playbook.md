---
title: 动态容器 web 题的四种实打手法：日志投毒包含、WAF 字节绕过分隔、JWT 弱密钥配竞争上传、pop 链复用
category: web
source_run: run-0033
date: 2026-12-11
tags: [PHP, LFI, php://filter, 日志投毒, WAF 绕过, JWT, 竞争上传, 反序列化, pop 链]
---

## 题目特征

平台动态容器题（`challenge/start` 起一个 `<port>-<uuid>.challenge.ctfplus.cn`），多数是 PHP/Go 小站：一个上传页、一个包含点、一个登录。**先起容器看源码**——很多题直接把 `index.php` 用 `highlight_file` 回显，或者附件里就有源码，看源码能省掉一半试错。

## 关键步骤

### 一、LFI + 日志投毒（最常见的"包含但没得读"）

1. 找到包含点（`include/require`，参数可控）。
2. 若允许 `php://filter`，直接用 `write=` 链把 PHP 写进一个**一定存在且可写**的文件：

   ```
   ?file=php://filter/write=convert.base64-decode/resource=/var/log/nginx/access.log
   ```

   请求行里带上 base64 编码的 `<?php ...?>`（base64-decode 会忽略非法字符，所以 UA/路径里塞就可以）。
3. 再 `include` 同一个日志文件落掉 `<?php ?>` 之外的噪声，执行到自己的代码。
4. 读 `/flag` 之前先看 `phpinfo()`/`getenv()`：本题 flag 在环境变量里而不是文件里。

### 二、命令注入被 WAF 拦：用非 ASCII 字节当分隔符

题目把输入拼进 `nmap` 命令，WAF 正则拦 `-iL /flag` 这类组合。实测有效：把分隔符换成 **`%fa`（0xFA）**——PHP 侧当成分隔符，正则会话看不到 ASCII 空格/分号，命令仍被拆开执行。

验证顺序：先 `%fa;id`，通了再换成读文件；不要一上来打 flag，WAF 命中一次可能触发封禁。

### 三、JWT 弱密钥 + 竞争上传

- Go/PHP 小站的 JWT 常用 HS256 且密钥是弱口令（试 `123456`、`secret`、题目名）；伪造 `{"username":"admin"}` 即可过登录。
- 拿到 admin 后如果 flag 是"上传的文件被读"这类，需要**竞争**：一边循环上传覆盖，一边高频请求 `/flag`。平台题解里会写"这个脚本不行，要多跑几次"——这是常态，不是脚本错。

### 四、反序列化：源码一致时 pop 链可以直接抄

容器源码与公开 writeup 里的题目**完全一致**（同一套 `lover` pop 链）时，`?data=` 的 payload 原样可用。判断方法：先比对源码里的类名、魔术方法、属性名；一致就抄，不一致就必须自己从 `__destruct`/`__wakeup` 重建链。

## 可复用命令

```bash
# 起容器并拿地址
curl -s -X POST https://www.ctfplus.cn/api/challenge/start -H "Authorization: $TOKEN" \
  -H 'content-type: application/json' -d '{"problemId":<id>}'

# 源码自曝时先把源码存下来
curl -s "$BASE/" | sed -n '/<code>/,/<\/code>/p' > index.php.src

# LFI 读日志前先确认权限与存在性
curl -s "$BASE/?file=/var/log/nginx/access.log" -o /dev/null -w '%{http_code}\n'
```

## 踩坑 / 失败路径

- **先盲打 payload 后看源码**：这批量题里至少三道是 `highlight_file(__FILE__)` 直接给源码，盲打纯浪费。
- **以为一次提交就解完**：同题两份副本要各起容器各提交，第一次提交正确后另一份 `isSolved` 还是 false。
- **竞争上传只跑一次**：成功率纯看运气，脚本要循环 + 并发，观察 `isCorrect` 再停。
- **环境变量当文件**：`/flag` 不存在不代表没 flag，`getenv('GEEK_FLAG')` 这类也要看。
