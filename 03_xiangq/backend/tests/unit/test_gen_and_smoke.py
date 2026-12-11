from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
gen = importlib.import_module("gen_xiangqi_strategies")
evaluation = importlib.import_module("xiangqi_eval")


def test_extract_python_code() -> None:
    source = gen.SELFTEST_SOURCE
    assert gen.extract_python_code(f"<think>private reasoning</think>\n```python\n{source}```") == source
    assert gen.extract_python_code(f"```text\nignore me\n```\n```py\n{source}```") == source
    assert gen.extract_python_code(source) == source
    with_literal = source + '\nMARKER = "<think>preserve this</think>"\n'
    assert gen.extract_python_code(f"```python\n{with_literal}```") == with_literal
    for raw in ("<think>unfinished", "```python\n" + source, "no code"):
        with pytest.raises(ValueError):
            gen.extract_python_code(raw)


def test_redact_secrets(tmp_path: Path) -> None:
    key = "opaque-private-credential-123456"
    gen.KNOWN_SECRETS.add(key)
    try:
        text = f'API_KEY="{key}" Bearer abcdefghijklmnop sk-secret123456 x-api-key: other-secret'
        result = gen.redact_secrets(text)
        for secret in (key, "abcdefghijklmnop", "sk-secret123456", "other-secret"):
            assert secret not in result
        path = tmp_path / "meta.json"
        gen.write_json(path, {"error": text, "API_KEY": "unknown-format-secret"})
        assert key not in path.read_text()
        assert "unknown-format-secret" not in path.read_text()
        assert json.loads(path.read_text())["error"]
    finally:
        gen.KNOWN_SECRETS.discard(key)


@pytest.mark.asyncio
async def test_valid_strategy_passes_real_l1_l2(tmp_path: Path) -> None:
    path = tmp_path / "valid.py"
    path.write_text(gen.SELFTEST_SOURCE)
    result = await evaluation.smoke_strategy(path)
    assert result["status"] == "PASS", result
    assert len(result["l1"]["boundary_cases"]) == 6
    assert len(result["l1"]["games"]) == 2
    assert len(result["l2"]["games"]) == 4
    assert result["l2"]["legal_rate"] == 1.0
    assert path.read_text() == gen.SELFTEST_SOURCE


@pytest.mark.asyncio
@pytest.mark.parametrize("source", [
    "import os\n" + gen.SELFTEST_SOURCE,
    gen.SELFTEST_SOURCE.replace("observation.legal_moves[0]", "-1"),
    gen.SELFTEST_SOURCE.replace("move=observation.legal_moves[0]", "move=observation.legal_moves[0], utterance='forbidden'"),
    gen.SELFTEST_SOURCE.replace("return DecisionResult(move=observation.legal_moves[0])", "while True: pass"),
])
async def test_malicious_and_illegal_fail(tmp_path: Path, source: str) -> None:
    path = tmp_path / "invalid.py"
    path.write_text(source)
    assert (await evaluation.smoke_strategy(path))["status"] == "FAIL"
    assert (await evaluation.smoke_level2(path))["status"] == "FAIL"
    assert path.read_text() == source


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol,events", [
    ("openai-chat", [{"choices": [{"delta": {"content": gen.SELFTEST_SOURCE}, "finish_reason": "stop"}]}]),
    ("openai-responses", [{"type": "response.output_text.delta", "delta": gen.SELFTEST_SOURCE},
                          {"type": "response.completed", "response": {"status": "completed"}}]),
    ("anthropic", [{"type": "content_block_delta", "delta": {"type": "text_delta", "text": gen.SELFTEST_SOURCE}},
                   {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}]),
    ("gemini", [{"candidates": [{"content": {"parts": [{"text": gen.SELFTEST_SOURCE}]}, "finishReason": "STOP"}]}]),
])
async def test_protocol_streams_and_truncation(monkeypatch: pytest.MonkeyPatch, protocol: str,
                                              events: list[dict]) -> None:
    monkeypatch.setattr(gen, "load_env", lambda _: {"API_KEY": "fake-secret", "API_BASE_URL": "https://example.test"})
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") or request.headers.get("x-api-key") or request.headers.get("x-goog-api-key")
        content = "".join("data: " + json.dumps(event) + "\n\n" for event in events)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=content)
    result = await gen.call_model("test-model", gen.channel("test", protocol), "prompt",
                                  transport=httpx.MockTransport(handler))
    assert result["raw"] == gen.SELFTEST_SOURCE
    assert result["reasoning_chars"] == 0
    async def incomplete(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              content='data: {"choices": [{"delta": {"content": "partial"}}]}\n\n')
    with pytest.raises(gen.GenerationFailure, match="Incomplete"):
        await gen.call_model("test-model", gen.channel("test"), "prompt",
                             transport=httpx.MockTransport(incomplete))


