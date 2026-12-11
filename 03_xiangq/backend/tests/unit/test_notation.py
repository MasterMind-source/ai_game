from __future__ import annotations

from xiangqi.core.board import StandardBoard, ucci_to_move
from xiangqi.core.notation import move_to_chinese


def test_standard_opening_chinese_notation() -> None:
    b = StandardBoard()
    assert move_to_chinese(b, ucci_to_move("h2e2")) == "炮二平五"
    b.make_move(ucci_to_move("h2e2"))
    assert move_to_chinese(b, ucci_to_move("h9g7")) == "马8进7"
    b.make_move(ucci_to_move("h9g7"))
    assert move_to_chinese(b, ucci_to_move("h0g2")) == "马二进三"
    b.make_move(ucci_to_move("h0g2"))
    assert move_to_chinese(b, ucci_to_move("i9h9")) == "车9平8"


def test_same_file_disambiguation_2_3_4_pieces() -> None:
    # Two Red horses on file 7 (col 2): (6,2)=c3 front, (8,2)=c1 back
    b2 = StandardBoard.from_fen("4k4/9/9/9/9/9/2N6/9/2N6/4K4 w - - 0 1")
    assert move_to_chinese(b2, ucci_to_move("c3d5")) == "前马进六"
    assert move_to_chinese(b2, ucci_to_move("c1d3")) == "后马进六"

    # Three Red pawns on file 5 (col 4): e7, e6, e5
    b3 = StandardBoard.from_fen("4k4/9/4P4/4P4/4P4/9/9/9/9/4K4 w - - 0 1")
    assert move_to_chinese(b3, ucci_to_move("e7e8")) == "前兵进一"
    assert move_to_chinese(b3, ucci_to_move("e6d6")) == "中兵平六"
    assert move_to_chinese(b3, ucci_to_move("e5f5")) == "后兵平四"

    # Four Red pawns on file 5 (col 4): e8, e7, e6, e5
    b4 = StandardBoard.from_fen("4k4/4P4/4P4/4P4/4P4/9/9/9/9/4K4 w - - 0 1")
    assert move_to_chinese(b4, ucci_to_move("e8d8")) == "一兵平六"
    assert move_to_chinese(b4, ucci_to_move("e7d7")) == "二兵平六"
    assert move_to_chinese(b4, ucci_to_move("e6d6")) == "三兵平六"
    assert move_to_chinese(b4, ucci_to_move("e5d5")) == "四兵平六"
