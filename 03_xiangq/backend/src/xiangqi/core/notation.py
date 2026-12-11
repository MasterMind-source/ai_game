"""Standard Chinese vertical descriptive notation for Xiangqi moves (with full disambiguation)."""
from __future__ import annotations

from .board import StandardBoard
from .constants import (
    BLACK,
    RED,
    col_of,
    move_from_sq,
    move_to_sq,
    row_of,
    side_of,
)

_RED_PIECE_NAMES: dict[int, str] = {
    1: "帅",
    2: "仕",
    3: "相",
    4: "马",
    5: "车",
    6: "炮",
    7: "兵",
}
_BLACK_PIECE_NAMES: dict[int, str] = {
    1: "将",
    2: "士",
    3: "象",
    4: "马",
    5: "车",
    6: "炮",
    7: "卒",
}
_RED_DIGITS = "零一二三四五六七八九"
_BLACK_DIGITS = "0123456789"
_RED_FILES = "九八七六五四三二一"
_BLACK_FILES = "123456789"


def _file_label(side: int, col: int) -> str:
    return _RED_FILES[col] if side == RED else _BLACK_FILES[col]


def _step_label(side: int, delta: int) -> str:
    return _RED_DIGITS[delta] if side == RED else _BLACK_DIGITS[delta]


def move_to_chinese(board: StandardBoard, move: int) -> str:
    """Convert a legal move on *board* to traditional Chinese vertical notation.

    Follows docs/ARCHITECTURE.md §1.4:
    - Red files right->left 一~九, steps 一~九; Black files left->right 1~9, steps 1~9.
    - Same-file multi-piece disambiguation: 前/后 (2 pieces), 前/中/后 (3 pawns),
      ordinal 一~五 / 1~5 (4-5 pawns), placing the disambiguator BEFORE the piece name
      (e.g. 前马进七, 中兵平五).
    """
    source = move_from_sq(move)
    target = move_to_sq(move)
    piece = board.squares[source]
    if piece == 0:
        raise ValueError("move source square is empty")

    side = side_of(piece)
    kind = abs(piece)
    name = _RED_PIECE_NAMES[kind] if side == RED else _BLACK_PIECE_NAMES[kind]

    sr, sc = row_of(source), col_of(source)
    tr, tc = row_of(target), col_of(target)

    # Same-file disambiguation (only pieces of identical type & side on the same file)
    same_file = [
        idx
        for idx, p in enumerate(board.squares)
        if p == piece and col_of(idx) == sc
    ]
    if len(same_file) >= 2 and kind in (4, 5, 6, 7):
        # Front = closest to opponent's bottom rank (smallest row for Red, largest row for Black)
        same_file.sort(key=row_of, reverse=(side == BLACK))
        rank_idx = same_file.index(source)
        if len(same_file) == 2:
            prefix_part = ("前" if rank_idx == 0 else "后") + name
        elif len(same_file) == 3:
            prefix_part = ("前", "中", "后")[rank_idx] + name
        else:
            ord_char = _RED_DIGITS[rank_idx + 1] if side == RED else _BLACK_DIGITS[rank_idx + 1]
            prefix_part = ord_char + name
    else:
        prefix_part = name + _file_label(side, sc)

    if tr == sr:
        action = "平"
        suffix = _file_label(side, tc)
    else:
        forward = (tr < sr) if side == RED else (tr > sr)
        action = "进" if forward else "退"
        if kind in (2, 3, 4):
            # Diagonal pieces (advisor, elephant, horse) specify target file
            suffix = _file_label(side, tc)
        else:
            # Linear pieces (king, rook, cannon, pawn) specify step distance
            suffix = _step_label(side, abs(tr - sr))

    return f"{prefix_part}{action}{suffix}"
