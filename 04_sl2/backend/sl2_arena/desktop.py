"""Launch the loopback Arena API and supervise one persistent Godot host."""

import argparse
import json
import logging
import os
import signal
import socket
import time
from contextlib import contextmanager, suppress
from http.client import HTTPConnection
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import gettempdir
from threading import Event, Thread

import uvicorn

from .rpc.config import PlatformProfile, RunConfig
from .rpc.launcher import ProcessLauncher
from .rpc.client import Protocol04Client, cancelable_requests
from .rpc.sandbox import SandboxDirManager
from .server.app import create_app
from .server.manager import ArenaService
from .server.writer_lock import data_directory_writer, resolve_trace_dir

logger = logging.getLogger(__name__)
HOST = "127.0.0.1"
HOST_HEARTBEAT_INTERVAL = 2.0
HOST_HEARTBEAT_TIMEOUT = 2.0
HOST_UNRESPONSIVE_THRESHOLD = 15.0
# The Arena can spend up to two seconds settling a reset or asset load before quitting.
HOST_EXIT_GRACE = 3.0
HOST_SHUTDOWN_TIMEOUT = 5.0


@contextmanager
def _desktop_instance():
    directory = os.environ.get("XDG_RUNTIME_DIR")
    name = "sl2-arena-desktop.lock"
    if os.name != "nt" and not directory:
        name = f"sl2-arena-desktop-{os.getuid()}.lock"
    with (Path(directory or gettempdir()) / name).open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("An Arena desktop is already open") from error
        yield


