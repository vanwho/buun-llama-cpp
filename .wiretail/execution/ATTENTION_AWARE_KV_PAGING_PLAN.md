# Attention-aware KV paging execution plan

The tracked implementation series through phase 107 is complete. ACO uses
turn-boundary page selection to serve a larger host-backed KV history from
a bounded GPU window. The [operator guide](../../docs/aco.md) explains how
to configure the server. The [results index](evidence/INDEX.md) links
the 256K and 1M benchmarks, matched GPU/CPU comparisons and natural recall.

For design history, read [turn-boundary retrieval](forward/OVERVIEW.md)
and the [test methods](forward/TESTING.md). Wiretail takes runnable work from
[task state](WORK_STATE.json) and uses each packet's explicit context files.
The [source research](forward/SOURCE_FORWARD_PLAN.md) and [early plans](archive/before-v9-20260913/)
remain available for historical reference.
