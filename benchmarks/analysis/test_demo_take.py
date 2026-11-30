from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

ANALYSIS_DIR = Path(__file__).resolve().parent
if str(ANALYSIS_DIR) not in sys.path:
    sys.path.insert(0, str(ANALYSIS_DIR))

import demo_take  # noqa: E402


def _make_ipc_logs(
    *,
    a_ns: float,
    b_ns: float,
    n_ticks: int = 10000,
    send_period_ns: float = 85_333_333.0,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Create seq and sender logs with known t_send_ns = a_ns + b_ns*k - send_to_tick_delay."""
    n_msgs = 1100
    seqs = np.arange(1, n_msgs + 1, dtype=np.int64)
    # Schedule messages roughly every ~8.533 ticks with deterministic 0-15 ms arrival lag
    target_ticks = np.round((seqs * send_period_ns) / b_ns).astype(np.int64)
    target_ticks = np.clip(target_ticks, 1, n_ticks - 1)
    # Balanced 4-sample symmetric 0.5 ms / 14.5 ms send-to-tick delay (within 0-15 ms, zero linear trend)
    delays_ns = np.where(((seqs - 1) % 4 == 1) | ((seqs - 1) % 4 == 2), 14_500_000.0, 500_000.0)
    t_send_ns = np.round(a_ns + b_ns * target_ticks - delays_ns).astype(np.int64)

    sender_df = pd.DataFrame(
        {
            "seq": seqs,
            "frame_idx": (seqs - 1) % 100,
            "setpoint_pct": np.where(((seqs - 1) % 100) >= 75, 60, 100),
            "release_ns": t_send_ns,
            "t_send_ns": t_send_ns,
            "t_return_ns": t_send_ns + 5_000_000,
            "rtt_us": 5000.0,
            "skipped_after": 0,
            "status": "ok",
        }
    )

    cycles = np.arange(n_ticks, dtype=np.int64)
    applied_seq = np.zeros(n_ticks, dtype=np.int64)
    sp = np.full(n_ticks, 100, dtype=np.int64)
    msg_idx = 0
    cur_seq = 0
    for c in cycles:
        while msg_idx < n_msgs and target_ticks[msg_idx] <= c:
            cur_seq = int(seqs[msg_idx])
            msg_idx += 1
        applied_seq[c] = cur_seq
    seq_df = pd.DataFrame({"cycle": cycles, "applied_seq": applied_seq, "applied_setpoint_pct": sp})
    return seq_df, sender_df


def _write_ab_take(
    take_dir: Path,
    cfg: str,
    *,
    take_num: int,
    origin_ns: int,
    load_offset_s: float,
    misses_after_load: int = 0,
    worst_after_us: float = 400.0,
    n_ticks: int = 10000,
    step_ns: int = 10_000_000,
) -> None:
    board_dir = take_dir / "raw" / "board"
    board_dir.mkdir(parents=True, exist_ok=True)
    cycles = np.arange(n_ticks, dtype=np.int64)
    sched = origin_ns + cycles * step_ns
    lat_ms = np.full(n_ticks, 0.05, dtype=np.float64)  # floor = 0.05 ms -> rel = 0
    if misses_after_load > 0:
        idx_start = int(load_offset_s * 100) + 100
        lat_ms[idx_start : idx_start + misses_after_load] = 0.05 + worst_after_us / 1000.0
    elif worst_after_us > 0:
        idx = int(load_offset_s * 100) + 100
        lat_ms[idx] = 0.05 + worst_after_us / 1000.0

    pd.DataFrame(
        {
            "cycle": cycles,
            "scheduled_ns": sched,
            "actual_wake_ns": sched + (lat_ms * 1e6).astype(np.int64),
            "lateness_ms": lat_ms,
            "is_miss": (lat_ms > 1.0).astype(int),
            "is_starvation": 0,
            "setpoint": 100,
            "nivcsw": 0,
            "minflt": 0,
        }
    ).to_csv(board_dir / f"{cfg}_demo.csv", index=False)

    t_load_ns = int(origin_ns + round(load_offset_s * 1e9))
    (take_dir / "raw" / "take_log.json").write_text(
        json.dumps(
            {
                "take": take_num,
                "config": cfg,
                "date_iso": "2026-11-25T22:00:00",
                "t_load_mono_ns_before": t_load_ns,
                "loadcheck_line": "LOADCHECK OK tier=rboth rx_Bps=6500000 inferences=59",
            }
        ),
        encoding="utf-8",
    )


def _write_c_take(
    take_dir: Path,
    *,
    take_num: int,
    a_ns: float,
    b_ns: float,
    load_offset_s: float,
    c_worst_us: float = 10.0,
    n_ticks: int = 10000,
) -> None:
    act_dir = take_dir / "raw" / "act_tuned"
    act_dir.mkdir(parents=True, exist_ok=True)
    seq_df, sender_df = _make_ipc_logs(a_ns=a_ns, b_ns=b_ns, n_ticks=n_ticks)
    seq_df.to_csv(act_dir / "config_c_ipc_seq_0_act_tuned.csv", index=False)
    sender_df.to_csv(act_dir / "config_c_ipc_sender_0_act_tuned.csv", index=False)

    cycles = np.arange(n_ticks, dtype=np.int64)
    wake = cycles * 1_600_000
    bump_cyc = int(round(c_worst_us * 160.0))
    wake[100] += bump_cyc
    wake[5000] += bump_cyc
    pd.DataFrame({"cycle": cycles, "wake_cyc": wake}).to_csv(act_dir / "C_0_act_tuned.csv", index=False)

    t_load_ns = int(round(a_ns + load_offset_s * 1e9))
    (take_dir / "raw" / "take_log.json").write_text(
        json.dumps(
            {
                "take": take_num,
                "config": "C",
                "date_iso": "2026-11-25T22:10:00",
                "t_load_mono_ns_before": t_load_ns,
                "loadcheck_line": "LOADCHECK OK tier=rboth rx_Bps=6500000 inferences=59",
            }
        ),
        encoding="utf-8",
    )


def test_fit_recovers_clock():
    a_true = 1_000_000_000_000.0
    b_true = 10_000_500.0
    seq_df, sender_df = _make_ipc_logs(a_ns=a_true, b_ns=b_true)
    fit = demo_take.fit_c_clock(seq_df, sender_df)
    assert fit["n"] >= 500
    assert abs(fit["b_ns"] - b_true) < 1.0
    assert abs(fit["a_ns"] - a_true) < 20_000_000.0  # within 20 ms


def test_fit_rejects_bad_slope():
    seq_df, sender_df = _make_ipc_logs(a_ns=1_000_000_000_000.0, b_ns=10_200_000.0)
    with pytest.raises(ValueError, match="b_ns"):
        demo_take.fit_c_clock(seq_df, sender_df)


def test_side_by_side_lanes(tmp_path):
    take_a = tmp_path / "take1_A"
    take_b = tmp_path / "take1_B"
    take_c = tmp_path / "take1_C"

    _write_ab_take(take_a, "A", take_num=1, origin_ns=10_000_000_000, load_offset_s=30.0, misses_after_load=12, worst_after_us=5000.0)
    _write_ab_take(take_b, "B", take_num=1, origin_ns=20_000_000_000, load_offset_s=30.4, misses_after_load=0, worst_after_us=800.0)
    _write_c_take(take_c, take_num=1, a_ns=30_000_000_000.0, b_ns=10_000_500.0, load_offset_s=29.8, c_worst_us=10.0)

    ln_a = demo_take.ab_lane(take_a, "A")
    ln_b = demo_take.ab_lane(take_b, "B")
    ln_c = demo_take.c_lane(take_c)

    assert ln_a.t_load_s == pytest.approx(30.0, abs=0.02)
    assert ln_b.t_load_s == pytest.approx(30.4, abs=0.02)
    assert ln_c.t_load_s == pytest.approx(29.8, abs=0.02)

    df = demo_take.summarize([ln_a, ln_b, ln_c])
    a_no = df[(df["config"] == "A") & (df["phase"] == "no load")].iloc[0]
    a_ul = df[(df["config"] == "A") & (df["phase"] == "under load")].iloc[0]
    b_no = df[(df["config"] == "B") & (df["phase"] == "no load")].iloc[0]
    b_ul = df[(df["config"] == "B") & (df["phase"] == "under load")].iloc[0]
    c_ul = df[(df["config"] == "C") & (df["phase"] == "under load")].iloc[0]

    assert a_no["missed"] == 0 and a_ul["missed"] == 12
    assert b_no["missed"] == 0 and b_ul["missed"] == 0
    assert b_ul["worst_vs_C"] == pytest.approx(round(800.0 / float(c_ul["worst_us"]), 1))

    md = demo_take._build_summary_md([ln_a, ln_b, ln_c], df, "three separate runs", "drive: not available")
    fig, _, _ = demo_take._make_figure([ln_a, ln_b, ln_c])
    footer_texts = [t.get_text() for t in fig.texts]
    import matplotlib.pyplot as plt
    plt.close(fig)
    assert any("Three separate runs" in txt for txt in footer_texts)
    assert "three separate runs" in md


def test_still_png(tmp_path):
    take_a = tmp_path / "take1_A"
    take_b = tmp_path / "take1_B"
    take_c = tmp_path / "take1_C"
    out_dir = tmp_path / "side_by_side"

    _write_ab_take(take_a, "A", take_num=1, origin_ns=10_000_000_000, load_offset_s=30.0, misses_after_load=5, worst_after_us=2500.0)
    _write_ab_take(take_b, "B", take_num=1, origin_ns=20_000_000_000, load_offset_s=30.4, misses_after_load=0, worst_after_us=800.0)
    _write_c_take(take_c, take_num=1, a_ns=30_000_000_000.0, b_ns=10_000_500.0, load_offset_s=29.8)

    rc = demo_take.main(["--a", str(take_a), "--b", str(take_b), "--c", str(take_c), "--out", str(out_dir), "--still", "50"])
    assert rc == 0
    assert (out_dir / "demo_still_50s.png").exists()
    md = (out_dir / "demo_summary.md").read_text(encoding="utf-8")
    assert "drive: not available" in md
    assert str(tmp_path) not in md


def test_refuses_existing_out(tmp_path):
    out_dir = tmp_path / "side_by_side"
    out_dir.mkdir(parents=True)
    (out_dir / "demo_summary.md").write_text("existing\n", encoding="utf-8")
    rc = demo_take.main(
        ["--a", str(tmp_path / "a"), "--b", str(tmp_path / "b"), "--c", str(tmp_path / "c"), "--out", str(out_dir), "--still", "50"]
    )
    assert rc == 1


def test_labels_fit_and_do_not_overlap(tmp_path):
    from matplotlib.transforms import Bbox
    import matplotlib.pyplot as plt

    take_a = tmp_path / "take1_A"
    take_b = tmp_path / "take1_B"
    take_c = tmp_path / "take1_C"

    _write_ab_take(take_a, "A", take_num=1, origin_ns=10_000_000_000, load_offset_s=30.0, misses_after_load=40, worst_after_us=6000.0)
    _write_ab_take(take_b, "B", take_num=1, origin_ns=20_000_000_000, load_offset_s=30.4, misses_after_load=0, worst_after_us=800.0)
    _write_c_take(take_c, take_num=1, a_ns=30_000_000_000.0, b_ns=10_000_500.0, load_offset_s=29.8, c_worst_us=10.0)

    ln_a = demo_take.ab_lane(take_a, "A")
    ln_b = demo_take.ab_lane(take_b, "B")
    ln_c = demo_take.c_lane(take_c)

    fig, draw_at, _ = demo_take._make_figure([ln_a, ln_b, ln_c])
    try:
        draw_at(100.0)
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        w_px = float(fig.get_figwidth() * fig.get_dpi())
        h_px = float(fig.get_figheight() * fig.get_dpi())

        def assert_inside(bbox: Bbox, label: str) -> None:
            assert bbox.x0 >= 0.0 and bbox.x1 <= w_px, f"{label} x out of bounds: {bbox}"
            assert bbox.y0 >= 0.0 and bbox.y1 <= h_px, f"{label} y out of bounds: {bbox}"

        for txt in fig.texts:
            if txt.get_visible() and txt.get_text().strip():
                assert_inside(txt.get_window_extent(renderer=renderer), txt.get_text())

        for cfg, ax in zip(("A", "B", "C"), fig.axes):
            title_txt = None
            c1_txt = None
            c2_txt = None
            for txt in ax.texts:
                if txt.get_visible() and txt.get_text().strip():
                    assert_inside(txt.get_window_extent(renderer=renderer), f"{cfg}:{txt.get_text()}")
                    if txt.get_text() == demo_take.LANE_COLORS[cfg][0]:
                        title_txt = txt
                    elif txt.get_text().startswith("No load:"):
                        c1_txt = txt
                    elif txt.get_text().startswith("Under load:"):
                        c2_txt = txt
            assert title_txt is not None and c1_txt is not None and c2_txt is not None
            b_title = title_txt.get_window_extent(renderer=renderer)
            b_c1 = c1_txt.get_window_extent(renderer=renderer)
            b_c2 = c2_txt.get_window_extent(renderer=renderer)
            assert not Bbox.overlaps(b_title, b_c1), f"{cfg} title overlaps counter 1"
            assert not Bbox.overlaps(b_title, b_c2), f"{cfg} title overlaps counter 2"
    finally:
        plt.close(fig)


def test_figure_is_1920x1080(tmp_path):
    import matplotlib.pyplot as plt

    take_a = tmp_path / "take1_A"
    take_b = tmp_path / "take1_B"
    take_c = tmp_path / "take1_C"
    _write_ab_take(take_a, "A", take_num=1, origin_ns=10_000_000_000, load_offset_s=30.0, misses_after_load=40, worst_after_us=6000.0)
    _write_ab_take(take_b, "B", take_num=1, origin_ns=20_000_000_000, load_offset_s=30.4, misses_after_load=0, worst_after_us=800.0)
    _write_c_take(take_c, take_num=1, a_ns=30_000_000_000.0, b_ns=10_000_500.0, load_offset_s=29.8, c_worst_us=10.0)
    lanes = [demo_take.ab_lane(take_a, "A"), demo_take.ab_lane(take_b, "B"), demo_take.c_lane(take_c)]

    fig, _, _ = demo_take._make_figure(lanes)
    try:
        assert round(fig.get_figwidth() * fig.get_dpi()) == 1920
        assert round(fig.get_figheight() * fig.get_dpi()) == 1080
    finally:
        plt.close(fig)


def test_load_strip_and_cnn_label(tmp_path):
    from matplotlib.transforms import Bbox
    import matplotlib.pyplot as plt

    take_a = tmp_path / "take1_A"
    take_b = tmp_path / "take1_B"
    take_c = tmp_path / "take1_C"
    _write_ab_take(take_a, "A", take_num=1, origin_ns=10_000_000_000, load_offset_s=30.0, misses_after_load=40, worst_after_us=6000.0)
    _write_ab_take(take_b, "B", take_num=1, origin_ns=20_000_000_000, load_offset_s=30.4, misses_after_load=0, worst_after_us=800.0)
    _write_c_take(take_c, take_num=1, a_ns=30_000_000_000.0, b_ns=10_000_500.0, load_offset_s=29.8, c_worst_us=10.0)
    lanes = [demo_take.ab_lane(take_a, "A"), demo_take.ab_lane(take_b, "B"), demo_take.c_lane(take_c)]
    for ln in lanes:
        ln.t_cnn_s = ln.t_load_s + 2.7  # as in the real takes (first inference ≈ 2–3 s after load-ON)

    fig, draw_at, _ = demo_take._make_figure(lanes)
    try:
        draw_at(100.0)
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        w_px = fig.get_figwidth() * fig.get_dpi()
        h_px = fig.get_figheight() * fig.get_dpi()
        for cfg, ax in zip(("A", "B", "C"), fig.axes):
            texts = {t.get_text(): t for t in ax.texts if t.get_visible() and t.get_text().strip()}
            cnn = texts["CNN running"]
            b_cnn = cnn.get_window_extent(renderer=renderer)
            assert b_cnn.x0 >= 0 and b_cnn.x1 <= w_px and b_cnn.y1 <= h_px, f"{cfg} CNN label out of figure"
            # above the lane, so it can't cover any dot
            assert b_cnn.y0 >= ax.get_window_extent(renderer=renderer).y1 - 0.5, f"{cfg} CNN label not above the lane"
            others = [t for name, t in texts.items() if name == demo_take.LANE_COLORS[cfg][0] or name.startswith(("No load:", "Under load:"))]
            assert len(others) == 3
            for t in others:
                assert not Bbox.overlaps(b_cnn, t.get_window_extent(renderer=renderer)), f"{cfg} CNN label overlaps {t.get_text()!r}"
            # solid strip: visible, at the top of the lane, under the dots
            strips = [p for p in ax.patches if p.get_visible() and p.get_alpha() == 1.0]
            assert len(strips) == 1, f"{cfg}: expected one solid strip"
            x, y = strips[0].get_xy()
            assert abs(y - (1.0 - demo_take.STRIP_H)) < 1e-9 and abs(strips[0].get_height() - demo_take.STRIP_H) < 1e-9
            assert abs(x - lanes[["A", "B", "C"].index(cfg)].t_load_s) < 1e-9
            assert strips[0].get_zorder() < min(c.get_zorder() for c in ax.collections)
    finally:
        plt.close(fig)


def test_footer_names_every_recording_date(tmp_path):
    import matplotlib.pyplot as plt

    take_a = tmp_path / "take1_A"
    take_b = tmp_path / "take1_B"
    take_c = tmp_path / "take2_C"
    _write_ab_take(take_a, "A", take_num=1, origin_ns=10_000_000_000, load_offset_s=30.0, misses_after_load=40, worst_after_us=6000.0)
    _write_ab_take(take_b, "B", take_num=1, origin_ns=20_000_000_000, load_offset_s=30.4, misses_after_load=0, worst_after_us=800.0)
    _write_c_take(take_c, take_num=2, a_ns=30_000_000_000.0, b_ns=10_000_500.0, load_offset_s=29.8, c_worst_us=10.0)
    lanes = [demo_take.ab_lane(take_a, "A"), demo_take.ab_lane(take_b, "B"), demo_take.c_lane(take_c)]

    def footer() -> str:
        fig, _, _ = demo_take._make_figure(lanes)
        try:
            return next(t.get_text() for t in fig.texts if t.get_text().startswith("Three separate runs"))
        finally:
            plt.close(fig)

    # same day for all three: the original sentence
    for ln in lanes:
        ln.take_log["date_iso"] = "2026-11-27T15:00:00"
    assert footer().startswith("Three separate runs on our Arduino UNO Q, recorded 2026-11-27, one after the other with the same load.\n")

    # C on another day (as with take C2): every date named, no "one after the other"
    lanes[2].take_log["date_iso"] = "2026-11-29T23:56:01"
    first = footer().split("\n")[0]
    assert first == "Three separate runs on our Arduino UNO Q with the same load, recorded 2026-11-27 (A, B) and 2026-11-29 (C)."

    # three different days
    lanes[1].take_log["date_iso"] = "2026-11-28T10:00:00"
    assert footer().split("\n")[0].endswith("recorded 2026-11-27 (A), 2026-11-28 (B) and 2026-11-29 (C).")


def test_deadline_label_left_of_load_on(tmp_path):
    import matplotlib.pyplot as plt

    take_a = tmp_path / "take1_A"
    take_b = tmp_path / "take1_B"
    take_c = tmp_path / "take1_C"
    _write_ab_take(take_a, "A", take_num=1, origin_ns=10_000_000_000, load_offset_s=30.0, misses_after_load=40, worst_after_us=6000.0)
    _write_ab_take(take_b, "B", take_num=1, origin_ns=20_000_000_000, load_offset_s=30.4, misses_after_load=0, worst_after_us=800.0)
    _write_c_take(take_c, take_num=1, a_ns=30_000_000_000.0, b_ns=10_000_500.0, load_offset_s=29.8, c_worst_us=10.0)
    lanes = [demo_take.ab_lane(take_a, "A"), demo_take.ab_lane(take_b, "B"), demo_take.c_lane(take_c)]

    fig, draw_at, _ = demo_take._make_figure(lanes)
    try:
        draw_at(100.0)
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        t_load_min = min(ln.t_load_s for ln in lanes)
        for cfg, ax in zip(("A", "B", "C"), fig.axes):
            labels = [t for t in ax.texts if t.get_text() == "1 ms deadline"]
            assert len(labels) == 1, f"{cfg}: expected one deadline label"
            b = labels[0].get_window_extent(renderer=renderer)
            ax_box = ax.get_window_extent(renderer=renderer)
            x_load_px = ax.transData.transform((t_load_min, demo_take.DEADLINE_US))[0]
            # inside the lane, and entirely in the no-load part, so it can't cover a tick under load
            assert b.x0 >= ax_box.x0 and b.y1 <= ax_box.y1, f"{cfg} deadline label outside the lane"
            assert b.x1 < x_load_px, f"{cfg} deadline label reaches the load-on part"
    finally:
        plt.close(fig)
