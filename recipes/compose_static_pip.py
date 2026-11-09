#!/usr/bin/env python3
"""Compose full-screen static source cues with a moving circular speaker PIP.

Use before subtitle burning. JSON shape is documented in compose_static_pip.example.json.
"""
import argparse
import json
import subprocess
from pathlib import Path

from pip_layout import choose_position


def probe(path):
    data = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height", "-of", "json", str(path)]))
    return float(data["format"]["duration"]), next((s["width"], s["height"]) for s in data["streams"] if "width" in s)


def audio_codec(path):
    return subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1:nokey=1", str(path)], text=True).strip()


def compose(spec_path):
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    root = spec_path.parent
    def path(value):
        p = Path(value).expanduser()
        return p if p.is_absolute() else root / p
    speech, out = path(spec["speech"]), path(spec["out"])
    duration, (w, h) = probe(speech)
    if (w, h) not in ((1080, 1920), (1920, 1080)):
        raise ValueError("口播画幅需为 1080×1920 或 1920×1080")
    cues = spec.get("cues", [])
    if not cues:
        raise ValueError("至少填写一条静态全屏 cue")
    checked = []
    previous_position = None
    for i, cue in enumerate(cues):
        start, end = float(cue["start"]), float(cue["end"])
        source = path(cue["source"])
        if not source.exists() or start < 0 or end <= start or end > duration + .05:
            raise ValueError(f"cue {i+1} 素材或时间无效")
        if cue.get("pip", True):
            if "key_rects" not in cue or not cue["key_rects"]:
                raise ValueError(f"cue {i+1} 请标关键视觉区 key_rects；不能盲选 PIP 位置")
            size = int(cue.get("pip_size", 280 if h > w else 300))
            name, box = choose_position(w, h, size, cue["key_rects"], cue.get("id", f"cue-{i+1}"), avoid=previous_position)
            previous_position = name
            print(f"cue {i+1}: PIP {name} @ {box[:2]}, {size}px")
        else:
            box = None
            print(f"cue {i+1}: no PIP")
        checked.append((cue, source, start, end, box))
    pip_count = sum(box is not None for _, _, _, _, box in checked)
    cmd = ["ffmpeg", "-nostdin", "-y", "-i", str(speech)]
    for cue, source, start, end, _ in checked:
        if source.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            cmd += ["-loop", "1", "-framerate", "30", "-t", str(end-start), "-itsoffset", str(start), "-i", str(source)]
        else:
            cmd += ["-itsoffset", str(start), "-i", str(source)]
    base = f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30"
    if pip_count:
        branches = ["[base]"] + [f"[face{i}]" for i in range(pip_count)]
        filters = [base + f",split={len(branches)}" + "".join(branches)]
    else:
        filters = [base + "[base]"]
    prev, face_idx = "[base]", 0
    for i, (cue, source, start, end, box) in enumerate(checked, 1):
        content = f"[content{i}]"
        filters.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1{content}")
        nextv = f"[v{i}a]"
        filters.append(f"{prev}{content}overlay=0:0:enable='between(t,{start},{end})':eof_action=pass:shortest=0{nextv}")
        prev = nextv
        if box:
            x, y, size, _ = box
            inner = size - 8
            radius = size // 2
            face = f"[face{face_idx}]"
            pip = f"[pip{i}]"
            # Square face crop from upper part of portrait; continuous video, not a still avatar.
            filters.append(f"{face}crop='min(iw,ih)':'min(iw,ih)':'(iw-min(iw,ih))/2':'(ih-min(iw,ih))/5',scale={inner}:{inner},pad={size}:{size}:4:4:white,format=rgba,geq=r='r(X\\,Y)':g='g(X\\,Y)':b='b(X\\,Y)':a='255*lte(hypot(X-{radius}\\,Y-{radius})\\,{radius})'{pip}")
            nextv = f"[v{i}b]"
            filters.append(f"{prev}{pip}overlay={x}:{y}:enable='between(t,{start},{end})':eof_action=pass:shortest=0{nextv}")
            prev = nextv
            face_idx += 1
    filters.append(f"{prev}format=yuv420p[vout]")
    out.parent.mkdir(parents=True, exist_ok=True)
    aenc = ["-c:a", "copy"] if audio_codec(speech) == "aac" else ["-c:a", "aac", "-b:a", "192k"]
    cmd += ["-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "0:a?", "-t", str(duration), "-c:v", "libx264", "-crf", "20", "-preset", "fast"] + aenc + ["-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    print("Done:", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", type=Path)
    args = ap.parse_args()
    compose(args.spec.resolve())
