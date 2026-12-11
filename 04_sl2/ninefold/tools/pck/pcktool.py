#!/usr/bin/env python3
"""Godot 4 GDPC pack reader (read-only) for the local sts2 build.

Header (little endian):
  0x00 magic "GDPC" | 0x04 pack_version=3 | 0x08 ver_major | 0x0c ver_minor
  0x10 ver_patch | 0x14 pack_flags | 0x18 file_base(u64) | 0x20 dir_md5(16)
  0x30 dir_iv(32)
Directory sits at EOF as count(u32) + entries[count]:
  path_len(u32) path path_len | offset(u64) size(u64) md5(16) flags(u32)

Usage:
  python3 pcktool.py list <pck> <out.tsv>
  python3 pcktool.py extract <pck> <outdir> [ext ...]
  python3 pcktool.py cat <pck> <res-path>
"""
import hashlib
import os
import struct
import sys

MAGIC = b"GDPC"
FLAG_DIR_ENCRYPTED = 1
FLAG_REL_FILEBASE = 2


class Pack:
    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")
        self.size = os.path.getsize(path)
        head = self.f.read(0x50)
        if head[:4] != MAGIC:
            raise SystemExit("not a GDPC pack")
        (self.pack_version, self.ver_major, self.ver_minor, self.ver_patch,
         self.flags, self.file_base) = struct.unpack("<IIIIII", head[4:0x1c])
        self.dir_md5 = head[0x20:0x30]
        self.dir_iv = head[0x30:0x50]
        self.entries = self._read_dir()

    def has(self, bit):
        return bool(self.flags & bit)

    def _read_dir(self):
        # directory is the trailing section; find it by validating entry runs
        start = max(0, self.size - 0x600000)
        for pos in range(start, self.size - 8):
            n = struct.unpack_from("<I", self._raw(), pos)[0] if False else None
            self.f.seek(pos)
            n = struct.unpack("<I", self.f.read(4))[0]
            if not 1000 < n < 400000:
                continue
            self.f.seek(pos + 4)
            ok = True
            entries = []
            for _ in range(n):
                blob = self.f.read(4)
                if len(blob) < 4:
                    ok = False
                    break
                ln = struct.unpack("<I", blob)[0]
                if not 2 < ln < 300:
                    ok = False
                    break
                name = self.f.read(ln).rstrip(b"\0")
                rest = self.f.read(36)
                if len(rest) < 36:
                    ok = False
                    break
                off, sz = struct.unpack("<QQ", rest[:16])
                if off + sz > self.size and off + sz + self.file_base > self.size:
                    ok = False
                    break
                entries.append((name.decode("utf-8", "replace"), off, sz,
                                rest[16:32], struct.unpack("<I", rest[32:])[0]))
            if ok and self.f.tell() == self.size:
                self.dir_offset = pos
                return entries
        raise SystemExit("directory not located")

    def read(self, entry):
        _, off, sz, digest, _ = entry
        if self.has(FLAG_REL_FILEBASE):
            off += self.file_base
        self.f.seek(off)
        data = self.f.read(sz)
        if hashlib.md5(data).digest() != digest:
            raise SystemExit(f"md5 mismatch: {entry[0]}")
        return data


def open_pack(path):
    p = Pack(path)
    if p.has(FLAG_DIR_ENCRYPTED):
        raise SystemExit("directory is encrypted")
    print(f"# pack {p.ver_major}.{p.ver_minor}.{p.ver_patch} flags={p.flags} "
          f"entries={len(p.entries)} dir@{p.dir_offset}", file=sys.stderr)
    return p


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    mode, pack_path = argv[1], argv[2]
    p = open_pack(pack_path)
    if mode == "list":
        with open(argv[3], "w", encoding="utf-8") as out:
            out.write("path\toffset\tsize\tflags\n")
            for e in p.entries:
                out.write(f"{e[0]}\t{e[1]}\t{e[2]}\t{e[4]}\n")
        print(f"listed {len(p.entries)}", file=sys.stderr)
    elif mode == "cat":
        want = argv[3]
        for e in p.entries:
            if e[0] == want:
                sys.stdout.buffer.write(p.read(e))
                return
        raise SystemExit(f"not found: {want}")
    elif mode == "extract":
        outdir = argv[3]
        exts = [x.lower() for x in argv[4:]]
        written = 0
        for e in p.entries:
            name = e[0]
            if exts and not any(name.lower().endswith(x) for x in exts):
                continue
            dst = os.path.join(outdir, name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(p.read(e))
            written += 1
        print(f"extracted {written}", file=sys.stderr)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
