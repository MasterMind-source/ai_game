"""High-performance standard Xiangqi board and move legality (zero evaluation/search code)."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .constants import (
    B_KING,
    BLACK,
    R_KING,
    RED,
    STANDARD_INITIAL_FEN,
    encode_move,
    move_from_sq,
    move_to_sq,
    row_of,
    side_of,
    ucci_to_sq,
)
from .zobrist import PIECE_KEYS, SIDE_KEY, hash_board

_FEN_TO_PIECE: dict[str, int] = {
    "k": -1,
    "a": -2,
    "b": -3,
    "n": -4,
    "r": -5,
    "c": -6,
    "p": -7,
    "K": 1,
    "A": 2,
    "B": 3,
    "N": 4,
    "R": 5,
    "C": 6,
    "P": 7,
}
_PIECE_TO_FEN: dict[int, str] = {v: k for k, v in _FEN_TO_PIECE.items()}

_ORTHO_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
_ADVISOR_DIRS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
_ELEPHANT_DIRS = ((2, 2), (2, -2), (-2, 2), (-2, -2))
_HORSE_MOVES = (
    (2, 1, 1, 0),
    (2, -1, 1, 0),
    (-2, 1, -1, 0),
    (-2, -1, -1, 0),
    (1, 2, 0, 1),
    (-1, 2, 0, 1),
    (1, -2, 0, -1),
    (-1, -2, 0, -1),
)
# Reverse horse check from target square (row, col) to enemy horse at (row+dr, col+dc):
# The horse's leg is ALWAYS at (row + sgn(dr), col + sgn(dc)).
_HORSE_ATTACK_REVERSE = (
    (2, 1, 1, 1),
    (2, -1, 1, -1),
    (-2, 1, -1, 1),
    (-2, -1, -1, -1),
    (1, 2, 1, 1),
    (-1, 2, -1, 1),
    (1, -2, 1, -1),
    (-1, -2, -1, -1),
)


def ucci_to_move(ucci: str) -> int:
    if len(ucci) != 4:
        raise ValueError(f"invalid UCCI move: {ucci!r}")
    return encode_move(ucci_to_sq(ucci[:2]), ucci_to_sq(ucci[2:4]))


@dataclass(slots=True)
class UndoToken:
    move: int
    piece: int
    captured: int
    side: int
    old_hash: int
    old_half: int
    old_full: int
    old_kings: tuple[int, int]


class StandardBoard:
    """90-square 1D integer board with incremental Zobrist hashing and O(1)-ray check detection."""

    def __init__(
        self,
        squares: Iterable[int] | None = None,
        side_to_move: int = RED,
        no_capture_plies: int = 0,
        fullmove_number: int = 1,
    ) -> None:
        self.squares: list[int] = (
            list(squares)
            if squares is not None
            else self._parse_rows(STANDARD_INITIAL_FEN.split()[0])
        )
        if len(self.squares) != 90:
            raise ValueError("board must contain 90 squares")
        self.side_to_move: int = side_to_move
        self.no_capture_plies: int = no_capture_plies
        self.fullmove_number: int = fullmove_number
        self.king_sq: dict[int, int] = {
            RED: self.squares.index(R_KING) if R_KING in self.squares else -1,
            BLACK: self.squares.index(B_KING) if B_KING in self.squares else -1,
        }
        self.zobrist_hash: int = hash_board(self.squares, side_to_move)

    @staticmethod
    def _parse_rows(piece_placement: str) -> list[int]:
        rows = piece_placement.split("/")
        if len(rows) != 10:
            raise ValueError(f"FEN must have 10 rows, got {len(rows)}")
        result: list[int] = []
        for row_text in rows:
            row_count = 0
            for ch in row_text:
                if ch.isdigit():
                    n = int(ch)
                    result.extend([0] * n)
                    row_count += n
                elif ch in _FEN_TO_PIECE:
                    result.append(_FEN_TO_PIECE[ch])
                    row_count += 1
                else:
                    raise ValueError(f"invalid FEN character: {ch!r}")
            if row_count != 9:
                raise ValueError(f"FEN row must have 9 files, got {row_count}: {row_text!r}")
        return result

    @classmethod
    def from_fen(cls, fen: str) -> StandardBoard:
        fields = fen.strip().split()
        if len(fields) < 2:
            raise ValueError("invalid FEN: expected at least piece placement and side")
        side_token = fields[1].lower()
        if side_token in ("w", "r"):
            side = RED
        elif side_token == "b":
            side = BLACK
        else:
            raise ValueError(f"invalid side in FEN: {fields[1]!r}")
        half = int(fields[4]) if len(fields) > 4 else 0
        full = int(fields[5]) if len(fields) > 5 else 1
        return cls(cls._parse_rows(fields[0]), side, half, full)

    def to_fen(self) -> str:
        rows: list[str] = []
        for r in range(10):
            parts: list[str] = []
            empty = 0
            base = r * 9
            for piece in self.squares[base : base + 9]:
                if piece == 0:
                    empty += 1
                else:
                    if empty:
                        parts.append(str(empty))
                        empty = 0
                    parts.append(_PIECE_TO_FEN[piece])
            if empty:
                parts.append(str(empty))
            rows.append("".join(parts))
        side_char = "w" if self.side_to_move == RED else "b"
        return f"{'/'.join(rows)} {side_char} - - {self.no_capture_plies} {self.fullmove_number}"

    def clone(self) -> StandardBoard:
        copy = StandardBoard.__new__(StandardBoard)
        copy.squares = self.squares.copy()
        copy.side_to_move = self.side_to_move
        copy.no_capture_plies = self.no_capture_plies
        copy.fullmove_number = self.fullmove_number
        copy.king_sq = {RED: self.king_sq[RED], BLACK: self.king_sq[BLACK]}
        copy.zobrist_hash = self.zobrist_hash
        return copy

    def make_move(self, move: int) -> UndoToken:
        from_sq = move_from_sq(move)
        to_sq = move_to_sq(move)
        piece = self.squares[from_sq]
        captured = self.squares[to_sq]
        token = UndoToken(
            move=move,
            piece=piece,
            captured=captured,
            side=self.side_to_move,
            old_hash=self.zobrist_hash,
            old_half=self.no_capture_plies,
            old_full=self.fullmove_number,
            old_kings=(self.king_sq[RED], self.king_sq[BLACK]),
        )
        h = self.zobrist_hash ^ PIECE_KEYS[from_sq][piece + 7]
        if captured:
            h ^= PIECE_KEYS[to_sq][captured + 7]
            if captured == R_KING:
                self.king_sq[RED] = -1
            elif captured == B_KING:
                self.king_sq[BLACK] = -1
        self.squares[from_sq] = 0
        self.squares[to_sq] = piece
        self.zobrist_hash = h ^ PIECE_KEYS[to_sq][piece + 7] ^ SIDE_KEY
        if piece == R_KING:
            self.king_sq[RED] = to_sq
        elif piece == B_KING:
            self.king_sq[BLACK] = to_sq
        self.no_capture_plies = 0 if captured else self.no_capture_plies + 1
        if self.side_to_move == BLACK:
            self.fullmove_number += 1
        self.side_to_move = -self.side_to_move
        return token

    def undo_move(self, token: UndoToken) -> None:
        from_sq = move_from_sq(token.move)
        to_sq = move_to_sq(token.move)
        self.squares[from_sq] = token.piece
        self.squares[to_sq] = token.captured
        self.side_to_move = token.side
        self.zobrist_hash = token.old_hash
        self.no_capture_plies = token.old_half
        self.fullmove_number = token.old_full
        self.king_sq[RED], self.king_sq[BLACK] = token.old_kings

    def _append_piece_moves(self, moves: list[int], from_sq: int, piece: int) -> None:
        squares = self.squares
        row = from_sq // 9
        col = from_sq % 9
        side = RED if piece > 0 else BLACK
        kind = piece if piece > 0 else -piece

        if kind == 1:  # King
            min_r, max_r = (7, 9) if side == RED else (0, 2)
            for dr, dc in _ORTHO_DIRS:
                nr, nc = row + dr, col + dc
                if min_r <= nr <= max_r and 3 <= nc <= 5:
                    target = squares[nr * 9 + nc]
                    if target == 0 or (target > 0) != (side > 0):
                        moves.append(from_sq | ((nr * 9 + nc) << 7))
        elif kind == 2:  # Advisor
            min_r, max_r = (7, 9) if side == RED else (0, 2)
            for dr, dc in _ADVISOR_DIRS:
                nr, nc = row + dr, col + dc
                if min_r <= nr <= max_r and 3 <= nc <= 5:
                    target = squares[nr * 9 + nc]
                    if target == 0 or (target > 0) != (side > 0):
                        moves.append(from_sq | ((nr * 9 + nc) << 7))
        elif kind == 3:  # Elephant
            min_r, max_r = (5, 9) if side == RED else (0, 4)
            for dr, dc in _ELEPHANT_DIRS:
                nr, nc = row + dr, col + dc
                if min_r <= nr <= max_r and 0 <= nc < 9:
                    if squares[(row + (dr >> 1)) * 9 + (col + (dc >> 1))] == 0:
                        target = squares[nr * 9 + nc]
                        if target == 0 or (target > 0) != (side > 0):
                            moves.append(from_sq | ((nr * 9 + nc) << 7))
        elif kind == 4:  # Horse
            for dr, dc, lr, lc in _HORSE_MOVES:
                nr, nc = row + dr, col + dc
                if 0 <= nr < 10 and 0 <= nc < 9:
                    if squares[(row + lr) * 9 + (col + lc)] == 0:
                        target = squares[nr * 9 + nc]
                        if target == 0 or (target > 0) != (side > 0):
                            moves.append(from_sq | ((nr * 9 + nc) << 7))
        elif kind == 5:  # Rook
            for dr, dc in _ORTHO_DIRS:
                nr, nc = row + dr, col + dc
                while 0 <= nr < 10 and 0 <= nc < 9:
                    to_sq = nr * 9 + nc
                    target = squares[to_sq]
                    if target == 0:
                        moves.append(from_sq | (to_sq << 7))
                    else:
                        if (target > 0) != (side > 0):
                            moves.append(from_sq | (to_sq << 7))
                        break
                    nr += dr
                    nc += dc
        elif kind == 6:  # Cannon
            for dr, dc in _ORTHO_DIRS:
                nr, nc = row + dr, col + dc
                jumped = False
                while 0 <= nr < 10 and 0 <= nc < 9:
                    to_sq = nr * 9 + nc
                    target = squares[to_sq]
                    if not jumped:
                        if target == 0:
                            moves.append(from_sq | (to_sq << 7))
                        else:
                            jumped = True
                    else:
                        if target != 0:
                            if (target > 0) != (side > 0):
                                moves.append(from_sq | (to_sq << 7))
                            break
                    nr += dr
                    nc += dc
        else:  # Pawn (kind == 7)
            forward = -1 if side == RED else 1
            nr = row + forward
            if 0 <= nr < 10:
                to_sq = nr * 9 + col
                target = squares[to_sq]
                if target == 0 or (target > 0) != (side > 0):
                    moves.append(from_sq | (to_sq << 7))
            if (side == RED and row <= 4) or (side == BLACK and row >= 5):
                if col > 0:
                    to_sq = row * 9 + (col - 1)
                    target = squares[to_sq]
                    if target == 0 or (target > 0) != (side > 0):
                        moves.append(from_sq | (to_sq << 7))
                if col < 8:
                    to_sq = row * 9 + (col + 1)
                    target = squares[to_sq]
                    if target == 0 or (target > 0) != (side > 0):
                        moves.append(from_sq | (to_sq << 7))

    def generate_pseudo_legal_moves(self) -> list[int]:
        moves: list[int] = []
        side = self.side_to_move
        for idx, piece in enumerate(self.squares):
            if piece != 0 and (piece > 0) == (side > 0):
                self._append_piece_moves(moves, idx, piece)
        return moves

    def is_square_attacked_by(self, target_sq: int, attacker_side: int) -> bool:
        """O(1)-ray attack check: rook/cannon/flying-general, horse (exact leg), and pawn."""
        squares = self.squares
        row = target_sq // 9
        col = target_sq % 9
        enemy_king = attacker_side
        enemy_rook = attacker_side * 5
        enemy_cannon = attacker_side * 6
        enemy_horse = attacker_side * 4
        enemy_pawn = attacker_side * 7

        # 1. Orthogonal rays: rook, cannon, and opposing king (flying general)
        for dr, dc in _ORTHO_DIRS:
            nr, nc = row + dr, col + dc
            blockers = 0
            while 0 <= nr < 10 and 0 <= nc < 9:
                p = squares[nr * 9 + nc]
                if p != 0:
                    if blockers == 0:
                        if p == enemy_rook or p == enemy_king:
                            return True
                        blockers = 1
                    else:
                        if p == enemy_cannon:
                            return True
                        break
                nr += dr
                nc += dc

        # 2. Reverse horse attacks (horse leg is at (row + sgn(dr), col + sgn(dc)))
        for dr, dc, lr, lc in _HORSE_ATTACK_REVERSE:
            nr, nc = row + dr, col + dc
            if 0 <= nr < 10 and 0 <= nc < 9:
                if squares[nr * 9 + nc] == enemy_horse and squares[(row + lr) * 9 + (col + lc)] == 0:
                    return True

        # 3. Pawn attacks (reverse pawn forward direction + sideways if pawn has crossed river)
        if attacker_side == RED:
            # Red pawn moves row - 1 (up), so it attacks (row, col) from (row + 1, col)
            if row + 1 < 10 and squares[(row + 1) * 9 + col] == enemy_pawn:
                return True
            if row <= 4:
                if col > 0 and squares[row * 9 + (col - 1)] == enemy_pawn:
                    return True
                if col < 8 and squares[row * 9 + (col + 1)] == enemy_pawn:
                    return True
        else:
            # Black pawn moves row + 1 (down), so it attacks (row, col) from (row - 1, col)
            if row - 1 >= 0 and squares[(row - 1) * 9 + col] == enemy_pawn:
                return True
            if row >= 5:
                if col > 0 and squares[row * 9 + (col - 1)] == enemy_pawn:
                    return True
                if col < 8 and squares[row * 9 + (col + 1)] == enemy_pawn:
                    return True

        return False

    def is_in_check(self, side: int) -> bool:
        king = self.king_sq[side]
        if king < 0:
            return True
        return self.is_square_attacked_by(king, -side)

    def is_legal_move(self, move: int) -> bool:
        from_sq = move_from_sq(move)
        if not (0 <= from_sq < 90):
            return False
        piece = self.squares[from_sq]
        if piece == 0 or side_of(piece) != self.side_to_move:
            return False
        candidates: list[int] = []
        self._append_piece_moves(candidates, from_sq, piece)
        if move not in candidates:
            return False
        token = self.make_move(move)
        legal = not self.is_in_check(token.side)
        self.undo_move(token)
        return legal

    def generate_legal_moves(self) -> list[int]:
        legal: list[int] = []
        for move in self.generate_pseudo_legal_moves():
            token = self.make_move(move)
            if not self.is_in_check(token.side):
                legal.append(move)
            self.undo_move(token)
        return legal

    def generate_capture_moves(self) -> list[int]:
        captures: list[int] = []
        squares = self.squares
        for move in self.generate_pseudo_legal_moves():
            if squares[move_to_sq(move)] == 0:
                continue
            token = self.make_move(move)
            if not self.is_in_check(token.side):
                captures.append(move)
            self.undo_move(token)
        return captures

    def unprotected_attacked_targets(self, attacker_side: int) -> tuple[int, ...]:
        """Return defender's major/crossed-pawn squares attacked by attacker_side without root defense."""
        defender = -attacker_side
        targets: list[int] = []
        for idx, piece in enumerate(self.squares):
            if piece == 0 or side_of(piece) != defender:
                continue
            kind = abs(piece)
            # Major pieces (rook/horse/cannon) or crossed pawn
            if kind not in (4, 5, 6):
                if kind == 7:
                    r = row_of(idx)
                    crossed = (defender == RED and r <= 4) or (defender == BLACK and r >= 5)
                    if not crossed:
                        continue
                else:
                    continue
            if self.is_square_attacked_by(idx, attacker_side) and not self.is_square_attacked_by(
                idx, defender
            ):
                targets.append(idx)
        return tuple(targets)
