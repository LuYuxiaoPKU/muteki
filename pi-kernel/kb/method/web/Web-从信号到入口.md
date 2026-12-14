---
title: Web 题主线：从页面信号到第一个可控入口
category: method/web
source_runs: run-0007, run-0033, run-0041, run-0043, run-0045, run-0055, run-0059, run-0063
date: 2026-12-15
tags: [web, 源码泄露, 文件读取, 反序列化, 模板注入, SQL注入, SSRF, XSS, 上传, JWT, 取旗, 前端校验]
---

## 适用信号

- 题目给的是 URL（`http://<host>:<port>/`）或需要先 `start` 容器才给地址；
- 页面是登录框、上传框、搜索框、`?file=` / `?url=` / `?page=` 这类参数；
- 有源码包（PHP/Python/Node/Java），或页面 `highlight_file` / 报错栈直接给文件路径；
- 上传 PDF/文档并回显「提取文本」，功能列表出现 XFA/动态表单/元数据——先想 XFA XXE（`r505`）；
- Cookie 里有 JWT、session、签名串；响应头有反向代理、框架版本；
- 页面是文件管理器，列表里某条 `disabled=true`/`locked` 点不动；或 `/robots.txt` 指向 `robotx.txt` 之类的凭据备份。

## 30 秒判断

1. **有没有源码**：先试 `index.php~`、`.git/HEAD`、`www.zip`、`composer.json`、`/readme.md`、报错栈、`highlight_file`。有源码就把「过滤在哪一层」看穿，比盲打省十倍时间。
2. **输入点归哪类**：文件路径（include/readfile/file_exists）、命令拼接（system/popen/curl）、模板渲染（Jinja/Twig/EJS）、反序列化（unserialize/pickle/readObject）、SQL、SSRF、上传。同一题常有多层，按「最接近 flag 的 sink」排优先级。
3. **过滤是什么语义**：黑名单词、只转义双引号、`str_replace` 只跑一次、正则只允许无参函数（`[^\s\(\)]+?\((?R)?\)`）、长度上限。语义决定用双写、`....//`、`attr` 拼接还是 `scandir(getcwd())`。
4. **有没有回显**：能回显就走读文件；不能就先建通道（报错、布尔、时间、写静态目录、OOB）。无回显不代表没打中。
5. **字段只是前端状态吗？** `disabled/hidden/locked` 这类字段先看服务端接口是否真的校验：直接重放 API 往往比改 DOM 快（`r524`）。

## 标准流程

1. **侦察**：`curl -i` 看 Server/框架/Cookie；目录扫描只打 `/.git/`、`/backup`、`/api`、`/console` 这几类高价值路径；有容器先 `POST /api/challenge/start` 拿地址（见 `[[platform/ctfplus-取题与提交]]`）。
2. **定位入口**：把每个参数标成「读/写/执行/请求」四类，优先挑能直接读到文件或能反射输入的。PHP 源码题按源码逐行对过滤（例：`challenge/web/2026-12-11-fat-free-framework-unset-eval` 的 `unset($f3->$a)` 属性名注入）；没有源码就按报错栈和响应差异推断。
3. **确定过滤层**：构造最小对照——同一 payload 换大小写/编码/双写/换行，看哪一版被拦，反推过滤实现；RCE 类先确认能否 `system('id')`，文件类先确认能否读 `/etc/passwd`。
4. **打通第一段**：文件读取 → 读源码/配置/`/proc/self/environ`；命令执行 → 先 `id` 再找 `/flag`、环境变量、SUID；反序列化 → 先弹一个可控对象，再串 POP 链（`[[t001-php-pop-chain]]`）。
5. **扩大到 flag**：`ls -la /`；`/flag` 读不到就查环境变量、SUID（`file -m /flag /etc/passwd`）、进程 fd；容器题 flag 常在 `FLAG` 环境变量或 `/flag`。
6. **提交并记录回执**：判题字段与包装变体见 `[[platform/ctfplus-取题与提交]]`；本仓库的 `kb/challenge/web/` 里每道题都记了当时的链与坑。

### 上传支线：先判 handler，再判后缀

