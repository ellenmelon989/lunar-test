import csv
import textwrap
from datetime import date
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.backends.backend_pdf import PdfPages

from .plan import plan_rows

INK, MUTED, OK, BAD, ACCENT = "#1f2328", "#6e7781", "#1a7f37", "#cf222e", "#0969da"
plt.rcParams.update({"font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": MUTED})


def write_plan(tests, path):
    rows = plan_rows(tests)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)


def write_results(results, path):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "clause", "target", "pass_criterion", "verdict", "clearing_s", "margin_s", "note"])
        for r in results:
            t = r.test
            w.writerow([t.id, t.clause, t.target, t.pass_criterion, r.verdict,
                        "" if r.clearing_s is None else f"{r.clearing_s:.3f}",
                        "" if r.margin_s is None else f"{r.margin_s:+.3f}", r.note])


def diagnose(results):
    """Classify late trips: constant offset -> measurement/filter latency; proportional -> timer/setpoint."""
    lines = []
    for kind, label in (("volt", "voltage"), ("freq", "frequency")):
        rs = [r for r in results if r.test.kind == kind and r.test.expect_trip]
        late = [r for r in rs if r.verdict == "FAIL" and r.clearing_s is not None]
        if not late:
            if rs:
                lines.append(f"All {label} must-trip tests pass.")
            continue
        over = np.array([r.clearing_s - r.test.limit_s for r in late])
        ratio = np.array([r.clearing_s / r.test.limit_s for r in late])
        msg = f"{len(late)}/{len(rs)} {label} must-trip tests clear {over.min() * 1e3:.0f}-{over.max() * 1e3:.0f} ms past their limit. "
        if over.std() < 0.25 * over.mean() and ratio.std() > 0.1:
            msg += ("Overshoot is ~constant across clearing times from "
                    f"{min(r.test.limit_s for r in late):g} s to {max(r.test.limit_s for r in late):g} s, so it is "
                    "an added latency, not a scaled timer. Suspect the measurement/filter path or its delay "
                    "compensation, not the trip setpoints.")
        else:
            msg += "Overshoot scales with clearing time; suspect timer configuration or loaded setpoints."
        lines.append(msg)
    return lines


def write_summary(results, meta, path):
    n_pass = sum(r.verdict == "PASS" for r in results)
    out = [f"# IEEE 1547 trip test report: {meta['dut']}", "",
           f"{date.today()} | {meta['bench']} | {n_pass}/{len(results)} PASS", "",
           "| Test | Clause | Target | Criterion | Clearing | Margin | Verdict |",
           "|---|---|---|---|---|---|---|"]
    for r in results:
        t = r.test
        unit = "pu" if t.kind == "volt" else "Hz"
        cl = "-" if r.clearing_s is None else f"{r.clearing_s:.3f} s"
        mg = "-" if r.margin_s is None else f"{r.margin_s * 1e3:+.0f} ms"
        out.append(f"| {t.id} | {t.clause} | {t.target:g} {unit} ({t.phase}) | {t.pass_criterion} | {cl} | {mg} | **{r.verdict}** |")
    out += ["", "## Findings", ""] + [f"- {l}" for l in diagnose(results)]
    Path(path).write_text("\n".join(out) + "\n")


