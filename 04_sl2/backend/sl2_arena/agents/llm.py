"""Chinese decision prompts and a deadline-bounded Chat Completions transport."""

import http.client
import json
import math
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from queue import Empty, Queue
from threading import Event, Thread
from urllib.parse import urlsplit

from .base import Agent, AgentDecision, public_view
from .heuristic import HeuristicAgent
from .personas import DEFAULT_PERSONA, EMOTIONS, PERSONA_PROMPTS
from ..l10n import Localization


@dataclass(frozen=True)
class LLMDecision(AgentDecision):
    emotion: str | None = None
    speech: str | None = None


def _speech(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"（[^（）]*）|\([^()]*\)", "", text)
    text = re.sub(r"[`*_#~]", "", text).strip()
    text = re.sub(
        r'^["「“]?(?:speech|summary|台词|语音)["」”]?\s*[:：]\s*', "", text, flags=re.I
    )
    text = text.strip(' "“”「」')
    if len(text) > 45:
        cuts = [
            m.end()
            for m in re.finditer(r"[。！？；，、,.!?]", text[:45])
            if m.end() >= 4
        ]
        text = text[: cuts[-1] if cuts else 45].rstrip()
    return (
        text
        if len(text) >= 4
        and text.isprintable()
        and not re.search(r"action_id|[{}]", text)
        else None
    )


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


_INSTRUCTIONS = (
    "你在玩杀戮尖塔2。只在当前候选中选择，输出一个JSON对象。"
    "普通动作填action_id，多选填indices数组（取允许的数量且不重复），可取消时填cancel:true。"
    "这三种字段只能用一种。另填简短中文thinking和summary。敌方总伤害已包含多段。"
    "不得编造状态或沿用已经消退的易伤、虚弱、力量等效果。状态以当前快照为准。"
    "按当前牌面、能量和敌方生命及格挡核算斩杀，按来袭总伤害和当前格挡核算缺口。"
    "检查牌面是否已计入状态，避免重复加成；缺失的牌面数值不得猜测。"
)


