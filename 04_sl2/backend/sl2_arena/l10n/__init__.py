"""Static Simplified Chinese descriptions when the engine has no rendered text."""

import json
import logging
import re
from collections.abc import Mapping
from pathlib import Path

from ..rpc.config import PROJECT_ROOT

_TABLES = ("cards", "relics", "potions", "powers", "monsters", "events")
_STYLE = re.compile(
    r"\[/?(?:b|i|u|s|gold|blue|red|green|purple|pink|orange|yellow|gray|white|aqua|color)(?:=[^\]]*)?\]",
    re.IGNORECASE,
)
_UNKNOWN = object()


def _split(text: str, separator: str, limit: int = -1) -> list[str]:
    """Split only outside nested expressions."""
    parts = []
    depth = start = 0
    for index, character in enumerate(text):
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
        elif character == separator and depth == 0 and len(parts) != limit:
            parts.append(text[start:index])
            start = index + 1
    parts.append(text[start:])
    return parts


def render_template(text: str, variables: Mapping | None = None) -> str:
    """Render supported static substitutions and leave unresolved expressions intact."""
    values = {} if variables is None else variables

    def render(source: str, depth: int) -> str:
        if depth > 32:
            return source
        output = []
        cursor = 0
        while (left := source.find("{", cursor)) != -1:
            output.append(source[cursor:left])
            balance = 1
            right = left + 1
            while right < len(source) and balance:
                balance += (source[right] == "{") - (source[right] == "}")
                right += 1
            if balance:
                return "".join(output) + source[left:]
            expr = source[left:right]
            fields = _split(expr[1:-1], ":", 2)
            value = values.get(fields[0], _UNKNOWN)
            if not isinstance(value, (str, int, float, bool)):
                output.append(expr)
            elif len(fields) == 1 or fields[1:] == ["diff()"]:
                output.append(str(value))
            elif len(fields) == 3 and fields[1] == "show" and type(value) is bool:
                branches = _split(fields[2], "|", 1)
                branch = (
                    branches[0] if value else branches[1] if len(branches) == 2 else ""
                )
                output.append(render(branch, depth + 1))
            else:
                output.append(expr)
            cursor = right
        output.append(source[cursor:])
        return "".join(output)

    return render(text, 0)


class Localization:
    def __init__(self, root: Path = PROJECT_ROOT):
        root = Path(root)
        candidates = [
            root,
            root / "zhs",
            root / "localization" / "zhs",
            root / "assets/pck/extracted/localization/zhs",
            root / "ninefold/assets/pck/extracted/localization/zhs",
        ]
        self.path = next(
            (
                path
                for path in candidates
                if any((path / f"{name}.json").is_file() for name in _TABLES)
            ),
            candidates[-1],
        )
        self.tables = {}
        for name in _TABLES:
            try:
                table = json.loads(
                    (self.path / f"{name}.json").read_text(encoding="utf-8")
                )
                if not isinstance(table, dict):
                    raise ValueError("Expected a translation object")
                self.tables[name] = {
                    key: value for key, value in table.items() if isinstance(value, str)
                }
            except (OSError, ValueError) as error:
                logging.getLogger(__name__).warning(
                    "Localization table %s unavailable: %s", name, error
                )
                self.tables[name] = {}

    def lookup(self, table: str, key: str, *, fallback: str | None = None) -> str:
        return self.tables.get(table, {}).get(
            key, key if fallback is None else fallback
        )

    def title(self, table: str, model_id: str) -> str:
        return self.lookup(table, f"{model_id}.title", fallback=model_id)

    def description(
        self, table: str, item: Mapping, *, variables: Mapping | None = None
    ) -> str:
        if item.get("renderedDesc"):
            return item["renderedDesc"]
        model_id = item.get("cardId") or item.get("id") or item.get("potionId")
        text = (
            self.lookup(table, f"{model_id}.description", fallback="")
            if model_id
            else ""
        )
        return render_template(_STYLE.sub("", text), variables)
