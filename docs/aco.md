# ACO — Attention-Aware Context Offloading

ACO lets a dense Qwen3.8-27B model use more context than its target KV cache
can hold in VRAM. It writes new keys and values on the GPU, retains completed
pages in system RAM, and brings relevant history back to VRAM when the
conversation changes. Attention and native multi-token prediction (MTP) stay
on the GPU. Applications send ordinary messages, files as text, and tool results.

## Measured performance

Context sizes here use 1K = 1,024 tokens. Occupancy counts tokens already in
the conversation when a benchmark starts.

With a **64K-token hot cache on a 16 GB RTX 4080**, Qwen3.8-27B UD-IQ4_XS
nearly matched all-GPU decode speed on Python generation around 64K occupied
tokens. ACO reached **79.69 tok/s**, all-GPU KV reached **80.70 tok/s**, and
ordinary CPU KV offload reached **17.68 tok/s**. Beyond the 65,536-token hot window, the same prompt reached **74.20 tok/s
with ACO versus 83.85 tok/s all-GPU at 78,848 tokens** with MTP on (88.5%
of all-GPU speed). With MTP off at 100,352 tokens, the pair measured
**37.53 versus 39.54 tok/s** (94.9%). At 250K occupied tokens the gap to CPU
KV grew across all three prompts.

| Task at 250K occupied tokens | ACO decode (tok/s) | CPU KV decode (tok/s) | Speedup |
|---|---:|---:|---:|
| Generate a Python sorted-list merge | 61.13 | 7.21 | 8.47× |
| Explain `mmap` versus `read` | 48.83 | 5.49 | 8.89× |
| Generate a Bash directory watcher | 55.35 | 6.50 | 8.51× |

These are best-of-three decode rates with reasoning off. Model weights ran on the GPU throughout.
The MTP-on configurations also kept Turbo4 draft KV on the GPU. GPU and ACO used
Turbo4 target KV, and ordinary CPU offload used Q4_0 target KV. The native
256K benchmarks also cover low, medium and xhigh reasoning. [Benchmark curves and data](../.wiretail/execution/evidence/publication/aco-figures/GALLERY.md)

**One million tokens on the same GPU.** UD-IQ3_S weights and 4× YaRN supported
a 1,048,576-token context with the same 64K hot cache. After the conversation
reached **1,026,547 tokens**, median decode rates were **50.8 tok/s** on Python,
**54.1 tok/s** on the explanation, and **46.6 tok/s** on Bash. This run used
three measured repetitions per prompt, reasoning off and up to three MTP draft
tokens per step. [1M results and per-checkpoint measurements](../.wiretail/execution/evidence/iq3s-yarn1m-20261201/README.md)

## Architecture

```mermaid
flowchart LR
    Q[Incoming query] --> S[Rank historical pages]
    S --> H[Selected GPU working set]
    C[Sealed pages in system RAM] -->|promote selected pages| H
    H --> A[CUDA target attention]
    A --> G[Generate and verify tokens]
    M[Full-length GPU MTP draft KV] --> G
```

- **Write and evict.** Each logical page holds 256 token positions. Once a page
  is sealed, a bounded pinned ring transfers its KV to system RAM. After its
  backing and summary are current and outstanding GPU reads finish, the pager
  can reuse the physical GPU slot. The page retains its logical positions and
  contents in RAM.
- **Rank and promote.** At the query boundary, `probe-rerank` uses query probes
  and compact page summaries to shortlist history, then scores candidate keys.
  Selected cold pages return across all target attention layers. The server
  checks sequence, generation and content identity and publishes the mapping
  after the GPU copy completes. A model-backed recall turn moved eight pages
  (33 MiB) in **5.1 ms of measured transfer time**. [File recall and timings](../.wiretail/execution/evidence/NATURAL_FILE_PROMOTION_20261104.md)
- **Generate.** The server freezes selected history through decode and MTP
  verification. For supported shapes CUDA uses contiguous dense Flash Attention,
  a packed selected-page view with Turbo4 Flash Attention, or direct paged
  Turbo4 attention. Selective attention uses the chosen pages, so its outputs
  can differ from dense attention over the entire history. The explicit
  `selected_reference` route is for implementation diagnostics.