@pytest.mark.asyncio
async def test_retry_cap_checkpoint_and_verbatim_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen, "OUT", tmp_path / "strategies")
    monkeypatch.setattr(gen, "DATA", tmp_path / "data")
    monkeypatch.setattr(gen, "ROOT", tmp_path)
    source = "import os\n" + gen.SELFTEST_SOURCE
    calls = []
    checkpoints = []
    async def request(model: str, ch: dict, prompt: str) -> dict:
        assert checkpoints[-1]["attempts"][-1]["status"] == "REQUESTED"
        calls.append(prompt)
        return {"raw": f"```python\n{source}```", "finish_reason": "stop"}
    def checkpoint(record: dict) -> None:
        checkpoints.append(json.loads(json.dumps(record)))
    monkeypatch.setattr(gen, "call_model", request)
    spec = {"slot": "test", "model": "test", "stage": "pilot", "channels": [gen.channel("fake")]}
    record = await gen.generate_one(spec, "frozen prompt", "digest", 2, False, {}, checkpoint)
    assert record["status"] == "FAIL"
    assert calls == ["frozen prompt"] * 3
    assert len(record["attempts"]) == 3
    for entry in record["attempts"]:
        assert (tmp_path / entry["archive"][".py"]).read_bytes() == source.encode()
    await gen.generate_one(spec, "frozen prompt", "digest", 2, False, record, checkpoint)
    assert len(calls) == 3
    assert not (tmp_path / "strategies/test.py").exists()


@pytest.mark.asyncio
async def test_tactics_does_not_credit_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    arena = importlib.import_module("run_xiangqi_arena")
    from xiangqi.players.base import DecisionResult
    class FallbackController:
        stats = evaluation.empty_stats()
        def reset_game(self, *args: object) -> None:
            pass
        async def decide(self, obs: object) -> DecisionResult:
            return DecisionResult(move=obs.legal_moves[0], used_fallback=True)
        def close(self) -> None:
            pass
    monkeypatch.setattr(arena, "controller", lambda *args: FallbackController())
    result = await arena.run_tactics("baseline_random", 100)
    assert len(result["cases"]) == 10
    assert result["immediate_wins"] == result["answer_matches"] == 0
    assert result["scored_answers"] == 6


@pytest.mark.asyncio
async def test_reset_failure_cannot_be_hidden_by_worker_restart(tmp_path: Path) -> None:
    path = tmp_path / "bad_reset.py"
    path.write_text(gen.SELFTEST_SOURCE + '\n    def reset_game(self, game_id, seed=None):\n        raise ValueError("reset failed")\n')
    result = await evaluation.smoke_level1(path)
    assert result["status"] == "FAIL"
    assert "reset failed" in result["error"]


def test_combined_level2_gate() -> None:
    stats = evaluation.empty_stats()
    stats.update(moves=20, soft_timeouts=3)
    assert evaluation.passes(stats, level2=True)
    stats["soft_timeouts"] = 4
    assert not evaluation.passes(stats, level2=True)
    stats["soft_timeouts"] = 0
    for field in ("errors", "hard_timeouts", "used_fallback", "illegal", "utterances"):
        stats[field] = 1
        assert not evaluation.passes(stats, level2=True)
        stats[field] = 0


