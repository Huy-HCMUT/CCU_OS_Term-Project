#!/usr/bin/env python3
"""Assemble the M3 demo video: title card, drive-board light, A/B/C plot, closing card.

Inputs (defaults under results/demo/):
  video/card_title.png, video/card_closing.png   1920 x 1080 cards (benchmarks/demo/cards/render_cards.js)
  led_video/led_side_by_side.mp4                 clip 2, the drive-board light, used whole
  video/demo_plot.mp4                            clip 3, the A/B/C plot, used whole

The clips are not cut or scaled; they are re-encoded only so that all four parts share one
H.264 stream. The cards fade in and out. There is no audio: the presenter narrates live.

Narration captions: one at a time, in a box at the bottom right, timed to what is on screen,
so the presenter can read them out. The box sits below the clips' axes and end lines, so it
covers no data. Their numbers come from results/demo/video/demo_summary.md. --no-captions
builds the clean version.

  python benchmarks/demo/assemble_demo_video.py [--demo results/demo] [--out results/demo/video/m3_demo_full.mp4]

Needs ffmpeg on PATH, and Pillow for the captions.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

FPS = 30
W, H = 1920, 1080
LED_S, PLOT_S = 102.1, 103.1  # clip lengths (s)

# Caption box: bottom right, below the clips' axes (plot ticks end at y ~970, the
# drive line at y ~965), right of the plot's x-axis label (ends at x ~1205).
BOX_W, BOX_H, BOX_RIGHT, BOX_BOTTOM = 660, 84, 20, 10
FONT_PX, LINE_PX, PAD_X, PAD_Y = 24, 30, 20, 12


@dataclass(frozen=True)
class Caption:
    part: str      # "title", "led", "plot" or "closing"
    start: float   # seconds from the start of that part
    end: float
    text: str


# Times follow the clips: in led, first red at ~12.4 s, "Load on" at 31.5 s, the drive line
# from ~99 s; in plot, load on at ~30.4 s, B's 6.95 ms tick by 33 s, B's later misses from ~82 s.
# Clip 2 text makes no timing claim (no "on time", "real time", "10 ms" or "detects").
CAPTIONS = [
    Caption("title", 0, 6, "Recorded on our bench. First the drive board, then the three loops."),
    Caption("led", 0, 11, "Board 3 stands in for the motor drive. Its light shows each speed command it receives."),
    Caption("led", 11, 20, "Green: 100 % speed. Outer-race fault in the bearing data: the command drops to 60 %, red."),
    Caption("led", 20, 31, "When the fault signal sits at the threshold, the speed flips each window: the flicker."),
    Caption("led", 31, 46, "Network traffic and the CNN are now on (yellow marker). The light keeps the same pattern."),
    Caption("led", 46, 70, "Linux analyses the vibration and picks the speed; the MCU loop sends it to board 3."),
    Caption("led", 70, 84, "The pattern repeats with each pass through the bearing data: normal, inner race, ball, outer race."),
    Caption("led", 84, 98.5, "Under load the light shows the same pattern as before: the commands keep coming."),
    Caption("led", 98.5, LED_S, "Every command reached the drive: 240 sent, none lost, none wrong."),
    Caption("plot", 0, 9, "One lane per loop: A Linux default (blue), B real-time priority (purple), C the MCU (green)."),
    Caption("plot", 9, 20, "Each dot is one tick; higher is later. The dashed line is the 1 ms deadline."),
    Caption("plot", 20, 30, "No load yet: all three stay below the deadline. The load comes on at 30 s."),
    Caption("plot", 30, 42, "Load on: network traffic + CNN. A jumps into the milliseconds; red dots are missed deadlines."),
    Caption("plot", 42, 56, "B holds most ticks, but one tick right after the load came on was 6.95 ms late."),
    Caption("plot", 56, 72, "C, the MCU, does not move: about 10 µs at worst, with or without the load."),
    Caption("plot", 72, 88, "Around 82 s, B misses a few more ticks. A keeps missing: red dots all along its lane."),
    Caption("plot", 88, PLOT_S, "Under load: A missed 197 ticks, B 5, the MCU none. Worst tick: A 589×, B 672× the MCU’s."),
    Caption("closing", 0, 15, "The paper’s 30-minute runs show the same picture. Our four findings:"),
]

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
    "C:/Windows/Fonts/segoeui.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "C:/Windows/Fonts/arial.ttf",
]


def part_offsets(title_s: float, closing_s: float) -> dict[str, tuple[float, float]]:
    """Start and length of each part in the assembled video."""
    led0 = title_s
    plot0 = led0 + LED_S
    closing0 = plot0 + PLOT_S
    return {"title": (0.0, title_s), "led": (led0, LED_S), "plot": (plot0, PLOT_S),
            "closing": (closing0, closing_s)}


def caption_windows(captions: list[Caption], title_s: float, closing_s: float) -> list[tuple[float, float]]:
    """Absolute (start, end) of each caption, clipped to its part."""
    offsets = part_offsets(title_s, closing_s)
    out = []
    for c in captions:
        start, length = offsets[c.part]
        out.append((round(start + c.start, 3), round(start + min(c.end, length), 3)))
    return out


def find_font(explicit: Path | None):
    from PIL import ImageFont
    paths = [explicit] if explicit else [Path(p) for p in FONT_CANDIDATES]
    for p in paths:
        if p and p.exists():
            return ImageFont.truetype(str(p), FONT_PX)
    import matplotlib  # ships DejaVu Sans
    return ImageFont.truetype(str(Path(matplotlib.__file__).parent / "mpl-data/fonts/ttf/DejaVuSans.ttf"), FONT_PX)


def wrap(text: str, font, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if font.getlength(trial) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + [line]


def render_caption(text: str, font, path: Path) -> None:
    from PIL import Image, ImageDraw
    lines = wrap(text, font, BOX_W - 2 * PAD_X)
    if len(lines) > 2:
        raise ValueError(f"caption needs {len(lines)} lines, at most 2 fit: {text!r}")
    img = Image.new("RGBA", (BOX_W, BOX_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, BOX_W - 1, BOX_H - 1), radius=10, fill=(11, 19, 36, 230),
                        outline=(245, 158, 91, 255), width=2)
    top = (BOX_H - LINE_PX * len(lines)) // 2
    for i, line in enumerate(lines):
        d.text((PAD_X, top + i * LINE_PX + (LINE_PX - FONT_PX) // 2 - 2), line, font=font, fill=(247, 246, 242, 255))
    img.save(path)


def build_command(title: Path, led: Path, plot: Path, closing: Path, out: Path,
                  title_s: float, closing_s: float, fade_s: float, crf: int,
                  captions: list[tuple[Path, float, float]] = ()) -> list[str]:
    def card(seconds: float) -> str:
        return (f"scale={W}:{H},setsar=1,format=yuv420p,"
                f"fade=t=in:st=0:d={fade_s},fade=t=out:st={seconds - fade_s}:d={fade_s}")
    clip = f"fps={FPS},setsar=1,format=yuv420p"
    graph = (f"[0:v]{card(title_s)}[t];[1:v]{clip}[l];[2:v]{clip}[p];[3:v]{card(closing_s)}[c];"
             "[t][l][p][c]concat=n=4:v=1:a=0[v0]")
    x, y = W - BOX_W - BOX_RIGHT, H - BOX_H - BOX_BOTTOM
    for i, (_, start, end) in enumerate(captions):
        graph += (f";[v{i}][{4 + i}:v]overlay=x={x}:y={y}:"
                  f"enable='between(t,{start},{end})'[v{i + 1}]")
    last = f"[v{len(captions)}]"

    def still(seconds: float) -> list[str]:
        return ["-loop", "1", "-framerate", str(FPS), "-t", str(seconds), "-i"]
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           *still(title_s), str(title), "-i", str(led), "-i", str(plot), *still(closing_s), str(closing)]
    for png, _, _ in captions:
        cmd += ["-i", str(png)]
    return cmd + ["-filter_complex", graph, "-map", last, "-an",
                  "-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p",
                  "-r", str(FPS), "-movflags", "+faststart", str(out)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--demo", type=Path, default=Path("results/demo"))
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--title-s", type=float, default=6.0, help="seconds the title card is shown")
    ap.add_argument("--closing-s", type=float, default=15.0, help="seconds the closing card is shown")
    ap.add_argument("--fade-s", type=float, default=0.5)
    ap.add_argument("--crf", type=int, default=20, help="x264 quality (lower = larger file)")
    ap.add_argument("--no-captions", action="store_true", help="build without the narration captions")
    ap.add_argument("--font", type=Path, default=None, help="caption font file (default: Inter, Segoe UI, ...)")
    args = ap.parse_args()

    if shutil.which("ffmpeg") is None:
        print("ffmpeg not found on PATH", file=sys.stderr)
        return 1
    d = args.demo
    parts = [d / "video/card_title.png", d / "led_video/led_side_by_side.mp4",
             d / "video/demo_plot.mp4", d / "video/card_closing.png"]
    missing = [str(p) for p in parts if not p.exists()]
    if missing:
        print("missing: " + ", ".join(missing), file=sys.stderr)
        return 1
    out = args.out or d / "video/m3_demo_full.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        overlays = []
        if not args.no_captions:
            font = find_font(args.font)
            for i, (cap, (start, end)) in enumerate(zip(CAPTIONS, caption_windows(CAPTIONS, args.title_s, args.closing_s))):
                png = Path(tmp) / f"caption_{i:02d}.png"
                render_caption(cap.text, font, png)
                overlays.append((png, start, end))
        cmd = build_command(*parts, out, args.title_s, args.closing_s, args.fade_s, args.crf, overlays)
        subprocess.run(cmd, check=True)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
