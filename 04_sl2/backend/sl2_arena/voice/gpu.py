"""Serialize local synthesis with SpireNet and avoid reloading CUDA alongside IndexTTS."""

from contextlib import contextmanager
from threading import RLock
import sys

gate = RLock()
daemon_resident = False


@contextmanager
def daemon_lease():
    global daemon_resident
    with gate:
        module = sys.modules.get("sl2_arena.agents.spirenet.engine")
        pool = getattr(module, "SpireInferencePool", None)
        cache = pool._cache if pool else {}
        cached = [key for key in cache if key[1] == "cuda"]
        for key in cached:
            del cache[key]
        if cached:
            import torch

            torch.cuda.empty_cache()
        daemon_resident = True
        yield
