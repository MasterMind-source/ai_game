"""Single-flight speech synthesis and generation-scoped HUD snapshots."""

import hashlib
import json
import os
import re
import time
import wave
from itertools import count
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock, Thread
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..companion import checked_path, validate_pack
from ..rpc.config import PROJECT_ROOT
from .providers import VOICE, WhaleVoice, doubao, pcm_wav

CACHE = PROJECT_ROOT / "data" / "voice_cache"
GENERATIONS = count(1)


class CompanionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    pack_id: str = Field(default="whale_musume", pattern=r"^[a-z][a-z0-9_]{0,31}$")
    voice_provider: Literal["off", "doubao_tts", "whale_voice"] = "off"
    voice_id: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,64}$")
    voice_mode: Literal["key", "every"] = "key"
    muted: bool = False
    allow_fallback: bool = False


def synthesize(provider, text, emotion, canceled=None, voice_id=None):
    if provider not in ("doubao_tts", "whale_voice"):
        raise ValueError("Speech disabled")
    speaker = voice_id or os.environ.get("SL2_DOUBAO_VOICE") or VOICE
    identity = (
        ("seed-tts-2.0", speaker)
        if provider == "doubao_tts"
        else ("IndexTTS2", "default")
    )
    digest = hashlib.sha256(
        json.dumps(
            [provider, *identity, emotion, "pcm-wav", text], ensure_ascii=False
        ).encode()
    ).hexdigest()
    checked_path(CACHE).mkdir(exist_ok=True)
    target = checked_path(CACHE / (digest + ".wav"))
    if target.exists():
        if target.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("Oversized cached speech")
        pcm_wav(target.read_bytes())
        return digest
    if provider == "doubao_tts":
        raw = doubao(text, emotion, canceled, speaker)
    else:
        raw = WhaleVoice().synthesize(text, emotion, canceled)
    with NamedTemporaryFile(dir=CACHE, delete=False) as file:
        try:
            file.write(raw)
            file.close()
            os.replace(file.name, checked_path(target))
        finally:
            Path(file.name).unlink(missing_ok=True)
    return digest


def synthesize_config(config, text, emotion, canceled):
    try:
        return synthesize(
            config.voice_provider, text, emotion, canceled, config.voice_id
        )
    except Exception:
        if (
            canceled.is_set()
            or not config.allow_fallback
            or config.voice_provider != "whale_voice"
        ):
            raise
        return synthesize("doubao_tts", text, emotion, canceled, config.voice_id)


class VoiceService:
    def __init__(self):
        self.lock = Lock()
        self.pending = None
        self.running = False

    def submit(self, job, discarded=None):
        with self.lock:
            prior = self.pending
            self.pending = job, discarded
            if prior and prior[1]:
                prior[1]()
            if not self.running:
                self.running = True
                Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            with self.lock:
                job, self.pending = self.pending, None
                if job is None:
                    self.running = False
                    return
            try:
                job[0]()
            except Exception:
                # A closed preview loop can disappear during server shutdown.
                continue


SERVICE = VoiceService()


class Companion:
    def __init__(self, config):
        validate_pack(config.pack_id)
        self.config = config
        self.lock = Lock()
        self.generation = next(GENERATIONS)
        self.seq = 0
        self.cancel_event = Event()
        self.audio_ready = Event()
        self.audio = None
        self.speech = ""
        self.emotion = "neutral"
        self.last = float("-inf")
        self.scene = None
        self.critical = False
        self.state = "idle"
        self.suspended = False
        self.error = ""
        self.play_until = None

    def interrupt(self):
        with self.lock:
            self._invalidate()

    def delivered(self, audio):
        with self.lock:
            if audio == self.audio and self.play_until is None:
                self.play_until = time.monotonic() + audio["duration_sec"] + 0.25

    def waiting(self, generation, synthesis_deadline):
        with self.lock:
            if generation != self.generation or self.error:
                return False
            now = time.monotonic()
            if self.play_until is not None:
                return now < self.play_until
            if now >= synthesis_deadline:
                self._invalidate()
                return False
            return True

    def suspend(self, value):
        with self.lock:
            if value != self.suspended:
                self._invalidate()
            self.suspended = value

    def commit(self, decision, observation, generation=None, present=None):
        text = getattr(decision, "speech", None)
        now = time.monotonic()
        scene = (
            observation.get("totalFloor"),
            observation.get("roomType"),
            observation.get("awaiting"),
            (observation.get("combat") or {}).get("inCombat"),
        )
        player = observation.get("player") or {}
        hp = player.get("hp")
        critical = hp is not None and hp <= 0.25 * (player.get("maxHp") or 1)
        terminal = observation.get("terminal") or {}
        key = (
            scene != self.scene
            or terminal
            or (critical and not self.critical)
            or now - self.last >= 8
        )
        self.critical = critical
        self.scene = scene
        with self.lock:
            if generation is not None and generation != self.generation:
                return
            self._invalidate()
            self.speech = text or ""
            self.state = {"victory": "victory", "defeat": "defeat"}.get(
                terminal.get("outcome"), "idle"
            )
            emotion = self.emotion = getattr(decision, "emotion", None) or "neutral"
            speak = bool(
                text
                and not self.suspended
                and not self.config.muted
                and self.config.voice_provider != "off"
                and (self.config.voice_mode == "every" or key)
            )
            gen, canceled = self.generation, self.cancel_event
            if speak:
                self.last = now
                self.seq += 1
            seq = self.seq
        if present:
            present()
        if not speak:
            return

        def produce():
            with self.lock:
                if self.generation != gen:
                    return
            try:
                cache_id = synthesize_config(self.config, text, emotion, canceled)
                with wave.open(
                    str(checked_path(CACHE / (cache_id + ".wav"))), "rb"
                ) as wav:
                    duration = wav.getnframes() / wav.getframerate()
            except Exception:
                with self.lock:
                    if gen == self.generation:
                        self.error = "语音服务不可用"
                        self.audio_ready.set()
                return
            with self.lock:
                if self.generation == gen and re.fullmatch("[0-9a-f]{64}", cache_id):
                    self.error = ""
                    self.audio_ready.set()
                    self.audio = dict(
                        generation=gen,
                        seq=seq,
                        cacheId=cache_id,
                        format="wav",
                        duration_sec=duration,
                    )

        SERVICE.submit(produce)
        return gen

    def close(self):
        with self.lock:
            self.suspended = True
            self._invalidate()

    def mute(self, value):
        with self.lock:
            self.config.muted = value
            self._invalidate()

    def _invalidate(self):
        self.cancel_event.set()
        self.cancel_event = Event()
        self.generation = next(GENERATIONS)
        self.audio = None
        self.error = ""
        self.play_until = None
        self.audio_ready.clear()

    def snapshot(self):
        with self.lock:
            self.audio_ready.clear()
            value = dict(
                packId=self.config.pack_id,
                speech=self.speech,
                emotion=self.emotion,
                generation=self.generation,
                muted=self.config.muted,
                state=self.state,
            )
            if self.audio:
                value["audio"] = dict(self.audio)
            if self.error:
                value["notice"] = self.error
            return value
