# Qwen3.8-27B still generates 54 tok/s past a million tokens on a 16GB RTX 4080

*With 4× YaRN, Attention-Aware Context Offloading and native MTP, the model keeps a million-token conversation in reach with 64K of target KV hot on the GPU.*

![ACO on an RTX 4080. The 134 tok/s on the cover is the original Python median at 12K occupied tokens with the IQ3_S profile and a 1M context window. The 9× CPU KV offload comparison comes from the separate native 256K benchmark.](aco-figures/figures/cover.png)

The first time I got Qwen3.8-27B fully onto my RTX 4080, it generated about **40.6 tokens per second**. This time I loaded **over a million tokens of conversation and repository source** onto the same machine, then asked Qwen to explain the difference between `mmap` and `read`. Its fastest complete reply ran at **54.17 tok/s**. Across three attempts each, Python reached **53.80** and Bash **46.63 tok/s**. Even the slowest of the nine measured replies, at **41.07 tok/s**, beat the generation rate of my original all-GPU setup. [Original RTX 4080 benchmark][original] · [Million-token run][million]

What changed? I switched to **UD-IQ3_S** weights, used **4× YaRN** to extend Qwen’s native 256K window, and let its multi-token prediction head draft up to three tokens at a time. **Attention-Aware Context Offloading (ACO)** handles the part that would otherwise break the VRAM budget. The loader reported all 66 layers offloaded to the card. Completed pages of the target KV cache get backing in system RAM, and the GPU keeps up to **65,536 tokens** of target KV available for attention. That distinction matters on a card with 16GB, especially once the conversation is bigger than the card could possibly hold as dense KV.

## What happened as the conversation filled up

![ACO decode at 1M occupied tokens](aco-figures/figures/12_iq3s_yarn_1m_decode.png)

Each point on the decode graph is the **fastest of three measured replies** to that prompt. At **12,288 occupied tokens**, Python reached **135.36 tok/s**, the file-I/O explanation **136.03** and Bash **127.90**. The 134 on the cover is the original Python median at that checkpoint, **134.3 tok/s**. By **126,976**, all three prompts still peaked above **108 tok/s**. At **526,806**, their peaks ranged from **67.38 to 74.41**. The final suite began at **1,026,547**, and all nine measured replies finished normally. The session ended at **1,028,005 occupied tokens**, with **20,571 token positions** left in the 1,048,576-token window. Those are actual server counts. [Run summary and request timings][full][^iq3]

Qwen produced 79 tokens on each measured `mmap` answer at the final checkpoint. In order, the rates were **54.17, 49.91 and 54.13 tok/s**. The first is the plotted peak, and **54.13 tok/s** is the median. On the fastest run I waited **7.63 seconds** for the first token and **9.11 seconds** for the complete reply. Decode speed describes what happens once the reply is streaming.

My original 40.6 tok/s result used **UD-IQ4_XS, Q4_0 KV and MTP off**, with a 122,880-token configured window. The new file-I/O peak is **about 33% above** that historical figure. That comparison covers two complete setups on the same card. Quantization, KV format and speculation changed, and the original article gives the configured window without specifying how much of it was occupied. [Original settings][original] · [Later tuning results][tuning] · [Final requests][full][^historical]

At the **262,653-token** checkpoint, the file-I/O prompt’s speed varied more from reply to reply than Python’s or Bash’s. I repeated the fill from scratch and replayed the same messages up to the first file-I/O question. The three replies ran at **44.76, 62.41 and 95.88 tok/s**. Their accepted draft counts were **58/192, 49/90 and 59/60**, respectively. The **95.88 tok/s** peak plotted here is close to Python’s **97.65** and above Bash’s **87.34** at this checkpoint. The original file-I/O run also had a fast reply (**91.45 tok/s**) alongside a much lower median (**53.05 tok/s**). The repeat’s median was **62.41** and its pooled draft acceptance was **48.5%**, up from **43.7%**. The fastest reply accepted 59 of 60 draft tokens, while the slowest accepted fewer than one in three. A single plotted peak misses that difference. [Independent repeat and individual replies][repeat] · [Original requests][full]

The high-context run followed one live conversation. Its checkpoints mark occupancy before the Python warmup. Each answer then stayed in the history for the next request. The client appended non-overlapping chunks of repository source in order, ran the three prompts at each checkpoint and kept filling the same session. It appended **1,019,880 mapped source tokens** in total. The four lower checkpoints came from a separate clean run of the same profile. The file-I/O repeat replaces just that one plotted point. Every measured request used reasoning off, greedy sampling and seed 42. [Full-run records][full] · [Clean rerun and audit][audit][^requests]

## How a 1M window fits on 16GB

