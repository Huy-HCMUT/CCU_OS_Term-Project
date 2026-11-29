# Demo Video Plan (the M3 demo, recorded)

A ≈ 2.5 minute video, played at slide 13 on Dec 1; nothing runs live on the bench, so the classroom Wi-Fi and boards cannot fail during the talk. Rule: **one idea per clip, one thing to look at.**

1. **Title card** (≈ 15 s).
2. **Drive-board light** (≈ 17 s): the emulated motor drive (board 3) lights green or red for each speed command it receives from the controller board. It shows that the commands reach the drive.
3. **The plot, full screen** (≈ 103 s, 1920×1080): the three 10 ms control loops (**A** Linux default scheduler, **B** Linux `SCHED_FIFO` 90 + `mlockall`, **C** Zephyr MCU with tuned IPC and PWM drive output), each recorded on its own for 100 s on the same UNO Q under the paper's heaviest realistic load (`rboth`: Wi-Fi traffic + ONNX CNN), switched on 30 s after each loop starts. One lane per loop, lined up by each loop's first tick.
4. **Closing card** (≈ 15 s).

The replay rendered from the committed 30-minute runs (`results/replay/replay_rboth_r1.mp4`) stays the **fallback** for the whole video.

## Objectives (O1–O8)

- **O1 — One message.** "Same board, same load: the Linux loops miss the 1 ms deadline or come close to it; the MCU loop stays far below it, and its commands reach the drive." B's point is its **margin** (how close its worst ticks come to the deadline compared with C), not its miss count.
- **O2 — Cause and effect visible.** In the plot, each lane shows the load switching on at its own time (yellow line, yellow strip along the top of the lane over a light band, `LOAD ON` label; `CNN running` above the lane when the first inference ran).
- **O3 — One thing to look at.** Clip 2 = one light on one board; clip 3 = the plot, full screen, nothing layered on it. At most one caption line at a time (plus clip 2's fixed label), text ≥ 16 pt at 1080p, plain words, colours always named in words too.
- **O4 — Honest.** Every dot is a measured tick. The video says it was recorded, that the plot is drawn from the runs' logs at real speed, and that **the three runs were recorded one after the other with the same load script** (never "at the same time" or "same moment"). A take is never chosen, cut or re-run because of its numbers (only for a documented fault). Clip 2 makes no timing claim, calls board 3 a drive *emulator*, and makes no claim about fault *detection*.
- **O5 — One set of numbers.** Plot numbers come from the render's `demo_summary.md`; clip 2's drive line from the filmed take's own drive check; paper numbers only on the closing card, labelled `From the paper (30-minute runs, 2 repeats)`.
- **O6 — Data safety.** Nothing under `results/raw/` is created, changed or overwritten. Demo data live in `results/demo/` and are never read by the paper's analysis scripts.
- **O7 — Repeatable.** One command records a take, one command renders the plot video; clip 2's cut is computed from one noted time, not chosen by eye.
- **O8 — Same method as the report, differences stated.** Each run uses the report's flags, apps, governor and heaviest realistic load. What differs from the report (100 s instead of 30 min, load switched on at 30 s instead of from the start, one take instead of 2 repeats) is said on slide 13 and on the title card. For the take filmed in clip 2, board 3 runs `drive_emu_led` instead of `drive_emu` (same capture, plus the light); the controller board's measured app is unchanged.

## The four clips

1. **Title card (≈ 15 s, Akash):** the question *"Can one board run heavy analytics and still hit a 10 ms deadline?"* and the slide-13 text: `Each loop ran alone for 100 s on the same board with the same load; the load switches on after 30 s. The paper's results come from 30-minute runs, 2 repeats each.`
2. **Drive-board light (17.1 s):** from the phone video of take C2 (fallback below).
   - Picture: board 3 close up, its LED3 and the wire from the controller board's D3 entering board 3's D8; the controller board out of frame.
   - What the viewer sees, per 8.53 s cycle of the replayed vibration data (100 windows × 85.33 ms): ≈ 6.4 s steady **green** (normal, inner-race and ball data: 100 % speed), ≈ 0.5 s steady **red** (outer-race fault: 60 % speed), ≈ 1.6 s red/green **flicker** (the fault signal sits at the rule's threshold, so the speed flips window by window). The FFT rule cuts the speed only for the outer-race fault, in 15 of its 25 windows.
   - Cut: `first_red_s` = the clip time of the first switch to red after ≥ 5 s of steady green; the clip runs from `first_red_s − 2.0` to `first_red_s + 15.1` (two full cycles).
   - Text: fixed label `Drive board (stands in for the motor drive)`; caption `Its light shows the speed command it receives over the wire: green = 100 % · red = 60 %`; in the last 3 s instead `In this run: <writes> speed commands sent, <lost> lost, <wrong> wrong` (that take's drive check). No words "on time", "real time", "10 ms" or "detects". The flicker is explained in the narration, not on screen.
3. **The plot (≈ 103 s, 1920×1080):** `demo_plot.mp4` full screen, unscaled. Lanes: A = take 1, B = take 1, C = take 2 if take 2 is usable and clip 2 comes from it, otherwise take 1 (rule fixed before take 2 was recorded; never by numbers). Colours: A `#3987e5`, B `#B07CFF`, C `#1fc48a`, load `#F5B841`, missed `#FF4D4F`, deadline dashed `#F7F6F2`. Optional single caption in the 3 s end hold: `Under load, worst tick: A = <x>× the MCU's, B = <y>× the MCU's` from `demo_summary.md`.
4. **Closing card (≈ 15 s, Akash):** the conclusion slide's four findings word for word, labelled `From the paper (30-minute runs, 2 repeats)`; `Full results, including B on an isolated core: see the paper`; the team.

All audio muted; the presenter narrates live.

## Board 3 app for clip 2: `drive_emu_led`

`benchmarks/drive_emu_led/` is `drive_emu` plus LED3 on board 3: green if the received PWM high time is ≥ 1.28 ms per 2 ms period (100 % command = 1.60 ms), red if shorter (60 % = 0.96 ms), off after 50 ms without a new edge. The capture interrupts, Bridge functions and Python side are unchanged. On board 3, stop `drive_emu` before starting it (the harness uses the first container whose name matches `drive_emu`). It is used only for the demo take C2, never for the paper's results.

## Recording and take rules

- **Apps and governor (matching the paper):** `A` and `B` run with **no app** on the controller board and all 4 cores at `performance` (saved and restored by the script). `C` runs `config_c_act_tuned` on the controller board, `referee_bench` on the referee and the drive app on board 3, with the governor (`schedutil`) untouched.
- **Usable take:** the script prints `DEMO TAKE <N> <X> USABLE`, (`C`) the harness prints `Completeness check OK`, and (take C2) the drive check is available. Anything else is a documented fault: keep the files and use the fallback. Never judge a take by its lateness numbers.
- **Take C2 (clip 2 and possibly lane C):** phone on board 3 as above (1080p 30 fps, HDR off, focus and exposure locked on the LED), started before the command; stop the phone after the `LOADCHECK` line (75 s after the trigger); let the script finish. Save `results/demo/take2_C/footage/camera.mp4` (copied by cable or cloud drive, not through a messaging app) and `footage/sync.txt` with `first_red_s=<seconds>`.
- **Fallback for clip 2:** `config_c_demo` on the controller board (not a measurement app; stopped afterwards), phone on the controller board's LED3 for ≈ 60 s without load; same cut rule; label `Controller board`, caption `Its light shows the speed the microcontroller applies: green = 100 % · red = 60 %`; no drive line.

## Commands

```powershell
# Record a take (A, B: no app on the controller board; C: config_c_act_tuned)
.venv\Scripts\python benchmarks\demo\run_demo_take.py --take <N> --config <A|B|C> --dut-ip <DUT_IP> --pc-ip <PC_IP>

# Render the plot video (needs ffmpeg on PATH) -> results/demo/video/
.venv\Scripts\python benchmarks\analysis\demo_take.py --a results/demo/take1_A --b results/demo/take1_B --c results/demo/take<k>_C --out results/demo/video

# Check a frame without ffmpeg (writes demo_still_<S>s.png and the summary only)
.venv\Scripts\python benchmarks\analysis\demo_take.py --a results/demo/take1_A --b results/demo/take1_B --c results/demo/take<k>_C --out <scratch folder> --still 60
```

## Hand-off and editing rules (Akash)

- Send directly (not via Git): `results/demo/video/demo_plot.mp4`, `demo_summary.md`, `demo_timeline.png`; clip 2's `camera.mp4` and `clip2_cut.txt` (start, end, drive-line numbers).
- Order: title card → clip 2 → plot → closing card, texts as above word for word. The plot full screen and unscaled, nothing layered on it except the optional end caption. Cut clip 2 exactly at the times in `clip2_cut.txt`, not by eye. Mute all audio. Never write "at the same time" or "same moment". Numbers only from `demo_summary.md` and `clip2_cut.txt`.
- Slide 13 already shows the recorded demo (PR #9). Its speaker note is the `<aside>` in `paper_ieee/slides/source/slides/demo.html`; `paper_ieee/slides/source/build.py` regenerates `speaker_notes.md` from it, so don't edit `speaker_notes.md` by hand.

## In class (Dec 1)

- Say before playing that the demo was recorded on our bench (and when).
- Play the video file from the presenting laptop, not from a streaming link; keep a second copy on a USB stick.
- Before the session, check that the video plays on the classroom projector, with sound if there is a voice-over.

## Regenerating

```bash
# Main demo (requires recorded takes under results/demo/ and ffmpeg on PATH)
python benchmarks/analysis/demo_take.py --a results/demo/take1_A --b results/demo/take1_B --c results/demo/take<k>_C --out results/demo/video
python benchmarks/analysis/demo_take.py --a results/demo/take1_A --b results/demo/take1_B --c results/demo/take<k>_C --out <scratch folder> --still 50

# Fallback replay (drawn from committed results/raw/ 30-min runs -> results/replay/replay_rboth_r1.mp4)
python benchmarks/analysis/replay_animation.py                      # rboth, run 1 -> results/replay/replay_rboth_r1.mp4
python benchmarks/analysis/replay_animation.py --series A B B-iso C # include the reserved-core variant
python benchmarks/analysis/replay_animation.py --tier rdeploy --rep 2
python benchmarks/analysis/replay_animation.py --still 499          # poster frame (PNG)
```

Every dot is measured data (no simulation), using the report's relative lateness (`L_rel`, with Config C fitted via `period_mode="fit"`).
