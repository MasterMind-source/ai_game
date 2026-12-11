"""Local game installation and per-run launch settings."""

import sys
from dataclasses import dataclass
from pathlib import Path


def _project_root() -> Path:
    source = Path(__file__).resolve().parents[3]
    cwd = Path.cwd()
    for candidate in (source, cwd, *cwd.parents):
        if (candidate / "PROJECT_PLAN.md").is_file() and (
            candidate / "data" / "userdata.template"
        ).is_dir():
            return candidate
    return cwd


PROJECT_ROOT = _project_root()


@dataclass(frozen=True)
class PlatformProfile:
    root: Path = PROJECT_ROOT
    platform: str = sys.platform
    executable: Path | None = None
    pack: Path | None = None
    display_driver: str | None = None
    arena_embed: bool = False
    fullscreen_embed: bool = True
    print_fps: bool = False

    def __post_init__(self):
        if self.platform not in {"linux", "win32"}:
            raise ValueError(f"Unsupported platform: {self.platform}")

    @property
    def binary(self) -> Path:
        if self.executable is not None:
            return self.executable.resolve()
        name = "ninefold.exe" if self.platform == "win32" else "ninefold"
        return self.root.resolve() / "ninefold" / "dist" / "ninefold" / name

    @property
    def arena_scene(self) -> Path:
        return self.binary.parent / "mods" / "ninefold.sim" / "arena_shell.tscn"

    @property
    def template(self) -> Path:
        return self.root / "data" / "userdata.template"

    def check_output_path(self, path: Path) -> None:
        target = path.resolve()
        for root in {PROJECT_ROOT, self.root}:
            for protected in (
                root / "data" / "userdata.template",
                root / "ninefold" / "src" / "Core",
            ):
                if target.is_relative_to(protected.resolve()):
                    raise ValueError(
                        f"Output path is inside a read-only project directory: {path}"
                    )

    @property
    def main_pack(self) -> Path | None:
        if self.pack is not None:
            return self.pack.resolve()
        adjacent = self.binary.with_name("ninefold.npk")
        if self.executable is None or adjacent.is_file():
            return adjacent.resolve()
        return None

    def base_args(self) -> list[str]:
        args = [str(self.binary), "--force-steam", "off"]
        if (pack := self.main_pack) is not None:
            args += ["--main-pack", str(pack)]
        return args

    def desktop_args(self) -> list[str]:
        if not self.arena_scene.is_file():
            raise FileNotFoundError(f"Missing Arena shell: {self.arena_scene}")
        return self.base_args() + self._display_args(
            self.arena_scene, fullscreen=self.fullscreen_embed
        )

    def _display_args(self, scene: Path | None, *, fullscreen: bool) -> list[str]:
        args = []
        if self.display_driver:
            args += ["--display-driver", self.display_driver]
        if scene is not None:
            args += [
                "--scene",
                str(scene),
                "--resolution",
                "1920x1080",
                "--max-fps",
                "60",
            ]
            if fullscreen:
                args.append("--fullscreen")
        if self.print_fps:
            args.append("--print-fps")
        return args

    def args(self, *, headless: bool, launch_mode: str) -> list[str]:
        args = self.base_args()
        if headless:
            args.append("--headless")
        else:
            scene = self.arena_scene if self.arena_embed else None
            if scene is not None and not scene.is_file():
                raise FileNotFoundError(f"Missing Arena shell: {scene}")
            args += self._display_args(scene, fullscreen=self.fullscreen_embed)
        if launch_mode == "bootstrap":
            args.append("--bootstrap")
        elif launch_mode != "rpc":
            raise ValueError(f"Unknown launch mode: {launch_mode}")
        return args


@dataclass(frozen=True)
class RunConfig:
    seed: str | None = None
    character: str = "IRONCLAD"
    act: str = "OVERGROWTH"
    ascension: int = 0
    start_room_mode: str = "unassigned"
    enable_spire_bridge: bool = False

    def start_fields(self) -> dict:
        fields = dict(
            character=self.character,
            act=self.act,
            ascension=self.ascension,
            startRoomMode=self.start_room_mode,
            enableSpireBridge=self.enable_spire_bridge,
        )
        if self.seed is not None:
            fields["seed"] = self.seed
        return fields

    def bootstrap_env(self) -> dict[str, str]:
        env = dict(
            NINEFOLD_CHARACTER=self.character,
            NINEFOLD_ACT=self.act,
            NINEFOLD_ASCENSION=str(self.ascension),
            NINEFOLD_ROOM=self.start_room_mode,
        )
        if self.seed is not None:
            env["NINEFOLD_SEED"] = self.seed
        return env
