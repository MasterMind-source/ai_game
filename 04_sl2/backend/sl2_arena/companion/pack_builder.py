"""Build a companion pack from a directory of state-named images or videos."""

import argparse
import json
import re
import subprocess
import struct
from shutil import copyfile
from pathlib import Path
from tempfile import TemporaryDirectory

STATES = "idle thinking talking drag happy excited proud curious shy wronged sad sleepy victory defeat".split()


def tight_frames(frames):
    """Register silhouettes by their feet before measuring the shared canvas."""
    portraits = []
    for frame in frames:
        with frame.open("rb") as file:
            width, height = struct.unpack(">II", file.read(24)[16:])
        raw = bytearray(
            subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(frame),
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgba",
                    "-",
                ],
                timeout=30,
            )
        )
        # Discard near-invisible VP9 matte noise before computing the alpha box.
        alpha = raw[3::4].translate(bytes(0 if i <= 7 else i for i in range(256)))
        raw[3::4] = alpha
        rows = [
            (y, row)
            for y in range(height)
            if (row := alpha[y * width : (y + 1) * width]).strip(b"\0")
        ]
        if not rows:
            raise ValueError(f"Empty portrait: {frame.name}")
        left = min(width - len(row.lstrip(b"\0")) for _, row in rows)
        right = max(len(row.rstrip(b"\0")) for _, row in rows)
        top, bottom = rows[0][0], rows[-1][0] + 1
        portraits.append(
            (frame, raw, width, height, left, top, right - left, bottom - top)
        )
    # Union in foot-centred, common-height coordinates. Normalize the pose
    # envelopes to it so both the head and feet stay fixed across animations.
    aspect = max(w / h for *_, w, h in portraits)
    target_h = min(266, max(1, int(380 / aspect)))
    target_w = min(380, max(1, round(aspect * target_h)))
    for frame, raw, width, height, x, y, w, h in portraits:
        filters = (
            f"crop={w}:{h}:{x}:{y},scale={target_w}:{target_h}:flags=bilinear,"
            "pad=iw+4:ih+3:2:2:color=black@0"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "rawvideo",
                "-pixel_format",
                "rgba",
                "-video_size",
                f"{width}x{height}",
                "-i",
                "-",
                "-vf",
                filters,
                "-frames:v",
                "1",
                "-pix_fmt",
                "rgba",
                str(frame),
            ],
            input=raw,
            check=True,
            timeout=30,
        )


def build(source: Path, output: Path) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", output.name):
        raise ValueError("Invalid pack ID")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as stage:
        pack = Path(stage) / output.name
        pack.mkdir()
        states = {}
        animations = {}
        for state in STATES:
            files = [
                source / (state + ext) for ext in (".png", ".webp", ".webm", ".mp4")
            ]
            src = next((p for p in files if p.is_file()), None)
            sequence = (source / f"{state}-01.png").is_file()
            if sequence:
                src = source / f"{state}-%02d.png"
            if not src:
                if state == "idle":
                    raise ValueError("An idle image or video is required")
                states[state] = "idle.png"
                continue
            name = state + ".png"
            video = src.suffix in (".mp4", ".webm")
            animated = video or sequence
            decoder = ["-start_number", "1"] if sequence else []
            if src.suffix == ".webm":
                codec = subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-select_streams",
                        "v:0",
                        "-show_entries",
                        "stream=codec_name",
                        "-of",
                        "default=nw=1:nk=1",
                        str(src),
                    ],
                    text=True,
                    timeout=10,
                ).strip()
                if codec in ("vp8", "vp9"):
                    decoder = ["-c:v", "libvpx" if codec == "vp8" else "libvpx-vp9"]
            scale = "scale=384:384:force_original_aspect_ratio=decrease,format=rgba"
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    *decoder,
                    "-i",
                    str(src),
                    "-map",
                    "0:v:0",
                    "-vf",
                    "fps=6," + scale if video else scale,
                    "-frames:v",
                    "12" if animated else "1",
                    str(pack / (state + "-%02d.png" if animated else name)),
                ],
                check=True,
                timeout=30,
            )
            if animated:
                frames = sorted(pack.glob(state + "-*.png"))
                if not frames:
                    raise ValueError(f"No decodable video frames for {state}")
                copyfile(frames[0], pack / name)
                animations[state] = [frame.name for frame in frames]
            states[state] = name
        tight_frames(sorted(pack.glob("*.png")))
        (pack / "manifest.json").write_text(
            json.dumps(
                dict(
                    packId=output.name,
                    fallback="idle.png",
                    states=states,
                    animations=animations,
                ),
                indent=2,
            )
        )
        pack.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.source, args.output)
