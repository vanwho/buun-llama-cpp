# Release benchmark evidence

This folder contains the portable protocol and exporter for the release
benchmark package. The run records and prompt transcripts stay in the
operator's external results directory. Publish only the JSON and CSV produced
by `export_public_results.py`; those files use an allowlist and omit local
paths, command lines, request bodies, credentials, and raw responses.

The fixed-candidate protocol and [RESULTS.md](RESULTS.md) describe the earlier
release-evidence cohort and remain useful for reproducing that cohort. They
are not the current ACO 256K speed summary. For the completed MTP-on/off
full-curve campaign, use the [current full curves](../../../evidence/ACO_FULL_CURVES_20261104.md)
and [cell-wise historical bests](../../../evidence/ACO_BEST_RESULTS_20261104.md).

## Protocol

Use the same cleaned upstream-integrated release binary for every placement.
Record its commit and SHA-256, plus the model and tokenizer/template hashes,
outside the public export. Each run uses reasoning off, temperature 0, seed
42, native MTP draft on (`draft-mtp`, maximum draft length 2), Turbo4 for
target and draft KV when GPU placed, batch 1024, microbatch 256, one slot,
GPU layer offload 999, and flash attention enabled. CPU target KV may use F16;
keep the draft KV on GPU Turbo4. Record the actual startup argv and runtime
KV residency in private evidence.

For each canonical prompt, run one 40-token warmup followed by three measured
400-token requests. The prompts are:

1. `write a python function that merges two sorted lists into one sorted list, with docstring.`
2. `explain the difference between mmap and read for loading large files, one paragraph.`
3. `write a bash script that watches a directory and prints new files as they appear.`

At one shared occupancy, compare GPU-only KV, CPU target KV with GPU draft
KV, and ACO (Attention-Aware Context Offloading). This protocol fixes the
small workload at 8K logical context, 4K hot KV, and target C=6144. The checked-in
source ranges and hashes are mandatory; if they no longer fit, stop and
revise/version the fixture instead of silently changing geometry. Prepare
and hash one server-tokenized prefix once (actual C must be at most 64 tokens
below target), then give the same frozen prefix
file to all three placement runs. The system message ends with an explicit
repository-context boundary and says to answer only the following user
request. Before any generation, the runner uses the
server's native template/tokenizer on each exact system+canonical-user
message and verifies room for a 400-token answer plus a 64-token context
margin. `occupied_tokens` is the native-token count of the frozen system
prefix before the canonical question; the full rendered system+user prompt
count is recorded separately (about 20 tokens more for these prompts). Keep
prefix occupancy, full rendered prompt tokens, backend-processed tokens,
cached tokens, fresh tokens, context allocation, and hot capacity
independently recorded. For all three small placements, `cache_prompt=false`
forces every warmup and measured request to prefill the full same frozen
prefix; report the server's observed cached/fresh/processed counts. Prefix
preparation sits outside each generation's HTTP wall time. The long row uses
`cache_prompt=true`: the one fill curve establishes the occupied prefix, and
canonical questions reuse it; their incremental question-token work is not
bulk-prefill throughput.

The following long-row procedure is retained for reproducing the historical
release-evidence cohort; do not use it as the current ACO speed protocol.
Then run one 256K logical allocation with 64K hot KV. Fill toward the
approximately 256K target while preserving the append-by-append occupancy
and prefill curve, targeting C=258,048 tokens or 260,000 only when the frozen
source fit leaves the full 1,536-token context reserve. Capture all three
canonical prompts at that occupancy. The shared small GPU-only row is the
dense output-sanity control; do not add a second long full-prefill matrix.
Finally run the single fixed A1/B/A2 natural cold-recall sequence in the
[fixture protocol](fixtures/natural-recall/README.md); it is a focused recall
check, not a promotion matrix. The dedicated runner performs source-token to
native-page mapping and records the before/after inventory without forcing a
page.

The historical master106 cohort is a patched-master baseline: it includes a
narrow draft-placement patch and compares CPU F16 target KV against GPU
Turbo4 target KV with the Turbo4 GPU draft held fixed. Label it as that
cohort, never as stock upstream. The release candidate must be identified by
the cleaned upstream-integrated source and binary hashes.

