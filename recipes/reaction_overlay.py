#!/usr/bin/env python3
"""Add timed source screenshots or small graphic overlays to a talking-head video.

Cue JSON: [{"start": 2.0, "end": 6.2, "kind": "source_screenshot",
            "image": "/path/to/crop.png", "source_url": "https://example.com/article",
            "quote_text": "The exact quoted phrase", "x": 80, "y": 220}, ...]
Kinds: source_screenshot, image, tip, compare, card, sticker, emoji.
This is a static-image compositor, not a footage finder. Coordinates are on a 1080x1920
canvas; assets are kept in the supplied work directory for review/reuse.
"""
import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
INK = (30, 29, 29, 255)
CREAM = (255, 250, 241, 246)
ACCENT = (255, 107, 76, 255)
YELLOW = (255, 214, 73, 255)
FONT = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
EMOJI_FONT = "/System/Library/Fonts/Apple Color Emoji.ttc"


def font(size):
    return ImageFont.truetype(FONT, size)


def fit(draw, text, max_width, start=56, minimum=30):
    size = start
    while size > minimum and draw.textbbox((0, 0), text, font=font(size))[2] > max_width:
        size -= 2
    return font(size)


def emoji_image(char, size=140):
    im = Image.new("RGBA", (150, 150))
    ImageDraw.Draw(im).text((8, 4), char, font=ImageFont.truetype(EMOJI_FONT, 96), embedded_color=True)
    box = im.getbbox()
    return im.crop(box).resize((size, size), Image.Resampling.LANCZOS) if box else im


def shadow(size, radius=35):
    from PIL import ImageFilter
    a = Image.new("RGBA", size)
    d = ImageDraw.Draw(a)
    d.rounded_rectangle((24, 22, size[0]-24, size[1]-22), radius=radius, fill=(0, 0, 0, 55))
    return a.filter(ImageFilter.GaussianBlur(16))


