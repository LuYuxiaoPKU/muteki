---
title: 马赛克与像素化还原：先分清块均值、模糊与涂黑，再用字体/网格/多帧反推
category: method/misc
source_runs: external-tool-survey (2026-12-14)
date: 2026-12-14
tags: [马赛克, 像素化, mosaic, pixelate, Depix, Unredacter, DepixHMM, UnPixel, QR, 多帧, 去卷积]
---

这篇不是某次 run 的抽取，而是 2026-12-14 对上游工具、论文与本地小实验的核对：
块网格检测、Depix 仓库示例、像素化 QR 在本机实际跑过；Unredacter / DepixHMM /
UnPixel 只核对了 README，未在本机跑。用途限定在 CTF 题目与有授权的取证；
人物与隐私图像的去码涉及同意与法律边界，不在本笔记范围内。

## 适用信号

- 图片或视频里的文字、二维码、条码、证件/车牌被**规则方块**盖住；放大后块内颜色单一、
  块边界等距。
- 题干出现「马赛克」「像素化」「去码」「pixelated」「mosaic」「blurred」「打码还原」。
- 有字体线索：截图来自编辑器、浏览器、聊天窗口，或图里同时有未打码的同款文字。
- 视频里打码窗口在移动，或内容相对固定网格在移动。
- 反例：纯色涂黑、裁剪、涂抹覆盖——信息已经被删除；高斯模糊是另一条线，不要混用工具。

## 30 秒判断

| 现象 | 判断 | 下一步 |
|---|---|---|
| 块内常数色、边界等距 | 像素化（box average） | 量块大小/相位，按文字、QR、多帧分支 |
| 块内渐变、边缘羽化 | 高斯/运动模糊 | 估 PSF，去卷积后再 OCR |
| 纯色填充、涂抹、裁剪 | 信息删除 | 找原图、备份、其他格式或其他通道 |
| 视频里窗口移动、背景固定 | 多帧约束 | 抽帧、对齐、按 cell 累积或解方程 |
| 块很小但 JPEG 噪点明显 | 压缩破坏块均值 | 先降噪/换无损源；Depix 可能直接失效 |

判断完只做一件事：**先量网格，再选工具**。没有网格参数的模板搜索一定对不上。

## 标准流程

### 1. 像素化模型：块均值不是加密

- 像素化把每个 `N×N` 块的 RGB 取平均，输出一个颜色。每块只给 3 个方程，底层有
  `3N²` 个未知数——**单块是欠定的**；能还原是因为有先验：已知字体/字号、有限调色板、
  QR 的结构与纠错、或同一内容的多帧。
- 平均发生在哪个颜色空间要确认：Greenshot 一类工具按 gamma 编码的 0–255 平均，
  GIMP 可按 linear sRGB 平均。Depix 用 `--averagetype linear` 和
  `--backgroundcolor r,g,b` 对齐这两种情况。
- 马赛克之后再缩放/截图（Retina、网页缩放）会让块边界落在非整数像素上，先恢复原始
  缩放比例，否则模板永远差半个像素。
- 动手前先看 PNG 的 ancillary chunk、alpha/附加通道、EXIF、同目录副本；有时原图或
  未打码版本就在附件里。

### 2. 量块大小与相位

块内颜色恒定，所以每一行/列的**同色游程长度**都是 `N` 的倍数（块色恰好与邻块相同
时会合并成 2N、3N）。取内部游程的 gcd 就是 `N`；边界坐标对 `N` 取模就是相位。
下面的脚本在本机用两个样本验证过：Depix 示例图得到 `N=5`，自造的 8px 马赛克得到
`N=8`、偏移 `(3,2)`（注意脚本里 axis 0 量的是宽，axis 1 量的是高）：

```python
import sys
from math import gcd
from functools import reduce
from collections import Counter
import numpy as np
from PIL import Image

def detect(path, nmax=64):
    a = np.asarray(Image.open(path).convert("RGB"))
    for axis, label in ((0, "块宽"), (1, "块高")):
        rows = a if axis == 0 else a.transpose(1, 0, 2)
        lengths, bounds = [], []
        for line in rows:
            same = np.all(line[1:] == line[:-1], axis=1)
            start, runs = 0, []
            for i, eq in enumerate(same):
                if not eq:
                    runs.append((start, i + 1)); start = i + 1
            runs.append((start, len(line)))
            for s, e in runs:
                if s == 0 or e == len(line):
                    continue      # 被画幅边缘截断，长度不是 N 的倍数
                lengths.append(e - s); bounds.append(e)
        cand = [n for n in lengths if 2 <= n <= nmax]
        n = reduce(gcd, cand) if cand else 0
        off = Counter(b % n for b in bounds).most_common(1)[0][0] if n else -1
        print(label, "N=", n, "offset=", off, Counter(cand).most_common(4))

detect(sys.argv[1])
```

- JPEG、二次缩放、抗锯齿会让「同色游程」断裂；这时改用梯度在候选周期上的折叠/
  自相关找峰值，或先做中值滤波。块检测失败就不要硬套 Depix。
