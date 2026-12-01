# How ACO fits a million-token Qwen context on an RTX 4080

A 16 GiB RTX 4080 ran dense Qwen3.8-27B UD-IQ3_S with a **1,048,576-token YaRN context, 65,536 tokens of hot Turbo4 target KV and full-context Turbo4 MTP on GPU**. With 1,026,547 tokens occupied before the final prompt suite, median decode reached 50.8 tok/s for Python generation, 54.1 tok/s for a prose explanation and 46.6 tok/s for Bash generation. The original November 11 sizing study used IQ4_XS weights. The December 1 benchmark establishes the million-token result for **IQ3_S**. [Configuration, measured curve and run identities](../evidence/iq3s-yarn1m-20261201/README.md)

## Position encoding and page placement

YaRN extends the positions the model can represent. ACO determines where the corresponding K and V are stored. The tested run kept Qwen's native rotary geometry and used the following flags.

```bash
-c 1048576 --rope-scaling yarn --rope-scale 4 --yarn-orig-ctx 262144
```

Qwen's native context is 262,144 tokens. Setting the scale to 4 gives a frequency scale of 0.25. Both the target and the native MTP graph use those parameters. Changing the scale requires a fresh context because previously written keys carry the rotation for their original positions. [Qwen model configuration](https://huggingface.co/Qwen/Qwen3.8-27B/raw/main/config.json) · [Qwen usage guidelines](https://huggingface.co/Qwen/Qwen3.8-27B#usage-guidelines) · [YaRN paper](https://arxiv.org/abs/2309.00071)

The model has 24 query heads and four KV heads. Its `qwen35` graph applies partial, interleaved rotary embeddings to 64 dimensions of each 256-dimensional attention head. The router captures the rotated query and scores cold pages against their stored keys. Promotion copies those encoded keys and values back into the GPU pool with their logical positions intact. [Qwen graph](../../../src/models/qwen35.cpp) · [Router](../../../src/llama-kv-router-job.cpp)

## What grows from 256K to 1M

At 256 tokens per page, the million-token context has **4,096 logical pages and 256 physical target pages on GPU**. For this model and Turbo4 layout, each target page across the paged layers takes 4,325,376 bytes. The fixed hot pool therefore occupies exactly 1,056 MiB at either context capacity.

| Owner | 262,144-token capacity | 1,048,576-token capacity |
|---|---:|---:|
| GPU target KV, 65,536 hot tokens | 1,056 MiB | 1,056 MiB |
| Full-context GPU draft KV | About 264 MiB | 1,056 MiB |
| Canonical target KV payload at full occupancy, host RAM | 4.125 GiB | 16.5 GiB |
| Logical target pages | 1,024 | 4,096 |

The 1M startup record reports `target_bytes=1107296256`, `mtp_bytes=1107296256` and all 256 requested pages admitted. The GPU-wide post-load sample recorded **15,338 MiB used and 658 MiB free**. That is a startup sample. Peak inference use also depends on the graph shape, scratch space and other device allocations. Host backing grows as pages seal. The host figures above describe KV payload capacity, one component of the process's total RAM use.

Model weights, GPU target KV, draft KV, catalogue staging and compute scratch have separate owners. Scaling context increases draft KV and the logical catalogue. It leaves the bounded target pool the same size. Admission accounts for the bytes already committed and reserved before testing the requested hot pool. Additive reporting of estimated workspace and measured GPU usage would count some memory twice. [Admission code](../../../src/llama-cache-budget.cpp) · [October admission measurements](pager-admission-memory-accounting.md)

## What the long run exercised

The server used one slot, CUDA flash attention, batch 1,024, microbatch 256 and up to three native draft tokens. It ingested non-overlapping chunks of repository files across the native-limit, 512K and 768K checkpoints and reached 1,028,005 occupied tokens after the final prompt suite. This establishes capacity, ingest speed, decode speed and MTP acceptance. The separate A/B/A retrieval and multi-turn tool checks exercise page promotion and preservation of instructions. [1M measurements](../evidence/iq3s-yarn1m-20261201/README.md) · [Promotion check](../upstream/ACO_REVIEW_20261118.md#validation-of-this-cleanup) · [Tool-call results](aco-tool-conversation-retention-20261111.md#validation)

## Implications for other weights and architectures

At the same KV geometry, a larger weight file leaves less room for the hot pool and the full-context draft. The 1M result used IQ3_S weights and MTP3. The native-256K four-mode throughput comparison used IQ4_XS and MTP2. Use the actual allocator and a workload at the intended geometry when sizing another quantization or GPU. [Native ACO guide](../../../docs/aco.md)

The November study identified two options for tighter memory budgets. A selector could stage only active catalogue layers, or a separately paged draft cache could follow the target's turn-level selection. The latter would need to preserve draft carry across speculative rejection and rollback. Both are design alternatives. The measured IQ3_S configuration uses the existing full-context GPU draft. Hybrid and sparse models can share the page store, transfer and publication mechanisms once their attention provider supplies the appropriate query, eligible layers and masks. [Portability boundaries and model extensions](../upstream/ACO_REVIEW_20261118.md#extending-attention-models)
