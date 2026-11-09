#!/usr/bin/env python3
"""Video-editor P0 gate: check cue plan, then build final-frame review evidence.

Usage:
  python3 preflight.py plan project.json
  python3 preflight.py final project.json
  python3 preflight.py final project.json --review reviewed.json

The final command only passes after a human has checked the extracted frames.
Review JSON must contain the current video SHA-256 and all required checks.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

VISUAL_KINDS = {"source", "source_progressive_highlight", "static_pip", "company_site", "product", "broll", "chart", "list", "listicle", "numbered_pills", "tenure_bullets", "reaction", "cutaway", "opener", "chyron", "stock", "card", "tip", "compare"}
DECORATIVE_KINDS = {"emoji", "sticker"}
REVIEW_KEYS = ("title_visible_at_1s_and_3s", "subtitle_position_and_style", "subtitle_no_logo_pip_credit_collision")


def media_info(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height", "-of", "json", str(path)], capture_output=True, text=True, check=True)
    data = json.loads(p.stdout)
    video = next((s for s in data["streams"] if "width" in s), None)
    if not video:
        raise ValueError("视频没有画面流")
    return float(data["format"]["duration"]), video["width"], video["height"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    base = path.parent
    def resolve(value):
        p = Path(value).expanduser()
        return p if p.is_absolute() else base / p
    data["_video"] = resolve(data["video"])
    data["_base"] = base
    return data


def check_plan(d):
    errors, warnings = [], []
    duration = float(d.get("duration", 0))
    cues = d.get("cues", [])
    if duration <= 0:
        errors.append("duration 必须大于 0")
    for i, cue in enumerate(cues, 1):
        try:
            s, e = float(cue["start"]), float(cue["end"])
            if s < 0 or e <= s or e > duration + 0.1:
                errors.append(f"cue {i} 时间不合法: {s}–{e}")
            if cue.get("kind") not in VISUAL_KINDS | DECORATIVE_KINDS:
                errors.append(f"cue {i} kind 不在支持列表: {cue.get('kind')}")
        except (KeyError, TypeError, ValueError):
            errors.append(f"cue {i} 缺少有效 start/end")
    title = d.get("title", {})
    if d.get("title_required", True):
        if not title.get("text"):
            errors.append("要求视频标题，但 title.text 为空")
        openers = [c for c in cues if c.get("kind") == "opener" and float(c.get("start", -1)) <= 0.1 and float(c.get("end", 0)) >= 3]
        if not openers:
            errors.append("要求视频标题，但 0 秒没有持续到至少 3 秒的 opener cue")
    subtitle = d.get("subtitle", {})
    if subtitle.get("required", True):
        style = subtitle.get("style")
        expected = {"single": 375, "bilingual": 380}
        if style not in expected:
            errors.append("字幕 style 必须是 single 或 bilingual")
        else:
            margin = subtitle.get("margin")
            if not isinstance(margin, int) or margin < 288:
                errors.append("9:16 字幕 margin 必须 >= 288px")
            elif margin != expected[style] and not subtitle.get("user_approved_override", False):
                errors.append(f"{style} 字幕默认 margin={expected[style]}px，变更需 user_approved_override=true")
        if subtitle.get("burner") not in ("add_subtitles.py", "add_bilingual_subtitles.py"):
            errors.append("字幕必须走标准 CLI；单片脚本无法保证安全位置")
    if not cues or duration <= 0:
        errors.append("需要完整 cue 时间轴才能查视觉空档")
        return errors, warnings
    # Merge overlapping intervals; ordinary subtitles, static logos, and talking-head do not count.
    spans = sorted((max(0, float(c["start"])), min(duration, float(c["end"]))) for c in cues if c.get("kind") in VISUAL_KINDS and "start" in c and "end" in c and isinstance(c["start"], (int, float)) and isinstance(c["end"], (int, float)))
    merged = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
        else:
            merged.append((s, e))
    gaps, cursor = [], 0.0
    for s, e in merged:
        if s - cursor > 8:
            gaps.append((cursor, s))
        cursor = max(cursor, e)
    if duration - cursor > 8:
        gaps.append((cursor, duration))
    exceptions = d.get("gap_exceptions", [])
    for s, e in gaps:
        exception = next((x for x in exceptions if abs(float(x.get("start", -99)) - s) <= 0.2 and abs(float(x.get("end", -99)) - e) <= 0.2 and x.get("reason")), None)
        if exception:
            warnings.append(f"保留纯人像 {s:.1f}–{e:.1f}s ({e-s:.1f}s)：{exception['reason']}")
        else:
            errors.append(f"无辅助视觉 {s:.1f}–{e:.1f}s ({e-s:.1f}s)，超过 8 秒；补证据画面或写 gap_exceptions 理由")
    if duration >= 30 and len(cues) / duration * 60 >= 8:
        warnings.append(f"cue 密度 {len(cues)/duration*60:.1f}/分钟，建议删掉重复或装饰 cue")
    return errors, warnings


def final_frames(d, duration, outdir):
    outdir.mkdir(parents=True, exist_ok=True)
    times = [("标题 1s", 1.0), ("标题 3s", 3.0)]
    for item in d.get("review_frames", []):
        times.append((item["label"], float(item["time"])))
    kinds = {item.get("kind") for item in d.get("review_frames", [])}
    if not {"short_subtitle", "long_subtitle", "collision"}.issubset(kinds):
        raise ValueError("review_frames 必须分别有 short_subtitle、long_subtitle、collision；collision 选 PIP/Logo/署名同屏")
    pip_cues = [c for c in d.get("cues", []) if c.get("kind") == "static_pip" or c.get("pip") is True]
    if pip_cues:
        collision_times = [float(item["time"]) for item in d["review_frames"] if item.get("kind") == "collision"]
        if not any(float(c["start"]) <= t <= float(c["end"]) for c in pip_cues for t in collision_times):
            raise ValueError("有 PIP cue 时，至少一张 collision 审片帧必须落在 PIP 实际出现的时间窗内")
    frames = []
    for idx, (label, t) in enumerate(times):
        if t < 0 or t >= duration:
            raise ValueError(f"review frame {label}: {t}s 超出成片时长")
        dest = outdir / f"{idx:02d}_{t:.2f}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", str(d["_video"]), "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "2", str(dest)], check=True)
        frames.append((label, t, dest))
    images = [Image.open(path).convert("RGB") for _, _, path in frames]
    w = images[0].width
    h = images[0].height + 48
    cols = min(4, len(images))
    rows = (len(images) + cols - 1) // cols
    sheet = Image.new("RGB", (w * cols, h * rows), "#eef2f7")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Hiragino Sans GB.ttc", 18)
    except OSError:
        font = ImageFont.load_default()
    for i, ((label, t, _), im) in enumerate(zip(frames, images)):
        x, y = (i % cols) * w, (i // cols) * h
        sheet.paste(im, (x, y + 48))
        draw.text((x + 8, y + 10), f"{t:.1f}s  {label}", fill="#111827", font=font)
    sheet.save(outdir / "contact_sheet.jpg", quality=90)
    return outdir / "contact_sheet.jpg"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("plan", "final"))
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--review", type=Path, help="人工看完 contact_sheet 后填写的 JSON")
    args = ap.parse_args()
    d = load(args.manifest.resolve())
    errors, warnings = check_plan(d)
    for m in warnings: print("WARN", m)
    for m in errors: print("FAIL", m)
    if errors or args.stage == "plan":
        print("PASS plan" if not errors else f"FAIL plan: {len(errors)} 项")
        return bool(errors)
    if d.get("title_required", True):
        asset = d.get("title", {}).get("asset")
        if not asset or not (d["_base"] / asset).exists() and not Path(asset).expanduser().exists():
            print("FAIL title.asset 不存在；交片必须有实际标题层文件")
            return True
    if not d["_video"].exists():
        print("FAIL 成片文件不存在", d["_video"])
        return True
    duration, width, height = media_info(d["_video"])
    if (width, height) != (1080, 1920):
        print(f"FAIL 成片画幅 {width}x{height}，当前 P0 门只支持 9:16 的 1080x1920")
        return True
    if abs(duration - float(d["duration"])) > 0.6:
        print(f"FAIL 成片 {duration:.2f}s 与 cue 表 {d['duration']}s 相差超过 0.6 秒")
        return True
    outdir = d["_base"] / "_review" / "preflight"
    sheet = final_frames(d, duration, outdir)
    digest = sha256(d["_video"])
    print("REVIEW", sheet)
    print("VIDEO_SHA256", digest)
    if d.get("subtitle", {}).get("required", True):
        receipt_value = d["subtitle"].get("receipt")
        receipt_path = ((d["_base"] / receipt_value) if receipt_value and not Path(receipt_value).expanduser().is_absolute()
                        else Path(receipt_value).expanduser() if receipt_value else d["_video"].with_suffix(".subtitle.json"))
        if not receipt_path.exists():
            print("FAIL 缺少标准字幕 CLI 的 receipt:", receipt_path)
            return True
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        expected = d["subtitle"]
        if any(receipt.get(k) != v for k, v in (("video_sha256", digest), ("style", expected["style"]), ("margin", expected["margin"]), ("burner", expected["burner"]))):
            print("FAIL 字幕 receipt 与当前视频或计划参数不一致；请从标准 CLI 重新烧字幕")
            return True
    if not args.review:
        sample = {"video_sha256": digest, "title_visible_at_1s_and_3s": False, "subtitle_position_and_style": False, "subtitle_no_logo_pip_credit_collision": False}
        target = outdir / "review_example.json"
        target.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("FAIL 请看 contact_sheet；确认后复制并填写", target)
        return True
    review = json.loads(args.review.read_text(encoding="utf-8"))
    if review.get("video_sha256") != digest or any(review.get(k) is not True for k in REVIEW_KEYS):
        print("FAIL review 没有覆盖当前成片，或标题/字幕/遮挡仍有未通过项")
        return True
    print("PASS final: P0 交片检查通过")
    return False


if __name__ == "__main__":
    try:
        sys.exit(int(main()))
    except (ValueError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(f"FAIL {exc}")
