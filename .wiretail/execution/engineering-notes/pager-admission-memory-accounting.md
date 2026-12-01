# GPU hot-page admission and measured allocations

The October 4 capacity run filled **120,000 tokens with all 200 requested hot pages** on an RTX 4080. Its 200-page Turbo4 target pool used 825 MiB. An earlier estimate had stopped at 66 pages by charging for workspaces before the selected attention graph allocated them. The measurements below trace that discrepancy to its owners. The later IQ3_S run admitted 256 hot pages and a full million-token GPU MTP draft on the same GPU model. [October final run](#attempt-11-live-measurement-2026-10-04) · [Million-token memory breakdown](aco-yarn-1m-feasibility-20261111.md#what-grows-from-256k-to-1m)

## October investigation

One target page was 4,325,376 bytes. H=200 therefore requires 865,075,200
target bytes (825 MiB). The old variable charge was 14,024,704 bytes per
page: target plus two packed owners plus an F16 workspace estimate. H=200
modeled 2,804,940,800 bytes (2675 MiB) for those categories. The exact
target geometry is real; the unconditional additional charges were not
measurements of the submitted graph. The observed startup smoke used
`selected dense`, not packed attention.

For **explicit H**, disable the prospective packed/dequant charges and the
fixed nominal target/MTP compute asks. The target slab is actually allocated;
target reconciliation uses observed scheduler/recurrent/external bytes.
Actual CUDA allocation remains authoritative, including allocations made
later when native MTP and a different attention route start. This is a
measurement mode for a requested geometry, not a guarantee it will fit.
Automatic H retains its prospective estimates: without explicit H there is
no requested window to try, and consuming all free bytes before lazy graph
workspaces exist would be unsafe. The measurements below show which owners were actually allocated.

## Allocation owners at the time of the run

- `src/llama-context.cpp`, `llama_context_fill_pager_memory_admission`:
  old `packed_workspace_owner_count=2`, packed page bytes equal target page
  bytes, and computed F16 K/V page scratch. Those charges now apply only to
  automatic H. Explicit H retains actual page geometry and safety headroom.
- `src/llama-cache-budget.cpp`, `llama_cache_budget_admit`: automatic A follows
  H; explicit A must remain enforced even when its prospective byte charge is
  zero. A zero reserve means **not reserved**, not **physically free**.
- `src/llama-graph.cpp`, packed construction: row capacity is the admitted
  physical H bucket. This change does not reduce that capacity or alter routes.
- `src/llama-kv-attention-execution.cpp`, packed `find_or_create`: an owner
  is lazy, backed by an actual backend buffer. Structural replacement can
  overlap a draining owner protected by a graph lease. Two owners can be
  necessary at that boundary, but need not be present continuously. Real
  allocator sizes and overlap peaks are now recorded at allocation events.
  Owner counts are layer/sequence cache entries, not copies of the entire hot
  pool; use summed actual bytes rather than multiplying H by the owner count.
- `ggml/src/ggml-cuda/fattn.cu`: matched fused Turbo4 attention can consume
  encoded K/V without materializing F16. Other shape/route/fallback cases can
  need real F16 scratch. The existing VBR `kv_dequant_scratch_memory` callback
  reads current physical scratch without allocating, synchronizing, or
  changing graphs. Zero requested bytes is a read, not a reserve.
- `tools/server/server-context.cpp`, native MTP construction: target and
  draft have **separate contexts and schedulers**. The old two 256 MiB asks
  are placeholder estimates for distinct allocations, NOT established
  duplicate counting. Actual draft compute must be measured after it loads.
- `src/llama-context.cpp`, `get_kv_pager_metrics`: new scrape-only observed
  target/draft scheduler bytes, device used/free bytes, physical dequant
  bytes with availability flags, and packed live/draining/peak allocation
  bytes. No new per-token fence or route policy is introduced.

## Measurement contract for 102-05 (and inherited by 102-06)

Rebuild the changed source cleanly with parallelism 16, then fresh-load exactly
one Qwen candidate at L=131072/H=51200/B=1024/U=256, full-L GPU Turbo4 MTP,
`--no-context-shift`. Keep all 200 hot pages; never silently substitute 66.
Sample from startup through smoke, H crossing, the 120000-token fill, and all
canonical post-load generations. Persist samples and a compact summary under
the new attempt root; raw evidence stays outside Git.

The helper `forward/sample-pager-memory.py` separates observed bytes from
admission reserves and samples nvidia-smi with the same timestamps. Use
`packed_peak_allocated_bytes` for allocation-event overlap peaks; device
minimum free bytes is sampled and may miss sub-interval transients. Missing
optional telemetry is unknown, not zero and not a reason to stop the fill.
Record actual allocation failures with requested bytes, stage/route, PID,
candidate identity, and contemporaneous free memory. Retain partial progress.
Do not repeat unchanged capacity refusals or introduce route rewrites just to
make a ledger pass. A genuine OOM needs a specific allocation-owner remedy.

Old samples had 1420 MiB free after model load and 622 MiB after the 66-page
startup smoke. Adding 134 target pages costs another 552.75 MiB; therefore
there is no honest proof yet that H=200 plus future packed/MTP allocations
fits. This implementation enables finding out rather than blocking on an
unconditional worst-case formula. Actual measurements must update this note
and future automatic-sizing decisions; do not claim a 3x steady-state cost
or promise that all workspace buffers are unnecessary.

## Attempt 02 live measurement (2026-10-04)

The explicit-H correction admitted the requested target geometry on the RTX
4080: L=131072, page capacity 200, target pool 865075200 bytes (825 MiB),
with full-L GPU Turbo4 MTP (131072 rows, 138543104 bytes). After model load,
CUDA free was 946 MiB. The required 80-token smoke selected packed attention
and failed while lazily building the packed graph: CUDA could not allocate
54067712 bytes (51.56 MiB), and the API returned
`decode() failed: packed selected attention allocation failed`.

The 72-row sampler summary reports minimum sampled free VRAM 20 MiB. During
the failing request, actual MTP dequant scratch reached 536870912 bytes;
packed cache reached 8 live owners / 432541696 bytes (allocation-event peak
was the same); target and MTP compute were observed separately at 65155968
and 102768768 bytes. Packed live owners rolled back to zero after the graph
failure. Target physical dequant measured zero; MTP physical dequant was
measured, not reserved. These telemetry values overlap with device used/free
and must not be added as independent totals. No competing CUDA process was
present; the old managed service had been stopped and CUDA usage returned to
29 MiB before candidate load.

Attempt-02's zero-request occupancy preflight still passes with the exact
120000-token schedule and `requests_sent=0`, but no generation or occupancy
request succeeded. This proves target-slab admission, not workload capacity.
The measured failure identifies packed owners as the repair point: production
callers had requested an admitted-H-sized owner for every layer although the
selected metadata exposed only a compact subset. Production graph sizing now
uses the helper's page-aligned selected-view extent. As selection grows, the
existing graph row-capacity check rebuilds the graph; the existing draining
owner graph lease protects replacements. The target pager still admits all
200 pages, and route choice, full-L GPU MTP, and L/H/B/U are unchanged. No
automatic-H formula is proposed from the failed graph.

The repair passed the 80-token smoke and the exact 120000-token zero-request
preflight. The first occupancy request committed 3890 fresh rendered tokens
(C=0 to 4289) at 1185.97 prefill tokens/s, with a 400-token completion. The
next 16200-fresh-token scheduled request (prompt preflight 20279) failed in
stage B while the selected extent grew: CUDA could not allocate 21357056
bytes (20.37 MiB), returning `packed selected attention allocation failed`.
The request journal records 78 attention trace pages; immediately before and
after the fault the packed allocation-event high-water was 368213000 bytes,
while the observed live owners rolled back from 16 (69214200 bytes) to 2
(8651780 bytes). The sampler's total minimum device free was 5505024 bytes
(5.25 MiB); the earlier H-sized failure remains separately recorded. MTP
dequant remained 536870912 bytes. The target slab stayed at 200 pages. This
repair is insufficient for the full scheduled workload on this device; retain
the 4289-token committed checkpoint and the exact fault evidence. Do not
repeat the unchanged request, reduce H, or claim the frontier complete.

## Attempt 11 live measurement (2026-10-04)

The shared graph-staging repair completed the required fresh workload on the
same RTX 4080 candidate at L=131072/H=51200/B=1024/U=256. The occupied slot
reached exactly C=120000 with all 200 target pages admitted and used. All 13
scheduled occupancy requests passed, including the H crossing, late fill, and
final A2. The attempt-11 sampler recorded 110 samples with no sampler or
/slots errors. Sampled free VRAM stayed at 232 MiB minimum (15715/16376 MiB
used/total); this is a five-second sampled minimum, not a sub-millisecond
allocation peak.

At the final profile, the physical target pool was 865075200 bytes, target
compute allocation was 193974912 bytes, target physical dequant was observed
as zero, full-L GPU MTP storage was 138543104 bytes, MTP compute was
102768768 bytes, and MTP dequant scratch was 536870912 bytes. Packed live and
draining allocation gauges remained zero for all 110 samples. Do not add these
overlapping categories to device used/free. The persistent per-layer packed
duplicate removed by the graph staging change was not present in this measured
sequence; the run completed without the earlier selected-attention CUDA OOM.

The canonical phase completed all 12 requests from the immutable C=120000
prefix: three 40-token warmups followed by nine 400-token measured trials
across the three required prompts. Every request passed. GPU Turbo4 MTP was
configured and drafted tokens were recorded, but all three prompt medians for
accepted/drafted were 0.0%; acceptance remains a reported result, not a pass
threshold for this task. Raw per-request, SSE, state, and sampler evidence is
under /srv/ai/paged-kv/results/forward/102-05-128k/attempt-11/.

The preflight was corrected to account for both the final 400-token response
and the observed six-token template interaction: A2 rendered at 119601 and its
response advanced the live frontier by 399 to exactly 120000. This preserves
the full 11072-token post-frontier reserve required by canonical admission.
Attempts 09 and 10 remain preserved evidence of the reserve guard rejecting
over-target projections; they are not used as success evidence.