- Depix 仓库自带 `tool_show_boxes.py` 可以试画检测框，但本机用示例图运行时它在
  “Removing blocks with no matches” 后退出了；切块正确性最终以能否匹配上为准。

### 3. 文字还原：已知字体就做模板搜索

这一类工具的共同思路不是“锐化”，而是**重新渲染候选文字、施加同样的马赛克、再和
目标块比颜色**。字体、字号、字重、字距、平均方式任何一项不对，匹配都会整体错位。

- **Depix**（`spipm/Depixelization_poc`，已从 GitHub 迁到 Codeberg）：要求搜索图是
  用同一编辑器、同一字体/字号/颜色渲染的 **De Bruijn 序列**截图；对待测图逐块在搜索图
  里找同色块，单匹配直接采用，多匹配再用几何距离筛选，最后输出多匹配的平均。
  本机跑通其自带示例（5px 块）：116 个同色矩形、86 块参与匹配，得到 36 个直配 +
  50 个平均块，输出能读但局部有噪声。
- **Unredacter**（`BishopFox/unredacter`）：把候选文字用浏览器 CSS 渲染、施加同尺寸
  像素化，再和目标图逐块比较。需要裁到只剩打码区、在代码里设 `blockSize`、在
  `test.html` 里把字体/字重/字距调到和原图一致、在 `src/preload.ts` 顶部改字符集。
- **DepixHMM**（`JonasSchatz/DepixHMM`）：把字符当隐状态、块颜色当观测，用 HMM +
  Viterbi 解码；需要按同一字体/字号/块大小/纵向偏移生成上万张合成样本训练，
  `pattern` 决定候选字符集。它是论文 *On the (In)effectiveness of Mosaicing and
  Blurring as Tools for Document Redaction* 的开源实现，比 Depix 更抗字体变化，但配置
  很重、裁剪要包含字体的 ascent/descent。
- **UnPixel**（`oioio-space/unpixel`）：Unredacter 的纯 Go 端口，能自动估块大小、
  模糊半径、字体和语言，支持 `--auto`、`--font`、`--prefix`、`--frame`（多帧）、
  `--redaction blur`。项目较新，先在小图上验证再用于正式题。
- **自写模板匹配**：字符集不大时，直接把每个候选字符（或二元组）按同字体渲染、
  同参数像素化，和目标块算 RGB 距离。块网格与字符单元格对齐时最有效；已知前缀
  （`flag{`、`http://`）可以先锁定前几块，再向后搜索。
- **中文**：Depix/Unredacter 的默认搜索图是拉丁字符，不能直接用于汉字；用同款 CJK
  字体自建字符集/搜索图，或用 DepixHMM 训练。等宽字体比比例字体好处理；先量出
  字符步进是否等于块宽。

### 4. 二维码：先解码，再按模块重建

- QR 是黑白模块 + 纠错码，像素化不一定毁掉它。先直接 `zbarimg`、ZXing 或
  `cv2.QRCodeDetector` 解一次；失败再把图用**最近邻**放大 4–8 倍、二值化后重试。
- 本机校准：300px 的 QR（模块约 9px），块大小 2/4/6px 时 `zbarimg` 直接解出，
  块 10px 时失败。结论不是“10px 一定不行”，而是**块大于模块尺寸后，块均值开始
  混合相邻模块**，纠错码也救不回来。
- 块大于模块但仍想救：按块中心采样重建模块矩阵，利用 QR 的定位图案、版本/格式信息
  和纠错码补洞；手工重建可用 qrazybox 一类工具。已知 payload 前缀或长度能约束搜索。
- 条码同理：先解码；Code128 的条空比像素化更耐，别急着重建。

### 5. 视频/多帧：让网格和内容发生相对运动

- **打码窗口移动、背景固定**（最典型）：每一帧的窗口位置不同，同一个底层像素在不同帧
  落在不同 cell 里，取各帧 cell 中心的颜色累积起来，就能拼出比单帧更多的像素。
  `KoKuToru/de-pixelate_gaV-O6NPWrI` 用一个移动的像素化窗口做了完整示例：ffmpeg 按
  场景变化抽约 200 帧，模板匹配定位窗口，按边缘检测量 cell 大小，逐帧取 cell 中心
  累积，最后补洞。思路可直接搬到 CTF 视频题。
- **网格固定、内容移动**：先把各帧对齐到同一内容坐标，每一帧给出不同的线性组合，
  帧数多于未知数时按最小二乘解每个像素。
- **两者都不动**：退化成单帧问题，回到第 3/4 节。
- 抽帧不要只按固定间隔；场景变化阈值（`select='gt(scene,0.01)'`）更容易拿到窗口
  移动的关键帧。窗口定位可以手工几帧，再用模板匹配自动化。

### 6. 模糊、涂黑与深度学习：三条不同的路

- **高斯/运动模糊**：是卷积，不是块均值。先估 PSF（边缘扩散宽度、运动方向），再用
  Richardson–Lucy 或 Wiener 去卷积，最后 OCR。只能近似，不能精确还原。