YaRN and ACO solve different parts of the problem. **YaRN extends the positions the model can use.** This run used `-c 1048576 --rope-scaling yarn --rope-scale 4 --yarn-orig-ctx 262144`. The target and MTP draft use the same position scaling. **ACO makes the resulting history fit** by limiting how many target KV pages need to reside in VRAM. [YaRN paper][yarn] · [ACO setup][guide] · [Tested profile][million]

Here’s the memory math that convinced me it was worth trying. With this model’s Turbo4 layout, one 256-token target page occupies **4.125 MiB**. The full window has **4,096 logical pages**, so keeping them all in VRAM would take **16.5 GiB for target KV alone**. ACO’s physical pool has **256 pages**, or **1.03 GiB**. The startup counters also recorded **10.69 GiB of GPU weights** and another **1.03 GiB for the full-context MTP cache**. With those smaller weights, both allocations fit on the GPU alongside the recurrent state and graph workspace. The draft still has its own allocation across all 1,048,576 positions. [Startup allocation counters][full]

That gives the GPU one-sixteenth of the full window as hot target capacity. Which sixteenth? It changes with the conversation. When the client submits the next turn, the pager uses the incoming query to choose useful historical pages. During the reply, target attention runs over the selected history and current tokens on the GPU. Cold history remains available for later selection. A different selection can give a different answer from dense attention over the entire history. A throughput test tells us whether this runs at a million tokens. Answering questions about facts buried at arbitrary depths is a separate quality measurement.

## What gets loaded, and when?

Consider a coding agent coming back to a file it opened a hundred thousand tokens ago. ACO divides the target cache into **256-token pages**. A page is first written on the GPU. Once complete, it can be sealed and copied asynchronously to host memory. After the copy is valid and outstanding GPU readers have finished, that VRAM slot can hold another page. The old page keeps its logical token positions and its backing in RAM. [Paging design][guide]

On the next user turn, the `probe-rerank` router uses **four query probes** and compact page summaries to shortlist candidate pages. It then checks the shortlisted keys against the query. A relevant part of a source file can return on its own. On large inputs the Qwen-specific fast route uses the leading recurrent blocks and an early full-attention query projection to rank pages before target prefill. Short recall questions can use evidence across more layers. Before publishing a promoted page, ACO checks its sequence, generation and content version. A delayed copy must never point attention at a GPU slot that now belongs to another page. [Routing and residency][guide]

I wanted to see this happen during ordinary agent work. In a recorded **163,744-token** session, a query at position **162,366** ranked a cold page containing tokens **68,096–68,351** first. The trace follows logical page 266 from host memory into **GPU slot 40**, then records both the target and MTP continuation using it. The turn generated **1,370 tokens at 68.41 tok/s**. A separate file-recall measurement clocked **33 MiB in about 5.1 ms** for the transfer component. Ranking, evaluating the query and publishing the mapping add their own latency. [Live promotion trace][live] · [File-recall timing][recall]

Agent conversations also contain tokens you want to keep together. The opening instructions, tool definitions, latest goal and a contiguous stretch of recent conversation get protection within the hot budget. In particular, a tool call and its result need to retain their relationship. The server maps the original message roles through Qwen’s chat template, even when a tool result contains text that looks like a role marker. It checks a temporary marked render against the original prompt before accepting the token offsets. The model sees the original prompt. The client keeps sending ordinary messages and tool results. [Implementation][guide]

Long replies have their own rolling window. With 64K hot, the automatic allowance is up to **16K tokens** inside that pool. As a reply grows, older completed output pages can be sealed and their slots reused. A client that allows a 24K-token answer can still get a short reply without tying up 24K slots for the whole turn. [Output window and admission rules][guide]

The selected history stays fixed while the target verifies a speculative draft. If a draft is rejected, target KV, draft KV and recurrent state have to rewind to compatible positions. Otherwise the next proposal can start from stale state even though the physical page mapping looks fine. In a separate ten-turn repository test, the model returned **10 correct file reports through 83,656 occupied tokens**, and MTP accepted **218 of 224** drafted tokens. That test checks behavior beyond the hot cache. The million-token campaign used ordinary speed prompts, so recall accuracy across the full YaRN window remains an open measurement. [File and tool validation][live][^recall]

## Where the 9× CPU-offload figure comes from

For a closer comparison of KV placement, I used the **native 256K UD-IQ4_XS** campaign. It kept the quant fixed and used **MTP-2** for the CPU, GPU and ACO profiles. The model weights ran on the GPU in all three. “CPU offload” means the **target KV** lived in system RAM. That control used Q4_0 target KV and kept the Turbo4 draft on the GPU. Both ACO and the fully GPU-resident control used Turbo4 target KV. The native and million-token decode graphs both report the **fastest of three measured repetitions** per prompt. [Native comparison data][native]

