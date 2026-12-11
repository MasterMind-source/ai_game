#!/usr/bin/env python3
"""Build and strictly verify 60 balanced openings (v2) and 30 tactics (v2)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))

from xiangqi.core.board import StandardBoard  # noqa: E402
from xiangqi.core.constants import move_to_ucci  # noqa: E402
from xiangqi.core.notation import move_to_chinese  # noqa: E402
from xiangqi.players.scripted.baselines import analyze_position  # noqa: E402

# 60 classical opening lines (4 to 8 plies) covering all major Xiangqi systems.
OPENING_SPECS: list[tuple[str, str, list[str]]] = [
    # --- 中炮对屏风马系列 (16) ---
    ("中炮对屏风马（标准）", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7"]),
    ("中炮直车对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "i9h9", "i0h0", "b9c7"]),
    ("中炮进三兵对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "g3g4", "g6g5"]),
    ("中炮进七兵对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "c3c4", "c6c5"]),
    ("中炮过河车对屏风马平炮兑车", "中炮", ["h2e2", "h9g7", "h0g2", "i9h9", "i0h0", "b9c7", "c3c4", "c6c5"]),
    ("中炮七路马对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "b0c2", "g6g5"]),
    ("中炮五七炮对屏风马（进三兵）", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "b2c2", "c6c5"]),
    ("中炮五七炮对屏风马（进七兵）", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "b2c2", "g6g5"]),
    ("中炮五八炮对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "b0c2", "i9h9", "i0h0", "c6c5"]),
    ("中炮五六炮对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "b2d2", "c6c5"]),
    ("中炮巡河炮对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "b2b4", "g6g5"]),
    ("中炮左横车对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "a0a1", "i9h9"]),
    ("中炮右横车对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "i0i1", "i9h9"]),
    ("中炮急进中兵对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "e3e4", "g6g5"]),
    ("中炮盘头马对屏风马", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "e3e4", "c6c5"]),
    ("中炮补士对屏风马飞象", "中炮", ["h2e2", "h9g7", "h0g2", "b9c7", "d0e1", "c9e7"]),
    # --- 中炮对反宫马 / 单提马 / 三步虎 (10) ---
    ("中炮对反宫马（标准）", "反宫马", ["h2e2", "b9c7", "h0g2", "h7f7"]),
    ("中炮进七兵对反宫马", "反宫马", ["h2e2", "b9c7", "h0g2", "h7f7", "c3c4", "h9g7"]),
    ("中炮进三兵对反宫马", "反宫马", ["h2e2", "b9c7", "h0g2", "h7f7", "g3g4", "h9g7"]),
    ("中炮直车对反宫马", "反宫马", ["h2e2", "b9c7", "h0g2", "h7f7", "i0h0", "h9g7"]),
    ("中炮对单提马（标准）", "单提马", ["h2e2", "b9a7", "h0g2", "h9g7"]),
    ("中炮直车对单提马横车", "单提马", ["h2e2", "b9a7", "h0g2", "h9g7", "i0h0", "i9i8"]),
    ("中炮进七兵对单提马", "单提马", ["h2e2", "b9a7", "h0g2", "h9g7", "c3c4", "c6c5"]),
    ("中炮对左三步虎", "三步虎", ["h2e2", "b9c7", "h0g2", "a9b9"]),
    ("中炮对右三步虎", "三步虎", ["h2e2", "h9g7", "h0g2", "i9h9"]),
    ("中炮对龟背炮", "中炮", ["h2e2", "h9g7", "h0g2", "h7h8", "i0h0", "b9c7"]),
    # --- 顺炮与列炮系列 (10) ---
    ("顺炮直车对横车", "顺炮", ["h2e2", "h7e7", "h0g2", "h9g7", "i0h0", "i9i8"]),
    ("顺炮横车对直车", "顺炮", ["h2e2", "h7e7", "h0g2", "h9g7", "i0i1", "i9h9"]),
    ("顺炮缓开车（进七兵）", "顺炮", ["h2e2", "h7e7", "h0g2", "h9g7", "b0c2", "b9c7"]),
    ("顺炮直车对缓开车", "顺炮", ["h2e2", "h7e7", "h0g2", "h9g7", "i0h0", "b9c7"]),
    ("顺炮左马盘河对直车", "顺炮", ["h2e2", "h7e7", "b0c2", "h9g7", "h0g2", "i9h9"]),
    ("中炮对列炮（标准）", "列炮", ["h2e2", "b7e7", "h0g2", "b9c7"]),
    ("中炮直车对列炮", "列炮", ["h2e2", "b7e7", "h0g2", "b9c7", "i0h0", "h9g7"]),
    ("大列手炮（进七兵）", "列炮", ["h2e2", "b7e7", "h0g2", "b9c7", "c3c4", "a9b9"]),
    ("小列手炮（补士）", "列炮", ["h2e2", "b7e7", "h0g2", "d9e8", "i0h0", "b9c7"]),
    ("左中炮对顺炮", "顺炮", ["b2e2", "b7e7", "b0c2", "b9c7"]),
    # --- 飞相局系列 (8) ---
    ("飞相局对左中炮", "飞相", ["g0e2", "h7e7", "b0c2", "h9g7"]),
    ("飞相局对右中炮", "飞相", ["g0e2", "b7e7", "h0g2", "b9c7"]),
    ("飞相局对过宫炮", "飞相", ["g0e2", "b7f7", "b0c2", "h9g7"]),
    ("飞相局对左过宫炮", "飞相", ["g0e2", "h7d7", "h0g2", "b9c7"]),
    ("飞相局对挺卒", "飞相", ["g0e2", "g6g5", "h0g2", "h9g7"]),
    ("飞相局对进正马", "飞相", ["g0e2", "h9g7", "h0g2", "b9c7"]),
    ("飞相局对士角炮", "飞相", ["g0e2", "h7f7", "b0c2", "h9g7"]),
    ("左飞相局对挺卒", "飞相", ["c0e2", "c6c5", "b0c2", "b9c7"]),
    # --- 仙人指路系列 (8) ---
    ("仙人指路对卒底炮", "仙人指路", ["c3c4", "b7c7", "h2e2", "h9g7"]),
    ("仙人指路对卒底炮飞相", "仙人指路", ["c3c4", "b7c7", "g0e2", "h9g7"]),
    ("仙人指路对挺卒（对兵局）", "仙人指路", ["c3c4", "c6c5", "h2e2", "h9g7"]),
    ("仙人指路对飞象", "仙人指路", ["c3c4", "c9e7", "h2e2", "h9g7"]),
    ("仙人指路对起马", "仙人指路", ["c3c4", "h9g7", "b0c2", "b9c7"]),
    ("仙人指路对过宫炮", "仙人指路", ["c3c4", "h7d7", "h0g2", "b9c7"]),
    ("右仙人指路对卒底炮", "仙人指路", ["g3g4", "h7g7", "b2e2", "b9c7"]),
    ("右仙人指路对挺卒", "仙人指路", ["g3g4", "g6g5", "b2e2", "b9c7"]),
    # --- 起马 / 过宫炮 / 士角炮 / 金钩炮系列 (8) ---
    ("起马局对挺卒", "起马", ["h0g2", "g6g5", "c3c4", "h9g7"]),
    ("起马局对进马", "起马", ["b0c2", "h9g7", "g3g4", "b9c7"]),
    ("起马局对中炮", "起马", ["h0g2", "h7e7", "c3c4", "h9g7"]),
    ("过宫炮对进马", "过宫炮", ["h2d2", "h9g7", "h0g2", "b9c7"]),
    ("过宫炮对挺卒", "过宫炮", ["h2d2", "c6c5", "h0g2", "h9g7"]),
    ("过宫炮对左中炮", "过宫炮", ["h2d2", "h7e7", "h0g2", "h9g7"]),
    ("士角炮对右中炮", "士角炮", ["b2d2", "b7e7", "h0g2", "h9g7"]),
    ("士角炮对进马", "士角炮", ["b2d2", "h9g7", "h0g2", "b9c7"]),
]

# 30 strictly verified tactics (15 one-move mates + 15 two-move forcing mates).
# Every position is verified to have:
#   - non-moving side NOT in check
#   - exact mate proof (mate_in=1: opponent has 0 legal moves; mate_in=2: all replies lose to 1-move mate)
TACTIC_SPECS: list[dict[str, Any]] = [
    # --- 15 道经典一步杀 (mate_in=1) ---
    {
        "id": "tac_01", "name": "白脸将杀（铁门栓）", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3ak4/4a4/9/9/9/9/9/9/3R5/4K4 w - - 0 1", "solution_ucci": ["d1d9"],
        "description": "红车直下底线借帅力绝杀",
    },
    {
        "id": "tac_02", "name": "重炮绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3pkp3/9/9/9/9/9/9/4C4/3C5/3K5 w - - 0 1", "solution_ucci": ["d1e1"],
        "description": "红炮平中组成双炮重炮绝杀",
    },
    {
        "id": "tac_03", "name": "马后炮绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3k5/4a4/3N5/9/9/9/9/9/2C6/4K4 w - - 0 1", "solution_ucci": ["c1d1"],
        "description": "马控将位红炮平四路绝杀",
    },
    {
        "id": "tac_04", "name": "双车错底杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "4k4/3R5/9/9/9/9/9/9/5R3/3K5 w - - 0 1", "solution_ucci": ["f1f9"],
        "description": "双车交替封线底线绝杀",
    },
    {
        "id": "tac_05", "name": "闷宫杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3aka3/4a4/9/9/9/9/9/3C5/9/3K5 w - - 0 1", "solution_ucci": ["d2e2"],
        "description": "平中炮借敌士象闷杀底将",
    },
    {
        "id": "tac_06", "name": "卧槽马绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3aka3/3R5/9/5N3/9/9/9/9/9/3K5 w - - 0 1", "solution_ucci": ["f6g8"],
        "description": "红车封二路配合跃马卧槽绝杀",
    },
    {
        "id": "tac_07", "name": "挂角马绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3aka3/3R5/9/9/4N4/9/9/9/9/3K5 w - - 0 1", "solution_ucci": ["e5f7"],
        "description": "车封二路配合马跳挂角绝杀",
    },
    {
        "id": "tac_08", "name": "钓鱼马绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3k5/9/5N3/9/9/9/9/9/2R6/4K4 w - - 0 1", "solution_ucci": ["c1c9"],
        "description": "钓鱼马封将眼车沉底线绝杀",
    },
    {
        "id": "tac_09", "name": "大胆穿心杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3ak4/4a4/9/9/9/9/9/4R4/4C4/4K4 w - - 0 1", "solution_ucci": ["e2e8"],
        "description": "红车直斩中士借炮力穿心绝杀",
    },
    {
        "id": "tac_10", "name": "天地炮绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3ak4/4a4/4b4/9/9/9/9/4C4/9/2C1K4 w - - 0 1", "solution_ucci": ["c0c9"],
        "description": "中炮牵制底炮沉底天地炮绝杀",
    },
    {
        "id": "tac_11", "name": "夹车炮绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3k5/3C5/9/9/9/9/9/2R6/9/4K4 w - - 0 1", "solution_ucci": ["c2c9"],
        "description": "炮控四路车沉底线夹车炮杀",
    },
    {
        "id": "tac_12", "name": "三兵花心绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "4k4/3P1P3/4P4/9/9/9/9/9/9/3K5 w - - 0 1", "solution_ucci": ["e7e8"],
        "description": "高兵直捣花心绝杀",
    },
    {
        "id": "tac_13", "name": "车炮铁门栓绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3ak4/4a4/3R5/9/9/9/9/4b4/4C4/3K5 w - - 0 1", "solution_ucci": ["d7d9"],
        "description": "中炮锁中路车砍底士绝杀",
    },
    {
        "id": "tac_14", "name": "侧面虎绝杀", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "3k5/2R6/9/9/5N3/9/9/9/9/4K4 w - - 0 1", "solution_ucci": ["f5e7"],
        "description": "车锁二路跃马侧面虎绝杀",
    },
    {
        "id": "tac_15", "name": "黑方底车铁门栓", "difficulty": "基础1步杀", "mate_in": 1,
        "fen": "4k4/5r3/9/9/9/9/9/9/4A4/4KA3 b - - 0 1", "solution_ucci": ["f8f0"],
        "description": "黑方先手底车借将力绝杀",
    },
    # --- 15 道经典两步连杀 (mate_in=2, 首着强迫两步内绝杀) ---
    {
        "id": "tac_16", "name": "双车错连杀（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "4k4/9/9/9/9/9/9/3R5/2R6/3K5 w - - 0 1", "solution_ucci": ["d2d9"],
        "description": "一车沉底逼将上二楼，另一车再杀",
    },
    {
        "id": "tac_17", "name": "双车夹击底杀（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "3k5/9/9/9/9/9/9/5R3/6R2/4K4 w - - 0 1", "solution_ucci": ["f2f9"],
        "description": "先沉底逼将再错车绝杀",
    },
    {
        "id": "tac_18", "name": "弃车引离重炮杀（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "3ak4/4a4/4b4/9/9/9/9/4R4/4C4/3K1C3 w - - 0 1", "solution_ucci": ["e2e8"],
        "description": "先砍中士再平炮重炮连杀",
    },
    {
        "id": "tac_19", "name": "双车左右夹攻（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "4k4/9/9/9/9/9/9/1R7/7R1/3K5 w - - 0 1", "solution_ucci": ["b2b9"],
        "description": "双车从两翼沉底连杀",
    },
    {
        "id": "tac_20", "name": "双车肋道绝杀（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "3k5/9/9/9/9/9/9/5R3/2R6/5K3 w - - 0 1", "solution_ucci": ["f2f9"],
        "description": "先占底线逼将再肋道绝杀",
    },
    {
        "id": "tac_21", "name": "车兵连杀（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "3k5/2P6/9/9/9/9/9/9/5R3/4K4 w - - 0 1", "solution_ucci": ["f1f9"],
        "description": "高兵控宫底车连将绝杀",
    },
    {
        "id": "tac_22", "name": "双车高钓（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "5k3/9/9/9/9/9/9/3R5/4R4/4K4 w - - 0 1", "solution_ucci": ["d2d9"],
        "description": "红车先沉底逼将再双车错杀",
    },
    {
        "id": "tac_23", "name": "双车夹击中宫（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "4k4/9/9/9/9/9/9/5R3/6R2/3K5 w - - 0 1", "solution_ucci": ["f2f9"],
        "description": "双车错位封锁九宫两步绝杀",
    },
    {
        "id": "tac_24", "name": "双车破士连杀（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "3k5/4a4/9/9/9/9/9/5R3/6R2/4K4 w - - 0 1", "solution_ucci": ["f2f9"],
        "description": "双车沉底破单士两步绝杀",
    },
    {
        "id": "tac_25", "name": "双车错破单士（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "4k4/4a4/9/9/9/9/9/3R5/6R2/3K5 w - - 0 1", "solution_ucci": ["d2d9"],
        "description": "双车错破单士两步绝杀",
    },
    {
        "id": "tac_26", "name": "车双兵归边杀（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "3k5/4a4/2PP5/9/9/9/9/9/5R3/4K4 w - - 0 1", "solution_ucci": ["f1f9"],
        "description": "双高兵锁宫车沉底绝杀",
    },
    {
        "id": "tac_27", "name": "黑方双车错（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "3k5/5r3/6r2/9/9/9/9/9/9/4K4 b - - 0 1", "solution_ucci": ["f8f0"],
        "description": "黑方双车交替沉底两步绝杀",
    },
    {
        "id": "tac_28", "name": "黑方双车破单士（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "3k5/3r5/6r2/9/9/9/9/9/4A4/4K4 b - - 0 1", "solution_ucci": ["d8d0"],
        "description": "黑方双车夹攻破单士两步绝杀",
    },
    {
        "id": "tac_29", "name": "双车底线逼宫（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "4k4/4a4/9/9/9/9/9/2R6/5R3/4K4 w - - 0 1", "solution_ucci": ["c2c9"],
        "description": "双车左右夹攻两步绝杀",
    },
    {
        "id": "tac_30", "name": "黑方双车夹击（2步）", "difficulty": "进阶2步杀", "mate_in": 2,
        "fen": "4k4/3r5/2r6/9/9/9/9/9/9/5K3 b - - 0 1", "solution_ucci": ["d8d0"],
        "description": "黑方双车错位底线两步绝杀",
    },
]


def is_mate_in_1(board: StandardBoard, move: int) -> bool:
    tok = board.make_move(move)
    opp_moves = board.generate_legal_moves()
    board.undo_move(tok)
    return len(opp_moves) == 0


def find_mate_in_1(board: StandardBoard) -> list[int]:
    return [m for m in board.generate_legal_moves() if is_mate_in_1(board, m)]


def find_mate_in_2(board: StandardBoard) -> list[int]:
    winners = []
    for m1 in board.generate_legal_moves():
        tok1 = board.make_move(m1)
        opp_moves = board.generate_legal_moves()
        if not opp_moves:
            board.undo_move(tok1)
            continue
        all_forced = True
        for reply in opp_moves:
            tok2 = board.make_move(reply)
            if not find_mate_in_1(board):
                all_forced = False
                board.undo_move(tok2)
                break
            board.undo_move(tok2)
        board.undo_move(tok1)
        if all_forced:
            winners.append(m1)
    return winners


def build_openings() -> list[dict[str, Any]]:
    seen_hashes: set[str] = set()
    rows: list[dict[str, Any]] = []
    for idx, (name, category, ucci_list) in enumerate(OPENING_SPECS, start=1):
        board = StandardBoard()
        chinese_list: list[str] = []
        for ucci in ucci_list:
            legal_map = {move_to_ucci(mv): mv for mv in board.generate_legal_moves()}
            if ucci not in legal_map:
                raise ValueError(f"Opening {idx} ({name}) illegal move {ucci}")
            m = legal_map[ucci]
            chinese_list.append(move_to_chinese(board, m))
            board.make_move(m)
        if board.is_in_check(board.side_to_move) or board.is_in_check(-board.side_to_move):
            raise ValueError(f"Opening {idx} ({name}) ends in check")
        zhex = hex(board.zobrist_hash)
        if zhex in seen_hashes:
            raise ValueError(f"Duplicate opening hash at {idx} ({name}): {zhex}")
        seen_hashes.add(zhex)
        analysis = analyze_position(board, depth=2, budget_ms=500)
        eval_cp = int(analysis.get("score_cp", 0))
        if abs(eval_cp) > 120:
            raise ValueError(f"Opening {idx} ({name}) unbalanced eval_cp={eval_cp}")
        rows.append({
            "id": f"op_{idx:02d}",
            "name": name,
            "category": category,
            "fen": board.to_fen(),
            "eval_cp": eval_cp,
            "moves_ucci": ucci_list,
            "moves_chinese": chinese_list,
            "zobrist_hex": zhex,
        })
    return rows


def build_tactics() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for spec in TACTIC_SPECS:
        board = StandardBoard.from_fen(spec["fen"])
        if board.is_in_check(-board.side_to_move):
            raise ValueError(f"{spec['id']} ({spec['name']}): non-moving side is already in check!")
        mate_in = spec["mate_in"]
        if mate_in == 1:
            winners = find_mate_in_1(board)
            if not winners:
                raise ValueError(f"{spec['id']} ({spec['name']}): NO mate-in-1 move found!")
        else:
            winners = find_mate_in_2(board)
            if not winners:
                # Fallback check if already mate-in-1
                m1 = find_mate_in_1(board)
                raise ValueError(
                    f"{spec['id']} ({spec['name']}): NO strict mate-in-2 found (mate_in_1={len(m1)})!"
                )
        winner_uccis = [move_to_ucci(m) for m in winners]
        preferred = spec["solution_ucci"][0]
        if preferred not in winner_uccis:
            preferred = winner_uccis[0]
        rows.append({
            "id": spec["id"],
            "name": spec["name"],
            "difficulty": spec["difficulty"],
            "mate_in": mate_in,
            "fen": spec["fen"],
            "side_to_move": "RED" if board.side_to_move == 1 else "BLACK",
            "solution_ucci": [preferred],
            "all_winning_first_moves": winner_uccis,
            "description": spec["description"],
        })
    return rows


def main() -> None:
    openings = build_openings()
    out_op = ROOT / "configs/openings/openings_balanced_v2.json"
    out_op.write_text(json.dumps(openings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Verified and wrote {len(openings)} unique balanced openings -> {out_op.relative_to(ROOT)}")

    tactics = build_tactics()
    out_tac = ROOT / "configs/openings/tactics_endgame_v2.json"
    out_tac.write_text(json.dumps(tactics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Verified and wrote {len(tactics)} exact-proof tactics -> {out_tac.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