def _table_page(pdf, results, meta):
    fig = plt.figure(figsize=(8.5, 11))
    n_pass = sum(r.verdict == "PASS" for r in results)
    fig.text(0.07, 0.95, "IEEE 1547 Trip Test Report", fontsize=16, weight="bold", color=INK)
    fig.text(0.07, 0.925, f"DUT: {meta['dut']}   |   Bench: {meta['bench']}   |   {date.today()}", color=MUTED)
    fig.text(0.07, 0.90, f"{n_pass}/{len(results)} PASS", fontsize=12, weight="bold",
             color=OK if n_pass == len(results) else BAD)

    ax = fig.add_axes([0.05, 0.42, 0.9, 0.46])
    ax.axis("off")
    rows = []
    for r in results:
        t = r.test
        rows.append([t.id, t.clause.replace("IEEE ", ""), f"{t.target:g} {'pu' if t.kind == 'volt' else 'Hz'}",
                     t.pass_criterion, "-" if r.clearing_s is None else f"{r.clearing_s:.3f}",
                     "-" if r.margin_s is None else f"{r.margin_s * 1e3:+.0f}", r.verdict])
    tab = ax.table(cellText=rows, colLabels=["Test", "Clause", "Target", "Criterion", "Clear (s)", "Margin (ms)", "Verdict"],
                   loc="upper center", cellLoc="left", colWidths=[0.13, 0.17, 0.1, 0.27, 0.1, 0.12, 0.09])
    tab.auto_set_font_size(False)
    tab.set_fontsize(7.5)
    tab.scale(1, 1.35)
    for (i, j), c in tab.get_celld().items():
        c.set_edgecolor("#d0d7de")
        if i == 0:
            c.set_text_props(weight="bold")
            c.set_facecolor("#f6f8fa")
        elif j == 6:
            c.set_text_props(color=OK if rows[i - 1][6] == "PASS" else BAD, weight="bold")

    ax2 = fig.add_axes([0.1, 0.33, 0.82, 0.2])
    mt = [r for r in results if r.test.expect_trip and r.clearing_s is not None]
    over = [(r.clearing_s - r.test.limit_s) * 1e3 for r in mt]
    ax2.bar([r.test.id for r in mt], over, color=[BAD if o > 0 else OK for o in over])
    ax2.axhline(0, color=INK, lw=0.8)
    ax2.set_ylabel("clearing - limit (ms)")
    ax2.set_title("Clearing time vs limit (above zero = late)", loc="left", color=INK)
    ax2.tick_params(axis="x", rotation=45)

    fig.text(0.07, 0.235, "Findings", fontsize=11, weight="bold", color=INK, va="top")
    body = "\n\n".join(textwrap.fill(l, 110) for l in diagnose(results))
    fig.text(0.07, 0.205, body, color=INK, fontsize=8.5, va="top", linespacing=1.4)
    pdf.savefig(fig)
    plt.close(fig)


def _wave_page(pdf, r):
    t, w = r.test, r.wave
    if not w or w["TIME"].size == 0:
        return
    tt = w["TIME"] - w["TIME"][0]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(8.5, 4.2), sharex=True)
    if t.kind == "freq":
        a1.plot(tt, w["FREQ"], color=ACCENT, lw=1)
        a1.set_ylabel("Hz")
    else:
        a1.plot(tt, w["V1"], color=ACCENT, lw=1, label="L1-N")
        a1.plot(tt, w["V2"], color=MUTED, lw=1, label="L2-N")
        a1.set_ylabel("V rms")
        a1.legend(frameon=False, loc="upper right")
    a2.plot(tt, w["I1"], color=ACCENT, lw=1, label="I1")
    a2.plot(tt, w["I2"], color=MUTED, lw=1, ls="--", label="I2")
    a2.set_ylabel("A rms")
    a2.set_xlabel("time (s)")
    step = 0.5
    for a in (a1, a2):
        a.axvline(step, color=INK, lw=0.6, ls=":")
        if t.expect_trip:
            a.axvspan(step, step + t.limit_s, color=OK, alpha=0.07)
    title = f"{t.id}   {t.requirement}   ->   {r.verdict}"
    if r.clearing_s is not None:
        title += f"  ({r.clearing_s:.3f} s)"
    a1.set_title(title, loc="left", color=OK if r.verdict == "PASS" else BAD, fontsize=9)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def write_pdf(results, meta, path):
    with PdfPages(path) as pdf:
        _table_page(pdf, results, meta)
        for r in results:
            _wave_page(pdf, r)


