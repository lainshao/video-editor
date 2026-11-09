#!/usr/bin/env python3
"""复用字幕模块的转写+修正+渲 PNG，只到 events 为止，不碰它的 ffmpeg（那步太慢）。"""
import json, os, sys
from pathlib import Path
SUB = Path.home()/'.claude/skills/video-editor/subtitle'
sys.path.insert(0, str(SUB))
import subtitles, importlib.util
spec = importlib.util.spec_from_file_location('addsub', SUB/'add_subtitles.py')
A = importlib.util.module_from_spec(spec); sys.modules['addsub']=A; spec.loader.exec_module(A)

VIDEO = Path(sys.argv[1]); CORR = sys.argv[2]; KW = sys.argv[3].split(',')
work = VIDEO.parent/f'.{VIDEO.stem}.subswork'
OUT_W = int(os.environ.get('OUT_W', '1920'))   # 成片画布宽
# ⚠️ PNG 必须按**成片画布**渲，不是按源素材画布。
#    源是 3786 宽、成片 1920 时，若按 3786 渲，字会放大两倍还被折行切碎（285 条 vs 149 条）。
# 字号对齐用户 2026-08-20 给的参考帧：方框贴合文字、黑底更实
subtitles.SUB_FONT_SIZE=round(48*OUT_W/1920); subtitles.SUB_MAX_W=round(1180*OUT_W/1920)
subtitles.SUB_BOX_ALPHA=205
subtitles.SUB_PAD_X=22; subtitles.SUB_PAD_Y=10; subtitles.SUB_RADIUS=8

rules = A.load_corrections(A.DEFAULT_CORRECTIONS_FILE, CORR)
dur = A.video_duration(VIDEO)
tj = work/'transcript.json'                      # 复用已转写好的，不重跑 whisper
trans = json.loads(tj.read_text(encoding='utf-8', errors='replace'))
timed = []
for c in trans['transcription']:
    t = A.apply_corrections(c['text'].strip(), rules)
    if t: timed.append((t, c['offsets']['from']/1000.0, c['offsets']['to']/1000.0))

kws = list(A.DEFAULT_KEYWORDS) + [x.strip() for x in KW if x.strip()]
events = subtitles.render_subtitle_pngs(timed, kws, work/'subs_png', dur)
(work/'events.json').write_text(json.dumps(
    [{'png':str(e['png']),'start':e['start'],'end':e['end']} for e in events],
    ensure_ascii=False), encoding='utf-8')
print(f'字幕 {len(events)} 条（原句 {len(timed)}）· 字号 {subtitles.SUB_FONT_SIZE}')
for t,s,e in timed[:6]: print(f'  {s:6.2f} {t[:44]}')
