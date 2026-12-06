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
Z3 4.15.4.0 to find a counterexample to each contract. All **17** checks return
`unsat`. Fifteen use exact real or integer arithmetic. Two apply IEEE-754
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
| The finite-token fraction is positive, at most one, and equals one minus the rejected fraction | At least one scored token and nonnegative rejected tokens, in exact arithmetic. With one scored and 2⁵⁴ rejected, binary64 subtraction used to lose the whole fraction. Direct division preserves it in this case. |
| The NLL deadband earns four points | Drift is at most .015 nats and every scored token is finite. |
| NLL drift of at least .135 earns zero | Finite drift; the finite-token penalty cannot be negative. |
| Positive and negative NLL shifts have equal drift | Exact-real absolute value. |
| Increasing NLL drift cannot improve fidelity | Fixed valid finite-token fraction. |
| Both ordinary and always-thinking C4 pillars are in [0,20] | Wall, gap and completion ratios are in [0,1]. |
| Prefill pillar is in [0,15] | Cold average, coverage and replay fraction are in [0,1]. The logarithm itself is not modeled. |
| Sum of six pillars is in [0,100] | Each pillar satisfies its own bounds. |
| An admitted context target leaves the output reserve | Nonnegative integer target and reserve, positive context limit, target + reserve <= limit. |
| Pooled NLL stays between chunk means | Nonnegative token weights summing to one; valid chunk means. |
| The tooltip box fits between 14 px margins on each axis | The rendered box plus 28 CSS px fits in the viewport on that axis. The exact-real proof models the translate clamp. Browser checks exercise its CSS interpretation and subpixel rounding. |

Randomized tests in [`test_properties.py`](../test_properties.py) connect these
contracts to executable Python behavior, including protocol boundaries, NLL
symmetry, token-weighted aggregation and score bounds. Property tests are
complementary evidence, not formal proofs.

The proof script also reproduces a limit of the exact-real concurrency result.
With equal binary64 inputs of 0.11 tok/s, the production calculation returns
0.11000000000000001 tok/s, one representable value above both inputs. Ordinary
display rounding hides the difference. The binary64 contract permits that result.

### Family links, tab counts and tooltip bounds

For a nonempty, well-formed Unicode family name with no surrounding whitespace whose lowercase value
differs from `all`, an exact model link resolves to that family. URL encoding
and decoding preserve the name. After trimming, `resolveModelQuery` checks
literal membership before case folding, slug conversion or a fuzzy lookup.
Thus the position of another family with the same slug cannot change this result.
At `6244d5f`, the ordered names `A-0`, `A0` made a link to `A0` select
`A-0`. The generated test covers 180 sets of names. The URL reserves `all`
case-insensitively, so a family named `all` is a counterexample to an
unqualified claim about every possible family name.
[Resolver](../site/app.js) · [Generated checks](../tests/frontend-properties.test.cjs)

For the model tabs, the count for any nonreserved family equals the number of
eligible rows bearing its name. Before iteration each count is zero. Processing
a row adds one to exactly its key in a JavaScript Map. Insertion order also
preserves the first occurrence of each family. A plain object used in the
earlier version inherited names such as `constructor` and omitted those tabs.
A 200-case property varies the keys, tiers and archive status. An actual
historical replay rendered only the integer-named tab and dropped two rows
from the `toString` tab. A browser regression checks both archive states.
[Tab implementation](../site/app.js) · [Browser checks](../tests/frontend-browser.cjs)

For a chart tooltip of size `s` in a viewport of size `v`, the lower and upper
position bounds on one axis are 14 and `v - s - 14` CSS pixels. When
`s + 28 <= v`, clamping the pointer offset to that interval keeps both edges
within their margins for any pointer coordinate. A 100 px box in a 120 px
viewport provides a counterexample when that precondition is dropped. The
browser checks both axes at 32 positions and verifies that moving across one
mark preserves the tooltip content node until the mark changes.
[Positioning](../site/app.js) · [Box dimensions](../site/styles.css) · [Browser checks](../tests/frontend-browser.cjs)

### Restoring aggregate charts and run drawers