![Maximum native IQ4_XS Python decode rates for ACO, CPU KV and GPU KV around the 64K profile.](aco-figures/figures/01_mtp_64k_comparison.png)

Around 64K, Python ran at **79.69 tok/s with ACO** at 62,465 occupied tokens. The full-GPU and CPU-KV controls measured **80.70 and 17.68 tok/s** at 61,440. ACO reached **about 99% of the full-GPU rate** at these nearby checkpoints. Further along the ACO curve, the same prompt still reached **70.61** at 130,049 tokens, **66.52** at 196,608 and **61.23** at 261,121. [Per-prompt data][native][^aco][^gpu][^placement]

![ACO and CPU target KV at the 256,000-token checkpoint (256,001 occupied) for Python, mmap versus read, and Bash, with MTP enabled.](aco-figures/figures/05_mtp_long_context.png)

At the **256,000-token checkpoint**, both the ACO and CPU runs recorded **256,001 occupied tokens** before the questions. Python ran at **61.13 tok/s with ACO versus 7.21 with CPU KV**. The `mmap` explanation ran at **48.83 versus 5.49**. Bash ran at **55.35 versus 6.50**. That’s **8.47× to 8.89×** across three different prompts. The **9×** on the cover is the rounded best comparison from this test. We have no equivalent million-token CPU-offload control in the new run. [Plotted comparisons][native][^cpu]

The CPU control already benefits from an improvement in this branch. With the same Q4_0 CPU target KV, the stock build ran Python at **15.12 tok/s** around 64K and **10.12** around 128K. The branch ran it at **17.68 and 12.02 tok/s** with `--spec-draft-kv-device gpu`. Both requested Turbo4 draft KV. The stock build selected Q8_0 for CPU-bound draft KV, while the branch used Turbo4 on the GPU. ACO goes a step further and puts the target’s active attention pages there too. [CPU draft placement][placement]

![CPU target-KV offload with native draft KV on CPU or GPU.](aco-figures/figures/06_cpu_mtp_placement.png)

Turning speculation off gives another view of the paging benefit. At **256,001 occupied tokens**, the three ACO prompts clustered at **37.45–37.57 tok/s**. CPU target KV managed about **3 tok/s** on each. Turning MTP back on took Python from **37.51 to 61.13** at the same occupied context. Reasoning mode also matters. At **261,121 occupied tokens**, Python reached **61.23 tok/s** with reasoning off, **58.79** on low, and **58.03** on both medium and xhigh with MTP-2. The 1M run used reasoning off throughout. [Native curves and settings][nativepack][^gpu-off]

![Native IQ4_XS decode with MTP disabled across the three prompts.](aco-figures/figures/07_non_mtp_context_comparison.png)

## How fast can I add more source?

Decode is how quickly Qwen writes back. Prefill is how quickly it processes the next input. When an agent opens another file, the second number matters before the first one gets a chance to.

![IQ3_S fresh-input prefill through 1M context, reaching 366 tok/s.](aco-figures/figures/13_iq3s_yarn_1m_prefill.png)

At **1,022,443 prompt tokens**, the last full-size append processed **16,416 new tokens at 365.5 input tok/s**, or **358 tok/s** over the whole client request. The final shorter append processed **4,105 new tokens at 310.7 tok/s**, or **290 tok/s** end to end. That left enough room for the last three prompts and their replies. The **54.17 tok/s** on the decode graph measures how fast Qwen then wrote its fastest `mmap` answer. [Fresh-append measurements][million]

At the start of the clean low-context run, the client appended **12,213 mapped source tokens**. Including the conversation framing, the append added **12,285 prompt tokens** and the backend processed input at **1,247.7 tok/s**. The cleanest comparison across the longer contexts comes from three appends of **16,417 new prompt tokens** each. Those processed at **675.6**, **524.6** and **427.6 tok/s** at approximately 263K, 527K and 791K occupied tokens respectively. [Logged fresh-append measurements][million]

There’s a bump around the hot-cache boundary. The IQ3_S curve goes from **567.0 tok/s** at 61,440 occupied tokens to **742.8** at 126,976. The appends added **9,527 and 8,096 new prompt tokens**, respectively. The recorded rates belong on the graph, but that pair alone can’t tell us how much of the change came from occupancy or from the append itself.

![Fresh-input backend prefill for native 256K ACO, full GPU, and CPU target KV with MTP enabled.](aco-figures/figures/09_prefill_mtp_on_context.png)

