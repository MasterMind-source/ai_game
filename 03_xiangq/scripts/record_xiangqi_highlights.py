#!/usr/bin/env python3
"""Record 1080p BT.709/30fps Xiangqi highlight clips via Playwright + FFmpeg.

Bridges data/replays/arena_finals_highlights/index.json directly into the
V2.15 video production pipeline's ref/highlights/ real-footage asset pool.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
HIGHLIGHTS_INDEX = ROOT / "data/replays/arena_finals_highlights/index.json"
OUT_DIR = ROOT / "ref/highlights"


def wait_http(url: str, timeout_s: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.4)
    return False


def transcode_bt709_30fps(src_webm: Path, dst_mp4: Path) -> None:
    dst_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-i", str(src_webm),
        "-vf", "scale=1920:1080:flags=lanczos,fps=30",
        "-c:v", "libx264", "-preset", "medium", "-crf", "16",
        "-pix_fmt", "yuv420p",
        "-color_range", "tv", "-colorspace", "bt709",
        "-color_primaries", "bt709", "-color_trc", "bt709",
        "-an", str(dst_mp4),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def record_one(
    replay_id: str,
    frontend_url: str,
    dst_mp4: Path,
    *,
    step_ms: int = 500,
    theme: str = "obsidian",
    max_wait_s: float = 120.0,
) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    url = f"{frontend_url}/?broadcast=1&replay={replay_id}&autoplay=1&stepMs={step_ms}&theme={theme}"
    with tempfile.TemporaryDirectory(prefix="xiangqi_rec_") as tmp:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 1920, "height": 1080},
                record_video_dir=tmp,
                record_video_size={"width": 1920, "height": 1080},
            )
            page = context.new_page()
            page.goto(url, wait_until="networkidle")
            page.wait_for_selector('[data-broadcast-ready="true"]', timeout=15000)
            page.wait_for_selector('[data-replay-done="true"]', timeout=int(max_wait_s * 1000))
            page.wait_for_timeout(1200)  # Hold final checkmate frame
            video_path = Path(page.video.path()) if page.video else None
            context.close()
            browser.close()
        if not video_path or not video_path.is_file():
            raise RuntimeError(f"Playwright produced no video for {replay_id}")
        transcode_bt709_30fps(video_path, dst_mp4)
    return {"replay_id": replay_id, "mp4": str(dst_mp4.relative_to(ROOT)), "status": "OK"}


def main() -> None:
    parser = argparse.ArgumentParser(description="Record 1080p Xiangqi highlight MP4s via Playwright.")
    parser.add_argument("--index", default=str(HIGHLIGHTS_INDEX))
    parser.add_argument("--out-dir", default=str(OUT_DIR))
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--step-ms", type=int, default=450)
    parser.add_argument("--theme", choices=("obsidian", "paper"), default="obsidian")
    parser.add_argument("--backend-url", default="http://127.0.0.1:8000")
    parser.add_argument("--frontend-url", default="http://127.0.0.1:5173")
    parser.add_argument("--dry-run", action="store_true", help="Validate index & URLs without launching browser")
    args = parser.parse_args()

    idx_path = Path(args.index)
    if not idx_path.is_file():
        print(f"Highlights index not found: {idx_path}", file=sys.stderr)
        sys.exit(1)
    payload = json.loads(idx_path.read_text(encoding="utf-8"))
    items = (payload.get("highlights") or [])[: args.limit]
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        plan = [
            {
                "replay_id": it["replay_id"],
                "url": f"{args.frontend_url}/?broadcast=1&replay={it['replay_id']}&autoplay=1&stepMs={args.step_ms}&theme={args.theme}",
                "target_mp4": str((out_dir / f"{it['replay_id']}.mp4").relative_to(ROOT)),
            }
            for it in items
        ]
        print(json.dumps({"dry_run": True, "count": len(plan), "clips": plan}, ensure_ascii=False, indent=2))
        return

    if not shutil.which("ffmpeg"):
        print("ffmpeg is required for BT.709/30fps transcoding", file=sys.stderr)
        sys.exit(1)

    if not wait_http(f"{args.backend_url}/api/meta", timeout_s=3.0):
        print(f"Backend not reachable at {args.backend_url}; start FastAPI first.", file=sys.stderr)
        sys.exit(1)
    if not wait_http(args.frontend_url, timeout_s=3.0):
        print(f"Frontend not reachable at {args.frontend_url}; start Vite dev/preview first.", file=sys.stderr)
        sys.exit(1)

    results = []
    for it in items:
        rid = it["replay_id"]
        dst = out_dir / f"{rid}.mp4"
        results.append(record_one(rid, args.frontend_url, dst, step_ms=args.step_ms, theme=args.theme))

    manifest_path = out_dir / "recorded_highlights.json"
    manifest_path.write_text(json.dumps({"clips": results}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"recorded": len(results), "manifest": str(manifest_path)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