On a fixed catalogue with distinct, well-formed Unicode family names, a canonical
All Models URL restores the same open families and their displayed chart modes.
There are three cases. An empty set omits chart parameters and the reader opens
none. When every family is open in one mode, `chart=<mode>` applies that mode to
every family, including `composite`. Otherwise each open family occurs once as
`panel=<mode>:<family>`, in sorted family-name order. Modes contain no colon,
so splitting at the first colon recovers the complete literal name. Query
encoding preserves embedded colons, spaces, ampersands and Unicode. Restoring
those pairs reconstructs the original map and writing it again gives the same
query. A closed panel's last-used mode is local UI state. A lone UTF-16 surrogate
falls outside the encoding domain because `URLSearchParams` replaces it with
U+FFFD. [Implementation](../site/app.js) · [Generated round trips](../tests/frontend-properties.test.cjs)

Selecting a receipt from All Models records `model=all` alongside `run`.
A standalone link that supplies only `run` still selects the receipt's family.
Literal receipt IDs win over case-insensitive aliases. Four generated Chromium
traces compare each restored history entry with its earlier URL, title, filters,
ordered rows, displayed charts and drawer. The default seed exercises 152 native
Back/Forward traversals. A separate reload compares SVG, caption and legend for
two open families with different modes. [Browser history test](../tests/frontend-history-browser.cjs)

### Token preservation in the compact Pages dataset

For a syntactically valid UTF-8 JSON document within the parser's resource
limits, `compact_json` removes exactly the space, tab, CR and LF bytes outside
string tokens. It preserves every other byte, including numeric spellings,
escaped quotes, escaped backslashes, Unicode escapes and literal UTF-8 text.

**Proof.** In the JSON grammar an unescaped quote terminates a string. Starting
at its opening quote, the stager's string pattern consumes each ordinary byte
or a backslash and the following byte. For a Unicode escape the four hex digits
are ordinary bytes in this scan. UTF-8 continuation bytes cannot equal an ASCII
quote or backslash. The match therefore ends at precisely the closing quote,
and substitution copies the entire token. Outside strings the other pattern
deletes only JSON whitespace. A scalar's token is preserved. Inductively, an
array or object keeps its brackets, braces, commas, colons, keys and child
values while losing the optional whitespace between them. The grammar requires
punctuation between consecutive values, so their tokens remain distinct.
The result has no whitespace outside strings, so a second pass is identical.
[Stager](../scripts/stage_pages.py) · [Generated token property](../test_properties.py)

### Atomic publication of the compiled leaderboard

