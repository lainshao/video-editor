"""Finish a locked picture with a time-aligned music-free voice track."""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
import subprocess as sp

import numpy as np

SR = 44100
DEFAULT = Path.home() / 'Movies/AI/专属配乐库/科技解说/01-CityPop-104BPM/科技解说01-CityPop-104BPM.wav'


def digest(path):
    with path.open('rb') as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1048576), b''):
            h.update(block)
        return h.hexdigest()


def probe(path):
    return json.loads(sp.check_output(['ffprobe', '-v', 'error', '-show_streams',
                                       '-of', 'json', path]))['streams']


def picture(path):
    return sp.check_output(['ffmpeg', '-v', 'error', '-i', path, '-map', '0:v:0',
                            '-c', 'copy', '-f', 'hash', '-'])


def audio(path):
    raw = sp.check_output(['ffmpeg', '-v', 'error', '-i', path, '-map', '0:a:0',
                           '-ac', '2', '-ar', str(SR), '-f', 'f32le', '-'])
    return np.frombuffer(raw, '<f4').reshape(-1, 2)


def rms(x):
    return float(np.sqrt(np.mean(x*x, dtype=np.float64)))


def arrange(track, n, bpm):
    if len(track) >= n:
        return track[:n].copy()
    # Repeat complete phrases only, keeping the intro and final cadence once.
    bar = 240 * SR / bpm
    start, end = round(8*bar), round(24*bar)
    if len(track) < end + SR:
        raise ValueError('曲目较短，请先提供足长编曲或至少 24 小节的音乐')
    repeats = math.ceil((n-len(track))/(end-start))
    return np.concatenate([track[:start], np.tile(track[start:end], (repeats, 1)),
                           track[end:]])[:n].copy()