class DesktopSupervisor:
    def __init__(self, profile: PlatformProfile, trace_dir: Path | None = None):
        self.profile = profile
        self.stopping = Event()
        self.arena = ArenaService(
            profile=profile, trace_dir=trace_dir, native_desktop=True
        )

    def _check_stopping(self) -> None:
        if self.stopping.is_set():
            raise InterruptedError("Desktop is stopping")

    def _foreground(self, api_url: str) -> None:
        generation, _, _ = self.arena.foreground_state()
        retries = 0
        while not self.stopping.is_set():
            attached_at = None
            host = None
            try:
                with SandboxDirManager(self.profile) as sandbox:
                    host = ProcessLauncher(
                        sandbox,
                        RunConfig(),
                        headless=False,
                        desktop_api_url=api_url,
                        stopping=self.stopping,
                    )
                    with host:
                        try:
                            with cancelable_requests(self._check_stopping):
                                client = Protocol04Client(
                                    host.ready, identity_timeout=2
                                )
                            client.verify_user_data(sandbox.data_dir / "SlayTheSpire2")
                            generation = self.arena.attach_host(client, sandbox)
                            attached_at = time.monotonic()
                            self._monitor_host(host, client)
                            if host.process.poll() is None:
                                with suppress(OSError, RuntimeError):
                                    client.quit()
                                host.close(grace=2)
                            return
                        except Exception as error:
                            if host.process.poll() == 0:
                                return
                            self.arena.set_host_state(generation, "faulted", str(error))
                            host.close(force=True)
                            raise
            except Exception as error:
                if self.stopping.is_set() or (
                    host is not None
                    and host.process is not None
                    and host.process.poll() == 0
                ):
                    return
                reason = str(error)
                if attached_at is not None and time.monotonic() - attached_at >= 60:
                    retries = 0
                self.arena.set_host_state(generation, "faulted", reason)
                if retries == 3:
                    reason = f"Foreground host restart limit reached: {reason}"
                    self.arena.set_host_state(generation, "faulted", reason)
                    logger.error("%s", reason)
                    self.stopping.wait()
                    return
                logger.warning("Foreground host unavailable: %s", reason)
                self.stopping.wait(0.25 * 2**retries)
                retries += 1

    @staticmethod
    def _wait_for_clean_exit(host: ProcessLauncher, timeout: float) -> bool:
        try:
            return host.process.wait(timeout=timeout) == 0
        except TimeoutExpired:
            return False

    def _monitor_host(self, host: ProcessLauncher, client: Protocol04Client) -> None:
        last_response = time.monotonic()
        next_probe = last_response + HOST_HEARTBEAT_INTERVAL
        while not self.stopping.wait(0.08):
            code = host.process.poll()
            if code == 0:
                return
            if code is not None:
                with host.log_path.open("rb") as log:
                    log.seek(max(host.log_path.stat().st_size - 4000, 0))
                    tail = log.read().decode(errors="replace")
                raise RuntimeError(f"Persistent Godot host exited with {code}\n{tail}")
            _, state, error = self.arena.foreground_state()
            if state == "faulted":
                if self._wait_for_clean_exit(host, HOST_EXIT_GRACE):
                    return
                raise RuntimeError(error or "Persistent Godot host faulted")
            now = time.monotonic()
            if now < next_probe:
                continue
            next_probe = now + HOST_HEARTBEAT_INTERVAL
            try:
                info = client.info(timeout=HOST_HEARTBEAT_TIMEOUT)
            except (OSError, RuntimeError, ValueError) as error:
                if (
                    not isinstance(error, ConnectionError)
                    and time.monotonic() - last_response < HOST_UNRESPONSIVE_THRESHOLD
                ):
                    continue
                if self._wait_for_clean_exit(host, HOST_EXIT_GRACE):
                    return
                raise RuntimeError(
                    f"Persistent Godot RPC is unresponsive: {error}"
                ) from error
            if info.get("shuttingDown") is True:
                if self._wait_for_clean_exit(host, HOST_SHUTDOWN_TIMEOUT):
                    return
                raise RuntimeError(
                    "Persistent Godot host did not exit cleanly after shutdown request"
                )
            last_response = time.monotonic()
            if info.get("resetError"):
                raise RuntimeError(
                    f"Persistent Godot reset failed: {info['resetError']}"
                )

    def _wait_for_health(self, port: int, service: Thread) -> bool:
        deadline = time.monotonic() + 10
        while service.is_alive() and time.monotonic() < deadline:
            if self.stopping.wait(0.04):
                return False
            connection = HTTPConnection(HOST, port, timeout=0.25)
            try:
                connection.request("GET", "/api/health")
                response = connection.getresponse()
                if response.status == 200 and json.load(response)["status"] == "ok":
                    return True
            except OSError:
                pass
            finally:
                connection.close()
        raise RuntimeError("Arena loopback API did not become ready")

    def run(self, port: int = 0) -> None:
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(self.arena),
                host=HOST,
                port=port,
                log_level="warning",
                access_log=False,
                timeout_graceful_shutdown=3,
            )
        )
        with socket.create_server((HOST, port)) as listener:
            service = Thread(
                target=server.run,
                kwargs={"sockets": [listener]},
                name="arena-api",
                daemon=True,
            )
            service.start()
            try:
                bound_port = listener.getsockname()[1]
                if self._wait_for_health(bound_port, service):
                    self._foreground(f"http://{HOST}:{bound_port}")
            finally:
                self.stopping.set()
                server.should_exit = True
                self.arena.shutdown()
                service.join(timeout=5)
                if service.is_alive():
                    logger.warning(
                        "Arena loopback API did not exit within the shutdown deadline"
                    )


def main() -> int:
    parser = argparse.ArgumentParser(description="启动杀戮尖塔2模拟及本地服务。")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--trace-dir", type=Path)
    parser.add_argument("--executable", type=Path)
    parser.add_argument("--pack", type=Path)
    parser.add_argument("--display-driver", help="Override the Godot display backend")
    parser.add_argument(
        "--windowed-embed", action="store_true", help="Start the embedded game windowed"
    )
    parser.add_argument(
        "--print-fps", action="store_true", help="Include Godot FPS in the runtime logs"
    )
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    display_driver = args.display_driver
    if display_driver is None and os.name != "nt" and os.environ.get("WAYLAND_DISPLAY"):
        # The shipped engine reports degraded FIFO pacing on niri's Wayland backend.
        display_driver = (
            "x11"
            if os.environ.get("NIRI_SOCKET") and os.environ.get("DISPLAY")
            else "wayland"
        )
    profile = PlatformProfile(
        executable=args.executable,
        pack=args.pack,
        display_driver=display_driver,
        fullscreen_embed=not args.windowed_embed,
        print_fps=args.print_fps,
    )
    try:
        directory = resolve_trace_dir(profile, args.trace_dir)
        with _desktop_instance(), data_directory_writer(directory):
            desktop = DesktopSupervisor(profile, directory)
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: desktop.stopping.set())
            desktop.run(args.port)
    except (OSError, ValueError, RuntimeError) as error:
        logger.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