- **纯色涂黑/裁剪**：信息不存在，去卷积和模板匹配都无解；转去找原图、备份、其他格式、
  其他通道（alpha、附件、历史版本）。
- **深度学习去码**（DeepMosaics 一类，语义分割 + image-to-image）：生成的是**看起来
  合理**的纹理，不是原始像素；对人脸/视频可能好看，对文字和 flag 会改字。可以当
  人工阅读的辅助，不能当证据，更不能作为提交值。

## 常见岔路与误判

- **把 JPEG 噪声当块边界**：压缩会破坏块内常数色，Depix 的匹配直接失效；先换无损源
  或降噪，再谈还原。
- **块大小对、相位错**：切出来的块跨两个原块，颜色全错；用第 2 节的 offset 或
  可视化确认。
- **字体差一点**：字号、字重、letter-spacing、抗锯齿任一不同，Unredacter/Depix 都会
  整体错位；先在未打码的同款文字上校准。
- **比例字体按等宽切**：块和字符单元格不对应，逐块匹配没有意义。
- **马赛克后又缩放**：块边界落在非整数像素，先恢复缩放；Retina 截图常是 2×。
- **把像素化当模糊**：一个用模板/约束，一个用去卷积；工具选错会白跑。
- **认为马赛克一定可逆**：没有字体、调色板、QR 结构或多帧先验时，块均值是欠定方程；
  不要向用户承诺“能还原”。
- **用深度学习结果当答案**：生成模型会补出不存在的内容；flag 必须由结构或回执验证。
- **中文套拉丁搜索图**：De Bruijn 序列里没有汉字，匹配不到；要自建字符集/训练。
- **QR 一上来就手工重建**：先直接解码和最近邻放大，很多题到这一步就结束了。
- **忽略颜色空间**：linear 与 gamma 平均差一点就匹配不上；Depix 的
  `--averagetype linear` 是给 GIMP 类工具用的。
- **Depix 的 `tool_gen_pixelated.py`**：当前仓库版本 import 会报
  `DepixHelpFormatter`，不要拿它生成练习图；用 PIL/ImageMagick 自己像素化。

## 命令清单

```bash
# 1) 量块大小与相位（无压缩、块内常数色时可靠；脚本见第 2 节）
python3 mosaic_grid.py pixelated.png

# 2) Depix：本机用仓库自带示例跑通（5px 块，约 1 分钟）
git clone https://codeberg.org/spipm/Depixelization_poc
cd Depixelization_poc
python3 depix.py \
  -p images/testimages/testimage3_pixels.png \
  -s images/searchimages/debruinseq_notepad_Windows10_closeAndSpaced.png \
  -o out.png
# 线性平均（GIMP 类）加：
#   --averagetype linear --backgroundcolor 40,41,35

# 3) Unredacter：裁剪 + blockSize + 精确 CSS + 字符集
git clone https://github.com/BishopFox/unredacter
cd unredacter && npm install && npm start
# 改 secret.png、代码里的 blockSize、test.html 的字体/字重/字距、src/preload.ts 顶部字符集

# 4) DepixHMM：按 examples/experiments 配置 PictureParameters 后训练 HMM
git clone https://github.com/JonasSchatz/DepixHMM
# pattern / font / block_size / offset_y / n_img_train / n_clusters 见 README

# 5) UnPixel：自动估参数（需 Go 1.26+；新项目，先小图验证）
go install github.com/oioio-space/unpixel/cmd/unpixel@latest
unpixel --auto redacted.png
unpixel --font Consolas.ttf --font-size 24 redacted.png
unpixel --prefix "flag{" redacted.png
unpixel --frame f1.png --frame f2.png --frame f3.png redacted.png

# 6) 二维码：先直接解，再最近邻放大/二值化重试
zbarimg -q --raw qr.png
python3 -c "import cv2; print(cv2.QRCodeDetector().detectAndDecode(cv2.imread('qr.png'))[0])"
convert qr.png -filter point -resize 800% qr_up.png && zbarimg -q --raw qr_up.png

# 7) 模糊去卷积（不是马赛克；需 scikit-image，先估 PSF）
python3 - <<'PY'
from skimage import io, color, restoration
img = color.rgb2gray(io.imread('blur.png'))
psf = None   # 用边缘扩散宽度/运动方向构造 2D 高斯或线段 PSF
out = restoration.richardson_lucy(img, psf, num_iter=30)
io.imsave('deconv.png', out)
PY

# 8) 视频抽帧（按场景变化）
ffmpeg -i in.mp4 -vf "select='gt(scene,0.01)'" -vsync drop frames/%04d.png
```

## 相关笔记

- 载体与结构分流：[[method/misc/Misc-载体与编码链]]（先认载体、再看结构异常；马赛克
  属于“结构异常”之外的独立分支）。
- OCR 只当候选：图片里的文字最终要用平台回执或结构校验确认，别把 OCR/深度学习输出
  直接当 flag。
- 平台提交与 flag 形状：[[platform/ctfplus-取题与提交]]。
