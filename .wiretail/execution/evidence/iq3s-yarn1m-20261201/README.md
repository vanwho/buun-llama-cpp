# Qwen3.8-27B at one million tokens on an RTX 4080

Attention-Aware Context Offloading (ACO) ran a dense Qwen3.8-27B model with **1,048,576 tokens of capacity and a 65,536-token GPU hot cache** on a 16 GiB RTX 4080. At **1,026,547 occupied tokens**, it decoded the three benchmark prompts at **50.8, 54.1 and 46.6 tok/s** with native GPU MTP. The server finished the final suite at 1,028,005 occupied tokens.

## Decode speed and MTP acceptance

Prompt 1 generates a Python function to merge sorted lists. Prompt 2 explains `mmap` versus `read`. Prompt 3 generates a Bash directory watcher. Each checkpoint used one 40-token warmup, then three measured requests per prompt with a 400-token output limit. All requests used reasoning off, greedy sampling and seed 42. Each speed is the median of three runs. Acceptance divides total accepted draft tokens by total proposed draft tokens for that prompt.

| Occupied tokens before prompts | P1 decode (tok/s) | P2 decode (tok/s) | P3 decode (tok/s) | MTP acceptance P1 / P2 / P3 |
|---:|---:|---:|---:|---:|
| 12,288 | 134.3 | 133.3 | 122.3 | 98.3% / 76.1% / 79.5% |
| 28,672 | 125.3 | 126.2 | 119.2 | 98.3% / 100.0% / 94.9% |
| 61,440 | 110.1 | 110.8 | 104.6 | 98.6% / 100.0% / 94.9% |
| 126,976 | 112.9 | 113.1 | 101.8 | 98.9% / 100.0% / 90.0% |
| 262,653 | 94.1 | 53.1 | 86.6 | 95.4% / 43.7% / 73.6% |
| 526,806 | 67.9 | 72.6 | 64.5 | 86.5% / 83.9% / 83.5% |
| 791,222 | 61.1 | 63.6 | 55.3 | 94.1% / 95.1% / 84.4% |
| 1,026,547 | 50.8 | 54.1 | 46.6 | 91.9% / 96.7% / 79.6% |

The first four checkpoints come from the December 1 clean-start rerun. The last four come from the continuous million-token run. Within each run, each prompt suite used the loaded context. The next fill continued from there with new repository content.

## Fresh-content prefill

These are the last append requests before each prompt suite. Backend speed uses the server’s prompt-processing timer. Wall speed divides new prompt tokens, including message framing, by the elapsed time for the complete append request. The client shortened the final chunk where needed to land on a checkpoint.

| Occupied tokens before prompts | New prompt tokens in last append | Request wall time (s) | Backend prefill (tok/s) | Net-new wall speed (tok/s) |
|---:|---:|---:|---:|---:|
| 12,288 | 12,285 | 9.96 | 1,248 | 1,233 |
| 28,672 | 10,901 | 11.96 | 916 | 911 |
| 61,440 | 9,527 | 16.90 | 567 | 564 |
| 126,976 | 8,096 | 11.07 | 743 | 731 |
| 262,653 | 16,417 | 24.58 | 676 | 668 |
| 526,806 | 16,417 | 31.80 | 525 | 516 |
| 791,222 | 16,417 | 39.16 | 428 | 419 |
| 1,026,547 | 4,105 | 14.17 | 311 | 290 |

Near one million tokens, the last full-sized append processed **16,416 new tokens at 366 tok/s backend and 358 tok/s wall**. The final shorter append left room for all three prompts and their replies.

## Configuration and reproducibility

| Setting | Value |
|---|---|
| Model | Unsloth Qwen3.8-27B UD-IQ3_S |
| Position encoding | YaRN factor 4, native context 262,144 |
| Target KV | Turbo4 K and V, 256 resident GPU pages × 256 tokens, `probe-rerank` |
| Native MTP | Full-context Turbo4 draft K and V on GPU, up to three draft tokens |
| Execution | CUDA0, flash attention, batch 1,024, microbatch 256, one slot, context shift off |

The full run appended **1,019,880 mapped repository tokens** in 63 requests. The smaller-checkpoint audit verified the bodies of all 40 prompt requests and 11 fill requests, non-overlapping source byte ranges and prefix reuse. Prompt 1 produced the same 159-token completion at the four smaller checkpoints. The accepted/proposed totals were **354/360, 354/360, 355/360 and 356/360**, respectively. [Request and source audit](clean-rerun-audit.json)

- Model revision `4af51b3542f775b0a8e4b310bfb3f17e01c306c9`, GGUF SHA-256 `d847e2c1e4aa276e4b7b8e9ad7628050e61e165d49ab995407bc36677a6f3864`.
- Candidate server SHA-256 `d4a6971cc9f2be8b227e938f8142a68044a1dcf7761ac52acdb1832069290326`.
- The two JSON summaries contain the measured request timings and draft counters. [Smaller checkpoints](clean-low-points-summary.json) · [256K through 1M checkpoints](full-curve-summary.json)
- The benchmark host retains the launch arguments, fill records and request streams under `/srv/ai/paged-kv/results/aco-q3-yarn1m-20261130/` in `accounting-iq3s-yarn1m-cpu-points-clean-rerun-20261201/` and `accounting-iq3s-yarn1m-full-off/`.