def serialize_prompt(
    observation: dict, localization: Localization, *, token_budget: int = 4000
) -> str:
    """Keep every action and selection index available. Budget auxiliary text by UTF-8 size."""
    observation = public_view(observation)
    player = observation["player"]
    actions = observation["legalActions"]
    combat = observation.get("combat")
    scope = observation.get("selectionScope")
    config = observation.get("effectiveConfig") or {}
    act_index = observation.get("actIndex")
    acts = config.get("acts") or []
    state = {
        "character": player.get("character") or config.get("character"),
        "ascension": config.get("ascension", observation.get("ascension")),
        "幕": acts[act_index]
        if act_index is not None and 0 <= act_index < len(acts)
        else None,
        "actIndex": act_index,
        "阶段": observation["awaiting"],
        "层": observation.get("totalFloor"),
        "状态": {
            key: player[key]
            for key in ("hp", "maxHp", "gold", "block", "energy", "stars")
            if key in player
        },
    }

    def powers(creature):
        return [
            [
                power["id"],
                localization.title("powers", power["id"]),
                power.get("amount"),
            ]
            for power in creature.get("powers", [])
        ] or "无"

    if combat:
        state["己方Buff/Debuff"] = powers(player)
        state["敌人列"] = ["enemyInstanceId", "hp", "block", "总伤害", "Buff/Debuff"]
        state["手牌列"] = [
            "handIndex",
            "卡名",
            "能量",
            "星辉",
            "类型",
            "升级",
            "描述来源",
            "描述",
        ]
        state["回合"] = combat["turn"]
        state["敌人"] = [
            [
                enemy.get("enemyInstanceId"),
                enemy.get("hp"),
                enemy.get("block"),
                sum(
                    intent.get("totalDamage", 0) for intent in enemy.get("intents", [])
                ),
                powers(enemy),
            ]
            for enemy in observation["enemies"]
            if not enemy.get("dead")
        ]

    # Slot and target fields are enough to distinguish actions on the same card.
    slots = ("handIndex", "targetHandle", "slot", "index", "col", "row", "type", "cost")
    if actions:
        state["动作列"] = ["action_id", "kind", *slots]
        state["动作"] = [
            [
                action["actionId"],
                action["kind"],
                *(action["params"].get(key) for key in slots),
            ]
            for action in actions
        ]
        for row in state["动作"]:
            while row[-1] is None:
                row.pop()
    if scope:
        state["选择规则"] = {
            key: scope[key] for key in ("min", "max", "ordered", "cancelable")
        }
        state["可选下标"] = [item["index"] for item in scope["candidates"]]
    prompt = _INSTRUCTIONS + "\n" + _json(state)
    budget = (
        token_budget * 2
    )  # Conservative heuristic; models use different tokenizers.
    used = len(prompt.encode("utf-8"))
    extras = []

    def add(label, value):
        nonlocal used
        line = "\n" + label + " " + _json(value)
        size = len(line.encode("utf-8"))
        if used + size <= budget:
            extras.append(line)
            used += size

    def card_text(card):
        model_id = card.get("id") or card["cardId"]
        return [
            localization.title("cards", model_id),
            card.get("energyCost"),
            card.get("starCost"),
            card.get("type"),
            card.get("upgrade"),
            "引擎" if card.get("renderedDesc") else "本地词条",
            localization.description("cards", card)[:260],
        ]

    if scope:
        add("选择提示", scope.get("prompt"))
        for item in scope["candidates"]:
            details = (
                [card_text(card) for card in item["cards"]]
                if "cards" in item
                else card_text(item)
            )
            add("选项", [item["index"], details])
    if combat:
        for index, card in enumerate(player["hand"]):
            add("手牌", [index, *card_text(card)])
        for enemy in observation["enemies"]:
            if enemy.get("dead"):
                continue
            add(
                "敌情",
                [
                    enemy.get("enemyInstanceId"),
                    localization.title("monsters", enemy.get("monsterId") or ""),
                    enemy.get("intent"),
                ],
            )
        for label, key in (("弃牌堆", "discardPile"), ("消耗堆", "exhaustPile")):
            pile = player.get(key, [])
            counts = Counter((card["id"], card.get("upgrade", 0)) for card in pile)
            add(label + "数量", len(pile))
            for (card_id, upgrade), count in counts.most_common():
                add(label, [localization.title("cards", card_id), upgrade, count])
        for ally in observation.get("allies", []):
            add("友方", ally)
    for action in actions:
        params = action["params"]
        if action["kind"] == "play_card":
            continue
        entry = params.get("id")
        details = params.get("renderedDesc") or params.get("title")
        if action["kind"] == "card_take":
            details = card_text(params)
        elif action["kind"] == "event_choose" and not details and entry:
            details = localization.lookup(
                "events", f"{entry}.description", fallback=entry
            )
        elif action["kind"] == "reward_take":
            if params.get("cards"):
                details = [card_text(card) for card in params["cards"]]
            elif params.get("relic"):
                details = details or localization.title("relics", params["relic"])
            elif params.get("potion"):
                details = localization.title("potions", params["potion"])
            else:
                details = params.get("gold")
        if isinstance(details, str):
            details = details[:320]
        if entry or details is not None:
            add("动作详情", [action["actionId"], entry, details])
    if combat:
        add("抽牌堆", player.get("drawPile", {}))
    elif observation["awaiting"] in {
        "card",
        "reward",
        "rest",
        "shop",
        "event",
        "select",
    }:
        deck = Counter(
            localization.title("cards", card["id"]) for card in player["masterDeck"]
        )
        add("主牌组", deck)
    add(
        "遗物",
        [
            [localization.title("relics", item["id"]), item.get("counter")]
            for item in player.get("relics", [])
        ],
    )
    add(
        "药水",
        [
            [
                item["slot"],
                localization.title("potions", item["id"]),
                localization.description("potions", item)[:160],
            ]
            for item in player.get("potions", [])
            if item.get("id")
        ],
    )
    return prompt + "".join(extras)


@dataclass(frozen=True)
class LLMResponse:
    content: str
    tokens: dict[str, int] | None = None


class LLMTimeout(TimeoutError):
    def __init__(self, phase: str):
        self.phase = phase
        super().__init__(f"Model {phase} timeout")


class Attempt:
    """A transport reports TCP/TLS connection and first model token via these callbacks."""

    def __init__(
        self, deadline: float, connect_timeout: float, first_token_timeout: float
    ):
        self.deadline = deadline
        self.connect_deadline = min(deadline, time.monotonic() + connect_timeout)
        self.first_token_timeout = first_token_timeout
        self.first_token_deadline = deadline
        self.progress = Queue()
        self.canceled = Event()
        self._first = False
        self.on_text = None

    def connected(self):
        self.first_token_deadline = min(
            self.deadline, time.monotonic() + self.first_token_timeout
        )
        self.progress.put(("connected", self.first_token_deadline))

    def first_token(self):
        self._first = True
        self.progress.put(("first_token", None))

    def remaining(self, *, connecting=False):
        phase = (
            "connect" if connecting else "total_step" if self._first else "first_token"
        )
        deadline = (
            self.connect_deadline
            if connecting
            else self.deadline
            if self._first
            else self.first_token_deadline
        )
        remaining = deadline - time.monotonic()
        if remaining <= 0 or self.canceled.is_set():
            raise LLMTimeout(phase)
        return remaining


