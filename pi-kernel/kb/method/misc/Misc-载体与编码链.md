---
title: Misc 主线：先认载体，再找结构异常，最后才解码
category: method/misc
source_runs: run-0007, run-0009, run-0041, run-0043, run-0045, run-0061, run-0063
date: 2026-12-15
tags: [misc, 图片, PNG, APNG, 音频, 压缩包, pcap, 编码链, LSB, 盲水印, 取证, OCR]
---

## 适用信号

- 附件是图片（PNG/JPG/BMP/GIF）、音频（WAV/MP3）、压缩包、文档（docx/xls）、Minecraft 存档、磁盘镜像；
- 题干出现"签到""多层""套娃""听""看""流量""取证"；
- 图片/视频被规则方块打码（马赛克）→ 先走 [[method/misc/Misc-马赛克与像素化还原]]，不要按隐写/编码链硬解；
- PNG 里出现 `fcTL`/`fdAT`（APNG 动画控制块），题面提到「时间戳」「第 N 帧」；或 `file` 与扩展名不一致，或图片能用但某些工具报错。

## 30 秒判断

1. **认载体**：`file` + `exiftool` + `binwalk`。先看真实类型、EXIF/注释、尾部有没有附加文件。
2. **找结构异常**：PNG 的 IHDR 高度/CRC、IDAT 长度与像素是否匹配、有没有第二段 zlib、有没有 `fcTL`（APNG）；zip 的 CRC/加密位/文件名；音频的频谱与 DTMF；存档的 region/命令块。
3. **先查语料**：附件 sha256 与 dHash 在本地 KB / `~/ctf-kb` 里搜一遍，命中就直接复用已有 WP，别重造轮子。
4. **判断编码链层数**：base16/32/64/85、零宽、莫斯、社会主义核心价值观、自定义字母表——先识别再解，不要盲解。

## 标准流程

1. **静态看结构**：`file`、`exiftool`、`pngcheck -v`、`binwalk -e`、`zipinfo -v`。把"长度/CRC/偏移"记下来。
2. **解结构异常**：
   - PNG：IDAT 解压长度超过 `h*(w*bpp+1)` 时，先按 `t009` 反算真实高度；尾部出现第二个 `78 9c` 就是独立 zlib 流（`r103-png-appended-zlib-pyc`）；只信第一个能完整解压的流（`t040`）。
   - APNG：`fcTL` 的序列号/时间戳字段按 LSB 取值拼 ASCII（仿 GIF 时间戳隐写），常得到「第 N 帧有用」；提取第 N 帧再走 StegSolve，可能拿到倒置 zip；重排解压后的层层提示里常要修另一张图的 IHDR 高度（`r525`）。
   - zip：伪加密改回加密位；已知明文要喂 **deflate 压缩字节**（`c004-zipcrypto-deflate-known-plaintext`）；CRC 小空间可爆破（`t032-zip-crc-brute`）。
   - 音频：先看频谱图与 DTMF，再试 ASR/模式解码（`r406-audio-asr-and-vision-modes`）。
   - 伪文本：`.txt` 开头是 `1b 50 71`（`ESC P q`）且密布 `#N;2;R;G;B` 颜色定义 → DEC SIXEL 图形流，用 `img2sixel -o out.png flag.txt` 渲染；不是 base64/凯撒（`r517`）。
3. **提层**：`zsteg`（先 `-a` 全扫再针对性 `-E 'b8,r,lsb,xy'`）、`steghide`（口令常在同题别的文件里）、盲水印（先确认库模型，`t042-blind-watermark-fft`）。
4. **解码链**：每解一层都 `file`/`head -c` 看一次；遇到"解出来是乱码"先怀疑编码顺序或密钥，而不是继续套。
5. **取 flag**：核对前缀/大小写/包裹方式；图片里的文字用 OCR 只当候选，必须用平台回执或结构校验确认。

### 流量里的三种专用解码（通用 strings 不够）

- **webshell pcap**：先认家族——蚁剑的 body 是 `z1=`（远端路径）+ `z2=`（文件内容，hex/base64），响应被 `->| |<-` 包裹；冰蝎的参数名就是密码，值为 AES/base64，响应带 hex 前后缀。按家族解码再落盘，图内口令要 OCR（`t020-antsword-pcap-ocr`、`t044-behinder-pcap-decode`）。
- **USB HID**：键盘流量按 `usbhid` 的 keydown/keyup 成对取非零键码，不去重（`hello` 的 `ll` 是真实输入）；键位到字符后常还要过一遍五笔 86/拼音，先看题面说的是哪种 IME（`c005-pcap-device-protocols`）。
- **蓝牙 OBEX**：pcapng 里是 H4 over TCP；按 `obex.opcode==2`、header id `0x48` 拼接 `obex.header.value.byte_sequence` 还原传输文件；随包的口令常是目标机蓝牙名，非 ASCII 时按 GBK 编码去解压（`t031-lsb-stego` 的 OBEX 段）。

