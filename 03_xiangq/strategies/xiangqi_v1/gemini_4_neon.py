from __future__ import annotations

import time
from xiangqi.core.constants import (
    BLACK,
    EMPTY,
    RED,
    B_ADVISOR,
    B_CANNON,
    B_ELEPHANT,
    B_HORSE,
    B_KING,
    B_PAWN,
    B_ROOK,
    R_ADVISOR,
    R_CANNON,
    R_ELEPHANT,
    R_HORSE,
    R_KING,
    R_PAWN,
    R_ROOK,
    col_of,
    encode_move,
    move_from_sq,
    move_to_sq,
    row_of,
    side_of,
)
from xiangqi.players.base import (
    BaseXiangqiStrategy,
    DecisionResult,
    FairObservation,
    StrategyInitConfig,
)
from xiangqi.players.scripted.toolkit import (
    StandardBoard,
    board_from_observation,
    move_to_ucci,
    position_count_map,
)

# ---------------------------------------------------------------------------
# Constants & Search Bounds
# ---------------------------------------------------------------------------
INF = 32000
MATE_SCORE = 30000
MATE_THRESHOLD = 28000
MAX_PLY = 64
MAX_DEPTH = 36

TT_BITS = 16
TT_SIZE = 1 << TT_BITS
TT_MASK = TT_SIZE - 1
TT_EXACT = 1
TT_LOWER = 2
TT_UPPER = 3

# ---------------------------------------------------------------------------
# Piece Values & Piece-Square Tables (Red perspective: row 0=Black base, row 9=Red base)
# ---------------------------------------------------------------------------
_BASE_MG = (0, 0, 210, 200, 435, 1000, 485, 105)
_BASE_EG = (0, 0, 225, 215, 485, 1060, 435, 135)

# Piece value for MVV-LVA & delta pruning (indexed by piece -7..7 via 15-element table)
# Index mapping: 0=EMPTY, 1..7=RED(K..P), 8(-7)..14(-1)=BLACK(P..K)
PIECE_VAL = (
    0,
    10000, 215, 205, 455, 1020, 470, 140,
    140, 470, 1020, 455, 205, 215, 10000,
)

# Phase weights by piece type (0..7), max total = 24
_PHASE_TYPE = (0, 0, 0, 0, 2, 4, 2, 0)
PHASE_WEIGHT = (
    0,
    0, 0, 0, 2, 4, 2, 0,
    0, 2, 4, 2, 0, 0, 0,
)

# Red King PST (row 7..9, col 3..5 active)
_PST_KING_MG = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, -14, -10, -14, 0, 0, 0,
    0, 0, 0, -4, 0, -4, 0, 0, 0,
    0, 0, 0, 8, 16, 8, 0, 0, 0,
)
_PST_KING_EG = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 2, 6, 2, 0, 0, 0,
    0, 0, 0, 6, 10, 6, 0, 0, 0,
    0, 0, 0, 4, 8, 4, 0, 0, 0,
)

# Red Advisor PST
_PST_ADV_MG = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, -4, 0, -4, 0, 0, 0,
    0, 0, 0, 0, 14, 0, 0, 0, 0,
    0, 0, 0, 6, 0, 6, 0, 0, 0,
)
_PST_ADV_EG = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 12, 0, 0, 0, 0,
    0, 0, 0, 4, 0, 4, 0, 0, 0,
)

# Red Elephant PST
_PST_ELE_MG = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, -4, 0, 0, 0, -4, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    -6, 0, 0, 0, 16, 0, 0, 0, -6,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 6, 0, 0, 0, 6, 0, 0,
)
_PST_ELE_EG = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, -2, 0, 0, 0, -2, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    -4, 0, 0, 0, 14, 0, 0, 0, -4,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 4, 0, 0, 0, 4, 0, 0,
)