@pytest.mark.asyncio
async def test_arena_mirrors_same_opening_and_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    arena = importlib.import_module("run_xiangqi_arena")
    calls = []
    async def match(red: str, black: str, **kwargs: object) -> dict:
        calls.append((red, black, kwargs))
        return {"stats": {"RED": evaluation.empty_stats(), "BLACK": evaluation.empty_stats()},
                "settlement": {"winner": "DRAW"}}
    monkeypatch.setattr(arena, "play_game", match)
    result = await arena.run_arena(["baseline_random", "baseline_greedy"], 4)
    assert result["total_games"] == len(calls) == 8
    for first, second in zip(calls[::2], calls[1::2], strict=True):
        assert first[:2] == second[:2][::-1]
        assert first[2] == second[2]


def test_concurrent_generator_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen, "DATA", tmp_path)
    with gen.generation_lock(), pytest.raises(RuntimeError, match="Another generation"):
        with gen.generation_lock():
            pytest.fail("second writer must not acquire the lock")


@pytest.mark.asyncio
async def test_smoke_only_missing_file_preserves_retry_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen, "OUT", tmp_path)
    spec = {"slot": "missing", "model": "model", "stage": "pilot"}
    previous = {"prompt_sha256": "hash", "attempts": [{"attempt": 1, "status": "FAIL"}]}
    result = await gen.generate_one(spec, "prompt", "hash", 2, True, previous)
    assert result["status"] == "FAIL"
    assert result["attempts"] == previous["attempts"]


def test_timeout_cli_defaults_and_overrides() -> None:
    parser = gen.build_parser()
    args = parser.parse_args([])
    assert (args.timeout, args.connect_timeout, args.read_timeout, args.extra_attempts) == (900, 60, 300, 2)
    args = parser.parse_args(['--timeout', '901', '--connect-timeout', '61', '--read-timeout', '301',
                              '--retry-pending', '--extra-attempts', '2', '--check-connectivity'])
    assert (args.timeout, args.connect_timeout, args.read_timeout) == (901, 61, 301)
    assert args.retry_pending and args.check_connectivity
    for value in ('0', '-1', 'nan', 'inf'):
        with pytest.raises(SystemExit):
            parser.parse_args(['--timeout', value])


@pytest.mark.asyncio
@pytest.mark.parametrize('error', [httpx.ConnectTimeout, httpx.ReadTimeout, httpx.RemoteProtocolError])
async def test_transport_diagnostics_do_not_leak(monkeypatch: pytest.MonkeyPatch, error: type) -> None:
    key = 'opaque-unit-test-credential'
    gen.KNOWN_SECRETS.add(key)
    monkeypatch.setattr(gen, 'load_env', lambda _: {'API_KEY': key, 'API_BASE_URL': 'https://example.test'})
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.extensions['timeout']['connect'] == 60
        assert request.extensions['timeout']['read'] == 300
        raise error(f'private provider detail {key}')
    try:
        with pytest.raises(gen.GenerationFailure) as failure:
            await gen.call_model('test', gen.channel('test'), 'prompt', transport=httpx.MockTransport(handler))
        assert str(failure.value) == error.__name__
        assert failure.value.diagnostics['received_chars'] == 0
        assert failure.value.diagnostics['ttft_ms'] is None
        assert key not in str(failure.value) + json.dumps(failure.value.diagnostics)
    finally:
        gen.KNOWN_SECRETS.discard(key)


@pytest.mark.asyncio
async def test_total_timeout_retains_partial_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    monkeypatch.setattr(gen, 'load_env', lambda _: {'API_KEY': 'fake', 'API_BASE_URL': 'https://example.test'})
    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices": [{"delta": {"content": "partial"}}]}\n\n'
            await asyncio.sleep(1)
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=SlowStream())
    with pytest.raises(gen.GenerationFailure, match=r'TotalTimeout\(0.02s\)') as failure:
        await gen.call_model('test', gen.channel('test', timeout=0.02), 'prompt', transport=httpx.MockTransport(handler))
    assert failure.value.raw == 'partial'
    assert failure.value.diagnostics['received_chars'] == 7
    assert failure.value.diagnostics['ttft_ms'] is not None
    assert failure.value.diagnostics['http_status'] == 200