Report client wall time separately from backend prompt and decode stages.
Where exposed, keep prompt processed tokens, fresh prompt tokens, cached
tokens, prompt stage time, decode stage time, and response-local MTP drafted
and accepted counts as distinct fields. Do not present transfer-stage time as
total turn overhead. Historical 10521 evidence has 33 MiB transfer and 5132
and 5117 microsecond transfer stages; those are stage timings only. The
successful 10702 8K cold-recall observation is 2447 ms wall and 33 MiB
transferred, with mixed-control repeats. The entire 10701 cohort is excluded
from numerical comparison, including rows that individually completed.

Before model requests, use the host's established lifecycle lock and verify
the exact managed service and GPU owner. Preserve the unrelated 8091 and
8092 listeners. Capture per-process RSS and swap at each run boundary; host
wide swap changes are outside this protocol.

## Export format

The exporter accepts a manifest whose `runs` entries point to private JSONL
records. Each entry needs a safe `name`, a `placement` (`gpu-only`,
`cpu-target-gpu-draft`, or `aco`), logical context, occupied tokens, hot KV
tokens, and a `records_jsonl` path. The exporter copies only explicitly
approved scalar fields into `results.json` and `results.csv`; private path
values and unrecognized fields are never copied.

Run it with:

```sh
python3 .wiretail/execution/benchmarks/server/release_evidence/export_public_results.py \
  --manifest /path/to/private-manifest.json \
  --output-dir /path/to/public-results
```

`run_release_matrix.py` uses the Python standard library and runs on Linux
with `ss` (iproute2) and `/proc` for exact listener/process verification and
per-process memory/swap measurements. `--preflight` checks source hashes, geometry, model/binary
identity, and prints exact service argv for all placements without contacting
a server. `--prepare-prefix` requires the already-started server to match its
generated argv, then saves a single frozen JSON prefix (including its exact
text, hashes, selected repo ranges, and native prompt-budget checks). Run it
once, before changing placements. `--run` requires that same prefix file,
re-tokenizes it to verify exact occupancy, validates each exact canonical
message's 400+64 budget, verifies the running candidate/argv, then executes
one placement. Repeat with the three placement argv from preflight, always
passing the same prefix file. The runner must never be used to change service
state. Unset diagnostic route overrides (including
`LLAMA_KV_ATTENTION_ROUTE`) for the normal automatic route; explicit route
overrides are diagnostic-only and must be recorded as such.
Use a new output directory for each run: request JSON and raw SSE artifacts are
created exclusively, and the runner refuses to overwrite an existing case ID.

Example (replace the placeholders with local paths; the server must already
be running with the exact argv printed by preflight):

```sh
PKG=.wiretail/execution/benchmarks/server/release_evidence
COMMON="--server-bin /path/to/llama-server --model /path/to/model.gguf --model-alias release-model --api-key-file /path/to/api.key --slot-state /path/to/slot-state --source-root . --output /path/to/run --lock-file /path/to/ai-pager-benchmark.lock --context-tokens 8192 --occupied-tokens 6144 --hot-tokens 4096"
mkdir -p /path/to/slot-state
python3 "$PKG/run_release_matrix.py" --mode gpu-only $COMMON --preflight
python3 "$PKG/run_release_matrix.py" --mode gpu-only $COMMON --output /path/to/frozen-prefix.json --prepare-prefix
python3 "$PKG/run_release_matrix.py" --mode gpu-only $COMMON --prefix-file /path/to/frozen-prefix.json --output /path/to/gpu-only --run
python3 "$PKG/run_release_matrix.py" --mode cpu-target-gpu-draft $COMMON --prefix-file /path/to/frozen-prefix.json --output /path/to/cpu-target --run
python3 "$PKG/run_release_matrix.py" --mode aco $COMMON --prefix-file /path/to/frozen-prefix.json --output /path/to/aco --run
```

The long ACO row uses `--context-tokens 262144 --occupied-tokens 258048
--hot-tokens 65536`; actual native C may be up to 512 tokens below target and
is recorded exactly. It builds a deterministic Git source schedule and
measures incremental fill requests at 16K-token frontiers before the three
canonical prompts. Use a separately prepared frozen long-prefix file. The
caller owns service stop/start and restoration so the runner cannot silently
replace a managed service. A portable launch example for the long ACO server
is shown below; use the exact model and candidate paths on the test host:

