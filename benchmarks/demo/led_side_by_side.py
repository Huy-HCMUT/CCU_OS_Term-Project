"""M3 demo: board 3's LED (camera) side by side with what the controller decides.

Left half (960 x 1080): the phone video of take C2, left part of the frame at native resolution
(board 3, its LED3 shows the speed command it receives: green = 100 %, red = 60 %).
Right half (960 x 1080): a timeline of the same clip (x = seconds since the clip started, the same clock as
the 't = ' label on the camera half), drawn up to 'now' with a cursor: each replayed vibration window's fault
peak strength against the rule's 0.15 line, and below it the speed command board 3 received.

Synchronisation (no hand-set offsets): the LED's red onsets are found in the video, the drive board's
red onsets (commands 100 % -> 60 %) are read from its log, and camera time = a + b * tick is fitted
through the pairs. The fit's residuals are printed and must stay within 2 video frames.

Everything shown comes from the take's raw logs and data/processed/cwru_test_frames.bin:
  config_c_ipc_seq_0_act_tuned.csv    tick -> applied seq
  config_c_ipc_sender_0_act_tuned.csv seq  -> frame_idx, setpoint
  config_c_drive_0_act_tuned.csv      what board 3 received (high time per change)
  analytics.peak_of_frame / setpoint_for_frame (the DUT's own rule code)

Usage (from the repository root, ffmpeg on PATH):
  python benchmarks/demo/led_side_by_side.py --take results/demo/take2_C --out results/demo/led_video
  python benchmarks/demo/led_side_by_side.py --take results/demo/take2_C --out <dir> --still 2.5
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "benchmarks" / "config_c_act_tuned" / "python"))
sys.path.insert(0, str(REPO / "benchmarks" / "analysis"))
from analytics import load_frames, peak_of_frame, setpoint_for_frame  # noqa: E402
import demo_take  # noqa: E402

FPS = 30
W, H = 1920, 1080
HALF = 960
SPLIT_CYC = 204_800  # 1.28 ms at 160 MHz: below = 60 %, above = 100 % (same split as drive_emu_led)
THRESHOLD = 0.15  # analytics.setpoint_for_frame: peak strength above this (at a fault frequency) -> 60 %

BG, INK, MUTED, GRID = demo_take.BG, demo_take.INK, demo_take.MUTED, demo_take.GRID
LOAD_COLOR = demo_take.LOAD_COLOR
TRACE_S = 10.0  # seconds of history shown in the scrolling command trace
PAD_S = 1.0  # camera seconds kept before the loop's first tick and after its last
GREEN, RED = "#35D07F", "#FF4D4F"
# Order of the 100 replayed windows: 25 per class (data/download_and_slice_cwru.py, "first 25 windows of each class").
CLASSES = [
    ("Normal bearing", "#8FA3BF"),
    ("Inner-race fault", "#4AA8FF"),
    ("Ball fault", "#C792EA"),
    ("Outer-race fault", "#F5B841"),
]


def _ffmpeg_frames(video: Path, vf: str, w: int, h: int, ss: float | None = None, to: float | None = None):
    cmd = ["ffmpeg", "-v", "error"]
    if ss is not None:
        cmd += ["-ss", f"{ss:.3f}"]
    if to is not None:
        cmd += ["-to", f"{to:.3f}"]
    cmd += ["-i", str(video), "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = w * h * 3
    try:
        while True:
            buf = proc.stdout.read(n)
            if len(buf) < n:
                break
            yield np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 3)
    finally:
        proc.stdout.close()
        proc.wait()


def camera_red_onsets(video: Path, led_x: int, led_y: int, gap_s: float = 3.0) -> list[float]:
    """Times (s) of LED red onsets: red = mean R > mean G over the brightest 10 % of a 28 x 28 px patch."""
    half = 14
    red = []
    for fr in _ffmpeg_frames(video, f"crop={2 * half}:{2 * half}:{led_x - half}:{led_y - half}", 2 * half, 2 * half):
        px = fr.reshape(-1, 3).astype(float)
        lum = px.sum(axis=1)
        top = px[lum >= np.percentile(lum, 90)]
        red.append(top[:, 0].mean() > top[:, 1].mean())
    onsets, last_red = [], -1e9
    for i, r in enumerate(red):
        t = i / FPS
        if r:
            if t - last_red > gap_s:
                onsets.append(t)
            last_red = t
    return onsets


def drive_commands(raw: Path) -> tuple[np.ndarray, np.ndarray, int]:
    """(tick of each change, percent after it, percent at start) from what board 3 received."""
    path = raw / "config_c_drive_0_act_tuned.csv"
    meta = open(path, encoding="utf-8").readline()
    init_high = int(meta.split("initial_high_cyc=")[1].split()[0])
    df = pd.read_csv(path, comment="#")
    pct = np.where(df["high_cyc"].to_numpy() < SPLIT_CYC, 60, 100)
    return df["tick_idx"].to_numpy(), pct, (60 if init_high < SPLIT_CYC else 100)


def drive_meta_ticks(raw: Path) -> int:
    meta = open(raw / "config_c_drive_0_act_tuned.csv", encoding="utf-8").readline()
    return int(meta.split("ticks=")[1].split()[0])


def drive_red_onsets(ticks: np.ndarray, pct: np.ndarray, gap_ticks: int = 300) -> list[int]:
    out, last_red = [], -10**9
    for t, p in zip(ticks, pct):
        if p == 60:
            if t - last_red > gap_ticks:
                out.append(int(t))
            last_red = t
        else:
            # a 100 % change ends red; the gap counts from the last red tick
            pass
    return out


def windows_by_tick(raw: Path, frames: np.ndarray) -> pd.DataFrame:
    """One row per applied window: first tick, frame index, class, peak strength, setpoint (DUT rule)."""
    seq = pd.read_csv(raw / "config_c_ipc_seq_0_act_tuned.csv", comment="#")
    snd = pd.read_csv(raw / "config_c_ipc_sender_0_act_tuned.csv", comment="#")
    first = seq.groupby("applied_seq", sort=False)["cycle"].min().reset_index()
    first = first.merge(snd[["seq", "frame_idx", "setpoint_pct"]], left_on="applied_seq", right_on="seq", how="left")
    if first["frame_idx"].isna().any():
        raise ValueError("applied seq without a sender row")
    first = first.sort_values("cycle").reset_index(drop=True)
    fi = first["frame_idx"].astype(int).to_numpy()
    first["cls"] = fi // 25
    first["strength"] = [peak_of_frame(frames[i])[1] for i in fi]
    rule = np.array([setpoint_for_frame(frames[i]) for i in fi])
    if not (rule == first["setpoint_pct"].to_numpy()).all():
        raise ValueError("sender setpoint differs from the rule recomputed on the PC")
    return first


def build_panel(win: pd.DataFrame, d_ticks, d_pct, d_init, drive_line: str,
                c0: float, b: float, start: float, length: float, tick_load: float | None, n_ticks: int):
    """Right half (minimal text): the command board 3 received, as a scrolling timeline of the last
    TRACE_S seconds (x = seconds since the clip started, same clock as the camera half), drawn up to 'now'.
    The background bands show which replayed bearing data the command came from."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def clip_t(tick):
        return c0 + b * np.asarray(tick, dtype=float) - start

    tick_lo, tick_hi = (start - c0) / b, (start + length - c0) / b

    fig = plt.figure(figsize=(HALF / 100, H / 100), dpi=100, facecolor=BG)
    fig.text(0.06, 0.955, "What the controller decides", fontsize=27, weight="bold", color=INK, va="top")
    fig.text(0.06, 0.855, "Bearing data now", fontsize=15, color=MUTED, va="bottom")
    cond_txt = fig.text(0.06, 0.820, "", fontsize=24, weight="bold", va="center")
    fig.text(0.62, 0.855, "Command now", fontsize=15, color=MUTED, va="bottom")
    cmd_txt = fig.text(0.62, 0.815, "", fontsize=40, weight="bold", va="center")

    ax = fig.add_axes([0.13, 0.33, 0.82, 0.36])
    ax.set_facecolor(BG)
    ax.set_ylim(45, 115)
    ax.set_yticks([60, 100])
    ax.set_yticklabels(["60 %", "100 %"])
    ax.tick_params(colors=MUTED, labelsize=14)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color(GRID)
    ax.set_title("Speed command to board 3 (= the light)", loc="left", fontsize=17, color=INK, pad=12)
    ax.set_xlabel("Time (s)", fontsize=14, color=MUTED)

    # background bands: which bearing data each command came from
    w_tick = win["cycle"].to_numpy()
    w_end = np.append(w_tick[1:], w_tick[-1] + 9)
    keep = (w_end > tick_lo) & (w_tick < tick_hi)
    cls = win["cls"].to_numpy()[keep]
    bx0, bx1 = clip_t(w_tick[keep]), clip_t(w_end[keep])
    # merge consecutive windows of the same class into one band
    i = 0
    while i < len(cls):
        j = i
        while j + 1 < len(cls) and cls[j + 1] == cls[i]:
            j += 1
        ax.axvspan(max(bx0[i], 0.0), bx1[j], color=CLASSES[int(cls[i])][1], alpha=0.22, lw=0, zorder=1)
        i = j + 1

    ticks = np.arange(int(np.floor(tick_lo)), int(np.ceil(tick_hi)) + 1)
    k = np.searchsorted(d_ticks, ticks, side="right") - 1
    pct = np.where(k < 0, d_init, np.asarray(d_pct)[np.maximum(k, 0)])
    tx = clip_t(ticks)
    (l_all,) = ax.plot([], [], color=INK, lw=1, alpha=0.6, drawstyle="steps-post", zorder=2)
    (l_g,) = ax.plot([], [], color=GREEN, lw=5, drawstyle="steps-post", zorder=3, solid_capstyle="butt")
    (l_r,) = ax.plot([], [], color=RED, lw=5, drawstyle="steps-post", zorder=3, solid_capstyle="butt")
    yg = np.where(pct == 100, 100.0, np.nan)
    yr = np.where(pct == 60, 60.0, np.nan)
    cursor = ax.axvline(0, color=INK, lw=1.5, alpha=0.9, zorder=5)

    load_x = None
    if tick_load is not None and tick_lo <= tick_load <= tick_hi:
        load_x = float(clip_t(tick_load))
        load_line = ax.axvline(load_x, color=LOAD_COLOR, lw=3, zorder=4)
        load_txt = ax.text(load_x, 110, " Load on", color=LOAD_COLOR, fontsize=15, weight="bold",
                           va="center", ha="left", zorder=6)
        load_line.set_visible(False)
        load_txt.set_visible(False)

    x = 0.06
    for name, col in CLASSES:
        fig.text(x, 0.245, "■ " + name, fontsize=13, color=col, va="center")
        x += 0.225
    foot_txt = fig.text(0.06, 0.12, "", fontsize=18, color=INK, va="center")

    if drive_line.startswith("speed commands: ") and " sent, " in drive_line:
        n_sent, rest = drive_line[len("speed commands: "):].split(" sent, ", 1)
        end_caption = f"{n_sent} speed commands sent, {rest}"
    else:
        end_caption = drive_line

    def draw(t_clip: float):
        tick = (start + t_clip - c0) / b
        i = max(int(np.searchsorted(w_tick, tick, side="right")) - 1, 0)
        if 0 <= tick <= n_ticks - 1:
            c = int(win["cls"].iat[i])
            cond_txt.set_text(CLASSES[c][0])
            cond_txt.set_color(CLASSES[c][1])
        else:  # before the loop's first tick / after its last: no window is being acted on
            cond_txt.set_text("–")
            cond_txt.set_color(MUTED)
        lo = max(t_clip - TRACE_S, 0.0) if t_clip > TRACE_S else 0.0
        ax.set_xlim(lo, lo + TRACE_S)
        n = int(np.searchsorted(tx, t_clip, side="right"))
        l_all.set_data(tx[:n], pct[:n])
        l_g.set_data(tx[:n], yg[:n])
        l_r.set_data(tx[:n], yr[:n])
        now = int(pct[n - 1]) if n > 0 else int(d_init)
        cmd_txt.set_text(f"{now} %")
        cmd_txt.set_color(GREEN if now == 100 else RED)
        cursor.set_xdata([t_clip, t_clip])
        if load_x is not None:
            vis = t_clip >= load_x
            load_line.set_visible(vis)
            load_txt.set_visible(vis)
            # label left of the line while it is near the right edge, right of it afterwards (never cut off)
            if load_x > lo + TRACE_S - 1.6:
                load_txt.set_text("Load on ")
                load_txt.set_ha("right")
            else:
                load_txt.set_text(" Load on")
                load_txt.set_ha("left")
        foot_txt.set_text(end_caption if t_clip >= length - 3.0 else "")
        fig.canvas.draw()
        return np.asarray(fig.canvas.buffer_rgba())[:, :, :3]

    return fig, draw


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--take", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--start", type=float, default=None, help="camera time of the clip start (default: 1 s before the loop's first tick)")
    p.add_argument("--length", type=float, default=None, help="seconds (default: whole run + 1 s)")
    p.add_argument("--name", default="led_side_by_side.mp4")
    p.add_argument("--led-x", type=int, default=535)
    p.add_argument("--led-y", type=int, default=609)
    p.add_argument("--still", type=float, default=None, help="write one PNG at this clip time instead of the video")
    a = p.parse_args(argv)

    from PIL import Image, ImageDraw, ImageFont

    video = a.take / "footage" / "camera.mp4"
    raw = a.take / "raw" / "act_tuned"
    frames = load_frames(REPO / "data" / "processed" / "cwru_test_frames.bin")
    win = windows_by_tick(raw, frames)
    d_ticks, d_pct, d_init = drive_commands(raw)
    drive_line = demo_take._drive_status(a.take)

    cam_on = camera_red_onsets(video, a.led_x, a.led_y)
    drv_on = drive_red_onsets(d_ticks, d_pct)
    if len(cam_on) != len(drv_on):
        raise SystemExit(f"red onsets differ: camera {len(cam_on)}, drive {len(drv_on)}")
    b, c0 = np.polyfit(np.array(drv_on, float), np.array(cam_on), 1)
    resid = np.array(cam_on) - (c0 + b * np.array(drv_on, float))
    print(f"sync: {len(cam_on)} red onsets, camera_s = {c0:.3f} + {b * 1000:.4f} ms * tick, "
          f"residual max {np.abs(resid).max() * 1000:.0f} ms")
    if np.abs(resid).max() > 2.0 / FPS:
        raise SystemExit("sync residual > 2 video frames")

    n_ticks = int(drive_meta_ticks(raw))
    run_start, run_end = c0, c0 + b * (n_ticks - 1)
    start = a.start if a.start is not None else round(run_start - PAD_S, 2)
    length = a.length if a.length is not None else round(run_end + PAD_S - start, 2)
    end = start + length
    lane = demo_take.c_lane(a.take)
    tick_load = float(np.searchsorted(np.asarray(lane.t_s), lane.t_load_s))
    print(f"clip: camera {start:.2f}-{end:.2f} s ({length:.1f} s); loop camera {run_start:.2f}-{run_end:.2f} s; "
          f"load on at camera {c0 + b * tick_load:.2f} s; {drive_line}")

    fig, draw = build_panel(win, d_ticks, d_pct, d_init, drive_line, c0, b, start, length, tick_load, n_ticks)
    from matplotlib import font_manager

    font = ImageFont.truetype(font_manager.findfont("DejaVu Sans:bold"), 30)

    def compose(cam: np.ndarray, t_clip: float) -> np.ndarray:
        panel = draw(t_clip)
        img = Image.fromarray(np.ascontiguousarray(cam)).convert("RGB")
        dr = ImageDraw.Draw(img)
        r = 34
        dr.ellipse([a.led_x - r, a.led_y - r, a.led_x + r, a.led_y + r], outline=(255, 60, 60), width=4)
        dr.rectangle([0, 0, HALF, 64], fill=BG)
        dr.text((24, 14), "Board 3: stands in for the motor drive", fill=INK, font=font)
        dr.text((HALF - 24, 14), f"t = {t_clip:.1f} s", fill=INK, font=font, anchor="ra")
        out = Image.new("RGB", (W, H), BG)
        out.paste(img, (0, 0))
        out.paste(Image.fromarray(panel), (HALF, 0))
        return np.asarray(out)

    a.out.mkdir(parents=True, exist_ok=True)
    crop = f"crop={HALF}:{H}:0:0"
    if a.still is not None:
        cam = next(_ffmpeg_frames(video, crop, HALF, H, ss=start + a.still))
        path = a.out / f"led_side_by_side_{a.still:.1f}s.png"
        Image.fromarray(compose(cam, a.still)).save(path)
        print(f"Wrote {path}")
        return 0

    mp4 = a.out / a.name
    if mp4.exists():
        raise SystemExit(f"Refusing: {mp4} exists")
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", str(mp4)],
        stdin=subprocess.PIPE,
    )
    n = 0
    for n, cam in enumerate(_ffmpeg_frames(video, crop, HALF, H, ss=start, to=end), start=1):
        enc.stdin.write(compose(cam, (n - 1) / FPS).tobytes())
    enc.stdin.close()
    enc.wait()
    print(f"Wrote {mp4} ({n} frames)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
