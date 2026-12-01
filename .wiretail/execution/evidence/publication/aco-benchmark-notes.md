# ACO benchmark notes and launch commands

These settings reproduce the measurements in the [ACO article](aco-article.md). Use the [setup guide][guide] for portable launch examples. The commands below preserve the paths and arguments recorded on the benchmark host.

[1M server](#million-token-aco-server) · [Prompts and timing](#workload-and-timing) · [Native ACO](#native-aco-decode) · [Full GPU](#full-gpu-decode-with-mtp) · [CPU offload](#cpu-target-kv-at-256k) · [Draft placement](#cpu-and-gpu-draft-placement) · [Prefill](#native-prefill)

## Million-token ACO server

This is the recorded server command for the full run, the clean low-context run and the 256K repeat. Replace the host’s binary, GGUF, library directory and API-key-file paths with their local equivalents. The executable printed build `842729e8e`, SHA-256 `d4a6971cc9f2be8b227e938f8142a68044a1dcf7761ac52acdb1832069290326`. The IQ3_S file is from Unsloth revision `4af51b3542f775b0a8e4b310bfb3f17e01c306c9`, SHA-256 `d847e2c1e4aa276e4b7b8e9ad7628050e61e165d49ab995407bc36677a6f3864`. The server selected eight threads for generation and batch processing. Both target and draft logged a frequency scale of 0.25. The general CUDA build instructions are in the [launch guide][guide].

```bash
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
```

To rebuild the workload, use the [corpus instructions and benchmark client][million]. The map used source revision `842729e8e7652a6b6c5706383f97be909d0369b2` and 64 non-overlapping chunks of 16,384 tokens each, with corpus SHA-256 `643fb77c177cdfbfcb316bb870b4a2c1566470a4abaa53416dc042b8d52e1018`. The two high-context client modes are `--series full` for the continuous 1M run and `--series p2-256k` for the independent repeat. Both start from an empty slot. The repeat verified the original 16 source spans, the fill acknowledgments, the preceding Python replies and the complete first file-I/O message array (263,307 prompt tokens). The measured repeat sent the client model label `qwen38-aco-turbo4-mtp`. The serving process and GGUF were the IQ3_S ones above. Use the actual server alias `qwen38-aco-iq3s-yarn1m` for replay. [Repeat record][repeat]

## Workload and timing

The client sent these three user turns in order.

1. `write a python function that merges two sorted lists into one sorted list, with docstring.`
2. `explain the difference between mmap and read for loading large files, one paragraph.`
3. `write a bash script that watches a directory and prints new files as they appear.`

On IQ3_S, append repository chunks in order and keep the acknowledgments and all replies in the conversation. At each checkpoint send one Python warmup capped at 40 tokens, then three measured requests per prompt capped at 400. Each streamed `POST /v1/chat/completions` used `temperature=0`, `seed=42`, `ignore_eos=false`, `cache_prompt=true` and usage reporting. The requests overrode the server’s `--reasoning-effort low` with `reasoning_effort="none"` and template kwargs `{"reasoning_effort":"none","enable_thinking":false,"preserve_thinking":false}`. Fills allowed a 32-token acknowledgment. Decode uses the server’s `timings.predicted_per_second`. First-token and total latency use the client clock. Draft acceptance divides the sum of accepted tokens by the sum of proposed tokens across the three replies. [Low-context request audit][audit] · [High-context timings][full]

On native IQ4_XS, each prompt and reasoning mode had its own 40-token warmup, followed by three measurements capped at 400, temperature 0, seed 42, streamed with usage. All decode figures use the maximum of the three measured rates. The prefill figures use separately timed source appends. For each native launch below, replace `current.gguf` with the IQ4_XS GGUF, SHA-256 `40fac4050e940397dbf13087afd50f4734a11805bf9d65ef8ddd7483470e6199`. Use the binary and matching shared libraries for that launch. The same historical build path was reused for different binaries. Substitute local paths for the server, API-key file, chat template and writable slot directory. The pack retains all three measured rates per plotted native decode cell. [Native chart data][nativepack]

The low-context run first asked the file-I/O question at 12,288 occupied tokens. The separate high-context run first asked it at 262,653. A fresh repeat of that high-context point produced 44.76, 62.41 and 95.88 tok/s, with 58/192, 49/90 and 59/60 draft tokens accepted. Each answer became part of the next conversation turn. The decode graph shows 95.88 tok/s. [Per-request measurements][repeat]

## Native ACO decode

The November 4 binary was labeled `8a79008b5 maskrepair`, SHA-256 `90426c19b1d3d2e6f322907a35447adcb9a1278341a587f09137d242c8ffab8c`. One fresh server per MTP setting grew the resident source prefix through all checkpoints. The MTP-on command left draft placement on auto, which resolved to GPU. The server reused the filled prefix for each question. Reasoning off sent `reasoning_effort="none"`, `enable_thinking=false`, `preserve_thinking=true` and `cache_prompt=true`. For low, medium and xhigh, it sent the named effort and enabled thinking. The source lists nominal and observed occupancy separately and identifies each measured request and response. [Native run records](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/ACO_FULL_CURVES_20261104.json)

MTP on.

```bash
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
```

MTP off.

```bash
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
```

## Full GPU decode with MTP

The pager-off control for 80.70 tok/s had 65,536 positions allocated and a 61,440-token base. It erased the slot before each case and re-evaluated that base. Reasoning off used the GGUF template with `enable_thinking=false`. The candidate was `ac9d7e0d7`, executable SHA-256 `136142968618a512c81e481f780a2c5ae8709c72d1125ce2e26068253e045b4d`. [GPU control receipt](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/V10_105-16.json)

```bash
/srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
  -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo4-mtp -ngl 999 \
  --device CUDA0 --fit off -fa on -c 65536 -np 1 -ctk turbo4 -ctv turbo4 -b 1024 \
  -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
  --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
  --no-context-shift --kv-pager off --ctx-checkpoints 0 --cache-ram 0 \
  --no-cache-idle-slots --spec-draft-kv-device gpu --spec-type draft-mtp \
  --spec-draft-n-max 2 --spec-draft-type-k turbo4 --spec-draft-type-v turbo4
```

## Full GPU decode without MTP

At the 62,464 checkpoint the filled base held 62,465 tokens. This run used the GGUF template and restored its saved slot base before each question. It requested Turbo4 target KV, pager off and the server’s default speculation setting (off). The binary SHA-256 was `00aba66bd1d8e4db5d833bfb8321f6b8f515a287dfab5bebd9a23df69a34ca31`. The configured context in this control was 64,512 positions. [Per-cell measurements and sources](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/COMPARISON_20261105/decode-summary.csv)

```bash
/srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
  -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo4-mtp -ngl 999 \
  --device CUDA0 --fit off -fa on -c 64512 -np 1 -ctk turbo4 -ctv turbo4 -b 1024 \
  -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
  --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
  --no-context-shift --cache-ram 12288 --ctx-checkpoints 8 --checkpoint-min-step 8192 \
  --slot-save-path /srv/ai/paged-kv/results/forward/benchmark-reruns-20261101/fork-gpu-mtp-off/C62464/session-02/reasoning-off/slot-state \
  --cache-idle-slots --kv-unified --kv-pager off
```

## CPU target KV at 256K

The November CPU decode control used executable SHA-256 `00aba66bd1d8e4db5d833bfb8321f6b8f515a287dfab5bebd9a23df69a34ca31` for both settings. It restored the serialized slot base for each question. The measured request used the GGUF template with `enable_thinking=false` and `reasoning_effort="none"`. MTP-on explicitly selected GPU draft KV. MTP-off omitted speculative arguments. The checkpoint name in the graph is 256,000. Both CPU slot records and both ACO records report 256,001 actual tokens. [Comparison sources](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/ACO_ARTICLE_20261107.json) · [Per-cell raw record references](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/COMPARISON_20261105/decode-summary.csv)

MTP on.

```bash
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
```

MTP off.

```bash
/srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
  -m /srv/ai/models/text/current.gguf --alias qwen38-fast-turbo-mtp -ngl 999 \
  --device CUDA0 --fit off -fa on -c 262144 -np 1 -ctk q4_0 -ctv q4_0 --no-kv-offload \
  -b 1024 -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
  --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
  --no-context-shift --cache-ram 12288 --ctx-checkpoints 8 --checkpoint-min-step 8192 \
  --slot-save-path /srv/ai/paged-kv/results/forward/benchmark-reruns-20261101/fork-cpu-mtp-off/C256000/matrix-20261102T154158Z/Hdefault/reasoning-off/slot-state \
  --cache-idle-slots --kv-unified --kv-pager off
```

## CPU and GPU draft placement

Both October 16 controls used the same IQ4_XS, Q4_0 CPU target KV and filled base of 61,440 or 126,976 tokens. For the larger run change only `-c 65536` to `-c 131072` in each command. The first executable’s SHA-256 was `cd8f33f898d7662ba130ae56a07a965e2cf89151069e32040adaae85dd5c5529`. The second’s was `7dc9a0621a136b02b78bef59618982b3f50fb77a1fefdce2ea13305a0e9ba25a`. Both used `cache_prompt=true`, `reasoning_effort="none"` and `enable_thinking=false`. The stock control logged Q8_0 for CPU-bound draft KV at both capacities. [October controls](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/PERFORMANCE_RESULTS_CONSOLIDATED_2026-10-23.md) · [Plotted peak rates][placement]

Branch, GPU draft.

```bash
/srv/repos/vanwho/buun-llama-cpp/build-cuda/bin/llama-server \
  -m /srv/ai/models/text/current.gguf --alias qwen38-cpuq4-mtp -ngl 999 --device CUDA0 \
  --fit off -fa on -c 65536 -np 1 -ctk q4_0 -ctv q4_0 --no-kv-offload -b 1024 -ub 256 \
  --poll 0 --host 127.0.0.1 --port 8080 --api-key-file /srv/ai/config/llama/api-keys \
  --metrics --reasoning-preserve --no-context-shift --kv-pager off --ctx-checkpoints 0 \
  --cache-ram 0 --no-cache-idle-slots --kv-unified --spec-type draft-mtp \
  --spec-draft-n-max 2 --spec-draft-type-k turbo4 --spec-draft-type-v turbo4 \
  --spec-draft-kv-device gpu
```

Stock master, CPU draft.

```bash
/tmp/buun-llama-master-cpuq4/build-cuda/bin/llama-server \
  -m /srv/ai/models/text/current.gguf --alias qwen38-cpuq4-mtp -ngl 999 --device CUDA0 \
  --fit off -fa on -c 65536 -np 1 -ctk q4_0 -ctv q4_0 --no-kv-offload -b 1024 -ub 256 \
  -t 16 -tb 16 --poll 0 --host 127.0.0.1 --port 8080 \
  --api-key-file /srv/ai/config/llama/api-keys --metrics --reasoning-preserve \
  --no-context-shift --ctx-checkpoints 0 --cache-ram 0 --no-cache-idle-slots \
  --kv-unified --spec-type draft-mtp --spec-draft-n-max 2 --spec-draft-type-k turbo4 \
  --spec-draft-type-v turbo4
```

## Native prefill

The ACO and full-GPU November 6 runs used merged source `097e10b26`, server SHA-256 `a736f3997ae7d32fa43c6c2ea969d9a962106a1cf0739e280df2e3d5aa512e72` and CUDA library SHA-256 `4d744c8a10a4759094571c91110162f0fc96f43596ddc849ca6046511c3539fc`. Both used GPU draft KV by default. They grew a conversation in roughly 8K increments, asked for one acknowledgment token per append and timed the backend prompt stage. The CPU point at 61,441 came from a 32,768-token append on server `90426c19b1d3d2e6f322907a35447adcb9a1278341a587f09137d242c8ffab8c`. Mixed append sizes and distinct launch profiles matter when comparing the curves. [Per-append rates and sizes][nativeprefill] · [Native source record](https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/ACO_ARTICLE_20261107.json)

ACO, MTP on.

```bash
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
```

Fully GPU-resident KV, MTP on.

```bash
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
```

CPU target KV, GPU MTP.

```bash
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
```

## File recall and tool use

In the cold-file test, the server saw the original C++ source, then 96K tokens from other files and an unrelated question. At 133,777 occupied tokens a request for the original function brought its cold page back. The generated replacement compiled unchanged and passed ten differential checks. The measured 5.129 ms covered eight page bundles. The separate ten-turn tool test tracked the latest file report and speculative counters through 83,656 occupied tokens. The live coding trace records the logical page, slot, query generation and both graph uses. [Cold-file experiment][recall] · [Tool test and live trace][live]

## Earlier RTX 4080 benchmark

The September article reports about 40.6 tok/s for the BIG profile on the same RTX 4080 with UD-IQ4_XS, a 122,880-position window, Q4_0 K and V, batch/microbatch 1,024/256 and MTP off. [Original BIG profile][original]

[original]: https://medium.com/@paulvanliew/cost-context-speed-qwen-3-8-vs-gpt-5-6-luna-92-cheaper-on-my-local-rtx-4080-d172c480a7fc
[million]: https://github.com/vanwho/buun-llama-cpp/blob/plan/attention-aware-kv-paging/.wiretail/execution/evidence/iq3s-yarn1m-20261201/README.md
[full]: https://github.com/vanwho/buun-llama-cpp/blob/5a930f71a776fcc622a3c60b0a3113396c736801/.wiretail/execution/evidence/iq3s-yarn1m-20261201/full-curve-summary.json
[audit]: https://github.com/vanwho/buun-llama-cpp/blob/5a930f71a776fcc622a3c60b0a3113396c736801/.wiretail/execution/evidence/iq3s-yarn1m-20261201/clean-rerun-audit.json
[guide]: https://github.com/vanwho/buun-llama-cpp/blob/plan/attention-aware-kv-paging/docs/aco.md
[live]: https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/ACO_ARTICLE_20261111.json
[recall]: https://github.com/vanwho/buun-llama-cpp/blob/e377fe33e55d550f891ad783274ca4bda08c5d99/.wiretail/execution/evidence/NATURAL_FILE_PROMOTION_20261104.md
[placement]: aco-figures/data/cpu-mtp-placement.csv
[nativeprefill]: aco-figures/data/prefill.csv
[nativepack]: aco-figures/README.md
[repeat]: https://github.com/vanwho/buun-llama-cpp/blob/plan/attention-aware-kv-paging/.wiretail/execution/evidence/iq3s-yarn1m-20261201/README.md#256k-prompt-2-repeat
