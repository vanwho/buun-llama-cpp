# ACO graphs and captions

The two IQ3_S graphs cover eight measured checkpoints with reasoning off, 4× YaRN, GPU MTP-3 and 65,536 hot target-KV tokens. IQ3_S decode points are the fastest of three measured replies. The eleven native IQ4_XS graphs use the earlier full-length benchmark campaigns, with occupied contexts of at least 8,192 tokens. Native decode points are maxima of three measured repetitions.

## ACO decode at 1M occupied tokens

![ACO decode at 1M occupied tokens](figures/12_iq3s_yarn_1m_decode.png)

At 1,026,547 tokens before the suite, Python reached 53.8 tok/s, mmap versus read 54.2, and Bash 46.6.

At the 262,653-token checkpoint, the Prompt 2 repeat reached **95.88 tok/s** on its fastest reply. The median was 62.41 tok/s and pooled draft acceptance was 48.5%. The other prompt points come from the original suites. [Per-request measurements](../../iq3s-yarn1m-20261201/README.md#256k-prompt-2-repeat)

## IQ3_S prefill on fresh repository appends

![IQ3_S prefill on fresh repository appends](figures/13_iq3s_yarn_1m_prefill.png)

The three equal-sized 16,417-token appends processed at 675.6, 524.6 and 427.6 input tok/s. The final full-sized append processed 16,416 new tokens at 366 tok/s, reaching 1,022,443 prompt tokens.

## Maximum decode with MTP on around 64K context

![Maximum decode with MTP on around 64K context](figures/01_mtp_64k_comparison.png)

Around 64K on P1, ACO reached 79.69 tokens/s, GPU reached 80.70, and CPU reached 17.68.

## Maximum decode with MTP on across prompt types

![Maximum decode with MTP on across prompt types](figures/02_mtp_context_comparison.png)

At 250K filled context, ACO measured 61.13, 48.83, and 55.35 tokens/s on P1, P2, and P3, compared with CPU at 7.21, 5.49, and 6.50.

## Maximum decode with MTP on for P1 Python merge

![Maximum decode with MTP on for P1 Python merge](figures/03_mtp_prompt_1.png)

ACO measured 101.72 tokens/s at the 12,288-token checkpoint and 61.23 tokens/s near full 256K context on P1.

## Maximum decode with MTP on for P3 Bash watcher

![Maximum decode with MTP on for P3 Bash watcher](figures/04_mtp_prompt_3.png)

ACO measured 91.34 tokens/s at the 12,288-token checkpoint and 55.35 tokens/s at 250K filled context on P3.

## Maximum decode with MTP on at 250K filled context

![Maximum decode with MTP on at 250K filled context](figures/05_mtp_long_context.png)

At 256,001 occupied tokens, ACO measured 61.13, 48.83, and 55.35 tokens/s across P1, P2, and P3.

## Maximum decode by CPU MTP placement

![Maximum decode by CPU MTP placement](figures/06_cpu_mtp_placement.png)

Around 64K on P1, CPU + GPU MTP measured 17.68 tokens/s and master CPU + MTP measured 15.12, a 16.9% gain.

## Maximum decode with MTP off across prompt types

![Maximum decode with MTP off across prompt types](figures/07_non_mtp_context_comparison.png)

At 250K filled context, ACO measured 37.51, 37.57, and 37.45 tokens/s on P1, P2, and P3.

## Maximum ACO decode with MTP on and off

![Maximum ACO decode with MTP on and off](figures/08_aco_mtp_on_off.png)

At 250K filled context on P1, ACO measured 61.13 tokens/s with MTP on and 37.51 tokens/s with MTP off.

## Backend prefill with MTP on across context lengths

![Backend prefill with MTP on across context lengths](figures/09_prefill_mtp_on_context.png)

With MTP on, ACO ingested fresh repository chunks at 1,402 backend tokens/s on the first 8K append and 614 tokens/s near full 256K context.

## Maximum decode with MTP on for P2 mmap vs read

![Maximum decode with MTP on for P2 mmap vs read](figures/10_mtp_prompt_2.png)

ACO measured 79.85 tokens/s at the 12,288-token checkpoint and 48.83 tokens/s at 250K filled context on P2.

## Maximum ACO Prompt 1 decode across reasoning modes

![Maximum ACO Prompt 1 decode across reasoning modes](figures/11_aco_prompt_1_reasoning.png)

With MTP enabled near full 256K context, Prompt 1 reached 61.23 tokens/s with reasoning off, 58.79 with low, 58.03 with medium, and 58.03 with xhigh. Each line uses the maximum of three measured repetitions at every context point.

[Million-token decode data](data/iq3s_yarn_1m_curve.csv) · [Million-token prefill data](data/iq3s_yarn_1m_prefill.csv) · [Native campaign plotted data](data/chart-data.csv)
