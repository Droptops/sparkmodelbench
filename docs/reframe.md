# What would make SparkModelBench 100× faster?

The Qwen4 URL opens with charts closed. It displayed 23 rows in the benchmark snapshot and displays 24 after upstream added Vade. Three problems could explain a slow experience there. **Interaction latency** shows up when the data has loaded and opening a chart still takes time. **Load latency** shows up on the first visit while the browser fetches and parses the page. **Inference throughput** changes when a model server processes a workload. The strongest evidence here concerns interaction latency. The same static data and browser produced different timings when only the leaderboard script changed. [Original timings](../artifacts/frontend-benchmark.json) · [Matched chart transitions](../artifacts/chart-transitions-windows.json)

## Vocabulary ranked by what it changes

| Rank | Term and meaning | What to ask an agent to do here |
|---|---|---|
| 1 | **Interaction latency** is the elapsed time from a user's input to the next frame that presents its result. | For “100× faster,” time first open, mode changes, close and reopen on the supplied route. The trusted-pointer test records input to next paint. The navigation test measures handlers through forced layout. [Chrome performance team](https://web.dev/articles/optimize-inp) |
| 2 | **Incremental view maintenance** updates the parts of a derived result affected by changed inputs. | When only chart mode changes, retain the table, order and scroll position. When filtering changes eligible runs, invalidate the dependent chart. Include a model appearing in two hardware tiers. [Feldera DBSP](https://docs.feldera.com/sql/intro/) |
| 3 | **Refactoring** simplifies a program while preserving its observable behavior. | For “delete half,” count maintained source against a fixed baseline. Consolidate duplicated renderers and check every visible cell, chart, URL, archived detail view and canonical output file. [Fowler's definition](https://martinfowler.com/bliki/DefinitionOfRefactoring.html) |
| 4 | **Differential testing** sends the same inputs to two implementations and compares their answers. | Replay the same browser actions before and after each deletion. Compare row IDs as well as text, because two releases can have the same display name. Document intentional differences in validation. [SQLite's SQL Logic Test](https://www.sqlite.org/testing.html) |
| 5 | **Property-based testing** describes a relationship that a generator checks across many inputs. | For the normalization fix, add runs from a faster family with disjoint display names. Assert the first family's scores, order and archive links are identical. A shared display name is a separate case because it supplies the fidelity anchor. [Hypothesis tutorial](https://hypothesis.readthedocs.io/en/latest/tutorial/introduction.html) |
| 6 | **Mutation testing** deliberately changes a program to see which tests detect the change. | For each historical fix, run its property against the parent revision or a faithful reintroduction of the defect. Record which assertion fails. A green property on the repaired code alone leaves that question open. [SQLite's mutation tests](https://www.sqlite.org/testing.html#mutation_testing) |
| 7 | **Stateful testing** generates sequences of actions and checks properties after each step. | Test open → change mode → filter → clear → reopen → Back. Compare the chart, table, selected run and URL with a fresh render at each step. [Hypothesis rule-based state machines](https://hypothesis.readthedocs.io/en/latest/stateful.html) |
| 8 | **Dynamic invariant detection** finds relationships that hold across the observed executions. | Mine the 51 receipts for candidates and vary their grouping keys. A synthetic pair of families sharing one display name changes an existing run's score from 5.8 to 1.8. [Daikon](https://plse.cs.washington.edu/daikon/) |
| 9 | **Satisfiability modulo theories (SMT)** asks whether constraints admit a counterexample in a specified arithmetic or logical model. | For each score bound, name the inputs, preconditions, rounding and production expression. Ask Z3 for a violating assignment, record an unsatisfiable result or preserve a runnable witness. [Programming Z3](https://z3prover.github.io/papers/programmingz3.html) |

## What carries over from neighboring fields

- **Streaming databases.** A standing query tracks which outputs depend on each input. Apply that idea to the chart's dependency on the tier, visible rows, order and mode. The browser also owns focus, selection and scroll position, which require browser assertions. [Feldera](https://docs.feldera.com/sql/intro/)
- **Compiler verification.** Translation validation checks a particular before-and-after transformation. Apply it to one consolidation at a time with a declared set of observable outputs. Alive2 works on LLVM semantics. This project needs separate checks for DOM behavior, Python numerics and serialized bytes. [Alive2](https://github.com/AliveToolkit/alive2)
- **Empirical program analysis.** Daikon proposes likely invariants from traces. Here the corpus provides candidate relationships, and generated inputs can distinguish coincidence from a grouping rule. A relationship about the actual hardware or weights additionally requires provenance. [Daikon](https://plse.cs.washington.edu/daikon/)

## Missing definitions that affect the targets

The overall speedup needs a user journey and a weighting of its actions. A first-time visitor pays the draw cost that a returning chart can reuse. Device, browser, dataset, cold/warm state and the event that stops the clock belong with the result. A 100× target against the original 22.5 ms warm render means 0.225 ms for that same operation. In the separate trusted-input test, 31 first opens per version gave a median of 32 ms before and 16 ms after. The optimized first decode switches fell below the reporting threshold on all 31 trials, leaving their exact speedup unknown. [Raw input-to-paint observations](../artifacts/chart-input-windows.json)

The original source denominator is 5,379 lines across ten production files. Half means at most 2,689 physical lines under that accounting. Track new runtime files, tests and proofs alongside it so shifting code between directories cannot imitate a reduction. The fix inventory covers the available history. Hardware labels need receipts, tokenizer limits need the actual tokenizer and rank changes need an explicit scoring policy. [Original accounting](optimization.md) · [Fix inventory](bug-history.md) · [Proof domains and witnesses](invariants.md)

## Rewritten request

> Optimize the end-to-end Qwen4 leaderboard journey against the public baseline. Keep 100× as the goal, publish matched raw timings, and report the speedup for first visits and revisits. Reduce maintained production source toward half its baseline size while preserving the public leaderboard, benchmark protocol, archived runs and canonical output. For each discoverable historical defect, write a generated property and show it fails on the old behavior. For each proposed invariant, state its domain and preconditions, then provide a source-linked proof or a reproducible counterexample. Record open claims wherever the available evidence runs out.

On the latest matched 18-action journey, the public implementation took 311.8 ms
and the revised one took 154.7 ms at the median. Thirty consecutive sorts took
411.7 ms and 194.8 ms. Earlier trusted clicks to open a chart took 40 ms and
16 ms through the next paint. Under a simulated 10 Mbps connection, staging
the complete 52-run dataset as compact JSON moved the median first table
from 264.9 to 253.4 ms with gzip. The revised 77,551-byte body alone takes at
least 62.0 ms at that rate. Reaching 100× against the 264.9 ms measurement
would allow 2.649 ms for the whole cold visit. Even the configured 40 ms
request latency exceeds that budget. [Distribution measurements](../artifacts/data-delivery-windows.json)
Before-and-after replays now catch
historical defects, including the loss of four source receipts. The context check
provides a concrete example of the value of stating the theorem precisely. The
nominal depth leaves an output reserve by arithmetic, but the pinned Qwen3 chat
template and tokenizer put all 24 configured prompts over that nominal budget.
[Measured outcomes](optimization.md) · [Regression replays](bug-history.md) · [Invariant audit](invariants.md)
