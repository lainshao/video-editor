"""bilingual.py — 双语字幕渲染核心（英上白 / 中下奶黄，无框）。

模板 "F"，2026-08-13 用户拍板冻结。规格来源是用户给的 IG 参考版式
（@itshannahzhang 的细描边白字、@heigijeong 的奶黄字），以及三轮预览筛选：

  - 英文在上、中文在下，两行**不共用底框**（旧版共用一个半透明黑框，两行挤成一坨）
  - 英文纯白 #FFFFFF 60px Helvetica Bold
  - 中文奶黄 #EBD98B 44px 黑体 W6
  - 都是 2px 细描边 + 5px 柔投影压底，不用粗描边（3px 起字形内白会被吃掉）
  - 关键词黄高亮默认关闭——中文行已经是黄的，再来一种黄就是"全是那个黄色"

和单语的 subtitles.py 并存：单语走那个（半透明框 + 关键词高亮），双语走这个。
overlay 部分复用 subtitles.overlay_filtergraph。
"""
import re
from pathlib import Path

# ── 样式（模板 F · 冻结）─────────────────────────────────────────
CANVAS_W, CANVAS_H = 1080, 1920
SIDE_MARGIN = 70                     # 左右安全边
MAX_TEXT_W = CANVAS_W - SIDE_MARGIN * 2

EN_SIZE = 60
ZH_SIZE = 44
LINE_GAP = 14                        # 英文块底 → 中文行顶
STROKE = 2
SHADOW_BLUR = 5
PAD = 16                             # PNG 四周留白，给描边和投影用

EN_COLOR = (255, 255, 255, 255)      # 纯白
ZH_COLOR = (235, 217, 139, 255)      # 奶黄 #EBD98B
KW_COLOR = (255, 211, 32, 255)       # 关键词高亮（默认不启用）
STROKE_COLOR = (0, 0, 0, 255)
SHADOW_COLOR = (0, 0, 0, 190)

MARGIN_V = 380                       # PNG 底边距画面底部；和单语版的 375 基本对齐

EN_FONTS = [
    ('/System/Library/Fonts/Helvetica.ttc', 1),          # Helvetica Bold
    ('/System/Library/Fonts/Supplemental/Arial Bold.ttf', 0),
]
# PingFang.ttc 在 macOS 26 + Pillow 11 下会 OSError: cannot open resource，
# 所以放在链尾兜底，主力用 Hiragino Sans GB W6。
ZH_FONTS = [
    ('/System/Library/Fonts/Hiragino Sans GB.ttc', 2),   # W6 半粗
    ('/System/Library/Fonts/Hiragino Sans GB.ttc', 0),   # W3
    ('/System/Library/Fonts/STHeiti Medium.ttc', 1),
    ('/System/Library/Fonts/PingFang.ttc', 4),
    ('/Library/Fonts/Arial Unicode.ttf', 0),
]


def _load(chain, size):
    from PIL import ImageFont
    for path, idx in chain:
        if not Path(path).exists():
            continue
        try:
            return ImageFont.truetype(path, size, index=idx)
        except Exception:
            continue
    return ImageFont.load_default()


def font_en(size=EN_SIZE):
    return _load(EN_FONTS, size)


def font_zh(size=ZH_SIZE):
    return _load(ZH_FONTS, size)


def _measure(draw, text, font):
    try:
        return draw.textlength(text, font=font)
    except Exception:
        b = draw.textbbox((0, 0), text, font=font)
        return b[2] - b[0]


# ── 关键词切分 + 换行 ────────────────────────────────────────────
def split_keywords(text, keywords):
    """把整行切成 [(片段, 是否关键词)]，长词优先匹配。"""
    runs = [(text, False)]
    for kw in sorted([k for k in keywords if k], key=len, reverse=True):
        nxt = []
        for seg, is_kw in runs:
            if is_kw or kw not in seg:
                nxt.append((seg, is_kw))
                continue
            parts = seg.split(kw)
            for i, p in enumerate(parts):
                if p:
                    nxt.append((p, False))
                if i < len(parts) - 1:
                    nxt.append((kw, True))
        runs = nxt
    return runs


def tokenize(text, keywords):
    """先按关键词切段，再拆成单词级 [(word, is_kw), ...]。

    顺序不能反——先换行再匹配关键词的话，跨行的词组
    （"real user feedback" 被切成 "real user" / "feedback"）匹配不到，高亮整个丢失。
    """
    return [(w, is_kw)
            for seg, is_kw in split_keywords(text, keywords or [])
            for w in seg.split()]


def wrap_tokens(draw, tokens, font, max_w):
    """按词换行，保留 is_kw 标记。返回 [[(word, is_kw), ...], ...]。"""
    lines, cur, cur_w = [], [], 0
    space_w = _measure(draw, ' ', font)
    for word, is_kw in tokens:
        w = _measure(draw, word, font)
        add = w if not cur else w + space_w
        if cur and cur_w + add > max_w:
            lines.append(cur)
            cur, cur_w = [(word, is_kw)], w
        else:
            cur.append((word, is_kw))
            cur_w += add
    if cur:
        lines.append(cur)
    return lines


