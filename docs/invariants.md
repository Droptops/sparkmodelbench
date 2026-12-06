# Invariant audit and formal evidence

Audited baseline: `d0a2fcd` (the repository HEAD at the start of this change).
This is an inventory of invariants found in the first-party leaderboard and
benchmark harness. It is not a claim that every implicit invariant has been
found, or that the entire application is formally verified. Pinned upstream
benchmark implementations, browsers, network services, operating systems and
Neon/Postgres are outside the proof boundary.

## Reproduce

```sh
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python verification/prove_invariants.py
.venv/bin/python verification/counterexamples.py
.venv/bin/python verification/counterexamples.py --working-tree
.venv/bin/python -m unittest test_properties -v
```

`counterexamples.py` loads the original source from Git objects at `d0a2fcd`, so
fixes cannot erase the witnesses. A shallow clone must fetch that commit first.
The `--working-tree` variant reports current behavior and does not assert that a
bug must persist. Neither command contacts a model endpoint.

## What is formally proved

[`verification/prove_invariants.py`](../verification/prove_invariants.py) asks
Z3 4.15.4.0 to find a counterexample to each contract. All **15** checks return
`unsat`. Thirteen use exact real or integer arithmetic. Two apply IEEE-754
binary64 with round-to-nearest, ties-to-even. The quality and weighted concurrency
proofs call the same functions that score submissions. The other equations use
a manually reviewed model and check production constants.

| Contract | Required assumptions |
|---|---|
| Quality pillar is in [0,25] | Quality and gate pass rates are in [0,1]. |
| Binary64 quality points are finite and in [0,25] before display rounding | Both already-computed binary64 rates are in [0,1]. The proof covers the two multiplications and addition in `_quality_points`. Parsing the counts and computing the rates are separate operations. |
| Exact-real weighted concurrency lies between its two measured rates | Both C4 and C8 aggregate throughput are present. Z3 evaluates `_conc_weighted` with exact rational weights 0.4 and 0.6. |
| Binary64 weighted concurrency is finite and nonnegative | Both measured rates are finite, nonnegative binary64 values, including subnormals. Z3 checks the production multiplications and addition. |
| Needle contribution is in [0,12] | Recall and capped depth coverage are in [0,1]. |
| An NLL fidelity bucket is in [0,4] | Finite nonnegative absolute drift and a finite fraction in [0,1]. |
| The NLL deadband earns four points | Drift is at most .015 nats and every scored token is finite. |
| NLL drift of at least .135 earns zero | Finite drift; the finite-token penalty cannot be negative. |
| Positive and negative NLL shifts have equal drift | Exact-real absolute value. |
| Increasing NLL drift cannot improve fidelity | Fixed valid finite-token fraction. |
| Both ordinary and always-thinking C4 pillars are in [0,20] | Wall, gap and completion ratios are in [0,1]. |
| Prefill pillar is in [0,15] | Cold average, coverage and replay fraction are in [0,1]. The logarithm itself is not modeled. |
| Sum of six pillars is in [0,100] | Each pillar satisfies its own bounds. |
| An admitted context target leaves the output reserve | Nonnegative integer target and reserve, positive context limit, target + reserve <= limit. |
| Pooled NLL stays between chunk means | Nonnegative token weights summing to one; valid chunk means. |

Randomized tests in [`test_properties.py`](../test_properties.py) connect these
contracts to executable Python behavior, including protocol boundaries, NLL
symmetry, token-weighted aggregation and score bounds. Property tests are
complementary evidence, not formal proofs.

The proof script also reproduces a limit of the exact-real concurrency result.
With equal binary64 inputs of 0.11 tok/s, the production calculation returns
0.11000000000000001 tok/s, one representable value above both inputs. Ordinary
display rounding hides the difference. The binary64 contract permits that result.

### DOM order and retained leaderboard elements

Let the initial element children be `P + S`, where `P` is the first `start`
elements, such as a tier header, and `+` means concatenation. Let `D` be the
requested sequence. On return from `placeChildren`, the element children are
exactly `P + D`, with the original node identities. The header elements are never
moved. The claim assumes a valid integer prefix length, a fixed sequence of
distinct target elements disjoint from the prefix, legal DOM insertions and
moves, and no callback or other writer changing the children during the call.
It concerns element order. Text nodes, focus and transient connection state have
separate browser semantics. [Renderer](../site/app.js)