## 常见岔路与误判

- **PNG 多出字节就改高度**：多出来的可能是真实续行，也可能是第二段 zlib 流；用"逐行平均差"判断是不是图像（`r103`）。
- **把 APNG 当普通 PNG**：`fcTL` 里的数值字段可以按 GIF 时间戳隐写取 LSB；提示指向的第 N 帧才是载荷，不是第 1 帧；解压后图片打不开先查 IHDR 高度（`r525`）。
- **盲水印无限穷举**：8-bit 调色板图先做量化实验——256 色量化会把 blind_watermark 打到噪声，扫再久也没用（`r104-blind-watermark-quantization-kill`）。
- **zip 已知明文喂解压后的内容**：bkcrack 要的是压缩字节，报 `ciphertext is smaller than plaintext` 就是喂错了。
- **OCR 当结论**：P7472 同类截图 OCR 的 4 个变体全 false；OCR 只提供候选，平台校验才算数。
- **马赛克当模糊/编码**：像素化是块均值，可用字体模板/多帧反推；高斯模糊是另一条线；纯色涂黑无信息（见 [[method/misc/Misc-马赛克与像素化还原]]）。
- **只按扩展名选工具**：`.jpg` 可能是 zip，`.png` 可能带 PE overlay；`file` 永远先跑。
- **忽略题目来源**：签到题常在题面/公众号/讨论区直接给片段，先读题面再动手。

## 命令清单

```bash
# 载体与结构
file attachment
exiftool attachment
binwalk attachment
pngcheck -v image.png

# PNG：解压长度 vs 像素、找第二段 zlib
python3 - <<'PY'
import zlib,struct
d=open('image.png','rb').read()
w,h=struct.unpack('>II', d[16:24]); print('IHDR',w,h)
raw=zlib.decompress(b''.join(d[i+8:i+8+struct.unpack('>I',d[i:i+4])[0]] for i in range(len(d)) if d[i:i+4]==b'IDAT'))
print('raw',len(raw),'need',h*(w*3+1),'extra',len(raw)-h*(w*3+1))
print('second zlib at',[i for i in range(len(d)-1) if d[i]==0x78 and d[i+1] in (0x01,0x5e,0x9c,0xda)][-3:])
PY

# APNG：列出 fcTL 块并看字段
python3 - <<'PY'
import struct
d=open('image.png','rb').read()
i=8; n=0
while i+8<=len(d):
    ln=struct.unpack('>I',d[i:i+4])[0]; typ=d[i+4:i+8]; body=d[i+8:i+8+ln]
    if typ==b'fcTL':
        seq,w,h,x,y,dnum,dden=struct.unpack('>IIIIIHH',body[:24])
        print('fcTL',n,seq,w,h,dnum,dden); n+=1
    i+=12+ln
PY

# 图片隐写 / 盲水印
zsteg -a image.png | head -40
zsteg -E 'b8,r,lsb,xy' image.png | strings
python3 -m blind_watermark.cli_tools decode --original ori.png --image wm.png --wm_shape 64x64

# 压缩包
zipinfo -v a.zip | head -40
bkcrack -C enc.zip -c inner.txt -p plain.txt -o 0

# 音频 / OCR
ffmpeg -i a.wav -lavfi showspectrumpic=s=1024x512 spec.png
tesseract flag.png stdout --psm 7
```

## 相关卡片与案例

- 图片与结构：`t009-png-ihdr-append`、`t040-png-fake-idat-ocr-cluster`、`r103-png-appended-zlib-pyc`、`t031-lsb-stego`、`r310-channel-separation-stego`、`r525-apng-fctl-timestamp-stego`。
- 盲水印：`t042-blind-watermark-fft`、`r104-blind-watermark-quantization-kill`。
- 压缩包：`c004-zipcrypto-deflate-known-plaintext`、`t032-zip-crc-brute`、`t208-rar5-aes-hashcat`。
- 音频与协议：`r406-audio-asr-and-vision-modes`、`t035-dtmf-audio-chain`、`t016-misc-protocol-decode`、`c005-pcap-device-protocols`。
- 文档与存档：`t056-docx-hidden-files-emoji-aes`、`t063-disk-forensics`、`t108-forensics-memory-disk`。
- 本仓库案例：`challenge/misc/2026-11-27-p8760`（PNG 三成员盘）、`2026-11-27-p8956`（YSP 协议）、`2026-11-28-p8710`（Base 家族）、`2026-11-28-p7924-ezmisc`（Minecraft 存档）。