- 白名单只查扩展名时，双扩展名（`a.jpg.php`、`a.php.jpg`）取决于 Apache/PHP 的 handler 顺序，不是看文件名长度；先传一个探针看响应。
- 上传目录允许写 `.htaccess` 时，`AddType application/x-httpd-php .jpg` 或 `SetHandler` 能把图片当 PHP 执行（`t070-lfi-filter-chain`）。
- 能写文件但不能直接访问时，用 `zip://`/`phar://` 包含刚上传的包（`c011-php-deser-bypass`、`t003-phar-deser`）。
- 上传的是 PDF/Office 且后端会解析/提取文本：先看解析器和 XFA/XXE 面；PDF 的 XFA 在 `/AcroForm` 的 `/XFA` 流里，放外部实体可读 `/flag`（`r505`，Apache Tika CVE-2025-66516）。

### PHP 源码与类型支线：先看 extract/松散比较

- `?source=1` / `?source=source` 常直接 `highlight_file(__FILE__)`；拿到源码先搜 `extract($_POST, EXTR_OVERWRITE)`、`import_request_variables`、`parse_str` 无第二参数、`$$key`，这些都能改写局部变量（run-0055 P9189：`role=admin` 直接读 `CTF_FLAG_FILE`，卡片 `r508`）。
- PHP7 的三关连招：非数字串 `==0`（`a=abc`）、0e 幻数 md5 对（`240610708`/`QNKCDZO`）、数组 `md5===null`（`d[]=1&e[]=2`）；PHP8 下第一关（`0=="abc"`）和第三关（`md5(array)` 抛 TypeError）语义变了，先看版本（卡片 `r509`）。
- 隐藏域/属性题不要只 curl 源码：真值可能由 headless Chrome 渲染，用 CSS 属性选择器 `[value^=...]` 逐位外带；同一次 page-load 每个候选换一个属性，否则级联只保留最后一条 `url()`（卡片 `r510`）。
- Java/Spring 的 `/admin/ping` 一类参数：黑名单常漏 `\n`，正则用 `find()` 而非 `matches()`，`target=127.0.0.1%0Aid` 即可换行注入；`/fetch` 只校验初始 host 时，用短链 302 绕重定向（卡片 `r514`）。

### 备份文件与前端属性支线

- `/robots.txt` 里的 `Disallow:` 常指向凭据备份（示例 `/robotx.txt` 给出 internal credential backup）；先读它再考虑爆破。
- 登录后列文件接口（示例 `/api/files`）返回 `disabled=true` 的敏感条目时，**直接请求 `GET /api/files/<id>`**；示例服务端只把 `disabled` 当按钮属性，不校验锁，登录 cookie 就够（`r524`）。

### 反序列化过滤：先判黑名单覆盖面

- Java 原生反序列化入口返回 `Class not permitted` 时，先分「精确类名黑名单」还是「白名单/JEP290 全局过滤」：用基本类型与 URLDNS 对照，基本类型能过多半是黑名单。
- 只 hook `resolveClass` 的字符串黑名单可被数组描述符 `[L...;` 和真实 `Proxy` 的接口名（走 `resolveProxyClass`）绕过；`sun.reflect.annotation.AnnotationInvocationHandler` 等未必在黑名单（`r521`）。
- 绕过过滤≠能利用：还要有能接上 sink 的 gadget 链；线上只放行 URLDNS/基本类型时，如实判「过滤绕过成立但不可利用」，不要把 `Task processed successfully` 当命令执行。

### 云与环境支线：元数据是入口，凭证是跳板

- 有 SSRF/`config_url`/`import_url` 时先探元数据：`169.254.169.254/latest/meta-data/`（AWS）或编排内网里的 `metadata` 主机名；配额/角色列表 → `iam/security-credentials/<role>` 拿 `AccessKeyId/SecretAccessKey/Token`。
- 拿到临时凭证后优先用**应用自己的接口**（`/explorer`、`/files`）列 bucket，而不是另装 SDK；目标常是 `.../flags/runtime/flag-<hex>.txt`。
- 响应形态由解析参数决定（例如 `parse_mode=json` 与 `text` 会把同一份元数据包成不同结构），选错会以为字段不存在（卡片 `t006-ssrf-gopher-redis` 的云分支）。

## 常见岔路与误判

