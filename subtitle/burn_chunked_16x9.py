#!/usr/bin/env python3
"""分段烧字幕。

为什么不能一条链走到底：284 条字幕串成 284 级 overlay，**每一帧都要过完整条链**，
在 3786×2136 上基本跑不动（跑了 10 分钟输出还是 0 字节）。
改成按时间切段，每段只挂本段那十几条字幕，最后 concat 起来——
overlay 级数从 284 降到 ~15，速度回到 3 倍实时。
顺带把画布降到 1920×1080（源是录屏，降采样无损观感，且是投稿标准分辨率）。
"""
import json, subprocess, sys, math
from pathlib import Path

SRC  = Path(sys.argv[1]).expanduser().resolve()
OUT  = Path(sys.argv[2]).expanduser().resolve() if len(sys.argv) > 2 else \
       SRC.with_name(SRC.stem + '_带字幕.mp4')
SUBW = SRC.parent / f'.{SRC.stem}.subswork'
TMP  = Path("/tmp/_burn_chunks"); TMP.mkdir(exist_ok=True)
CHUNK = 20.0
MARGIN = 110  # 1920 画布          # 1920×1080 上的底边距
SCALE  = 1920

events = json.loads((SUBW/'events.json').read_text(encoding='utf-8'))
dur = float(subprocess.run(['ffprobe','-v','error','-show_entries','format=duration',
    '-of','csv=p=0',str(SRC)],capture_output=True,text=True).stdout.strip())
n = math.ceil(dur / CHUNK)
print(f'{dur:.1f}s → {n} 段，{len(events)} 条字幕')

parts = []
for c in range(n):
    t0, t1 = c*CHUNK, min((c+1)*CHUNK, dur)
    mine = [e for e in events if e['end'] > t0 and e['start'] < t1]
    outf = TMP/f'c{c:03d}.mp4'
    inputs = ['-ss',f'{t0}','-t',f'{t1-t0}','-i',str(SRC)]
    for e in mine: inputs += ['-i', e['png']]
    if mine:
        fp = [f'[0:v]scale={SCALE}:-2,crop={SCALE}:1080[base]']; cur='base'
        for i,e in enumerate(mine):
            lbl = 'vout' if i==len(mine)-1 else f's{i}'
            s = max(0, e['start']-t0); t = min(t1-t0, e['end']-t0)
            fp.append(f"[{cur}][{i+1}:v]overlay=x=(W-w)/2:y=H-h-{MARGIN}:"
                      f"enable='between(t,{s:.3f},{t:.3f})'[{lbl}]"); cur=lbl
        fc = ['-filter_complex', ';'.join(fp), '-map','[vout]','-map','0:a']
    else:
        fc = ['-vf', f'scale={SCALE}:-2,crop={SCALE}:1080', '-map','0:v','-map','0:a']
    cmd = ['ffmpeg','-y','-v','error'] + inputs + fc + [
        '-c:v','h264_videotoolbox','-b:v','12M','-c:a','aac','-b:a','192k', str(outf)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode: sys.exit(f'段 {c} 失败: {r.stderr[-400:]}')
    parts.append(outf); print(f'  段 {c+1}/{n} ({len(mine)} 条)', flush=True)

lst = TMP/'list.txt'
lst.write_text('\n'.join(f"file '{p}'" for p in parts), encoding='utf-8')
r = subprocess.run(['ffmpeg','-y','-v','error','-f','concat','-safe','0','-i',str(lst),
                    '-c','copy',str(OUT)], capture_output=True, text=True)
if r.returncode: sys.exit(f'拼接失败: {r.stderr[-400:]}')
print('完成 →', OUT)
