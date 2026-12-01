"""Render both ACO IQ3_S figures; pass --data and --out to choose paths."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator


BASE = Path(__file__).resolve().parent
INK = "#152c3b"
MUTED = "#4a616d"
RULE = "#dbe4e8"
BLUE = "#2c598d"
TEAL = "#007365"
OCHRE = "#a65026"


def start_figure(title, metric, ymax, yticks):
    fig = plt.figure(figsize=(11.6, 5.85), facecolor="white")
    fig.text(.075, .944, title, fontsize=23, color=INK, weight="bold", va="center")
    fig.text(.075, .879, "Qwen3.8-27B UD-IQ3_S  ·  RTX 4080 16 GB  ·  65,536 hot tokens  ·  4× YaRN  ·  MTP-3  ·  Reasoning off",
             fontsize=11.2, color=MUTED)
    ax = fig.add_axes([.075, .145, .78, .565])
    fig.text(.075, .757, metric, fontsize=12, color=INK, weight="bold")
    ax.set_xscale("log", base=2)
    ax.set_xlim(10550, 1074000)
    ax.set_ylim(0, ymax)
    ax.set_yticks(yticks)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y:,.0f}"))
    xticks = [2**i for i in range(14, 21)]
    ax.xaxis.set_major_locator(FixedLocator(xticks))
    ax.xaxis.set_major_formatter(FuncFormatter(
        lambda x, _: "1M" if x == 1048576 else f"{int(x / 1024)}K"))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.grid(axis="y", color=RULE, linewidth=.9)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set(color="#afc0c8", linewidth=.9)
    ax.tick_params(labelsize=10.5, colors=MUTED, length=0, pad=6)
    ax.set_xlabel("Occupied context (tokens)",
                  labelpad=7, fontsize=11.3, color=INK)
    return fig, ax


def store(fig, dest, name):
    for extension in ["png", "svg"]:
        metadata = {"Date": None} if extension == "svg" else None
        path = dest / f"{name}.{extension}"
        fig.savefig(path, dpi=185, facecolor="white", metadata=metadata)
        if extension == "svg":
            path.write_text("\n".join(line.rstrip() for line in path.read_text().splitlines()) + "\n")
    plt.close(fig)


def render_decode(rows, out):
    xs = [r["occupancy_before_suite"] for r in rows]
    fig, ax = start_figure("ACO decode at 1M occupied tokens",
                           "Maximum decode (tok/s)", 145, list(range(0, 141, 20)))
    prompts = [("P1", BLUE, "o", "-"), ("P2", TEAL, "s", "--"), ("P3", OCHRE, "D", "-.")]
    labels = {"P1": "P1 Python", "P2": "P2 mmap / read", "P3": "P3 Bash"}
    for pid, color, marker, style in prompts:
        y = [r[f"{pid}_decode_max_tps"] for r in rows]
        ax.plot(xs, y, color=color, linewidth=2.5, linestyle=style, marker=marker,
                markersize=6.7, markeredgecolor="white", markeredgewidth=.7, label=labels[pid])
    ax.legend(loc="lower right", bbox_to_anchor=(1.02, 1.05), frameon=False,
              ncol=3, fontsize=10, handlelength=2.1, columnspacing=1.45, borderaxespad=0)
    # Separate the three endpoint labels for readability at article width.
    label_y = {"P1": 46, "P2": 61, "P3": 31}
    for pid,color,_,_ in prompts:
        y = rows[-1][f"{pid}_decode_max_tps"]
        ax.annotate(f"{pid}   {y:.1f}", (xs[-1], y), xytext=(1.036, label_y[pid]),
                    textcoords=("axes fraction", "data"), annotation_clip=False,
                    color=color, va="center", fontsize=13, weight="bold",
                    arrowprops={"arrowstyle":"-", "color":color, "lw":.95,
                                "shrinkA":4,"shrinkB":4})
    store(fig, out, "12_iq3s_yarn_1m_decode")


def render_prefill(rows, out):
    fig, ax = start_figure("Prefill speed through 1M context",
                           "Input tokens/s", 1450, list(range(0, 1401, 200)))
    ax.set_xlabel("Occupied context (tokens)", labelpad=8, fontsize=11, color=INK)
    xs = [int(r["occupied_prompt_tokens"]) for r in rows]
    ys = [float(r["prefill_tok_s"]) for r in rows]
    ax.plot(xs, ys, color=TEAL, linewidth=2.8, marker="o", markersize=7.6,
            markerfacecolor=TEAL, markeredgecolor="white", markeredgewidth=.9)
    for i, (x, y) in enumerate(zip(xs, ys)):
        if i == len(rows) - 1:
            ax.annotate(f"{y:,.0f}", (x, y), xytext=(12, 0), textcoords="offset points",
                        color=TEAL, fontsize=19, weight="bold", va="center")
        else:
            ax.annotate(f"{y:,.0f}", (x, y), xytext=(0, -21 if i == 2 else 11),
                        ha="center", textcoords="offset points", color=TEAL,
                        fontsize=11.4, weight="bold")
    store(fig, out, "13_iq3s_yarn_1m_prefill")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=BASE / "data" / "iq3s_yarn_1m_curve.csv")
    parser.add_argument("--out", type=Path, default=BASE / "figures")
    parser.add_argument("--prefill-data", type=Path, default=BASE / "data" / "iq3s_yarn_1m_prefill.csv")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with args.data.open(newline="", encoding="utf-8") as f:
        rows = [{key: float(val) for key,val in row.items()} for row in csv.DictReader(f)]
    plt.rcParams.update({"font.family": "DejaVu Sans", "svg.fonttype": "none", "svg.hashsalt": "aco-iq3s-yarn"})
    render_decode(rows, args.out)
    with args.prefill_data.open(newline="", encoding="utf-8") as f:
        prefill = list(csv.DictReader(f))
    render_prefill(prefill, args.out)


if __name__ == "__main__":
    main()
