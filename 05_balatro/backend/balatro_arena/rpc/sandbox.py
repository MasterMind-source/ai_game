import os
import shutil
from pathlib import Path

from .config import HostConfig, Runtime

IDENTITY = "balatro-arena"


class Sandbox:
    def __init__(self, root: Path, config: HostConfig):
        self.root = root
        self.ready = root / "ready.json"
        self.log = root / "host.log"
        self.env = os.environ.copy()
        if config.headless:
            self.env.pop("DISPLAY", None)
            self.env.pop("WAYLAND_DISPLAY", None)
            self.env["SDL_VIDEODRIVER"] = "x11"
        self.env.setdefault("LP_NUM_THREADS", "2")
        self.env.update(
            XDG_DATA_HOME=str(root / "data"),
            XDG_CONFIG_HOME=str(root / "config"),
            BALATRO_ARENA_ENABLED="1",
            BALATRO_ARENA_HEADLESS="1" if config.headless else "0",
            BALATRO_ARENA_NO_STEAM="1",
            BALATRO_ARENA_NO_SLEEP="1" if config.no_sleep else "0",
            BALATRO_ARENA_IDENTITY=IDENTITY,
            BALATRO_ARENA_READY_FILE=str(self.ready),
            BALATRO_ARENA_MODE=config.mode,
            BALATRO_ARENA_API_URL=config.api_url or "",
            BALATRO_ARENA_FOCUS_RUN=config.focus_run or "",
        )
        for directory in (root / "data", root / "config"):
            directory.mkdir()
        if config.love_bin is not None:
            self.env["BALATRO_LOVE_BIN"] = str(config.love_bin.resolve())
        if config.runtime == Runtime.WINDOWS_EXE:
            self.env["WINEPREFIX"] = str(root / "wine")
            self.env["WINEDLLOVERRIDES"] = "winemenubuilder.exe=d"
            self.env["BALATRO_ARENA_READY_FILE"] = "Z:" + str(self.ready).replace("/", "\\")
            self.game = self._stage_windows(config)
        else:
            self.game = config.game
            self.copy_profile(config.template, root / "data" / "love" / IDENTITY)

    def _stage_windows(self, config: HostConfig) -> Path:
        if config.windows_runtime_dir is None:
            raise ValueError("windows_runtime_dir must contain the fused EXE's companion DLLs")
        runtime = config.windows_runtime_dir.resolve()
        target = self.root / "runtime"
        target.mkdir()
        dlls = {file.name.lower(): file for file in runtime.iterdir()
                if file.is_file() and file.suffix.lower() == ".dll"}
        if missing := {"love.dll", "lua51.dll", "sdl2.dll"} - dlls.keys():
            raise ValueError(f"missing Windows runtime DLLs: {', '.join(sorted(missing))}")
        for dll in dlls.values():
            shutil.copyfile(dll, target / dll.name)
        return Path(shutil.copyfile(config.game, target / "Balatro_arena.exe"))

    @staticmethod
    def copy_profile(source: Path, target: Path) -> None:
        (target / "1").mkdir(parents=True)
        for name in ("settings.jkr", "1/profile.jkr", "1/meta.jkr"):
            # copyfile gives the private copy default writable permissions.
            shutil.copyfile(source / name, target / name)

    def validate_save_dir(self, save_dir: str, runtime: Runtime) -> Path:
        if runtime == Runtime.WINDOWS_EXE:
            drive, sep, path = save_dir.partition(":")
            if not sep or drive.lower() not in {"c", "z"}:
                raise ValueError(f"unexpected Wine save directory: {save_dir}")
            base = self.root / "wine/drive_c" if drive.lower() == "c" else Path("/")
            resolved = (base / path.replace("\\", "/").lstrip("/")).resolve()
        else:
            resolved = Path(save_dir).resolve()
        base = self.root / ("wine/drive_c" if runtime == Runtime.WINDOWS_EXE else "data/love")
        if not resolved.is_relative_to(base.resolve()) or resolved.name != IDENTITY:
            raise ValueError(f"save directory escaped sandbox: {resolved}")
        for name in ("settings.jkr", "1/profile.jkr", "1/meta.jkr"):
            if not (resolved / name).is_file():
                raise ValueError(f"save directory lacks template file: {name}")
        return resolved