The native IQ4_XS campaign gives us placement controls for prefill. At **57,344 occupied tokens**, ACO processed fresh input at **586.1 tok/s** and full GPU at **647.4**. Around 64K the order changed. ACO measured **817.3** at 65,537, full GPU **559.2** at 64,513, and CPU KV **672.7** at 61,441. Those are neighboring points with different input sizes. Near the end of the ACO fill, the final append measured **614.4 tok/s** in the model’s prompt stage and **603 net-new tok/s** across the complete request. The distinction matters if you’re budgeting how long the agent will actually wait. [Prefill data][nativeprefill][^prefill]

## What I’d run on this machine

For the **million-token profile**, the measured combination is **Qwen3.8-27B UD-IQ3_S, 4× YaRN, 64K hot target KV, GPU-resident Turbo4 draft KV, MTP-3 and reasoning off**. The workstation is an RTX 4080 16GB with a Ryzen 9 7950X3D and 64GB of system RAM. The server used CUDA, one sequence, batch/microbatch **1024/256** and eight CPU threads, with context shifting disabled. The run used the GGUF’s own chat template. The footnotes give the server command and request settings, and the run guide includes the client and source-map instructions. [Setup guide][guide] · [Benchmark configuration and hashes][million]

For a workload that fits inside the **native 256K window**, I’d still consider **UD-IQ4_XS**. It keeps more weight precision, skips the extended position scaling and has the broader set of CPU, GPU, reasoning-mode and tool-use comparisons. The smaller IQ3_S quant answered a different hardware question for me. It left room for a full million-position draft cache while keeping a 27B model on one 16GB card.

There’s a natural next question for other architectures. Qwen3.8-Flash-Next has a sparse attention indexer that already chooses blocks. An ACO integration could use those choices to fetch the corresponding host-backed pages and hand their GPU slots to the sparse gather. That would require respecting each layer’s selection, positions and speculative rollback. The implementation measured here is the Qwen3.8-27B path. [Flash-Next model card][flash] · [ACO architecture][guide]

When I started, **40.6 tok/s** was what this GPU could give me with the model fully resident. Now I can feed the same machine over a million tokens and get a reply at **54.17 tok/s**. Even the Bash prompt, the slowest of the three at that depth, peaked at **46.63 tok/s**. The question I want to answer next is which details from the first hundred thousand tokens Qwen can still retrieve accurately when the next tool call arrives a million tokens in.

The code, benchmark records and plots are available to reproduce or inspect. This work builds on Buun, llama.cpp, the Qwen team, Daniel Han and Unsloth’s quantization work, and NVIDIA’s CUDA ecosystem. [ACO branch][branch] · [Graph gallery and plotted data][gallery] · [Buun][buun] · [llama.cpp][llama] · [Unsloth][unsloth]

[original]: https://medium.com/@paulvanliew/cost-context-speed-qwen-3-8-vs-gpt-5-6-luna-92-cheaper-on-my-local-rtx-4080-d172c480a7fc
[tuning]: https://medium.com/@paulvanliew/i-made-qwen3-8-27b-run-2-5-faster-breaking-100-tok-s-on-a-16gb-rtx-4080-72b6a99d7a42
[million]: https://github.com/vanwho/buun-llama-cpp/blob/plan/attention-aware-kv-paging/.wiretail/execution/evidence/iq3s-yarn1m-20261201/README.md
[full]: https://github.com/vanwho/buun-llama-cpp/blob/5a930f71a776fcc622a3c60b0a3113396c736801/.wiretail/execution/evidence/iq3s-yarn1m-20261201/full-curve-summary.json
[audit]: https://github.com/vanwho/buun-llama-cpp/blob/5a930f71a776fcc622a3c60b0a3113396c736801/.wiretail/execution/evidence/iq3s-yarn1m-20261201/clean-rerun-audit.json
[guide]: https://github.com/vanwho/buun-llama-cpp/blob/plan/attention-aware-kv-paging/docs/aco.md
[live]: https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/ACO_ARTICLE_20261111.json
[recall]: https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/NATURAL_FILE_PROMOTION_20261104.md
[native]: aco-figures/data/decode.csv
[placement]: aco-figures/data/cpu-mtp-placement.csv
[nativeprefill]: aco-figures/data/prefill.csv
[nativepack]: aco-figures/README.md
[gallery]: aco-figures/GALLERY.md
[repeat]: https://github.com/vanwho/buun-llama-cpp/blob/plan/attention-aware-kv-paging/.wiretail/execution/evidence/iq3s-yarn1m-20261201/README.md#256k-prompt-2-repeat
[branch]: https://github.com/vanwho/buun-llama-cpp/tree/plan/attention-aware-kv-paging
[yarn]: https://arxiv.org/abs/2309.00071
[flash]: https://huggingface.co/Qwen/Qwen3.8-Flash-Next
[buun]: https://github.com/spiritbuun/buun-llama-cpp
[llama]: https://github.com/ggml-org/llama.cpp
[unsloth]: https://huggingface.co/unsloth

