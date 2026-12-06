# Historical regression inventory

Baseline: `d0a2fcd` (`main`, 2026-12-06). The available Git history contains 69 commits,
including merges. The audit reviewed the complete commit list and changes to first-party
Python, frontend code, protocol settings, submodule pins, and corpus data. This is an
inventory of discoverable fixes, not a claim to know private incidents, deleted branches,
or every bug ever fixed in the upstream projects.

Run generated regression checks with:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m unittest test_properties test_runner_properties -v
```

The runner properties execute `run.main` with isolated upstream I/O, actual CLI
parsing, and real receipt/card/checksum writing. They do not modify benchmark pins,
protocol settings on disk, or serving requests. The Go property requires Go 1.26 or
newer and initialized submodules; set `GO_BINARY=/absolute/path/to/go` when the
compiler is not on `PATH`. Missing compilers produce an explicit skipped test.
Locally all seven runner/grader tests passed using Go 1.26.11, including the
unchanged pinned acceptance grader against generated candidate behavior.

To replay the Go grader correction, set `GO_BINARY` to a Go 1.26+ executable
and run the same property on each historical pin. Both Git objects must be
present in the initialized submodule. The fixture reads their sources with
`git show` and compiles only in a temporary directory.

```sh
RIGMARK_LEDGER_PIN=parent .venv/bin/python -m unittest test_runner_properties.PinnedLedgerGraderProperties
RIGMARK_LEDGER_PIN=fixed  .venv/bin/python -m unittest test_runner_properties.PinnedLedgerGraderProperties
```

On Go 1.26.11 the parent (`ea6788ff`) failed with exit 1 on an empty source
account returning unwrapped `ErrMissingAccount` with no state change.
The fixed pin (`452be9d2`) accepted the identical candidate and its suite
exited 0. Returning `ErrInvalid` with no state change passed on both pins.
Two negative controls on the fixed grader each exited 1. Creating the empty
account produced `empty account created`, and updating an existing account
produced `alice balance mutated`.

Hypothesis uses a deterministic profile (60 examples per property by default), shrinks
failures, and stores local replay information in `.hypothesis/`. Tests exercise production
functions; protocol endpoints are mocked to vary responses without requiring a GPU.
The existing integration suite remains `python -m unittest test_protocol` and requires
the pinned submodules. Generated tests are empirical evidence, not formal proofs.

## Fixes and their executable contracts

| Historical change | Regression contract | Evidence / boundary |
|---|---|---|
| `385992b` table width | On identical rows, horizontal travel stays within one CSS pixel of the corrected stylesheet. Overflowing tables allow scrolling and expose the entire final column. | `checkTableLayout` in `tests/frontend-browser.cjs` compares every model route at 12 viewport widths from 360 to 1600 CSS pixels. |
| `2f7eb7c`: incomplete C4 streams incorrectly considered complete | Vary DONE marker, visible output, prompt usage, finish reason, and output-token count independently; retain all four distinct receipts | `C4Properties.test_incomplete_streams_keep_receipts_and_cannot_be_complete`; actual scheduling checked only for nonnegative delay |
| `2f7eb7c`: repeated lane names and portable comparisons | Duplicate lane names fail before output or network activity | `RunnerProperties.test_duplicate_lanes_are_rejected_before_any_network_or_output`. The original integration test preserves partial streams across lanes. |
| `a859954` introduced cache reporting. `9a1004e` corrected the portable prefill label. | Verified cold-cache evidence requires observations of zero cached tokens. A skipped portable prefill lane is labeled chat-only. | The cache property in `SubmissionProperties` and portable reporting property in `RunnerProperties` cover the two cases. The portable property fails on the parent of `9a1004e`. |
| `f2784ff`: cap prefill at 256K and preserve output reserve | Generate contexts around every configured depth + eight output tokens and arbitrary large contexts; exact prefill requests stay within 256K; portable mode never calls the token-ID endpoint | Three `RunnerBoundaryProperties` prefill properties execute the real orchestration with a recording upstream |
| `185193b` / merge `2b9ce8c`: increase task budget 180→300 seconds | Actual default run forwards 300 seconds/8192 tokens; generated budgets and effort modes reach the quality CLI unchanged | `RunnerBoundaryProperties.test_quality_forwards_budget_and_output_cap_to_real_cli_boundary` and the default-run property; this proves forwarding, not model completion |
| `3347a31`: run fidelity last by default | Run every default lane, injecting a failure into each lane in turn; fidelity is always last and optional concurrency stays absent | `RunnerBoundaryProperties.test_default_run_uses_300_second_budget_and_fidelity_last_despite_lane_failure` |
| `a6eaf61` / merge `144d125`: allow `ErrMissingAccount` alongside `ErrInvalid` for empty account names | Compile the pinned Go evaluator/API with a reference-derived candidate. Vary error identity, wrapping depth and state mutation. | The historical replay above fails on the old grader and passes at the corrected pin. The fixed grader still rejects each mutation. |
| `82d04aa`: needles context check omitted output reserve | Generate depths, reserve sizes and context limits immediately above/below the boundary; no request if depth + reserve exceeds limit | `NeedlesProperties.test_output_reserve_is_included_at_context_boundary` |
| `8d1730b`: echo logprobs unsupported by some engines | First supported mode wins; later chunks reuse it without repeated failed attempts | `FidelityProperties.test_fallback_selects_first_supported_mode_and_reuses_it` |
| `6a1c9a7`: short chunks exceeded 1,024 prompt-logprob tokens | Every frozen short prompt fits 1,024 tokens under the pinned Qwen3-4B-Instruct-2507 tokenizer | The offline token-cap check below measures both corpus revisions. |
| `9dc93e7`: stale README chunk count | The README and visible short-bucket label agree with the identified frozen corpus. An unknown corpus has no displayed chunk count. | The README property caught [12, 46] in the parent revision and passed [46, 46] at the fix. Of 52 runs, 36 report 46 short chunks and the current digest. Of these, 35 have raw sidecars with 46 short records. SparkQwen Spark 0.9.1 has only its primary result for this lane. The other 16 report unsupported fidelity. Browser cases also exercise the historical 12-chunk corpus and unknown or absent digests. |
| `171211a`: Strict mislabeled as lossless | A receipt naming a pinned, documented quantized derivative cannot claim unmodified official weights. | The label check in `ReceiptProperties` fails on the parent of this commit and passes at the fix. It covers both pinned derivatives below. |
| `18b2bc5`, `0e679b4`: replaced Strict and Spark measurements | When both forms are present, the raw fidelity or needle receipt summary agrees with its lane in `result.json`. | The sidecar check in `ReceiptProperties` found two mismatches at the Strict replacement. It also rejects a synthetic mix of the earlier Spark sidecars with the replacement Spark result. |
| `a90736b`: Atlas artifact grades confused with conversation completion | Explicit unedited quality counts agree with the number of artifacts whose receipt says `passed`. The builder preserves each task's independent `finished` flag. | The annotation check in `ReceiptProperties` fails on the parent and passes at this commit. A generated `SubmissionProperties` test varies both flags independently. |
| `3347a31`: SGLang OpenAI API omits prompt logprobs | Echo, prompt-logprobs and native SGLang representations yield identical token sequences and NLL; generated output never enters prompt NLL | Three format/scoring properties in `FidelityProperties`; fallback property includes all three modes |
| `0272c09`: SGLang 32K allocation threatens local unified memory | Guard exactly local SGLang endpoints below memory threshold; do not infer remote host memory from client memory | `FidelityProperties.test_memory_guard_only_applies_to_local_sglang_under_threshold`; tests policy, not an actual 32 GiB allocation |
| `977a325` introduced the NLL scoring lane | Absolute-drift penalty is symmetric and cannot improve with increasing drift | `ScoringProperties.test_fidelity_penalizes_absolute_drift_symmetrically` caught a one-sided mutation. The parent revision had no NLL scoring function. |
| `385992b`: relative family normalization and always-thinking fairness | A package that sets the family's decode anchor earns full decode credit. Adding a faster family with a different display name preserves the original family's published anchors and rows. Slower always-thinking token streams cannot gain C4 points. | `ScoringProperties.test_disjoint_family_and_display_preserve_published_runs` builds generated receipts with two to five versions of one package and checks both anchor maps, scores, order and history links. The same class tests input reversal and always-thinking fairness. |
| `2052cc9`: archived packages disappear or distort presentation | Every generated run survives packaging; exactly one winner; equal-score ties use newest date; archived links target the winner | `ScoringProperties.test_packaging_preserves_every_run_and_selects_newest_equal_score`; does not assert winner stability after a second normalization pass |
| `59de0fd`: four community runs lost during integration | Every run ID from an earlier mainline leaderboard snapshot retains its source entry | The publication-history test finds all four losses on the parent and passes after restoration. |
| `d0a2fcd`: published leaderboard omitted newly merged results | Every current source entry appears exactly once in the compiled leaderboard | The publication-history test finds both missing rows on the parent and passes at the rebuild. The packaging property also varies input cardinality. |
| New validation fixes in this branch | Reject missing required fields, nonfinite/negative measurements, impossible counts and invalid overrides | Four generated submission rejection properties |

### Replaying historical fixes

Run `python verification/replay_bug_fixes.py` in a checkout containing the
historical commits. The protocol and scorecard cases use examples from generated properties.
The two publication cases check the complete sets of IDs in the actual Git snapshots.
Each check failed on the parent of the named fix, then passed at the fix and
in the current tree. The protocol tests use local fixtures for HTTP and memory readings.

| Fix | Input | Observation on the parent |
|---|---|---|
| `9a1004e` | Two skipped prefill depths on a chat-only endpoint. | The scorecard blamed the declared context limit and displayed a measurement header. The corrected scorecard identifies the chat-only skip. |
| `2f7eb7c` | A stream finishes at 400 tokens with visible output and a DONE marker. Its reported prompt count is zero. | The capture marked all four streams complete. The earlier 40 generated examples missed this case. The example now runs every time. |
| `82d04aa` | Depth 128, eight tokens reserved, context limit 135. | The needles lane sent one request. |
| `8d1730b` | Three short chunks, only prompt-logprobs supported at the completions endpoint. | Fidelity reported the lane unsupported. |
| `3347a31` | Three short chunks, only the native SGLang endpoint supplies prompt logprobs. | Fidelity reported the lane unsupported. |
| `0272c09` | Local SGLang, 16 GiB available, short and long chunks eligible by context. | Both chunks reached the scorer. After the fix only the short chunk reached it and the long receipt recorded a skip. |
| `59de0fd` | Compare retained source entries with every earlier leaderboard snapshot on the first-parent history. | Atlas PR483, Nosia, Runtime Notes DFlash and Runtime Notes MTP had disappeared from source. The fix restored all four. |
| `d0a2fcd` | Compare every current source entry with the ID counts in the compiled leaderboard. | The submitted Nosia v2 and CoolCriSyS runs were missing from the published rows. |

The same replay runs each revision's `run.py` with its own `protocol.json` and records the
upstream requests. With a 1,048,576-token context, the parent of `f2784ff` requested five
depths through 262,144 by default. Adding `--extended` sent two more at 524,288 and
1,048,568, with three pairs per depth. The fixed and current runners send the five default
requests and reject `--extended` before making a request. The quality command received
`--seconds 180` on the parent of `185193b` and `--seconds 300` at the fix and in the
current tree. All three passed `--max-output-tokens 8192`. The fixture records the
grader command without running a model.

For the NLL feature, deliberately removing `abs` in the working scorer made an
equal 0.06-nat drift above and below 1.0 earn 2.5 and 4.0 points respectively.
The symmetry property rejected the mutation and passed on the production function.

The family-normalization property caught two isolated mutations on a fixture with
two 1 tok/s versions in family A and a 101 tok/s run in family B. Restoring the
decode formula from the parent of `385992b` gave the current A run 0.1 of its
12 decode points. Pooling the serving anchors across families changed A's
published decode anchor from 1 to 101 tok/s. The unmodified builder passed all
60 generated examples. A shared display name has different semantics, documented
in [the invariant audit](invariants.md).

Frontend coverage is in `tests/frontend-properties.test.cjs` (`npm test`) and
`tests/frontend-browser.cjs` (`npm run test:browser`). It includes generated URL
roundtrips, filter partitions, package-history isolation, six baseline route DOM
comparisons, drawer/back behavior, and mobile table scrolling. These cover the
URL/history surfaces introduced in `a3e0b42` and `2052cc9`.

The original page at `9dc93e7` needed 47 pixels of horizontal scrolling for
Ling-3.2-air and 9 for Qwen3.8-27B at a 1199-pixel viewport. Both tables fit
at `385992b`. With the same ERNIE rows and a 360-pixel viewport, the parent
stylesheet needed 917 pixels of scrolling and the corrected stylesheet needed
739. The generated property failed on the parent stylesheet and passed on all
84 model/width combinations in Chrome 158 on Windows with external fonts
blocked.

Additional generated contracts cover seeded two-hop uniqueness, nonnested thinking
exclusion, rejection of ambiguous prompt-token probability slots, token-weighted NLL
aggregation, and bounded/monotone quality and recall scores over valid count domains.

### Offline token-cap check

With Python `tokenizers==0.22.2` and a local copy of `Qwen/Qwen3-4B-Instruct-2507`'s
`tokenizer.json` from revision `cdbee75f17c01a7cc42f958dc650907174af0554`, run
`python verification/check_corpus_token_cap.py /path/to/tokenizer.json`. The check
verifies the tokenizer SHA-256, disables padding and truncation, and encodes each
short prompt with special tokens enabled. At the parent of `6a1c9a7`, all 12
short prompts exceeded the cap at 1,612–2,754 tokens. After resegmentation the
46 prompts were 372–807 tokens. The 807-token prompt exceeds the historical
commit title's 800-token figure and fits the 1,024-token endpoint limit. Other
tokenizers and server-side prompt wrapping require their own measurements.

### Checkpoint and receipt provenance

The label check uses exact submitted model IDs and revisions. Both model cards
identify their weights as quantized derivatives of the upstream Qwen model.
SparkModelBench reserves the lossless label for unmodified official checkpoint
weights. The cards establish checkpoint lineage. The appliance's model ID,
deployed weights, hardware and actual benchmark execution remain self-reported.
[RadixArk pinned card](https://huggingface.co/RadixArk/Qwen4-35B-A3B-NVFP4/blob/7d83fac3c8f038eebf69d6373e332853fb5001a7/README.md) ·
[Enntity pinned card](https://huggingface.co/Enntity/Qwen4-35B-A3B-NVFP4/blob/1b897f6298f069b4c738eed6fb00499cdb82ea90/README.md)

At `18b2bc5` the Strict package switched to official FP8. The updated
`result.json` reported short, long and overall NLLs of 1.315623, 0.607255
and 0.915244. Its old fidelity sidecar reported 1.326288, 0.616508 and
0.925111. Each of the three buckets differed in `mean_nll`, `ppl` and `wall_s`.
The old needles sidecar reported 144.94 seconds against the new result's
173.98 seconds. The other four differences were `wall_s` at depths 16K, 32K,
64K and 128K. Both receipts recorded 24 of 24 needle answers correct.

The source linked in Strict's entry contains the matching complete raw receipts.
Its primary result matches the submitted Git blob byte for byte, including
trial `qwen4-35b-a3b-20261204-strict` and checkpoint revision
`4d35041fcd017a5608bd83bb65388757919d029c`. The two sidecars were
restored from those original bytes. All three SHA-256 digests were verified
against the publisher's manifest at that source revision.
[Strict source receipts](https://github.com/Enntity/sparkqwen/tree/82aef8363f2ae61251fd585637b9cd2b496d02db/results/2026-12-04-qwen4-35b-a3b/raw/strict) ·
[SHA256SUMS](https://github.com/Enntity/sparkqwen/blob/82aef8363f2ae61251fd585637b9cd2b496d02db/results/2026-12-04-qwen4-35b-a3b/raw/strict/SHA256SUMS)

| Strict file | SHA-256 |
|---|---|
| `result.json` | `d60d88fa01a2cf6d0ea16cb851751c12cb4e41a1586519d3f49858f35cc447f0` |
| `fidelity.json` | `8c4efae290bb24daed31803e7799a21a7a450e73ccdf01a07f0b44bd69bc3992` |
| `needles.json` | `811481ae34dbf90aa4dc8db26edcafc318422ba54d9a799291220899a6457f9d` |

The 51-run baseline has 50 available sidecar/primary pairs in each lane.
The current 52-run snapshot has 51 per lane, and every available pair agrees.
The 51-run build matches `d0a2fcd:site/data/leaderboard.json` byte for byte.
For the Spark replacement at `0e679b4`, the primary result, fidelity and needle
files all match their original source and SHA-256 manifest. A coherent older
measurement can also pass these consistency checks.
[Spark source receipts](https://github.com/Enntity/sparkqwen/tree/9010cbebc9e55d3c7a39e0446c9f18b36f3e1085/results/2026-12-04-qwen4-35b-a3b/raw/spark)

In Atlas PR #483, nine of twelve artifacts passed. Six of those conversations
finished. The other three passing artifacts came from `python-expiry`,
`go-worker-pool` and `go-transfer-ledger`. The revised annotation agrees with
the recorded flags. Independent re-grading would require the task artifacts and grader.

## Changes after the 51-run baseline

`git rev-list d0a2fcd..6244d5f` returns 17 reachable commits, including the
Vade submission and its two integration merges. The following audit covers the first-party fixes in
that range. Run `python verification/replay_bug_fixes.py` for the builder,
scorecard, schedule and sampler examples. It executes each historical parent,
the fixing commit and the working implementation. It also runs the Windows
encoding example on Windows.

| Change | Property and observed historical behavior |
|---|---|
| Submission metadata and thresholds, `fc7d132` | `SubmissionProperties` generates blank or non-string required fields, invalid memory capacities, nonfinite metadata and measurements, impossible counts and overrides. The parent compiled a whitespace-only display label, zero GiB of memory, nested infinity, negative decode speed, and two passes out of one. It accepted one quality pass with zero tasks and a claimed passed task absent from the grade. The fixed and working builders reject these examples. Valid selected task names still annotate their matching grades. |
| Missing counts, grouping and derived overflow, `aa3c022` | On the parent, the loader accepted a string pass count without a total, a fractional fidelity token count and an array as the package name. Two individually finite NLLs of `1e308` overflowed their median, yet `--check` returned success. The same generated contracts reject these inputs at the fix and in the working tree. Both build modes return failure on the overflowing median and leave the previous output intact. |
| Windows executable paths, pin lookup and test server, `45dbf4b` | On Windows, the parent's Git tree path used a backslash and exited 128. Its two extensionless executable commands both returned WinError 193 on `--help`. The fixed and working path expressions resolved the pin, and both CLI prefixes ran their real help commands. Requests to `/`, `/app.js`, `/data/leaderboard.json` and a missing file returned 403/403/403/403 on the parent test server and 200/200/200/404 on both successors. The generated receipt-bundle property below exercises the runner's filesystem boundary. |
| Canonical build bytes and staggered starts, `bfb41b0` | The real CLI property writes UTF-8 metadata and compares the entire output against LF-terminated UTF-8 JSON. With UTF-8 mode disabled on Windows, the parent failed for `Δ漢`. The fix and working tree passed. The end-to-end C4 property uses four real worker threads with independent clocks and generated early returns from sleep. For deadlines 0/1/2/3 seconds, a half-duration first sleep produced receipt starts 0/0.5/1/1.5 on the parent and 0/1/2/3 on both successors. |
| Receipt mismatch, boolean speeds and cache evidence, `4ac18cb` | The Strict provenance check above identifies the two mismatched historical sidecars. Independent properties now exercise boolean decode speed, typed counts on both cold and replay samples, and scorecard evidence. The parent accepted `false` speed and replay counts `[0.0]`. Its scorecard called cold counts `[false]` verified. The fixed and working loaders reject the malformed lane and the scorecard calls that evidence unverified. |
| Unique-token domain, `2505e63` | The parent accepted a negative requested count as an empty result. Asking for two tokens from a one-token range reached the random sampler. The fix and working code raise `ValueError` before any draw in both cases. A recording sampler stops the invalid historical experiment on its first draw. |
| Wrong chart panel and tooltip text, `fc7d132` | The current frontend properties vary engine text across all five modes and render the same family into two panels. In a compatible VM running the historical decode chart, the benign label `Engine <em>v2</em>` became markup after decoding the SVG attribute. Drawing the second tier overwrote the first and left the second empty. The fix and working code preserved literal text and both panels. |
| Retained charts and navigation, `4e613dc`, `be5ac72` | The browser checks preserve table identity across chart switches, restore tooltips after reopening, and invalidate chart data on history changes. The sort differential compares 270 transitions across nine routes with the earlier renderer. The DOM ordering property enumerates 25,350 cases across both move APIs, including retained headers, removals and previously detached nodes. These are equivalence checks for performance changes. There is no historical claim that every sort or filter produced incorrect rows. |
| Fetch and cache upgrade, `523efcc`, `6244d5f` | The HTTP fixture checks conditional requests, published updates, unchanged content, errors, and the project subpath. A preload-only experimental variant served an old marker after the data changed. The shipped revalidating fetch showed the new marker. A verified warm cache containing the older unversioned script loaded the new script and requested the changed data once after the versioned-URL fix. The artifact records this upgrade and the stale preload control separately. [HTTP transcripts](../artifacts/early-data-windows.json) |

`ae55fea`, `6857d72` and `95c1b64` add or merge the 52nd submission.
`d31407b` pins timed comparisons to the original 51 runs while browser smoke
expectations follow the active rows in the supplied data. `aae113d` adds
timing evidence. `458203b` adds historical regressions. The optional mirror in
`fc7d132` adds a new backend with six local properties and integration tests.
The scoring consolidation in `95418b7` has generated arithmetic contracts
and a byte-identical snapshot check. The fidelity consolidation in `2505e63`
preserves recorded behavior. These changes establish compatibility or add a
capability. They do not identify a distinct earlier production error.

### Windows receipt encoding and checksum verification

`RunnerBoundaryProperties.test_unicode_receipt_bundle_verifies_exact_bytes_and_nested_paths`
runs the production quality orchestration with local grader receipts. It varies model
labels, UTF-8 failure text, nested directory names and binary artifact contents. On
Windows with Python UTF-8 mode disabled, the parent of `45dbf4b` misread the quality
field `Δ漢`, could not write a card for model `org/漢`, and could not encode a manifest
containing a nested CJK filename. With ASCII names, the old manifest used backslashes.
The fix preserved UTF-8 and recorded forward-slash relative paths. The property
compares every listed digest with the corresponding original file bytes.

The separate fix in `60dd09b` covers the manifest's line endings. GNU coreutils 8.32
on Windows read the carriage return in each CRLF record as part of the filename.
The README's `sha256sum -c SHA256SUMS` returned 1 on three generated bundles at
`45dbf4b`; converting only the manifest to LF returned 0 for all three. On
`60dd09b` and the working runner the original manifests verified directly. Run
`python -X utf8=0 verification/replay_bug_fixes.py` on Windows for both historical
controls. The property also invokes `sha256sum` when it is on `PATH`.

## Additional regressions reproduced after `6244d5f`

| Fixed behavior | Negative control and executable check |
|---|---|
| Exact family links and complete family tabs (`99cd889`) | `6244d5f` selected `A-0` for a literal link to `A0`. It omitted the `toString` tab even with two eligible runs. Both generated Node properties fail on that source and pass on the revised renderer. The browser also checks the real tab elements in both history states. [Frontend properties](../tests/frontend-properties.test.cjs) |
| A failed build preserves the previous public JSON (`f2f6e59`) | A short write of seven bytes at `6244d5f` reported success and truncated a 361-byte public fixture. Generated offsets, injected exceptions, a real open reader and two overlapping writers exercise the build entry point. [Publication tests](../test_snapshot_publication.py) · [Publication proof and historical replay](invariants.md#atomic-publication-of-the-compiled-leaderboard) |
| UTF-8 data and staged social-card HTML (`fca77e6`) | Under the default Windows code page the normal generator raised `UnicodeEncodeError` before Chrome started. The generated test varies Unicode labels and verifies the bytes passed to the browser. With the real logo and the 52-run data, both revised PNGs matched the original UTF-8-mode PNGs byte for byte. [Card export property](../test_properties.py) |
| Portable checksum manifests (`60dd09b`) | GNU `sha256sum -c` rejected a Windows-generated CRLF manifest despite correct file hashes. The generated runner property compares every digest against the original nested file bytes. The historical replay checks encoding and path separators at `45dbf4b` and tests the separate LF fix at `60dd09b`. [Runner properties](../test_runner_properties.py) |
| Visible tooltips after a cached stylesheet upgrade | A real upgrade to `99cd889` reused the stale CSS and positioned the hovered tooltip at y = 3,788 px in a 1,000 px viewport. The versioned stylesheet arrived once and placed the same tooltip at y = 428 px. The cache-key check also fails on the old HTML. [Warm-cache evidence](../artifacts/style-upgrade-windows.json) |

On Windows, run `python -X utf8=0 verification/replay_bug_fixes.py` with GNU
`sha256sum` on `PATH` to reproduce 68 historical negative controls. The Go grader and the frontend properties also
have independent replay controls. To run the two new frontend properties on
their previous source, set `FRONTEND_APP_REF=6244d5f`, then run
`node --test --test-name-pattern="model tabs count|literal family links" tests/frontend-properties.test.cjs`.

### Aggregate drawer and chart history

At `2a67199`, opening the first receipt in All Models, closing the drawer,
and pressing Back restored ERNIE-5.5-Flash with one visible row. The original
drawer had 44 rows behind it. The run ID and URL were identical. A second
witness opened all seven families with `?chart=prefill`. Serializing returned
the bare URL, which restored zero charts. With two synthetic IDs `Run-A` and
`run-a`, a query for the exact lowercase ID could also open the first receipt.

The browser history test and both generated URL properties fail on that
revision and pass with explicit aggregate model selection, per-family chart
encoding and exact-first receipt matching. Set `FRONTEND_APP_REF=2a67199` to
replay the negative controls with `node tests/frontend-history-browser.cjs`
and `node --test --test-name-pattern="aggregate chart URLs|literal receipt IDs" tests/frontend-properties.test.cjs`.
[History traces](../tests/frontend-history-browser.cjs) · [URL properties](../tests/frontend-properties.test.cjs)
Clear the variable to check the current code.

### Receipt and scoring evidence at `95b6134`

The replay runs 17 examples from the generated properties on parent `2a67199`,
fix `95b6134`, and the working sources. All 17 failed on the parent and
passed on both later versions. Two additional controls isolate the C4 capture
and runner failures using the same malformed SSE response. [Historical replay](../verification/replay_bug_fixes.py)

| Surface | What the historical revision did | What passes at the fix and in the working tree |
|---|---|---|
| Typed submission fields | Accepted the string `"false"` as a portable flag and `400.0` as a decode token sample. | Reject ill-typed status fields and raw token counts in their respective receipt lanes. [Submission properties](../test_properties.py) |
| C4 summary | Awarded completion with a measured prompt or output count of zero, with 399 or 401 tokens against a declared cap of 400, and with only a warmup. Accepted a completed measured round with an empty stream list. | Reject contradictory measured evidence, keep warmup-only summaries incomplete, and require at least one stream in a completed round. [Submission properties](../test_properties.py) |
| NLL evidence and arithmetic | Verified a long bucket with a null mean, accepted a mean of 1 for zero scored tokens in each of the three buckets, and scored one finite token among `2**54` rejected tokens as zero. | Check each bucket against its observations. The one-token witness earns `2.220446049250313e-16` points, matching the rational oracle rounded to binary64. [Scoring and submission properties](../test_properties.py) |
| C4 capture and transport | Four streams completed with a boolean prompt count or float completion count. A scalar usage update raised `AttributeError` before writing receipts. With only capture fixed, the old runner incorrectly returned status 0. | The same stream counts leave capture incomplete. The runner records each malformed stream in the raw and summary receipts and returns 1 for the lane error. The transport fixture checks 22 wire cases, including omitted usage and explicit null. [Capture properties](../test_properties.py) · [Runner fixture](../test_runner_properties.py) |
| Quality token totals | Adding a boolean or a negative count to a valid eight-token turn published totals of 9 or 7. | Preserve the artifact verdict and publish a null token total for either malformed event. [Runner properties](../test_runner_properties.py) |

### Fidelity endpoint evidence at `7dcbd39`

Five echo-response examples failed on parent `f69bbfb` and passed at the
fix and in the working tree. The fixtures feed JSON to the production HTTP
response parser. [Fidelity properties](../test_properties.py) · [Historical replay](../verification/replay_bug_fixes.py)

| Input | Parent observation | Fixed observation |
|---|---|---|
| 64 boolean logprobs | Treated all 64 as zero loss. | The chunk is unsupported. |
| A null entry at prompt position 63 followed by a generated token with loss 100 | Counted 64 tokens at mean loss 2.546875. | Counts the 63 valid prompt tokens at mean loss 1. |
| Prompt usage reports −8 tokens | Accepted the chunk and scored 64 tokens. | The chunk is unsupported. |
| A single chunk with 64 losses of `1e308` | Returned an infinite sum and mean. | The chunk is unsupported. |
| Two chunks, each with 64 losses of `2e306` | The aggregate mean became infinite and strict JSON serialization failed. | The aggregate mean is finite, agrees with `2e306` within relative tolerance `1e-12`, and serializes as strict JSON. |

### Mirror validation and simultaneous first imports at `0be72f8`

The offline replay exhausts the two new properties’ finite domains. Parent
`8787de3` accepted a zero-count snapshot with an empty object or string in
`runs`. Four other malformed shapes raised `KeyError`, `TypeError` or
`AttributeError`. The fix consistently raises `ValueError` for all six and
continues to accept an empty runs array with integer zero counts. The parent
also accepted all eight combinations of boolean or float counts numerically
equal to 0 or 1 in either count field. The fix and working tree reject all
eight. [Offline properties](../neon/test_store.py) · [Historical replay](../verification/replay_bug_fixes.py)

A separate PostgreSQL 17.12 integration test forced two first-time imports to
contend on a fresh schema. Before the fix, the second writer failed with
SQLSTATE `23505` at `pg_namespace_nspname_index`. At the fix, a transaction
advisory lock serializes schema creation and publication. The test observes
the previous snapshot until commit on an initialized mirror, then reads the
complete second snapshot. All nine mirror checks passed in the independent
database run. [Database validation](neon.md) · [Concurrency test](../neon/test_store.py)

## Limits of verification

Actual model completion, prompt lengths for every tokenizer, GPU memory
survival, and the full Docker execution environment require separate checks.

`a3e0b42` (URL deep links), `918e86b` (TP/memory grouping), `fa1108d`
(initial scoring/UI), `b7d3fb7` (new benchmark lanes), and `ebc29c4` (optional
concurrency) are feature commits with regression surfaces, not evidence that a
specific earlier bug was fixed. Other commits add measurements, merge submissions,
rebrand, or add documentation/assets; those are not fabricated into bug fixes.

See [invariants.md](invariants.md) for formal theorem assumptions and known
counterexamples. Neither this audit nor a passing generated suite establishes that
all implicit invariants have been discovered.
