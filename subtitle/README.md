# subtitle · 字幕子模块

给任意 9:16 成片烧字幕：**whisper 自动转写 → 术语修正 → 关键词高亮 PNG → ffmpeg overlay 烧入**，保留原音。

**libass-free** —— 不依赖 ffmpeg 的 `subtitles`/`ass` filter（macOS brew ffmpeg 默认没 libass），用 Pillow 把每句字幕渲成透明 PNG 再 overlay。

**不走三道门** —— 这是单点后处理工具，跑一条命令完事。

## 装依赖

```bash
# Python 依赖（仅 Pillow）
pip install -r ~/.claude/skills/video-editor/subtitle/requirements.txt

# 系统 binary（必须在 PATH）
brew install ffmpeg          # 烧字幕用
brew install whisper-cpp     # 转写用（注意命令名是 whisper-cli 不是 whisper）

# Whisper 模型（默认大模型，转写质量好）
mkdir -p ~/.whisper-models
curl -L -o ~/.whisper-models/ggml-large-v3-turbo.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
```

## 用法

```bash
# 最简：默认转中文 + 烧字幕，输出 <video>_subtitled.mp4
python ~/.claude/skills/video-editor/subtitle/add_subtitles.py speech.mov

# 加自定义关键词（高亮成黄色）
python add_subtitles.py speech.mov --keywords "Claude Code,statusline,/status"

# 用自定义修正词典（"contact"→"context" 这种 whisper 错听修正）
python add_subtitles.py speech.mov --corrections my_corrections.txt

# 指定输出
python add_subtitles.py speech.mov --out final_with_subs.mp4

# 高质量编码（默认 videotoolbox 快；--quality 走 libx264 CRF 19 慢但小）
python add_subtitles.py speech.mov --quality

# 仅在用户明确要求改位置后覆盖默认值；仍须满足 9:16 安全区
python add_subtitles.py speech.mov --margin 400 --allow-margin-override

# 英文视频
python add_subtitles.py speech.mov --lang en
```

## 样式规范

| 属性 | 值 | 备注 |
|---|---|---|
| 字号 | 58px | 1080×1920 canvas 上 |
| 底部 margin | 375px from bottom | 避开自动字幕 / 商品卡 / 关注 CTA 死区 |
| 背景框 | 半透明黑 alpha 165 (~65%) + 圆角 16px | 文本可读 |
| 主字色 | 白 `#FFFFFF` | |
| 关键词高亮 | 暖金 `#FFD320` | 与 animator 的 chyron 黄 `#F2C94C` 不一致——开源前应统一 |
| 字体 | PingFang SC Semibold → Hiragino → STHeiti → Arial Unicode | CJK fallback chain |

9:16 安全底线是 **288px**。两条烧字幕 CLI 都会拒绝低于此值的 margin；修改默认位置时必须显式传 `--allow-margin-override`，并在最终合成帧检查字幕与 PIP、Logo、来源署名是否相撞。单片脚本直接改模块常量会绕过 CLI 检查，正式成片不要走这种做法。

标准 CLI 烧录完成后会在成片旁生成同名 `.subtitle.json`，记录最终视频的 SHA-256、字幕类型、margin 和入口。整片交付时 `recipes/preflight.py final` 会核对这份记录；自写单片脚本、后来再次改动视频、或把记录拿去配另一条片都会被挡住。成片改名时把这份记录一起放到交付目录，并在项目 `preflight.json` 的 `subtitle.receipt` 指向它。

样式调整改 `subtitles.py` 顶部常量：
```python
SUB_FONT_SIZE = 58
SUB_MARGIN_V = 375
SUB_BOX_ALPHA = 165
SUB_RADIUS = 16
SUB_YELLOW = (255, 211, 32, 255)
```


## 16:9 横屏长片（★ 走这条，别用 add_subtitles.py）

`add_subtitles.py` 是按 **9:16 短片**（1080×1920、几十条字幕）写的。直接拿去烧
**16:9 长片**会出三个问题，都真实踩过（2026-08-20，4 分钟 3786×2136 录屏）：

| 症状 | 根因 |
|---|---|
| 跑十分钟输出 0 字节 | 285 条字幕串成 **285 级 overlay 链**，每张 PNG 还用 `-loop 1 -t <全片时长>` 当输入 —— ffmpeg 要同时开 285 路流，每帧过完整条链 |
| 字幕大得离谱、还被切成一堆碎片（出现单词独占一条） | PNG 按**源画布**（3786）渲染，却烧到**成片画布**（1920）上，等于放大两倍；放大后更容易超折行宽，于是被切碎 |
| 成片高度 1084 而不是 1080 | 源素材不是标准 16:9（3786×2136 ≈ 1.7725），`scale=1920:-2` 出来就是 1084 |

**正确路径（两步）：**

```bash
# 1) 转写 + 修正 + 按【成片画布】渲字幕 PNG → events.json
python3 ~/.claude/skills/video-editor/subtitle/make_events_16x9.py \
    <video> <corrections.txt> "关键词1,关键词2"

# 2) 分段烧（每段只挂本段十几条）+ 裁到标准 1080 + concat
python3 ~/.claude/skills/video-editor/subtitle/burn_chunked_16x9.py <video> [out.mp4]
```

4 分钟片实测 **1 分 17 秒**跑完（对比：一条链走到底跑十分钟没动静）。

**16:9 字幕样式基线**（2026-08-20 用户拍板，参考帧对齐）：

