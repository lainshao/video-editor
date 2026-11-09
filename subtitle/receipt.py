"""Evidence that a final video was produced by the standard subtitle CLI."""
import hashlib
import json
from pathlib import Path


def video_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_receipt(video: Path, style: str, margin: int, burner: str):
    target = video.with_suffix(".subtitle.json")
    data = {"video_sha256": video_sha256(video), "style": style, "margin": margin, "burner": burner}
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target
