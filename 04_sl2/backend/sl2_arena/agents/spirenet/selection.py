"""Adapt virtual card choices to one native selection submission."""

import struct

import numpy as np

from . import SpireDecision
from .spire.proto import fnv1a32, parse_frame
from .spire.schema import (
    CARD_KEY_COLS,
    VAR_KEY_COLS,
    DIR_OFFSET,
    DIR_STRIDE,
    GLOBAL_OFFSET,
    ActionCol,
    CardCol,
    G,
    H,
    Kind,
    SelFlag,
    Table,
    Verb,
    WORD,
)


class VirtualSelection:
    def __init__(self, frame, rows, scope):
        self.frame = frame
        self.scope = scope
        self.is_card_select = frame.gvals[G.KIND] == Kind.CARD_SELECT
        self.rows = rows
        self.indices = []
        self.available = {
            candidate["index"]: candidate for candidate in scope["candidates"]
        }
        self.picked_by_card = {}
        if self.is_card_select and not scope.get("ordered"):
            self.rows = self._group_equivalent_cards(rows)
        if self.is_card_select and (
            (frame.gvals[G.SEL_MIN], frame.gvals[G.SEL_MAX])
            != (scope["min"], scope["max"])
            or frame.gvals[G.SEL_COUNT] != 0
        ):
            raise ValueError("SpireNet 选牌帧与原生候选范围不一致")

    def _group_equivalent_cards(self, rows):
        """Group unordered choice rows by encoded public card content."""
        cards = self.frame.table(Table.CARDS)
        variables = self.frame.table(Table.VARS)
        classes = {}
        representatives = {}
        for row, entry in sorted(rows.items()):
            action = self.frame.actions[row]
            if action[ActionCol.VERB] != Verb.SELECT_CARD:
                representatives[row] = entry
                continue
            source = int(action[ActionCol.SRC_ROW])
            card = cards[source]
            start = int(card[CardCol.VAR_OFF])
            end = start + int(card[CardCol.VAR_CNT])
            card_vars = variables[start:end, list(VAR_KEY_COLS)] if end > start else ()
            # Hand choices retain their native positional semantics.
            if self.scope["screen"] == "NPlayerHand":
                representatives[row] = entry
                continue
            extras = self.frame.pub_card_row_extra
            card_extra = (
                tuple(tuple(extra[1:]) for extra in extras if extra[0] == source)
                if extras is not None
                else ()
            )
            key = (
                tuple(card[list(CARD_KEY_COLS)]),
                tuple(map(tuple, card_vars)),
                card_extra,
            )
            if key in classes:
                representative = representatives[classes[key]]
                representative["candidateIndices"] += entry["candidateIndices"]
            else:
                classes[key] = row
                representatives[row] = entry | {
                    "candidateIndices": list(entry["candidateIndices"])
                }
        return representatives

    def bundle_rows(self):
        return {
            row: entry
            for row, entry in self.rows.items()
            if (selection := entry.get("selection"))
            and selection["selectionId"] == self.scope["selectionId"]
            and (
                self.scope["cancelable"]
                if selection["mode"] == "cancel"
                else len(selection["indices"]) == 1
                and selection["indices"][0] in self.available
            )
        }

    def frame_and_rows(self):
        count = len(self.indices)
        mappings = {}
        cards = self.frame.table(Table.CARDS)
        for row, entry in self.rows.items():
            verb = self.frame.actions[row, ActionCol.VERB]
            if verb == Verb.SELECT_CARD and count < self.scope["max"]:
                native = next(
                    (
                        index
                        for index in sorted(entry.get("candidateIndices", ()))
                        if index in self.available
                    ),
                    None,
                )
                if native is not None:
                    source = int(self.frame.actions[row, ActionCol.SRC_ROW])
                    candidate = self.available[native]
                    mappings[row] = entry | {
                        "verb": Verb.SELECT_CARD,
                        "index": native,
                        "source": source,
                        "label": candidate.get("name") or candidate["id"],
                    }
            elif verb == Verb.CONFIRM_SELECTION and (
                count >= self.scope["min"] and (count or self.scope["allowEmpty"])
            ):
                mappings[row] = entry | {
                    "verb": Verb.CONFIRM_SELECTION,
                    "label": "确认",
                }
            elif verb in (Verb.CANCEL, Verb.SKIP) and (
                self.scope["cancelable"]
                or (verb == Verb.SKIP and self.scope["allowEmpty"])
            ):
                mappings[row] = entry | {
                    "verb": int(verb),
                    "label": "取消" if verb == Verb.CANCEL else "跳过",
                }

        kept = sorted(mappings)
        if not kept:
            return self.frame, {}
        # Choice rows retain their identity, including the public attributes of
        # distinct versions of the same card. The map may expose several native
        # instances for one row. Consuming one index never consumes its siblings.
        card_counts = {
            int(self.frame.actions[row, ActionCol.SRC_ROW]): len(
                entry["candidateIndices"]
            )
            for row, entry in self.rows.items()
            if "candidateIndices" in entry and len(entry["candidateIndices"]) > 1
        }
        if not count and not card_counts and len(kept) == self.frame.n_actions:
            return self.frame, {i: mappings[row] for i, row in enumerate(kept)}
        payload = _selection_payload(
            self.frame, cards, kept, count, self.picked_by_card, card_counts
        )
        return parse_frame(payload), {i: mappings[row] for i, row in enumerate(kept)}

    def choose(self, entry):
        verb = entry["verb"]
        if verb == Verb.SELECT_CARD:
            index, source = entry["index"], entry["source"]
            self.indices.append(index)
            self.available.pop(index)
            self.picked_by_card[source] = self.picked_by_card.get(source, 0) + 1
            return None
        if verb == Verb.CONFIRM_SELECTION:
            return SpireDecision(indices=tuple(self.indices))
        if verb == Verb.SKIP and self.scope["allowEmpty"]:
            return SpireDecision(indices=())
        return SpireDecision(cancel=True)


