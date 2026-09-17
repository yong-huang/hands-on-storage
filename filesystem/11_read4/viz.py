"""viz.py —— 11_read4 独立可视化：buffer 状态的逐步变化"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import read4 as r4

SCRIPT_DIR = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(SCRIPT_DIR, "output")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    file = b"ABCDEFGHIJKL"
    reader = r4.Read4Buffer(file)
    steps = []          # (call, source_pos, internal_buf, output)
    calls = [5, 4, 3]
    for i, n in enumerate(calls):
        before_buf = "".join(reader.buf4)
        before_pos = reader.pos
        out = reader.read(n)
        steps.append((f"read({n})",
                      before_pos, before_buf, out))
    steps.append(("read(99)", reader.pos, "".join(reader.buf4), ""))

    fig, ax = plt.subplots(figsize=(12, 4.4))
    labels = [s[0] for s in steps]
    ys = range(len(steps))
    for y, (call, pos, buf, out) in zip(ys, steps):
        # source pointer
        ax.text(0.5, y, f"pos={pos}", ha="center", va="center", fontsize=9,
                bbox=dict(boxstyle="round,pad=0.3", fc="#e7f5ff", ec="#1971c2"))
        # internal buffer
        color = "#fff3bf" if buf else "#f1f3f5"
        ax.text(2.2, y, f"buf4={buf!r}", ha="center", va="center", fontsize=9,
                bbox=dict(boxstyle="round,pad=0.3", fc=color, ec="#e8590c"))
        # output
        ax.text(4.1, y, f"out={out!r}", ha="center", va="center", fontsize=9,
                bbox=dict(boxstyle="round,pad=0.3", fc="#d3f9d8", ec="#2f9e44"))
    ax.set_xlim(0, 5.2)
    ax.set_ylim(-0.6, len(steps) - 0.4)
    ax.set_xticks([0.5, 2.2, 4.1])
    ax.set_xticklabels(["file pointer", "internal buf4", "output"], fontsize=10)
    ax.set_yticks(list(ys))
    ax.set_yticklabels(labels, fontsize=10)
    ax.invert_yaxis()
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_title("Read4Buffer: internal buf4 carries the read-ahead tail "
                 "across calls", fontsize=11)
    ax.text(2.2, -0.55, f"file = {file!r}", ha="center", fontsize=9,
            color="#57606a")

    out_path = os.path.join(OUT_DIR, "viz_buffer.png")
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    print(f"[SAVED] {out_path}")


if __name__ == "__main__":
    main()
