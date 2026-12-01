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
| 262,653 | 94.1 | 62.4 | 86.6 | 95.4% / 48.5% / 73.6% |
| 526,806 | 67.9 | 72.6 | 64.5 | 86.5% / 83.9% / 83.5% |
| 791,222 | 61.1 | 63.6 | 55.3 | 94.1% / 95.1% / 84.4% |
| 1,026,547 | 50.8 | 54.1 | 46.6 | 91.9% / 96.7% / 79.6% |

The first four checkpoints come from the December 1 clean-start rerun. The last four come from the continuous million-token run, with Prompt 2 at 262,653 updated from the independent repeat below. Within each run, each prompt suite used the loaded context. The next fill continued from there with new repository content.

## Peak decode speeds in the published graph

Each plotted value is the fastest of the three measured replies to that prompt in that checkpoint’s suite. Warmups are excluded. The table above reports the corresponding medians and pooled MTP acceptance.

| Occupied tokens before prompts | P1 max (tok/s) | P2 max (tok/s) | P3 max (tok/s) |
|---:|---:|---:|---:|
| 12,288 | 135.36 | 136.03 | 127.90 |
| 28,672 | 126.05 | 126.72 | 119.35 |
| 61,440 | 110.70 | 111.08 | 105.19 |
| 126,976 | 113.39 | 113.91 | 108.35 |
| 262,653 | 97.65 | 95.88 | 87.34 |
| 526,806 | 69.24 | 74.41 | 67.38 |
| 791,222 | 61.37 | 65.01 | 57.64 |
| 1,026,547 | 53.80 | 54.17 | 46.63 |

## 256K Prompt 2 repeat

A fresh launch used the original IQ3_S weights and server binary. It ingested the same first 16 repository chunks, reached the same **262,653 tokens before the suite**, and ran the original Python warmup and three measured Python replies before Prompt 2. The first mmap/read request had **263,307 prompt tokens** in both runs. The client retained the actual conversation between repetitions.

| Measured repetition | Output tokens | Decode (tok/s) | Draft accepted / proposed | MTP acceptance |
|---:|---:|---:|---:|---:|
| 1 | 123 | 44.76 | 58 / 192 | 30.2% |
| 2 | 80 | 62.41 | 49 / 90 | 54.4% |
| 3 | 80 | 95.88 | 59 / 60 | 98.3% |

The graph plots the fastest reply, **95.88 tok/s**, which accepted 59 of 60 draft tokens. Across the three replies the median was **62.41 tok/s** and pooled acceptance was **166/342 (48.5%)**. The first run peaked at **91.45 tok/s**, with a median of **53.05 tok/s** and **164/375 (43.7%)** pooled acceptance. [Repeat measurements and run identity](p2-256k-retest.json) · [Original measurements](full-curve-summary.json)

The speed difference tracked how many draft tokens the target accepted at each verification step. On the first reply of the repeat, 30 verification steps accepted no draft tokens. On the third reply, 19 of 20 steps accepted all three proposals. Replies two and three produced identical text within each run, but by the third question the model had also seen the second answer. All six replies finished normally on the same attention routes, with similar fault and eviction counts. This points to changing draft agreement across the conversation. The trace does not identify which input token changed a proposal.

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

### Reproducing the source fill and prompt sequence

From a clone of the ACO branch, materialize the measured repository revision in a separate worktree. Set `TOKENIZER_MODEL` to the Qwen3.8-27B GGUF used for tokenization (the recorded map used UD-Q3_K_XL) and `BIN` to the CUDA build’s `bin` directory. The inference server itself uses **UD-IQ3_S**. The map contains 257 source files and 64 byte-disjoint chunks of 16,384 native content tokens each.

```bash
git worktree add --detach ../aco-source-842729e8 842729e8e7652a6b6c5706383f97be909d0369b2
python3 .wiretail/execution/benchmarks/server/build-repo-prefill-map.py --source-root ../aco-source-842729e8 --payload-root "$PWD/aco-payload" --chunk-tokens 16384 --capacity-tokens 1048576 --model "$TOKENIZER_MODEL" --library-dir "$BIN"
sha256sum aco-payload/corpus.utf8
```

The expected SHA-256 of the 3,837,837-byte corpus is `643fb77c177cdfbfcb316bb870b4a2c1566470a4abaa53416dc042b8d52e1018`. The client checks each chunk’s digest before sending requests. Start the server with the article’s IQ3_S arguments, record its PID in `$RUN/server.pid` and redirect its output to `$RUN/server.log`. Use a fresh server and a new output directory for each series. The client reads those files to verify 256 admitted hot pages, 4× YaRN, GPU draft placement and a single GPU model process. [Article and exact launch settings](../publication/aco-article.md)

```bash
python3 .wiretail/execution/evidence/iq3s-yarn1m-20261201/run-iq3s-curve.py --series p2-256k --endpoint http://127.0.0.1:18080 --model qwen38-aco-iq3s-yarn1m --api-key-file "$API_KEY_FILE" --map "$PWD/aco-payload/map.json" --server-evidence-dir "$RUN" --output "$RUN/curve"
```

`p2-256k` runs the 16 source appends, the warmup, three Python replies and three mmap/read replies. To reproduce the original high-context campaign, use `--series full` on a fresh server with the same model, corpus and settings. It runs all three prompts at the 256K, 512K, 768K and final million-token checkpoints.
