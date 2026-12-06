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
Locally all six runner/grader properties passed using Go 1.26.11, including the
unchanged pinned acceptance grader against generated candidate behavior.

Hypothesis uses a deterministic profile (60 examples per property by default), shrinks
failures, and stores local replay information in `.hypothesis/`. Tests exercise production
functions; protocol endpoints are mocked to vary responses without requiring a GPU.
The existing integration suite remains `python -m unittest test_protocol` and requires
the pinned submodules. Generated tests are empirical evidence, not formal proofs.

## Fixes and their executable contracts

| Historical change | Regression contract | Evidence / boundary |
|---|---|---|
| `2f7eb7c`: incomplete C4 streams incorrectly considered complete | Vary DONE marker, visible output, prompt usage, finish reason, and output-token count independently; retain all four distinct receipts | `C4Properties.test_incomplete_streams_keep_receipts_and_cannot_be_complete`; actual scheduling checked only for nonnegative delay |
| `2f7eb7c`: repeated lane names and portable comparisons | Duplicate lane names fail before output/network; arbitrary portable prefill depths retain the chat-only skip label | Both `RunnerProperties` properties; existing protocol integration test preserves partial streams across lanes |
| `a859954`, `9a1004e`: report cache evidence and correct portable reporting | Empty/missing/nonzero cache observations cannot become verified cold-cache evidence | `SubmissionProperties.test_cold_cache_verification_requires_observed_zeroes`; original card example remains in `test_protocol.py` |
| `f2784ff`: cap prefill at 256K and preserve output reserve | Generate contexts around every configured depth + eight output tokens and arbitrary large contexts; exact prefill requests stay within 256K; portable mode never calls the token-ID endpoint | Three `RunnerBoundaryProperties` prefill properties execute the real orchestration with a recording upstream |
| `185193b` / merge `2b9ce8c`: increase task budget 180→300 seconds | Actual default run forwards 300 seconds/8192 tokens; generated budgets and effort modes reach the quality CLI unchanged | `RunnerBoundaryProperties.test_quality_forwards_budget_and_output_cap_to_real_cli_boundary` and the default-run property; this proves forwarding, not model completion |
| `3347a31`: run fidelity last by default | Run every default lane, injecting a failure into each lane in turn; fidelity is always last and optional concurrency stays absent | `RunnerBoundaryProperties.test_default_run_uses_300_second_budget_and_fidelity_last_despite_lane_failure` |
| `a6eaf61` / merge `144d125`: allow `ErrMissingAccount` alongside `ErrInvalid` for empty account names | Compile unchanged pinned Go evaluator/API with a reference-derived candidate; generate error identity, wrapping depth and illegal state mutation; accept only permitted errors with unchanged ledger state | `PinnedLedgerGraderProperties.test_actual_grader_accepts_both_error_identities_only_without_mutation`; pin `452be9d`, actual Go execution, no Docker/GPU |
| `82d04aa`: needles context check omitted output reserve | Generate depths, reserve sizes and context limits immediately above/below the boundary; no request if depth + reserve exceeds limit | `NeedlesProperties.test_output_reserve_is_included_at_context_boundary` |
| `8d1730b`: echo logprobs unsupported by some engines | First supported mode wins; later chunks reuse it without repeated failed attempts | `FidelityProperties.test_fallback_selects_first_supported_mode_and_reuses_it` |
| `3347a31`: SGLang OpenAI API omits prompt logprobs | Echo, prompt-logprobs and native SGLang representations yield identical token sequences and NLL; generated output never enters prompt NLL | Three format/scoring properties in `FidelityProperties`; fallback property includes all three modes |
| `0272c09`: SGLang 32K allocation threatens local unified memory | Guard exactly local SGLang endpoints below memory threshold; do not infer remote host memory from client memory | `FidelityProperties.test_memory_guard_only_applies_to_local_sglang_under_threshold`; tests policy, not an actual 32 GiB allocation |
| `977a325`: fidelity distinguishes both positive and negative NLL drift | Absolute-drift penalty is symmetric and cannot improve with increasing drift | `ScoringProperties.test_fidelity_penalizes_absolute_drift_symmetrically` |
| `385992b`: relative family normalization and always-thinking fairness | Family anchors unaffected by input order; always-thinking completed token streams cannot gain C4 score by becoming slower | Two family properties in `ScoringProperties`; prefill depth-dropping counterexample remains documented in `invariants.md` |
| `2052cc9`: archived packages disappear or distort presentation | Every generated run survives packaging; exactly one winner; equal-score ties use newest date; archived links target the winner | `ScoringProperties.test_packaging_preserves_every_run_and_selects_newest_equal_score`; does not assert winner stability after a second normalization pass |
| `59de0fd`: four community runs lost during integration | Compilation preserves its entire input set | Same generated packaging property; deletion from the source repository itself requires review/history checks |
| `d0a2fcd`: published leaderboard omitted newly merged results | Rebuild output matches source inputs | Root validation compares a fresh build against the checked-in artifact; generated packaging test covers arbitrary input cardinality |
| New validation fixes in this branch | Reject missing required fields, nonfinite/negative measurements, impossible counts and invalid overrides | Four generated submission rejection properties |

Frontend coverage is in `tests/frontend-properties.test.cjs` (`npm test`) and
`tests/frontend-browser.cjs` (`npm run test:browser`). It includes generated URL
roundtrips, filter partitions, package-history isolation, six baseline route DOM
comparisons, drawer/back behavior, and mobile table scrolling. These cover the
URL/history surfaces introduced in `a3e0b42` and `2052cc9`, and exercise the layout
concern in `385992b`. They do not establish layout correctness on every device.

Additional generated contracts cover seeded two-hop uniqueness, nonnested thinking
exclusion, rejection of ambiguous prompt-token probability slots, token-weighted NLL
aggregation, and bounded/monotone quality and recall scores over valid count domains.

## Fixes requiring separate evidence

These are deliberately not reported as fully converted into semantic property tests.
The newly executable runner and Go-grader contracts above close the earlier local
coverage gaps, but still do not prove actual model completion, tokenizer-specific
prompt lengths, GPU memory survival, or the entire Docker execution environment:

| Change | Remaining verification requirement |
|---|---|
| `6a1c9a7`: resegment short corpus for 1024-token prompt-logprobs caps | All 46 frozen short chunks are 2200 characters; this does not prove a token bound for every model tokenizer. No tokenizer files are pinned locally |
| `9dc93e7`: stale README chunk count | README says 46 and the corpus contains 46. A textual correction has no broader execution property |
| `171211a`, `18b2bc5`, `0e679b4`: corrected quantization/checkpoint labels or replacement measurements | Receipt provenance and hardware/checkpoint evidence are required; generated numerical inputs cannot verify the factual labels |
| `a90736b`: Atlas quality outcome clarification | Raw versus annotated task outcomes need factual review of the submitted receipts |
| `385992b`: table-width layout correction | Frontend browser test asserts mobile table scrolling; exhaustive device/layout coverage remains unproven |

`a3e0b42` (URL deep links), `918e86b` (TP/memory grouping), `fa1108d`
(initial scoring/UI), `b7d3fb7` (new benchmark lanes), and `ebc29c4` (optional
concurrency) are feature commits with regression surfaces, not evidence that a
specific earlier bug was fixed. Other commits add measurements, merge submissions,
rebrand, or add documentation/assets; those are not fabricated into bug fixes.

See [invariants.md](invariants.md) for formal theorem assumptions and known
counterexamples. Neither this audit nor a passing generated suite establishes that
all implicit invariants have been discovered.