For cooperating builders on a local filesystem that supports atomic same-directory
replacement, opening the public JSON once yields the preceding bytes or one
complete new serialization. A failed validation or pre-commit I/O operation
cannot change the published path. With no earlier file, the path first appears
at a successful commit. With concurrent builders the last successful replacement
wins. [Builder](../leaderboard/build.py) · [Replacement semantics](https://docs.python.org/3/library/os.html#os.replace)

**Proof by induction over filesystem operations.** Let `P` be the file named by
the public path, initially absent or the preceding file. Validation, scoring and
strict JSON serialization never write `P`. Each publisher exclusively creates
a staging file in the same directory. Writing a prefix, flushing, syncing,
closing, or removing that file cannot change `P`. The sole transition that
changes `P` is a successful `os.replace`. Reaching it requires a full-length
write and successful flush, sync and close. It therefore installs the complete
UTF-8 serialization with its final LF in one operation. These cases preserve
the invariant under any interleaving of publishers. A reader that already opened
the old file retains it, or the OS refuses the replacement until the reader
closes. `--check` returns before staging.

At `6244d5f`, a simulated disk-full error after seven bytes left a seven-byte
public file from a 361-byte fixture. A short write at the same offset returned
success. Both now return failure and the previous 361 bytes remain readable.
An overlapping-build test pauses one writer after seven bytes while another
publishes a different generation. A Windows reader holding the old file open
also exercised a real sharing violation and a successful retry after close.
The 51- and 52-run frozen builds still match their Git artifacts byte for byte.
Run `python -m unittest test_snapshot_publication`. To replay the negative
control, run the following from the repository root.

```sh
python -c "import unittest, test_snapshot_publication as t; from verification.counterexamples import module_at; t.lb=module_at('leaderboard/build.py',False,'6244d5f'); unittest.main(module=t)"
```

The claim concerns bytes at one pathname. A coherent input generation requires
stable receipts during each build. A hard kill can leave a staging file, and
the containing directory is not synced for power-loss durability. The builder
preserves existing POSIX mode bits and uses the process umask for new files.
All six publication tests passed on Linux tmpfs with CPython 3.11.14 and
Hypothesis 6.151.9, including ordinary creation permissions and a rebuild of
a file with mode `0640`. The run used Astral's stripped x86-64 musl archive
with SHA-256 `a98969ae89f5d61e534e76496a98c729d46d365dcd2e8b846457c02433c660f3`.
[Interpreter release](https://github.com/astral-sh/python-build-standalone/releases/tag/20251014)
The Windows checkout's public file inherited all its access rules and retained
the same security descriptor after replacement. Deployments with per-file ACLs,
different owners, or extended attributes need a separate metadata policy.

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

**Minimum placements.** Count calls that insert a new target or move an
existing target inside the parent. Removing an obsolete child is separate.
Let `L` be the longest common subsequence of the current suffix and the
requested targets. Any elements that stay in place retain their relative
order, so at most `L` targets can remain stationary. At least `|D| - L`
placements are necessary.

The implementation maps each target to its desired index, then walks the old
suffix in order. It removes obsolete children and maintains the smallest
attainable final target index for each length of increasing subsequence.
Binary search finds the first tail greater than or equal to the current
index. Appending the current element to the preceding length gives a valid
subsequence of the next length. No longer subsequence ending at this index
can exist because the next tail is already at least this index. Recording
each predecessor reconstructs an increasing subsequence of length `L`.
Uniqueness of the target nodes makes this precisely a longest common
subsequence of the two element lists.

Walk the target order backwards, keeping that subsequence in place and moving
or inserting each other target immediately before its already-positioned
successor. In the projection that omits as-yet unplaced, nonstationary
elements, each step extends the correct suffix by one. The retained
subsequence is already in relative order and the protected prefix is never
visited. When all targets have been processed the projection is the actual
tree. This constructs the requested order using exactly `|D| - L`
placements. The bound concerns DOM operations. Layout and paint have
additional costs.

At `2a67199`, changing `[a,b,c]` to `[b,c,a]` moves two rows. Moving only
`a` to the end is sufficient. The Chromium property enumerates every subset
of potentially stationary nodes to obtain an independent minimum. It checks
the actual mutation records, protected headers, removals, and final node
identities across 25,350 cases using both movement APIs. To replay the old
result set `FRONTEND_APP_REF=2a67199` and run
`node --test tests/frontend-element-order.test.cjs`. Clear the variable to
check the shipping implementation. [Executable property](../tests/frontend-element-order.test.cjs)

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

### Quality task token totals

The runner publishes a quality task's completion-token total when its event
list is nonempty and each model turn reports a nonnegative JSON integer. Zero
is a valid count. An empty log or a missing or malformed turn count produces
`null`. The accumulator starts at zero. Each accepted turn adds exactly its
reported integer, so after any valid prefix it equals the sum of that prefix.
The first invalid turn returns before a partial sum can be published.

At `2a67199` the actual runner published 9 for turn counts `[true, 8]`
and 7 for `[-1, 8]`. A non-object usage field raised `AttributeError`.
The generated CLI test retains every valid task verdict in these cases and
checks both incomplete and fully measured logs. The total describes the
usage reported by the endpoint. [Runner](../run.py) · [Generated test](../test_runner_properties.py)

For a C4 capture that returns successfully, the runner writes the raw round
before reviewing its streams. Non-object usage or a present prompt/completion
count of the wrong type or sign records a transport error. The runner finishes
the remaining rounds before returning failure. A valid zero count records an
incomplete measurement, and a nonempty usage object with an absent count key
retains its previous incomplete status. An absent or null usage field on a
stream event leaves the last report in place. A present empty object, empty
string, empty array, false or zero replaces it. On the earlier truthiness
check, each of those five updates left an earlier 400-token report intact,
yielding a false completion. The HTTP stream fixture checks two rounds with
four streams each and reads the final reported usage back from disk.
[C4 runner regression](../test_runner_properties.py)

The compiler accepts JSON booleans for status flags and nonnegative integers
for measured token counts. A missing legacy count can carry the round's
declared completion when an actual stream record exists. A measured zero
contradicts completion, and a measured output count must equal the receipt's
declared C4 cap when both are present. A warmup alone cannot establish
measured completion. In the 52-run snapshot, all 208 rounds carry boolean
statuses, and all 832 streams carry integer prompt and completion counts.
[Compiler properties](../test_properties.py)

### Prompt-only fidelity measurements

Echo content has one position per returned token. An unreadable position must
stay in the list through the prompt slice. For a 64-token prompt with 63
logprobs of −1, one missing slot and a generated logprob of −100, dropping the
missing slot changed the mean NLL from 1.0 to 2.546875. A separate response
with 64 JSON `false` values yielded a fictitious mean of zero. The score
now counts representable numeric observations, preserves missing positions
and rejects malformed declared prompt counts.

A chunk must have a finite representable loss sum to be recorded. When only
the sum across chunks overflows, dividing each finite sum by the total count
before addition preserves the pooled mean. Two 64-token chunks with per-token
loss 2×10³⁰⁶ reproduce the latter case. The tests cover all three endpoint
formats. A prompt boundary reported by the endpoint still depends on the
endpoint's accuracy. For stored submissions a finite mean with no recorded
token count remains acceptable legacy evidence. An explicitly zero count
contradicts a measured mean, and a null 32K mean cannot establish verified
status. Of 52 stored runs, 36 report supported fidelity. The recorded summaries
cannot reconstruct the endpoints' original per-token arrays.
[Endpoint](../fidelity.py) · [Measurement and compiler properties](../test_properties.py)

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

The snapshot mirror publishes one complete generation per successful import.
At PostgreSQL's default isolation level, cooperating importers serialize on
one transaction-scoped lock before schema creation or data writes. Every
read statement sees the previously committed generation or the next one
after commit. Republishing an older generation can move the pointer back.
On a fresh schema the old implementation lost a competing writer with
SQLSTATE 23505. Separately, JSONB round trips can change the Python value
of `1e23` or the serialized sign of `-0.0`. The original input digest is
stable even where export and reimport would produce a different digest.
[Mirror tests and numeric witnesses](neon.md)

Family anchors can be computed in one traversal. After each run, the decode
and concurrency maxima and the minimum positive C4 wall equal those of the
prefix. Each eligible official C4 result increments the vote denominator and
increments the numerator exactly when it meets the existing no-gap and
completion conditions. Comparing twice the numerator with a positive
denominator gives the same majority decision. For each observed cold depth
the dictionary holds its prefix maximum, retaining the depth's insertion
order. The only storage that grows with the input records the distinct depths.
An independent oracle matched 2,400 generated one-pass iterables, including
empty and sparse families. [Measurements](../artifacts/family-anchors-windows.json)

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
| Raw receipt timings | With finite nonnegative wall times and finite aggregates, C4 takes the median of recorded non-warmup walls before rounding to two decimals. Quality adds raw task walls in receipt order before rounding the total to one decimal. | The loader property includes empty task lists, untimed rounds and durations recorded to a tenth of a millisecond. C4 walls of 0.1249 and 0.1349 seconds yield 0.13 seconds. Three 0.016-second quality tasks yield 0.0 seconds. Rounding each input first gives 0.12 and 0.1 respectively. |
| Frontend state | URL filters, sorting, chart and selected detail should survive copying/reloading. | Frontend regression checks; browser rendering is outside Z3 proof scope. |

These findings support concrete contracts and expose counterexamples. They do
not certify model result truthfulness, all possible execution paths, upstream
quality-task semantics, or absence of undiscovered bugs.
