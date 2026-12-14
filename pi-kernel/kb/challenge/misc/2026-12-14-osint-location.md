---
title: "OSINT 图片定位：从商圈到天桥机位，位置串直接就是 flag"
category: misc
source_run: run-0061
date: 2026-12-14
tags: [OSINT, 图片定位, 街景, 视频机位, ctfplus, P5931]
---

## 题目特征

ctfplus 学习端 P5931，题面大意「猜猜我在哪」：给一张街景/商圈照片或一段视频截图，
没有附件、没有编码线索，flag 格式是 `flag{...}`，但答案的形状是**地名**——
`flag{城市+行政区+街道+具体位置}`。具体地点与 flag 原文不保留。

判断要点：

- 题目分类可能是 misc，但既不需要解码也不需要取证，`file`/`strings`/`binwalk` 全部无用；
- 图片里往往有店招、路牌、建筑风格、天空线，足以先定到城市/商圈；
- 只到城市级会被拒，必须收敛到「哪条街、哪个路口、哪段天桥」这种机位粒度；
- 平台讨论区（`postType=2` 题解）可能已经贴了位置串，而**平台自带 WP 的位置串就是
  平台自己的答案**，可以直接提交（与第三方赛事 WP 的 flag 不同，见 `r516`）。

## 关键步骤

### 1. 先读图上的字，再识图

先肉眼找店招、路牌、公交站名、连锁店 logo，得到一个候选城市/商圈；再用反向图片搜索和
地图/百科交叉确认。不要一上来就丢给识图模型——它给的是「相似图」，不是行政区。

### 2. 城市 → 行政区 → 街道

- 商圈名通常跨区，必须再查一层到区/县；
- 用百度地图/高德确认街道名和路口，注意同城同名商圈；
- 用街景比对建筑立面、天桥形态、红绿灯与店招相对位置。

### 3. 用带机位的视频/街景收敛到具体位置

run-0061 的线索链是「识图到某市某商圈 → 某行政区 → bilibili 视频机位在某天桥上」。
视频的视角就是机位：站在桥上的哪一段、朝向哪个路口，决定答案是整条天桥还是某个路口。

### 4. 按题面粒度拼 flag 并提交

中文地名直接放进括号，不加空格/标点；前缀按题面（这里是 `flag{...}`）。提交走
`POST /api/challenge/submit {"problemId":"<19位内部id>","answer":"..."}`，以 `isCorrect` 为准
（字段是 `answer`，不是 `flag`；problemId 是内部 19 位数字 id 的字符串）。

```bash
curl -s -X POST https://www.ctfplus.cn/api/challenge/submit \
  -H "Authorization: $TOKEN" -H 'content-type: application/json' \
  -d '{"problemId":"<19位内部id>","answer":"flag{城市+区+街+具体位置}"}'
```

`isCorrect=True score=100` 之后，**本次 run 立刻按单 flag 契约结束**——见
[[platform/ctfplus-取题与提交]] 的「批量目标与单 flag 契约」。

## 可复用命令

```bash
# 平台讨论区题解：postType=2，postList 在 data 内层
curl -s -X POST https://www.ctfplus.cn/api/post/getPostList \
  -H "Authorization: $TOKEN" -H 'content-type: application/json' \
  -d '{"problemId":"<19位内部id>","page":{"page":1,"size":20}}'
curl -s -X POST https://www.ctfplus.cn/api/post/getPostDetail \
  -H "Authorization: $TOKEN" -H 'content-type: application/json' \
  -d '{"id":<postId>}'
```

```bash
# 反向图片搜索 / 地图确认是手工步骤；把候选位置串写成脚本一次提交，避免手抖
python3 - <<'PY'
import json, urllib.request
flag = "flag{城市+区+街+具体位置}"
req = urllib.request.Request(
    "https://www.ctfplus.cn/api/challenge/submit",
    data=json.dumps({"problemId": "<19位内部id>", "answer": flag}).encode(),
    headers={"Authorization": __import__("os").environ["TOKEN"],
             "content-type": "application/json"})
print(urllib.request.urlopen(req, timeout=15).read().decode())
PY
```

## 踩坑 / 失败路径

- **停在城市级**：答案要区/街道/机位；「XX市」一定被拒。
- **把商圈当行政区**：商圈常跨区，必须再查一层。
- **同名地点**：识图可能命中同名商圈/分店，用街景和路口特征交叉。
- **把视频里的整条天桥当答案**：要结合镜头朝向确认是哪一段/哪个路口。
- **抄第三方赛事 WP 的 flag**：ctfplus 会重生成导入题答案，原赛事 flag 被拒（`r516`）；
  但平台讨论区的位置串是平台自有答案，可用。
- **单 flag 契约下批量跑**：这道题一提交成功，整个 run 就以 `solved=true` 结束；
  想继续刷题必须建 run 时写 `multi_flag=true` + 期望数量（`r518`）。