# Red Horse PST (row 0 = Black base, row 9 = Red base)
_PST_HORSE_MG = (
    -20, -12,  -4,  -2,  -6,  -2,  -4, -12, -20,
    -12,   4,  28,  18,  12,  18,  28,   4, -12,
     -6,  14,  24,  34,  26,  34,  24,  14,  -6,
     -4,  12,  26,  32,  30,  32,  26,  12,  -4,
     -6,  10,  22,  24,  24,  24,  22,  10,  -6,
     -8,   6,  16,  18,  16,  18,  16,   6,  -8,
    -10,   4,  14,  12,  14,  12,  14,   4, -10,
    -14,  -2,  12,   8,   6,   8,  12,  -2, -14,
    -18,  -8,  -4,   2,  -8,   2,  -4,  -8, -18,
    -24, -16, -12,  -8, -12,  -8, -12, -16, -24,
)
_PST_HORSE_EG = (
    -18, -10,  -2,   2,   0,   2,  -2, -10, -18,
    -10,   6,  24,  22,  16,  22,  24,   6, -10,
     -4,  14,  26,  34,  28,  34,  26,  14,  -4,
     -2,  14,  26,  32,  32,  32,  26,  14,  -2,
     -4,  12,  22,  26,  26,  26,  22,  12,  -4,
     -6,   8,  16,  20,  18,  20,  16,   8,  -6,
     -8,   4,  12,  14,  14,  14,  12,   4,  -8,
    -12,   0,   8,  10,   8,  10,   8,   0, -12,
    -16,  -8,  -2,   2,  -4,   2,  -2,  -8, -16,
    -22, -14, -10,  -6, -10,  -6, -10, -14, -22,
)

# Red Rook PST
_PST_ROOK_MG = (
     10,  16,  14,  20,  16,  20,  14,  16,  10,
     14,  22,  20,  28,  22,  28,  20,  22,  14,
     12,  20,  18,  26,  24,  26,  18,  20,  12,
     14,  22,  22,  28,  28,  28,  22,  22,  14,
     10,  18,  18,  24,  24,  24,  18,  18,  10,
      8,  16,  16,  22,  20,  22,  16,  16,   8,
      2,  12,  10,  16,  12,  16,  10,  12,   2,
      0,  10,   8,  14,  10,  14,   8,  10,   0,
     -2,   8,   6,  12,   6,  12,   6,   8,  -2,
    -14,  -2,   0,   8,   2,   8,   0,  -2, -14,
)
_PST_ROOK_EG = (
     12,  18,  16,  22,  18,  22,  16,  18,  12,
     16,  24,  22,  28,  24,  28,  22,  24,  16,
     14,  22,  20,  26,  24,  26,  20,  22,  14,
     14,  22,  22,  26,  26,  26,  22,  22,  14,
     12,  18,  18,  22,  22,  22,  18,  18,  12,
      8,  14,  14,  18,  18,  18,  14,  14,   8,
      4,  10,  10,  14,  12,  14,  10,  10,   4,
      2,   8,   8,  12,  10,  12,   8,   8,   2,
      0,   6,   6,  10,   6,  10,   6,   6,   0,
     -8,   0,   2,   6,   2,   6,   2,   0,  -8,
)

# Red Cannon PST
_PST_CANNON_MG = (
      4,   4,   6,  -4,  -8,  -4,   6,   4,   4,
      2,   4,   6,   2,   2,   2,   6,   4,   2,
      4,   6,   8,   6,  12,   6,   8,   6,   4,
      0,   4,   6,   8,  16,   8,   6,   4,   0,
      0,   2,   4,   8,  14,   8,   4,   2,   0,
     -2,   2,   4,   6,  12,   6,   4,   2,  -2,
     -2,   0,   2,   4,  10,   4,   2,   0,  -2,
      0,   4,   4,   6,  18,   6,   4,   4,   0,
     -4,   0,   2,   4,   6,   4,   2,   0,  -4,
     -6,  -2,   0,   2,   0,   2,   0,  -2,  -6,
)
_PST_CANNON_EG = (
      0,   2,   4,   0,  -2,   0,   4,   2,   0,
      2,   4,   6,   4,   4,   4,   6,   4,   2,
      2,   4,   6,   6,  10,   6,   6,   4,   2,
      0,   2,   4,   6,  12,   6,   4,   2,   0,
      0,   2,   4,   6,  10,   6,   4,   2,   0,
     -2,   0,   2,   4,   8,   4,   2,   0,  -2,
     -2,   0,   2,   2,   6,   2,   2,   0,  -2,
     -2,   2,   2,   4,  10,   4,   2,   2,  -2,
     -4,   0,   0,   2,   4,   2,   0,   0,  -4,
     -6,  -2,   0,   0,   0,   0,   0,  -2,  -6,
)

