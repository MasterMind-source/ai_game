#!/usr/bin/env python3
"""Manual JSON-lines console: python3 tools/rpc.py PORT state|act|endturn|info"""
import json, socket, sys

port = int(sys.argv[1])
payload = {"cmd": sys.argv[2]}
if len(sys.argv) > 3:
    payload.update(json.loads(sys.argv[3]))
with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
    s.sendall((json.dumps(payload) + "\n").encode())
    print(json.dumps(json.loads(s.makefile("r").readline()), ensure_ascii=False, indent=2))
