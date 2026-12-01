# Qwen3.8-27B at 54 tok/s past a million tokens on a 16GB RTX 4080

*Attention-Aware Context Offloading keeps 64K tokens of KV on the GPU and brings older pages back from system RAM when a question calls for them.*

![ACO on an RTX 4080 with a 1M context window and a 64K GPU hot cache](aco-figures/figures/cover.png)

I built **Attention-Aware Context Offloading (ACO)** so my coding agent could stay in the same conversation after a repository outgrew the GPU cache. My native Qwen3.8-27B setup had a 256K window on the RTX 4080. For this run I kept the 64K hot cache and quadrupled the window.

With **1,026,547 tokens** of source and chat history already loaded, Qwen generated a Python function at **53.80 tok/s**, explained `mmap` versus `read` at **54.17 tok/s**, and wrote a Bash directory watcher at **46.63 tok/s**. All three ran on the same 16GB card.[^million]

## What fits on the GPU

- **Model weights · 10.69 GiB.** The UD-IQ3_S quant fits all model layers on the card. Applying 4× YaRN position scaling to Qwen’s native 262,144-token context gives it 1,048,576 positions.
- **Hot target KV · 1.03 GiB.** Keys and values (KV) are what later tokens read during attention. A full window of Turbo4 target KV would take 16.5 GiB by itself. ACO keeps 256 pages of 256 tokens each in VRAM. Completed pages have backing in system RAM, and the next question helps decide which ones return.
- **Draft KV · 1.03 GiB.** Qwen’s native multi-token prediction (MTP) head has its own full-length Turbo4 cache on the GPU. It proposes up to three tokens at a time for the target to verify against the selected history.

## Decode speed from 12K to 1M

I filled each conversation with successive chunks of repository files. At each checkpoint I ran the three prompts with reasoning off. Each point shows the **fastest of three measured replies** to that prompt.[^method]

![Peak decode speeds for Python, file I/O and Bash as IQ3_S context grows to one million tokens](aco-figures/figures/12_iq3s_yarn_1m_decode.png)