# Red Pawn PST (row <= 4 is crossed river; row 0 is bottom "老兵")
_PST_PAWN_MG = (
     10,  16,  24,  34,  38,  34,  24,  16,  10,
     28,  52,  82, 118, 130, 118,  82,  52,  28,
     26,  50,  86, 126, 142, 126,  86,  50,  26,
     20,  42,  72, 102, 114, 102,  72,  42,  20,
     14,  28,  50,  68,  76,  68,  50,  28,  14,
      0,   0,  10,   0,  18,   0,  10,   0,   0,
     -4,   0,   4,   0,  10,   0,   4,   0,  -4,
      0,   0,   0,   0,   0,   0,   0,   0,   0,
      0,   0,   0,   0,   0,   0,   0,   0,   0,
      0,   0,   0,   0,   0,   0,   0,   0,   0,
)
_PST_PAWN_EG = (
     14,  22,  32,  44,  48,  44,  32,  22,  14,
     36,  64, 100, 142, 158, 142, 100,  64,  36,
     34,  62, 104, 150, 168, 150, 104,  62,  34,
     26,  52,  86, 120, 134, 120,  86,  52,  26,
     18,  36,  60,  82,  92,  82,  60,  36,  18,
      2,   0,  12,   0,  20,   0,  12,   0,   2,
     -2,   0,   4,   0,  10,   0,   4,   0,  -2,
      0,   0,   0,   0,   0,   0,   0,   0,   0,
      0,   0,   0,   0,   0,   0,   0,   0,   0,
      0,   0,   0,   0,   0,   0,   0,   0,   0,
)

_RAW_MG = (
    None,
    _PST_KING_MG,
    _PST_ADV_MG,
    _PST_ELE_MG,
    _PST_HORSE_MG,
    _PST_ROOK_MG,
    _PST_CANNON_MG,
    _PST_PAWN_MG,
)
_RAW_EG = (
    None,
    _PST_KING_EG,
    _PST_ADV_EG,
    _PST_ELE_EG,
    _PST_HORSE_EG,
    _PST_ROOK_EG,
    _PST_CANNON_EG,
    _PST_PAWN_EG,
)