[^iq3]: **Million-token ACO on IQ3_S.** This is the recorded server command for the full run, the clean low-context run and the 256K repeat. Replace the host’s binary, GGUF, library directory and API-key-file paths with their local equivalents. The executable printed build `842729e8e`, SHA-256 `d4a6971cc9f2be8b227e938f8142a68044a1dcf7761ac52acdb1832069290326`. The IQ3_S file is from Unsloth revision `4af51b3542f775b0a8e4b310bfb3f17e01c306c9`, SHA-256 `d847e2c1e4aa276e4b7b8e9ad7628050e61e165d49ab995407bc36677a6f3864`. The server selected eight threads for generation and batch processing. Both target and draft logged a frequency scale of 0.25. The general CUDA build instructions are in the [launch guide][guide].

        LD_LIBRARY_PATH=/srv/ai/paged-kv/builds/aco-yarn-vram-accounting/bin \
        /srv/ai/paged-kv/builds/aco-yarn-vram-accounting/bin/llama-server \
          -m /srv/ai/models/text/Qwen3.8-27B-UD-IQ3_S.gguf --alias qwen38-aco-iq3s-yarn1m \
          -ngl 999 --fit off -fa on -c 1048576 -np 1 -ctk turbo4 -ctv turbo4 -b 1024 -ub 256 \
          --poll 0 --host 127.0.0.1 --port 18080 --api-key-file /srv/ai/config/llama/api-keys \
          --metrics --reasoning-preserve --no-context-shift --kv-pager selective \
          --kv-page-size 256 --kv-router probe-rerank --kv-hot-pages 256 --kv-pin-recent 0 \
          --kv-safety-headroom auto --device CUDA0 --ctx-checkpoints 0 --cache-ram 0 \
          --no-cache-idle-slots --spec-draft-kv-device gpu --spec-type draft-mtp \
          --spec-draft-n-max 3 --spec-draft-type-k turbo4 --spec-draft-type-v turbo4 \
          --rope-scaling yarn --rope-scale 4 --yarn-orig-ctx 262144 --reasoning-effort low \
          --no-ui -lv 4

    To rebuild the workload, use the [corpus instructions and benchmark client][million]. The map used source revision `842729e8e7652a6b6c5706383f97be909d0369b2` and 64 non-overlapping chunks of 16,384 tokens each, with corpus SHA-256 `643fb77c177cdfbfcb316bb870b4a2c1566470a4abaa53416dc042b8d52e1018`. The two high-context client modes are `--series full` for the continuous 1M run and `--series p2-256k` for the independent repeat. Both start from an empty slot. The repeat verified the original 16 source spans, the fill acknowledgments, the preceding Python replies and the complete first file-I/O message array (263,307 prompt tokens). Its historical request used the older client model label `qwen38-aco-turbo4-mtp`. The serving process and GGUF were the IQ3_S ones above. Use the actual server alias `qwen38-aco-iq3s-yarn1m` for replay. [Repeat record][repeat]

[^historical]: **Original all-GPU reference.** The September article reports about 40.6 tok/s for the BIG profile on the same RTX 4080 with UD-IQ4_XS, a 122,880-position window, Q4_0 K and V, batch/microbatch 1,024/256 and MTP off. It publishes these settings without the full server command, executable digest, occupied prompt length or repetition statistic. The checked commands below reproduce the later native comparisons. [Original BIG profile][original]

[^requests]: **Prompts and timing.** The client sent these three user turns in order.

    1. `write a python function that merges two sorted lists into one sorted list, with docstring.`
    2. `explain the difference between mmap and read for loading large files, one paragraph.`
    3. `write a bash script that watches a directory and prints new files as they appear.`

    On IQ3_S, append repository chunks in order and keep the acknowledgments and all replies in the conversation. At each checkpoint send one Python warmup capped at 40 tokens, then three measured requests per prompt capped at 400. Each streamed `POST /v1/chat/completions` used `temperature=0`, `seed=42`, `ignore_eos=false`, `cache_prompt=true` and usage reporting. The requests overrode the server’s `--reasoning-effort low` with `reasoning_effort="none"` and template kwargs `{"reasoning_effort":"none","enable_thinking":false,"preserve_thinking":false}`. Fills allowed a 32-token acknowledgment. Decode uses the server’s `timings.predicted_per_second`. First-token and total latency use the client clock. Draft acceptance divides the sum of accepted tokens by the sum of proposed tokens across the three replies. [Low-context request audit][audit] · [High-context timings][full]

    On native IQ4_XS, each prompt and reasoning mode had its own 40-token warmup, followed by three measurements capped at 400, temperature 0, seed 42, streamed with usage. All decode figures use the maximum of the three measured rates. The prefill figures use separately timed source appends. For each native launch below, replace `current.gguf` with the IQ4_XS GGUF, SHA-256 `40fac4050e940397dbf13087afd50f4734a11805bf9d65ef8ddd7483470e6199`. Use the binary and matching shared libraries for that launch. The same historical build path was reused for different binaries. Substitute local paths for the server, API-key file, chat template and writable slot directory. The pack retains all three measured rates per plotted native decode cell. [Native chart data][nativepack]