**Proof.** The removal loop visits the suffix backwards, so removing an element
leaves every unvisited index intact. The survivors after the prefix are exactly
the members of `S` that occur in `D`, in their original order. After placing
the first `k` targets, write the tree as `P + D[:k] + R`. The cursor is the
first member of the unplaced suffix `R`, or null if it is empty. This holds at
`k = 0`. If the next target is the cursor, advancing the cursor extends the
placed prefix by one. Otherwise the target occurs later in `R` or comes from
outside the parent. Moving or inserting it immediately before the cursor
(appending at null) extends the prefix and leaves the cursor at the first
remaining element. Distinctness prevents taking an earlier target, and
disjointness protects `P`. At `k = |D|` every survivor has been placed, so
`R` is empty.

The Chromium property compares the production helper to the independent array
expectation `[...prefix, ...desired]`. Four distinct nodes have 65 ordered
subsets, including the empty one. Crossing every initial and desired subset
with prefix lengths 0, 1 and 2 yields 12,675 cases with native `moveBefore`
and another 12,675 with the `insertBefore` fallback. The test also checks
removal of obsolete nodes and observes mutations to detect any move of a header.
Empty targets and consecutive obsolete siblings exercise cases that public
leaderboard routes can bypass. Run `node --test tests/frontend-element-order.test.cjs`.
[Executable property](../tests/frontend-element-order.test.cjs)

For each tier and model, `cachedCard` keeps exactly the three most recently
requested distinct row sets, or all of them if fewer than three have been
requested. Here two sets are equal when their ordered input arrays contain
the same run objects at every index. This assumes immutable published runs
and a stable pre-sort order for filtered members. Starting with an empty
list, a cache hit removes that entry and prepends it, preserving the order of
all other entries. A miss prepends a new entry and removes the last one when
the length reaches four. Induction on the request sequence gives both the
bound and the eviction order. Sorting an entry changes its view without
changing its membership. The browser probe visits four distinct sets of 23,
4, 8 and 2 rows. It confirms reuse of a recent card and recreation of the
evicted one. [Cache probe](../scripts/benchmark-navigation.cjs)

## Counterexamples and assumptions that cannot be claimed

The seven executable witnesses in
[`verification/counterexamples.py`](../verification/counterexamples.py) produce:

1. **Unvalidated pass counts can exceed 100 points.** Quality `passed=100`,
   `total=1`, all gates passed and other lanes absent produce **2008.6**.
   Public run ingestion is hardened in this change; the low-level scorer
   still assumes validated counts. Its bounds are conditional, not universal.
2. **A NaN NLL can receive full fidelity credit.**
   `_nll_bucket_score(float('nan'), 1)` returns **4.0**, because Python's
   `max(0.0, nan)` selects the first argument. Finite-number validation at the
   ingestion boundary is necessary; the exact-real proof cannot cover NaN.
3. **“Current best” is not necessarily the highest final score.** The builder
   selects package winners using all-run anchors, then scores again using only
   the winners. Consider the following four valid runs, all with 15/15 gates
   and no remaining lanes:

   | Run | Package | Quality / 12 | Decode tok/s | C8 tok/s | First score | Final score |
   |---|---|---:|---:|---:|---:|---:|
   | 0 | A | 4 | 12 | 58 | 24.2 | 27.8 |
   | 1 | A | 3 | 21 | 58 | 23.7 | **29.5** |
   | 2 | B | 9 | 32 | 51 | 34.3 | 42.6 |
   | 3 | B | 2 | 88 | 64 | 31.9 | 31.9 |

   Pass one selects runs 0 and 2. In the published scale, archived run 1
   outranks active run 0. No such reversal was found in the baseline's actual
   published dataset. Resolving this requires choosing an anchor/selection
   policy; repeated reselection is not a proved convergent solution.
4. **Dropping a slow prefill depth can improve the score.** Cold-speed ratios
   `[1, 1, 1, .01]` across four depths earn **6.8** cold points. Omitting the
   last depth earns **8.7**, despite the coverage penalty. Monotonicity holds
   for speed changes with a fixed set of measured depths, not for adding
   coverage. This scoring policy is preserved to avoid silently changing
   published rankings.
