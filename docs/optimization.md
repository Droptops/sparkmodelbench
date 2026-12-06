# Optimization and verification report

## Results on the supplied Qwen4 route

On the frozen 51-run dataset, the supplied route shows 23 current Qwen rows.
Local Chrome 158 ran four warm-ups and 31 measured trials per version. The
times below sum synthetic input handlers through forced layout. The original
comparison uses the public JavaScript at `d0a2fcd`. Historical and revised
scripts use the same stylesheet in each experiment.

| Interaction | Public median | Previous revision `2a67199` | Revised median | Public → revised p95 | Public speedup |
|---|---:|---:|---:|---:|---:|
| 30 sorts | 411.7 ms | 206.4 ms | 194.8 ms | 569.6 → 253.2 ms | 2.11× |
| 18 actions across sorting, filters, history, models and charts | 311.8 ms | 148.6 ms | 154.7 ms | 398.0 → 176.2 ms | 2.02× |

The public sort path rebuilt 690 rows. The previous and revised paths retained
all rows and moved 561 and 498 respectively on every trial. The revised sorter
beat the previous one in 22 of 31 paired trials, with a median paired saving
of 11.1 ms. It keeps a longest increasing subsequence of already ordered rows.
An exhaustive browser check compared its placements with the minimum for
25,350 generated cases. In the mixed journey all 18 steps preserved the
checked URLs, visible content and ordered rows. Its revised median was
6.1 ms slower than the previous revision. Timing differences between reports
come from separate browser sessions. Repeat these rows with
`node scripts/benchmark-navigation.cjs result.json --sorts 2a67199` and
`--navigation` in place of `--sorts`.
[Sort trials](../artifacts/minimum-row-moves-windows.json) ·
[Navigation trials](../artifacts/navigation-sequence-windows.json) ·
[Minimum-placement proof](invariants.md)