| 项 | 值 @1920×1080 |
|---|---|
| 字号 | **48px**（字幕条高约 65px，占画面 6%）|
| 方框 | 黑底 alpha **205**、圆角 8、padding 22/10（贴合文字，不要肥） |
| 底边距 | 110px |
| 折行宽 | 1180px |
| 关键词高亮 | 暖金 `#FFD320`；**AI / PPT 这类高频词也要进关键词表**，否则整句纯白没重点 |

> ⚠️ 9:16 的 52px / margin 375 / max_w 660 是给竖屏抠像口播用的（左右要留抠像走廊），
> **别把那套数搬到横屏**。

## 双语字幕（英文口播 / 出海线）

英中双语走 `add_bilingual_subtitles.py`，**不是** `add_subtitles.py`。样式模板 "F"，
2026-08-13 用户拍板冻结，规格在 `bilingual.py` 顶部：

| 属性 | 值 |
|---|---|
| 版式 | 英文在上、中文在下，**两行不共用底框** |
| 英文 | 纯白 `#FFFFFF` · 60px · Helvetica Bold |
| 中文 | 奶黄 `#EBD98B` · 44px · Hiragino Sans GB W6 |
| 描边 / 投影 | 2px 黑描边 + 5px 柔投影（**不要 3px 以上**，字形内白会被吃掉）|
| 底边距 | 380px |
| 关键词高亮 | 默认关闭（中文行已经是黄的，再加一种黄就是"全是那个黄色"）|

```bash
# 先抽帧审样式，不烧片
python add_bilingual_subtitles.py final.mp4 --srt bilingual.srt --preview 1.2,19,87

# 确认后烧整片
python add_bilingual_subtitles.py final.mp4 --srt bilingual.srt
```

双语 SRT 格式 —— 每块两行正文，默认第一行英文、第二行中文（中文在前加 `--zh-first`）：

```
1
00:00:00,000 --> 00:00:02,400
Everybody is talking about how taste is so important
所有人都在说，AI 时代品味有多重要
```

设计依据：旧版把中英塞进同一个半透明黑框，两行挤成一坨、中文像英文的附属。
新版靠**颜色 + 字号 + 无框**分离两种语言，英文那行对齐 IG/Reels 的通行做法。

## 关键词高亮：两种方式

**方式 1 · CLI 传词列表**：
```bash
--keywords "Claude Code,statusline,token"
```
匹配到这些子串的字幕段被涂成黄色。匹配按 longest-first 优先（避免 "status" 抢了 "statusline" 的高亮）。

**方式 2 · 字幕里直接打 `**bold**`**：

如果你在 corrections 里把某句改成 `这里要**重点**强调`，PNG 渲染时 `**重点**` 会被涂黄。比 `--keywords` 灵活，因为可以精确控制单句里哪个词高亮。

两种方式可以混用。

## 术语修正词典（corrections）

whisper 经常听错：`cloud` 听成 `Claude`、`contact` 听成 `context`、`get` 听成 `git`、`中端` 听成 `终端`。所以转写出来要跑一遍修正。

`corrections_example.txt` 是个示例（Claude Code 视频系列的语料）。格式：

```
# 注释行
<错> => <对>
cloud => Claude Code
contact => context
中端 => 终端
```

- 一行一条，`=>` 分隔，顺序应用（顶部到底部）
- `#` 开头是注释
- 长字符串放上面（优先匹配），短的放下面
- 你应该按**自己的视频内容**写新的，不要直接用 Claude Code 系列的语料

## 工作流

```
任意 9:16 mp4 / mov
  ↓ 1. ffmpeg 抽音轨成 16kHz mono pcm wav
  ↓ 2. whisper-cli 转写 → JSON（带时间戳）
  ↓ 3. 应用 corrections（"cloud"→"Claude Code" 等）
  ↓ 4. Pillow 把每段字幕渲成透明 PNG
       - 半透明黑圆角框 + 白字 + 黄关键词
       - 自动量宽（紧贴文字 + padding）
  ↓ 5. ffmpeg overlay 链：每段字幕在自己时间窗内 overlay 到视频上
       - 保留原音
       - videotoolbox / libx264 编码
  ↓ 6. 输出 <name>_subtitled.mp4
```

## 进 video-editor 全流程时

主模块路由问询用户选 "④ 全流程" 时，subtitle 会在最后一步**自动**跑（在 animator 渲完整片 mp4 之后）。这时通常不需要你手工调 CLI，主模块会代为执行。

如果只走 ④ 中的某个子步骤（比如已经有 animator 渲出的 mp4，只补字幕），就走 `add_subtitles.py` CLI。

## 已知坑

- **whisper 多语言模型选错**：brew 自带的 `ggml-tiny.bin` 是英文 only。中文必须用 `ggml-base.bin` / `ggml-small.bin` / `ggml-large-v3-turbo.bin`（从 HuggingFace 下）
- **ggml-large-v3-turbo.bin 占 1.6 GB**：第一次下载慢。如果磁盘紧张可降级到 `ggml-base.bin`（~150MB）但中文识别准确率会掉
- **关键词长 vs 短匹配**：`--keywords "status,statusline"` 时，先 split "statusline" 才不会被 "status" 截一半。代码已经按 longest-first 排序，但传参顺序无所谓
- **CJK 字体缺失**：macOS 自带 PingFang，Linux 没有，要手动指定字体路径
