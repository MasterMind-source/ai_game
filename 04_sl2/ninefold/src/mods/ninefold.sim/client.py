#!/usr/bin/env python3
"""Minimal JSON-lines client for the ninefold sim port."""
import json, socket, sys

def call(port, **payload):
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall((json.dumps(payload) + "\n").encode())
        buf = s.makefile("r", encoding="utf-8")
        return json.loads(buf.readline())

if __name__ == "__main__":
    port = int(sys.argv[1])
    cmd = sys.argv[2]
    kwargs = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    print(json.dumps(call(port, cmd=cmd, **kwargs), ensure_ascii=False, indent=2))
