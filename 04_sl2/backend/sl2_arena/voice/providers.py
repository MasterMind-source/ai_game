"""Bounded clients for the companion speech providers."""

import asyncio
import base64
import io
import json
import os
import wave
from pathlib import Path

import httpx

from .gpu import daemon_lease

LIMIT = 4 * 1024 * 1024
VOICE = "zh_female_sajiaoxuemei_uranus_bigtts"
DOUBAO_VOICES = (
    ("zh_female_sajiaoxuemei_uranus_bigtts", "撒娇学妹（软萌）"),
    ("zh_female_mengyatou_uranus_bigtts", "萌丫头（萝莉）"),
    ("zh_female_mizai_uranus_bigtts", "米仔（俏皮动漫）"),
    ("zh_female_xiaoai_uranus_bigtts", "小艾（灵动少女）"),
    ("zh_female_qiaopinv_uranus_bigtts", "俏皮女（傲娇）"),
    ("zh_female_tianmeitaozi_uranus_bigtts", "甜美桃子"),
    ("zh_female_vv_uranus_bigtts", "Vivi（温柔）"),
)


def pcm_wav(raw: bytes) -> bytes:
    if len(raw) > LIMIT:
        raise ValueError("Audio exceeds byte budget")
    with wave.open(io.BytesIO(raw)) as reader:
        channels, width, rate = reader.getparams()[:3]
        if channels not in (1, 2) or width != 2 or not 8000 <= rate <= 48000:
            raise ValueError("Unsupported PCM format")
        samples = reader.readframes(rate * 20 + 1)
    if (
        not samples
        or len(samples) > rate * channels * width * 20
        or len(samples) % (width * channels)
    ):
        raise ValueError("Invalid speech duration")
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        writer.writeframes(samples)
    return output.getvalue()


def request(url, body=None, headers=None, canceled=None):
    async def fetch():
        content = bytearray()
        async with (
            asyncio.timeout(25),
            httpx.AsyncClient(
                timeout=httpx.Timeout(8, connect=3),
                trust_env=False,
                follow_redirects=False,
            ) as client,
        ):
            async with client.stream(
                "GET" if body is None else "POST", url, json=body, headers=headers
            ) as response:
                response.raise_for_status()
                async for chunk in response.aiter_bytes(chunk_size=8192):
                    if len(content) + len(chunk) > 2 * LIMIT:
                        raise ValueError("Speech response exceeded byte budget")
                    content.extend(chunk)
        return bytes(content)

    async def run():
        if canceled is None:
            return await fetch()
        if canceled.is_set():
            raise InterruptedError("Speech request canceled")
        task = asyncio.create_task(fetch())
        try:
            while not task.done():
                await asyncio.wait([task], timeout=0.1)
                if canceled.is_set():
                    raise InterruptedError("Speech request canceled")
            return task.result()
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    try:
        return asyncio.run(run())
    except httpx.HTTPError:
        raise RuntimeError("Speech provider request failed") from None


def doubao(
    text,
    emotion,
    canceled=None,
    voice=None,
    *,
    config=Path("/home/master/data/api/doubao_tts.env"),
):
    cfg = dict(
        line.split("=", 1) for line in config.read_text().splitlines() if "=" in line
    )
    if cfg["API_BASE_URL"].rstrip("/") != "https://openspeech.bytedance.com":
        raise ValueError("Unexpected speech endpoint")
    speaker = voice or os.environ.get("SL2_DOUBAO_VOICE") or VOICE
    response = request(
        cfg["API_BASE_URL"].rstrip("/") + "/api/v3/tts/unidirectional",
        {
            "user": {"uid": "sl2"},
            "req_params": {
                "text": text,
                "speaker": speaker,
                "audio_params": {
                    "format": "wav",
                    "sample_rate": 24000,
                    "emotion": emotion,
                },
            },
        },
        {"X-Api-Key": cfg["API_KEY"], "X-Api-Resource-Id": cfg["API_MODEL"]},
        canceled,
    )
    frames = [json.loads(line) for line in response.splitlines() if line.strip()]
    if (
        not frames
        or frames[-1].get("code") != 20000000
        or any(f.get("code") not in (0, 20000000) for f in frames)
    ):
        raise ValueError("Speech synthesis failed")
    return pcm_wav(
        b"".join(
            base64.b64decode(f["data"], validate=True) for f in frames if f.get("data")
        )
    )


class WhaleVoice:
    base = "http://127.0.0.1:7864"

    def health(self, canceled=None):
        return json.loads(request(self.base + "/health", canceled=canceled))

    def warm(self, texts):
        if self.health().get("ready") is not True:
            raise RuntimeError("鲸鱼娘语音服务尚未就绪")
        with daemon_lease():
            return json.loads(request(self.base + "/warm", {"texts": texts}))

    def synthesize(self, text, emotion, canceled=None):
        if self.health(canceled).get("ready") is not True:
            raise RuntimeError("鲸鱼娘语音服务尚未就绪")
        with daemon_lease():
            return pcm_wav(
                request(
                    self.base + "/tts",
                    {"text": text, "emo": emotion, "alpha": 1.2},
                    canceled=canceled,
                )
            )