```sh
SERVER_BIN=/path/to/llama-server
MODEL=/path/to/model.gguf
API_KEY=/path/to/api.key
SLOT_STATE=/path/to/slot-state
mkdir -p "$SLOT_STATE"
"$SERVER_BIN" -m "$MODEL" --alias release-model -ngl 999 --device CUDA0 \
  --fit off -fa on -c 262144 -np 1 -ctk turbo4 -ctv turbo4 \
  -b 1024 -ub 256 --poll 0 --host 0.0.0.0 --port 8080 \
  --api-key-file "$API_KEY" --metrics --reasoning-preserve \
  --no-context-shift --cache-ram 12288 --ctx-checkpoints 8 \
  --checkpoint-min-step 8192 --slot-save-path "$SLOT_STATE" \
  --cache-idle-slots --kv-unified --spec-draft-kv-device gpu \
  --spec-type draft-mtp --spec-draft-n-max 2 \
  --spec-draft-type-k turbo4 --spec-draft-type-v turbo4 \
  --kv-pager selective --kv-router probe-rerank --kv-page-size 256 \
  --kv-hot-pages 256 --kv-pin-recent 0
```

Prepare and run this fixed schedule using the same source root and frozen
prefix. The runner logs each frontier's actual native C, backend fresh/cache
counts, wall time, and process memory. It stops at the first server/runtime
fault; a partial curve must be reported as partial and cannot support a
completed-256K claim.

```sh
PKG=.wiretail/execution/benchmarks/server/release_evidence
COMMON="--mode aco --server-bin $SERVER_BIN --model $MODEL --model-alias release-model --api-key-file $API_KEY --slot-state $SLOT_STATE --source-root . --lock-file /path/to/ai-pager-benchmark.lock --context-tokens 262144 --occupied-tokens 258048 --hot-tokens 65536"
python3 "$PKG/run_release_matrix.py" $COMMON --output /path/to/long-prefix.json --prepare-prefix
python3 "$PKG/run_release_matrix.py" $COMMON --prefix-file /path/to/long-prefix.json --output /path/to/long-aco-run --run
```

The focused natural cold-recall check uses the
frozen A1/B/A2 sequence in
[`fixtures/natural-recall/README.md`](fixtures/natural-recall/README.md); its
dedicated `run_natural_cold_recall.py` helper verifies the same release
executable and captures native token-to-page mapping, before/after page
identity/residency, request H2D, and any matching singleton proof witness. It
does not force a page or expand into a promotion matrix.

### Append-only long-history follow-up

For a bounded long-context conversation check, `run_long_append_history.py`
reconstructs one completed base request and its actual assistant response from
private artifacts, issues a 40-token recovery warmup (a duplicate of canonical
prompt 0), then appends the three canonical prompts as new user turns while
retaining every actual assistant response. Before each request it uses the
server's native template/tokenizer and requires the full transcript plus the
requested output budget and 64-token reserve to fit. It rejects streams without
`[DONE]`, final prompt/completion usage, or with an SSE error. These are four
single observations, not a repeated timing matrix or medians; report recovery
warmup separately from the three append-only turns. Keep the base request,
response, and output directory private.

```sh
python3 .wiretail/execution/benchmarks/server/release_evidence/run_long_append_history.py \
  --alias release-model --api-key-file /path/to/api.key \
  --base-request /path/to/private/last-completed-request.json \
  --base-response-sse /path/to/private/last-completed-response.sse \
  --output /path/to/private/append-history --context-tokens 262144
```

After the run, use the allowlist exporter to combine the fill curve, partial
replacement-history records, and append-only observations into sanitized
`long-context.json` and `long-context.csv` files. `--interrupted-tokens` is the
optional server-reported token count of an intentionally stopped synthetic
request; omit the option when no request was stopped mid-stream.

```sh
python3 .wiretail/execution/benchmarks/server/release_evidence/export_long_diagnostics.py \
  --long-records /path/to/private/long-run/records.jsonl \
  --append-records /path/to/private/append-history/records.jsonl \
  --output-dir /path/to/public-results
# Add --interrupted-tokens <server-reported-token-count> when applicable.
```

Rebuild the server with the release build's configured options and the
parallelism used for this release: `cmake --build build --parallel 16`.