5. **Nested thinking tags can leak an answer into grading.**
   `<think>outer<think>inner</think>12345678</think>` is accepted for expected
   answer `12345678`. The non-greedy regex removes only through the first
   closing tag. The property test deliberately covers the supported nonnested
   grammar; arbitrary nested markup is not proved safe. Fixing the grammar
   would change protocol grading and requires a versioned policy decision.
6. **Missing visible gaps do not prove an always-thinking model.** One visible
   event has no consecutive-event gap, so its `max_visible_gap_s` is `None`.
   Together with full token completion, it satisfies the same family heuristic
   as an all-reasoning stream. The inference remains a heuristic, not a proof
   of model capability or of absence of visible content.
7. **Different families can share a fidelity anchor.** Compile one lossless
   submission from family A with short mean NLL 1.0 over 50 scored tokens and
   no other lanes. Add one lossless submission from family B with short mean
   NLL 2.0 over 50 scored tokens and the same `model_display`. Both builds
   succeed. The shared short NLL median rises from 1.0 to 1.5. Family A's
   serving anchors stay equal, but its published SparkIndex falls from 5.8 to
   1.8. Each of the eight display names in the 51-run baseline belongs to one
   family. The example uses synthetic receipts to demonstrate the boundary.

### Needle context counterexample

All 24 configured needle requests pass the nominal context check at their
target depth plus the 2,048-token output reserve. Every one exceeds that
context budget with the pinned Qwen3-4B-Instruct-2507 tokenizer. Each depth
has six requests, and their token counts at that depth were identical.

| Target depth | Admitted context limit | User content tokens | Rendered chat tokens | Chat + output reserve |
|---:|---:|---:|---:|---:|
| 16,384 | 18,432 | 19,089 | 19,097 | 21,145 |
| 32,768 | 34,816 | 38,129 | 38,137 | 40,185 |
| 65,536 | 67,584 | 76,209 | 76,217 | 78,265 |
| 131,072 | 133,120 | 144,549 | 144,557 | 146,605 |

Run `python verification/check_needle_context.py /path/to/tokenizer-snapshot`
with `tokenizers==0.22.2`, `Jinja2==3.1.6`, and tokenizer revision
`cdbee75f17c01a7cc42f958dc650907174af0554`. The script verifies the two local
file hashes and captures the JSON request after the production code constructs
it. The plain count encodes the user content alone. The chat count applies the
pinned template to the request's single user message with the assistant
generation prefix and no tools or system message. Both counts use untruncated
tokenization. An independent offline replay with Transformers 5.14.1
`AutoTokenizer.apply_chat_template` reproduced all 24 chat counts. The result
concerns this tokenizer and template. Exact nominal
arithmetic still leaves the configured reserve, and the real server's tokenizer,
template and context limit determine whether the request fits.

## Remaining invariant inventory

