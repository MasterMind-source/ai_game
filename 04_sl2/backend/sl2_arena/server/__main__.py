"""Run the Arena server on loopback."""

import argparse
import logging
from pathlib import Path

import uvicorn

from ..rpc.config import PlatformProfile
from .app import create_app
from .manager import ArenaService
from .writer_lock import data_directory_writer, resolve_trace_dir

logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace-dir", type=Path)
    args = parser.parse_args()
    try:
        directory = resolve_trace_dir(PlatformProfile(), args.trace_dir)
        with data_directory_writer(directory):
            uvicorn.run(
                create_app(ArenaService(trace_dir=directory)),
                host="127.0.0.1",
                port=8000,
            )
    except (OSError, ValueError, RuntimeError) as error:
        logger.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
