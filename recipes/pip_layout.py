#!/usr/bin/env python3
"""Choose one stable, safe PIP slot per static full-screen cue."""
import argparse
import hashlib
import json
import random


def intersects(a, b, pad=16):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw + pad and ax + aw + pad > bx and ay < by + bh + pad and ay + ah + pad > by


def choose_position(width, height, size, key_rects, seed, subtitle_rect=None, avoid=None):
    """Rectangles are pixel [x,y,w,h]. Raises when all four slots obscure content."""
    if size <= 0 or size >= min(width, height) / 2:
        raise ValueError("PIP size 应小于画面短边的一半")
    for rect in key_rects:
        if len(rect) != 4 or rect[2] <= 0 or rect[3] <= 0 or rect[0] < 0 or rect[1] < 0 or rect[0] + rect[2] > width or rect[1] + rect[3] > height:
            raise ValueError(f"key_rects 必须是画面内有效的 x,y,w,h：{rect}")
    margin = max(32, round(width * .045))
    top = max(round(height * .12), margin)
    middle = round(height * (.43 if height > width else .40))
    slots = {
        "left_top": (margin, top, size, size),
        "right_top": (width - margin - size, top, size, size),
        "left_middle": (margin, middle, size, size),
        "right_middle": (width - margin - size, middle, size, size),
    }
    if subtitle_rect is None:
        subtitle_rect = (0, round(height * (.68 if height > width else .80)), width, height)
    blocked = list(key_rects) + [subtitle_rect]
    safe = [(name, box) for name, box in slots.items() if not any(intersects(box, rect) for rect in blocked)]
    if not safe:
        raise ValueError("四个位置都挡住字幕或关键画面；缩小 PIP、调整内容裁切，或本镜头不放 PIP")
    if avoid and len(safe) > 1:
        safe = [(name, box) for name, box in safe if name != avoid]
    rng = random.Random(int(hashlib.sha256(str(seed).encode()).hexdigest()[:16], 16))
    return rng.choice(safe)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frame", choices=("9x16", "16x9"), required=True)
    ap.add_argument("--size", type=int, help="默认竖屏 280px／横屏 300px")
    ap.add_argument("--key", action="append", default=[], help="关键视觉区 x,y,w,h；可重复")
    ap.add_argument("--seed", required=True, help="cue id 或来源名，同一镜头位置保持不变")
    args = ap.parse_args()
    w, h = (1080, 1920) if args.frame == "9x16" else (1920, 1080)
    keys = [tuple(map(int, value.split(","))) for value in args.key]
    if any(len(r) != 4 for r in keys):
        ap.error("--key 必须是 x,y,w,h")
    name, box = choose_position(w, h, args.size or (280 if h > w else 300), keys, args.seed)
    print(json.dumps({"position": name, "x": box[0], "y": box[1], "size": box[2]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