- **Keep the draft in step.** The native MTP cache has its own full-length GPU
  allocation. The target, draft carry, and recurrent state rewind together
  when a changed attention view requires replay. On a live coding request at
  163,744 occupied tokens, the server ranked a cold page first, copied it from
  RAM and used it in the target and draft graphs. The reply generated 1,370
  tokens at **68.41 tok/s**. [Recorded promotion and graph use](../.wiretail/execution/evidence/ACO_ARTICLE_20261111.json)

## Automatic attention reuse

**Chats and tool calls.** The server locates source messages in a separate CPU
render of the chat template, checks that removing its markers reproduces the
original bytes, and feeds the original prompt to the model. Literal role
delimiters inside a file cannot impersonate a new turn. Consecutive tool
results retain the invoking assistant turn and the boundary where the next
assistant response begins. Clients should forward the conversation intact.
Changed file contents are new input even when the file name stays the same.

**Protecting instructions and recent work.** The initial system/developer
instructions and tool definitions remain in GPU attention. After reserving
space for the current query and output, ACO gives a short latest user goal and
recent contiguous resident conversation up to half of the admitted hot pages.
Older pages compete on attention score. The automatic rolling output window
uses one quarter of admitted hot capacity, capped at 16K tokens and reduced
when the instruction prefix needs space. Long replies recycle sealed output
pages. If the protected prefix and required writes cannot fit together, the
server reports a capacity error. In a ten-turn coding-agent check, all ten
file reports were correct through 83,656 occupied tokens and MTP accepted
218 of 224 drafted tokens. [Tool-conversation results](../.wiretail/execution/evidence/ACO_ARTICLE_20261111.json)

**Ingesting new context.** When the entire request, its bounded output and
draft lookahead fit hot and the cached prefix is valid, prefill consumes the
full causal GPU view in one pass. For larger requests ACO tracks the selected
history and rolling query window. A bounded record on the host identifies
which page contents the graph used. Relocating identical history permits
reuse. A changed historical selection or content requires replay from the
query boundary. This check operates at the turn boundary.

With `probe-rerank`, a supported single-sequence Qwen35 hybrid request larger
than one configured batch can prepare history before the main prefill. The
server runs the leading recurrent blocks and first full-attention query
projection on isolated state. Four query probes rank candidate keys in that
layer. The server promotes the chosen page bundles, then runs the full target
prefill under the resulting map. The leading state is about 9.35 MiB for this
model and shares graph scratch. Short recall questions retain the all-layer
scoring path.

## Supported shape and limits

The validated configuration is **Qwen3.8-27B, one CUDA GPU, one causal
sequence, Turbo4 target K/V, and 256-token pages**. Its 16 full-attention
layers have four KV heads and a key/value width of 256. At 4.125 bits per
encoded value, one cross-layer target page uses 4.125 MiB. A 64K hot set
therefore uses about **1.03 GiB of target KV payload**. Full target KV backing
in host RAM is **4.125 GiB at 256K** or **16.5 GiB at 1M**, plus metadata and
runtime buffers. Target backing grows as pages seal.

GPU sizing also includes the model weights, graph and scratch buffers,
recurrent state, transfer staging, and optional full-context draft KV. The
1M IQ3_S configuration allocated about **1,056 MiB for the GPU draft KV** in
addition to the 64K target pool. The server resolves `--kv-hot-pages` against
the requested context and available device memory. Check the startup
`pager preallocation plan` for the admitted physical pages and rows.

| Pager mode | Use |
|---|---|
| `off` (default) | Ordinary dense attention |
| `selective` | Attend to selected hot history and the current query |
| `observe` | Collect pager evidence while retaining dense attention |
| `exact` | Require exact-mode coverage and reject incomplete views |

## Build

