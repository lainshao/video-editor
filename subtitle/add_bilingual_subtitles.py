#!/usr/bin/env python3
"""add_bilingual_subtitles.py — 给成片烧双语字幕（英上白 / 中下奶黄，无框）。

模板 F，2026-08-13 冻结。样式规格见 bilingual.py 顶部。

用法:
  add_bilingual_subtitles.py <video> --srt <bilingual.srt> [options]

参数:
  --srt PATH        双语 SRT，每块两行正文（默认第一行英文、第二行中文）
  --zh-first        SRT 里中文在第一行
  --out PATH        输出路径（默认 <video_dir>/<stem>_bisub.mp4）
  --margin PX       字幕块底边距画面底部（默认 bilingual.MARGIN_V = 380）
  --keywords "a,b"  英文行的关键词高亮（默认不启用；中文行已经是黄的，慎用）
  --quality         libx264 CRF 19（慢、体积小）；默认 videotoolbox 快编
  --preview T1,T2   只抽这几个时间点出对照 PNG，不烧片（用来审样式）

典型流程：先 --preview 抽帧确认，再不带 --preview 烧整片。
"""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import bilingual
import subtitles
from receipt import write_receipt


def video_duration(video: Path) -> float:
    return float(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
        '-of', 'default=noprint_wrappers=1:nokey=1', str(video)]).strip())


def make_preview(video: Path, timed, events, times, work: Path, margin: int):
    """在指定时间点把字幕层合到真实帧上，产出审样式用的 JPG。"""
    from PIL import Image
    outs = []
    prev_dir = work / 'preview'
    prev_dir.mkdir(parents=True, exist_ok=True)
    for t in times:
        frame = prev_dir / f'frame_{t}.png'
        subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(t), '-i', str(video),
                        '-frames:v', '1', '-vf', f'scale={bilingual.CANVAS_W}:{bilingual.CANVAS_H}',
                        str(frame), '-y'], check=True)
        base = Image.open(frame).convert('RGBA')
        hit = next((e for e in events if e['start'] <= t <= e['end']), None)
        if hit:
            layer = Image.open(hit['png']).convert('RGBA')
            x = (base.width - layer.width) // 2
            y = base.height - layer.height - margin
            base.alpha_composite(layer, (x, y))
        out = prev_dir / f'preview_{t}.jpg'
        base.convert('RGB').save(out, quality=93)
        outs.append(out)
    return outs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('video', type=Path)
    ap.add_argument('--srt', type=Path, required=True)
    ap.add_argument('--zh-first', action='store_true')
    ap.add_argument('--out', type=Path, default=None)
    ap.add_argument('--margin', type=int, default=bilingual.MARGIN_V)
    ap.add_argument('--allow-margin-override', action='store_true',
                    help='explicitly acknowledge a user-approved margin change')
    ap.add_argument('--keywords', default='')
    ap.add_argument('--quality', action='store_true')
    ap.add_argument('--preview', default='')
    args = ap.parse_args()

    if args.margin < 288:
        ap.error('9:16 字幕底边距不得低于 288px；请上移 PIP、Logo 或署名，不要下压字幕')
    if args.margin != bilingual.MARGIN_V and not args.allow_margin_override:
        ap.error(f'双语模板 F 默认 margin={bilingual.MARGIN_V}px；改位置需显式加 --allow-margin-override')

    video = args.video.expanduser().resolve()
    srt = args.srt.expanduser().resolve()
    for p, what in ((video, 'video'), (srt, 'srt')):
        if not p.exists():
            sys.exit(f"Error: {what} not found: {p}")

    out = (args.out.expanduser().resolve() if args.out
           else video.with_name(video.stem + '_bisub.mp4'))
    work = video.parent / f'.{video.stem}.bisubwork'
    keywords = [k.strip() for k in args.keywords.split(',') if k.strip()]

    dur = video_duration(video)
    timed = bilingual.parse_bilingual_srt(srt, en_first=not args.zh_first)
    if not timed:
        sys.exit(f"Error: no captions parsed from {srt.name}")
    print(f"Video: {video.name} ({dur:.1f}s) | SRT: {srt.name} ({len(timed)} 条)")

    events = bilingual.render_bilingual_pngs(timed, work / 'bisub_png', dur, keywords)
    print(f"Rendered {len(events)} 双语字幕 PNG (margin={args.margin})")

    if args.preview:
        times = [float(t) for t in args.preview.split(',') if t.strip()]
        outs = make_preview(video, timed, events, times, work, args.margin)
        print("\n预览（未烧片）:")
        for o in outs:
            print(f"  {o}")
        return

    inputs = ['-i', str(video)]
    for ev in events:
        inputs += ['-loop', '1', '-t', f'{dur:.3f}', '-i', str(Path(ev['png']).resolve())]
    parts, _ = subtitles.overlay_filtergraph(events, base_label='0:v',
                                             first_img_idx=1, out_label='vout',
                                             margin_v=args.margin)
    if args.quality:
        enc = ['-c:v', 'libx264', '-profile:v', 'high', '-preset', 'medium', '-crf', '19']
    else:
        enc = ['-c:v', 'h264_videotoolbox', '-b:v', '8M', '-maxrate', '10M',
               '-bufsize', '16M', '-profile:v', 'high']
    cmd = ['ffmpeg', '-y'] + inputs + [
        '-filter_complex', ';'.join(parts),
        '-map', '[vout]', '-map', '0:a?',
    ] + enc + [
        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k',
        '-movflags', '+faststart', str(out),
    ]
    print(f"Burning → {out}")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print('\n'.join(proc.stderr.splitlines()[-30:]))
        sys.exit(f"ffmpeg failed ({proc.returncode})")
    receipt = write_receipt(out, "bilingual", args.margin, "add_bilingual_subtitles.py")
    print(f"\n✓ Done: {out}\nSubtitle receipt: {receipt}")


if __name__ == '__main__':
    main()
