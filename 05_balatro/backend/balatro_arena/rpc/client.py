import json
import socket
from itertools import count
from types import TracebackType
from typing import Any


class RPCError(RuntimeError):
    pass


class RPCClient:
    def __init__(self, port: int, *, timeout: float = 5.0):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout)
        self._reader = self.socket.makefile("rb")
        self._ids = count(1)

    def call(self, method: str, /, **params: Any) -> dict[str, Any]:
        request_id = next(self._ids)
        request = {"id": request_id, "method": method, "params": params}
        frame = json.dumps(request, allow_nan=False, separators=(",", ":")).encode() + b"\n"
        if len(frame) > 65537:
            raise ValueError("RPC request exceeds frame limit")
        self.socket.sendall(frame)
        line = self._reader.readline(262145)
        if not line.endswith(b"\n"):
            raise RPCError("host disconnected or response exceeded frame limit")
        reply = json.loads(line)
        if reply.get("id") != request_id:
            raise RPCError("unexpected RPC response ID")
        if "error" in reply:
            raise RPCError(reply["error"]["message"])
        return reply["result"]

    def close(self) -> None:
        self._reader.close()
        self.socket.close()

    def __enter__(self) -> "RPCClient":
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()
