# Algorithm Foundation upgrade

Completed the Protocol 0.4 observation additions, deterministic per-algorithm
fingerprints, reusable Python helper SDK, reference algorithm template, and bot
verifier.

## Implementation

- ninefold.sim now exposes the act map graph, event context, owned relic and
  potion descriptions, richer master-deck card metadata, shop entry types and
  item metadata. Localized presentation fields are removed from canonicalDigest
  while rule-relevant fields remain.
- Algorithm fingerprints include the shared base.py, sdk.py, and heuristic.py
  modules that exist, the bot module, and recursively imported relative bot
  siblings. Unrelated bot files do not affect another bot's hash.
- sdk.py provides observation context, combat intent and threat helpers,
  Chinese card/effect text feature extraction, action and selection utilities,
  map path analysis, deterministic random streams, decision builders, fallback
  behavior, and the BaseArenaBot hook class.
- verify_bot checks algorithm metadata, synthetic legal decisions and
  determinism, with an optional bounded live headless match. The template
  demonstrates a single-file algorithm outside the live bot registry.
- Added unit and live integration coverage for the new contracts.

## Constraints and verification

- SHA-256 manifests were recorded before and after for ninefold/src/Core/
  (3,909 files) and data/userdata.template/ (4 files). The comparison found
  zero changed files in either protected directory. The manifests are
  /tmp/sl2-core-before.sha256, /tmp/sl2-core-after.sha256,
  /tmp/sl2-userdata-before.sha256, and /tmp/sl2-userdata-after.sha256.
- ninefold.sim remains managed .NET 9 C#. The change adds no P/Invoke or OS
  font paths. Bundled font use remains under zhs.
- The managed build completed with 0 warnings and 0 errors. The copied
  distribution DLL matched the build output by SHA-256.
- The headless simulator flow test passed. The observation, speed determinism,
  and headless strict replay tests passed again on the final DLL.
- Ruff checks and format checks passed.
- Targeted SDK and algorithm tests passed, 33 tests total.
- The synthetic verifier covered 18 cases and 36 repeated decisions.
- The live verifier reached the 20-decision limit on the final DLL. Average
  decision latency was 0.212 ms, with a maximum of 0.406 ms.
- Full backend pytest passed, 142 passed, 3 skipped and 2 deselected.
  Pytest reported one Starlette TestClient dependency deprecation warning.
- The host exposes 15 distinct legal action kinds. The synthetic matrix covers
  all 15 and the five selection screens.
- All engine checks ran headlessly. The final process check found no leftover
  Ninefold or pytest processes.

The enriched rule fields change the canonical digest input. Strict replay
verification used traces recorded with the enriched host.

The workspace directory is not recognized as a Git repository, so Git status
and a final Git diff are unavailable.

## Recovery verification — 2026-12-08 (Asia/Shanghai)

The interrupted session's implementation was inspected and preserved; no
additional source changes were necessary. The managed build (0 warnings,
0 errors), distribution DLL comparison, simulator flow test, Ruff checks,
and full headless backend suite were rerun successfully. The backend suite
finished in 510.30 seconds with 142 passed, 3 skipped, and 2 deselected,
including headless strict replay and the built-in/template synthetic checks.

The live verifier passed again with 18 synthetic cases, 36 repeated synthetic
decisions, and 20 live decisions. From the workspace root, use
`PYTHONPATH=backend .venv/bin/python -m sl2_arena.agents.verify_bot heuristic --live --max-decisions 20`
because this virtual environment does not have the backend package installed.
All build, engine, and pytest invocations used the required five-variable
`env -u` prefix; no visible GUI was launched.

Final per-file SHA-256 comparison against both the original and recovery
baselines confirmed zero changes across all 3,909 Core files and 4 template
files. Recovery manifests are `/tmp/sl2-core-recovery-before.sha256`,
`/tmp/sl2-core-recovery-after.sha256`,
`/tmp/sl2-userdata-recovery-before.sha256`, and
`/tmp/sl2-userdata-recovery-after.sha256`. The final process check found
zero Ninefold or pytest processes.
