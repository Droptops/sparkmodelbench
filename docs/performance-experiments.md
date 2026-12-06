# Additional frontend performance experiment

The retained frontend implementation is documented in [optimization.md](optimization.md).
This experiment was measured after commit `fc7d132` and **was not retained**.

## Reusing table rows when sorting

Sorting currently rebuilds each visible model card. A prototype instead retained
its table and metric cells, moved existing rows into their new order, updated
ordinal cells and sort indicators, refreshed the first row's memory/hardware
header, and redrew any open charts. It always sorted from the original dataset
order so equal-valued records retained the same order as a complete render.

The supplied Qwen4 route has 23 visible rows. On Chromium 156.0.8078.79 at
1440×1000, a comparison alternated between the unchanged and prototype pages,
also reversing which page ran first each iteration. After 10 warmups, 31 samples
measured the entire engine-header click handler plus a forced layout:

| Implementation | Median sort and layout |
| --- | ---: |
| `fc7d132` complete render | 21.7 ms |
| Retained rows with `moveBefore`, `insertBefore` fallback | 17.1 ms |

That is a **1.27×** improvement in this measured interaction. Separate batches
had suggested 1.13–2.48× depending on DOM movement technique and machine load;
the alternating comparison reduced that timing drift. The table still needs
layout after reordering. These measurements say nothing about network load time
or inference throughput.

The prototype passed 270 differential sort transitions against `fc7d132`, but
added roughly 33 production lines and a second table-update path. The small
latency saving did not justify that complexity alongside the code reduction
goal, so it was removed. The independent differential regression test remains:

```sh
node tests/frontend-sort-browser.cjs
```

It checks all 12 sort keys in both directions, repeated key transitions, all
models, historical runs, model filtering, and all five chart modes. It compares
row content, classes, ranks, card metadata, chart SVG, and URL state against the
recorded baseline. It does not require the rejected DOM-update strategy.

Search pruning was considered but not implemented: bars, best-value highlights,
and other per-group statistics depend on which rows match the search. Keeping
old metric cells while merely hiding rows would change behavior.
