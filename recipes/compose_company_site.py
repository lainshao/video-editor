#!/usr/bin/env python3
"""Full-screen real company website recording + continuous speaker PIP.

The source must be a captured site video. A stock-video cue is rejected here.
"""
import argparse
import json
import tempfile
from pathlib import Path

from compose_static_pip import compose, probe


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", type=Path, help="JSON; see compose_company_site.example.json")
    args = ap.parse_args()
    spec_path = args.spec.resolve()
    data = json.loads(spec_path.read_text(encoding="utf-8"))
    root = spec_path.parent

    def resolve(value):
        path = Path(value).expanduser()
        return path if path.is_absolute() else (root / path).resolve()

    speech, out = resolve(data["speech"]), resolve(data["out"])
    speech_duration, _ = probe(speech)
    cues = data.get("cues", [])
    if not cues:
        raise ValueError("至少要有一个官网 cue")
    normalized = []
    for index, cue in enumerate(cues, 1):
        if cue.get("kind", "company_site") != "company_site":
            raise ValueError(f"cue {index} 不是 company_site；stock B-roll 不走官网 PIP 模板")
        url = cue.get("source_url", "")
        if not url.startswith(("https://", "http://")):
            raise ValueError(f"cue {index} 缺原始官网链接 source_url")
        site_video = resolve(cue["site_video"])
        if site_video.suffix.lower() not in (".mp4", ".mov", ".webm", ".mkv") or not site_video.is_file():
            raise ValueError(f"cue {index} 必须提供真实官网录屏视频 site_video")
        start, end = float(cue["start"]), float(cue["end"])
        site_duration, _ = probe(site_video)
        if start < 0 or end <= start or end > speech_duration + .05 or site_duration + .05 < end - start:
            raise ValueError(f"cue {index} 时段或官网录屏长度不匹配")
        if cue.get("pip", True) is False and not cue.get("pip_exception_reason"):
            raise ValueError(f"cue {index} 官网默认 PIP；关闭时请写 pip_exception_reason")
        normalized_cue = {
            "id": cue.get("id", f"site-{index}"), "source": str(site_video),
            "start": start, "end": end, "pip": cue.get("pip", True),
            "key_rects": cue.get("key_rects", []),
        }
        if "pip_size" in cue:
            normalized_cue["pip_size"] = cue["pip_size"]
        normalized.append(normalized_cue)
    payload = {"speech": str(speech), "out": str(out), "cues": normalized}
    with tempfile.TemporaryDirectory(prefix="company_site_pip_") as td:
        intermediate = Path(td) / "compose.json"
        intermediate.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        compose(intermediate)


if __name__ == "__main__":
    main()