| Area | Invariant or precondition | Evidence / limitation |
|---|---|---|
| Run ingestion | Entry identity matches its directory; required metadata exists; provenance and fidelity are enumerated. | Production validation plus property tests. Filesystem run-directory names provide unique IDs. |
| Portable JSON | Metadata from UTF-8 receipts survives both CLI modes. A successful build emits UTF-8 JSON with LF line endings and one trailing newline. | A subprocess property runs `--check` and build with Python UTF-8 mode explicitly disabled for 20 generated Unicode strings. On Windows, revision `aa3c022` misread `×` in a hardware group. Correcting only the input encoding still produced 118 CRLF line endings in the one-run fixture. |
| Numeric inputs | Counts are nonnegative integers with passed <= total, including omitted-field defaults; serving measurements are finite and nonnegative. | Ingestion rejects string/boolean counts and incomplete pairs; internal scoring functions still require these preconditions. |
| Derived arithmetic | Finite inputs must also produce a finite, serializable artifact. | Counterexamples: two NLL values of 1e308 overflow the median's addition; cold TTFT 1e308 divided by replay .001 overflows. Generated tests now require both `--check` and write to reject these artifacts without overwriting output. |
| Group keys | Package and hardware tier keys are strings. | Nonstring optional keys previously passed per-run validation then failed dictionary grouping; generated rejection tests now cover lists, objects, integers and null. |
| Reproducibility | Run source and pinned submodules must be clean; output directories are fresh; receipts are hashed. | Runtime checks in `run.py`, not a formal filesystem/TOCTOU proof. |
| NLL extraction | Generated completion tokens do not enter prompt NLL; ambiguous prompt-token candidates are rejected. | Generated endpoint-shape and generated-suffix tests. Server-reported token identity remains trusted. |
| NLL aggregation | Aggregate weights are token counts, not chunk counts. | Exact-real pooled-mean proof and partition tests; stored rounding introduces small errors. |
| NLL errors | Unsupported short lanes do not masquerade as verified measurements; a failed long lane preserves valid short results. | Existing protocol tests and fallback properties; arbitrary HTTP behaviors are not exhausted. |
| Memory guard | Local low-memory SGLang long-logprob allocation is skipped. | Boundary properties; local available RAM is an observation, not a reservation or guarantee. |
| Needle generation | An inclusive integer range contains `hi - lo + 1` values. The generator rejects negative integer counts and counts above that capacity before drawing. Valid rejection sampling has no deterministic draw bound. | Asking for two tokens from [7, 7] can produce only one distinct token. At `d31407b` the generator requested a ninth draw after eight returns of 7. The guard raises on zero draws. Through `run_needles`, row counts −1 and 1,000,001 failed before sampling or sending requests. All eight configured seed/row combinations and all 24 prompt byte strings matched the previous generator. |
| Needle placement | Chosen indices exist within nonempty tables. | Current fixed protocol and generated table checks. Arbitrary zero/negative rows or query counts are not a supported configuration. |
| Context budget | Exact prefill reserves eight tokens. The needle admission check adds the response cap to the nominal depth. | The integer reserve proof covers the nominal depth. The Qwen3 tokenizer counterexample above exceeds the admitted budget on all 24 prompts. |
| Answer grading | Only visible final answers count; more than three candidate numbers are rejected. | Tested for the nonnested `<think>` grammar. Nested-tag counterexample above remains. |
| C4 transport | Completion requires DONE, visible output, prompt usage, accepted finish reason and the configured token count. | Existing fixture tests and generated stream-state properties. Portable natural stops below the cap are retained but still fail the strict completion gate. |
| C4 timing | The measured elapsed start time reaches the scheduled offset before the request starts. | The original single sleep produced an early receipt on Windows. A generated sequence of early wakes exercises retries until the receipt clock reaches the deadline. Eventual clock progress and scheduler fairness are assumptions. |
| Family and display anchors | Serving anchors are grouped by family across hardware tiers. Fidelity anchors are grouped by display name. Adding a family with a disjoint set of display names preserves the original family's rows, including scores, order and archive links. | A build-level generated property compares one family alone and together with a faster family using a different display name. The seventh witness exercises a shared display name. A separate property reverses the input to the serving anchor calculation. |
| Package retention | Every input run remains present; one current winner per `(family, tier, package)`; ties use descending `(date,id)`. | Generated build properties. Chronological date ordering assumes ISO date strings; arbitrary date formats are not validated as dates. Highest *final* score is disproved above. |
| Cache claims | Cold cache is verified only with a nonempty array of integer zeroes. | Generated properties cover missing, zero, positive and malformed observations. Previously JSON `false` in a cache sample received verified credit through Python's numeric equality. The validator rejects the malformed count and the card labels it unverified. Server cache reports remain trusted. |
| Display rounding | Total is rounded once from unrounded pillars. | Consequently the displayed pillars need not sum exactly to the displayed total: baseline `qwen4-35b-a3b-alssndr0-vllm` shows 91.9 total but pillars sum to 91.8. |
| Frontend state | URL filters, sorting, chart and selected detail should survive copying/reloading. | Frontend regression checks; browser rendering is outside Z3 proof scope. |

These findings support concrete contracts and expose counterexamples. They do
not certify model result truthfulness, all possible execution paths, upstream
quality-task semantics, or absence of undiscovered bugs.
