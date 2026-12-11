import json
import os
import select
import signal
import struct
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from .client import RPCClient
from .config import ROOT, HostConfig, Runtime
from .sandbox import IDENTITY, Sandbox

# Keep Wine initialization and shutdown on the same virtual display as the host.
WINE_LAUNCH = r"""
set -eu
wine=$1 server=$2 exe=$3 template=$4 identity=$5
stop_wine() {
    "$server" -k || :
    "$server" -w || :
}
trap stop_wine EXIT
trap 'exit 143' TERM
appdata=$("$wine" cmd /d /c 'echo %APPDATA%' | tr -d '\r')
winepath=winepath
case "$wine" in */*) winepath=${wine%/*}/winepath ;; esac
appdata=$(WINEDEBUG=-all "$winepath" -u "$appdata")
profile=$appdata/$identity
case "$(realpath -m "$profile")" in "$WINEPREFIX"/*) ;; *) exit 1 ;; esac
mkdir -p "$profile/1"
install -m 0600 "$template/settings.jkr" "$profile/"
install -m 0600 "$template/1/profile.jkr" "$template/1/meta.jkr" "$profile/1/"
"$wine" "$exe"
"""


@dataclass
class Host:
    process: subprocess.Popen[bytes]
    ready: dict[str, Any]
    save_dir: Path
    client: RPCClient

    @property
    def pid(self) -> int:
        return self.ready["pid"]

    @property
    def port(self) -> int:
        return self.ready["port"]


def _wait_ready(process: subprocess.Popen[bytes], sandbox: Sandbox,
                timeout: float, check_running: Callable[[], None] | None) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check_running:
            check_running()
        if process.poll() is not None:
            raise RuntimeError(f"arena exited during startup ({process.returncode})")
        try:
            return json.loads(sandbox.ready.read_bytes())
        except FileNotFoundError:
            time.sleep(0.025)
    raise TimeoutError("arena did not publish readiness")


@contextmanager
def _virtual_display(sandbox: Sandbox, log: BinaryIO, timeout: float,
                     check_running: Callable[[], None] | None) -> Iterator[None]:
    # Xvfb owns display allocation. Python retains the process so startup cancellation
    # can reap it even before the native host exists.
    authority = sandbox.root / "Xauthority"
    cookie = os.urandom(16)

    def authorize(display: bytes) -> None:
        fields = (b"", display, b"MIT-MAGIC-COOKIE-1", cookie)
        authority.write_bytes(b"\xff\xff" + b"".join(
            struct.pack("!H", len(field)) + field for field in fields
        ))
        authority.chmod(0o600)

    authorize(b"")
    read_fd, write_fd = os.pipe()
    display = None
    try:
        try:
            display = subprocess.Popen(
                ["Xvfb", "-displayfd", str(write_fd), "-screen", "0", "1280x720x24",
                 "-nolisten", "tcp", "-auth", str(authority)],
                pass_fds=(write_fd,), env=sandbox.env, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        finally:
            os.close(write_fd)
        deadline = time.monotonic() + timeout
        while True:
            if check_running:
                check_running()
            if time.monotonic() >= deadline:
                raise TimeoutError("virtual display was not ready")
            if select.select([read_fd], [], [], .025)[0]:
                number = os.read(read_fd, 32).strip()
                if not number.isdigit():
                    raise RuntimeError("virtual display failed to allocate a display number")
                break
        authorize(number)
        sandbox.env.update(DISPLAY=f":{number.decode('ascii')}", XAUTHORITY=str(authority))
        yield
    finally:
        os.close(read_fd)
        if display is not None and display.poll() is None:
            display.terminate()
            try:
                display.wait(timeout=3)
            except subprocess.TimeoutExpired:
                display.kill()
                display.wait()


def _signal_host(process: subprocess.Popen[bytes], sig: signal.Signals) -> None:
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        pass


@contextmanager
def launch(config: HostConfig = HostConfig(), *,
           check_running: Callable[[], None] | None = None) -> Iterator[Host]:
    """Launch one isolated host and clean up its process group and saves on exit."""
    with tempfile.TemporaryDirectory(prefix="balatro-arena-") as directory:
        sandbox = Sandbox(Path(directory), config)
        if config.runtime == Runtime.WINDOWS_EXE:
            command = [
                "bash", "-c", WINE_LAUNCH, "arena-wine", config.wine, config.wineserver,
                str(sandbox.game), str(config.template.resolve()), IDENTITY,
            ]
        else:
            command = [str(ROOT / "tools/love.sh"), str(sandbox.game)]

        with sandbox.log.open("wb") as log, ExitStack() as resources:
            if config.headless:
                resources.enter_context(_virtual_display(
                    sandbox, log, config.startup_timeout, check_running,
                ))
            process = subprocess.Popen(
                command, env=sandbox.env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
            client = None
            try:
                try:
                    ready = _wait_ready(process, sandbox, config.startup_timeout, check_running)
                    if ready["protocolVersion"] != "0.1":
                        raise ValueError("unsupported arena protocol")
                    client = RPCClient(ready["port"], timeout=min(config.shutdown_timeout, 5))
                    info = client.call("info")
                    if info["saveDir"] != ready["saveDir"]:
                        raise ValueError("ready file and RPC report different save directories")
                    save_dir = sandbox.validate_save_dir(info["saveDir"], config.runtime)
                except Exception as exc:
                    if check_running:
                        check_running()
                    if isinstance(exc, TimeoutError):
                        raise
                    raise RuntimeError(
                        f"arena startup failed: {exc}\n{sandbox.log.read_text(errors='replace')}"
                    ) from exc
                try:
                    yield Host(process, ready, save_dir, client)
                except BaseException as exc:
                    if log_text := sandbox.log.read_text(errors="replace"):
                        exc.add_note(log_text)
                    raise
            finally:
                if client is not None:
                    if process.poll() is None:
                        try:
                            client.call("quit")
                        except (OSError, RuntimeError, ValueError):
                            pass
                    client.close()
                if process.poll() is None:
                    if client is None:
                        _signal_host(process, signal.SIGTERM)
                    try:
                        process.wait(timeout=config.shutdown_timeout)
                    except subprocess.TimeoutExpired:
                        _signal_host(process, signal.SIGTERM)
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            _signal_host(process, signal.SIGKILL)
                            process.wait()