def make_art(cue):
    kind = cue["kind"]
    text = cue.get("text", "")
    sub = cue.get("subtext", "")
    if kind == "emoji":
        return emoji_image(cue["emoji"], 240)
    if kind in {"image", "source_screenshot"}:
        src = Image.open(cue["image"]).convert("RGBA")
        size = (int(cue.get("w", 800 if kind == "source_screenshot" else 600)),
                int(cue.get("h", 380 if kind == "source_screenshot" else 350)))
        src.thumbnail(size, Image.Resampling.LANCZOS)
        art = Image.new("RGBA", size)
        art.alpha_composite(src, ((size[0]-src.width)//2, (size[1]-src.height)//2))
        return art
    if kind == "sticker":
        art = Image.new("RGBA", (520, 220))
        art.alpha_composite(shadow(art.size))
        d = ImageDraw.Draw(art)
        d.rounded_rectangle((20, 18, 500, 200), radius=45, fill=CREAM, outline=INK, width=5)
        art.alpha_composite(emoji_image(cue.get("emoji", "💡"), 130), (44, 42))
        d.text((195, 79), text, font=fit(d, text, 275, 52), fill=INK, stroke_width=0)
        return art
    if kind == "tip":
        art = Image.new("RGBA", (780, 320))
        art.alpha_composite(shadow(art.size))
        d = ImageDraw.Draw(art)
        d.rounded_rectangle((20, 20, 760, 300), radius=34, fill=CREAM, outline=INK, width=4)
        d.rounded_rectangle((48, 44, 210, 100), radius=24, fill=YELLOW)
        d.text((70, 53), f'TIP {cue.get("number", "")}', font=font(35), fill=INK)
        d.text((48, 125), text, font=fit(d, text, 675, 60), fill=INK)
        if sub:
            d.text((49, 217), sub, font=fit(d, sub, 665, 34, 26), fill=(95, 90, 84, 255))
        return art
    if kind == "compare":
        art = Image.new("RGBA", (800, 340))
        art.alpha_composite(shadow(art.size))
        d = ImageDraw.Draw(art)
        d.rounded_rectangle((20, 20, 780, 320), radius=34, fill=CREAM, outline=INK, width=4)
        a, b = text.split("|", 1)
        d.rounded_rectangle((46, 65, 387, 270), radius=27, fill=(255, 230, 225, 255))
        d.rounded_rectangle((413, 65, 754, 270), radius=27, fill=(220, 244, 220, 255))
        d.text((77, 125), a.strip(), font=fit(d, a.strip(), 275, 45), fill=INK)
        d.text((443, 125), b.strip(), font=fit(d, b.strip(), 275, 45), fill=INK)
        return art
    # card: small browser/article/quote panel
    art = Image.new("RGBA", (800, 360))
    art.alpha_composite(shadow(art.size))
    d = ImageDraw.Draw(art)
    d.rounded_rectangle((20, 20, 780, 340), radius=32, fill=CREAM, outline=INK, width=4)
    d.rounded_rectangle((20, 20, 780, 84), radius=32, fill=(241, 232, 216, 255))
    d.rectangle((20, 65, 780, 85), fill=(241, 232, 216, 255))
    for cx, color in [(62, ACCENT), (95, YELLOW), (128, (112, 187, 132, 255))]:
        d.ellipse((cx-9, 43, cx+9, 61), fill=color)
    eyebrow = cue.get("eyebrow", "ARTICLE / IDEA")
    d.text((50, 105), eyebrow, font=font(29), fill=ACCENT)
    d.text((50, 158), text, font=fit(d, text, 690, 58), fill=INK)
    if sub:
        d.text((52, 258), sub, font=fit(d, sub, 680, 32, 25), fill=(91, 86, 80, 255))
    return art


def ease_out_back(t):
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (t-1)**3 + c1 * (t-1)**2


def render_cue(cue, index, work, fps):
    art = make_art(cue)
    pad = 60
    cw, ch = art.width + 2*pad, art.height + 2*pad
    frames = max(3, round((cue["end"]-cue["start"]) * fps))
    folder = work / f"cue_{index:02d}"
    folder.mkdir(parents=True, exist_ok=True)
    for j in range(frames):
        t = j / fps
        dur = frames / fps
        enter = min(1, t / 0.30)
        opacity = max(0, min(1, t/0.15, (dur-t)/0.20))
        # Evidence must stay visually stable long enough to read; only graphic
        # reactions receive the bounce/slide treatment.
        steady = cue["kind"] in {"source_screenshot", "image"}
        scale = 1 if steady else 0.75 + 0.25 * ease_out_back(enter)
        sw, sh = max(1, round(art.width*scale)), max(1, round(art.height*scale))
        piece = art.resize((sw, sh), Image.Resampling.LANCZOS)
        if opacity < 1:
            piece.putalpha(piece.getchannel("A").point(lambda a: round(a*opacity)))
        frame = Image.new("RGBA", (cw, ch))
        x = (cw-sw)//2
        y = (ch-sh)//2 + (0 if steady else round(42*(1-enter)))
        frame.alpha_composite(piece, (x, y))
        frame.save(folder / f"f_{j:04d}.png")
    mov = work / f"cue_{index:02d}.mov"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-framerate", str(fps),
                    "-i", str(folder / "f_%04d.png"), "-c:v", "qtrle", "-pix_fmt", "argb", str(mov)], check=True)
    return mov, cw, ch


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("cues", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--allow-graphic-cards", action="store_true",
                    help="Opt in to the old bordered graphic templates; disabled by default")
    ap.add_argument("--audio-reencode", action="store_true",
                    help="Reencode audio to AAC only if the original stream cannot be copied")
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    cues = json.loads(args.cues.read_text())
    duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
        "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(args.video)]))
    dims = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(args.video)]).decode().strip()
    if dims != f"{W}x{H}":
        ap.error(f"This preset expects {W}x{H} portrait video; received {dims}")
    for cue in cues:
        assert 0 <= cue["start"] < cue["end"] <= duration + .1, cue
        assert cue["kind"] in {"source_screenshot", "image", "sticker", "card", "tip", "compare", "emoji"}, cue
        if cue["kind"] in {"sticker", "card", "tip", "compare", "emoji"} and not args.allow_graphic_cards:
            ap.error("Old bordered cards/Emoji are disabled; use real source screenshots or pass --allow-graphic-cards for a specifically approved design")
        if cue["kind"] == "source_screenshot":
            assert cue.get("source_url") and cue.get("quote_text") and cue.get("image"), cue
        if cue["kind"] in {"source_screenshot", "image"}:
            assert Path(cue["image"]).is_file(), cue
    inputs = ["-i", str(args.video)]
    parts = []
    prev = "[0:v]"
    for i, cue in enumerate(cues, 1):
        mov, cw, ch = render_cue(cue, i, args.work, args.fps)
        inputs += ["-itsoffset", str(cue["start"]), "-i", str(mov)]
        x = int(cue.get("x", (W-cw)//2))
        y = int(cue.get("y", 210))
        assert 0 <= x and x+cw <= W and 190 <= y and y+ch <= 1632, cue
        nxt = f"[v{i}]"
        parts.append(f"{prev}[{i}:v]overlay=x={x}:y={y}:format=auto:eof_action=pass:repeatlast=0{nxt}")
        prev = nxt
    parts.append(f"{prev}format=yuv420p[vout]")
    audio = ["-c:a", "aac", "-b:a", "192k"] if args.audio_reencode else ["-c:a", "copy"]
    cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error"] + inputs + [
        "-filter_complex", ";".join(parts), "-map", "[vout]", "-map", "0:a?",
        "-c:v", "h264_videotoolbox", "-b:v", "8M", "-pix_fmt", "yuv420p",
        *audio, "-t", str(duration), "-movflags", "+faststart", str(args.out)]
    subprocess.run(cmd, check=True)
    print(f"{len(cues)} cues / {duration:.1f}s -> {args.out}")


if __name__ == "__main__":
    main()