def mix(voice, bed):
    # 50 ms envelope. Hold through breaths, anticipate speech, lift only in longer gaps.
    hop = SR // 20
    n = len(voice)
    frames = np.pad(voice, ((0, -n % hop), (0, 0))).reshape(-1, hop, 2)
    energy = np.mean(frames**2, axis=(1, 2))
    if rms(voice) < 1e-6 or rms(bed) < 1e-6:
        raise ValueError('静音轨，不能配乐')
    active = energy > np.percentile(energy, 95) * .003
    levels = np.convolve(np.pad(active.astype(float), (16, 5)), np.ones(22), 'valid')
    gain = np.where(levels > 0, 1., 1.58)
    gain = np.convolve(np.pad(gain, 4, mode='edge'), np.ones(9)/9, 'valid')
    bed *= np.interp(np.arange(n), np.arange(len(gain))*hop, gain)[:, None]
    fade = min(SR, n//3)
    bed[:fade//5] *= np.linspace(0, 1, fade//5)[:, None]
    bed[-fade:] *= np.linspace(1, 0, fade)[:, None]
    # Compare the same active frames on both tracks, before master processing.
    def speech_rms(track):
        blocks = np.pad(track, ((0, -n % hop), (0, 0))).reshape(-1, hop, 2)
        return rms(blocks[active])
    level = speech_rms(bed)
    if level < 1e-6:
        raise ValueError('说话时无可测配乐')
    bed *= .1 * speech_rms(voice) / level
    return voice + bed, 20*math.log10(speech_rms(voice)/speech_rms(bed))


def measure(path):
    # Meter only. Discard the filter output and read only input statistics.
    result = sp.run(['ffmpeg', '-nostats', '-i', path, '-map', '0:a:0',
                     '-af', 'loudnorm=print_format=json', '-f', 'null', '-'],
                    capture_output=True, text=True, check=True).stderr
    stats = json.loads(result[result.rindex('{'):result.rindex('}')+1])
    values = [float(stats['input_'+k]) for k in ('i', 'tp', 'lra')]
    if not all(map(math.isfinite, values)):
        raise ValueError('静音或音频过短，无法可靠测量，请复听原声')
    return dict(zip(('integrated_lufs', 'true_peak_dbtp', 'lra_lu'), values))


def alerts(stats):
    level = stats['integrated_lufs']
    warnings = []
    if level < -17:
        warnings.append('响度偏低')
    elif level > -13:
        warnings.append('响度偏高')
    if stats['true_peak_dbtp'] > -1:
        warnings.append('真峰值超过 -1 dBTP，请复听是否失真')
    return warnings


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('video', type=Path)
    p.add_argument('output', type=Path, nargs='?')
    p.add_argument('--check-voice', action='store_true', help='只读检测首条音轨，不导出')
    source = p.add_mutually_exclusive_group(required=False)
    source.add_argument('--voice', type=Path, help='已对齐的无配乐人声，可含已确认音效')
    source.add_argument('--clean-audio', action='store_true', help='已核实视频原声无背景音乐')
    p.add_argument('--music', type=Path, default=DEFAULT)
    p.add_argument('--bpm', type=float)
    p.add_argument('--subtitle-receipt', type=Path)
    args = p.parse_args()
    src, out = args.video, args.output
    if args.check_voice:
        if out or args.voice or args.clean_audio:
            p.error('只读检查仅需输入口播文件')
    elif not out or not (args.clean_audio or args.voice):
        p.error('混音需要输出路径和 --clean-audio 或 --voice')
    original = measure(args.voice or src)
    warnings = alerts(original)
    print(json.dumps(dict(source=original, warnings=warnings), ensure_ascii=False), flush=True)
    if args.check_voice:
        return
    if warnings:
        print('请告知用户，保留原声，不自动修音', file=sys.stderr)
    receipt = out.with_suffix('.music.json')
    sub = out.with_suffix('.subtitle.json')
    if any(f.exists() for f in (out, receipt, sub)):
        p.error('输出已存在，请另选文件名，避免覆盖')
    prior = args.subtitle_receipt or src.with_suffix('.subtitle.json')
    data = None
    if args.subtitle_receipt or prior.exists():
        data = json.loads(prior.read_text())
        if data['video_sha256'] != digest(src):
            p.error('字幕收据与输入视频不匹配')
    duration = float(next(s for s in probe(src) if s['codec_type']=='video')['duration'])
    n = round(SR * duration)
    voice = audio(args.voice or src)
    if abs(len(voice)-n) > SR*.1:
        p.error('人声与视频时长差超过 100 ms，请先对齐')
    voice = np.pad(voice[:n], ((0, max(0, n-len(voice))), (0, 0)))
    track = audio(args.music)
    if args.music != DEFAULT and len(track)<n and not (args.bpm and args.bpm>0):
        p.error('短曲延展需要指定 --bpm')
    mixed, gap = mix(voice, arrange(track, n, args.bpm or 104))
    if np.max(np.abs(mixed)) >= 1:
        p.error('混音有削波风险，未导出。先检查原声和配乐峰值，不自动限幅')
    out.parent.mkdir(parents=True, exist_ok=True)
    sp.run(['ffmpeg','-n','-v','error','-i',src,'-f','f32le','-ar',str(SR),'-ac','2',
            '-i','pipe:0','-map','0:v:0','-map','1:a:0','-map','0:s?','-c','copy',
            '-c:a','aac','-b:a','256k',
            '-movflags','+faststart',out],input=mixed.astype('<f4').tobytes(),check=True)
    if picture(src) != picture(out):
        raise ValueError('视频流变化，不能沿用字幕收据')
    final = measure(out)
    integrated, peak, lra = (final[k] for k in ('integrated_lufs','true_peak_dbtp','lra_lu'))
    streams = probe(out)
    delta = max(abs(float(s['duration'])-duration) for s in streams if s['codec_type'] in ('audio','video'))
    if peak > -1 or delta > .1:
        raise ValueError(f'导出检查未通过，勿交付。先检查配乐，不自动调整人声 {integrated=} {peak=} {delta=}')
    if alerts(final):
        print('混音后请复核：' + '、'.join(alerts(final)), file=sys.stderr)
    sha = digest(out)
    info = dict(source_audio=original, source_warnings=warnings, final_warnings=alerts(final),
                voice_gain_db=0, video_sha256=sha, music=str(args.music.resolve()), music_sha256=digest(args.music),
                voice=str((args.voice or src).resolve()), speech_gap_db=round(gap,2),
                integrated_lufs=integrated, true_peak_dbtp=peak, lra_lu=lra, duration_error_s=delta)
    if data is not None:
        data.update(source_video_sha256=data['video_sha256'],video_sha256=sha)
        sub.write_text(json.dumps(data,ensure_ascii=False,indent=2))
    receipt.write_text(json.dumps(info,ensure_ascii=False,indent=2))
    print(receipt, integrated, peak, lra, gap)


if __name__ == '__main__':
    main()