[^aco]: **Native ACO decode and reasoning sweep.** The November 4 binary was labeled `8a79008b5 maskrepair`, SHA-256 `90426c19b1d3d2e6f322907a35447adcb9a1278341a587f09137d242c8ffab8c`. One fresh server per MTP setting grew the resident source prefix through all checkpoints. The MTP-on command left draft placement on auto, which resolved to GPU. The server reused the filled prefix for each question. Reasoning off sent `reasoning_effort="none"`, `enable_thinking=false`, `preserve_thinking=true` and `cache_prompt=true`. For low, medium and xhigh, it sent the named effort and enabled thinking. The source lists nominal and observed occupancy separately and identifies each measured request and response. [Native run records](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/ACO_FULL_CURVES_20261104.json)

    MTP on.

        /srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo4-mtp --jinja \
          --chat-template-file /srv/repos/vanwho/buun-llama-cpp/.wiretail/execution/benchmarks/qwen38-shared-prefix.jinja \
          -ngl 999 --device CUDA0 --fit off -fa on -c 262144 -np 1 -t 16 -tb 16 -ctk turbo4 \
          -ctv turbo4 -b 1024 -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift \
          --slot-save-path /srv/ai/paged-kv/results/candidate-full256k-aco-mtp-on-20261104T105341378940038Z/cell/slot-state \
          --ctx-checkpoints 0 --cache-ram 0 --no-cache-idle-slots --kv-pager selective \
          --kv-page-size 256 --kv-hot-pages 256 --kv-router probe-rerank --kv-pin-recent 0 \
          --spec-type draft-mtp --spec-draft-n-max 2 --spec-draft-type-k turbo4 \
          --spec-draft-type-v turbo4

    MTP off.

        /srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo4-mtp --jinja \
          --chat-template-file /srv/repos/vanwho/buun-llama-cpp/.wiretail/execution/benchmarks/qwen38-shared-prefix.jinja \
          -ngl 999 --device CUDA0 --fit off -fa on -c 262144 -np 1 -t 16 -tb 16 -ctk turbo4 \
          -ctv turbo4 -b 1024 -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift \
          --slot-save-path /srv/ai/paged-kv/results/candidate-full256k-aco-mtp-off-20261104T115523300080953Z/cell/slot-state \
          --ctx-checkpoints 0 --cache-ram 0 --no-cache-idle-slots --kv-pager selective \
          --kv-page-size 256 --kv-hot-pages 256 --kv-router probe-rerank --kv-pin-recent 0 \
          --spec-type none

[^gpu]: **Full-GPU decode near 64K.** The pager-off control for 80.70 tok/s had 65,536 positions allocated and a 61,440-token base. It erased the slot before each case and re-evaluated that base. Reasoning off used the GGUF template with `enable_thinking=false`. The candidate was `ac9d7e0d7`, executable SHA-256 `136142968618a512c81e481f780a2c5ae8709c72d1125ce2e26068253e045b4d`. [GPU control receipt](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/V10_105-16.json)

        /srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo4-mtp -ngl 999 \
          --device CUDA0 --fit off -fa on -c 65536 -np 1 -ctk turbo4 -ctv turbo4 -b 1024 \
          -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift --kv-pager off --ctx-checkpoints 0 --cache-ram 0 \
          --no-cache-idle-slots --spec-draft-kv-device gpu --spec-type draft-mtp \
          --spec-draft-n-max 2 --spec-draft-type-k turbo4 --spec-draft-type-v turbo4

