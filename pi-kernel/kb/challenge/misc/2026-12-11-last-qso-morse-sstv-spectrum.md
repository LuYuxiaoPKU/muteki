---
title: 通联题三段解码：800Hz OOK Morse + Martin-M1 SSTV（非标准 VIS）+ 频谱文字
category: misc
source_run: run-0021
date: 2026-12-11
tags: [音频隐写, SSTV, Martin M1, Morse, OOK, 频谱文字, 分段解调, leet]
---

## 题目特征

- 附件是 3 分钟量级的 11025 Hz 单声道 WAV（本题 189.44 s），题干带"通联""联络""来自太空"这类词。
- 一条音轨里埋了三种完全不同的调制：**Morse（OOK）→ SSTV 图像 → 频谱文字**，必须按时间段切开，不能用一个解调器跑全曲。
- 平台题（纯前端 SPA）常常要先解决取题：浏览器的 SessionStore cookie 直接调 `/api/challenge/*` 就能读题单与附件，不需要 token 头。

## 关键步骤

### 先用静音找到分段边界

全零数字静音（1.5 s）就是段边界；除此之外的空隙是纯高斯噪声，不是第四段。本题：`0–44.3 s` Morse、`45.7–161.1 s` SSTV、`163.9–188.24 s` 频谱文字。

### Morse：按 OOK 而不是"连续单音"解

800 Hz 的通断键控，先带通再取包络；本题第一段 Morse 直接给出 `PART ONE =` 加前十来个字符（**leet 拼法**：用 0/1/4 替 o/i/a），后面所有段都沿用同一套字形——记住这一点，末段拼写要靠它还原。

### SSTV：VIS 头不可信时按行时序硬解

本题 VIS = 0x53 是非标准值，照 VIS 找解码器会失败。正确做法是按 **Martin M1** 的时序（256 行）硬解出 320×256 图。

关键坑：**行同步锚点错位会让后半段字符缺失**——第一次解出的图只有 `PART TWO:` 和后半截丢失，逐行重新锚定 sync 后才拿到完整的中段单词（同为 leet 拼法）。看到"图像清楚但字缺一半"，先怀疑行锚点，而不是以为题目就是这样。

### 频谱文字：末段是"画出来的字"

把末段做短时傅里叶 + 幅度归一化画成灰度图，字形读作 `IN THE SKY`；但结合第一段的 leet 风格，最终按 leet 字形（字母换数字）拼出末段。

## 可复用命令

```bash
# 取题：浏览器 SessionStore cookie 直接调平台 API（无需 token 头）
cd shared/ch50 && ./fetch.sh 50 .            # 输出 detail_50.json 与附件

# Morse 段（默认 0–44.3 s，可传 wav 与起止秒）
python3 work/morse_decode.py

# SSTV 段：按 Martin M1 时序解图（不要依赖 VIS）
python sstv_martin_decode.py

# 末段频谱文字成图：work/text_read.png
python3 work/final_text.py
```

## 踩坑 / 失败路径

- **相信 VIS 头**：本题 VIS 非标准，按 VIS 选解码器直接走偏；时序（行数、行时长）比 VIS 更可靠。
- **行锚点错位当"题目缺字"**：SSTV 图前半清楚后半丢字，几乎总是 sync 锚定问题，重解即可。
- **把噪声空隙当第四段**：只有全零静音才是段边界，其余是噪声，别浪费一轮。
- **忽略 leet 风格**：第一段就用 `0/1/4` 写，后面段落要按同一套字形还原，否则拼出来的 flag 字符对不上。
