#!/usr/bin/env python3
"""Render the M3 demo plot (three separate takes, one lane each) and write summary stats."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import sys

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze_drive import analyze_run  # noqa: E402
from analyze_latency import load_run  # noqa: E402

DEADLINE_US = 1000.0
FLOOR_US = 0.5
Y_MIN_US = 0.4
Y_MAX_US = 30000.0

BG = "#14213D"
INK = "#F7F6F2"
MUTED = "#9AA5BA"
GRID = "#2A3A5C"
LOAD_COLOR = "#F5B841"
STRIP_H = 0.07  # height of the solid load strip, as a fraction of the lane height
MISSED_COLOR = "#FF4D4F"

LANE_COLORS = {
    "A": ("A · Linux, default scheduler", "#3987e5"),
    "B": ("B · Linux, real-time priority", "#B07CFF"),
    "C": ("C · real-time MCU (Zephyr)", "#1fc48a"),
}


@dataclass
class Lane:
    config: str
    take: str
    t_s: np.ndarray
    lat_us: np.ndarray
    origin_ns: float
    t_load_s: float
    t_cnn_s: float
    clock_fit: dict | None = None
    take_log: dict | None = None


def _fmt_us(v: float) -> str:
    return f"{v / 1000.0:.2f} ms" if v >= 1000.0 else f"{v:.1f} µs"


def fit_c_clock(seq_df: pd.DataFrame, sender_df: pd.DataFrame) -> dict[str, float | int]:
    """Fit sender CLOCK_MONOTONIC t_send_ns = b_ns * cycle + a_ns via first applied cycle per ok seq."""
    if seq_df.empty or sender_df.empty:
        raise ValueError("fit_c_clock: seq or sender log is empty (n=0 < 500)")

    first_cycle: dict[int, int] = {}
    for _, row in seq_df.sort_values("cycle").iterrows():
        s_val = int(row["applied_seq"])
        c_val = int(row["cycle"])
        if s_val not in first_cycle:
            first_cycle[s_val] = c_val

    ks: list[int] = []
    ts: list[float] = []
    for _, row in sender_df.iterrows():
        if str(row.get("status", "")).strip() != "ok":
            continue
        seq_id = int(row["seq"])
        k = first_cycle.get(seq_id)
        if k is None or k == 0:
            continue
        ks.append(k)
        ts.append(float(row["t_send_ns"]))

    n = len(ks)
    if n < 500:
        raise ValueError(f"fit_c_clock: too few matched samples (n={n} < 500)")

    k_arr = np.asarray(ks, dtype=np.float64)
    t_arr = np.asarray(ts, dtype=np.float64)
    b_ns, a_ns = np.polyfit(k_arr, t_arr, 1)
    b_ns = float(b_ns)
    a_ns = float(a_ns)

    if not (9_990_000.0 <= b_ns <= 10_010_000.0):
        raise ValueError(f"fit_c_clock: fitted period b_ns={b_ns:.1f} outside 9,990,000–10,010,000")

    resid = np.abs(t_arr - (b_ns * k_arr + a_ns))
    max_resid_ns = float(np.max(resid))
    if max_resid_ns > 50_000_000.0:
        raise ValueError(f"fit_c_clock: max_resid_ns={max_resid_ns:.0f} > 50,000,000 ns")

    return {"a_ns": a_ns, "b_ns": b_ns, "n": int(n), "max_resid_ns": max_resid_ns}


def _read_take_log(take_dir: Path) -> dict:
    log_path = take_dir / "raw" / "take_log.json"
    if not log_path.exists():
        raise FileNotFoundError(f"Missing take_log.json in {take_dir / 'raw'}")
    return json.loads(log_path.read_text(encoding="utf-8"))


def _read_t_cnn_s(take_dir: Path, log: dict, origin_ns: float) -> float:
    load_dir = take_dir / "raw" / "board" / "load"
    candidates = [
        load_dir / f"analytics_demo_take{log.get('take', '')}_{log.get('config', '')}.csv",
        load_dir / f"analytics_demo_{take_dir.name}.csv",
    ]
    analytics_path = next((p for p in candidates if p.exists()), None)
    if analytics_path is None and load_dir.exists():
        analytics_path = next(iter(sorted(load_dir.glob("analytics_*.csv"))), None)
    if analytics_path is None:
        return float("nan")
    try:
        df = pd.read_csv(analytics_path)
    except Exception:
        return float("nan")
    if df.empty or "t_mono_ns" not in df.columns:
        return float("nan")
    ts = pd.to_numeric(df["t_mono_ns"], errors="coerce").dropna()
    if ts.empty:
        return float("nan")
    return float((float(ts.iloc[0]) - origin_ns) / 1e9)


def c_lane(take_dir: Path) -> Lane:
    """Build aligned C lane from take_log.json, act_tuned IPC logs, and C_0_act_tuned.csv."""
    log = _read_take_log(take_dir)
    act_dir = take_dir / "raw" / "act_tuned"
    seq_df = pd.read_csv(act_dir / "config_c_ipc_seq_0_act_tuned.csv", comment="#")
    sender_df = pd.read_csv(act_dir / "config_c_ipc_sender_0_act_tuned.csv", comment="#")
    fit = fit_c_clock(seq_df, sender_df)

    run = load_run(act_dir / "C_0_act_tuned.csv", clock_hz=160e6, period_mode="fit")
    lat_us = np.asarray(run.lateness_us, dtype=np.float64)
    k = np.arange(lat_us.size, dtype=np.float64)
    t_s = float(fit["b_ns"]) * k / 1e9
    origin_ns = float(fit["a_ns"])

    t_load_s = (float(log["t_load_mono_ns_before"]) - origin_ns) / 1e9
    if not (10.0 <= t_load_s <= 90.0):
        raise ValueError(f"c_lane: t_load_s={t_load_s:.3f} outside 10–90 s")

    t_cnn_s = _read_t_cnn_s(take_dir, log, origin_ns)
    return Lane(
        config="C",
        take=take_dir.name,
        t_s=t_s,
        lat_us=lat_us,
        origin_ns=origin_ns,
        t_load_s=t_load_s,
        t_cnn_s=t_cnn_s,
        clock_fit=fit,
        take_log=log,
    )


def ab_lane(take_dir: Path, cfg: str) -> Lane:
    """Build aligned A or B lane from take_log.json and <cfg>_demo.csv."""
    log = _read_take_log(take_dir)
    csv_path = take_dir / "raw" / "board" / f"{cfg}_demo.csv"
    df = pd.read_csv(csv_path, comment="#", skipinitialspace=True)
    if df.empty:
        raise ValueError(f"{cfg}: empty {csv_path}")

    sched = pd.to_numeric(df["scheduled_ns"], errors="coerce").to_numpy(dtype=np.float64)
    lat_ms = pd.to_numeric(df["lateness_ms"], errors="coerce").to_numpy(dtype=np.float64)

    sched_k = sched[:10000]
    lat_k = lat_ms[:10000]
    origin = float(sched_k[0])

    t_s = (sched_k - origin) / 1e9
    lat_raw_us = lat_k * 1000.0
    lat_us = lat_raw_us - float(np.min(lat_raw_us))

    t_load_s = (float(log["t_load_mono_ns_before"]) - origin) / 1e9
    if not (10.0 <= t_load_s <= 90.0):
        raise ValueError(f"{cfg}: t_load_s={t_load_s:.3f} outside 10–90 s")

    t_cnn_s = _read_t_cnn_s(take_dir, log, origin)
    return Lane(
        config=cfg,
        take=take_dir.name,
        t_s=t_s,
        lat_us=lat_us,
        origin_ns=origin,
        t_load_s=t_load_s,
        t_cnn_s=t_cnn_s,
        clock_fit=None,
        take_log=log,
    )


def summarize(lanes: list[Lane]) -> pd.DataFrame:
    """Summarize each lane split into no-load and under-load phases."""
    phase_worsts: dict[tuple[str, str], float] = {}
    raw_rows: list[dict] = []

    for lane in lanes:
        for phase, mask in (
            ("no load", lane.t_s < lane.t_load_s),
            ("under load", lane.t_s >= lane.t_load_s),
        ):
            vals = lane.lat_us[mask]
            ticks = int(vals.size)
            worst_us = float(np.max(vals)) if ticks > 0 else float("nan")
            missed = int(np.sum(vals > DEADLINE_US)) if ticks > 0 else 0
            missed_pct = (100.0 * missed / ticks) if ticks > 0 else float("nan")
            phase_worsts[(lane.config, phase)] = worst_us
            raw_rows.append(
                {
                    "config": lane.config,
                    "take": lane.take,
                    "phase": phase,
                    "ticks": ticks,
                    "worst_us": worst_us,
                    "missed": missed,
                    "missed_pct": missed_pct,
                }
            )

    for r in raw_rows:
        c_worst = phase_worsts.get(("C", r["phase"]), float("nan"))
        if r["config"] == "C":
            r["worst_vs_C"] = 1.0
        elif np.isfinite(r["worst_us"]) and np.isfinite(c_worst) and c_worst > 0:
            r["worst_vs_C"] = round(float(r["worst_us"]) / float(c_worst), 1)
        else:
            r["worst_vs_C"] = float("nan")

    cols = ["config", "take", "phase", "ticks", "worst_us", "missed", "missed_pct", "worst_vs_C"]
    return pd.DataFrame(raw_rows, columns=cols)


def _drive_status(c_dir: Path) -> str:
    log = _read_take_log(c_dir)
    rep = int(log.get("take", 1))
    try:
        res = analyze_run(c_dir / "raw" / "act_tuned", tier="demo", rep=rep, tag="0_act_tuned")
        return f"speed commands: {int(res['writes'])} sent, {int(res['lost'])} lost, {int(res['wrong'])} wrong"
    except FileNotFoundError as exc:
        return f"drive: not available (missing {Path(exc.filename).name if exc.filename else 'file'})"
    except Exception as exc:
        return f"drive: not available ({type(exc).__name__})"


def _build_summary_md(
    lanes: list[Lane],
    sum_df: pd.DataFrame,
    mode_label: str,
    drive_line: str,
) -> str:
    takes_str = ", ".join(f"{ln.config}={ln.take}" for ln in lanes)
    lines = [
        "# M3 Demo Take Summary",
        "",
        f"- **Mode:** {mode_label}",
        f"- **Takes used:** {takes_str}",
        "",
        "## Summary Table",
        "",
        "| config | take | phase | ticks | worst_us | missed | missed_pct | worst_vs_C |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for _, r in sum_df.iterrows():
        lines.append(
            f"| {r['config']} | {r['take']} | {r['phase']} | {int(r['ticks'])} | "
            f"{float(r['worst_us']):.1f} | {int(r['missed'])} | {float(r['missed_pct']):.2f} | "
            f"{float(r['worst_vs_C']):.1f} |"
        )

    under_a = sum_df[(sum_df["config"] == "A") & (sum_df["phase"] == "under load")].iloc[0]
    under_b = sum_df[(sum_df["config"] == "B") & (sum_df["phase"] == "under load")].iloc[0]
    c_lane_obj = next(ln for ln in lanes if ln.config == "C")
    fit = c_lane_obj.clock_fit or {}

    lines.extend(
        [
            "",
            f"- **Drive check:** {drive_line}",
            f"- **Under load, worst tick:** A = {float(under_a['worst_vs_C']):.1f}× C, "
            f"B = {float(under_b['worst_vs_C']):.1f}× C",
            f"- **C clock fit:** n={fit.get('n', 0)}, b_ns={fit.get('b_ns', 0.0):.2f}, "
            f"max_resid_ns={fit.get('max_resid_ns', 0.0):.0f}",
            "",
            "## Take Timing Details",
            "",
        ]
    )
    for ln in lanes:
        lg = ln.take_log or {}
        cnn_s = f"{ln.t_cnn_s:.2f} s" if np.isfinite(ln.t_cnn_s) else "n/a"
        lines.append(
            f"- **{ln.config} ({ln.take}):** t_load_s={ln.t_load_s:.2f} s, "
            f"t_cnn_s={cnn_s}, loadcheck=`{lg.get('loadcheck_line', '')}`"
        )

    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- Lateness definitions match the paper (`L_rel`): A and B are `lateness_ms * 1000` minus each lane's "
            "window minimum; C is `analyze_latency.load_run(..., clock_hz=160e6, period_mode='fit')`.",
            "- Missed threshold: lateness > 1 ms (`1,000 µs`).",
            "- Config B ran with `SCHED_FIFO` priority 90 + `mlockall`, not pinned.",
            "- These are M3 demo takes, not paper results.",
            "",
        ]
    )
    return "\n".join(lines)


def _recorded_sentence(lanes: list[Lane]) -> str:
    """First footer sentence, with the recording date of every lane (the takes may come from different days)."""
    by_date: dict[str, list[str]] = {}
    for ln in lanes:
        d = str((ln.take_log or {}).get("date_iso", ""))[:10] or "unknown date"
        by_date.setdefault(d, []).append(ln.config)
    if len(by_date) == 1:
        return f"Three separate runs on our Arduino UNO Q, recorded {next(iter(by_date))}, one after the other with the same load."
    parts = [f"{d} ({', '.join(cfgs)})" for d, cfgs in by_date.items()]
    return f"Three separate runs on our Arduino UNO Q with the same load, recorded {', '.join(parts[:-1])} and {parts[-1]}."


def _make_figure(lanes: list[Lane]):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.size": 17,
            "text.color": INK,
            "axes.labelcolor": INK,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "axes.edgecolor": GRID,
            "figure.facecolor": BG,
        }
    )

    t_end = max(float(ln.t_s[-1]) for ln in lanes)
    x_max = float(math.ceil(t_end))

    fig = plt.figure(figsize=(19.2, 10.8), dpi=100, facecolor=BG)  # 1920 x 1080: shown full screen (D15)
    title_txt = "Same board, same load: two Linux loops vs the MCU loop"
    fig.text(0.08, 0.945, title_txt, fontsize=26, weight="bold", color=INK)
    fig.text(
        0.08,
        0.905,
        "Each dot is one 10 ms tick. Higher = later (each grid line is 10× later).\n"
        "A red dot missed the 1 ms deadline.",
        fontsize=17,
        color=MUTED,
        va="top",
    )

    footer_txt = (
        f"{_recorded_sentence(lanes)}\n"
        "Drawn from the runs' logs at real speed · each lane starts at its loop's first tick · "
        "lateness relative to each loop's best tick."
    )
    fig.text(0.08, 0.012, footer_txt, va="bottom", fontsize=12, color=MUTED, linespacing=1.4)

    axes = fig.subplots(3, 1, sharex=True, gridspec_kw={"hspace": 0.45})
    fig.subplots_adjust(left=0.10, right=0.96, top=0.80, bottom=0.13)
    label_bbox = dict(facecolor=BG, edgecolor="none", alpha=0.85, pad=2)

    lane_artists: list[dict] = []
    for idx, (ax, ln) in enumerate(zip(axes, lanes)):
        lane_label, lane_color = LANE_COLORS[ln.config]
        ax.set_facecolor(BG)
        ax.set_yscale("log")
        ax.set_ylim(Y_MIN_US, Y_MAX_US)
        ax.set_xlim(0.0, x_max)
        ax.set_yticks([1, 10, 100, 1000, 10000])
        ax.set_yticklabels(["1 µs", "10 µs", "100 µs", "1 ms", "10 ms"], fontsize=17)
        ax.grid(True, axis="y", color=GRID, lw=0.8, zorder=1)
        ax.tick_params(axis="both", labelsize=17)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)

        ax.axhline(DEADLINE_US, color=INK, alpha=0.9, lw=2, ls="--", zorder=2)
        # Left end, in the no-load part of the lane: at the right end the label covered late ticks (96-100 s).
        ax.text(
            x_max * 0.01,
            DEADLINE_US * 1.15,
            "1 ms deadline",
            fontsize=16,
            color=INK,
            ha="left",
            va="bottom",
            bbox=label_bbox,
            zorder=5,
        )
        ax.set_ylabel("How late", fontsize=17, color=INK)
        if idx == 2:
            ax.set_xlabel("Time since the loop started (s)", fontsize=17, color=INK)

        ax.annotate(
            lane_label,
            xy=(0, 1),
            xycoords="axes fraction",
            xytext=(0, 4),
            textcoords="offset points",
            ha="left",
            va="bottom",
            fontsize=20,
            weight="bold",
            color=lane_color,
            zorder=6,
        )

        # Load band (rectangle updated per frame) and lines
        load_patch = ax.axvspan(ln.t_load_s, ln.t_load_s, color=LOAD_COLOR, alpha=0.18, zorder=1)
        load_patch.set_visible(False)
        # Solid strip along the top of the lane: the 18 % band alone reads grey on the dark background (D15).
        # Below the dots (zorder 3-4), so a very late tick is never hidden.
        load_strip = ax.axvspan(
            ln.t_load_s, ln.t_load_s, ymin=1.0 - STRIP_H, ymax=1.0, color=LOAD_COLOR, alpha=1.0, lw=0, zorder=2
        )
        load_strip.set_visible(False)
        load_line = ax.axvline(ln.t_load_s, color=LOAD_COLOR, lw=2, zorder=4)
        load_line.set_visible(False)

        no_load_txt = None
        load_on_txt = None
        if idx == 0:
            no_load_txt = ax.text(
                ln.t_load_s - 0.8,
                0.06,
                "no load",
                transform=ax.get_xaxis_transform(),
                fontsize=16,
                color=MUTED,
                ha="right",
                va="bottom",
                bbox=label_bbox,
                zorder=5,
            )
            load_on_txt = ax.text(
                ln.t_load_s + 0.8,
                0.06,
                "LOAD ON: network traffic + CNN",
                transform=ax.get_xaxis_transform(),
                fontsize=18,
                weight="bold",
                color=LOAD_COLOR,
                ha="left",
                va="bottom",
                bbox=label_bbox,
                zorder=6,
            )
            load_on_txt.set_visible(False)

        cnn_line = None
        cnn_txt = None
        if np.isfinite(ln.t_cnn_s):
            cnn_line = ax.axvline(ln.t_cnn_s, color=LOAD_COLOR, lw=1, ls=":", zorder=4)
            # Above the lane, at the top end of the dotted line (between lane title and counters), not on the dots.
            cnn_txt = ax.annotate(
                "CNN running",
                xy=(ln.t_cnn_s, 1.0),
                xycoords=ax.get_xaxis_transform(),
                xytext=(3, 4),
                textcoords="offset points",
                fontsize=14,
                color=LOAD_COLOR,
                ha="left",
                va="bottom",
                zorder=6,
            )
            cnn_line.set_visible(False)
            cnn_txt.set_visible(False)

        cursor_line = ax.axvline(0.0, color=INK, alpha=0.4, lw=1, zorder=5)

        sc_ok = ax.scatter([], [], s=10, color=lane_color, alpha=0.8, linewidths=0, zorder=3)
        sc_miss = ax.scatter([], [], s=40, color=MISSED_COLOR, alpha=1.0, linewidths=0, zorder=4)

        cnt_line1 = ax.annotate(
            "",
            xy=(1, 1),
            xycoords="axes fraction",
            xytext=(0, 26),
            textcoords="offset points",
            ha="right",
            va="bottom",
            fontsize=16,
            color=INK,
            zorder=6,
        )
        cnt_line2 = ax.annotate(
            "",
            xy=(1, 1),
            xycoords="axes fraction",
            xytext=(0, 4),
            textcoords="offset points",
            ha="right",
            va="bottom",
            fontsize=16,
            color=INK,
            zorder=6,
        )

        lane_artists.append(
            {
                "lane": ln,
                "y_draw": np.maximum(ln.lat_us, FLOOR_US),
                "is_miss": ln.lat_us > DEADLINE_US,
                "sc_ok": sc_ok,
                "sc_miss": sc_miss,
                "load_patch": load_patch,
                "load_strip": load_strip,
                "load_line": load_line,
                "load_on_txt": load_on_txt,
                "cnn_line": cnn_line,
                "cnn_txt": cnn_txt,
                "cursor_line": cursor_line,
                "cnt_line1": cnt_line1,
                "cnt_line2": cnt_line2,
                "no_load_txt": no_load_txt,
            }
        )

    def draw_at(t_now: float):
        for st in lane_artists:
            ln: Lane = st["lane"]
            mask = ln.t_s <= t_now
            if np.any(mask):
                t_vis = ln.t_s[mask]
                y_vis = st["y_draw"][mask]
                m_vis = st["is_miss"][mask]
                ok_pts = np.column_stack([t_vis[~m_vis], y_vis[~m_vis]]) if np.any(~m_vis) else np.empty((0, 2))
                miss_pts = np.column_stack([t_vis[m_vis], y_vis[m_vis]]) if np.any(m_vis) else np.empty((0, 2))
            else:
                ok_pts = np.empty((0, 2))
                miss_pts = np.empty((0, 2))

            st["sc_ok"].set_offsets(ok_pts)
            st["sc_miss"].set_offsets(miss_pts)
            st["cursor_line"].set_xdata([min(t_now, x_max), min(t_now, x_max)])

            # Load markers
            if t_now >= ln.t_load_s:
                x0 = ln.t_load_s
                x1 = min(t_now, float(ln.t_s[-1]))
                st["load_line"].set_visible(True)
                st["load_patch"].set_visible(True)
                st["load_patch"].set_bounds(x0, 0.0, max(0.0, x1 - x0), 1.0)
                st["load_strip"].set_visible(True)
                st["load_strip"].set_bounds(x0, 1.0 - STRIP_H, max(0.0, x1 - x0), STRIP_H)
                if st["load_on_txt"] is not None:
                    st["load_on_txt"].set_visible(True)
            else:
                st["load_line"].set_visible(False)
                st["load_patch"].set_visible(False)
                st["load_strip"].set_visible(False)
                if st["load_on_txt"] is not None:
                    st["load_on_txt"].set_visible(False)

            if st["cnn_line"] is not None:
                vis_cnn = t_now >= ln.t_cnn_s
                st["cnn_line"].set_visible(vis_cnn)
                st["cnn_txt"].set_visible(vis_cnn)

            # Counters
            nl_mask = mask & (ln.t_s < ln.t_load_s)
            if np.any(nl_mask):
                nl_vals = ln.lat_us[nl_mask]
                nl_worst = _fmt_us(float(np.max(nl_vals)))
                nl_miss = int(np.sum(nl_vals > DEADLINE_US))
                st["cnt_line1"].set_text(f"No load: worst {nl_worst} · missed {nl_miss}")
                st["cnt_line1"].set_color(MISSED_COLOR if nl_miss > 0 else INK)
            else:
                st["cnt_line1"].set_text("No load: worst — · missed 0")
                st["cnt_line1"].set_color(INK)

            if t_now >= ln.t_load_s:
                ul_mask = mask & (ln.t_s >= ln.t_load_s)
                if np.any(ul_mask):
                    ul_vals = ln.lat_us[ul_mask]
                    ul_worst = _fmt_us(float(np.max(ul_vals)))
                    ul_miss = int(np.sum(ul_vals > DEADLINE_US))
                    st["cnt_line2"].set_text(f"Under load: worst {ul_worst} · missed {ul_miss}")
                    st["cnt_line2"].set_color(MISSED_COLOR if ul_miss > 0 else INK)
                else:
                    st["cnt_line2"].set_text("Under load: worst — · missed 0")
                    st["cnt_line2"].set_color(INK)
            else:
                st["cnt_line2"].set_text("")

    return fig, draw_at, t_end


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--a", type=Path, required=True)
    parser.add_argument("--b", type=Path, required=True)
    parser.add_argument("--c", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--still", type=float, default=None)
    parser.add_argument("--fps", type=int, default=30)
    args = parser.parse_args(argv)

    a_dir, b_dir, c_dir, out_dir = args.a, args.b, args.c, args.out

    if (out_dir / "demo_summary.md").exists():
        print(f"Refusing: {out_dir / 'demo_summary.md'} already exists.")
        return 1

    ln_c = c_lane(c_dir)
    ln_a = ab_lane(a_dir, "A")
    ln_b = ab_lane(b_dir, "B")

    lanes = [ln_a, ln_b, ln_c]
    sum_df = summarize(lanes)
    drive_line = _drive_status(c_dir)
    mode_label = "three separate runs"
    md_text = _build_summary_md(lanes, sum_df, mode_label, drive_line)

    out_dir.mkdir(parents=True, exist_ok=True)
    sum_csv = out_dir / "demo_summary.csv"
    sum_md = out_dir / "demo_summary.md"
    sum_df.to_csv(sum_csv, index=False, float_format="%.4f")
    sum_md.write_text(md_text, encoding="utf-8")

    fig, draw_at, t_end = _make_figure(lanes)
    if args.still is not None:
        draw_at(float(args.still))
        still_tag = f"{args.still:g}"
        still_path = out_dir / f"demo_still_{still_tag}s.png"
        fig.savefig(still_path, dpi=100, facecolor=BG)
        print(f"Wrote {still_path}")
    else:
        from matplotlib.animation import FFMpegWriter, FuncAnimation

        total_frames = int(math.ceil(t_end * args.fps)) + 3 * args.fps
        anim = FuncAnimation(fig, lambda i: draw_at(i / args.fps), frames=total_frames, blit=False)
        mp4_path = out_dir / "demo_plot.mp4"
        anim.save(
            mp4_path,
            writer=FFMpegWriter(fps=args.fps, bitrate=6000, extra_args=["-pix_fmt", "yuv420p"]),
        )
        draw_at(t_end)
        tl_path = out_dir / "demo_timeline.png"
        fig.savefig(tl_path, dpi=100, facecolor=BG)
        print(f"Wrote {mp4_path}")
        print(f"Wrote {tl_path}")

    import matplotlib.pyplot as plt
    plt.close(fig)
    print(f"Wrote {sum_csv}")
    print(f"Wrote {sum_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