[^placement]: **CPU target KV with GPU or CPU draft KV near 64K and 128K.** Both October 16 controls used the same IQ4_XS, Q4_0 CPU target KV and filled base of 61,440 or 126,976 tokens. For the larger run change only `-c 65536` to `-c 131072` in each command. The first executable’s SHA-256 was `cd8f33f898d7662ba130ae56a07a965e2cf89151069e32040adaae85dd5c5529`. The second’s was `7dc9a0621a136b02b78bef59618982b3f50fb77a1fefdce2ea13305a0e9ba25a`. Both used `cache_prompt=true`, `reasoning_effort="none"` and `enable_thinking=false`. The stock control logged Q8_0 for CPU-bound draft KV at both capacities. [October controls](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/PERFORMANCE_RESULTS_CONSOLIDATED_2026-10-23.md) · [Plotted peak rates][placement]

    Branch, GPU draft.

        /srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-cpuq4-mtp -ngl 999 --device CUDA0 \
          --fit off -fa on -c 65536 -np 1 -ctk q4_0 -ctv q4_0 --no-kv-offload -b 1024 -ub 256 \
          --poll 0 --host 127.0.0.1 --port 8080 --api-key-file /srv/ai/config/llama/api-keys \
          --metrics --reasoning-preserve --no-context-shift --kv-pager off --ctx-checkpoints 0 \
          --cache-ram 0 --no-cache-idle-slots --kv-unified --spec-type draft-mtp \
          --spec-draft-n-max 2 --spec-draft-type-k turbo4 --spec-draft-type-v turbo4 \
          --spec-draft-kv-device gpu

    Stock master, CPU draft.

        /tmp/buun-llama-master-cpuq4/build-cuda/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-cpuq4-mtp -ngl 999 --device CUDA0 \
          --fit off -fa on -c 65536 -np 1 -ctk q4_0 -ctv q4_0 --no-kv-offload -b 1024 -ub 256 \
          -t 16 -tb 16 --poll 0 --host 127.0.0.1 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift --ctx-checkpoints 0 --cache-ram 0 --no-cache-idle-slots \
          --kv-unified --spec-type draft-mtp --spec-draft-n-max 2 --spec-draft-type-k turbo4 \
          --spec-draft-type-v turbo4

[^cpu]: **CPU target KV at the matched 256,001-token base.** The November CPU decode control used executable SHA-256 `00aba66bd1d8e4db5d833bfb8321f6b8f515a287dfab5bebd9a23df69a34ca31` for both settings. It restored the serialized slot base for each question. The measured request used the GGUF template with `enable_thinking=false` and `reasoning_effort="none"`. MTP-on explicitly selected GPU draft KV. MTP-off omitted speculative arguments. The checkpoint name in the graph is 256,000. Both CPU slot records and both ACO records report 256,001 actual tokens. [Comparison sources](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/ACO_ARTICLE_20261107.json) · [Per-cell raw record references](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/COMPARISON_20261105/decode-summary.csv)

    MTP on.

        /srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo-mtp -ngl 999 \
          --device CUDA0 --fit off -fa on -c 262144 -np 1 -ctk q4_0 -ctv q4_0 --no-kv-offload \
          -b 1024 -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift --cache-ram 12288 --ctx-checkpoints 8 --checkpoint-min-step 8192 \
          --slot-save-path /srv/ai/paged-kv/results/forward/benchmark-reruns-20261101/fork-cpu-mtp-on/C256000/session-01/reasoning-off/slot-state \
          --cache-idle-slots --kv-unified --kv-pager off --spec-type draft-mtp \
          --spec-draft-n-max 2 --spec-draft-type-k turbo4 --spec-draft-type-v turbo4 \
          --spec-draft-kv-device gpu

    MTP off.

        /srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo-mtp -ngl 999 \
          --device CUDA0 --fit off -fa on -c 262144 -np 1 -ctk q4_0 -ctv q4_0 --no-kv-offload \
          -b 1024 -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift --cache-ram 12288 --ctx-checkpoints 8 --checkpoint-min-step 8192 \
          --slot-save-path /srv/ai/paged-kv/results/forward/benchmark-reruns-20261101/fork-cpu-mtp-off/C256000/matrix-20261102T154158Z/Hdefault/reasoning-off/slot-state \
          --cache-idle-slots --kv-unified --kv-pager off

[^gpu-off]: **Fully GPU-resident KV with MTP off in figure 7.** At the 62,464 checkpoint the filled base held 62,465 tokens. This run used the GGUF template and restored its saved slot base before each question. It requested Turbo4 target KV, pager off and the server’s default speculation setting (off). The binary SHA-256 was `00aba66bd1d8e4db5d833bfb8321f6b8f515a287dfab5bebd9a23df69a34ca31`. The configured context in this control was 64,512 positions. [Per-cell measurements and sources](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/COMPARISON_20261105/decode-summary.csv)

        /srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo4-mtp -ngl 999 \
          --device CUDA0 --fit off -fa on -c 64512 -np 1 -ctk turbo4 -ctv turbo4 -b 1024 \
          -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift --cache-ram 12288 --ctx-checkpoints 8 --checkpoint-min-step 8192 \
          --slot-save-path /srv/ai/paged-kv/results/forward/benchmark-reruns-20261101/fork-gpu-mtp-off/C62464/session-02/reasoning-off/slot-state \
          --cache-idle-slots --kv-unified --kv-pager off

