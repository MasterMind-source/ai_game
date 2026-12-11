"""Generate and validate a registered SL2 Arena bot using an OpenAI-compatible API."""

from __future__ import annotations

import argparse
import ast
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import traceback
import urllib.error
from urllib.parse import urlsplit
import urllib.request

from . import base, sdk
from .registry import AlgorithmRegistry
from .verify_bot import STARTERS, verify, verify_live

PROMPT_PATH = Path(__file__).resolve().parents[3] / "docs" / "ALGORITHM_PROMPT.md"


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, value = line.partition("=")
        if not separator:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def endpoint(base_url: str) -> str:
    base = urlsplit(base_url)
    path = base.path.rstrip("/")
    suffix = (
        "/chat/completions" if re.search(r"/v\d+$", path) else "/v1/chat/completions"
    )
    return base._replace(path=f"{path}{suffix}").geturl()


def request_model(
    url: str,
    key: str,
    model: str,
    messages: list[dict],
    timeout: int,
    stream: bool = True,
    *,
    max_tokens: int | None = None,
) -> str:
    payload = {"model": model, "messages": messages, "temperature": 0, "stream": stream}
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f"API request exceeded timeout of {timeout} seconds")
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "sl2-arena-bot-generator/1.0",
            },
            method="POST",
        )
        request.add_unredirected_header("Authorization", f"Bearer {key}")
        try:
            with urllib.request.urlopen(request, timeout=remaining) as response:
                return _read_model_response(response, key, remaining)
        except urllib.error.HTTPError as error:
            with error:
                detail = error.read().decode("utf-8", errors="replace")
            if (
                error.code == 400
                and "temperature" in payload
                and "temperature" in detail.lower()
            ):
                del payload["temperature"]
                continue
            detail = detail.replace(key, "[REDACTED]")
            raise RuntimeError(f"API HTTP {error.code}: {detail}") from None
        except (urllib.error.URLError, TimeoutError) as error:
            detail = str(error).replace(key, "[REDACTED]")
            raise RuntimeError(f"API request failed: {detail}") from None


def _read_model_response(response, key: str, timeout: int) -> str:
    content = []
    plain_json_lines = []
    deadline = time.monotonic() + timeout
    stream = iter(response)
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f"API stream exceeded timeout of {timeout} seconds")
        set_timeout = getattr(
            getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None),
            "settimeout",
            None,
        )
        if set_timeout is not None:
            set_timeout(remaining)
        try:
            raw_line = next(stream)
        except StopIteration:
            break
        except (socket.timeout, TimeoutError):
            raise RuntimeError(
                f"API stream exceeded timeout of {timeout} seconds"
            ) from None
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        if line.startswith("data:"):
            event = line[5:].strip()
            if event == "[DONE]":
                break
            try:
                data = json.loads(event)
            except json.JSONDecodeError as error:
                raise RuntimeError("API returned invalid SSE JSON") from error
            if isinstance(data, dict) and "error" in data:
                detail = str(data["error"]).replace(key, "[REDACTED]")
                raise RuntimeError(f"API SSE error: {detail}")
            try:
                delta = data["choices"][0].get("delta", {})
            except (AttributeError, KeyError, IndexError, TypeError):
                continue
            if isinstance(delta, dict) and isinstance(
                text := delta.get("content"), str
            ):
                content.append(text)
            continue
        plain_json_lines.append(line)
    if content:
        return "".join(content)
    body = "\n".join(plain_json_lines)
    try:
        data = json.loads(body)
    except json.JSONDecodeError as error:
        raise RuntimeError("API response was neither valid SSE nor JSON") from error
    if isinstance(data, dict) and "error" in data:
        detail = str(data["error"]).replace(key, "[REDACTED]")
        raise RuntimeError(f"API JSON error: {detail}")
    try:
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, str):
            return content
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError("API response has no assistant content") from error
    raise RuntimeError("API response has no assistant content")


def extract_code(content: str) -> str:
    content = re.sub(
        r"<think>.*?</think>", "", content, flags=re.DOTALL | re.IGNORECASE
    )
    blocks = re.findall(
        r"```(?:python|py)?\s*\n(.*?)```", content, flags=re.DOTALL | re.IGNORECASE
    )
    code = blocks[0] if blocks else content
    code = code.strip()
    if not code:
        raise ValueError("Model returned no Python source")
    return code + "\n"


