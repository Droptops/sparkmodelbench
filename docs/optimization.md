# Optimization and verification report

Baseline: `d0a2fcda3cc0ac3bc47c1624867996a485964f63` (69 available commits).
Changes are on local branch `optimize/property-invariants`. This is a measured
improvement and verification pass, **not completion of the 100× speed, 50% deletion,
every-historical-bug or whole-program-proof targets**.

## Measured performance

The exact requested route is
`?model=Qwen4-35B-A3B&sort=engine&dir=desc&chart=0`, with 23 visible runs.
The checked-in [benchmark result](../artifacts/frontend-benchmark.json) compares
the original and modified scripts in Chromium 156.0.8078.79, at 1440×1000,
using five warm-ups followed by the median of 31 trials per operation.

| Operation | Baseline | Modified | Speedup |
|---|---:|---:|---:|
| Format 1,000 numbers | 17.0 ms | 0.4 ms | 42.50× |
| Generate model table HTML | 6.8 ms | 0.6 ms | 11.33× |
| Render table and force layout | 22.5 ms | 16.8 ms | 1.34× |
| Switch chart mode and force layout | 38.9 ms | 4.9 ms | 7.94× |

Number formatters are reused, row/header controls use one delegated listener,
and chart mode changes redraw charts without rebuilding tables. Repeated metric
cell markup is shared. Chart panels are scoped by hardware tier; metadata in
chart tooltips is escaped before it becomes HTML.

These are local warm interaction measurements, not cold navigation/network
latencies, GPU inference acceleration, Neon query performance, or a 100× overall
speedup. Small timings are subject to timer resolution and machine load.
External fonts are blocked consistently during checks.

```sh
npm ci
npx playwright install chromium  # optional if /usr/bin/chromium exists
npm test
npm run test:browser
npm run bench:frontend -- d0a2fcd
```

`CHROMIUM_PATH` can select a different executable. Browser checks compare six
routes against the baseline, including row order and visible content, and test
drawer/back navigation, sorting, filters, all chart modes, theme, modal,
same-model cross-tier charts, tooltip injection, and mobile table scrolling.

## Code-size accounting

Count physical lines in the original first-party `.py`, `.js`, `.css`, and
`.html` files, excluding `test_*.py`, submodules, and generated data:

- `site/app.js`: 1,681 → 1,643 lines (38 removed; 2.26%).
- `leaderboard/build.py`: 782 → 843 lines (validation adds 61).
- Other original source files: unchanged, including asset-generation code.
- Original first-party source total: 5,379 → 5,402 lines.
- Optional Neon Python/SQL runtime adds 124 lines; tests, proof models and
  verification scripts add further maintained code.

The codebase is **not half its previous size**. No benchmark lanes, receipts,
archived runs, styles, or features were removed to manufacture that result.
Deleting those would remove behavior or evidence. A broad rewrite is not
justified by this pass's equivalence checks.

## Correctness evidence

- All 9 original protocol tests pass.
- 33 Hypothesis properties cover discovered Python regression surfaces, including
  six runner/pinned-grader properties added in the second pass.
- 12 frontend property groups cover thousands of generated cases.
- Browser sort checks cover 270 differential transitions across nine routes.
- 6 optional Neon/Postgres tests passed against local PostgreSQL 17, including
  actual SQL roundtrips, repeated imports, rollback and history/query isolation.
  Three DB tests explicitly skip when `TEST_DATABASE_URL` is unset.
- 12 Z3 exact-arithmetic contracts return `unsat` for their negations.
- All 51 submitted runs validate; rebuilding the compiled leaderboard produces
  the exact original bytes. Scoring policies and protocol workloads are unchanged.
- CI now runs the original tests, generated properties, browser checks, scoped
  proofs and PostgreSQL integration tests. The updated hosted CI has not run yet.

Ingestion rejects nonfinite/negative measurements, impossible pass counts,
invalid quality overrides, missing metadata, invalid memory sizes, and metadata
that cannot be serialized as strict JSON. This does not constitute a complete
JSON schema validator. The low-level scoring functions assume valid inputs.

The second pass also rejects incomplete count pairs that previously defaulted
into impossible aggregates, string/boolean fidelity token counts, and nonstring
grouping keys. `--check` now serializes the final derived payload too: finite
inputs can overflow during median or ratio calculations, so per-input finiteness
alone is insufficient. Both checking and writing reject those artifacts without
overwriting the prior output. All 51 existing runs retain identical output.

The actual unchanged pinned Go ledger acceptance suite now runs against generated
candidate empty-account behavior using Go 1.26.11. It accepts the historical
`ErrInvalid`/`ErrMissingAccount` alternatives (including wrapping), and rejects
unrelated/nil errors or forbidden balance mutations. This verifies the grader
regression without claiming that arbitrary model-generated ledgers are correct.

A second sort-only rendering prototype was discarded after a controlled rerun
showed 1.27× improvement at the cost of more code. See the
[experiment record](performance-experiments.md). The production frontend and
reported first-pass benchmark remain unchanged.

Read the [historical regression inventory](bug-history.md) for fix-to-test
mapping and coverage gaps, and the [invariant audit](invariants.md) for theorem
preconditions and six reproducible counterexamples. In particular, winner
reselection, omitted-depth incentives, nested thinking tags, and the
always-thinking heuristic remain policy/protocol issues with concrete witnesses.
No claim is made that every historical bug or implicit invariant was discovered.

## Neon and delivery limits

The [Neon integration](neon.md) is an optional transactional snapshot mirror;
it is not wired into the static frontend or represented as a speed improvement.
It preserves every run and all compiled metadata. Live Neon remains unconnected;
account provisioning, TLS and service latency have not been tested.

The GitHub connector reports read access without push permission on
`Enntity/sparkmodelbench`. Changes are available in the local checkout for review;
the public site has not been deployed or modified.
