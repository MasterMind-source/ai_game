from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class Runtime(StrEnum):
    LINUX_LOVE = "linux-love"
    WINDOWS_EXE = "windows-exe"


@dataclass(frozen=True)
class HostConfig:
    runtime: Runtime = Runtime.LINUX_LOVE
    artifact: Path | None = None
    template: Path = ROOT / "data/profile.template"
    startup_timeout: float = 30.0
    shutdown_timeout: float = 8.0
    love_bin: Path | None = None
    windows_runtime_dir: Path | None = None
    wine: str = "wine"
    wineserver: str = "wineserver"
    no_sleep: bool = False
    headless: bool = True
    mode: str = "run"
    api_url: str | None = None
    focus_run: str | None = None

    @property
    def game(self) -> Path:
        if self.artifact is not None:
            return self.artifact.resolve()
        suffix = "exe" if self.runtime == Runtime.WINDOWS_EXE else "love"
        return ROOT / f"build/Balatro_arena.{suffix}"