- **把页面 SSRF 当内网服务打**：先确认目标真的会发请求（DNSLog/自建监听），再谈打内网；回环黑名单只挡字面串时用整数/八进制写法（`c012-ssrf-loopback-notation`）。
- **拿到「能执行」就以为结束**：执行用户、`disable_functions`、`open_basedir`、`NoNewPrivs`/`CapEff=0` 都会让你读不到 `/flag`（`t046-nonewprivs-setuid-deadend`）。
- **无参数 RCE 硬塞参数**：正则只允许 `func()` 时，任何字面量都不放行，走 `scandir(getcwd())` / `next(next(...))`（`c016-no-param-rce`）。
- **过滤是「替换删除」却只加空格**：双写才有效；`extractvalue` 报错有 32 字符上限，按 15 字节 hex 分块。
- **JWT 三态混用**：`none`、泄露 secret、RS256→HS256 是三种不同前提，先看服务端信不信 header `alg`（`c002-jwt-three-state`）。
- **渲染型回显**：XXE 被渲染进图片时，响应里 grep 不到内容，必须 OCR（`c017-svg-xxe-render-ocr`）。
- **把登录页的「已解题目恒真」当验证**：平台侧回执不可信时，只能靠真 flag 形态/文件内容判断（`[[platform/ctfplus-取题与提交]]`）。
- **列表字段 `disabled=true` 就去改 DOM**：服务端可能完全不校验，直接 GET `/api/files/<id>` 更快（`r524`）。
- **看到 `Class not permitted` 就判白名单无解**：先测 `[L...;` 数组描述符与 `resolveProxyClass`；但绕过成立后仍要有链，不能直接宣布 RCE（`r521`）。

## 命令清单

```bash
# 指纹与源码泄露
curl -i http://<TARGET>/
for p in index.php~ .git/HEAD www.zip backup.zip composer.json readme.md robots.txt; do
  echo "== $p"; curl -s -o /dev/null -w '%{http_code} %{size_download}\n' "http://<TARGET>/$p"
done

# robots.txt 指向的备份/凭据文件与文件列表重放
curl -s http://<TARGET>/robots.txt
curl -s http://<TARGET>/api/files -H "Cookie: <session>"
curl -s http://<TARGET>/api/files/<disabled-id> -H "Cookie: <session>"

# 文件读取 / 路径穿越
curl -s 'http://<TARGET>/?file=....//flag'
curl -s 'http://<TARGET>/index.php' --data 'file=/proc/self/environ'

# 无参数 RCE（只允许 func() 时）
curl -s 'http://<TARGET>/?var=show_source(next(next(next(scandir(getcwd())))))%3B'

# PHP 反序列化：本地生成 payload 再打
php -r 'echo serialize(new X());' | curl -s --data-binary @- 'http://<TARGET>/'

# 命令执行过滤探测
curl -s --get --data-urlencode 'cmd=cat /flag' 'http://<TARGET>/run'
curl -s --get --data-urlencode 'cmd=cat${IFS}/flag' 'http://<TARGET>/run'

# 容器与提交（ctfplus / CTF2 两套，见平台笔记）
ctf2 call user_get_practice_id_challenges_challengeid --param id=<GID> --param challengeId=<CID>
```

## 相关卡片与案例

- 源码层与反序列化：`c001-php-source-trick-matrix`、`c011-php-deser-bypass`、`t001-php-pop-chain`。
- 注入与绕过：`t005-sql-tamper-bypass`、`c014-bash-func-env-injection`、`c015-curl-writeout-file-read`。
- 原型链 / SSTI / JWT：`c013-flask-proto-config`、`c003-ssti-four-state`、`c002-jwt-three-state`。
- SSRF / XSS：`c012-ssrf-loopback-notation`、`t006-ssrf-gopher-redis`、`t065-web-xss-csp-bypass`。
- 文件与 XXE：`t070-lfi-filter-chain`、`c016-no-param-rce`、`c017-svg-xxe-render-ocr`、`r505-pdf-xfa-xxe-tika`。
- PHP 源码/类型/CSS：`r508-source-extract-overwrite`、`r509-php7-loose-compare-trio`、`r510-css-attribute-oracle`、`r514-javamix-ping-newline-ssrf-redirect`、`r524-web-disabled-attribute-not-auth`、`r521-java-deser-resolveclass-denylist`。
- 实例丢失/网关侦察：`r507-challenge-gateway-pprof`。
- 平台语义：`r101-two-ledgers-ctf2-ctfplus`、`r401-ctf2-submit-receipts`、`r303-platform-rejects-correct-answer`。