class OpenAITransport:
    """OpenAI-compatible streaming over HTTP(S), with socket deadlines and no redirects."""

    def __init__(self, base_url: str, api_key: str | None):
        url = urlsplit(base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username
            or url.password
        ):
            raise ValueError("Expected an HTTP(S) model base URL")
        self.url = url
        self.path = url.path.rstrip("/")
        if not self.path.endswith("/chat/completions"):
            self.path += "/chat/completions"
        if url.query:
            self.path += "?" + url.query
        self.api_key = api_key

    def __call__(self, request: dict, attempt: Attempt) -> LLMResponse:
        connection_class = (
            http.client.HTTPSConnection
            if self.url.scheme == "https"
            else http.client.HTTPConnection
        )
        connection = connection_class(
            self.url.hostname, self.url.port, timeout=attempt.remaining(connecting=True)
        )
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            try:
                connection.connect()
            except TimeoutError as error:
                raise LLMTimeout("connect") from error
            sock = connection.sock
            # getresponse() detaches this socket on Connection: close.
            attempt.connected()
            sock.settimeout(attempt.remaining())
            connection.request(
                "POST", self.path, _json(request).encode("utf-8"), headers
            )
            sock.settimeout(attempt.remaining())
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    raise ValueError(f"Model returned HTTP {response.status}")
                if response.headers.get_content_type() == "text/event-stream":
                    return self._stream(response, sock, attempt)
                body = b"".join(self._chunks(response, sock, attempt))
                result = json.loads(body)
                content = result["choices"][0]["message"]["content"]
                if content:
                    attempt.first_token()
                return LLMResponse(content, result.get("usage"))
        except TimeoutError as error:
            if isinstance(error, LLMTimeout):
                raise
            raise LLMTimeout(
                "total_step" if attempt._first else "first_token"
            ) from error
        finally:
            connection.close()

    @staticmethod
    def _chunks(response, sock, attempt):
        limit = 2 * 1024 * 1024
        size = 0
        while True:
            sock.settimeout(attempt.remaining())
            block = response.read1(8192)
            if not block:
                return
            size += len(block)
            if size > limit:
                raise ValueError("Model response exceeded size limit")
            yield block

    def _stream(self, response, sock, attempt):
        buffer = b""
        content = []
        tokens = None
        for block in self._chunks(response, sock, attempt):
            lines = (buffer + block).split(b"\n")
            buffer = lines.pop()
            for line in lines:
                if not line.startswith(b"data:"):
                    continue
                payload = line[5:].strip()
                if payload == b"[DONE]":
                    return LLMResponse("".join(content), tokens)
                event = json.loads(payload)
                if event.get("error"):
                    raise ValueError("Model returned a stream error")
                tokens = event.get("usage") or tokens
                for choice in event.get("choices", []):
                    delta = choice.get("delta", {})
                    text = delta.get("content") or ""
                    if (text or delta.get("reasoning_content")) and not attempt._first:
                        attempt.first_token()
                    if text and attempt.on_text and not attempt.canceled.is_set():
                        attempt.on_text(text)
                    content.append(text)
        raise ValueError("Model stream ended before [DONE]")


Transport = Callable[[dict, Attempt], LLMResponse]


