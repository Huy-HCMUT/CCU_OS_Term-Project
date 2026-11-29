#!/usr/bin/env python3
"""Record one M3 demo take (mode A, B or C) with rboth load switched on mid-run."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import json

PC_REPO = Path(__file__).resolve().parents[2]
SCRIPT_REPO = Path(__file__).resolve().parents[2]
BENCHMARKS_DIR = SCRIPT_REPO / "benchmarks"
if str(BENCHMARKS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARKS_DIR))

import run_config_c_hardware_test as h  # noqa: E402

REPO = "/home/arduino/CCU_OS_Term-Project"
BIN = "mpu_linux/build/dual_thread_bench"
DATA = "data/processed/cwru_test_frames.bin"
PC_TRAFFIC = SCRIPT_REPO / "benchmarks" / "realload" / "pc_traffic.py"
C_TICKS = 10000
TIER = "rboth"
MODE_CYCLES = {"A": 10000, "B": 10000}

CLOCK_CMD = (
    'python3 -c "import time; print(\'py\', time.monotonic_ns())" 2>/dev/null '
    '|| sudo -n awk \'/^now at/{print "tl", $3; exit}\' /proc/timer_list'
)

def _loop_command(cfg: str, cycles: int, board_out: str) -> str:
    if cfg == "A":
        return (
            f"mkdir -p {board_out}; "
            f"nohup setsid {REPO}/{BIN} --config A --cycles {cycles} --stress 0 "
            f"--out {board_out}/A_demo.csv --data {REPO}/{DATA} "
            f"> {board_out}/A_demo.log 2>&1 < /dev/null &"
        )
    if cfg == "B":
        return (
            f"mkdir -p {board_out}; "
            f"sudo -n nohup setsid {REPO}/{BIN} --config B --policy FIFO --priority 90 --mlock "
            f"--cycles {cycles} --stress 0 "
            f"--out {board_out}/B_demo.csv --data {REPO}/{DATA} "
            f"> {board_out}/B_demo.log 2>&1 < /dev/null &"
        )
    raise ValueError(f"Unknown Linux loop config: {cfg}")


def _parse_clock_reply(out: str) -> tuple[str, int] | None:
    parts = out.strip().split()
    if len(parts) < 2 or parts[0] not in ("py", "tl"):
        return None
    try:
        return parts[0], int(parts[1])
    except ValueError:
        return None


def _read_clock_ns() -> int | None:
    try:
        parsed = _parse_clock_reply(h.run_adb(h.DUT_ID, CLOCK_CMD))
        return parsed[1] if parsed is not None else None
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--take", type=int, required=True)
    parser.add_argument("--config", choices=["A", "B", "C"], required=True)
    parser.add_argument("--dut-ip", required=True)
    parser.add_argument("--pc-ip", required=True)
    parser.add_argument("--load-at", type=float, default=30.0)
    parser.add_argument("--check-at", type=float, default=75.0)
    args = parser.parse_args(argv)

    if args.take < 1:
        print(f"ERROR: --take must be >= 1, got {args.take}")
        return 1

    dut_ip = h._validate_ipv4(args.dut_ip, "--dut-ip")
    pc_ip = h._validate_ipv4(args.pc_ip, "--pc-ip")
    take = args.take
    config = args.config
    load_at = args.load_at
    check_at = args.check_at

    out_dir = PC_REPO / "results" / "demo" / f"take{take}_{config}"
    raw_dir = out_dir / "raw"
    board_out = f"/home/arduino/demo_out/take{take}_{config}"

    # a. Refuse overwrite (do not create out_dir yet)
    if out_dir.exists():
        print(f"Refusing: results/demo/take{take}_{config} exists. Use a new --take number.")
        return 1

    # b. Config C preflight
    if config == "C":
        h.RAW_DIR = raw_dir
        try:
            h.check_preflight("act")
        except SystemExit:
            return 1

    # c. Board checks (nothing changed on the board, no folder created on failure)
    pgrep_bench = h.run_adb(h.DUT_ID, "pgrep -f 'dual_thread_benc[h]'")
    if pgrep_bench:
        print(f"ERROR: dual_thread_bench already running on DUT ({pgrep_bench})")
        return 1

    sudo_out = h.run_adb(h.DUT_ID, "sudo -n true && echo OK")
    if sudo_out != "OK":
        print(f"ERROR: sudo -n true failed on DUT ({sudo_out})")
        return 1

    rl_status = h.run_adb(h.DUT_ID, f"bash {REPO}/benchmarks/realload/realload.sh status")
    if "not running" not in rl_status:
        print(f"ERROR: realload unexpected status on DUT ({rl_status})")
        return 1

    if config in ("A", "B"):
        bin_out = h.run_adb(h.DUT_ID, f"test -x {REPO}/{BIN} && echo OK")
        if bin_out != "OK":
            print(f"ERROR: missing executable {REPO}/{BIN} on DUT")
            return 1

    if config in ("A", "B"):
        docker_out = h.run_adb(h.DUT_ID, "docker ps --format '{{.Names}}'")
        if docker_out:
            print(
                f"ERROR: a container is running on the DUT ({docker_out}); "
                "A/B takes run with no app, as in the paper. Stop it in App Lab."
            )
            return 1

    clock_reply = h.run_adb(h.DUT_ID, CLOCK_CMD)
    parsed_clk = _parse_clock_reply(clock_reply)
    if parsed_clk is None:
        print(f"ERROR: DUT clock command failed ({clock_reply})")
        return 1
    clock_method = parsed_clk[0]

    # d. Create raw folder; everything from e onward inside try/finally
    raw_dir.mkdir(parents=True, exist_ok=True)
    date_iso = time.strftime("%Y-%m-%dT%H:%M:%S")
    dut_app = "none" if config in ("A", "B") else "config_c_act_tuned"
    a_cycles = MODE_CYCLES[config] if config == "A" else None
    b_cycles = MODE_CYCLES[config] if config == "B" else None
    a_command = _loop_command("A", a_cycles, board_out) if a_cycles is not None else None
    b_command = _loop_command("B", b_cycles, board_out) if b_cycles is not None else None

    governor_before: list[str] = []
    governor_during = ""
    governor_changed = False

    a_started = False
    b_started = False
    a_killed = False
    b_killed = False
    t_start_call_s: dict[str, float] | None = {} if config in ("A", "B") else None
    t_loop_start: float | None = None

    load_started = False
    traffic_procs: list[subprocess.Popen] = []
    t_trigger_iso = ""
    t_load_mono_ns_before: int | None = None
    t_load_mono_ns_after: int | None = None
    loadcheck_line = ""
    harness_ok = False
    exc_problems: list[str] = []

    stop_event = threading.Event()
    load_thread: threading.Thread | None = None

    def load_sequence(t_ref: float) -> None:
        nonlocal t_load_mono_ns_before, load_started, t_load_mono_ns_after, loadcheck_line
        remaining = (t_ref + load_at) - time.monotonic()
        if remaining > 0:
            stop_event.wait(remaining)
        if stop_event.is_set():
            return

        bar = "#" * 50
        print(f"{bar}\n###   LOAD ON:  network traffic + CNN   ###\n{bar}", flush=True)
        t_load_mono_ns_before = _read_clock_ns()
        if stop_event.is_set():
            return

        load_started = True
        h.run_adb(
            h.DUT_ID,
            f"bash {REPO}/benchmarks/realload/realload.sh start {TIER} demo_take{take}_{config} {board_out}/load {pc_ip}",
        )
        for traffic_mode in ("bulk", "ingest"):
            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(PC_TRAFFIC),
                    traffic_mode,
                    "--host",
                    dut_ip,
                    "--duration",
                    "300",
                    "--out",
                    str(raw_dir / f"pc_traffic_{traffic_mode}.json"),
                ]
            )
            traffic_procs.append(proc)

        t_load_mono_ns_after = _read_clock_ns()

        rem_check = (t_ref + check_at) - time.monotonic()
        if rem_check > 0:
            stop_event.wait(rem_check)
        if stop_event.is_set():
            return
        loadcheck_line = h.run_adb(
            h.DUT_ID,
            f"bash {REPO}/benchmarks/realload/realload.sh check {TIER}",
        ).strip()
        print(loadcheck_line, flush=True)

    try:
        # e. Sanity run for C
        if config == "C":
            h.RAW_DIR = raw_dir
            h.run_dual_benchmark(sample_count=20, stress_pct=0, tag="sanity_act_tuned", variant="act")
            time.sleep(3)

        # f. Governor read (all modes), set performance (A, B)
        gov_out = h.run_adb(h.DUT_ID, "cat /sys/devices/system/cpu/cpu[0-3]/cpufreq/scaling_governor")
        governor_before = [ln.strip() for ln in gov_out.splitlines() if ln.strip()]
        if config in ("A", "B"):
            h.run_adb(
                h.DUT_ID,
                "for g in /sys/devices/system/cpu/cpu[0-3]/cpufreq/scaling_governor; "
                "do echo performance | sudo -n tee $g >/dev/null; done",
            )
            governor_changed = True
            governor_during = "performance"
        else:
            governor_during = list(governor_before)

        # g. Start the Linux loop for A or B
        if config in ("A", "B"):
            if config == "A":
                t0 = time.monotonic()
                h.run_adb(h.DUT_ID, a_command)
                dt_a = time.monotonic() - t0
                t_start_call_s["A"] = round(dt_a, 4)
                a_started = True
                if dt_a > 5.0:
                    raise RuntimeError("loop start call blocked")
            if config == "B":
                t0 = time.monotonic()
                h.run_adb(h.DUT_ID, b_command)
                dt_b = time.monotonic() - t0
                t_start_call_s["B"] = round(dt_b, 4)
                b_started = True
                if dt_b > 5.0:
                    raise RuntimeError("loop start call blocked")

            t_loop_start = time.monotonic()
            time.sleep(2)
            if a_started and not h.run_adb(h.DUT_ID, "pgrep -f 'A_dem[o].csv'"):
                raise RuntimeError("A did not start")
            if b_started and not h.run_adb(h.DUT_ID, "pgrep -f 'B_dem[o].csv'"):
                raise RuntimeError("B did not start")
            if b_started:
                ps_out = h.run_adb(h.DUT_ID, "ps -eLo cls=,rtprio=,args= | grep 'B_dem[o].csv'")
                if not any(re.match(r"^FF\s+90\b", ln.strip()) for ln in ps_out.splitlines()):
                    raise RuntimeError("B is not SCHED_FIFO 90")

        # i. Run and wait
        if config in ("A", "B"):
            load_thread = threading.Thread(target=load_sequence, args=(t_loop_start,), daemon=True)
            load_thread.start()
            pat = "A_dem[o].csv" if config == "A" else "B_dem[o].csv"
            max_wait_s = MODE_CYCLES[config] * 0.010 + 60.0
            max_polls = int(max_wait_s // 5) + 1
            t_wait_start = time.monotonic()
            loop_ended = False
            for _ in range(max_polls):
                if not h.run_adb(h.DUT_ID, f"pgrep -f '{pat}'"):
                    loop_ended = True
                    break
                if time.monotonic() - t_wait_start >= max_wait_s:
                    break
                time.sleep(5)
            load_thread.join(timeout=60.0)
            if loop_ended:
                harness_ok = True
        else:
            def on_trigger() -> None:
                nonlocal t_trigger_iso, load_thread
                t_trigger_iso = time.strftime("%Y-%m-%dT%H:%M:%S")
                t_trig = time.monotonic()
                load_thread = threading.Thread(target=load_sequence, args=(t_trig,), daemon=True)
                load_thread.start()

            h._HOOKS["after_trigger"] = on_trigger
            h.RAW_DIR = raw_dir
            h.run_dual_benchmark(sample_count=C_TICKS, stress_pct=0, variant="act")
            if load_thread is not None:
                load_thread.join(timeout=60.0)
            harness_ok = True

    except SystemExit as exc:
        exc_problems.append(f"harness exited ({exc.code})")
    except KeyboardInterrupt:
        exc_problems.append("interrupted")
    except BaseException as exc:
        exc_problems.append(str(exc) or type(exc).__name__)
    finally:
        # k.1 Stop load thread & clear hook
        stop_event.set()
        if load_thread is not None:
            load_thread.join(timeout=15.0)
        h._HOOKS["after_trigger"] = None

        # k.2 Stop traffic & load
        for proc in traffic_procs:
            try:
                proc.terminate()
            except Exception:
                pass
        for proc in traffic_procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except Exception:
                    pass
            except Exception:
                pass

        if load_started:
            try:
                h.run_adb(h.DUT_ID, f"bash {REPO}/benchmarks/realload/realload.sh stop")
            except Exception as exc:
                print(f"WARNING: realload stop failed ({exc})")

        # k.3 Wait for or kill loops
        def _finish_loop(pat: str, use_sudo: bool) -> bool:
            if harness_ok:
                t_clean = time.monotonic()
                for _ in range(36):
                    if not h.run_adb(h.DUT_ID, f"pgrep -f '{pat}'"):
                        return False
                    if time.monotonic() - t_clean >= 180.0:
                        break
                    time.sleep(5)
            if h.run_adb(h.DUT_ID, f"pgrep -f '{pat}'"):
                kill_cmd = f"sudo -n pkill -f '{pat}'" if use_sudo else f"pkill -f '{pat}'"
                try:
                    h.run_adb(h.DUT_ID, kill_cmd)
                except Exception:
                    pass
                return True
            return False

        if a_started:
            a_killed = _finish_loop("A_dem[o].csv", False)
        if b_started:
            b_killed = _finish_loop("B_dem[o].csv", True)

        # k.4 Restore governor
        if config in ("A", "B") and governor_changed and governor_before:
            try:
                restore_cmd = "; ".join(
                    f"echo {gov} | sudo -n tee /sys/devices/system/cpu/cpu{idx}/cpufreq/scaling_governor >/dev/null"
                    for idx, gov in enumerate(governor_before)
                )
                h.run_adb(h.DUT_ID, restore_cmd)
            except Exception as exc:
                print(f"WARNING: governor restore failed ({exc})")

        # k.5 Pull board outputs
        board_local = raw_dir / "board"
        board_local.mkdir(parents=True, exist_ok=True)
        try:
            pull_res = subprocess.run(
                [h.ADB, "-s", h.DUT_ID, "pull", f"{board_out}/.", str(board_local)],
                capture_output=True,
                text=True,
            )
            if pull_res.returncode != 0:
                print(f"WARNING: adb pull returned {pull_res.returncode}: {pull_res.stderr.strip()}")
        except Exception as exc:
            print(f"WARNING: adb pull failed ({exc})")

        # k.6-7 Evaluate usability and write take_log.json
        problems = list(exc_problems)
        if not harness_ok and not exc_problems:
            problems.append(f"{config} loop did not end before timeout")
        if not loadcheck_line.startswith("LOADCHECK OK"):
            problems.append(f"loadcheck failed ({loadcheck_line or 'missing'})")
        if a_killed:
            problems.append("A loop killed")
        if b_killed:
            problems.append("B loop killed")
        if config == "A" and not (board_local / "A_demo.csv").exists():
            problems.append("missing A_demo.csv")
        if config == "B" and not (board_local / "B_demo.csv").exists():
            problems.append("missing B_demo.csv")

        usable = len(problems) == 0
        take_log = {
            "take": take,
            "config": config,
            "date_iso": date_iso,
            "dut_app": dut_app,
            "clock_method": clock_method,
            "mcu_triggered": config == "C",
            "load_tier": TIER,
            "load_at_s": load_at,
            "check_at_s": check_at,
            "t_trigger_iso": t_trigger_iso,
            "t_load_mono_ns_before": t_load_mono_ns_before,
            "t_load_mono_ns_after": t_load_mono_ns_after,
            "loadcheck_line": loadcheck_line,
            "governor_before": governor_before,
            "governor_during": governor_during,
            "a_cycles": a_cycles,
            "a_command": a_command,
            "a_killed": a_killed,
            "b_cycles": b_cycles,
            "b_command": b_command,
            "b_killed": b_killed,
            "t_start_call_s": t_start_call_s,
            "harness_tag": "0_act_tuned" if config == "C" else "",
            "usable": usable,
            "problems": problems,
        }
        (raw_dir / "take_log.json").write_text(json.dumps(take_log, indent=2) + "\n", encoding="utf-8")

        if usable:
            print(f"DEMO TAKE {take} {config} USABLE")
        else:
            print(f"DEMO TAKE {take} {config} NOT USABLE: {'; '.join(problems)}")

    return 0 if usable else 1


if __name__ == "__main__":
    raise SystemExit(main())