def _selection_payload(frame, cards, kept, count, picked, card_counts):
    """Update selection globals, card counts and the sorted action table."""
    payload = bytearray(frame.payload)
    words = np.frombuffer(payload, dtype="<i4")
    words[GLOBAL_OFFSET // WORD + G.SEL_COUNT] = count
    if count:
        words[GLOBAL_OFFSET // WORD + G.SEL_FLAGS] &= ~int(SelFlag.CAN_SKIP)
    card_start = frame.offsets[Table.CARDS]
    for source, copies in card_counts.items():
        words[card_start + source * cards.shape[1] + CardCol.COUNT] = copies
    for source, copies in picked.items():
        words[card_start + source * cards.shape[1] + CardCol.SEL_COUNT] = copies

    # ACTIONS is the last base table. The remaining trailers only reference
    # public entities, so changing the row count shifts their byte offsets.
    action_start = frame.offsets[Table.ACTIONS] * WORD
    action_end = action_start + frame.actions.nbytes
    actions = frame.actions[kept].tobytes()
    end = action_start + len(actions)
    delta = end - action_end
    words[H.N_ACTIONS] = len(kept)
    words[H.FRAME_BYTES] += delta
    directory = words[
        DIR_OFFSET // WORD : (DIR_OFFSET // WORD) + DIR_STRIDE * len(Table)
    ]
    for table, data in (
        (Table.CARDS, payload[card_start * WORD : card_start * WORD + cards.nbytes]),
        (Table.ACTIONS, actions),
    ):
        raw_hash = fnv1a32(data)
        directory[table * DIR_STRIDE + 4] = (
            raw_hash - (1 << 32) if raw_hash >= (1 << 31) else raw_hash
        )
    directory[Table.ACTIONS * DIR_STRIDE + 1] = len(kept)
    trailer = payload[action_end:]
    position = 0
    while position < len(trailer):
        _, rows, columns, offset, _ = struct.unpack_from("<5i", trailer, position)
        struct.pack_into("<i", trailer, position + 3 * WORD, offset + delta)
        position += (DIR_STRIDE + rows * columns) * WORD
    return bytes(payload[:action_start]) + actions + trailer
