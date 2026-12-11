"""Validation shared by companion pack discovery, run creation and the speech cache."""

import json
import re
import stat
from pathlib import Path

from ..rpc.config import PROJECT_ROOT

PACKS = PROJECT_ROOT / "data" / "companions"


def checked_path(path: Path) -> Path:
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("Symbolic links are forbidden")
    return path


def validate_pack(pack_id: str):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", pack_id):
        raise ValueError("Invalid pack ID")
    directory = checked_path(PACKS / pack_id)
    manifest = checked_path(directory / "manifest.json")
    try:
        with manifest.open("rb") as file:
            raw = file.read(65537)
        if len(raw) > 65536:
            raise ValueError("Oversized companion manifest")
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("packId") != pack_id:
            raise ValueError("Invalid companion manifest")
        states = data.get("states")
        animations = data.get("animations", {})
        if not isinstance(states, dict) or not isinstance(animations, dict):
            raise ValueError("Invalid companion states")
        frames = list(states.values())
        for sequence in animations.values():
            if not isinstance(sequence, list) or len(sequence) > 24:
                raise ValueError("Invalid companion animation")
            frames.extend(sequence)
        if not all(isinstance(frame, str) for frame in frames):
            raise ValueError("Invalid companion frame")
        for frame in set(frames):
            if not re.fullmatch(r"[a-zA-Z0-9_-]+\.png", frame):
                raise ValueError("Invalid companion frame")
            checked_path(directory / frame)
        if not checked_path(directory / "idle.png").is_file():
            raise ValueError("Invalid companion pack")
    except OSError:
        raise ValueError("Companion pack is unavailable") from None
    return directory
