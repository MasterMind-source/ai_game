"""Pure-Python stage 2 SpireHost frame reader, adapted from the MIT wire parser."""

from dataclasses import dataclass
import struct

from . import schema as s


class HashMismatch(s.SchemaError):
    """Frame data disagrees with its table checksum."""


def fnv1a32(data: bytes | memoryview) -> int:
    value = s.FNV_OFFSET_BASIS
    for byte in data:
        value = ((value ^ byte) * s.FNV_PRIME) & 0xFFFFFFFF
    return value


@dataclass(frozen=True)
class Frame:
    payload: bytes
    header: tuple[int, ...]
    glob: tuple[int, ...]
    directory: tuple[tuple[int, ...], ...]

    @property
    def vocab_hash(self) -> int:
        return self.header[s.H.VOCAB_HASH]

    @property
    def catalog_hash(self) -> int:
        return self.header[s.H.CATALOG_HASH]

    @property
    def n_actions(self) -> int:
        return self.header[s.H.N_ACTIONS]

    @property
    def kind(self) -> int:
        return self.glob[s.G.KIND]

    @property
    def table_count(self) -> int:
        return self.header[s.H.N_TABLES]

    def table(self, table_id: int) -> tuple[tuple[int, ...], ...]:
        entry = next(entry for entry in self.directory if entry[0] == table_id)
        _, rows, cols, offset, _ = entry
        return tuple(
            struct.iter_unpack(
                f"<{cols}i", self.payload[offset : offset + rows * cols * 4]
            )
        )

    @property
    def actions(self) -> tuple[tuple[int, ...], ...]:
        return self.table(s.Table.ACTIONS)


def parse_frame(
    payload: bytes | bytearray | memoryview, *, verify_hashes: bool = False
) -> Frame:
    """Validate the original frame layout, including interleaved extension directories."""
    data = bytes(payload)
    if len(data) < s.DATA_OFFSET or len(data) % s.WORD:
        raise s.SchemaError("Short or unaligned Spire frame")
    header = struct.unpack_from("<16i", data)
    if (
        header[s.H.MAGIC] != s.FRAME_MAGIC
        or header[s.H.SCHEMA_VERSION] != s.SCHEMA_VERSION
    ):
        raise s.SchemaError("Spire magic or schema version mismatch")
    if header[s.H.FRAME_BYTES] != len(data) or header[s.H.GLOBAL_LEN] != s.GLOBAL_LEN:
        raise s.SchemaError("Spire frame length mismatch")
    msg, flags, result = header[s.H.MSG_TYPE], header[s.H.FLAGS], header[s.H.RESULT]
    if msg == s.MsgType.OBS:
        if flags & s.FrameFlag.TERMINAL or result != s.Result.IN_PROGRESS:
            raise s.SchemaError("Invalid OBS flags or result")
    elif msg == s.MsgType.TERMINAL:
        if (
            not flags & s.FrameFlag.TERMINAL
            or not s.Result.WIN <= result <= s.Result.ABORTED
        ):
            raise s.SchemaError("Invalid TERMINAL flags or result")
    elif msg != s.MsgType.ERROR:
        raise s.SchemaError("Unknown Spire message type")
    flat = struct.unpack_from(f"<{s.N_TABLES * s.DIR_STRIDE}i", data, s.DIR_OFFSET)
    entries = [flat[i : i + s.DIR_STRIDE] for i in range(0, len(flat), s.DIR_STRIDE)]
    if any(entry[1] < 0 for entry in entries):
        raise s.SchemaError("Elided frames require an earlier frame")
    end = s.DATA_OFFSET + sum(
        row[1] * cols * s.WORD for row, cols in zip(entries, s.N_COLS)
    )
    s.validate_directory(flat, end, flags)
    if header[s.H.N_ACTIONS] != entries[s.Table.ACTIONS][1]:
        raise s.SchemaError("Spire action count mismatch")

    # Extension table 20 can represent STRUCT_REF or HDRAW, distinguished by column count.
    extensions = [
        (s.FORECAST_TABLE, s.FORECAST_N_COLS, s.FORECAST_MAX_ROWS),
        *zip(s.CALC_TABLES, s.CALC_N_COLS, s.CALC_MAX_ROWS),
        (s.STRUCT_REF_TABLE, s.STRUCT_REF_N_COLS, s.STRUCT_REF_MAX_ROWS),
        *zip(s.PUB_V2_TABLES, s.PUB_V2_N_COLS, s.PUB_V2_MAX_ROWS),
        *zip(s.CALC5_TABLES, s.CALC5_N_COLS, s.CALC5_MAX_ROWS),
        *zip(s.CALC6_TABLES, s.CALC6_N_COLS, s.CALC6_MAX_ROWS),
        *zip(s.CALC6R6_TABLES, s.CALC6R6_N_COLS, s.CALC6R6_MAX_ROWS),
        (s.HDRAW_TABLE, s.HDRAW_N_COLS, s.HDRAW_MAX_ROWS),
    ]
    for tid, cols, cap in extensions:
        if end == len(data):
            break
        if end + 20 > len(data):
            raise s.SchemaError("Truncated Spire extension directory")
        entry = struct.unpack_from("<5i", data, end)
        if (entry[0], entry[2]) != (tid, cols):
            continue
        _, rows, _, offset, _ = entry
        if not 0 <= rows <= cap or offset != end + 20:
            raise s.SchemaError(f"Invalid Spire extension entry {entry}")
        end = offset + rows * cols * 4
        entries.append(entry)
    if end != len(data) or len(entries) != header[s.H.N_TABLES]:
        raise s.SchemaError("Spire trailer chain length or count mismatch")
    if verify_hashes:
        for tid, rows, cols, offset, checksum in entries:
            if (
                fnv1a32(memoryview(data)[offset : offset + rows * cols * 4])
                != checksum & 0xFFFFFFFF
            ):
                raise HashMismatch(f"Spire table {tid} checksum mismatch")
    glob = struct.unpack_from("<64i", data, s.GLOBAL_OFFSET)
    return Frame(data, header, glob, tuple(entries))
