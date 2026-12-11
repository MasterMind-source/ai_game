#!/usr/bin/env python3
"""Batch-generate trimmed, loudness-normalized Mahjong voice packs via Volcengine Doubao TTS 2.0.

Reads API credentials in memory from /home/master/data/api/doubao_tts.env (zero plaintext key in
CLI args/logs/artifacts), writes MP3 clips to frontend/public/audio/voice/<pack>/<key>.mp3, and
updates manifest.json.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from majiang.players.realtime_llm.profile_store import parse_standard_env_text

VOICE_ROOT = REPO_ROOT / "frontend" / "public" / "audio" / "voice"
DOUBAO_TTS_ENV = Path("/home/master/data/api/doubao_tts.env")
DOUBAO_TTS_URL = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"

_SECRET_REDACT_RE = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|sk-[A-Za-z0-9_\-]{6,})",
    re.IGNORECASE,
)

COMMON_TILES: dict[str, str] = {
    "1W": "一万",
    "2W": "二万",
    "3W": "三万",
    "4W": "四万",
    "5W": "五万",
    "6W": "六万",
    "7W": "七万",
    "8W": "八万",
    "9W": "九万",
    "1T": "一条",
    "2T": "二条",
    "3T": "三条",
    "4T": "四条",
    "5T": "五条",
    "6T": "六条",
    "7T": "七条",
    "8T": "八条",
    "9T": "九条",
    "1B": "一筒",
    "2B": "二筒",
    "3B": "三筒",
    "4B": "四筒",
    "5B": "五筒",
    "6B": "六筒",
    "7B": "七筒",
    "8B": "八筒",
    "9B": "九筒",
    "EW": "东风",
    "SW": "南风",
    "WW": "西风",
    "NW": "北风",
    "RD": "红中",
    "GD": "发财",
    "WD": "白板",
}

MANDARIN_ACTIONS: dict[str, str] = {
    "peng": "碰！",
    "chi": "吃！",
    "gang": "杠！",
    "gang_ming": "明杠！",
    "gang_an": "暗杠！",
    "gang_bu": "补杠！",
    "hu": "胡了！",
    "zimo": "自摸！",
    "gang_shang_hua": "杠上开花！",
    "rob_gang": "抢杠胡！",
    "haidi": "海底捞月！",
    "swap_three": "换三张！",
    "ding_que": "定缺！",
}

SICHUAN_OVERRIDES: dict[str, str] = {
    "1T": "幺鸡",
    "gang_ming": "刮风！",
    "gang_an": "下雨！",
}

WIN_KEYS = frozenset({"hu", "zimo", "gang_shang_hua", "rob_gang", "haidi"})
CALL_KEYS = frozenset({"peng", "chi", "gang", "gang_ming", "gang_an", "gang_bu"})
PHASE_KEYS = frozenset({"swap_three", "ding_que"})

VOICE_PACKS: dict[str, dict[str, Any]] = {
    "sichuan": {
        "label": "川味女声 (豆包2.0)",
        "speaker": "zh_female_xiaohe_uranus_bigtts",
        "resource_id": "seed-tts-2.0",
        "speech_rate": 10,
        "overrides": SICHUAN_OVERRIDES,
        "contexts": {
            "tile": "用自然地道、干脆利落的四川话打麻将报牌语气清晰念出牌名，短促响亮",
            "call": "用四川话打麻将时干脆果断、带点气势的语气响亮喊出来",
            "win": "用四川话打麻将胡牌时特别惊喜开心、喜气洋洋的语气响亮喊出来",
            "phase": "用四川话麻将开局清脆明快的语气播报",
        },
    },
    "mandarin_f": {
        "label": "普通话女声 (豆包2.0)",
        "speaker": "zh_female_shuangkuaisisi_uranus_bigtts",
        "resource_id": "seed-tts-2.0",
        "speech_rate": 10,
        "overrides": {},
        "contexts": {
            "tile": "用清脆爽快、麻将桌报牌的语气清晰利落念出牌名，短促自然",
            "call": "用打麻将叫牌时脆爽果断、充满活力的语气响亮喊出来",
            "win": "用打麻将胡牌时特别惊喜开心、清亮欢快的语气喊出来",
            "phase": "用麻将开局清脆明快的播报语气念出来",
        },
    },
    "mandarin_m": {
        "label": "普通话男声 (豆包2.0)",
        "speaker": "zh_male_taocheng_uranus_bigtts",
        "resource_id": "seed-tts-2.0",
        "speech_rate": 8,
        "overrides": {},
        "contexts": {
            "tile": "用豪爽干脆的麻将桌男声报牌语气清晰念出牌名，节奏明快",
            "call": "用打麻将时豪气干脆、中气十足的语气霸气喊出来",
            "win": "用打麻将胡牌时痛快畅快、激情澎湃的语气响亮喊出来",
            "phase": "用沉稳干脆的麻将开局播报语气念出来",
        },
    },
}


def _redact(text: str) -> str:
    return _SECRET_REDACT_RE.sub("[REDACTED]", str(text or ""))


def _load_api_key() -> str:
    if not DOUBAO_TTS_ENV.exists():
        raise FileNotFoundError(f"Missing Doubao TTS env file: {DOUBAO_TTS_ENV}")
    cfg = parse_standard_env_text(DOUBAO_TTS_ENV.read_text(encoding="utf-8"))
    key = cfg.get("API_KEY", "").strip()
    if not key:
        raise ValueError(f"API_KEY is empty in {DOUBAO_TTS_ENV.name}")
    return key


def _context_for_key(pack_cfg: dict[str, Any], key: str) -> str:
    ctxs: dict[str, str] = pack_cfg["contexts"]
    if key in WIN_KEYS:
        return ctxs["win"]
    if key in CALL_KEYS:
        return ctxs["call"]
    if key in PHASE_KEYS:
        return ctxs["phase"]
    return ctxs["tile"]


def _trim_and_normalize(raw_mp3: Path, out_mp3: Path) -> None:
    """Strip leading/trailing silence and normalize loudness for instant Mahjong cue response."""
    af = (
        "silenceremove=start_periods=1:start_silence=0.015:start_threshold=-40dB,"
        "areverse,"
        "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-40dB,"
        "areverse,"
        "loudnorm=I=-14:TP=-1.5:LRA=7"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(raw_mp3),
        "-af",
        af,
        "-ar",
        "24000",
        "-ac",
        "1",
        "-b:a",
        "64k",
        str(out_mp3),
    ]
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0 or not out_mp3.exists() or out_mp3.stat().st_size < 500:
        fallback = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(raw_mp3),
            "-af",
            "loudnorm=I=-14:TP=-1.5:LRA=7",
            "-ar",
            "24000",
            "-ac",
            "1",
            "-b:a",
            "64k",
            str(out_mp3),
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
        "user": {"uid": "majiang_voice_gen"},
        "req_params": {
            "text": text,
            "speaker": speaker,
            "audio_params": {
                "format": "mp3",
                "sample_rate": 24000,
                "speech_rate": speech_rate,
            },
            "additions": json.dumps(
                {"context_texts": [context_text]},
                ensure_ascii=False,
            ),
        },
    }
    resp = await client.post(DOUBAO_TTS_URL, headers=headers, json=payload)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {_redact(resp.text[:260])}")

    chunks: list[bytes] = []
    err_msg: str | None = None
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
        code = obj.get("code")
        if code not in (None, 0, 20000000) and obj.get("message"):
            err_msg = f"code={code} {obj['message']}"
        elif isinstance(obj.get("header"), dict) and obj["header"].get("message"):
            err_msg = str(obj["header"]["message"])

    audio = b"".join(chunks)
    if not audio:
        raise RuntimeError(f"Empty audio payload ({err_msg or 'unknown'})")
    return audio


async def _gen_one(
    sem: asyncio.Semaphore,
    client: httpx.AsyncClient,
    *,
    api_key: str,
    pack_id: str,
    pack_cfg: dict[str, Any],
    key: str,
    text: str,
    out_path: Path,
    force: bool,
) -> tuple[str, str, int]:
    if not force and out_path.exists() and out_path.stat().st_size > 500:
        return pack_id, key, out_path.stat().st_size

    ctx_text = _context_for_key(pack_cfg, key)
    async with sem:
        last_err: Exception | None = None
        for attempt in range(4):
            try:
                audio = await _synthesize_doubao(
                    client,
                    api_key=api_key,
                    resource_id=str(pack_cfg["resource_id"]),
                    speaker=str(pack_cfg["speaker"]),
                    text=text,
                    speech_rate=int(pack_cfg["speech_rate"]),
                    context_text=ctx_text,
                )
                with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
                    tmp_path = Path(tf.name)
                    tf.write(audio)
                try:
                    await asyncio.to_thread(_trim_and_normalize, tmp_path, out_path)
                    return pack_id, key, out_path.stat().st_size
                finally:
                    tmp_path.unlink(missing_ok=True)
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                await asyncio.sleep(0.8 * (attempt + 1))
        raise RuntimeError(f"Failed {pack_id}/{key} ({text}): {_redact(str(last_err))}") from None


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generate Mahjong voice packs via Doubao TTS 2.0")
    p.add_argument("--force", action="store_true", help="Overwrite existing MP3 clips")
    p.add_argument(
        "--packs",
        type=str,
        default=None,
        help="Comma-separated pack IDs (default: all packs)",
    )
    return p.parse_args(argv)


async def main(argv: list[str]) -> None:
    args = parse_args(argv)
    api_key = _load_api_key()
    VOICE_ROOT.mkdir(parents=True, exist_ok=True)

    wanted_packs = (
        [p.strip() for p in args.packs.split(",") if p.strip()]
        if args.packs
        else list(VOICE_PACKS.keys())
    )
    all_keys = list(COMMON_TILES.keys()) + list(MANDARIN_ACTIONS.keys())
    manifest: dict[str, Any] = {
        "provider": "volcengine-doubao-tts-2.0",
        "packs": {},
        "keys": all_keys,
    }

    sem = asyncio.Semaphore(3)
    transport = httpx.AsyncHTTPTransport(retries=3)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=15.0),
        transport=transport,
    ) as client:
        tasks: list[asyncio.Task[tuple[str, str, int]]] = []
        for pack_id in wanted_packs:
            cfg = VOICE_PACKS[pack_id]
            pack_dir = VOICE_ROOT / pack_id
            pack_dir.mkdir(parents=True, exist_ok=True)
            overrides = dict(cfg["overrides"])
            texts = {**COMMON_TILES, **MANDARIN_ACTIONS, **overrides}
            manifest["packs"][pack_id] = {
                "label": cfg["label"],
                "speaker": cfg["speaker"],
                "resource_id": cfg["resource_id"],
                "count": len(texts),
            }
            for key, text in texts.items():
                out_path = pack_dir / f"{key}.mp3"
                tasks.append(
                    asyncio.create_task(
                        _gen_one(
                            sem,
                            client,
                            api_key=api_key,
                            pack_id=pack_id,
                            pack_cfg=cfg,
                            key=key,
                            text=text,
                            out_path=out_path,
                            force=args.force,
                        )
                    )
                )

        total = len(tasks)
        total_bytes = 0
        for done, fut in enumerate(asyncio.as_completed(tasks), start=1):
            pack_id, key, size = await fut
            total_bytes += size
            if done % 25 == 0 or done == total:
                print(
                    f"[{done}/{total}] generated {pack_id}/{key}.mp3 "
                    f"(total {total_bytes / 1024:.1f} KB)"
                )

    (VOICE_ROOT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Done! {total} Doubao 2.0 clips written under {VOICE_ROOT} ({total_bytes / 1024:.1f} KB).")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
