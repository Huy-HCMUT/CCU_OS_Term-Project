#!/usr/bin/env python3
"""Assemble the M3 demo video: title card, drive-board light, A/B/C plot, closing card.

Inputs (defaults under results/demo/):
  video/card_title.png, video/card_closing.png   1920 x 1080 cards (benchmarks/demo/cards/render_cards.js)
  led_video/led_side_by_side.mp4                 clip 2, the drive-board light, used whole
  video/demo_plot.mp4                            clip 3, the A/B/C plot, used whole

The clips are not cut, scaled or overlaid; they are re-encoded only so that all four parts
share one H.264 stream. The cards are held for --card-s seconds each, with a short fade.
There is no audio: the presenter narrates live.

  python benchmarks/demo/assemble_demo_video.py [--demo results/demo] [--out results/demo/video/m3_demo_full.mp4]

Needs ffmpeg on PATH.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

FPS = 30


def build_command(title: Path, led: Path, plot: Path, closing: Path, out: Path,
                  card_s: float, fade_s: float, crf: int) -> list[str]:
    fade_out = card_s - fade_s
    card = (f"scale=1920:1080,setsar=1,format=yuv420p,"
            f"fade=t=in:st=0:d={fade_s},fade=t=out:st={fade_out}:d={fade_s}")
    clip = f"fps={FPS},setsar=1,format=yuv420p"
    graph = (f"[0:v]{card}[t];[1:v]{clip}[l];[2:v]{clip}[p];[3:v]{card}[c];"
             "[t][l][p][c]concat=n=4:v=1:a=0[v]")
    still = ["-loop", "1", "-framerate", str(FPS), "-t", str(card_s), "-i"]
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            *still, str(title), "-i", str(led), "-i", str(plot), *still, str(closing),
            "-filter_complex", graph, "-map", "[v]", "-an",
            "-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-movflags", "+faststart", str(out)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--demo", type=Path, default=Path("results/demo"))
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--card-s", type=float, default=15.0, help="seconds each card is shown")
    ap.add_argument("--fade-s", type=float, default=0.5)
    ap.add_argument("--crf", type=int, default=20, help="x264 quality (lower = larger file)")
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
    subprocess.run(build_command(*parts, out, args.card_s, args.fade_s, args.crf), check=True)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
