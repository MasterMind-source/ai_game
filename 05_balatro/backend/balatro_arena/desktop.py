"""Supervise a local console and a single foreground Arena host."""
import argparse
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
import signal
import socket
from threading import Event, Thread

import uvicorn

from .rpc import HostConfig, launch
from .rpc.config import ROOT
from .runner import RunCancelled
from .server.app import create_app
from .server.manager import ArenaManager


def supervise(
    manager: ArenaManager, *, port: int = 0, stop: Event | None = None,
    on_event: Callable[[dict], None] | None = None,
) -> None:
    stop = stop or Event()

    def emit(event: str, **fields) -> None:
        if on_event:
            on_event({"event": event, **fields})

    def check_lobby_start() -> None:
        if stop.is_set():
            raise RunCancelled("desktop is stopping")

    server = uvicorn.Server(uvicorn.Config(
        create_app(manager), host="127.0.0.1", port=port, log_level="warning",
        timeout_graceful_shutdown=3,
    ))
    thread = None
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", port))
        listener.listen()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, name="arena-api")
        thread.start()
        while not server.started:
            if not thread.is_alive():
                raise RuntimeError("desktop API failed to start")
            if stop.wait(.025):
                return
        emit("server_ready", url=url)
        focus = None
        while not stop.is_set():
            lobby_config = replace(manager.host_config, mode="lobby", api_url=url,
                                   focus_run=focus, no_sleep=False)
            with launch(lobby_config, check_running=check_lobby_start) as lobby:
                emit("lobby", focus_run=focus, pid=lobby.pid, port=lobby.port)
                while not stop.wait(.025) and lobby.process.poll() is None:
                    if not thread.is_alive():
                        raise RuntimeError("desktop API stopped")
                    if manager.foreground_run():
                        break
                run_id = manager.foreground_run()
                if stop.is_set() or run_id is None:
                    return
            emit("live", run_id=run_id)
            manager.release_foreground(run_id)
            while manager.foreground_run() == run_id:
                if stop.wait(.025):
                    return
                if not thread.is_alive():
                    raise RuntimeError("desktop API stopped")
            focus = run_id
    except RunCancelled:
        if not stop.is_set():
            raise
    finally:
        server.should_exit = True
        if thread is not None and thread.ident is not None:
            thread.join()
        listener.close()
        manager.shutdown()


def main() -> int:
    parser = argparse.ArgumentParser(description="Launch the Balatro Arena desktop console.")
    parser.add_argument("--port", default=0, type=int)
    parser.add_argument("--trace-dir", default=ROOT / "data/traces", type=Path)
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    stop = Event()

    def stop_desktop(*_args):
        stop.set()

    signal.signal(signal.SIGINT, stop_desktop)
    signal.signal(signal.SIGTERM, stop_desktop)
    manager = ArenaManager(args.trace_dir, host_config=HostConfig(headless=args.headless), desktop=True)
    supervise(manager, port=args.port, stop=stop)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