def merge_runs(line_tokens):
    """同色相邻单词合回连续片段，避免描边在词间断开。"""
    runs = []
    for i, (word, is_kw) in enumerate(line_tokens):
        piece = word if i == 0 else ' ' + word
        if runs and runs[-1][1] == is_kw:
            runs[-1] = (runs[-1][0] + piece, is_kw)
        else:
            runs.append((piece, is_kw))
    return runs


def wrap_cjk(draw, text, font, max_w):
    """中文按宽度硬切（无空格可依），优先在标点后断。"""
    if _measure(draw, text, font) <= max_w:
        return [text]
    puncs = "，、。：；！？,"
    lines, cur = [], ''
    for ch in text:
        if _measure(draw, cur + ch, font) > max_w and cur:
            cut = max((cur.rfind(p) for p in puncs), default=-1)
            if cut > len(cur) // 3:
                lines.append(cur[:cut + 1])
                cur = cur[cut + 1:] + ch
            else:
                lines.append(cur)
                cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


# ── 绘制 ────────────────────────────────────────────────────────
def _draw_line(img, runs, font, cx, y, base_color):
    """居中画一行：先柔投影，再描边正文。"""
    from PIL import Image, ImageDraw, ImageFilter
    draw = ImageDraw.Draw(img)
    widths = [_measure(draw, seg, font) for seg, _ in runs]
    x0 = cx - sum(widths) / 2

    if SHADOW_BLUR:
        sh = Image.new('RGBA', img.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        x = x0
        for (seg, _), w in zip(runs, widths):
            sd.text((x, y + 2), seg, font=font, fill=SHADOW_COLOR,
                    stroke_width=STROKE, stroke_fill=SHADOW_COLOR)
            x += w
        img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(SHADOW_BLUR)))

    x = x0
    for (seg, is_kw), w in zip(runs, widths):
        draw.text((x, y), seg, font=font,
                  fill=(KW_COLOR if is_kw else base_color),
                  stroke_width=STROKE, stroke_fill=STROKE_COLOR)
        x += w


def render_bilingual_pngs(timed, out_dir, total_duration, keywords=None):
    """把 [(en, zh, start, end), ...] 渲成一组透明 PNG。

    返回 [{'png': Path, 'start': float, 'end': float}, ...]，可直接喂给
    subtitles.overlay_filtergraph（用 margin_v=MARGIN_V）。

    每张 PNG 是一个紧贴文字的块：英文块在上、中文行在下，块底对齐字幕基线。
    """
    from PIL import Image, ImageDraw
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob('bisub_*.png'):
        old.unlink()

    fe, fz = font_en(), font_zh()
    en_lh = sum(fe.getmetrics())
    zh_lh = sum(fz.getmetrics())
    probe = ImageDraw.Draw(Image.new('RGBA', (10, 10)))

    events = []
    for idx, (en, zh, start, end) in enumerate(timed):
        if end <= start or start >= total_duration:
            continue
        end = min(end, total_duration)

        en_lines = wrap_tokens(probe, tokenize(en, keywords), fe, MAX_TEXT_W) if en else []
        zh_lines = wrap_cjk(probe, zh, fz, MAX_TEXT_W) if zh else []

        widths = [sum(_measure(probe, s, fe) for s, _ in merge_runs(l)) for l in en_lines]
        widths += [_measure(probe, l, fz) for l in zh_lines]
        block_w = int(max(widths, default=1)) + PAD * 2
        block_h = int(en_lh * len(en_lines)
                      + (LINE_GAP if en_lines and zh_lines else 0)
                      + zh_lh * len(zh_lines)) + PAD * 2

        img = Image.new('RGBA', (block_w, block_h), (0, 0, 0, 0))
        cx = block_w / 2
        y = PAD
        for line in en_lines:
            _draw_line(img, merge_runs(line), fe, cx, y, EN_COLOR)
            y += en_lh
        if en_lines and zh_lines:
            y += LINE_GAP
        for line in zh_lines:
            _draw_line(img, [(line, False)], fz, cx, y, ZH_COLOR)
            y += zh_lh

        png = out_dir / f'bisub_{idx:03d}.png'
        img.save(png)
        events.append({'png': png, 'start': start, 'end': end})

    return sorted(events, key=lambda e: e['start'])


# ── 双语 SRT 解析 ───────────────────────────────────────────────
_TS = re.compile(r'(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)')


def parse_bilingual_srt(path: Path, en_first=True):
    """解析双语 SRT → [(en, zh, start, end), ...]。

    每块正文两行：默认第一行英文、第二行中文（en_first=False 则反过来）。
    只有一行正文时，按是否含 CJK 字符判断它是哪一种语言。
    """
    text = Path(path).read_text(encoding='utf-8', errors='replace').strip()
    out = []
    for block in re.split(r'\n\s*\n', text):
        m = _TS.search(block)
        if not m:
            continue
        g = list(map(int, m.groups()))
        st = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
        en_t = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
        body = [l.strip() for l in block.splitlines()
                if l.strip() and not _TS.search(l) and not l.strip().isdigit()]
        if not body:
            continue
        if len(body) == 1:
            has_cjk = any('一' <= c <= '鿿' for c in body[0])
            a, b = ('', body[0]) if has_cjk else (body[0], '')
        else:
            a, b = (body[0], ' '.join(body[1:])) if en_first else (' '.join(body[1:]), body[0])
        out.append((a, b, st, en_t))
    return out
