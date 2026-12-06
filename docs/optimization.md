# Optimization and verification report

## Current checkout

The public Qwen4 route served the JavaScript from upstream `d0a2fcd` when checked.
The first optimization branch was `aa3c022`. The following local comparison uses
Chrome 158 on Windows, a 1440 × 1000 viewport and the same 23 visible rows in every
variant. Each of 31 measured rounds starts in a fresh document after five warmups.
The benchmark rotates the order of the three implementations.
All three performance scripts serve `site/data/leaderboard.json` from
`d0a2fcd`. Ordinary browser regression tests serve the working tree. The
original fork's timing artifact is preserved as recorded. Its corpus is
identified retrospectively from the matching data blob in the two revisions.

The original warm-render benchmark, rerun separately on this machine, measured
11.8 to 8.3 ms for a full table render and layout (1.42× across 31 trials per
version). This older harness times the versions in separate batches.
[Warm-render results](../artifacts/frontend-benchmark-windows.json)

| Chart interaction | Public baseline | Previous optimization | Current | Speedup vs public |
|---|---:|---:|---:|---:|
| First open | 23.6 ms | 15.2 ms | 7.9 ms | 2.99× |
| First selection of a different mode | 14.05 ms | 2.2 ms | 2.1 ms | 6.69× |
| Revisit a mode | 14.4 ms | 1.5 ms | 0.8 ms | 18.0× |
| Close | 11.5 ms | 7.5 ms | 0.3 ms | 38.3× |
| Reopen | 18.6 ms | 9.7 ms | 1.0 ms | 18.6× |

These are median times for a synthetic click through forced layout. Each mode-
selection median pools the relevant modes. Individual trials, p95 values and
source hashes are in the [raw timing artifact](../artifacts/chart-transitions-windows.json).
Reproduce with `npm run bench:charts`. The cache holds at most five chart views
per rendered card and expires with the table when its inputs change.

In a separate input-to-next-paint test, Playwright sent trusted pointer input
to foreground headless Chrome. First chart open improved from **32 to 16 ms**
at p50 and **40 to 24 ms** at p95. The baseline first decode-mode switch was
24 ms at both percentiles. All 31 optimized first decode switches fell below
the browser's reporting threshold. Durations are quantized to 8 ms and the
configured reporting threshold is 16 ms. Missing durations retain that bound.
The artifact contains all 310 local interactions. Run
`node scripts/benchmark-chart-input.cjs` to repeat the measurement.
[Input timings](../artifacts/chart-input-windows.json) · [Event Timing API](https://www.w3.org/TR/event-timing/)

The build now reads UTF-8 metadata explicitly and writes canonical LF bytes.
On a Windows checkout with the system code page, the previous build split hardware
groups when reading labels containing “×”. The original 51 submissions compile to the
same 664,546 bytes as the upstream Git object, SHA-256
`33a1d41c8216a205b349e7eca11dd9d63e8ea9ba27510f93f0167b6e97da6d2c`.
The frozen fidelity corpus also checks out with the LF bytes used for its receipt hash.

During verification, upstream merged Vade at `6857d72`. This checkout includes
that submission. All 52 runs compile to the 677,815 bytes in the new upstream
artifact, SHA-256 `47f8ff656a774938eecd1b524339d758f478cc392d2f0ec2823a9c71533beb88`.
The active Qwen4 route now has 24 rows. The performance comparisons above use
the original 23 to preserve a matched workload.

The runner now resolves Git submodule paths and launches the pinned Python tools on
Windows. C4 retries an early wake until its measured start reaches the scheduled
offset. The pinned workloads, scoring weights and published scores are preserved.
All 52 Python checks passed with both pinned submodules and Go 1.26.11. They
comprise the nine original protocol tests, 38 generated properties and five
corpus or snapshot regressions. The six additional mirror
tests ran against a disposable local PostgreSQL 17.12 instance. Hosted CI and live
Neon are still unverified for this checkout.

The receipt audit found two stale sidecars in SparkQwen 0.9.0 Strict. Its
primary result matched the publisher's manifest, while its old sidecars still
described the previous run. The restored original files pass the manifest hashes.
All 102 available fidelity and needles summaries now match their sibling primary
results. Both dataset revisions retain their upstream output bytes. Boolean throughput
and malformed cache-count arrays now fail validation. Previously a JSON `false`
could earn verified cold-cache credit. [Receipt evidence](bug-history.md)

The browser compared the original 51 detail drawers and the updated set of 52,
270 sort transitions, chart caching across filters and navigation, and 84
model/viewport combinations. The 13 Z3 contracts
include a binary64 proof using the production quality formula. Seven scripted witnesses
include a valid shared display name that changes another family's fidelity score.
The historical audit also records the outcome of a pinned tokenizer check.
[Regression inventory](bug-history.md) · [Proofs and witnesses](invariants.md)

The ten original production files total **5,350 lines**, down **29 (0.54%)** from
5,379. Including the optional database runtime adds 124 lines for **5,474**.
Verification code and its raw observations are additional. Shared drawer tables and
card-layout parameters account for part of the reduction. Both card variants retain
byte-identical generated HTML, and the drawer grid matches at eight widths from
375 to 1,024 pixels. The half-size threshold remains 2,689 lines.
[Engineering brief and rewritten request](reframe.md)

Counting every tracked first-party `.py`, `.js`, `.cjs`, `.css`, `.html` and
`.sql` file includes tests, proofs and benchmark scripts. On that broader
definition the count grew from 5,754 lines to 7,978. Both counts exclude
generated data, receipts and upstream submodules.

## Earlier branch measurements at `aa3c022`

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