@pytest.mark.asyncio
async def test_extra_attempts_preserve_history_and_pass_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen, 'OUT', tmp_path / 'strategies')
    monkeypatch.setattr(gen, 'DATA', tmp_path / 'data')
    monkeypatch.setattr(gen, 'ROOT', tmp_path)
    previous = {'status': 'PENDING', 'prompt_sha256': 'digest',
                'attempts': [{'attempt': i, 'status': 'FAIL', 'reason': 'historical'} for i in range(1, 5)]}
    history = json.loads(json.dumps(previous['attempts']))
    calls = []
    async def request(model: str, ch: dict, prompt: str) -> dict:
        calls.append(prompt)
        raise gen.GenerationFailure('ReadTimeout', raw='partial', diagnostics={
            'received_chars': 7, 'reasoning_chars': 123})
    monkeypatch.setattr(gen, 'call_model', request)
    spec = {'slot': 'test', 'model': 'test', 'stage': 'pilot', 'channels': [gen.channel(
        'fake', extra_body={'thinking': {'type': 'disabled'}},
        thinking_mode='disabled_verified_by_probe')]}
    record = await gen.generate_one(spec, 'frozen', 'digest', 2, False, previous, extra_attempts=2)
    assert record['status'] == 'PENDING'
    assert calls == ['frozen', 'frozen']
    assert record['attempts'][:4] == history == previous['attempts']
    assert [a['attempt'] for a in record['attempts'][-2:]] == [5, 6]
    for entry in record['attempts'][-2:]:
        assert (tmp_path / entry['archive']['.txt']).read_text() == 'partial'
        assert entry['diagnostics']['received_chars'] == 7
        assert entry['reasoning_chars'] == entry['diagnostics']['reasoning_chars'] == 123
        assert entry['extra_body'] == {'thinking': {'type': 'disabled'}}
        assert entry['thinking_mode'] == 'disabled_verified_by_probe'
    gen.OUT.mkdir(exist_ok=True)
    path = gen.OUT / 'test.py'
    path.write_text('immutable')
    previous = {'status': 'PASS', 'attempts': history}
    assert await gen.generate_one(spec, 'frozen', 'digest', 2, False, previous, extra_attempts=2) is previous
    assert path.read_text() == 'immutable'
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_small_probe_accepts_token_limit_but_generation_rejects(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen, 'load_env', lambda _: {'API_KEY': 'fake', 'API_BASE_URL': 'https://example.test'})
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={'content-type': 'text/event-stream'},
                              content='data: {"choices": [{"delta": {"content": "OK"}, "finish_reason": "length"}]}\n\n')
    ch = gen.channel('test', max_tokens=16)
    result = await gen.call_model('test', ch, 'Reply OK', require_complete=False, transport=httpx.MockTransport(handler))
    assert result['terminal_marker_received'] and not result['complete_end_marker']
    with pytest.raises(gen.GenerationFailure, match='Incomplete output'):
        await gen.call_model('test', ch, 'prompt', transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_arena_extension_reuses_games_and_tactics(monkeypatch: pytest.MonkeyPatch) -> None:
    arena = importlib.import_module('run_xiangqi_arena')
    calls = []
    tactic_calls = []
    async def match(red: str, black: str, **kwargs: object) -> dict:
        calls.append((red, black, kwargs))
        return {'stats': {'RED': evaluation.empty_stats(), 'BLACK': evaluation.empty_stats()},
                'settlement': {'winner': 'DRAW'}, 'initial_fen': kwargs['fen'],
                'budget_ms': kwargs['budget_ms'], 'max_plies': kwargs['max_plies'],
                'hard_timeout_ms': 500, 'seed': kwargs['seed']}
    async def tactics(name: str, budget_ms: int) -> dict:
        tactic_calls.append(name)
        return {'model': name, 'cases': []}
    monkeypatch.setattr(arena, 'play_game', match)
    monkeypatch.setattr(arena, 'run_tactics', tactics)
    models = ['baseline_random', 'baseline_greedy', 'baseline_ab_d3']
    previous = await arena.run_arena(models[:2], 2, tactics=True)
    original = json.loads(json.dumps(previous))
    calls.clear()
    tactic_calls.clear()
    result = await arena.run_arena(models, 2, tactics=True, previous=previous)
    assert len(calls) == 8 and result['total_games'] == 12
    assert tactic_calls == ['baseline_ab_d3']
    assert previous == original
    old_games = {(g['red'], g['black'], g['opening_id']): g for g in previous['games']}
    for g in result['games']:
        key = (g['red'], g['black'], g['opening_id'])
        if key in old_games:
            assert g == old_games[key]
    summary = arena.master_summary(result, {'models': {}})
    assert len(summary['leaderboard']) == len(summary['h2h_matrix']) == 3
    assert all(r['elo'] == 1500 and r['games'] == 8 for r in summary['leaderboard'])
    assert all(len(r['opponents']) == 2 and all(o['games'] == 4 for o in r['opponents'])
               for r in summary['h2h_matrix'])
    with pytest.raises(ValueError, match='different format'):
        await arena.run_arena(models, 1, previous=previous)
    previous['games'][0]['seed'] = 999
    with pytest.raises(ValueError, match='different opening'):
        await arena.run_arena(models, 2, previous=previous)


@pytest.mark.asyncio
@pytest.mark.parametrize('status,eligible', [(401, False), (403, False), (404, False), (502, False), (200, True)])
async def test_connectivity_classification_without_credentials_in_output(
    monkeypatch: pytest.MonkeyPatch, status: int, eligible: bool,
) -> None:
    import asyncio
    monkeypatch.setattr(gen, 'load_env', lambda _: {'API_KEY': 'secret', 'API_BASE_URL': 'https://example.test'})
    monkeypatch.setattr(gen, 'getproxies', lambda: {'https': 'https://user:secret@proxy.test'})
    monkeypatch.setattr(gen, 'proxy_bypass', lambda _: False)
    async def addresses(*args: object, **kwargs: object) -> list:
        return [('redacted-address',)]
    monkeypatch.setattr(asyncio.get_running_loop(), 'getaddrinfo', addresses)
    async def request(model: str, ch: dict, prompt: str, **kwargs: object) -> dict:
        assert ch['max_tokens'] == 16 and prompt == 'Reply OK'
        if status != 200:
            raise gen.GenerationFailure(f'HTTP {status}', diagnostics={'http_status': status})
        return {'raw': 'OK', 'http_status': 200, 'terminal_marker_received': True}
    monkeypatch.setattr(gen, 'call_model', request)
    result = await gen.check_connectivity({'slot': 'test', 'model': 'test'}, gen.channel('fake'))
    assert result['eligible_for_generation'] is eligible
    assert result['dns']['status'] == 'PASS' and result['proxy_active'] is True
    assert 'secret' not in json.dumps(result) and 'raw' not in result


@pytest.mark.asyncio
async def test_connectivity_reports_unavailable_local_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(name: str) -> dict[str, str]:
        raise ValueError('opaque-sensitive-detail')

    monkeypatch.setattr(gen, 'load_env', unavailable)
    result = await gen.check_connectivity({'slot': 'test', 'model': 'test'}, gen.channel('fake'))
    assert result['status'] == 'FAIL' and not result['eligible_for_generation']
    assert result['error_type'] == 'ValueError'
    assert 'opaque-sensitive-detail' not in json.dumps(result)


@pytest.mark.parametrize('extra', [
    {'enable_thinking': False}, {'thinking': {'type': 'disabled'}}, {'reasoning_effort': 'none'},
])
def test_extra_body_preserves_frozen_request(extra: dict) -> None:
    cfg = {'API_KEY': 'fake', 'API_BASE_URL': 'https://example.test'}
    ch = gen.channel('test', extra_body=extra)
    _, _, payload = gen.build_request(cfg, 'model', ch, 'unchanged frozen prompt')
    assert payload.items() >= extra.items()
    assert payload['messages'] == [{'role': 'user', 'content': 'unchanged frozen prompt'}]
    assert payload['model'] == 'model' and payload['stream'] is True
    args = gen.build_parser().parse_args(['--extra-body', json.dumps(extra)])
    assert args.extra_body == extra
    for invalid in ('[]', '{broken', '{"messages": []}', '{"max_tokens": 1}'):
        with pytest.raises(SystemExit):
            gen.build_parser().parse_args(['--extra-body', invalid])
    with pytest.raises(ValueError, match='core request fields'):
        gen.build_request(cfg, 'model', gen.channel('test', extra_body={'messages': []}), 'frozen')


@pytest.mark.asyncio
@pytest.mark.parametrize('streaming', [True, False])
@pytest.mark.parametrize('finish', ['stop', 'length'])
async def test_reasoning_count_excludes_source_and_survives_failure(
    monkeypatch: pytest.MonkeyPatch, streaming: bool, finish: str,
) -> None:
    monkeypatch.setattr(gen, 'load_env', lambda _: {'API_KEY': 'fake', 'API_BASE_URL': 'https://example.test'})
    private = 'private思考'
    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload['thinking'] == {'type': 'disabled'}
        assert payload['messages'][0]['content'] == 'frozen'
        if streaming:
            events = [
                {'choices': [{'delta': {'reasoning_content': private}}]},
                {'choices': [{'delta': {'reasoning': 'abc'}}]},
                {'choices': [{'delta': {'content': gen.SELFTEST_SOURCE}, 'finish_reason': finish}]},
            ]
            content = ''.join('data: ' + json.dumps(e) + '\n\n' for e in events)
            return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=content)
        return httpx.Response(200, json={'choices': [{
            'message': {'content': gen.SELFTEST_SOURCE, 'reasoning_content': private},
            'finish_reason': finish,
        }]})
    ch = gen.channel('test', extra_body={'thinking': {'type': 'disabled'}})
    expected = len(private) + (3 if streaming else 0)
    if finish == 'stop':
        result = await gen.call_model('model', ch, 'frozen', transport=httpx.MockTransport(handler))
        assert result['raw'] == gen.SELFTEST_SOURCE
        assert result['reasoning_chars'] == expected
    else:
        with pytest.raises(gen.GenerationFailure) as caught:
            await gen.call_model('model', ch, 'frozen', transport=httpx.MockTransport(handler))
        assert caught.value.raw == gen.SELFTEST_SOURCE
        assert caught.value.diagnostics['reasoning_chars'] == expected
        assert private not in json.dumps(caught.value.diagnostics, ensure_ascii=False)