[^prefill]: **Native fresh-input prefill.** The ACO and full-GPU November 6 runs used merged source `097e10b26`, server SHA-256 `a736f3997ae7d32fa43c6c2ea969d9a962106a1cf0739e280df2e3d5aa512e72` and CUDA library SHA-256 `4d744c8a10a4759094571c91110162f0fc96f43596ddc849ca6046511c3539fc`. Both used GPU draft KV by default. They grew a conversation in roughly 8K increments, asked for one acknowledgment token per append and timed the backend prompt stage. The CPU point at 61,441 came from a 32,768-token append on server `90426c19b1d3d2e6f322907a35447adcb9a1278341a587f09137d242c8ffab8c`. Mixed append sizes and distinct launch profiles matter when comparing the curves. [Per-append rates and sizes][nativeprefill] · [Native source record](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/ACO_ARTICLE_20261107.json)

    ACO, MTP on.

        /srv/ai/paged-kv/builds/merge-plan-master-20261105-cuda134/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo4-mtp --jinja \
          --chat-template-file /srv/repos/vanwho/buun-llama-cpp/.wiretail/execution/benchmarks/qwen38-shared-prefix.jinja \
          -ngl 999 --device CUDA0 --fit off -fa on -c 262144 -np 1 -t 16 -tb 16 -ctk turbo4 \
          -ctv turbo4 -b 1024 -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift \
          --slot-save-path /srv/ai/paged-kv/results/merge-plan-master-20261106-aco-fused-q-mtp-prefill/cell/slot-state \
          --ctx-checkpoints 0 --cache-ram 0 --no-cache-idle-slots --kv-pager selective \
          --kv-page-size 256 --kv-hot-pages 256 --kv-router probe-rerank --kv-pin-recent 0 \
          --spec-type draft-mtp --spec-draft-n-max 2 --spec-draft-type-k turbo4 \
          --spec-draft-type-v turbo4

    Fully GPU-resident KV, MTP on.

        /srv/ai/paged-kv/builds/merge-plan-master-20261105-cuda134/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo4-mtp --jinja \
          --chat-template-file /srv/repos/vanwho/buun-llama-cpp/.wiretail/execution/benchmarks/qwen38-shared-prefix.jinja \
          -ngl 999 --device CUDA0 --fit off -fa on -c 65536 -np 1 -t 16 -tb 16 -ctk turbo4 \
          -ctv turbo4 -b 1024 -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift \
          --slot-save-path /srv/ai/paged-kv/results/merge-plan-master-20261106-three-prefill-curves/fullgpu-mtp-on/cell/slot-state \
          --cache-ram 12288 --ctx-checkpoints 8 --checkpoint-min-step 8192 --cache-idle-slots \
          --kv-unified --kv-pager off --spec-type draft-mtp --spec-draft-n-max 2 \
          --spec-draft-type-k turbo4 --spec-draft-type-v turbo4

    CPU target KV, GPU MTP.

        /srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
          -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo4-mtp --jinja \
          --chat-template-file /srv/repos/vanwho/buun-llama-cpp/.wiretail/execution/benchmarks/qwen38-shared-prefix.jinja \
          -ngl 999 --device CUDA0 --fit off -fa on -c 262144 -np 1 -t 16 -tb 16 -ctk q4_0 \
          -ctv q4_0 --no-kv-offload -b 1024 -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
          --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
          --no-context-shift \
          --slot-save-path /srv/ai/paged-kv/results/comparison-completion-20261104-r6/fork-cpu-mtp-on/attempt-001-L262144/slot-state \
          --cache-ram 12288 --ctx-checkpoints 8 --checkpoint-min-step 8192 --cache-idle-slots \
          --kv-unified --kv-pager off --spec-type draft-mtp --spec-draft-n-max 2 \
          --spec-draft-type-k turbo4 --spec-draft-type-v turbo4 --spec-draft-kv-device gpu

[^recall]: **What the quality checks exercised.** In the cold-file test, the server saw the original C++ source, then 96K tokens from other files and an unrelated question. At 133,777 occupied tokens a request for the original function brought its cold page back. The generated replacement compiled unchanged and passed ten differential checks. The measured 5.129 ms covered eight page bundles. The separate ten-turn tool test tracked the latest file report and speculative counters through 83,656 occupied tokens. The live coding trace records the logical page, slot, query generation and both graph uses. [Cold-file experiment][recall] · [Tool test and live trace][live]
