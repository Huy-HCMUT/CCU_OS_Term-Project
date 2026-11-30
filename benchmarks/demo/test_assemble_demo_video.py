"""Tests for the demo-video assembly command (no ffmpeg needed)."""

from pathlib import Path

from assemble_demo_video import build_command


def test_order_cards_and_untouched_clips():
    cmd = build_command(Path("t.png"), Path("led.mp4"), Path("plot.mp4"), Path("c.png"),
                        Path("out.mp4"), card_s=15.0, fade_s=0.5, crf=20)
    inputs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-i"]
    assert inputs == ["t.png", "led.mp4", "plot.mp4", "c.png"]
    graph = cmd[cmd.index("-filter_complex") + 1]
    clip_filters = [part for part in graph.split(";") if part.startswith(("[1:v]", "[2:v]"))]
    assert all("scale" not in f and "fade" not in f and "trim" not in f for f in clip_filters)
    assert "concat=n=4:v=1:a=0" in graph
    assert "fade=t=out:st=14.5:d=0.5" in graph
    assert "-an" in cmd and cmd[-1] == "out.mp4"
    assert cmd.count("-t") == 2 and cmd[cmd.index("-t") + 1] == "15.0"