BASE_C = "#8c959f"


def _tile(fig, x, y, w, h, big, small, color):
    fig.patches.append(matplotlib.patches.FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0,rounding_size=0.008", transform=fig.transFigure,
        facecolor="#f6f8fa", edgecolor="#d0d7de", lw=0.8))
    fig.text(x + 0.018, y + h - 0.022, small, color=MUTED, fontsize=8, va="top")
    fig.text(x + 0.018, y + 0.016, big, color=color, fontsize=15, weight="bold", va="bottom")


def write_compare_pdf(base, cand, path):
    (rb, mb), (rc, mc) = base, cand
    nb, nc = (sum(r.verdict == "PASS" for r in rs) for rs in (rb, rc))
    bmap = {r.test.id: r for r in rb}
    newly = [r for r in rc if r.verdict == "FAIL" and bmap[r.test.id].verdict == "PASS"]
    deltas = [(r.clearing_s - bmap[r.test.id].clearing_s) * 1e3 for r in newly
              if r.clearing_s is not None and bmap[r.test.id].clearing_s is not None]

    with PdfPages(path) as pdf:
        fig = plt.figure(figsize=(8.5, 11))
        fig.text(0.07, 0.955, "Firmware Regression Report", fontsize=17, weight="bold", color=INK)
        fig.text(0.07, 0.932, f"IEEE 1547-2018 Category II trip tests   |   baseline '{mb['profile']}'  vs  "
                              f"candidate '{mc['profile']}'   |   {date.today()}", color=MUTED)

        _tile(fig, 0.07, 0.835, 0.27, 0.075, f"{nb}/{len(rb)} PASS", f"Baseline  ({mb['profile']})",
              OK if nb == len(rb) else BAD)
        _tile(fig, 0.365, 0.835, 0.27, 0.075, f"{nc}/{len(rc)} PASS", f"Candidate  ({mc['profile']})",
              OK if nc == len(rc) else BAD)
        reg = f"+{min(deltas):.0f} to +{max(deltas):.0f} ms" if deltas else "none"
        _tile(fig, 0.66, 0.835, 0.27, 0.075, reg, f"Voltage trips slowed vs baseline ({len(newly)} tests)",
              BAD if newly else OK)

        mt = [r for r in rc if r.test.expect_trip]
        ax = fig.add_axes([0.1, 0.55, 0.83, 0.23])
        x = np.arange(len(mt))
        ob = [((bmap[r.test.id].clearing_s or 0) - r.test.limit_s) * 1e3 for r in mt]
        oc = [((r.clearing_s or 0) - r.test.limit_s) * 1e3 for r in mt]
        ax.bar(x - 0.2, ob, 0.38, color=BASE_C, label=f"baseline ({mb['profile']})")
        ax.bar(x + 0.2, oc, 0.38, color=[BAD if o > 0 else OK for o in oc], label=f"candidate ({mc['profile']})")
        ax.axhline(0, color=INK, lw=0.8)
        ax.text(len(mt) - 0.5, 3, "clearing-time limit", ha="right", va="bottom", color=INK, fontsize=7)
        ax.set_xticks(x, [r.test.id for r in mt], rotation=40, ha="right")
        ax.set_ylabel("clearing time - limit (ms)")
        ax.set_title("Must-trip margin by element (above zero = trips too late)", loc="left", color=INK)
        ax.legend(frameon=False, loc="upper right", fontsize=7.5,
                  handles=[matplotlib.patches.Patch(color=BASE_C, label=f"baseline ({mb['profile']})"),
                           matplotlib.patches.Patch(color=BAD, label=f"candidate ({mc['profile']})")])

        tax = fig.add_axes([0.05, 0.20, 0.9, 0.27])
        tax.axis("off")
        rows = []
        for r in rc:
            b, t = bmap[r.test.id], r.test
            lim = f"<= {t.limit_s:g} s" if t.expect_trip else f"no trip {t.limit_s:g} s"
            fmt = lambda v: "-" if v is None else f"{v:.3f}"
            d = "-" if r.clearing_s is None or b.clearing_s is None else f"{(r.clearing_s - b.clearing_s) * 1e3:+.0f}"
            rows.append([t.id, t.clause.replace("IEEE ", ""), lim, fmt(b.clearing_s), fmt(r.clearing_s), d,
                         b.verdict, r.verdict])
        tab = tax.table(cellText=rows, colLabels=["Test", "Clause", "Limit", "Base (s)", "Cand (s)", "Δ (ms)",
                                                  "Base", "Cand"],
                        loc="upper center", cellLoc="left", colWidths=[0.14, 0.17, 0.13, 0.1, 0.1, 0.09, 0.09, 0.09])
        tab.auto_set_font_size(False)
        tab.set_fontsize(7.5)
        tab.scale(1, 1.25)
        for (i, j), c in tab.get_celld().items():
            c.set_edgecolor("#d0d7de")
            if i == 0:
                c.set_text_props(weight="bold")
                c.set_facecolor("#f6f8fa")
            elif j in (6, 7):
                c.set_text_props(color=OK if rows[i - 1][j] == "PASS" else BAD, weight="bold")
            if i > 0 and rows[i - 1][6] == "PASS" and rows[i - 1][7] == "FAIL":
                c.set_facecolor("#fff5f5")

        fig.text(0.07, 0.165, "Findings", fontsize=11, weight="bold", color=INK, va="top")
        lines = [f"Baseline passes {nb}/{len(rb)}; the {len(newly)} new failures are introduced by '{mc['profile']}'."]
        lines += diagnose(rc)
        body = "\n\n".join(textwrap.fill(l, 112) for l in lines)
        fig.text(0.07, 0.14, body, color=INK, fontsize=8.5, va="top", linespacing=1.4)
        pdf.savefig(fig)
        plt.close(fig)

        picks = [i for i in ("OV2-MT-L1", "UV1-MT-L1", "OF2-MT-both") if i in bmap]
        if not picks:
            return
        cmap = {r.test.id: r for r in rc}
        fig, axes = plt.subplots(len(picks), 1, figsize=(8.5, 11), squeeze=False)
        fig.suptitle("Same stimulus, two firmware builds: output current at the trip", x=0.07, ha="left",
                     fontsize=13, weight="bold", color=INK)
        for ax, tid in zip(axes[:, 0], picks):
            t = bmap[tid].test
            for r, col, lab, ls in ((bmap[tid], BASE_C, mb["profile"], "-"), (cmap[tid], BAD, mc["profile"], "--")):
                w = r.wave
                tt = w["TIME"] - w["TIME"][0] - 0.5
                ax.plot(tt, np.maximum(w["I1"], w["I2"]), color=col, lw=1.4, ls=ls,
                        label=f"{lab}: {r.clearing_s:.3f} s  {r.verdict}")
            ax.axvspan(0, t.limit_s, color=OK, alpha=0.08)
            ax.axvline(t.limit_s, color=OK, lw=0.8)
            ax.text(t.limit_s, ax.get_ylim()[1] * 0.6, f" limit {t.limit_s:g} s", color=OK, fontsize=7.5, va="top")
            end = max(t.limit_s, bmap[tid].clearing_s, cmap[tid].clearing_s)
            ax.set_xlim(-0.08 * end, 1.25 * end)
            ax.set_ylabel("A rms (max leg)")
            ax.set_title(f"{tid}:  {t.requirement}", loc="left", color=INK, fontsize=9)
            ax.legend(frameon=False, loc="lower left", fontsize=8)
        axes[-1, 0].set_xlabel("time from stimulus (s)")
        fig.tight_layout(rect=(0, 0, 1, 0.96))
        pdf.savefig(fig)
        plt.close(fig)
