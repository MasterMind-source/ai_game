"""Private copies of the common Godot user data template."""

import os
import shutil
import stat
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import PlatformProfile


class SandboxDirManager:
    def __init__(
        self,
        profile: PlatformProfile,
        *,
        parent: Path | None = None,
        template_path: Path | None = None,
    ):
        self.profile = profile
        self.parent = parent
        self.template_path = template_path or profile.template
        self._temp = None

    def __enter__(self):
        if self._temp is not None:
            raise RuntimeError("Sandbox is already open")
        if self.parent is not None:
            self.profile.check_output_path(self.parent)
        self._temp = TemporaryDirectory(prefix="sl2-arena-", dir=self.parent)
        try:
            self.path = Path(self._temp.name).resolve()
            self.data_dir = self.path / "data"
            self.cache_dir = self.path / "cache"
            self.config_dir = self.path / "config"
            shutil.copytree(self.template_path, self.data_dir)
            for path in (self.data_dir, *self.data_dir.rglob("*")):
                path.chmod(
                    stat.S_IRWXU if path.is_dir() else stat.S_IRUSR | stat.S_IWUSR
                )
            self.cache_dir.mkdir(mode=0o700)
            self.config_dir.mkdir(mode=0o700)
            return self
        except BaseException:
            self.close()
            raise

    def environment(self, inherited: dict[str, str] | None = None) -> dict[str, str]:
        if self._temp is None:
            raise RuntimeError("Sandbox is closed")
        source = os.environ if inherited is None else inherited
        overrides = (
            {"APPDATA": self.data_dir, "LOCALAPPDATA": self.cache_dir}
            if self.profile.platform == "win32"
            else {
                "XDG_DATA_HOME": self.data_dir,
                "XDG_CACHE_HOME": self.cache_dir,
                "XDG_CONFIG_HOME": self.config_dir,
            }
        )
        env = {
            key: value
            for key, value in source.items()
            if not key.upper().startswith(("NINEFOLD_", "SL2_ARENA_LLM_"))
            and key.upper() not in overrides
        }
        env.update({key: str(path) for key, path in overrides.items()})
        return env

    def close(self):
        if self._temp is not None:
            self._temp.cleanup()
            self._temp = None

    def __exit__(self, *_):
        self.close()