_SAFE_IMPORTS = {
    "__future__",
    "collections",
    "collections.abc",
    "dataclasses",
    "enum",
    "functools",
    "heapq",
    "itertools",
    "json",
    "math",
    "operator",
    "random",
    "re",
    "statistics",
    "typing",
}
_SDK_EXPORTS = {
    module.__name__: {
        name
        for name, value in vars(module).items()
        if not name.startswith("_")
        and getattr(value, "__module__", None) in {base.__name__, sdk.__name__}
    }
    for module in (base, sdk)
}
_FORBIDDEN_NAMES = {
    "__import__",
    "attrgetter",
    "breakpoint",
    "compile",
    "delattr",
    "dir",
    "eval",
    "exec",
    "get_type_hints",
    "getattr",
    "globals",
    "help",
    "input",
    "locals",
    "methodcaller",
    "open",
    "setattr",
    "singledispatch",
    "singledispatchmethod",
    "vars",
    "builtins",
    "datetime",
    "http",
    "importlib",
    "io",
    "os",
    "pathlib",
    "shutil",
    "socket",
    "subprocess",
    "sys",
    "tempfile",
    "time",
    "urllib",
}


def _check_candidate_ast(path: Path) -> None:
    tree = ast.parse(path.read_bytes(), filename=str(path))
    nodes = list(ast.walk(tree))
    imported_modules = {
        alias.asname or alias.name.split(".")[0]: alias.name
        for node in nodes
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    random_modules = {
        name for name, module in imported_modules.items() if module == "random"
    }
    allowed_random_names = {
        node.value
        for node in nodes
        if isinstance(node, ast.Attribute) and node.attr == "Random"
    }

    def reject(node, detail):
        raise ValueError(f"{path.name}:{node.lineno}: forbidden candidate {detail}")

    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in _SAFE_IMPORTS:
                    reject(node, f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module
            if node.level == 2 and module in {"base", "sdk"}:
                module = f"sl2_arena.agents.{module}"
            elif node.level:
                reject(node, "relative import")
            exports = _SDK_EXPORTS.get(module)
            for alias in node.names:
                if (
                    alias.name.startswith("_")
                    or alias.name in _FORBIDDEN_NAMES | {"random"}
                    or alias.name == "*"
                    or (module == "random" and alias.name != "Random")
                    or (exports is not None and alias.name not in exports)
                    or (exports is None and module not in _SAFE_IMPORTS)
                ):
                    reject(node, f"import {module}.{alias.name}")
        elif isinstance(node, ast.Name):
            if (
                node.id in _FORBIDDEN_NAMES
                or node.id.startswith("__")
                or (node.id in random_modules and node not in allowed_random_names)
            ):
                reject(node, f"name {node.id}")
        elif isinstance(node, ast.Attribute):
            module_access = (
                isinstance(node.value, ast.Name) and node.value.id in imported_modules
            )
            if (
                node.attr.startswith("__")
                or node.attr in _FORBIDDEN_NAMES
                or (
                    module_access
                    and (node.attr.startswith("_") or node.attr == "random")
                )
            ):
                reject(node, f"attribute {node.attr}")


def validate(
    path: Path,
    algorithm_id: str,
    *,
    metadata: dict | None = None,
    character="IRONCLAD",
    ascension=0,
    live_steps=0,
) -> dict:
    path = path.resolve(strict=True)
    _check_candidate_ast(path)
    result = subprocess.run(
        [
            sys.executable,
            "-P",
            "-s",
            "-B",
            "-c",
            "from sl2_arena.agents.generate_bot import _validation_worker; "
            "_validation_worker()",
        ],
        input=json.dumps(
            {
                "path": str(path),
                "algorithm_id": algorithm_id,
                "metadata": metadata,
                "character": character,
                "ascension": ascension,
                "live_steps": live_steps,
            }
        ),
        env={
            "PATH": os.environ.get("PATH", os.defpath),
            "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
        },
        cwd=path.parent,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode:
        raise ValueError(
            result.stderr.strip() or f"Validation exited {result.returncode}"
        )
    return json.loads(result.stdout)


def _validation_worker() -> None:
    options = json.load(sys.stdin)
    options["path"] = Path(options["path"])
    with redirect_stdout(sys.stderr):
        report = _validate_in_worker(**options)
    print(json.dumps(report))


def _validate_in_worker(
    path: Path,
    algorithm_id: str,
    *,
    metadata: dict | None = None,
    character="IRONCLAD",
    ascension=0,
    live_steps=0,
) -> dict:
    for source in path.parent.glob("*.py"):
        _check_candidate_ast(source)
    registry = AlgorithmRegistry(path.parent)
    registered = {
        item.id for item in registry.list_algorithms() if item.kind == "algorithm"
    }
    if registered != {algorithm_id}:
        raise ValueError(
            f"Expected only algorithm {algorithm_id!r}, found {sorted(registered)!r}"
        )
    spec = registry.get_algorithm(algorithm_id)
    for field, expected in (metadata or {}).items():
        if getattr(spec, field) != expected:
            raise ValueError(f"Expected metadata {field}={expected!r}")
    report = verify(
        algorithm_id,
        registry=registry,
        character=character,
        ascension=ascension,
        strict_candidates=True,
    )
    if live_steps:
        live = verify_live(
            algorithm_id,
            live_steps,
            registry=registry,
            character=character,
            ascension=ascension,
        )
        if "error" in live:
            raise ValueError(f"Live verification failed: {live['error']}")
        report["live"] = live
    return report


def check_candidate(
    path: Path,
    algorithm_id: str,
    metadata: dict,
    *,
    character="IRONCLAD",
    ascension=0,
    live_steps=0,
) -> dict:
    ruff = shutil.which("ruff") or "ruff"
    for command in ("format", "check"):
        result = subprocess.run(
            [ruff, command, str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            detail = (result.stdout + result.stderr).strip()
            raise RuntimeError(f"ruff {command} failed:\n{detail}")
    return validate(
        path,
        algorithm_id,
        metadata=metadata,
        character=character,
        ascension=ascension,
        live_steps=live_steps,
    )


SPECIALIZATIONS = {
    "IRONCLAD": "Balance damage, block, Vulnerable, Strength and Exhaust. Budget Burning Blood recovery after combat.",
    "SILENT": (
        "At A0, start with 70 HP and no innate post-combat healing. RING_OF_THE_SNAKE "
        "draws two extra cards on turn one. Neutralize costs zero and applies Weak. "
        "Survivor blocks and opens an NPlayerHand selection to discard one card; value "
        "the remaining turn and discard payoffs. Evaluate poison lethal and scaling, "
        "Shivs and their payoffs, and Weak plus Dexterity for efficient defense. "
        "Protect HP when routing and prioritize efficient block, upgrades and basic-card removals."
    ),
    "DEFECT": "Budget orb slots, passive triggers, evoke order and Focus. Cracked Core starts combat with Lightning; evaluate Frost and defensive scaling before spending resources.",
    "REGENT": "Manage Stars separately from energy. Use Divine Right's opening Stars efficiently and evaluate Forge and Sovereign Blade scaling by fight length.",
    "NECROBINDER": "Bound Phylactery summons Osty. Account for Osty's HP and effects, summon synergies and whether Doom will reach lethal before committing resources.",
    "FOOL": "Start with Song Bow. Evaluate card ordering and character-specific effects from the actual legal actions and rendered descriptions.",
}


def build_system_prompt(character, ascension):
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    if (character, ascension) == ("IRONCLAD", 0):
        return prompt
    common, marker, _ = prompt.partition("### IRONCLAD A0 filled specialization")
    if not marker:
        raise ValueError("Algorithm prompt is missing its specialization heading")
    return (
        common
        + f"### {character} A{ascension} specialization\n\n"
        + SPECIALIZATIONS[character]
        + "\n\nUse the observed ascension rules and actual card costs and effects. "
        "Evaluate route risk, healing, removals, upgrades and potion timing. "
        "Follow the selection prompt and all candidate and selection constraints.\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--model")
    parser.add_argument("--character", choices=STARTERS, required=True)
    parser.add_argument("--ascension", type=int, choices=range(11), required=True)
    parser.add_argument("--live-steps", type=int, default=0)
    parser.add_argument("--algorithm-id", required=True)
    parser.add_argument("--display-name", required=True)
    parser.add_argument("--family", required=True)
    parser.add_argument("--color", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repair-existing", action="store_true")
    parser.add_argument("--max-repair", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--max-tokens", type=int)
    stream_flags = parser.add_mutually_exclusive_group()
    stream_flags.add_argument("--stream", dest="stream", action="store_true")
    stream_flags.add_argument("--no-stream", dest="stream", action="store_false")
    parser.set_defaults(stream=True)
    args = parser.parse_args(argv)
    if args.live_steps < 0:
        parser.error("--live-steps must be nonnegative")
    if args.max_repair < 0 or args.timeout < 1:
        parser.error("--max-repair must be nonnegative and --timeout positive")
    if args.max_tokens is not None and args.max_tokens < 1:
        parser.error("--max-tokens must be positive")
    config = read_env(args.env_file)
    base_url, key = config.get("API_BASE_URL"), config.get("API_KEY")
    model = args.model or config.get("API_MODEL")
    if not (base_url and key and model):
        raise SystemExit("env file must define API_BASE_URL, API_KEY, and API_MODEL")
    system_prompt = build_system_prompt(args.character, args.ascension)
    user_prompt = (
        f"Generate one complete Python bot for character={args.character}, ascension={args.ascension}.\n"
        f"Metadata: id={args.algorithm_id}, display_name={args.display_name}, family={args.family}, color={args.color}.\n"
        "For every action decision, return choose_action(action, summary=..., scored=[(legal_action_dict, finite_score), ...]) "
        "with three distinct candidates when at least three actions are legal, or all candidates otherwise. "
        "Rank them in descending score with the chosen action first. The scored entries must contain action dictionaries, not action IDs. "
        "Do not return a bare AgentDecision(action_id=...).\n"
        "GameContext.open_potion_slots is a tuple of slot indices. Check its truthiness for availability or use len() for the number of slots.\n"
        "Follow the supplied specification. Return the complete module in one Python code fence."
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    metadata = {
        "display_name": args.display_name,
        "family": args.family,
        "color": args.color,
    }
    url = endpoint(base_url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(
        dir=args.output.parent.parent, prefix=".sl2-bot-"
    ) as staging:
        candidate = Path(staging) / args.output.name
        repair_rounds = 0
        if args.repair_existing:
            if not args.output.is_file():
                raise SystemExit("--repair-existing requires an existing bot file")
            current = args.output.read_text(encoding="utf-8")
            if key in current:
                raise SystemExit("Existing bot contained the configured credential")
            candidate.write_text(current, encoding="utf-8")
            try:
                report = check_candidate(
                    candidate,
                    args.algorithm_id,
                    metadata,
                    character=args.character,
                    ascension=args.ascension,
                    live_steps=args.live_steps,
                )
            except (Exception, SystemExit) as error:
                detail = add_repair_message(
                    messages, f"```python\n{current}\n```", error, key
                )
                repair_rounds = 1
            else:
                if candidate.read_bytes() != args.output.read_bytes():
                    candidate.replace(args.output)
                print(
                    json.dumps(
                        report | {"repair_rounds": 0}, ensure_ascii=False, indent=2
                    ).replace(key, "[REDACTED]")
                )
                return 0
        while repair_rounds <= args.max_repair:
            try:
                content = request_model(
                    url,
                    key,
                    model,
                    messages,
                    args.timeout,
                    args.stream,
                    max_tokens=args.max_tokens,
                )
            except RuntimeError as error:
                raise SystemExit(
                    f"{error}\nAutomated repair rounds started: {repair_rounds}"
                ) from None
            if key in content:
                raise SystemExit("API response contained the configured credential")
            try:
                candidate.write_text(extract_code(content), encoding="utf-8")
                report = check_candidate(
                    candidate,
                    args.algorithm_id,
                    metadata,
                    character=args.character,
                    ascension=args.ascension,
                    live_steps=args.live_steps,
                )
            except (Exception, SystemExit) as error:
                detail = add_repair_message(messages, content, error, key)
                repair_rounds += 1
            else:
                candidate.replace(args.output)
                print(
                    json.dumps(
                        report | {"repair_rounds": repair_rounds},
                        ensure_ascii=False,
                        indent=2,
                    ).replace(key, "[REDACTED]")
                )
                return 0
        raise SystemExit(
            f"Generated bot failed validation after {args.max_repair} repair rounds: {detail}"
        )


def add_repair_message(
    messages: list[dict], content: str, error: BaseException, key: str
) -> str:
    detail = f"{type(error).__name__}: {error}".replace(key, "[REDACTED]")
    diagnostic = "".join(traceback.format_exception(error, limit=-4)).replace(
        key, "[REDACTED]"
    )
    messages.extend(
        [
            {"role": "assistant", "content": content},
            {
                "role": "user",
                "content": f"Repair the Python module. The local validation traceback is:\n{diagnostic}\nReturn the entire corrected module in a Python code fence.",
            },
        ]
    )
    return detail


if __name__ == "__main__":
    raise SystemExit(main())