Python reached **135.36 tok/s at 12K** (134.3 median, the figure on the cover) and **69.24 tok/s at 526,806 tokens**. At the final checkpoint the fastest `mmap` reply took **7.63 seconds to first token** and **9.11 seconds end to end**. The slowest of the nine final replies still reached **41.07 tok/s**. My first all-GPU setup on this card, with heavier weights and MTP off, ran at about 40.6 tok/s. [Original benchmark](aco-benchmark-notes.md#earlier-rtx-4080-benchmark)

## Near all-GPU speed at 64K, 9× CPU offload near 256K

To measure the benefit of KV placement, I used the native **UD-IQ4_XS** profile with MTP-2. All three configurations kept the weights on the GPU. The full-GPU and ACO runs used Turbo4 target KV. The CPU-offload run kept Q4_0 target KV in RAM and Turbo4 draft KV on the GPU.[^controls]

![Maximum Python decode speed with all-GPU KV, ACO and CPU KV as native context grows](aco-figures/figures/03_mtp_prompt_1.png)

Around 64K occupied tokens, Python reached **79.69 tok/s with ACO**, **80.70 with all-GPU KV** and **17.68 with CPU KV**. That’s about **99% of all-GPU speed**. At 78,848 tokens, beyond the hot cache, ACO still reached **74.20 tok/s** against **83.85 all-GPU**, or **88.5%**.

With **256,001 tokens** loaded, all three prompts ran more than eight times faster with ACO than with CPU KV.

| Prompt | ACO (tok/s) | CPU offload (tok/s) | Speedup |
|---|---:|---:|---:|
| Python sorted-list merge | 61.13 | 7.21 | 8.47× |
| `mmap` versus `read` | 48.83 | 5.49 | **8.89×** |
| Bash directory watcher | 55.35 | 6.50 | 8.51× |

With MTP off at that same checkpoint, Python still ran at **37.51 tok/s with ACO** and **2.98 tok/s with CPU KV**. [MTP-off curves](aco-figures/GALLERY.md#maximum-decode-with-mtp-off-across-prompt-types)

### Python across reasoning modes

![ACO Python decode speeds with reasoning off, low, medium and xhigh across the native context window](aco-figures/figures/11_aco_prompt_1_reasoning.png)

At **261,121 occupied tokens**, Python generated at **61.23 tok/s** with reasoning off, **58.79** on low and **58.03** on both medium and xhigh.

### GPU drafting also helps ordinary CPU offload

With the target KV still in RAM, `--spec-draft-kv-device gpu` moved the native draft cache onto the card. Against stock CPU draft placement, Python improved from **15.12 to 17.68 tok/s** around 64K and from **10.12 to 12.02 tok/s** around 128K. The ACO comparison above uses this faster CPU baseline.[^placement]

![CPU target KV with stock draft placement and with the draft on the GPU](aco-figures/figures/06_cpu_mtp_placement.png)

## How a cold page gets back into a reply

1. **Write and evict.** Qwen writes new KV on the GPU. When a page fills, ACO copies it to RAM asynchronously. Once the copy is valid and outstanding GPU reads finish, the slot can hold another page. The old page keeps its contents and its position in the conversation.
2. **Rank at the start of the turn.** Four query probes score compact page summaries. The `probe-rerank` router then checks the shortlisted keys against the question. A short question about an old function can bring back the pages covering that function. For a large source append, Qwen’s early query projection lets ranking run ahead of the main prefill.
3. **Promote and generate.** ACO copies the selected cold pages to VRAM and checks their identity before publishing the new mapping. The target keeps that history fixed while it generates and verifies MTP proposals. If changed history requires a query replay, the server rewinds target KV, draft state and recurrent state together.

In a **163,744-token coding session**, a question ranked a cold page from token **68,096** first. Both the target and the MTP continuation read it from its new GPU slot. The reply generated **1,370 tokens at 68.41 tok/s**. In another test, Qwen revisited a C++ function after 96K tokens from other files. Eight pages totaling **33 MiB** took **5.1 ms to transfer**. Its replacement function compiled and passed all ten checks. [Live trace and recall measurements](aco-benchmark-notes.md#file-recall-and-tool-use)

For tool calls, ACO uses the original message roles to keep instructions, tool definitions and recent call/result pairs together inside the hot budget. Older output pages can roll out as a reply grows. The client sends ordinary chat messages. In a ten-turn repository test, Qwen returned **10 correct file reports** through **83,656 tokens** and accepted **218 of 224** draft tokens. [Tool-use results](../ACO_ARTICLE_20261111.json)

## Ingesting the next file

![Backend prefill speeds for fresh repository chunks with native ACO, GPU KV and CPU KV](aco-figures/figures/09_prefill_mtp_on_context.png)

On the native profile, ACO processed the first 8K append at **1,402 input tok/s**. Near the end of the 256K fill it processed new input at **614 tok/s**, or **603 net-new tok/s** over the full request. With the 1M IQ3_S profile, the last full-sized append added **16,416 tokens** and reached **1,022,443 prompt tokens** at **366 tok/s backend** and **358 tok/s end to end**.[^prefill]

## Running ACO

The benchmark machine has an **RTX 4080 16GB, Ryzen 9 7950X3D and 64GB of RAM**. The launch guide includes copyable commands for the native IQ4_XS and million-token IQ3_S profiles. Both use a 64K hot cache, Flash Attention, one slot and a 1024/256 batch and microbatch. [Setup and flags](../../../../docs/aco.md#launch) · [Benchmark commands](aco-benchmark-notes.md) · [Graphs and data](aco-figures/GALLERY.md)

For a sparse-attention model such as Qwen3.8-Flash-Next, a possible next step is to use the model’s own block selections to fetch host-backed pages into GPU slots. The residency and speculative rollback work here would carry over. [Model card](https://huggingface.co/Qwen/Qwen3.8-Flash-Next) · [Architecture notes](../../../../docs/aco.md#extending-model-and-backend-support)

ACO builds on Buun and llama.cpp. Thanks to the Qwen team for the model, Daniel Han and the Unsloth team for the quants, and NVIDIA for CUDA. [ACO source](https://github.com/vanwho/buun-llama-cpp/tree/plan/attention-aware-kv-paging) · [Buun](https://github.com/spiritbuun/buun-llama-cpp) · [llama.cpp](https://github.com/ggml-org/llama.cpp) · [Unsloth](https://huggingface.co/unsloth)

[^million]: [Exact IQ3_S server command, YaRN settings and model hash](aco-benchmark-notes.md#million-token-aco-server) · [YaRN paper](https://arxiv.org/abs/2309.00071).
[^method]: One 40-token warmup, then three measured replies per prompt with a 400-token limit. The lower four checkpoints came from a separate fill. The first file-I/O question in the high-context series was at 256K. [Workload and request settings](aco-benchmark-notes.md#workload-and-timing) · [256K repeat and individual speeds](../iq3s-yarn1m-20261201/README.md#256k-prompt-2-repeat).
[^controls]: [Native ACO launches](aco-benchmark-notes.md#native-aco-decode) · [Full-GPU control](aco-benchmark-notes.md#full-gpu-decode-with-mtp) · [CPU target-KV controls](aco-benchmark-notes.md#cpu-target-kv-at-256k).
[^placement]: [CPU and GPU draft-placement commands for both builds](aco-benchmark-notes.md#cpu-and-gpu-draft-placement).
[^prefill]: [Native prefill launches and input sizes](aco-benchmark-notes.md#native-prefill) · [1M append timings](../iq3s-yarn1m-20261201/README.md#fresh-content-prefill).
