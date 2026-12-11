"""Cross-process single-writer lock for an Arena data directory."""

import os
from contextlib import contextmanager
from pathlib import Path

from ..rpc.config import PlatformProfile


def resolve_trace_dir(profile: PlatformProfile, trace_dir: Path | None) -> Path:
    directory = (
        trace_dir if trace_dir is not None else profile.root / "data" / "traces"
    ).resolve()
    profile.check_output_path(directory)
    return directory


@contextmanager
def data_directory_writer(trace_dir: Path):
    directory = Path(trace_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    lock_path = directory / ".sl2-arena-writer.lock"
    with lock_path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError(
                f"Arena data directory is already in use: {directory}"
            ) from error
        yield