class LLMAgent(Agent):
    def __init__(
        self,
        model: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        transport: Transport | None = None,
        localization: Localization | None = None,
        connect_timeout: float = 10,
        first_token_timeout: float = 45,
        step_timeout: float = 90,
        persona: str = DEFAULT_PERSONA,
        system_prompt: str | None = None,
        fallback: HeuristicAgent | None = None,
    ):
        if not all(
            math.isfinite(value) and value > 0
            for value in (connect_timeout, first_token_timeout, step_timeout)
        ):
            raise ValueError("Model timeouts must be positive")
        if transport is None and base_url is None:
            raise ValueError("Supply a model base_url or a transport")
        if persona not in PERSONA_PROMPTS:
            raise ValueError("Unknown LLM persona")
        self.system_prompt = "\n".join(
            text
            for text in (PERSONA_PROMPTS[persona], system_prompt, _INSTRUCTIONS)
            if text
        )
        self.model = model
        self.persona = persona
        self.transport = (
            transport if transport is not None else OpenAITransport(base_url, api_key)
        )
        self.localization = localization or Localization()
        self.connect_timeout = connect_timeout
        self.first_token_timeout = first_token_timeout
        self.step_timeout = step_timeout
        self.fallback = fallback

    def _complete(self, request: dict, deadline: float, on_text=None) -> LLMResponse:
        attempt = Attempt(deadline, self.connect_timeout, self.first_token_timeout)

        attempt.on_text = on_text

        def worker():
            try:
                attempt.progress.put(("result", self.transport(request, attempt)))
            except Exception as error:
                attempt.progress.put(("error", error))

        # Bounds the caller even when DNS or an injected transport is blocked.
        Thread(target=worker, daemon=True, name="sl2-model-request").start()
        phase, expires = "connect", attempt.connect_deadline
        try:
            while True:
                remaining = expires - time.monotonic()
                if remaining <= 0:
                    raise LLMTimeout("total_step" if expires == deadline else phase)
                try:
                    event, value = attempt.progress.get(timeout=remaining)
                except Empty:
                    raise LLMTimeout(
                        "total_step" if expires == deadline else phase
                    ) from None
                if event == "result":
                    return value
                if event == "error":
                    raise value
                if event == "connected":
                    phase, expires = "first_token", value
                elif event == "first_token":
                    phase, expires = "total_step", deadline
        finally:
            attempt.canceled.set()

    @staticmethod
    def _parse(content: str) -> AgentDecision:
        if not isinstance(content, str):
            raise ValueError("Model content must be text")
        text = content.strip()
        if text.startswith(("```json\n", "```\n")) and text.endswith("```"):
            text = text.partition("\n")[2][:-3].strip()
        data = json.loads(text)
        if not isinstance(data, dict) or not all(
            isinstance(data.get(key), str) for key in ("thinking", "summary")
        ):
            raise ValueError("Expected a JSON object with thinking and summary strings")
        fields = {"action_id", "indices", "cancel"} & data.keys()
        if len(fields) != 1:
            raise ValueError("Expected one decision field")
        if (
            "indices" in fields
            and not isinstance(data["indices"], list)
            or "cancel" in fields
            and data["cancel"] is not True
            or "action_id" in fields
            and type(data["action_id"]) is not int
        ):
            raise ValueError("Invalid model decision field")
        emotion = data.get("emotion")
        return LLMDecision(
            emotion=emotion if emotion in EMOTIONS else None,
            speech=_speech(data.get("speech")) or _speech(data["summary"]),
            action_id=data.get("action_id"),
            indices=tuple(data["indices"]) if "indices" in data else None,
            cancel=data.get("cancel", False),
            thinking=data["thinking"],
            summary=data["summary"],
        )

    def _decide(self, observation: dict) -> AgentDecision:
        return self.decide_stream(observation)

    def decide_stream(self, observation: dict, on_text=None) -> AgentDecision:
        started = time.monotonic()
        deadline = started + self.step_timeout
        prompt = serialize_prompt(observation, self.localization)
        tokens = Counter()
        last_error = LLMTimeout("total_step")
        for attempt in range(3):
            if time.monotonic() >= deadline:
                break
            instruction = prompt
            if attempt:
                instruction += (
                    "\n上一条回复无效，请按照当前合法候选重新输出一个完整的JSON对象。"
                )
            payload = {
                "model": self.model,
                "stream": True,
                "stream_options": {"include_usage": True},
                "messages": [
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": instruction},
                ],
            }
            try:
                response = self._complete(payload, deadline, on_text)
                tokens.update(
                    {
                        key: value
                        for key, value in (response.tokens or {}).items()
                        if type(value) is int
                    }
                )
                decision = self._parse(response.content)
                decision.resolve(observation)
                if time.monotonic() >= deadline:
                    raise LLMTimeout("total_step")
                return replace(
                    decision,
                    latency_ms=round((time.monotonic() - started) * 1000),
                    tokens=dict(tokens),
                )
            except (
                ValueError,
                TypeError,
                KeyError,
                IndexError,
                OSError,
                http.client.HTTPException,
            ) as error:
                last_error = error
        if self.fallback is None:
            raise last_error
        decision = self.fallback.decide(observation)
        decision.resolve(observation)
        return replace(
            decision,
            fallback_used=True,
            latency_ms=round((time.monotonic() - started) * 1000),
            tokens=dict(tokens),
        )