@pytest.mark.asyncio
@pytest.mark.parametrize('slot', ['kimi_k3', 'qwen_3_8_max'])
@pytest.mark.parametrize('success', [True, False])
async def test_thinking_probe_order_early_stop_and_cost_cap(
    monkeypatch: pytest.MonkeyPatch, slot: str, success: bool,
) -> None:
    calls = []
    async def request(model: str, ch: dict, prompt: str, **kwargs: object) -> dict:
        assert prompt == 'Output one line: print(1)' and ch['max_tokens'] == 64
        assert kwargs['require_complete'] is False
        calls.append(ch['extra_body'])
        return {'raw': 'print(1)' if success else '', 'http_status': 200,
                'reasoning_chars': 0 if success else 256, 'finish_reason': 'stop' if success else 'length'}
    monkeypatch.setattr(gen, 'call_model', request)
    result = await gen.probe_thinking({'slot': slot, 'model': slot}, gen.channel('zc_china'))
    expected = {'thinking': {'type': 'disabled'}} if slot == 'kimi_k3' else {'enable_thinking': False}
    assert calls[0] == expected and len(calls) == (1 if success else 4)
    assert result['confirmed_disabled'] is success
    assert result['full_attempt_limit'] == (2 if success else 1)
    assert result['selected_extra_body'] == expected
    assert 'raw' not in json.dumps(result) and 'print(1)' not in json.dumps(result['checks'])
