# qwen4-35b-a3b-fp8 · SparkModelBench

1x NVIDIA DGX Spark (GB10, 128 GB unified) · Vade 0.2.10 (13df354)

Serving measurements and quality tasks by **Alex Ellis, OpenFaaS Ltd**. [RigMark](https://github.com/alexellis/rigmark) · [RigMark Quality](https://github.com/alexellis/rigmark-quality). Enntity adds staggered C4, prompt-logprob fidelity, and 2-hop long-context needles.

Comparison `qwen4-35b-a3b-sparkqwen` · suite `8077f15f3a45`

## RigMark Quality · task completion

| Task | Checks passed | Finished | Seconds | Output tokens |
|---|---|---|---:|---:|
| python-expiry | True | True | 13.30 | 874 |
| node-idempotency | True | True | 26.70 | 2082 |
| go-worker-pool | True | False | 203.40 | 11728 |
| go-transfer-ledger | True | True | 160.70 | 3395 |
| statement-redact | False | False | 145.30 | 8525 |
| stock-transfer | True | True | 9.70 | 345 |
| payment-recovery | True | True | 11.70 | 561 |
| ticket-routing | True | True | 5.50 | 274 |
| evidence-revisions | True | True | 6.50 | 304 |
| multilingual-evidence | True | True | 7.00 | 323 |
| long-context-retrieval | True | True | 8.10 | 150 |
| security-boundary | False | True | 12.10 | 683 |

## Enntity · distribution fidelity (prompt-logprob NLL)

| Bucket | Scored tokens | Mean NLL (nats) | Perplexity | Non-finite | Seconds |
|---|---:|---:|---:|---:|---:|
| Short mix | 24,205 | 1.31544 | 3.73 | 0 | 34.89 |
| Long 32K doc | 31,466 | 0.60890 | 1.84 | 0 | 33.24 |
| Overall | 55,671 | 0.91609 | 2.50 | 0 | 68.13 |

## Enntity · long-context 2-hop needles

Overall: **24/24** (100.00%) in 184.66 s.

| Target depth | Median prompt tokens | Passed | Seconds |
|---:|---:|---:|---:|
| 16384 | 19,113 | 6/6 | 14.48 |
| 32768 | 38,153 | 6/6 | 28.05 |
| 65536 | 76,233 | 6/6 | 54.48 |
| 131072 | 144,573 | 6/6 | 87.65 |

## RigMark · generation, median

| Workload | Tok/s | Last output (s) | Output tokens | Gates |
|---|---:|---:|---:|---:|
| code | 98.26 | 60.53 | 5921 | 5/5 |
| prose | 57.35 | 28.76 | 1637 | 5/5 |
| structured | 163.50 | 6.30 | 997 | 5/5 |

## RigMark · concurrency

Code prompts started together, 256 output tokens each, median of 3 rounds. Aggregate throughput includes prefill and scheduling.

| Requests | Aggregate tok/s | Per-stream tok/s | Per-stream TTFT (s) |
|---:|---:|---:|---:|
| 1 | 75.52 | 80.11 | 0.27 |
| 2 | 100.73 | 55.95 | 0.33 |
| 4 | 136.88 | 40.88 | 0.53 |
| 8 | 175.25 | 26.84 | 0.96 |

## SparkGLM · staggered C4

| Round | Wall (s) | Stream TTFT (s) | Longest visible gap (s) | Full streams |
|---|---:|---|---:|---|
| warmup | 35.86 | 5.04, 18.58, 18.52, 18.45 | 0.96 | True |
| 1 | 36.30 | 5.03, 19.50, 17.54, 18.43 | 0.95 | True |
| 2 | 35.75 | 5.02, 18.60, 18.54, 18.47 | 1.00 | True |
| 3 | 35.99 | 5.02, 19.47, 17.54, 18.42 | 0.96 | True |

Median measured wall time **35.99 s**.

## RigMark · prefill

| Prompt tokens | First TTFT (s) | First tok/s | Replay TTFT (s) | Replay tok/s | First cache evidence |
|---:|---:|---:|---:|---:|---|
| 8192 | 2.23 | 3,664.76 | 0.03 | 321,898.70 | zero cached tokens reported |
| 32768 | 8.75 | 3,744.48 | 0.04 | 788,830.04 | zero cached tokens reported |
| 65536 | 17.35 | 3,777.37 | 0.06 | 1,024,752.55 | zero cached tokens reported |
| 131072 | 35.43 | 3,699.00 | 0.11 | 1,229,983.86 | zero cached tokens reported |
| 262144 | 75.61 | 3,467.08 | 0.19 | 1,350,979.18 | zero cached tokens reported |
