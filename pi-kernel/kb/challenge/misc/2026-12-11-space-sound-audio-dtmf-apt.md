---
title: 录音题三段调制分离：750Hz Morse 信标 + 2400Hz NOAA APT 图像 + DTMF 数字
category: misc
source_run: run-0023
date: 2026-12-11
tags: [音频隐写, DTMF, Morse, NOAA APT, WAV, 分段解调]
---

## 题目特征

给一个 170 s 左右的单声道 WAV（本题 11.025 kHz），描述里提到"声音""来自太空""信号"。
一眼看上去像 SSTV，但**不要先假设是 SSTV**：同一条音轨里可以同时埋三种调制，按频段而不是按时间切。

## 关键步骤

### 先做频谱与分段，再逐段解码

1. 全曲做 STFT / 语谱图，看能量在哪些频率上驻留：
   - **750 Hz 附近持续音** → 多半是 Morse（信标/第一段）；
   - **2400 Hz 附近的宽带边带** → NOAA APT 这类模拟图像调制（第二段）；
   - **双音对（低频组 + 高频组各取一）** → DTMF（第三段）。
2. 每一段单独解，不要试图用同一个解调器跑全曲。
3. 三段结果按题目叙事拼装：本题 Morse 段给词头、APT 图像给中段、DTMF 给结尾，顺序按题干提示（"来自太空""信标"这类词）排；拼完先自查再提交。

### DTMF 解码要点

按 40 ms 窗口做 Goertzel 或 FFT，判两个峰值是否同时落在标准频率表上，再按静音间隔合并同键、去掉重复键（连按只算一次，长按是重复音）。解出来是十进制 ASCII 或直接是字符，本题是后者。

### Morse 解码要点

先按包络做门限得到 on/off 时序，再用点长的倍数分类（点=1、划=3、字符内间隔=1、字符间=3、词间=7）。频率是 750 Hz，先带通再取包络比直接调幅更稳。

### APT 图像要点

2400 Hz 载波的 AM 残留边带，按行同步（每行约 0.5 s）把幅度转成灰度，逐行拼成图；先看图像里有没有文字，再考虑做旋转/反色。

## 可复用命令

```bash
# 附件解包并确认格式
unzip -o shared/prob51/space_sound.zip -d shared/prob51 && file shared/prob51/space_sound.wav

# 三种调制一次看全：info 看频谱分段，morse/dtmf/apt 分别解
python3 shared/an/space_sound_analysis.py info|morse|dtmf|apt

# 单段细调：Morse 用 t0..t1 时间窗 + 带通频率，DTMF 用时间窗 + verbose
python3 shared/morse_decode.py --t0 0 --t1 38.2 --band 750
python3 shared/dtmf_decode.py --start 160 --end 170.5 --verbose

# 解完自查：把候选 flag 拿脚本复算一遍，避免手抄错字符
python3 shared/prob51/verify_ch51.py
```

## 踩坑 / 失败路径

- **先入为主当 SSTV**：前 38 s 是纯 Morse，SSTV 解码器只会给出噪声，浪费一轮。
- **整曲统一解调**：三段频率/带宽完全不同，统一参数会让后两段完全消失。
- **DTMF 连按处理错**：长按同一个键会被当成多个字符，结果是多出一串重复数字；按静音间隔切分即可。
- **flag 格式别自作聪明**：本题平台要求 `flag{...}` 精确包裹、大小写敏感，不要在提交前脱壳或改大小写。
