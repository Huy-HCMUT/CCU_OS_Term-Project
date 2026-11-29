# M3 Demo Take Runner (`run_demo_take.py`)

Records one measured M3 demo take on the UNO Q bench into `results/demo/take<N>_<config>/raw/`.
Nothing under `results/raw/` is touched, and demo outputs are never used for paper numbers.

## Modes

- `A`: Linux `dual_thread_bench --config A` alone for 10,000 cycles (100 s), default scheduler, not pinned.
- `B`: Linux `dual_thread_bench --config B --policy FIFO --priority 90 --mlock` alone for 10,000 cycles (100 s), not pinned.
- `C`: `config_c_act_tuned` via `run_config_c_hardware_test.py` (`sanity_act_tuned` + 10,000 ticks `0_act_tuned`, PWM speed command to the drive board).

In every mode, the `rboth` load (`realload.sh start rboth` + PC `bulk` and `ingest` senders) switches on at `--load-at` (default 30 s) after the loop starts, and `realload.sh check rboth` runs at `--check-at` (default 75 s).

## Board Setup & Order

Full procedure: `docs/Demo_Video_Plan.md`.

- **DUT app rule (matching the paper):**
  - Modes `A` and `B` run with **no app** running on the DUT (the script aborts if `docker ps` reports any running container).
  - Mode `C` runs with `config_c_act_tuned` on the DUT, `referee_bench` on the referee board, and the drive app on board 3 (`drive_emu`, or `drive_emu_led` for the take filmed for the video; wiring GND, D2 split, D3 -> board 3 D8).
- **Governor rule (matching the paper):**
  - Modes `A` and `B` read all 4 cores' governors before the run, lock them to `performance`, and restore them afterwards.
  - Mode `C` leaves the governor untouched (`schedutil`) and only records it.
- **Order (single app switch):** with no DUT app, `A` then `B`; then start `config_c_act_tuned` (confirm `referee_bench` and the drive app are READY) and record `C`. Wait at least 5 minutes between takes with the load stopped.

## Command

```powershell
.venv\Scripts\python benchmarks\demo\run_demo_take.py --take 1 --config A --dut-ip <DUT_IP> --pc-ip <PC_IP>
```

## Outputs Written

- `results/demo/take<N>_<config>/raw/take_log.json` (timestamps, `clock_method`, governor state, `loadcheck_line`, `usable`, `problems`).
- `results/demo/take<N>_<config>/raw/board/` (pulled `/home/arduino/demo_out/take<N>_<config>/` files, including `<X>_demo.csv` and `load/`).
- `results/demo/take<N>_<config>/raw/pc_traffic_{bulk,ingest}.json` (and `act_tuned/` for `C`).

Board rules: run takes only on purpose, one at a time; never delete or edit a failed take's files (use a new --take number); keep results/raw/ read-only.
