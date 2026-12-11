"""Direct launch and reaping of a single owned game process."""

import json
import os
import signal
import subprocess
import time
from contextlib import suppress
from dataclasses import dataclass
from threading import Event, Lock
from uuid import uuid4

from .config import RunConfig
from .sandbox import SandboxDirManager

READY_PREFIX = b"[ninefold] READY "
NO_CONSOLE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def reap(process: subprocess.Popen, *, grace: float = 0) -> None:
    def signal_owned(sig):
        with suppress(ProcessLookupError):
            if os.name != "nt":
                os.killpg(process.pid, sig)
            elif process.poll() is None:
                process.terminate()

    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=grace)
    # Helpers may still be in the group after the direct child exits.
    signal_owned(signal.SIGTERM)
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=1)
    if os.name != "nt":
        signal_owned(signal.SIGKILL)
    elif process.poll() is None:
        process.kill()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f"Game process {process.pid} did not exit after kill"
        ) from error


@dataclass(frozen=True)
class Ready:
    pid: int
    port: int
    launch_id: str
    protocol: str


class ProcessLauncher:
    def __init__(
        self,
        sandbox: SandboxDirManager,
        config: RunConfig,
        *,
        headless: bool = True,
        launch_mode: str = "rpc",
        startup_timeout: float = 45,
        allow_human_takeover: bool = False,
        replay: bool = False,
        desktop_api_url: str | None = None,
        stopping: Event | None = None,
    ):
        self.desktop_api_url = desktop_api_url
        self.sandbox = sandbox
        self.config = config
        self.headless = headless
        self.launch_mode = launch_mode
        if allow_human_takeover and (headless or replay):
            raise ValueError("Human takeover requires a live GUI run")
        self.allow_human_takeover = allow_human_takeover
        self.session_mode = "replay" if replay else "headless" if headless else "live"
        self.startup_timeout = startup_timeout
        self.process: subprocess.Popen | None = None
        self._close_request = None
        self._process_lock = Lock()
        self._interrupted = Event()
        self._stopping = stopping or Event()
        self._reaped = False

    def __enter__(self):
        if self.process is not None:
            raise RuntimeError("Launcher already used")
        profile = self.sandbox.profile
        args = (
            profile.desktop_args()
            if self.desktop_api_url
            else profile.args(headless=self.headless, launch_mode=self.launch_mode)
        )
        environment = self.sandbox.environment()
        launch_id = uuid4().hex
        environment.update(
            NINEFOLD_PORT="0",
            NINEFOLD_LAUNCH_ID=launch_id,
            NINEFOLD_UNLOCK_ALL="0",
            NINEFOLD_STRICT_PROTOCOL="1",
            NINEFOLD_SESSION_MODE=self.session_mode,
            NINEFOLD_ALLOW_HUMAN_TAKEOVER="1" if self.allow_human_takeover else "0",
        )
        if self.desktop_api_url:
            environment.update(
                SL2_ARENA_API_URL=self.desktop_api_url,
                NINEFOLD_PERSISTENT_HOST="1",
            )
        if self.desktop_api_url or profile.arena_embed and not self.headless:
            environment["NINEFOLD_ARENA_EMBED"] = "1"
            self._close_request = self.sandbox.path / "arena-close"
            environment["NINEFOLD_ARENA_CLOSE_REQUEST"] = str(self._close_request)
        if toggle_key := os.environ.get("NINEFOLD_HUD_TOGGLE_KEY"):
            environment["NINEFOLD_HUD_TOGGLE_KEY"] = toggle_key
        if self.launch_mode == "bootstrap":
            environment.update(self.config.bootstrap_env())
            if self.config.enable_spire_bridge:
                args += ["--", "--enable-spire-bridge"]
        self.log_path = self.sandbox.path / "ninefold.log"
        try:
            with self._process_lock, self.log_path.open("wb") as output:
                if self._interrupted.is_set() or self._stopping.is_set():
                    raise InterruptedError("Launch interrupted")
                self.process = subprocess.Popen(
                    args,
                    cwd=profile.binary.parent,
                    env=environment,
                    start_new_session=(os.name != "nt"),
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    creationflags=NO_CONSOLE,
                )
            self.ready = self._wait_ready(launch_id)
            return self
        except BaseException:
            self.close()
            raise

    def _wait_ready(self, launch_id: str) -> Ready:
        deadline = time.monotonic() + self.startup_timeout
        with self.log_path.open("rb") as output:
            tail = b""
            while (
                time.monotonic() < deadline
                and self.process.poll() is None
                and not self._interrupted.is_set()
                and not self._stopping.is_set()
            ):
                lines = (tail + output.read()).split(b"\n")
                tail = lines.pop()
                for line in lines:
                    if READY_PREFIX in line:
                        data = json.loads(line.split(READY_PREFIX, 1)[1])
                        ready = Ready(
                            data["pid"],
                            data["port"],
                            data["launchId"],
                            data["protocol"],
                        )
                        if (
                            ready.pid != self.process.pid
                            or ready.launch_id != launch_id
                            or ready.protocol != "0.4"
                            or type(ready.port) is not int
                            or not 1 <= ready.port <= 65535
                        ):
                            raise RuntimeError(
                                f"Unexpected Ninefold READY identity: {ready}"
                            )
                        return ready
                self._stopping.wait(0.04)
        if self._interrupted.is_set() or self._stopping.is_set():
            raise InterruptedError("Launch interrupted before READY")
        with self.log_path.open("rb") as output:
            output.seek(max(self.log_path.stat().st_size - 4000, 0))
            log_tail = output.read().decode("utf-8", errors="replace")
        detail = self.process.returncode
        message = f"Ninefold did not become ready (exit={detail})\n{log_tail}"
        if detail is None:
            raise TimeoutError(message)
        raise RuntimeError(message)

    def interrupt(self):
        self._interrupted.set()
        self.close(force=True)

    def close(self, *, grace: float = 0, force: bool = False):
        with self._process_lock:
            if self.process is not None and not self._reaped:
                if (
                    not force
                    and not self._stopping.is_set()
                    and self._close_request is not None
                    and self.process.poll() is None
                ):
                    with suppress(OSError):
                        self._close_request.touch()
                        grace = max(grace, 4)
                reap(self.process, grace=grace)
                self._reaped = True

    def __exit__(self, *_):
        self.close()
