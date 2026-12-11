#!/usr/bin/env python3
"""Batch-generate trimmed, loudness-normalized Chinese Chess (Xiangqi) voice packs
via Volcengine Doubao TTS 2.0.

Reads API credentials in memory from /home/master/data/api/doubao_tts.env (zero plaintext
keys in CLI args/logs/artifacts), writes MP3 clips to frontend/public/audio/voice/<pack>/<key>.mp3,
and updates manifest.json.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
VOICE_ROOT = REPO_ROOT / "frontend" / "public" / "audio" / "voice"
DOUBAO_TTS_ENV = Path("/home/master/data/api/doubao_tts.env")
DOUBAO_TTS_URL = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"

_SECRET_REDACT_RE = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|sk-[A-Za-z0-9_\-]{6,})",
    re.IGNORECASE,
)

XIANGQI_CLIPS: dict[str, tuple[str, str]] = {
    "game_start": ("弈局开启，请落子。", "phase"),
    "capture": ("吃！", "action"),
    "check": ("将军！", "action"),
    "checkmate": ("绝杀！", "win"),
    "stalemate": ("困毙！", "win"),
    "red_win": ("红方获胜！", "win"),
    "black_win": ("黑方获胜！", "win"),
    "draw": ("双方和棋。", "phase"),
    "perpetual_check": ("长将判负！", "action"),
    "undo": ("悔棋重来。", "phase"),
    "rook_capture": ("车震八方，吃！", "action"),
    "cannon_capture": ("隔山打牛，吃！", "action"),
    "horse_capture": ("跃马扬鞭，吃！", "action"),
}

VOICE_PACKS: dict[str, dict[str, Any]] = {
    "red_player": {
        "label": "红方选手 · 清亮女声 (豆包2.0)",
        "speaker": "zh_female_shuangkuaisisi_uranus_bigtts",
        "resource_id": "seed-tts-2.0",
        "speech_rate": 10,
        "contexts": {
            "phase": "用清脆爽快、充满锐气的红方棋手语气清晰报出",
            "action": "用中国象棋红方先手果断犀利、充满气势的女声响亮喊出招法",
            "win": "用红方棋手赢下棋局时自信昂扬的语气宣布",
        },
    },
    "black_player": {
        "label": "黑方选手 · 沉稳男声 (豆包2.0)",
        "speaker": "zh_male_shaonianzixin_uranus_bigtts",
        "resource_id": "seed-tts-2.0",
        "speech_rate": 6,
        "contexts": {
            "phase": "用冷静深沉、胸有成竹的黑方棋手男声清晰报出",
            "action": "用中国象棋黑方老练果断、沉着有力的男声喊出招法",
            "win": "用黑方棋手反客为主、稳健制胜的语气宣布",
        },
    },
    "announcer": {
        "label": "总汇报裁判 · 洪亮播音男声 (豆包2.0)",
        "speaker": "zh_male_taocheng_uranus_bigtts",
        "resource_id": "seed-tts-2.0",
        "speech_rate": 4,
        "contexts": {
            "phase": "用赛场总裁判庄重宏亮、字正腔圆的大会播报语气宣布",
            "action": "用专业象棋大赛裁判铿锵有力、极具现场感的播音腔播报",
            "win": "用大赛总汇报宣布终局胜负时气势磅礴、充满仪式感的宏亮声音播报",
        },
    },
}


def _redact(text: str) -> str:
    return _SECRET_REDACT_RE.sub("[REDACTED]", text)


def _load_env(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().removeprefix("export ")
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        parts = shlex.split(v, comments=True)
        data[k.strip()] = " ".join(parts)
    return data


def _normalize_mp3(raw_mp3: Path, out_mp3: Path) -> None:
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    af = (
        "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-42dB,"
        "areverse,silenceremove=start_periods=1:start_silence=0.06:start_threshold=-42dB,"
        "areverse,loudnorm=I=-14:TP=-1.5:LRA=7"
    )
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_mp3),
        "-af", af, "-ar", "24000", "-ac", "1", "-b:a", "64k", str(out_mp3),
    ]
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0 or not out_mp3.exists() or out_mp3.stat().st_size < 400:
        fallback = [
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_mp3),
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
            "-ar", "24000", "-ac", "1", "-b:a", "64k", str(out_mp3),
        ]
        subprocess.run(fallback, check=True, capture_output=True, text=True)


async def _synthesize_doubao(
    client: httpx.AsyncClient,
    *,
    api_key: str,
    resource_id: str,
    speaker: str,
    text: str,
    speech_rate: int,
    context_text: str,
) -> bytes:
    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "X-Api-Resource-Id": resource_id,
    }
    payload = {
        "user": {"uid": "xiangqi_voice_gen"},
        "req_params": {
            "text": text,
            "speaker": speaker,
            "audio_params": {"format": "mp3", "sample_rate": 24000, "speech_rate": speech_rate},
            "additions": json.dumps({"context_texts": [context_text]}, ensure_ascii=False),
        },
    }
    resp = await client.post(DOUBAO_TTS_URL, headers=headers, json=payload)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {_redact(resp.text[:200])}")
    chunks: list[bytes] = []
    for line in resp.text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("data"):
            chunks.append(base64.b64decode(obj["data"]))
    audio = b"".join(chunks)
    if not audio:
        raise RuntimeError("Empty audio payload from Doubao TTS")
    return audio


async def generate_packs(packs: list[str], force: bool = False) -> dict[str, Any]:
    env = _load_env(DOUBAO_TTS_ENV)
    api_key = env.get("DOUBAO_TTS_API_KEY") or env.get("API_KEY") or ""
    if not api_key:
        raise RuntimeError("Missing API key in doubao_tts.env")
    manifest: dict[str, Any] = {"packs": {}}
    sem = asyncio.Semaphore(3)
    async with httpx.AsyncClient(timeout=45.0, trust_env=False) as client:
        for pack_id in packs:
            cfg = VOICE_PACKS[pack_id]
            pack_dir = VOICE_ROOT / pack_id
            pack_dir.mkdir(parents=True, exist_ok=True)

            async def _one(
                key: str,
                text: str,
                kind: str,
                pdir: Path = pack_dir,
                pcfg: dict[str, Any] = cfg,
            ) -> tuple[str, int]:
                out_path = pdir / f"{key}.mp3"
                if not force and out_path.exists() and out_path.stat().st_size > 400:
                    return key, out_path.stat().st_size
                async with sem:
                    audio = await _synthesize_doubao(
                        client,
                        api_key=api_key,
                        resource_id=pcfg["resource_id"],
                        speaker=pcfg["speaker"],
                        text=text,
                        speech_rate=pcfg["speech_rate"],
                        context_text=pcfg["contexts"][kind],
                    )
                with tempfile.TemporaryDirectory() as tmp:
                    raw = Path(tmp) / f"{key}_raw.mp3"
                    raw.write_bytes(audio)
                    _normalize_mp3(raw, out_path)
                return key, out_path.stat().st_size

            results = await asyncio.gather(
                *(_one(k, txt, kind) for k, (txt, kind) in XIANGQI_CLIPS.items())
            )
            manifest["packs"][pack_id] = {
                "label": cfg["label"],
                "clips": {k: f"/audio/voice/{pack_id}/{k}.mp3" for k, _ in results},
                "count": len(results),
            }
            print(f"[{pack_id}] generated {len(results)} clips -> {pack_dir}", flush=True)
    VOICE_ROOT.mkdir(parents=True, exist_ok=True)
    (VOICE_ROOT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Xiangqi TTS voice packs via Doubao TTS 2.0.")
    parser.add_argument("--packs", default="red_player,black_player,announcer")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    selected = [p.strip() for p in args.packs.split(",") if p.strip() in VOICE_PACKS]
    asyncio.run(generate_packs(selected, force=args.force))


if __name__ == "__main__":
    main()
