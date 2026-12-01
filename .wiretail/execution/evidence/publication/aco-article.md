# Qwen3.8-27B reaches 99% of GPU decode speed near 64K and 9× CPU offload near 256K on an RTX 4080

**Attention-Aware Context Offloading (ACO) keeps a dense model's active KV pages in VRAM and its larger history in system RAM.** With 64K hot on a 16GB RTX 4080, Qwen3.8-27B generated Python at **79.69 tok/s** around 64K occupied tokens. Keeping the target cache entirely in VRAM produced **80.70 tok/s**. As the conversation grew to 256,000 tokens, ACO delivered **8.5–8.9×** the decode speed of CPU KV offload across three prompts. The strongest comparison was **48.83 versus 5.49 tok/s** on the file-I/O explanation.

![Maximum decode throughput on three prompts at 256,000 occupied tokens with MTP enabled](aco-figures/figures/05_mtp_long_context.png)

The same card also ran **over one million occupied tokens with 64K hot**, using the smaller IQ3_S weights and 4× YaRN. At 1,026,547 tokens, the three prompts decoded at medians of **50.8, 54.1 and 46.6 tok/s** with native multi-token prediction (MTP). [Million-token results](../iq3s-yarn1m-20261201/README.md)

Last time, I pushed Qwen3.8-27B past 100 tokens per second on this card. This time the question was what happens *after* loading a repository. A coding agent needs the instruction that started the session, the current tool result, and sometimes one function it read an hour ago. The following three decisions made that practical. [The earlier 100 tok/s article](https://medium.com/@paulvanliew/i-made-qwen3-8-27b-run-2-5-faster-breaking-100-tok-s-on-a-16gb-rtx-4080-72b6a99d7a42)

- **Rank at the start of a turn.** The incoming query identifies useful history. In a source-file recall test, the server brought back the page containing the requested function and the generated replacement passed all ten behavior checks. [File-recall test](../NATURAL_FILE_PROMOTION_20261104.md)
- **Protect the conversation a tool needs.** The server preserves instructions, tool definitions and recent turns within the hot budget. A ten-turn coding-agent test produced ten correct file reports through 83,656 occupied tokens, past the 64K GPU cache. [Tool-conversation results](../ACO_ARTICLE_20261111.json)
- **Keep the draft on the GPU.** Target and draft follow the same turn through page changes, speculative rejection and rollback. In the ten-turn test, the target accepted 218 of 224 drafted tokens (**97.3%**). [MTP counters](../ACO_ARTICLE_20261111.json)

## Decode performance through native 256K

The comparison uses Qwen3.8-27B UD-IQ4_XS with GPU model weights in all three configurations. **GPU** keeps the target KV in VRAM. **CPU** keeps Q4_0 target KV in system RAM. **ACO** keeps Turbo4 target pages hot in VRAM with the full history backed by RAM. Each uses native MTP with Turbo4 draft KV on the GPU and a maximum draft length of two. Decode figures report the fastest of three measured responses to each prompt with reasoning off.

![Maximum Python code-generation decode speed with MTP across context lengths](aco-figures/figures/03_mtp_prompt_1.png)

On the Python sorted-list prompt, ACO and full GPU open at **102.48 and 102.46 tok/s** at 6K. Around 64K, ACO reaches **79.69 tok/s**, compared with **80.70** for GPU and **17.68** for CPU offload. At **78,848 occupied tokens**, beyond the 65,536-token hot pool, ACO still reaches **74.20 versus 83.85 tok/s** for fully resident GPU KV on the same Python prompt, or **88.5%**. ACO continues to **70.61 tok/s** around 128K, **66.52 tok/s** at 192K and **61.23 tok/s** at 261,120 occupied tokens.

At the shared long-context point of **256,000 occupied tokens** (250K), even the CPU comparison benefits from the branch's GPU-resident draft cache.

| Prompt | ACO with MTP (tok/s) | CPU offload with MTP (tok/s) | Speedup |
|---|---:|---:|---:|
| Python sorted-list merge | 61.13 | 7.21 | 8.47× |
| mmap versus read | 48.83 | 5.49 | 8.89× |
| Bash directory watcher | 55.35 | 6.50 | 8.51× |

The code-generation result carries across all four reasoning settings. At 261,120 occupied tokens, the Python prompt reaches **61.23 tok/s** with reasoning off, **58.79** with low, **58.03** with medium, and **58.03** with xhigh.

![Maximum ACO Python-prompt decode speeds across reasoning modes](aco-figures/figures/11_aco_prompt_1_reasoning.png)

## How ACO ranks, moves and reuses pages

**New tokens start on the GPU.** The model computes their attention keys and values and writes them into 256-token pages. Once a historical page is complete, the server can copy its Turbo4 payload to RAM asynchronously. When the copy is valid and outstanding GPU users have finished, the pager can reuse the physical slot. The backing retains the page's logical position, contents and version. On this model, the 64K hot target payload occupies **1.03 GiB**, a quarter of the **4.125 GiB** required for a fully resident 256K target cache. Draft KV, model weights, graph workspace and other allocations are separate.

**A question selects pages by their contents.** The `probe-rerank` router uses four query probes and compact page summaries to shortlist candidates. The full rerank path scores candidate keys by the normalized attention probability mass they receive. One relevant page can return even if the rest of the file stays in RAM. Large new input spans take a shorter route on the supported Qwen hybrid architecture. The leading recurrent blocks and the first full-attention query projection supply an early ranking, while short recall questions retain the richer layer evidence.

**A promotion becomes visible after the copy completes.** ACO authenticates the sequence, page generation and content version before publishing the new physical mapping. It holds the chosen historical pages stable during generation and MTP verification. In one live coding turn at **163,744 occupied tokens**, the router ranked logical page 266 first, loaded it into slot 40 and recorded its use by both target and MTP continuation graphs. The reply generated **1,370 tokens at 68.41 tok/s**, with zero further promotions during decode. [Live promotion record](../ACO_ARTICLE_20261111.json)

**Cold-file recall works through ordinary chat.** In a separate test, the model first read a C++ source file, then received 96K tokens from other files and an unrelated question. At 133,777 occupied tokens, the user asked for an optimization to the original function without resending the source. Its relevant page was cold before the request. The server promoted it, published it and used it for target attention. The generated replacement compiled unchanged and passed ten differential checks. The measured transfer of eight page bundles (33 MiB) took **5.1 ms**. Ranking the keys took **775 ms**, and the first generated token arrived in **2.78 s**. These measurements distinguish the copy from the rest of turn setup. [Recall, code checks and turn timings](../NATURAL_FILE_PROMOTION_20261104.md)

## Preserving instructions, tools and speculative state

A conversation includes different kinds of history. ACO protects initial system and developer instructions and tool definitions, prioritizes a small latest user goal, and retains a contiguous recent exchange within the hot budget. That keeps a tool call alongside its result. Older history remains eligible for attention-based selection.

The server follows source-message roles through Qwen's native chat template. This matters when the template wraps tool output in user-like delimiters or when a source file contains literal role markers. A second render on the CPU locates message boundaries with temporary markers. Removing them must reproduce the original prompt byte for byte before the server uses those offsets. The model receives the original prompt. For a tool continuation, the query ends at the assistant-response boundary, after the tool results.

The active write page stays writable even if it also contains history. Long outputs use a rolling generation window. With 64K hot, its automatic budget is 16K. Older completed output pages can be sealed and recycled while protected instructions remain resident.

MTP keeps its own full-context Turbo4 KV on the GPU. When pages move, newly written target rows must be visible to packed attention, causal positions must agree with the relocated rows, and the draft must consume the target hidden state from the correct token. ACO coordinates the target, recurrent and draft state on rollback. A cached query that needs reevaluation invalidates its old draft carry before the server processes earlier positions. The ten-turn tool test exercised these boundaries beyond the hot cache. [Implementation guide](../../../../docs/aco.md) · [Tool and MTP validation](../ACO_ARTICLE_20261111.json)

## GPU MTP also speeds up conventional CPU offload

The branch exposes independent MTP KV placement through `--spec-draft-kv-device gpu`. On the tested master build, native MTP inherits the CPU target KV placement. Giving the draft its own Turbo4 GPU cache raises Python decode from **15.12 to 17.68 tok/s** around 64K, and from **10.12 to 12.02 tok/s** around 128K. The corresponding Bash gains are **10.5% and 17.6%**. The ACO comparisons above use the faster CPU configuration.

![CPU KV offload with GPU-resident MTP compared with master native MTP](aco-figures/figures/06_cpu_mtp_placement.png)

With MTP off, ACO produces **37.45–37.57 tok/s** across the three prompts at 256,000 occupied tokens. CPU KV offload gives roughly **3 tok/s** at that point. On Python, enabling MTP takes ACO from **37.51 to 61.13 tok/s**. [MTP-off and MTP-on comparison graphs](aco-figures/GALLERY.md)

## Prefilling a repository

![Backend prefill speed with MTP enabled across context lengths](aco-figures/figures/09_prefill_mtp_on_context.png)

Each append brings in new mapped repository content. ACO processes the first 8K append at **1,402 tok/s**, reaches **817 tok/s** around 64K, and finishes at **614 tok/s** near native 256K. The full-GPU curve measures **559 tok/s** around 64K. These are backend prompt-stage rates. Counting only new tokens over the whole client request, the final ACO append delivers **603 tok/s**. [Prefill curve and source data](aco-figures/README.md)

## A million tokens with YaRN and 64K hot

The same RTX 4080 served Qwen3.8-27B UD-IQ3_S at **1,048,576 allocated tokens** with **65,536 hot**, **4× YaRN** and **GPU Turbo4 MTP with a maximum draft length of three**. The client grew one conversation with new repository chunks, ran all three prompts at each checkpoint, and ended at **1,028,005 occupied tokens**. Here are the high-context measurements with reasoning off.

| Occupied tokens before prompts | Python decode (tok/s) | mmap decode (tok/s) | Bash decode (tok/s) |
|---:|---:|---:|---:|
| 262,653 | 94.1 | 53.1 | 86.6 |
| 526,806 | 67.9 | 72.6 | 64.5 |
| 791,222 | 61.1 | 63.6 | 55.3 |
| 1,026,547 | 50.8 | 54.1 | 46.6 |

Each value is the median of three measured replies on IQ3_S. At the final checkpoint the target accepted **91.9%, 96.7% and 79.6%** of drafted tokens across the Python, mmap and Bash runs respectively. The IQ4_XS graphs above report peak rates for the native-context comparison. [IQ3_S results, request counts and run configuration](../iq3s-yarn1m-20261201/README.md)

YaRN scales token positions. ACO controls the placement of the resulting KV. The 1M run used `-c 1048576 --rope-scaling yarn --rope-scale 4 --yarn-orig-ctx 262144`. The smaller weight quantization leaves room in VRAM for both a 64K hot target pool and the full 1M draft cache, about **1.03 GiB each**. Relative to 256K with the same hot pool, the full draft payload adds **792 MiB** in VRAM. The full target backing payload grows from **4.125 GiB to 16.5 GiB** in system RAM as completed pages accumulate. [Launch guide](../../../../docs/aco.md#launch) · [KV memory breakdown](../../engineering-notes/aco-yarn-1m-feasibility-20261111.md)

## Extending ACO to sparse attention

The measured implementation serves Qwen3.8-27B. Its page store, transfer queue, eviction rules and versioned mappings can also serve a model with a different selector. A Qwen3.8-Flash-Next integration would take block choices from its native sparse indexer, fetch any missing KV pages and translate selected token positions into GPU slots. The model's sparse mask would still govern attention. Such an adapter must honor each layer's selection cadence and keep auxiliary index, recurrent and draft state consistent across rollback. A direct correctness check would compare cold-page recall against the same sparse model with fully resident KV. [Model and backend integration guide](../../../../docs/aco.md#extending-model-and-backend-support)

## Reproducing the comparisons

The native comparison used an RTX 4080 16GB, Ryzen 7950X3D and 64GB RAM under Linux, with batch/microbatch **1024/256**, one sequence, 16 CPU threads, flash attention, greedy sampling and seed 42. Each prompt had a 40-token warmup and three measured repetitions with a 400-token output budget. Context sizes use **1K = 1,024 tokens**. The chart data includes exact occupied counts and individual decode repetitions. [Graph pack and plotted data](aco-figures/README.md)

Thanks to Buun/spiritbuun and llama.cpp for the runtime, the Qwen team for the model, Daniel Han and Unsloth for the quantizations, and the NVIDIA CUDA ecosystem. The branch and launch guide are public. [ACO source](https://github.com/vanwho/buun-llama-cpp/tree/plan/attention-aware-kv-paging) · [Setup guide](../../../../docs/aco.md) · [Buun](https://github.com/spiritbuun/buun-llama-cpp) · [llama.cpp](https://github.com/ggml-org/llama.cpp) · [Unsloth](https://huggingface.co/unsloth)
