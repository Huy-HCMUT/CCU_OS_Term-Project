"""Tests for the demo-video assembly (no ffmpeg needed)."""

from pathlib import Path

import pytest

from assemble_demo_video import BOXES, CAPTIONS, LED_S, PAD_X, PLOT_S, build_command, caption_windows, find_font, wrap

PARTS = [Path("t.png"), Path("led.mp4"), Path("plot.mp4"), Path("c.png")]


def test_order_cards_and_untouched_clips():
    cmd = build_command(*PARTS, Path("out.mp4"), title_s=6.0, closing_s=15.0, fade_s=0.5, crf=20)
    inputs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-i"]
    assert inputs == ["t.png", "led.mp4", "plot.mp4", "c.png"]
    graph = cmd[cmd.index("-filter_complex") + 1]
    clip_filters = [part for part in graph.split(";") if part.startswith(("[1:v]", "[2:v]"))]
    assert all("scale" not in f and "fade" not in f and "trim" not in f for f in clip_filters)
    assert "concat=n=4:v=1:a=0" in graph
    assert "fade=t=out:st=5.5:d=0.5" in graph and "fade=t=out:st=14.5:d=0.5" in graph
    assert "-an" in cmd and cmd[-1] == "out.mp4"
    assert cmd[cmd.index("-map") + 1] == "[v0]"


def test_captions_one_at_a_time_inside_their_part():
    windows = caption_windows(CAPTIONS, title_s=6.0, closing_s=15.0)
    total = 6.0 + LED_S + PLOT_S + 15.0
    for (s0, e0), (s1, _) in zip(windows, windows[1:]):
        assert s0 < e0 <= s1 + 1e-9  # no overlap, in order
    assert windows[-1][1] <= total
    assert all(c.part != "title" for c in CAPTIONS)
    led = [w for c, w in zip(CAPTIONS, windows) if c.part == "led"]
    assert led[0][0] == 6.0 and led[-1][1] == pytest.approx(6.0 + 98.5)


def test_overlays_chain_and_timing():
    caps = [(Path("a.png"), 6.0, 17.0, 1013, 840), (Path("b.png"), 120.0, 130.0, 1240, 986)]
    cmd = build_command(*PARTS, Path("o.mp4"), 6.0, 15.0, 0.5, 20, caps)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "[v0][4:v]overlay" in graph and "[v1][5:v]overlay" in graph
    assert "overlay=x=1013:y=840:enable='between(t,6.0,17.0)'" in graph
    assert "overlay=x=1240:y=986" in graph
    assert cmd[cmd.index("-map") + 1] == "[v2]"


def test_every_caption_fits_its_box_and_avoids_clip2_words():
    for c in CAPTIONS:
        box = BOXES[c.part]
        assert len(wrap(c.text, find_font(None, box.font_px), box.w - 2 * PAD_X)) <= box.max_lines, c.text
        if c.part == "led":
            assert not any(w in c.text.lower() for w in ("on time", "real time", "10 ms", "detect")), c.text
