# Ironclad A0 hardened-contract retest

Date: 2026-12-08. Both bots were generated or repaired through `generate_bot.py` with their assigned API configuration. No API credentials were written to this report.

## Changes

- `sdk.py`: resolves cards for `play_card`, `card_take`, and card shop purchases; classifies reward skip and shop leave; normalizes canonical MapGraph weights and case/alias spellings while preferring exact canonical keys.
- `verify_bot.py` and `test_sdk_and_verifier.py`: runs a same-floor reward → card selection → skip → repeated reward sequence, rejects reopening the same CardReward, and covers SDK action resolution, classifiers, MapGraph aliases, and a deliberately looping bot.
- `ALGORITHM_PROMPT.md`: documents exact action JSON shapes, `selectionScope`, SDK helpers, canonical map types, and mandatory anti-loop/shop/event rules.
- Both Ironclad bots pass the same synthetic verifier. DeepSeek passed without regeneration. GPT-6-Sol was regenerated, then repaired through the generator after validation exposed contract errors; its final implementation uses the action dictionary shape required by `choose_action` and tracks skipped card rewards per act/floor.
- `SimFlows.cs`: validates rest option indexes against the snapshotted option array before indexing. `SimProtocol.cs`: logs the complete exception when a tracked asynchronous action fails, preserving a stack trace for future diagnosis.

## Host exception diagnosis

The saved `SL2-IRON-002` trace identifies the failed action as `action_seq=128`, `decision_seq=128`, `awaiting=rest`, handle `rest_choose:HEAL`. Its terminal error is `ArgumentOutOfRangeException: Index was out of range`. `action_seq=123` is the preceding card-reward selection and committed successfully. The earlier host log did not retain the asynchronous task stack because `SimProtocol.Finish` reduced the exception to its message.

After the rest-index guard and stack logging were built, DeepSeek was rerun with the same seed and completed normally through Floor 18; the original exception did not recur. Therefore the out-of-range access is guarded and the regression was not reproduced, but the exact original throw site cannot be proven from the retained first-run evidence. The new stack logging will identify it if it recurs. No files under `ninefold/src/Core/` were changed.

## Live verifier

Both final bots passed `verify_bot --live --max-decisions 30`: `stopped` after exactly 30 decisions, as requested. The synthetic verifier reported 18 cases and 36 deterministic decisions for each.

## Same-seed A0 benchmark

All runs used `IRONCLAD`, A0, the named seed, a separate temporary trace directory, and a 240-second per-run deadline.

| Bot | Seed | Status | Outcome | Total floor | Bosses defeated | Decisions | Avg decision ms | Elapsed sec | Error |
|---|---|---|---|---:|---:|---:|---:|---:|---|
| DeepSeek Flash | SL2-IRON-001 | completed | defeat | 17 | 0 | 150 | 2.580 | 133.486 | — |
| DeepSeek Flash | SL2-IRON-002 | completed | defeat | 18 | 1 | 219 | 2.502 | 220.235 | — |
| GPT-6-Sol | SL2-IRON-001 | completed | defeat | 17 | 0 | 178 | 4.129 | 165.579 | — |
| GPT-6-Sol | SL2-IRON-002 | completed | defeat | 8 | 0 | 86 | 1.070 | 83.728 | — |

## Final checks

- `NuGetAudit=false make -C ninefold sim`: passed, 0 warnings and 0 errors; distribution DLL and script copies synchronized.
- `make -C ninefold test`: passed.
- Godot headless `arena_lobby.gd --check-only --quit`: exit code 0. Godot emitted its Sentry lifecycle initialization error during headless shutdown, but the requested check completed successfully.
- `ruff check backend` and `ruff format --check backend`: passed.
- Requested pytest set: 42 passed, 1 upstream Starlette/httpx deprecation warning.
- SHA-256 manifests matched before and after: 3,909 files in `ninefold/src/Core/` and 4 files in `data/userdata.template/`.
- No task-owned Ninefold, verifier, generator, or pytest processes remained. Unrelated user applications were left untouched.
- This workspace has no Git metadata, so Git status/diff could not be collected.