Separately, the staged Pages build delivers the 52-run dataset as compact JSON.
On a simulated 10 Mbps gzip connection, the median cold visit to first table
fell from 264.9 to 253.4 ms (1.05×). At that rate the 77,551-byte response
body alone requires at least 62.0 ms. A 100× target against 264.9 ms allows
2.649 ms for the entire visit. These measurements keep all 52 runs available
to the page, including their drawer and chart data. The canonical data file
retains every byte. [Delivery experiment](#pages-dataset-delivery)

Sharing drawer markup and stylesheet declarations removed 51 physical lines
from those two parts of the application. The drawer comparison matched
52 published runs, 72 synthetic records and 24 history clicks. The stylesheet
comparison matched 39 screenshot pairs and 7,847 computed style and geometry
observations, including light and dark themes and both sides of the mobile
breakpoint. [Drawer comparison](../artifacts/drawer-equivalence-windows.json) ·
[Style comparison](../artifacts/style-equivalence-windows.json)

The family-anchor builder now retains running extrema and vote counts. On the
largest real family (31 rows), peak Python allocation for the reducer fell
from 4,328 to 1,848 bytes. Repeating those rows to 3,100 reduced peak
allocation from 254,552 to 1,880 bytes. Isolated timings on the seven real
families were 0.1335 and 0.1305 ms. Both implementations produced the same
anchors on 2,400 generated groups and byte-identical 51- and 52-run datasets.
[Allocation and timing trials](../artifacts/family-anchors-windows.json)

### Source size and verification at the PR checkpoint

The ten original production files now total 5,028 lines, down 351 from
5,379 (6.53%). The optional mirror adds 129 runtime lines. The Pages stager
adds 54 release-time lines, giving 5,211 across those components. Including
all tracked first-party Python, JavaScript, HTML, CSS and SQL, the baseline
was 5,754 lines and the revised tree contains 10,173. That count includes
tests, proof scripts and benchmark drivers. The 50% deletion target and
100× overall speed target remain open.

Windows passed 80 of 81 core Python tests. All six atomic-publication tests
passed on Linux, including the POSIX permission case skipped on Windows.
Seventeen frontend property groups passed alongside 270 differential sort
transitions and 152 native Back/Forward traversals. The Windows history
replay reproduced 68 old failures. Z3 discharged 17 scoped contracts,
including two binary64 contracts. All nine mirror tests passed on local
PostgreSQL 17.12. Both frozen cohorts rebuilt byte-for-byte. The cold
delivery experiment above isolates the change to dataset delivery. The
complete staged release and public page still need a matched cold comparison.
[History replay](bug-history.md) · [Proofs and witnesses](invariants.md) · [Mirror scope](neon.md)

## Qwen4 controls and chart hover after `6244d5f`

On the supplied route, the sum of 18 control handlers and their layouts fell
from **411.8 to 188.0 ms (2.19×)** against the public implementation. The
preceding branch measured 186.7 ms in the same run. Its advantage over the
public version was already present before the tooltip and tab changes.

| Local Chrome 158, 51 frozen runs, 23 visible rows | Public median | Previous branch median | Revised median | Public p95 | Revised p95 |
|---|---:|---:|---:|---:|---:|
| Navigation to first complete table layout | 93.3 ms | 88.8 ms | 87.6 ms | 104.8 ms | 103.5 ms |
| Sum of 18 control handlers through layout | 411.8 ms | 186.7 ms | 188.0 ms | 464.2 ms | 224.6 ms |
| 128 mouse moves on one chart mark through layout | 14.8 ms | 15.6 ms | 5.0 ms | 24.8 ms | 6.5 ms |

Each row uses 31 measured rounds per version, four warm-ups, six rotating
orders, and a foreground browser page on loopback. For initial layout, each
version served its matching HTML and JS. The control benchmark compares all
18 steps for visible rows, URL, sort headers, cells and charts. The hover test
dispatches synthetic moves and reads tooltip geometry after each move. It
excludes next paint. Tooltip content writes fell from 128 to one in every
trial. That count is distinct from the 2.96× public-to-revised latency gain.
Absolute times varied between sessions. Compare revisions within the same
row. [First layout](../artifacts/first-view-controls-windows.json) ·
[18 controls](../artifacts/navigation-controls-windows.json) ·
[Chart hover](../artifacts/chart-hover-windows.json)

A separate trusted-pointer experiment measured click through next paint. The
first chart open improved from **40 to 16 ms** at the median and from **64 to
32 ms** at p95. The first decode-mode switch measured 24 ms at the public
median. Of 31 revised first switches, 24 fell below Chrome's 16 ms reporting
threshold, so the revised median has no exact duration in this instrument.
[Trusted click trials](../artifacts/chart-input-controls-windows.json)

The first-layout result uses the shipping script and stylesheet URLs. The
interaction runs use the same application code and CSS fresh on every page.
A separate upgrade test populated Chrome's cache with the previous stylesheet.
At `99cd889`, the browser kept that sheet and placed the hovered tooltip at
y = 3,788 px in a 1,000 px viewport. With the new stylesheet URL, it fetched
the revised bytes once and placed the tooltip at y = 428 px. A test checks
the Git content prefix in both asset URLs on every run.
[Warm-cache upgrade and old-source replay](../artifacts/style-upgrade-windows.json)

To repeat a row, run `node scripts/benchmark-navigation.cjs result.json MODE 6244d5f`.
Use `--first-view`, `--navigation` or `--hover` for `MODE`.

Further layout experiments used the newer 52-run dataset as well. The two CSS
finalists changed the median 18-action total from 144.5 ms to 142.6 or
141.7 ms. The fastest changed six of 24 screenshot hashes and increased
first-view time. Applying `content-visibility` to cards shortened the initial
mobile page from 6,946 px to 4,283 px. A separate SVG background prototype
removed 257 elements and layout entries from the Qwen table, but changed
2,643–3,602 decoration pixels across four theme/history combinations. These
experiments left production table rendering in place.
[Layout trials, geometry, hashes and traces summary](../artifacts/css-layout-windows.json)

The card generator now shares its badge, glow and typography definitions.
Ten rendered card pairs across five datasets matched byte for byte. Running
the normal generator with the real logo and current data also produced identical
banner and social PNGs against `6244d5f` when the Windows default encoding
changed from UTF-8 to code page 1252. The earlier code raised a Unicode
encoding error with code page 1252. The runner now writes LF checksum
manifests, and the leaderboard builder publishes complete snapshots with an
atomic replacement. [Regression inventory](bug-history.md) · [Proofs and assumptions](invariants.md)

The ten original production files fell from **5,379 to 4,982 lines**, a net
reduction of **397 lines (7.38%)**. Adding the new Python/SQL mirror gives
**5,106 runtime lines**. Including all first-party Python, JavaScript, CSS,
HTML and SQL, the total rose from **5,754 to 9,115** with the tests, proofs
and benchmark drivers. Generated data, vendor code and submodules are
excluded on both sides. At most 2,689 lines in the original ten files would
meet the requested half-size target. The measured 18-action journey remains
well short of 100×.

The final Windows run passed 66 of 67 core Python tests. The one POSIX-only
permission test passed in a separate Linux run of all six publication tests.
The 15 frontend checks passed, as did 270 differential sort transitions,
16 scoped Z3 contracts and all six mirror tests against PostgreSQL 17.12.
The targeted Windows CI commands also passed locally. Hosted CI and a live
Neon connection remain unverified.

## Earlier matched Qwen4 measurements at `523efcc`

The comparison uses public JavaScript `d0a2fcd` and revised code `523efcc` on
the same frozen 51-run dataset. The supplied route starts with 23 visible Qwen4
rows. The ordinary regression suite also exercises the newer 52-run dataset.

| Local Chrome 158 measurement | Public median | Revised median | Public p95 | Revised p95 |
|---|---:|---:|---:|---:|
| Navigation to initial table layout | 91.7 ms | 86.4 ms | 106.1 ms | 96.6 ms |
| Sum of 18 control handlers and their layouts | 254.3 ms | 114.3 ms | 291.1 ms | 127.7 ms |
| First engine sort | 12.0 ms | 6.0 ms | 15.5 ms | 7.6 ms |
| First lossless filter | 2.1 ms | 1.9 ms | 3.0 ms | 2.2 ms |
| Return to all hardware tiers | 24.0 ms | 3.6 ms | 32.6 ms | 4.4 ms |

Across 31 rounds per revision, the 18-action median improved **2.22×**. The
first table layout improved **1.06×** on loopback in an already running browser.
The original and intermediate scripts used the HTML from before the early data
fetch. The revised script used its matching HTML. The CSS, machine, browser,
viewport and data were identical. The complete 18-step comparison found the
same URL, visible rows, sort headers, chart contents and cell markup at every
step. [First views](../artifacts/first-view-final-windows.json) ·
[Navigation trials and cache checks](../artifacts/navigation-final-windows.json)

The final HTML adds the script's Git blob prefix to its URL. This gives the
browser a fresh cache key on upgrade from the older script that fetched its
own data. A browser with that older script already cached executed the new
script and transferred the updated leaderboard once. The timings above use
the same application JavaScript before versioning its URL. The artifact records
both HTML hashes and the separate upgrade check. [Upgrade verification](../artifacts/early-data-windows.json)

First chart open with a trusted pointer click improved from **32 to 16 ms** at
the median and **40 to 24 ms** at p95. Of 31 first decode-mode selections, 26
on the revised implementation fell below Chrome's 16 ms reporting threshold.
This separate test includes the time to the next paint. [Trusted input trials](../artifacts/chart-input-final-windows.json)

Starting the revalidating JSON fetch in the document head also improved first
load in a paired experiment on the same application code. The loopback median
fell from 93.4 to 85.6 ms. Under simulated 40 ms latency, 10 Mbit/s down and
2 Mbit/s up, it fell from 840.7 to 778.9 ms. Each variant made one data
request per load. When the fixture changed its ETag, the application fetched
and displayed the changed leaderboard. A native preload experiment kept the
previous rows. The retained implementation uses the original `no-cache`
fetch policy. [Paired timings, request traces and freshness checks](../artifacts/early-data-windows.json)

The final ten production files contain **5,104 lines**, down **275 (5.11%)**
from 5,379. The optional database runtime brings the total to 5,228.
Counting tests, benchmark drivers, formal checks and other first-party source
as well, the total grew from **5,754 to 8,685**. Neither denominator reaches
the requested half-size target. The measured interactions also fall short of
100× overall. Historical replay and proof coverage are scoped to the cases
and preconditions listed in the audits.

## Incremental rendering at `be5ac72`

At `be5ac72` on the supplied Qwen4 route, an 18-action sequence of sorting, filtering,
search, history, tier and chart changes fell from **260.9 to 123.4 ms**
at the median (**2.11×**). The p95 fell from 319.6 to 152.1 ms. Each figure
is the sum of the 18 handler and forced-layout durations in one trial.
All three JavaScript revisions used the same HTML, CSS and 51-run dataset
in a local Chrome 158 browser. Each started with 23 visible Qwen4 rows.

| Median time | Public JS `d0a2fcd` | Prior branch `d31407b` | Revised JS |
|---|---:|---:|---:|
| Full 18-action sequence | 260.9 ms | 177.7 ms | 123.4 ms |
| First engine sort | 12.6 ms | 8.8 ms | 6.5 ms |
| First lossless filter | 2.2 ms | 2.0 ms | 2.1 ms |
| First package search | 3.5 ms | 2.9 ms | 2.9 ms |
| First history expansion | 17.4 ms | 11.3 ms | 11.4 ms |
| Return to all tiers | 24.7 ms | 16.8 ms | 3.7 ms |

The renderer keeps up to three distinct sets of visible rows per model and
hardware tier. A sort reorders the existing rows. Switching back to a recent
filter can reuse its table and chart. The first search for a package still
has to construct its matching table. The benchmark includes 31 trials per
revision and 1,674 timed state changes. All 18 states matched the public
implementation on the visible rows, cell contents, headers, charts and URL.
Run `node scripts/benchmark-navigation.cjs` to reproduce the comparison.
[Raw observations, source hashes and cache checks](../artifacts/navigation-windows.json)

On a fresh document, the public script took 94.2 ms at the median to produce
the first nonzero table layout with all 23 rows. The previous branch took
90.0 ms and the revised script took 91.5 ms. The measurement includes a
loopback data fetch in an already running browser. It explains why the
interaction gain does little for initial page load. Run
`node scripts/benchmark-navigation.cjs first-view.json --first-view` to repeat.
[First-view timings](../artifacts/first-view-windows.json)

In a separate trusted-pointer test on the revised script, first chart open
fell from **40 to 24 ms** at the median and **48 to 24 ms** at p95. The first
decode-mode change measured 24 ms at the public median. The revised median
fell below Chrome's 16 ms reporting threshold, with 25 of 31 observations
below that threshold. Each variant ran on loopback in a foreground headless
browser. These timings include the next paint. Chrome reports in 8 ms steps.
[Trusted input observations](../artifacts/chart-input-navigation-windows.json)

The ten original production files went from **5,379 to 5,100 lines**, a
reduction of **279 lines (5.19%)**. Including the optional database runtime
brings that revision to 5,224. The half-size target is 2,689. The
builder alone went from 847 lines at `d31407b` to 759. It avoids 17 scoring
calls per build on each frozen dataset. The 51-run and 52-run outputs both
match upstream byte for byte. Seventy-five generated full builds and 194
comparisons on accepted and rejected inputs also matched the previous builder.
The broader first-party count includes tests, benchmark drivers, proof
scripts and database code. To reproduce either count for a committed revision,
run the following from the repository root.

```python
from pathlib import PurePosixPath
from subprocess import check_output

def paths(rev):
    return check_output(["git", "ls-tree", "-r", "--name-only", rev], text=True).splitlines()

def lines(rev, files):
    return sum(len(check_output(["git", "show", f"{rev}:{path}"]).splitlines()) for path in files)

original = [p for p in paths("d0a2fcd") if PurePosixPath(p).suffix in {".py", ".js", ".css", ".html"}
            and not PurePosixPath(p).name.startswith("test_")]
for rev in ["d0a2fcd", "HEAD"]:
    all_source = [p for p in paths(rev) if PurePosixPath(p).suffix in {".py", ".js", ".cjs", ".css", ".html", ".sql"}]
    print(rev, lines(rev, original), lines(rev, all_source))
```

The three horizontal chart renderers now share their axes and layout. Their
SVG, captions and legends matched across 670 comparisons. The stylesheet
and card generator share repeated rules. All 34 screenshot pairs matched
pixel-for-pixel across the two generated card sizes and desktop/mobile views
in both themes. The CSS comparisons ran in memory with external fonts blocked.

The Python protocol, regression and runner suites passed 54 checks, including the
pinned Go grader. All 12 frontend property groups, 270 browser sort comparisons
and 84 model/viewport combinations passed. A separate native DOM property
checked 12,675 combinations on each of two move implementations, for 25,350
cases. All six mirror tests passed against local PostgreSQL 17.12
with 52 runs and 44 active runs. Hosted CI and live Neon remain unverified.

Ten scripted historical replays exercise missing publication rows, portable
reporting and protocol behavior. A separate replay compiles the old and fixed
Go graders against the identical candidate. The formal checks distinguish exact arithmetic from
binary64 rounding in the concurrency score. The new needle-capacity guard
rejects impossible requests before sampling. All 24 configured request
prompts retain their original bytes. All 24 exceeded their nominal context
budget under the pinned Qwen3 tokenizer and chat template. A request admitted
at an 18,432-token limit needed 21,145 tokens including its output reserve.
[Historical replays](bug-history.md) ·
[Proofs and counterexamples](invariants.md)

## Prior measurements at `d31407b`

The public Qwen4 route served the JavaScript from upstream `d0a2fcd` when checked.
The first optimization branch was `aa3c022`. The following local comparison uses
Chrome 158 on Windows, a 1440 × 1000 viewport and the same 23 visible rows in every
variant. Each of 31 measured rounds starts in a fresh document after five warmups.
The benchmark rotates the order of the three implementations.
The following three performance scripts serve `site/data/leaderboard.json` from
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

The measurements in this report use local builds. Public deployment is a
separate step following review.

## Pages dataset delivery

The Pages workflow stages the compiled site in a new directory. Its HTML fetches
a whitespace-compacted copy of the full dataset. The Raw JSON link and
`data/leaderboard.json` retain the canonical bytes. Serving the checked-out
`site/` directory directly continues to use the canonical file. The stager
derives both representations from one copied snapshot and rejects invalid JSON
before publishing the directory.

The Qwen route showed 24 rows from the 52-run dataset at `2a67199`.
Chrome loaded a fresh document and HTTP cache for each observation on loopback,
with 40 ms emulated latency and a 10 Mbps download limit. The timer stopped
after all 24 rows had nonzero table layout. Each encoding had three warm-up
pairs followed by 31 alternating pairs with identical JS and CSS.

| Data encoding | Canonical → compact bytes | First table p50 (ms) | First table p95 (ms) | Median paired savings (ms) |
|---|---:|---:|---:|---:|
| gzip level 6 | 90,507 → 77,551 | 264.9 → 253.4 | 284.8 → 267.2 | 9.4 |
| Brotli quality 5 | 64,563 → 59,104 | 243.4 → 235.9 | 259.8 → 256.6 | 7.1 |
| Uncompressed HTTP | 677,815 → 416,958 | 729.8 → 518.8 | 754.3 → 534.9 | 211.3 |

On December 6, 2026, a public HEAD request offering Brotli and gzip received
gzip and a 95,030-byte content length. The site's compression settings may
differ from the local encoder. [Public dataset](https://enntity.github.io/sparkmodelbench/data/leaderboard.json)

The release test independently compiles two generations of receipts. Fresh
loads, cache revalidation and forward upgrades each make one data request.
If previously staged HTML encounters an unmodified site that returns HTTP 404
or 410 for the compact file, it recovers with a second request for the
canonical file. Malformed JSON and HTTP 500 remain visible errors.

Run `node scripts/benchmark-data-delivery.cjs result.json` with the repository's
Playwright dependencies installed. The saved measurements include every trial,
source hashes and compressed sizes for both frozen datasets.
[Raw delivery measurements](../artifacts/data-delivery-windows.json)