Configure a CUDA Release build for the local GPU, then build the server.
[CUDA build prerequisites](build.md#cuda)

```bash
cmake -B build-aco -DGGML_CUDA=ON -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=native
cmake --build build-aco --target llama-server --parallel 16
```

## Launch

The following settings run native 256K context with 64K hot target KV and GPU
MTP. Supply a local GGUF and a private API-key file containing one key per
line. The server binds to loopback. `--fit off` keeps layer placement fixed,
so the weights and runtime buffers must fit the chosen GPU.

```bash
MODEL=/path/to/Qwen3.8-27B-UD-IQ4_XS.gguf
API_KEY_FILE=/path/to/llama-api-keys

build-aco/bin/llama-server \
  -m "$MODEL" --host 127.0.0.1 --api-key-file "$API_KEY_FILE" \
  --device CUDA0 -ngl 999 --fit off -fa on -np 1 \
  -c 262144 -b 1024 -ub 256 -ctk turbo4 -ctv turbo4 \
  --spec-type draft-mtp --spec-draft-n-max 2 --spec-draft-kv-device gpu \
  -ctkd turbo4 -ctvd turbo4 \
  --kv-pager selective --kv-router probe-rerank --kv-page-size 256 --kv-hot-pages 256 \
  --no-context-shift --ctx-checkpoints 0 --cache-ram 0 --no-cache-idle-slots
```

For the **1M YaRN profile**, start a fresh server with the IQ3_S GGUF. This
uses the same 64K target pool and batch sizes, and increases MTP depth to
three. The benchmark used reasoning off on each request.

```bash
MODEL=/path/to/Qwen3.8-27B-UD-IQ3_S.gguf
API_KEY_FILE=/path/to/llama-api-keys

build-aco/bin/llama-server \
  -m "$MODEL" --host 127.0.0.1 --api-key-file "$API_KEY_FILE" \
  --device CUDA0 -ngl 999 --fit off -fa on -np 1 \
  -c 1048576 --rope-scaling yarn --rope-scale 4 --yarn-orig-ctx 262144 \
  -b 1024 -ub 256 -ctk turbo4 -ctv turbo4 \
  --spec-type draft-mtp --spec-draft-n-max 3 --spec-draft-kv-device gpu \
  -ctkd turbo4 -ctvd turbo4 \
  --kv-pager selective --kv-router probe-rerank --kv-page-size 256 --kv-hot-pages 256 \
  --kv-pin-recent 0 --kv-safety-headroom auto \
  --no-context-shift --ctx-checkpoints 0 --cache-ram 0 --no-cache-idle-slots
```

## Validation

The pager, residency, routing, attention and speculative-state regressions
live in `tests/`. `test-cuda-fattn-paged-turbo4` exercises the CUDA attention
route. For a live recall check, load a source fact, append unrelated content
until its page is cold, then ask for the fact without resending the source.
Record the answer and track the same logical page from host backing through
GPU transfer, mapping publication and target use. A residency snapshot alone
cannot identify which page served an answer.

For speed measurements, append mapped, non-overlapping repository chunks to
one conversation and record occupancy as it grows. Report fresh-token prefill
and decode separately. Identify the model quant, admitted hot pages, target
and draft KV types, batch sizes, MTP depth and reasoning mode alongside the rates.

## Extending model and backend support

The implementation separates three responsibilities.

- `llama_kv_pager` owns logical identity and residency.
  `llama-kv-residency-transaction` orders transfers and map publication.
  `llama_kv_cache` binds that map to target layer tensors.
- `llama-kv-router-job` produces page candidates. Model graphs own query
  capture, recurrent state and checkpoint semantics.
- `llama-kv-attention-execution` describes the logical attention view. The
  graph builds its physical view and the backend executes it. The direct CUDA
  kernel, encoded row copies and key scoring use Buun's Turbo4 representation.

For another dense architecture, establish layer geometry, cache ownership and
replay semantics before enabling it in `llama_context::validate_kv_pager_capability`.
Cover partial pages, graph reuse after a map change, and checkpoint/rollback
with speculation on and off. Hybrid models must also preserve recurrent state.

Qwen3.8-Flash-Next and Qwen3Next require their own integration. Flash-Next's
`qwen4exp` graph already has a sparse indexer, with auxiliary state owned by
`llama_memory_hybrid_idx`. That indexer can supply candidates to the existing
transfer and publication machinery once its sparse row gathers, absolute
positions and index state can follow the same published map.

This implementation and documentation were developed with AI assistance.
