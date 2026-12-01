# IQ3_S ACO 1M benchmark results

## Setup

- Model: Unsloth `Qwen3.8-27B-UD-IQ3_S.gguf`, HF revision `4af51b3542f775b0a8e4b310bfb3f17e01c306c9`
- Model SHA256: `d847e2c1e4aa276e4b7b8e9ad7628050e61e165d49ab995407bc36677a6f3864`
- Candidate server SHA256: `d4a6971cc9f2be8b227e938f8142a68044a1dcf7761ac52acdb1832069290326`
- Context: L=1,048,576, YaRN scale 4, original context 262,144
- ACO: selective pager, 256-token pages, 256 hot pages (65,536 tokens), probe-rerank
- KV: Turbo4 target and GPU-resident Turbo4 MTP draft, MTP n-max=3
- Batch/ubatch: 1024/256; one sequence; CUDA0; no context shift
- All measured requests used reasoning off, greedy sampling, seed 42.
- Context was filled once in order from non-overlapping repository chunks. No disk snapshots or old-context replay were used. At each checkpoint the three prompts ran in the same live context, followed by new chunks for the next checkpoint.

## Full curve

Decode and acceptance columns are P1/P2/P3 medians/aggregates from three measured requests per prompt; warmups are excluded. The low checkpoints were independently rerun from an empty server context on 2026-12-01. The 256K, 512K, 768K, and 1M suites are from the preceding full curve run.

| Occupancy target | Actual pre-suite occupancy | Fresh append prefill (tok/s) | Decode P1/P2/P3 (tok/s) | MTP acceptance P1/P2/P3 |
|---:|---:|---:|---:|---:|
| 12,288 | 12,288 | 1,243.9 (12,213 new source tokens) | 134.3 / 133.3 / 122.3 | 98.3% / 76.1% / 79.5% |
| 28,672 | 28,672 | 920.5 (10,869 new source tokens) | 125.3 / 126.2 / 119.2 | 98.3% / 100.0% / 94.9% |
| 61,440 | 61,440 | 568.4 (9,494 new source tokens) | 110.1 / 110.8 / 104.6 | 98.6% / 100.0% / 94.9% |
| 126,976 | 126,976 | 741.6 (8,065 new source tokens) | 112.9 / 113.1 / 101.8 | 98.9% / 100.0% / 90.0% |
| 262,144 | 262,653 | 675.6 (16,417 new prompt tokens) | 94.1 / 53.1 / 86.6 | 95.4% / 43.7% / 73.6% |
| 524,288 | 526,806 | 524.6 (16,417 new prompt tokens) | 67.9 / 72.6 / 64.5 | 86.5% / 83.9% / 83.5% |
| 786,432 | 791,222 | 427.6 (16,417 new prompt tokens) | 61.1 / 63.6 / 55.3 | 94.1% / 95.1% / 84.4% |
| 1,026,544 | 1,026,547 | 310.7 (4,105 new prompt tokens) | 50.8 / 54.1 / 46.6 | 91.9% / 96.7% / 79.6% |

Fresh append sizes differ at the lower CPU-matched points because the client truncated the final mapped source chunk to land on each requested occupancy after the preceding prompt suite had added conversation tokens. The associated fill rates are therefore not equal-sized chunk comparisons. The 1M run's final append was also partial. Prompt-suite prefill rates are recorded separately in the machine-readable summaries.

## Verification of the repeated P1 acceptance

The 2026-12-01 clean rerun began with empty server context and an empty GPU except for 41 MiB of baseline use. Its audit verified 40 prompt request bodies plus 11 fill bodies, distinct request hashes, the expected cumulative source-message counts at each checkpoint, contiguous/non-overlapping source byte ranges, actual token counts, and cache-prefix reuse. P1 generated the same 159-token completion across checkpoints in both runs. Its clean-rerun acceptance counts were 354/360, 354/360, 355/360, and 356/360 at 12K, 28K, 61K, and 127K. Thus the near-identical rates are in the raw per-request counters, not a rounded-summary artifact; this generic P1 prompt produced the same completion despite different loaded repository context.

## Machine-readable results and raw artifacts

- `full-curve-summary.json`: aggregate records for the 256K, 512K, 768K, and 1M suites.
- `clean-low-points-summary.json`: clean rerun aggregates for 12K, 28K, 61K, and 127K.
- `clean-rerun-audit.json`: request/source/hash audit for the clean rerun.
- Full raw SSE, request bodies, logs, launcher arguments, and source map remain outside Git under `/srv/ai/paged-kv/results/aco-q3-yarn1m-20261130/` in `accounting-iq3s-yarn1m-full-off/` and `accounting-iq3s-yarn1m-cpu-points-clean-rerun-20261201/`.

The managed llama service was restored and health-checked after the run. ComfyUI remains stopped because it could not restart with only about 110 MiB free while the managed llama model occupied the GPU.