def _build_pst_tables() -> tuple[tuple[tuple[int, ...], ...], tuple[tuple[int, ...], ...]]:
    zeros = (0,) * 90
    mg_tables: list[tuple[int, ...]] = [zeros] * 15
    eg_tables: list[tuple[int, ...]] = [zeros] * 15
    for pt in range(1, 8):
        raw_m = _RAW_MG[pt]
        raw_e = _RAW_EG[pt]
        base_m = _BASE_MG[pt]
        base_e = _BASE_EG[pt]
        assert raw_m is not None and raw_e is not None
        red_m = tuple(base_m + raw_m[sq] for sq in range(90))
        red_e = tuple(base_e + raw_e[sq] for sq in range(90))
        # Black mirrors vertically: (9 - row) * 9 + col, negated for Red perspective
        blk_m = tuple(-(base_m + raw_m[(9 - (sq // 9)) * 9 + (sq % 9)]) for sq in range(90))
        blk_e = tuple(-(base_e + raw_e[(9 - (sq // 9)) * 9 + (sq % 9)]) for sq in range(90))
        mg_tables[pt] = red_m
        eg_tables[pt] = red_e
        mg_tables[15 - pt] = blk_m  # Python index -pt
        eg_tables[15 - pt] = blk_e
    return tuple(mg_tables), tuple(eg_tables)


PST_MG, PST_EG = _build_pst_tables()

# Precomputed square -> col and row lookups
SQ_COL = tuple(sq % 9 for sq in range(90))
SQ_ROW = tuple(sq // 9 for sq in range(90))


def evaluate(board: StandardBoard) -> int:
    """Fast tapered evaluation from board.side_to_move's perspective (centipawns)."""
    squares = board.squares
    pst_mg = PST_MG
    pst_eg = PST_EG
    phase_w = PHASE_WEIGHT

    rk_sq = board.king_sq[RED]
    bk_sq = board.king_sq[BLACK]
    rk_col = rk_sq % 9
    bk_col = bk_sq % 9

    mg = 0
    eg = 0
    phase = 0

    r_adv = 0
    b_adv = 0
    r_ele = 0
    b_ele = 0
    r_atk = 0
    b_atk = 0
    r_can = 0
    b_can = 0
    r_hrs = 0
    b_hrs = 0
    total_pieces = 0

    for sq in range(90):
        p = squares[sq]
        if p == 0:
            continue
        total_pieces += 1
        mg += pst_mg[p][sq]
        eg += pst_eg[p][sq]
        phase += phase_w[p]

        if p > 0:
            if p == R_ROOK:
                r_atk += 1
                if (sq % 9) == bk_col:
                    # Check if Rook eyes Black King with <= 1 blocker
                    blockers = 0
                    s = bk_sq + 9
                    while s < sq:
                        if squares[s] != 0:
                            blockers += 1
                            if blockers > 1:
                                break
                        s += 9
                    if blockers == 0:
                        mg += 22
                        eg += 18
                    elif blockers == 1:
                        mg += 10
                        eg += 8
            elif p == R_CANNON:
                r_atk += 1
                r_can += 1
                if (sq % 9) == bk_col and sq > bk_sq:
                    # Central / Hollow cannon check
                    blockers = 0
                    s = bk_sq + 9
                    while s < sq:
                        if squares[s] != 0:
                            blockers += 1
                            if blockers > 2:
                                break
                        s += 9
                    if blockers == 0:
                        mg += 78
                        eg += 52
                    elif blockers == 1:
                        mg += 24
                        eg += 14
            elif p == R_HORSE:
                r_atk += 1
                r_hrs += 1
                if sq >= 18 and squares[sq - 9] != 0:
                    mg -= 8
                    eg -= 6
            elif p == R_PAWN:
                r_atk += 1
                if sq < 45:
                    phase += 1
            elif p == R_ADVISOR:
                r_adv += 1
            elif p == R_ELEPHANT:
                r_ele += 1
        else:
            if p == B_ROOK:
                b_atk += 1
                if (sq % 9) == rk_col:
                    blockers = 0
                    s = sq + 9
                    while s < rk_sq:
                        if squares[s] != 0:
                            blockers += 1
                            if blockers > 1:
                                break
                        s += 9
                    if blockers == 0:
                        mg -= 22
                        eg -= 18
                    elif blockers == 1:
                        mg -= 10
                        eg -= 8
            elif p == B_CANNON:
                b_atk += 1
                b_can += 1
                if (sq % 9) == rk_col and sq < rk_sq:
                    blockers = 0
                    s = sq + 9
                    while s < rk_sq:
                        if squares[s] != 0:
                            blockers += 1
                            if blockers > 2:
                                break
                        s += 9
                    if blockers == 0:
                        mg -= 78
                        eg -= 52
                    elif blockers == 1:
                        mg -= 24
                        eg -= 14
            elif p == B_HORSE:
                b_atk += 1
                b_hrs += 1
                if sq <= 71 and squares[sq + 9] != 0:
                    mg += 8
                    eg += 6
            elif p == B_PAWN:
                b_atk += 1
                if sq >= 45:
                    phase += 1
            elif p == B_ADVISOR:
                b_adv += 1
            elif p == B_ELEPHANT:
                b_ele += 1

    # Insufficient attacking material on both sides -> immediate draw
    if r_atk == 0 and b_atk == 0:
        return 0

    # Defense structure synergy (士象全 / 缺双士)
    if r_adv == 2 and r_ele == 2:
        mg += 26
        eg += 20
    elif r_adv == 0 and b_atk >= 2:
        mg -= 48
        eg -= 36

    if b_adv == 2 and b_ele == 2:
        mg -= 26
        eg -= 20
    elif b_adv == 0 and r_atk >= 2:
        mg += 48
        eg += 36

    # Cannon likes crowded boards (screens), Horse likes open boards
    crowd = total_pieces - 16
    if r_can != b_can:
        adj_c = (r_can - b_can) * crowd * 3
        mg += adj_c
        eg += adj_c // 2
    if r_hrs != b_hrs:
        adj_h = (r_hrs - b_hrs) * (-crowd) * 2
        mg += adj_h
        eg += adj_h

    # Blend midgame & endgame
    if phase > 24:
        phase = 24
    score = (mg * phase + eg * (24 - phase)) // 24

    # Drawish damping when one side has zero attackers and defender has solid guard
    if r_atk == 0 and score < 0 and r_adv + r_ele >= 3 and b_atk == 1:
        score //= 2
    elif b_atk == 0 and score > 0 and b_adv + b_ele >= 3 and r_atk == 1:
        score //= 2

    if board.side_to_move == RED:
        return score + 12
    return -score + 12


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._tt_key: list[int] = [0] * TT_SIZE
        self._tt_depth: list[int] = [0] * TT_SIZE
        self._tt_flag: list[int] = [0] * TT_SIZE
        self._tt_score: list[int] = [0] * TT_SIZE
        self._tt_move: list[int] = [0] * TT_SIZE
        self._tt_age: list[int] = [0] * TT_SIZE
        self._age: int = 0

        self._killers1: list[int] = [0] * MAX_PLY
        self._killers2: list[int] = [0] * MAX_PLY
        self._history_r: list[int] = [0] * 8100
        self._history_b: list[int] = [0] * 8100
        self._counter: dict[int, int] = {}

        # Per-search state
        self._nodes: int = 0
        self._stop: bool = False
        self._hard_deadline: float = 0.0
        self._rep_counts: dict[int, int] = {}
        self._check_stack: list[bool] = [False] * (MAX_PLY + 8)
        self._root_depth: int = 1

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._tt_key = [0] * TT_SIZE
        self._tt_depth = [0] * TT_SIZE
        self._tt_flag = [0] * TT_SIZE
        self._tt_score = [0] * TT_SIZE
        self._tt_move = [0] * TT_SIZE
        self._tt_age = [0] * TT_SIZE
        self._age = 0
        self._killers1 = [0] * MAX_PLY
        self._killers2 = [0] * MAX_PLY
        self._history_r = [0] * 8100
        self._history_b = [0] * 8100
        self._counter.clear()

    def _decay_heuristics(self) -> None:
        hr = self._history_r
        hb = self._history_b
        for i in range(8100):
            if hr[i]:
                hr[i] >>= 1
            if hb[i]:
                hb[i] >>= 1
        k1 = self._killers1
        k2 = self._killers2
        for i in range(MAX_PLY):
            k1[i] = 0
            k2[i] = 0

    def _tt_store(self, key: int, depth: int, flag: int, score: int, move: int, ply: int) -> None:
        idx = key & TT_MASK
        age = self._age
        if (
            self._tt_key[idx] != key
            or self._tt_age[idx] != age
            or depth >= self._tt_depth[idx] - 1
            or flag == TT_EXACT
        ):
            if score > MATE_THRESHOLD:
                adj_score = score + ply
            elif score < -MATE_THRESHOLD:
                adj_score = score - ply
            else:
                adj_score = score
            self._tt_key[idx] = key
            self._tt_depth[idx] = depth
            self._tt_flag[idx] = flag
            self._tt_score[idx] = adj_score
            self._tt_move[idx] = move
            self._tt_age[idx] = age

    def _extract_pv(self, board: StandardBoard, first_move: int, max_len: int = 10) -> list[str]:
        pv: list[str] = []
        tokens = []
        seen: set[int] = set()
        mv = first_move
        for _ in range(max_len):
            if mv == 0 or not board.is_legal_move(mv):
                break
            pv.append(move_to_ucci(mv))
            tokens.append(board.make_move(mv))
            h = board.zobrist_hash
            if h in seen:
                break
            seen.add(h)
            idx = h & TT_MASK
            if self._tt_key[idx] == h:
                mv = self._tt_move[idx]
            else:
                break
        while tokens:
            board.undo_move(tokens.pop())
        return pv

    def _qsearch(self, board: StandardBoard, alpha: int, beta: int, ply: int, qply: int) -> int:
        self._nodes += 1
        if (self._nodes & 511) == 0:
            if time.monotonic() >= self._hard_deadline:
                self._stop = True
                return 0

        if board.no_capture_plies >= 120:
            return 0

        side = board.side_to_move
        in_check = board.is_in_check(side)

        if ply >= MAX_PLY - 1:
            return evaluate(board)

        if not in_check:
            stand_pat = evaluate(board)
            if stand_pat >= beta:
                return beta
            if stand_pat > alpha:
                alpha = stand_pat
            # Big delta pruning: even capturing a Rook cannot raise alpha
            if stand_pat + 1150 < alpha:
                return alpha
            if qply >= 8:
                return stand_pat

            captures = board.generate_capture_moves()
            if not captures:
                return stand_pat

            squares = board.squares
            pval = PIECE_VAL
            scored: list[int] = []
            for mv in captures:
                vic = squares[mv >> 7]
                att = squares[mv & 0x7F]
                # Per-move delta pruning
                if stand_pat + pval[vic] + 190 < alpha:
                    continue
                sc = (pval[vic] << 4) - (pval[att] >> 3) + 2000
                scored.append((sc << 14) | mv)

            if len(scored) > 1:
                scored.sort(reverse=True)

            for packed in scored:
                mv = packed & 0x3FFF
                tok = board.make_move(mv)
                score = -self._qsearch(board, -beta, -alpha, ply + 1, qply + 1)
                board.undo_move(tok)
                if self._stop:
                    return 0
                if score >= beta:
                    return beta
                if score > alpha:
                    alpha = score
            return alpha

        # In check during qsearch: must generate all evasions to detect checkmate
        if qply >= 6:
            # Still verify at least one legal move exists
            moves = board.generate_pseudo_legal_moves()
            for mv in moves:
                tok = board.make_move(mv)
                illegal = board.is_in_check(side)
                board.undo_move(tok)
                if not illegal:
                    return evaluate(board)
            return -MATE_SCORE + ply

        moves = board.generate_pseudo_legal_moves()
        squares = board.squares
        pval = PIECE_VAL
        scored = []
        for mv in moves:
            vic = squares[mv >> 7]
            if vic != 0:
                att = squares[mv & 0x7F]
                sc = 100000 + (pval[vic] << 4) - (pval[att] >> 3)
            else:
                sc = 1000
            scored.append((sc << 14) | mv)

        if len(scored) > 1:
            scored.sort(reverse=True)

        legal_count = 0
        for packed in scored:
            mv = packed & 0x3FFF
            tok = board.make_move(mv)
            if board.is_in_check(side):
                board.undo_move(tok)
                continue
            legal_count += 1
            score = -self._qsearch(board, -beta, -alpha, ply + 1, qply + 1)
            board.undo_move(tok)
            if self._stop:
                return 0
            if score >= beta:
                return beta
            if score > alpha:
                alpha = score

        if legal_count == 0:
            return -MATE_SCORE + ply
        return alpha

    def _negamax(
        self,
        board: StandardBoard,
        depth: int,
        alpha: int,
        beta: int,
        ply: int,
        prev_move: int,
        is_pv: bool,
    ) -> int:
        self._nodes += 1
        if (self._nodes & 511) == 0:
            if time.monotonic() >= self._hard_deadline:
                self._stop = True
                return 0

        if board.no_capture_plies >= 120:
            return 0

        side = board.side_to_move
        in_check = board.is_in_check(side)
        self._check_stack[ply] = in_check

        h = board.zobrist_hash
        rep_counts = self._rep_counts
        prev_cnt = rep_counts.get(h, 0)
        if prev_cnt >= 1:
            # Repetition detected: distinguish perpetual check vs draw
            if in_check and (ply < 2 or self._check_stack[ply - 2]):
                # Opponent is giving repeated check -> perpetual check penalty for opponent
                if prev_cnt >= 2:
                    return MATE_SCORE - 400 - ply
                return 1600
            # Non-checking repetition -> draw (slight contempt discourages passive repetition)
            return 0

        # Check extension (bounded to prevent explosion)
        if in_check and ply < self._root_depth * 2 + 4 and ply < MAX_PLY - 4:
            depth += 1

        if depth <= 0 or ply >= MAX_PLY - 1:
            return self._qsearch(board, alpha, beta, ply, 0)

        # Mate distance pruning
        mate_val = MATE_SCORE - ply
        if alpha < -mate_val:
            alpha = -mate_val
        if beta > mate_val - 1:
            beta = mate_val - 1
        if alpha >= beta:
            return alpha

        # Transposition table probe
        tt_move = 0
        idx = h & TT_MASK
        if self._tt_key[idx] == h:
            tt_move = self._tt_move[idx]
            if not is_pv and self._tt_depth[idx] >= depth:
                tt_sc = self._tt_score[idx]
                if tt_sc > MATE_THRESHOLD:
                    tt_sc -= ply
                elif tt_sc < -MATE_THRESHOLD:
                    tt_sc += ply
                flag = self._tt_flag[idx]
                if flag == TT_EXACT:
                    return tt_sc
                if flag == TT_LOWER and tt_sc >= beta:
                    return tt_sc
                if flag == TT_UPPER and tt_sc <= alpha:
                    return tt_sc

        # Static evaluation for pruning in non-PV, non-check nodes
        static_eval = -INF
        if not in_check and not is_pv:
            static_eval = evaluate(board)
            # Reverse Futility Pruning (Static Null Move)
            if depth <= 3 and beta < MATE_THRESHOLD and beta > -MATE_THRESHOLD:
                if static_eval - 125 * depth >= beta:
                    return static_eval
            # Razoring at depth 1
            if depth == 1 and static_eval + 260 <= alpha:
                return self._qsearch(board, alpha, beta, ply, 0)

        moves = board.generate_pseudo_legal_moves()
        if not moves:
            return -MATE_SCORE + ply

        # Score and order moves (packed int: (score << 14) | mv)
        squares = board.squares
        pval = PIECE_VAL
        k1 = self._killers1[ply]
        k2 = self._killers2[ply]
        cm = self._counter.get(prev_move, 0) if prev_move else 0
        hist = self._history_r if side == RED else self._history_b

        scored: list[int] = []
        for mv in moves:
            if mv == tt_move:
                sc = 1500000
            else:
                to_sq = mv >> 7
                vic = squares[to_sq]
                if vic != 0:
                    att = squares[mv & 0x7F]
                    vv = pval[vic]
                    av = pval[att]
                    if vv >= av:
                        sc = 1000000 + (vv << 4) - (av >> 3)
                    else:
                        sc = 750000 + (vv << 4) - (av >> 3)
                elif mv == k1:
                    sc = 900000
                elif mv == k2:
                    sc = 850000
                elif mv == cm:
                    sc = 800000
                else:
                    h_val = hist[(mv & 0x7F) * 90 + to_sq]
                    sc = h_val if h_val < 700000 else 700000
            scored.append((sc << 14) | mv)

        if len(scored) > 1:
            scored.sort(reverse=True)

        # Register current hash on path
        rep_counts[h] = prev_cnt + 1

        orig_alpha = alpha
        best_score = -INF
        best_move = 0
        legal_count = 0
        quiet_count = 0
        futility_ok = (
            not in_check
            and not is_pv
            and depth <= 2
            and static_eval != -INF
            and static_eval + (150 * depth + 100) <= alpha
            and alpha > -MATE_THRESHOLD
        )
        lmp_limit = 8 + 7 * depth if (not in_check and not is_pv and depth <= 2) else 999

        opp = -side

        for packed in scored:
            mv = packed & 0x3FFF
            is_capture = squares[mv >> 7] != 0

            tok = board.make_move(mv)
            if board.is_in_check(side):
                board.undo_move(tok)
                continue

            legal_count += 1
            gives_check = board.is_in_check(opp)

            if not is_capture:
                quiet_count += 1
                # Futility & Late Move Pruning for quiet non-checking moves
                if (
                    legal_count > 1
                    and not gives_check
                    and mv != k1
                    and mv != k2
                ):
                    if futility_ok or quiet_count > lmp_limit:
                        board.undo_move(tok)
                        continue

            if legal_count == 1:
                score = -self._negamax(board, depth - 1, -beta, -alpha, ply + 1, mv, is_pv)
            else:
                # Late Move Reductions (LMR)
                reduction = 0
                if (
                    depth >= 3
                    and legal_count >= 4
                    and not in_check
                    and not is_capture
                    and not gives_check
                    and mv != k1
                    and mv != k2
                ):
                    reduction = 2 if (depth >= 5 and legal_count >= 12) else 1

                if reduction > 0:
                    score = -self._negamax(
                        board, depth - 1 - reduction, -alpha - 1, -alpha, ply + 1, mv, False
                    )
                    if not self._stop and score > alpha:
                        score = -self._negamax(
                            board, depth - 1, -alpha - 1, -alpha, ply + 1, mv, False
                        )
                else:
                    score = -self._negamax(
                        board, depth - 1, -alpha - 1, -alpha, ply + 1, mv, False
                    )

                if not self._stop and score > alpha and score < beta:
                    score = -self._negamax(board, depth - 1, -beta, -alpha, ply + 1, mv, is_pv)

            board.undo_move(tok)

            if self._stop:
                break

            if score > best_score:
                best_score = score
                best_move = mv
                if score > alpha:
                    alpha = score
                    if alpha >= beta:
                        if not is_capture:
                            if mv != k1:
                                self._killers2[ply] = k1
                                self._killers1[ply] = mv
                            if prev_move:
                                self._counter[prev_move] = mv
                            h_idx = (mv & 0x7F) * 90 + (mv >> 7)
                            nv = hist[h_idx] + depth * depth * 4
                            hist[h_idx] = nv if nv < 650000 else 650000
                        break

        # Unregister current hash from path
        if prev_cnt == 0:
            del rep_counts[h]
        else:
            rep_counts[h] = prev_cnt

        if self._stop:
            return 0

        if legal_count == 0:
            return -MATE_SCORE + ply

        if best_score <= orig_alpha:
            flag = TT_UPPER
        elif best_score >= beta:
            flag = TT_LOWER
        else:
            flag = TT_EXACT

        self._tt_store(h, depth, flag, best_score, best_move, ply)
        return best_score

    def _search_root(
        self,
        board: StandardBoard,
        legal_moves: list[int],
        depth: int,
        alpha: int,
        beta: int,
        prev_best: int,
    ) -> tuple[int, int, bool]:
        """Search root moves with PVS. Returns (best_move, best_score, completed)."""
        squares = board.squares
        pval = PIECE_VAL
        side = board.side_to_move
        hist = self._history_r if side == RED else self._history_b

        scored: list[int] = []
        for mv in legal_moves:
            if mv == prev_best:
                sc = 2000000
            else:
                to_sq = mv >> 7
                vic = squares[to_sq]
                if vic != 0:
                    att = squares[mv & 0x7F]
                    sc = 1000000 + (pval[vic] << 4) - (pval[att] >> 3)
                else:
                    sc = hist[(mv & 0x7F) * 90 + to_sq]
            scored.append((sc << 14) | mv)

        if len(scored) > 1:
            scored.sort(reverse=True)

        best_move = prev_best if prev_best else (scored[0] & 0x3FFF)
        best_score = -INF
        orig_alpha = alpha
        first_done = False

        for i, packed in enumerate(scored):
            mv = packed & 0x3FFF
            tok = board.make_move(mv)
            if i == 0:
                score = -self._negamax(board, depth - 1, -beta, -alpha, 1, mv, True)
            else:
                score = -self._negamax(board, depth - 1, -alpha - 1, -alpha, 1, mv, False)
                if not self._stop and score > alpha and score < beta:
                    score = -self._negamax(board, depth - 1, -beta, -alpha, 1, mv, True)
            board.undo_move(tok)

            if self._stop:
                return (best_move if first_done else prev_best), best_score, False

            first_done = True
            if score > best_score:
                best_score = score
                best_move = mv
                if score > alpha:
                    alpha = score
                    if alpha >= beta:
                        break

        flag = TT_EXACT
        if best_score <= orig_alpha:
            flag = TT_UPPER
        elif best_score >= beta:
            flag = TT_LOWER
        self._tt_store(board.zobrist_hash, depth, flag, best_score, best_move, 0)
        return best_move, best_score, True

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        now = time.monotonic()
        legal_moves = list(observation.legal_moves)
        if len(legal_moves) == 1:
            mv = legal_moves[0]
            return DecisionResult(
                move=mv,
                search_depth=0,
                nodes_searched=1,
                eval_cp=None,
                pv=[move_to_ucci(mv)],
            )

        remaining = deadline_monotonic - now
        # Reserve safety margin so we never overrun deadline_monotonic
        safety = 0.010 if remaining > 0.030 else max(0.004, remaining * 0.25)
        self._hard_deadline = deadline_monotonic - safety
        soft_deadline = now + max(0.004, (remaining - safety) * 0.72)

        board = board_from_observation(observation)
        self._age += 1
        self._decay_heuristics()
        self._nodes = 0
        self._stop = False

        # Initialize repetition counts from observation history
        rep_counts = position_count_map(observation)
        root_hash = board.zobrist_hash
        if root_hash not in rep_counts:
            rep_counts[root_hash] = 1
        self._rep_counts = rep_counts
        self._check_stack[0] = observation.in_check

        # Seed best move from TT if available and legal
        best_move = legal_moves[0]
        idx = root_hash & TT_MASK
        if self._tt_key[idx] == root_hash:
            tt_mv = self._tt_move[idx]
            if tt_mv in observation.legal_moves:
                best_move = tt_mv

        best_score = 0
        completed_depth = 0

        # Iterative deepening with aspiration windows
        for depth in range(1, MAX_DEPTH + 1):
            if depth > 1 and time.monotonic() >= soft_deadline:
                break
            self._root_depth = depth

            if depth >= 4 and abs(best_score) < MATE_THRESHOLD:
                delta = 45
                alpha = best_score - delta
                beta = best_score + delta
            else:
                delta = INF
                alpha = -INF
                beta = INF

            while True:
                mv, sc, completed = self._search_root(
                    board, legal_moves, depth, alpha, beta, best_move
                )
                if not completed:
                    # Keep partial improvement only if depth 1 or PV finished
                    if mv and mv in observation.legal_moves and sc > best_score and depth == 1:
                        best_move = mv
                        best_score = sc
                    break

                if sc <= alpha and alpha > -INF:
                    delta *= 2
                    alpha = max(-INF, sc - delta)
                    if time.monotonic() >= self._hard_deadline:
                        best_move = mv
                        best_score = sc
                        completed_depth = depth
                        self._stop = True
                        break
                    continue
                if sc >= beta and beta < INF:
                    delta *= 2
                    beta = min(INF, sc + delta)
                    best_move = mv
                    best_score = sc
                    if time.monotonic() >= self._hard_deadline:
                        completed_depth = depth
                        self._stop = True
                        break
                    continue

                best_move = mv
                best_score = sc
                completed_depth = depth
                break

            if self._stop:
                break
            # Stop early if a forced mate is proven
            if depth >= 3 and abs(best_score) >= MATE_THRESHOLD:
                break

        # Final safety guard: ensure chosen move is strictly legal
        if best_move not in observation.legal_moves:
            best_move = legal_moves[0]

        eval_cp = best_score if observation.side_to_move == RED else -best_score
        pv = self._extract_pv(board, best_move, max_len=10)

        return DecisionResult(
            move=best_move,
            search_depth=completed_depth,
            nodes_searched=self._nodes,
            eval_cp=eval_cp,
            pv=pv,
        )
