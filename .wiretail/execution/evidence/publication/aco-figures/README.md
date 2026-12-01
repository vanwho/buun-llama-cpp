# ACO figures and source measurements

[GALLERY.md](GALLERY.md) contains the 13 figure captions. The figures folder contains the cover PNG and a PNG/SVG pair for each of the 13 graphs.

## Million-token YaRN campaign

The [eight-checkpoint CSV](data/iq3s_yarn_1m_curve.csv) records occupancy, decode maxima and medians, pooled draft acceptance, fresh-append size and throughput. The [prefill figure data](data/iq3s_yarn_1m_prefill.csv) trace fresh-input throughput through 366 tok/s at 1M context. The [benchmark report and per-request records](../../iq3s-yarn1m-20261201/README.md) identify each run, the clean reruns, chunk lengths, and wall rates. Figure 13 ends with the last full-sized chunk at 1,022,443 prompt tokens. The final shorter append is in the report.

At the 262,653-token checkpoint, the Prompt 2 repeat peaked at **95.88 tok/s**. Its three replies had a median of 62.41 tok/s and accepted 166 of 342 drafted tokens in total. The other prompt points come from the original suites. [Per-request measurements](../../iq3s-yarn1m-20261201/README.md#256k-prompt-2-repeat)

## Native-context IQ4_XS campaign

The [native chart data](data/chart-data.csv) include individual repetitions and the statistics shown in figures 01–11. The [native manifest](data/manifest.json) records their benchmark settings. The publication data start at 8,192 occupied tokens. Native decode labels use the scheduled checkpoint. The IQ3_S axis uses the observed occupancy immediately before the suite. The [original full dataset](https://github.com/vanwho/buun-llama-cpp/tree/69d67d92a18e08f586399d19ebe294bb30c0b667/.wiretail/execution/evidence/publication/aco-figures/data) is available on GitHub.

## Reproducing the plots

From this folder, with Python and Matplotlib installed, run:

```sh
python3 render.py
python3 plot_iq3s_yarn.py
```
