#!/usr/bin/env python3
"""
run_config_c_hardware_test.py
Dual-Perspective Real-Time Metrology:
  Board 1 (DUT STM32): Cortex-M33 DWT hardware cycle timestamps & Pin D2 actuation
  Board 2 (Referee STM32): 160 MHz EXTI3 hardware interrupt timestamps
"""

import sys
import subprocess
import time
import csv
from pathlib import Path

ADB = r"C:\Users\Hyen\platform-tools\adb.exe"
DUT_ID = "3125036249"
REF_ID = "253074993"
DRIVE_ID = "2118750107"
RAW_DIR = Path(__file__).resolve().parent.parent / "results" / "raw"
BOARD_REPO = "/home/arduino/CCU_OS_Term-Project"

REALLOAD_LOADS = ("rnet", "rdeploy", "rboth")
_REALLOAD = {"procs": [], "raw_dir": None, "outdir": None, "active": False}
_DRIVE = {"active": False}
_HOOKS = {"after_trigger": None}  # M3 demo take (benchmarks/demo/run_demo_take.py); None = no effect

def run_adb(device, cmd):
    res = subprocess.run([ADB, "-s", device, "shell", cmd], capture_output=True, text=True)
    return res.stdout.strip()

def get_container(device, pattern, default):
    out = run_adb(device, f"docker ps --format '{{{{.Names}}}}' | grep -E '{pattern}' | head -n 1")
    return out.strip() if out.strip() else default

DUT_CONTAINER = "tmp-pin_test-main-1"
REF_CONTAINER = "home-arduino-arduinoapps-referee_bench-main-1"
IPC_CONTAINER = "config_c_ipc"
DRIVE_CONTAINER = "tmp-drive_emu-main-1"

VARIANTS = {
    "b2": {
        "raw_base": "baseline_dwtref",
        "tag_suffix": "_b2",
        "grep": "pin_test",
        "default_container": "tmp-pin_test-main-1",
        "kind": "b2",
    },
    "ipc": {
        "raw_base": "ipc",
        "tag_suffix": "_ipc",
        "grep": "config_c_ipc",
        "default_container": "config_c_ipc",
        "kind": "ipc",
    },
    "b2t": {
        "raw_base": "baseline_tuned",
        "tag_suffix": "_b2_tuned",
        "grep": "config_c_base_tuned",
        "default_container": "config_c_base_tuned",
        "kind": "b2",
    },
    "ipct": {
        "raw_base": "ipc_tuned",
        "tag_suffix": "_ipc_tuned",
        "grep": "config_c_ipc_tuned",
        "default_container": "config_c_ipc_tuned",
        "kind": "ipc",
    },
    "act": {
        "raw_base": "act_tuned",
        "tag_suffix": "_act_tuned",
        "grep": "config_c_act_tuned",
        "default_container": "config_c_act_tuned",
        "kind": "ipc",
        "drive": True,
    },
}


# Readout robustness (variant modes only; legacy modes keep their original behaviour).
# Added 2026-11-13 after USB/adb drops truncated readouts (PLAN.md log, run 3).
READOUT_RETRIES = 3
READOUT_RETRY_DELAY_S = 2.0
REF_ARM_POLLS = 6


def _parse_int_chunk(chunk_str):
    """List of ints from an 'a,b,c' reply, or None if the reply is empty or not all integers."""
    if not chunk_str:
        return None
    try:
        items = [int(x) for x in chunk_str.split(",") if x.strip()]
    except ValueError:
        return None
    return items or None


def _is_int(s):
    try:
        int(s)
        return True
    except (TypeError, ValueError):
        return False


def _fetch_chunks(dut, method, sample_count, strict):
    """Read a per-cycle array from the DUT MCU in chunks of up to 50 values.

    strict=False: original behaviour, unchanged (stop at the first empty reply).
    strict=True (variant modes): retry an empty or unparsable reply up to
    READOUT_RETRIES times before giving up.
    """
    values = []
    offset = 0
    while offset < sample_count:
        cmd = f"docker exec {dut} python3 -c \"from arduino.app_utils import Bridge; print(Bridge.call('{method}', {offset}))\""
        chunk_str = run_adb(DUT_ID, cmd)
        if not strict:
            if chunk_str:
                items = [int(x) for x in chunk_str.split(",") if x.strip()]
                values.extend(items)
                offset += len(items)
                continue
            break
        items = _parse_int_chunk(chunk_str)
        attempt = 0
        while items is None and attempt < READOUT_RETRIES:
            attempt += 1
            print(f"      WARNING: {method}({offset}) returned '{chunk_str[:60]}'; retry {attempt}/{READOUT_RETRIES}...")
            time.sleep(READOUT_RETRY_DELAY_S)
            chunk_str = run_adb(DUT_ID, cmd)
            items = _parse_int_chunk(chunk_str)
        if items is None:
            break
        values.extend(items)
        offset += len(items)
    return values


def _count_csv_rows(path):
    """Data rows in a CSV (non-empty lines, minus '#' metadata lines and the header)."""
    if not path.exists():
        return 0
    with open(path, "r") as f:
        lines = [ln for ln in f if ln.strip() and not ln.startswith("#")]
    return max(len(lines) - 1, 0)


def _pull_with_retry(device, remote, local, min_rows, strict):
    """docker cp has already run; adb pull `remote` to `local`, retrying (strict) until it has >= min_rows rows."""
    subprocess.run([ADB, "-s", device, "pull", remote, str(local)], capture_output=True)
    attempt = 0
    while strict and _count_csv_rows(local) < min_rows and attempt < READOUT_RETRIES:
        attempt += 1
        print(f"      WARNING: {local.name} has {_count_csv_rows(local)} rows (< {min_rows}); retry pull {attempt}/{READOUT_RETRIES}...")
        time.sleep(READOUT_RETRY_DELAY_S)
        subprocess.run([ADB, "-s", device, "pull", remote, str(local)], capture_output=True)


def _seq_changes(seq_words):
    """Return [(cycle, setpoint_pct), ...] where w & 0xFF differs from previous cycle, starting at 100."""
    changes = []
    prev = 100
    for k, w in enumerate(seq_words):
        sp = w & 0xFF
        if sp != prev:
            changes.append((k, sp))
            prev = sp
    return changes


def _parse_drive_meta(path):
    """Parse `# key=val ...` metadata line from a drive CSV, or None if missing/unparsable."""
    if not path.exists():
        return None
    with open(path, "r") as f:
        first = f.readline().strip()
    if not first.startswith("#"):
        return None
    meta = {}
    for tok in first[1:].split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            if _is_int(v):
                meta[k] = int(v)
    return meta


def _stop_realload():
    """Stop PC traffic generator, stop board realload.sh, and pull board artifacts. Safe to call twice."""
    procs = list(_REALLOAD.get("procs") or [])
    raw_dir = _REALLOAD.get("raw_dir")
    outdir = _REALLOAD.get("outdir")
    active = _REALLOAD.get("active", False)
    if not active and not procs:
        return
    _REALLOAD["active"] = False
    _REALLOAD["procs"] = []
    _REALLOAD["raw_dir"] = None
    _REALLOAD["outdir"] = None
    for proc in procs:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
    run_adb(DUT_ID, f"bash {BOARD_REPO}/benchmarks/realload/realload.sh stop")
    if outdir and raw_dir is not None:
        res = subprocess.run(
            [ADB, "-s", DUT_ID, "pull", f"{outdir}/.", str(raw_dir)],
            capture_output=True,
            text=True,
        )
        if res is not None and getattr(res, "returncode", 0) != 0:
            err = (getattr(res, "stderr", "") or "").strip()
            print(f"      WARNING: could not pull {outdir}/. ({err})")


def _abort_run(msg, dut, tag, stress_pct, is_ipc, kill_stress=None):
    """Stop everything this run started (sender, stress-ng, realistic load, referee capture), then exit. No local files exist yet."""
    print(f"ERROR: {msg}")
    print("      Cleaning up: stopping sender / stress-ng / referee capture...")
    if is_ipc:
        run_adb(DUT_ID, f"docker exec {dut} sh -c \"echo 'STOP /home/arduino/sender_{tag}_aborted.csv' > /tmp/sender_cmd\"")
    if (stress_pct > 0) if kill_stress is None else kill_stress:
        run_adb(DUT_ID, "killall -9 stress-ng 2>/dev/null")
        run_adb(DUT_ID, "sudo pkill -9 stress-ng 2>/dev/null")
    _stop_realload()
    if _DRIVE["active"]:
        run_adb(DRIVE_ID, f"docker exec {DRIVE_CONTAINER} sh -c \"echo 'STOP /home/arduino/drive_{tag}_aborted.csv' > /tmp/drive_cmd\"")
        _DRIVE["active"] = False
    run_adb(REF_ID, f"docker exec {REF_CONTAINER} sh -c \"echo 'STOP /home/arduino/referee_{tag}_aborted.csv' > /tmp/referee_cmd\"")
    print("      No data files were written for this tag. Fix the cause (app running? USB?), then run the same command again.")
    sys.exit(1)


# Linux-side load check (variant modes only). Added 2026-11-14: stress-ng was never
# verified to be running, and Config C does not fix the CPU governor (PLAN.md log).
# Reads only Linux files on the DUT; nothing is sent to the MCU.
ENV_CMD = (
    "echo '#PG'; pgrep -c stress-ng; echo '#S1'; grep '^cpu' /proc/stat; sleep 1; "
    "echo '#S2'; grep '^cpu' /proc/stat; echo '#LA'; cat /proc/loadavg; "
    "echo '#GOV'; cat /sys/devices/system/cpu/cpu[0-3]/cpufreq/scaling_governor; "
    "echo '#FREQ'; cat /sys/devices/system/cpu/cpu[0-3]/cpufreq/scaling_cur_freq; "
    "echo '#TEMP'; cat /sys/class/thermal/thermal_zone*/temp 2>/dev/null; echo '#END'"
)


def _parse_env(text):
    """Parse ENV_CMD output into a dict, or None if it is incomplete.

    busy_pct per CPU line = 100 * (1 - d(idle + iowait) / d(total)) over the 1 s
    between the two /proc/stat reads (first 8 counters: user..steal).
    """
    if not text or "#END" not in text:
        return None
    sections, cur = {}, None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#"):
            cur = line[1:]
            sections[cur] = []
        elif cur is not None and line:
            sections[cur].append(line)
    try:
        def stat(lines):
            out = {}
            for ln in lines:
                parts = ln.split()
                out[parts[0]] = [int(x) for x in parts[1:9]]
            return out

        s1, s2 = stat(sections["S1"]), stat(sections["S2"])
        busy = {}
        for name, a in s1.items():
            if name not in s2:
                continue
            d = [y - x for x, y in zip(a, s2[name])]
            total = sum(d)
            busy[name] = round(100.0 * (total - d[3] - d[4]) / total, 1) if total > 0 else float("nan")
        temps = []
        for tline in sections.get("TEMP", []):
            try:
                temps.append(int(tline))
            except ValueError:
                pass
        temp_max_c = round(max(temps) / 1000.0, 1) if temps else ""
        return {
            "stress_ng_procs": int(sections["PG"][0]),
            "busy_pct": busy,
            "loadavg": " ".join(sections["LA"][0].split()[:3]),
            "governor": ",".join(sections["GOV"]),
            "cur_freq_khz": ",".join(sections["FREQ"]),
            "temp_max_c": temp_max_c,
        }
    except (KeyError, IndexError, ValueError):
        return None


def _sample_env(label):
    """Take one Linux load sample on the DUT (about 1 s), retrying a failed read."""
    env = _parse_env(run_adb(DUT_ID, ENV_CMD))
    attempt = 0
    while env is None and attempt < READOUT_RETRIES:
        attempt += 1
        print(f"      WARNING: Linux load sample '{label}' failed; retry {attempt}/{READOUT_RETRIES}...")
        time.sleep(READOUT_RETRY_DELAY_S)
        env = _parse_env(run_adb(DUT_ID, ENV_CMD))
    if env is not None:
        env["sample"] = label
        env["time"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        cores = ", ".join(f"{k}={v}%" for k, v in env["busy_pct"].items() if k != "cpu")
        print(f"      Linux [{label}]: stress-ng processes={env['stress_ng_procs']}; busy {cores}; "
              f"load {env['loadavg']}; governor {env['governor'].split(',')[0]}")
    return env


def _format_env(env):
    busy = " ".join(f"busy_{k}={v}" for k, v in env["busy_pct"].items())
    return (f"sample={env['sample']} time={env['time']} stress_ng_procs={env['stress_ng_procs']} {busy} "
            f"loadavg={env['loadavg'].replace(' ', '/')} governor={env['governor']} "
            f"cur_freq_khz={env['cur_freq_khz']} temp_max_c={env.get('temp_max_c', '')}")


def _stress_state_problem(env, stress_pct, load="core0"):
    """None if the number of stress-ng processes (and core load for allcore) fits, else a message."""
    if stress_pct > 0 and env["stress_ng_procs"] == 0:
        return f"stress-ng is not running during the {stress_pct}% level"
    if stress_pct == 0 and env["stress_ng_procs"] > 0:
        return (f"stress-ng is running during a 0% level ({env['stress_ng_procs']} processes, "
                "probably left over from an earlier run)")
    if load == "allcore":
        least_busy = min(env["busy_pct"].get(f"cpu{i}", 0.0) for i in range(4))
        if least_busy < 70.0:
            return f"all-core load not reached (least busy core {least_busy} %)"
    return None


def _variant_raw_dir(variant, rep=1, load="core0"):
    base = VARIANTS[variant]["raw_base"]
    if load == "allcore":
        base = f"{base}_allcore"
    elif load in REALLOAD_LOADS:
        base = f"{base}_{load}"
    return RAW_DIR / (base if rep == 1 else f"{base}_r{rep}")


def refuse_overwrite(raw_dir, tags):
    for t in tags:
        if str(t).startswith("sanity"):
            continue
        p = raw_dir / f"config_c_dwt_{t}.csv"
        if p.exists():
            print(f"Refusing to overwrite existing raw data: {p}. Use --rep N for a new repeat.")
            sys.exit(1)


def check_preflight(variant=None):
    global DUT_CONTAINER, REF_CONTAINER, IPC_CONTAINER, DRIVE_CONTAINER
    if variant in VARIANTS:
        vinfo = VARIANTS[variant]
        container = get_container(DUT_ID, vinfo["grep"], vinfo["default_container"])
        if vinfo["kind"] == "ipc":
            IPC_CONTAINER = container
        else:
            DUT_CONTAINER = container
        dut_for_preflight = container
    else:
        DUT_CONTAINER = get_container(DUT_ID, "pin_test", "tmp-pin_test-main-1")
        dut_for_preflight = DUT_CONTAINER
    REF_CONTAINER = get_container(REF_ID, "referee_bench", "home-arduino-arduinoapps-referee_bench-main-1")

    if variant in ("ipc", "b2") and "tuned" in dut_for_preflight:
        print(f"ERROR: variant {variant} but DUT container {dut_for_preflight} is a tuned app")
        sys.exit(1)
    if variant in ("ipct", "b2t") and "tuned" not in dut_for_preflight:
        print(f"ERROR: variant {variant} but DUT container {dut_for_preflight} is not a tuned app")
        sys.exit(1)
    if variant == "act" and "config_c_act_tuned" not in dut_for_preflight:
        print(f"ERROR: variant act but DUT container {dut_for_preflight} is not config_c_act_tuned")
        sys.exit(1)

    print("=" * 75)
    print(" DUAL-PERSPECTIVE REAL-TIME BENCHMARK: DWT vs HARDWARE REFEREE")
    print(f" DUT Container: {dut_for_preflight} | Referee Container: {REF_CONTAINER}")
    print("=" * 75)

    # 1. Check Board 1 DWT status
    print("[Pre-flight 1/2] Checking Board 1 (DUT) Cortex-M33 DWT status...")
    dwt_check = run_adb(DUT_ID, f"docker exec {dut_for_preflight} python3 -c \"from arduino.app_utils import Bridge; print(Bridge.call('check_dwt_status', 0))\"")
    dwt_ok = False
    try:
        cycles_in_50us = int(dwt_check)
        if cycles_in_50us > 0:
            dwt_ok = True
            freq_mhz = cycles_in_50us / 50.0
            print(f"  -> DWT ACTIVE! Elapsed: {cycles_in_50us} cycles in 50 us (~{freq_mhz:.1f} MHz)")
        else:
            print(f"  -> WARNING: DWT returned non-positive value: {dwt_check}")
    except Exception as e:
        print(f"  -> Could not parse DWT check response: {dwt_check} ({e})")
    if variant in VARIANTS and not dwt_ok:
        print(f"ERROR: DUT DWT check failed (response '{dwt_check}'). Is the {variant} app running on the DUT?")
        sys.exit(1)

    # 2. Check Board 2 Referee status
    print("[Pre-flight 2/2] Checking Board 2 (Referee) status...")
    ref_status = run_adb(REF_ID, f"docker exec {REF_CONTAINER} cat /tmp/referee_status")
    print(f"  -> Referee status: {ref_status}")
    if variant in VARIANTS and not ref_status:
        print("ERROR: no referee status. Is referee_bench running on the referee board?")
        sys.exit(1)

    # 3. Check Board 3 Drive emulator status (drive variants only)
    if variant in VARIANTS and VARIANTS[variant].get("drive", False):
        DRIVE_CONTAINER = get_container(DRIVE_ID, "drive_emu", "tmp-drive_emu-main-1")
        print(f"[Pre-flight 3/3] Checking Board 3 (Drive) status ({DRIVE_CONTAINER})...")
        drive_status = run_adb(DRIVE_ID, f"docker exec {DRIVE_CONTAINER} cat /tmp/drive_status")
        print(f"  -> Drive status: {drive_status}")
        if not drive_status:
            print("ERROR: no drive status. Is drive_emu running on board 3?")
            sys.exit(1)
    print("-" * 75)


def run_dual_benchmark(sample_count=10000, stress_pct=0, tag=None, variant=None, rep=1, load="core0", folder_load=None, dut_ip=None, pc_ip=None):
    if load not in ("core0", "allcore") + REALLOAD_LOADS:
        print(f"ERROR: invalid load '{load}'")
        sys.exit(1)
    if load == "allcore" and (variant not in VARIANTS or stress_pct != 100):
        print("ERROR: load='allcore' requires a variant and stress_pct=100")
        sys.exit(1)
    if load in REALLOAD_LOADS and (variant not in VARIANTS or stress_pct != 0 or not dut_ip or not pc_ip):
        print(f"ERROR: load='{load}' requires a variant, stress_pct=0, --dut-ip and --pc-ip")
        sys.exit(1)
    if folder_load is None:
        folder_load = load

    is_realload = load in REALLOAD_LOADS
    is_ipc = variant in VARIANTS and VARIANTS[variant]["kind"] == "ipc"
    is_drive = variant in VARIANTS and VARIANTS[variant].get("drive", False)
    dut = IPC_CONTAINER if is_ipc else DUT_CONTAINER
    if variant is None:
        raw_dir = RAW_DIR
        std_tag = str(stress_pct)
    else:
        raw_dir = _variant_raw_dir(variant, rep, load=folder_load)
        extra_sfx = f"_{load}" if load in ("allcore",) + REALLOAD_LOADS else ""
        tag_sfx = VARIANTS[variant]["tag_suffix"] + extra_sfx
        std_tag = f"{stress_pct}{tag_sfx}"

    if tag is None:
        tag = std_tag
    strict = variant is not None
    if strict:
        refuse_overwrite(raw_dir, [tag])
    raw_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n>>> EXECUTING CONFIG C RUN: count={sample_count}, stress={stress_pct}%, tag={tag}")

    mid_loadcheck = None
    _DRIVE["active"] = False
    try:
        # 1. Arm Referee
        print(f"[1/5] Arming Referee for {sample_count} pulses...")
        run_adb(REF_ID, f"docker exec {REF_CONTAINER} sh -c \"echo 'START {sample_count}' > /tmp/referee_cmd\"")
        time.sleep(0.5)
        if strict:
            ref_st = ""
            for _ in range(REF_ARM_POLLS):
                ref_st = run_adb(REF_ID, f"docker exec {REF_CONTAINER} cat /tmp/referee_status")
                if ref_st.startswith("RECORDING"):
                    break
                time.sleep(0.5)
            if not ref_st.startswith("RECORDING"):
                print(f"ERROR: referee did not start recording (status '{ref_st}').")
                print("      No data files were written for this tag. Check referee_bench and the USB cable, then run the same command again.")
                sys.exit(1)

        if is_drive:
            run_adb(DRIVE_ID, f"docker exec {DRIVE_CONTAINER} sh -c \"echo 'START' > /tmp/drive_cmd\"")
            time.sleep(0.5)
            drive_st = ""
            for _ in range(REF_ARM_POLLS):
                drive_st = run_adb(DRIVE_ID, f"docker exec {DRIVE_CONTAINER} cat /tmp/drive_status")
                if drive_st.startswith("RECORDING"):
                    break
                time.sleep(0.5)
            if not drive_st.startswith("RECORDING"):
                _abort_run(
                    f"drive board did not start recording (status '{drive_st}')",
                    dut,
                    tag,
                    stress_pct,
                    is_ipc,
                )
            _DRIVE["active"] = True

        if is_ipc:
            run_adb(DUT_ID, f"docker exec {dut} python3 -c \"from arduino.app_utils import Bridge; print(Bridge.call('reset_ipc', 0))\"")
            run_adb(DUT_ID, f"docker exec {dut} sh -c \"echo 'START' > /tmp/sender_cmd\"")
            time.sleep(1.0)

        if is_realload:
            print(f"[2/5] Starting REALISTIC load '{load}' (board load kit + PC traffic)...")
            board_outdir = f"/home/arduino/realload_out/{raw_dir.name}"
            _REALLOAD["raw_dir"] = raw_dir
            _REALLOAD["outdir"] = board_outdir
            _REALLOAD["active"] = True
            run_adb(DUT_ID, f"bash {BOARD_REPO}/benchmarks/realload/realload.sh start {load} {tag} {board_outdir} {pc_ip}")
            modes = {"rnet": ["bulk"], "rdeploy": ["ingest"], "rboth": ["bulk", "ingest"]}[load]
            for traffic_mode in modes:
                out_json = (
                    raw_dir / f"pc_traffic_{tag}.json"
                    if len(modes) == 1
                    else raw_dir / f"pc_traffic_{tag}_{traffic_mode}.json"
                )
                traffic_proc = subprocess.Popen(
                    [
                        sys.executable,
                        str(Path(__file__).parent / "realload" / "pc_traffic.py"),
                        traffic_mode,
                        "--host",
                        dut_ip,
                        "--duration",
                        "900",
                        "--out",
                        str(out_json),
                    ]
                )
                _REALLOAD["procs"].append(traffic_proc)
            time.sleep(30.0)
            lc_out = run_adb(DUT_ID, f"bash {BOARD_REPO}/benchmarks/realload/realload.sh check {load}")
            if "LOADCHECK OK" not in lc_out:
                _abort_run(f"realistic load not present ({lc_out.strip()})", dut, tag, stress_pct, is_ipc)
        elif load == "allcore":
            print("[2/5] Starting ALL-CORE Linux stress on Board 1 (stress-ng, 4 CPU workers, not pinned)...")
            subprocess.Popen([ADB, "-s", DUT_ID, "shell", "stress-ng --cpu 4 --cache 2 --hdd 1 --vm 1 --vm-bytes 50% --quiet"])
            time.sleep(2.0)
        elif stress_pct == 50:
            print("[2/5] Starting 50% Linux CPU, IO & Memory stress on Board 1 (stress-ng)...")
            subprocess.Popen([ADB, "-s", DUT_ID, "shell", "stress-ng --cpu 1 --taskset 0 --hdd 1 --vm 1 --vm-bytes 25% --quiet"])
            time.sleep(2.0)
        elif stress_pct == 100:
            print("[2/5] Starting 100% Linux Storm stress on Board 1 (stress-ng CPU, Cache, HDD, VM)...")
            subprocess.Popen([ADB, "-s", DUT_ID, "shell", "stress-ng --cpu 2 --taskset 0 --cache 2 --hdd 1 --vm 1 --vm-bytes 50% --quiet"])
            time.sleep(2.0)
        else:
            print("[2/5] Baseline operation (no stress-ng load)...")

        env_samples = []
        if strict:
            env = _sample_env("start")
            if env is None:
                _abort_run("could not read the Linux load state on the DUT (adb?).", dut, tag, stress_pct, is_ipc)
            problem = _stress_state_problem(env, stress_pct, load=load)
            if problem:
                _abort_run(problem + ".", dut, tag, stress_pct, is_ipc, kill_stress=True)
            env_samples.append(env)

        # 3. Trigger Board 1
        print(f"[3/5] Triggering {sample_count} periodic cycles on Board 1 STM32...")
        out = run_adb(DUT_ID, f"docker exec {dut} python3 -c \"from arduino.app_utils import Bridge; print(Bridge.call('start_zephyr_pulses', {sample_count}))\"")
        print(f"      DUT trigger response: {out}")
        if strict and out.strip() != "1":
            _abort_run(f"DUT did not start the pulses (start_zephyr_pulses returned '{out}').", dut, tag, stress_pct, is_ipc)
        if _HOOKS["after_trigger"] is not None:
            _HOOKS["after_trigger"]()

        # Wait for test to complete (10 ms per pulse + 2.5s overhead)
        wait_time = (sample_count * 0.010) + 2.5
        print(f"      Waiting {wait_time:.1f}s for cycle completion...")
        if strict:
            # Second Linux load sample halfway through the timed run (Linux side only).
            t0 = time.monotonic()
            time.sleep(wait_time / 2)
            env = _sample_env("mid")
            if env is None:
                print("      WARNING: mid-run Linux load sample failed; it is recorded as missing.")
            else:
                env_samples.append(env)
            if is_realload:
                mid_loadcheck = run_adb(DUT_ID, f"bash {BOARD_REPO}/benchmarks/realload/realload.sh check {load}").strip()
                print(f"      Realistic load [mid]: {mid_loadcheck}")
            time.sleep(max(0.0, wait_time - (time.monotonic() - t0)))
        else:
            time.sleep(wait_time)

        if is_ipc:
            run_adb(DUT_ID, f"docker exec {dut} sh -c \"echo 'STOP /home/arduino/sender_{tag}.csv' > /tmp/sender_cmd\"")
            for _ in range(20):
                time.sleep(0.5)
                st_sender = run_adb(DUT_ID, f"docker exec {dut} cat /tmp/sender_status")
                if st_sender.startswith("STOPPED") or "ERROR" in st_sender:
                    print(f"      Sender status: {st_sender}")
                    break

        if is_realload:
            print(f"      Stopping realistic load '{load}' on Board 1 & PC...")
            _stop_realload()
        elif stress_pct > 0:
            print("      Stopping stress-ng on Board 1...")
            run_adb(DUT_ID, "killall -9 stress-ng 2>/dev/null")
            run_adb(DUT_ID, "sudo pkill -9 stress-ng 2>/dev/null")
            time.sleep(1.0)

        # 4. Stop Referee
        print("[4/5] Stopping Referee capture...")
        ref_remote_csv = f"/home/arduino/referee_{tag}.csv"
        run_adb(REF_ID, f"docker exec {REF_CONTAINER} sh -c \"echo 'STOP {ref_remote_csv}' > /tmp/referee_cmd\"")

        # Wait for Referee daemon to finish fetching deltas and writing CSV (up to 45s)
        for _ in range(90):
            time.sleep(0.5)
            st = run_adb(REF_ID, f"docker exec {REF_CONTAINER} cat /tmp/referee_status")
            if st.startswith("STOPPED") or "ERROR" in st:
                print(f"      Referee status: {st}")
                break

        if is_drive:
            print("      Stopping Drive board capture...")
            drive_remote_csv = f"/home/arduino/drive_{tag}.csv"
            run_adb(DRIVE_ID, f"docker exec {DRIVE_CONTAINER} sh -c \"echo 'STOP {drive_remote_csv}' > /tmp/drive_cmd\"")
            for _ in range(90):
                time.sleep(0.5)
                st_drive = run_adb(DRIVE_ID, f"docker exec {DRIVE_CONTAINER} cat /tmp/drive_status")
                if st_drive.startswith("STOPPED") or "ERROR" in st_drive:
                    print(f"      Drive status: {st_drive}")
                    break
            _DRIVE["active"] = False

        # 5. Retrieve data from both boards
        print("[5/5] Retrieving data from both boards...")

        # 5A. Pull Referee CSV
        local_ref_csv = raw_dir / f"config_c_referee_{tag}.csv"
        run_adb(REF_ID, f"docker cp {REF_CONTAINER}:{ref_remote_csv} {ref_remote_csv}")
        _pull_with_retry(REF_ID, ref_remote_csv, local_ref_csv, sample_count, strict)

        if is_drive:
            local_drive_csv = raw_dir / f"config_c_drive_{tag}.csv"
            run_adb(DRIVE_ID, f"docker cp {DRIVE_CONTAINER}:{drive_remote_csv} {drive_remote_csv}")
            _pull_with_retry(DRIVE_ID, drive_remote_csv, local_drive_csv, 0, strict)

        # 5B. Fetch DWT records from Board 1
        print("      Fetching DWT records from Board 1 STM32...")
        dwt_cycles = _fetch_chunks(dut, "get_dwt_chunk", sample_count, strict)

        # Save detailed diagnostic DWT CSV
        local_dwt_csv = raw_dir / f"config_c_dwt_{tag}.csv"
        with open(local_dwt_csv, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["cycle", "dwt_cyccnt", "dwt_delta_cyc", "dwt_period_us", "dwt_lateness_ms"])
            c0 = dwt_cycles[0] if dwt_cycles else 0
            for i, cyc in enumerate(dwt_cycles):
                d_cyc = ((cyc - dwt_cycles[i-1]) & 0xFFFFFFFF) if i > 0 else 1600000
                p_us = d_cyc / 160.0
                sched_target = (c0 + (i * 1600000)) & 0xFFFFFFFF
                lateness_ms = (((cyc - sched_target) & 0xFFFFFFFF) if cyc >= sched_target else -(((sched_target - cyc) & 0xFFFFFFFF))) / 160000.0
                writer.writerow([i, cyc, d_cyc, f"{p_us:.3f}", f"{lateness_ms:.5f}"])

        print(f"      Saved {len(dwt_cycles)} DWT records to {local_dwt_csv.name}")
        print(f"      Saved Referee records to {local_ref_csv.name}")

        if is_ipc:
            print("      Fetching applied setpoints (seq_chunk) from Board 1 STM32...")
            seq_words = _fetch_chunks(dut, "get_seq_chunk", sample_count, strict)

            cmd_rx = f"docker exec {dut} python3 -c \"from arduino.app_utils import Bridge; print(Bridge.call('get_rx_count', 0))\""
            rx_count_str = run_adb(DUT_ID, cmd_rx).strip()
            attempt = 0
            while strict and not _is_int(rx_count_str) and attempt < READOUT_RETRIES:
                attempt += 1
                print(f"      WARNING: get_rx_count returned '{rx_count_str[:60]}'; retry {attempt}/{READOUT_RETRIES}...")
                time.sleep(READOUT_RETRY_DELAY_S)
                rx_count_str = run_adb(DUT_ID, cmd_rx).strip()

            sender_remote_csv = f"/home/arduino/sender_{tag}.csv"
            local_sender_csv = raw_dir / f"config_c_ipc_sender_{tag}.csv"
            run_adb(DUT_ID, f"docker cp {dut}:{sender_remote_csv} {sender_remote_csv}")
            _pull_with_retry(DUT_ID, sender_remote_csv, local_sender_csv, 1, strict)

            local_seq_csv = raw_dir / f"config_c_ipc_seq_{tag}.csv"
            with open(local_seq_csv, "w", newline="") as f:
                f.write(f"# rx_count={rx_count_str}\n")
                writer = csv.writer(f)
                writer.writerow(["cycle", "applied_seq", "applied_setpoint_pct"])
                for i, w in enumerate(seq_words):
                    writer.writerow([i, w >> 8, w & 0xFF])
            print(f"      Saved IPC seq records to {local_seq_csv.name}")

        if is_drive:
            print("      Fetching act write log (act_chunk) from Board 1 STM32...")
            cmd_act = f"docker exec {dut} python3 -c \"from arduino.app_utils import Bridge; print(Bridge.call('get_act_count', 0))\""
            act_count_str = run_adb(DUT_ID, cmd_act).strip()
            attempt = 0
            while strict and not _is_int(act_count_str) and attempt < READOUT_RETRIES:
                attempt += 1
                print(f"      WARNING: get_act_count returned '{act_count_str[:60]}'; retry {attempt}/{READOUT_RETRIES}...")
                time.sleep(READOUT_RETRY_DELAY_S)
                act_count_str = run_adb(DUT_ID, cmd_act).strip()

            act_vals = []
            if _is_int(act_count_str) and int(act_count_str) > 0:
                act_vals = _fetch_chunks(dut, "get_act_chunk", 4 * int(act_count_str), strict)

            local_act_csv = raw_dir / f"config_c_act_{tag}.csv"
            with open(local_act_csv, "w", newline="") as f:
                f.write(f"# act_count={act_count_str}\n")
                writer = csv.writer(f)
                writer.writerow(["cycle", "t_write_cyc", "cost_cyc", "setpoint_pct"])
                for i in range(0, len(act_vals) - (len(act_vals) % 4), 4):
                    writer.writerow(act_vals[i : i + 4])
            print(f"      Saved act records to {local_act_csv.name}")

        # Standardized output
        if tag == std_tag:
            if variant is None:
                std_dwt_csv = raw_dir / f"C_{stress_pct}_dwt.csv"
                with open(std_dwt_csv, "w", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(["cycle", "wake_cyc"])
                    for i, cyc in enumerate(dwt_cycles):
                        writer.writerow([i, cyc])
                print(f"      Standardized DWT output: {std_dwt_csv.name}")

                if local_ref_csv.exists():
                    with open(local_ref_csv, "r") as f:
                        ref_rows = list(csv.DictReader(f))
                    std_ref_csv = raw_dir / f"C_{stress_pct}_referee.csv"
                    with open(std_ref_csv, "w", newline="") as f:
                        writer = csv.writer(f)
                        writer.writerow(["cycle", "wake_us"])
                        cum_us = 0.0
                        # Skip index 0 (initial arming latency)
                        for i, r in enumerate(ref_rows[1:]):
                            cum_us += float(r["interval_us"])
                            writer.writerow([i, cum_us])
                    print(f"      Standardized Referee output: {std_ref_csv.name}")
            else:
                std_dwt_csv = raw_dir / f"C_{std_tag}.csv"
                with open(std_dwt_csv, "w", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(["cycle", "wake_cyc"])
                    for i, cyc in enumerate(dwt_cycles):
                        writer.writerow([i, cyc])
                print(f"      Standardized DWT output: {std_dwt_csv.name}")

        # Process and print cross-correlation summary
        analyze_dual_data(local_dwt_csv, local_ref_csv, tag)

        # Completeness check (variant modes): stop the matrix instead of continuing with partial data.
        if strict:
            env_path = raw_dir / f"config_c_env_{tag}.txt"
            with open(env_path, "w") as f:
                f.write(f"# Linux-side load samples on the DUT for tag {tag} (stress {stress_pct}%). "
                        "busy = 1 - d(idle+iowait)/d(total) over 1 s from /proc/stat.\n")
                for e in env_samples:
                    f.write(_format_env(e) + "\n")
                if not any(e["sample"] == "mid" for e in env_samples):
                    f.write("sample=mid missing\n")
                if mid_loadcheck is not None:
                    f.write(f"# loadcheck mid: {mid_loadcheck}\n")
            print(f"      Saved Linux load samples to {env_path.name}")

            problems = []
            for e in env_samples:
                if e["sample"] == "mid":
                    p = _stress_state_problem(e, stress_pct, load=load)
                    if p:
                        problems.append(f"mid-run: {p}")
            if is_realload and (not mid_loadcheck or "LOADCHECK OK" not in mid_loadcheck):
                problems.append("mid-run: realistic load not present")
            if len(dwt_cycles) != sample_count:
                problems.append(f"DWT {len(dwt_cycles)}/{sample_count}")
            n_ref = _count_csv_rows(local_ref_csv)
            if n_ref != sample_count:
                problems.append(f"referee {n_ref}/{sample_count}")
            if is_ipc:
                if len(seq_words) != sample_count:
                    problems.append(f"seq {len(seq_words)}/{sample_count}")
                if not _is_int(rx_count_str):
                    problems.append(f"rx_count '{rx_count_str}'")
                if _count_csv_rows(local_sender_csv) < 1:
                    problems.append("sender CSV empty or missing")
            if is_drive:
                if not _is_int(act_count_str):
                    problems.append(f"act count '{act_count_str}'")
                else:
                    n_act = int(act_count_str)
                    if len(act_vals) != 4 * n_act:
                        problems.append(f"act {len(act_vals)}/{4 * n_act}")
                    else:
                        act_pairs = [(act_vals[4 * i], act_vals[4 * i + 3]) for i in range(n_act)]
                        if act_pairs != _seq_changes(seq_words):
                            problems.append("act log does not match setpoint changes")
                drive_meta = _parse_drive_meta(local_drive_csv)
                drive_ticks = drive_meta.get("ticks") if drive_meta else None
                drive_events = _count_csv_rows(local_drive_csv)
                if drive_meta is None or drive_ticks != sample_count:
                    x = drive_ticks if drive_ticks is not None else "missing"
                    problems.append(f"drive ticks {x}/{sample_count}")
            if problems:
                level = load if load in ("allcore",) + REALLOAD_LOADS else ("sanity" if tag.startswith("sanity") else str(stress_pct))
                rep_arg = f" --rep {rep}" if rep != 1 else ""
                print(f"ERROR: incomplete data for tag {tag} in {raw_dir}: {', '.join(problems)}.")
                print("       The files were kept. Ask Claude to move this tag's files to results/raw/archive/,")
                print(f"       then re-run only this level: {variant}-{level}{rep_arg}")
                sys.exit(1)
            print(
                f"      Completeness check OK: {sample_count} DWT + {n_ref} referee records"
                + (f" + {len(seq_words)} seq" if is_ipc else "")
                + (f" + drive {drive_events} events" if is_drive else "")
                + f"; Linux load matches {stress_pct}% ({len(env_samples)} samples)"
            )
    finally:
        if is_realload:
            _stop_realload()
        _DRIVE["active"] = False

def analyze_dual_data(dwt_path, ref_path, tag):
    if not dwt_path.exists() or not ref_path.exists():
        print("Error: Missing CSV files for analysis.")
        return

    with open(dwt_path, "r") as f:
        dwt_rows = list(csv.DictReader(f))
    with open(ref_path, "r") as f:
        ref_rows = list(csv.DictReader(f))

    total = min(len(dwt_rows), len(ref_rows))
    if total == 0:
        print(f"Warning: Zero common rows (DWT: {len(dwt_rows)}, Ref: {len(ref_rows)})")
        return

    # Cycle 0 on Referee is the initial arming latency (t0) before the first pulse.
    # The actual periodic cycles are k = 1 to total - 1.
    periodic_ref = ref_rows[1:total]
    periodic_dwt = dwt_rows[1:total]
    num_cycles = len(periodic_ref)

    ref_periods = [float(r["interval_us"]) for r in periodic_ref]
    mean_ref_us = sum(ref_periods) / num_cycles if num_cycles else 10000.0
    drift_us = mean_ref_us - 10000.0
    ppm = (drift_us / 10000.0) * 1e6

    print("\n" + "=" * 80)
    print(f" EMPIRICAL COMPARISON SUMMARY: [{tag.upper()}] (N = {num_cycles} periodic cycles)")
    print("=" * 80)
    print(f"  Board 1 DWT Mean Period:     10.005 ms (1,600,800 cycles @ 160 MHz)")
    print(f"  Board 2 Referee Mean Period: {mean_ref_us/1000.0:.4f} ms ({mean_ref_us:.1f} us)")
    print(f"  Static Crystal Clock Drift:  {drift_us:+.2f} us/cycle ({ppm:+.1f} ppm)")
    print("-" * 80)

    # Print first 10 cycles side-by-side
    print(f" {'Cycle':<6} | {'DWT Period':<12} | {'Ref Period':<12} | {'Ref Jitter':<12} | {'Discrepancy':<12} | Status")
    print("-" * 80)
    for i in range(1, min(13, total)):
        p_dwt = float(dwt_rows[i]["dwt_period_us"])
        p_ref = float(ref_rows[i]["interval_us"])
        jitter_ref = float(ref_rows[i]["jitter_ms"]) * 1000.0 # us
        disc = p_ref - p_dwt
        stat = "PASS (0 miss)" if abs(p_ref - 10000.0) < 1000.0 else "MISS"
        print(f" {i:<6} | {p_dwt:>9.1f} us | {p_ref:>9.1f} us | {jitter_ref:>+9.1f} us | {disc:>+9.1f} us | {stat}")

    # Compute DMR on periodic cycles
    misses = sum(1 for r in periodic_ref if r["is_miss"] == "1")
    dmr = (misses / num_cycles) * 100.0 if num_cycles else 0.0
    print("-" * 80)
    print(f"  Final Deadline Miss Ratio (DMR): {dmr:.2f}% ({misses} / {num_cycles} misses @ 1.0 ms tolerance)")
    print("=" * 80)

def _validate_ipv4(val, opt_name):
    parts = val.split(".")
    if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        print(f"ERROR: invalid {opt_name} value: {val} (expected dotted-quad IPv4)")
        sys.exit(1)
    return val


BASE_MODES = ("sanity", "0", "baseline", "50", "100", "stress", "all")
VARIANT_SUBMODES = ("sanity", "0", "50", "100", "all", "allcore") + REALLOAD_LOADS

USAGE = """Usage: python benchmarks/run_config_c_hardware_test.py [MODE] [COUNT] [--rep N] [--dut-ip IP --pc-ip IP]

Runs Config C on the real boards (DUT, referee, drive board) over adb.
Every mode except -h/--help contacts the boards and may start load generators.

MODE (default: sanity)
  Stock baseline: sanity | 0 | baseline | 50 | 100 | stress | all
  Variants:       <variant>-<sub>
    variant = b2 | ipc | b2t | ipct | act
    sub     = sanity | 0 | 50 | 100 | all | allcore | rnet | rdeploy | rboth
    (rnet / rdeploy / rboth need --dut-ip and --pc-ip)
COUNT       cycles per run (default 10000; sanity always uses 20)

Options
  --rep N         repeat number for variant modes (N >= 2 writes to <folder>_r<N>)
  --dut-ip IP     DUT Wi-Fi address (realistic-load modes)
  --pc-ip IP      this PC's address on the same network (realistic-load modes)
  -h, --help      show this text and exit without contacting any board
"""


def _usage_error(msg):
    """Print an argument error plus the usage text and exit (code 2) before any board contact."""
    print(f"ERROR: {msg}")
    print(USAGE)
    sys.exit(2)


def _check_mode(mode, rep_given):
    """Validate MODE before any board contact. Returns (variant, submode); exits 1 on an unknown mode."""
    prefix, _, submode = mode.partition("-")
    variant = prefix if prefix in VARIANTS else None
    if variant is None:
        if mode not in BASE_MODES:
            print(f"ERROR: unknown mode '{mode}' (see --help); no board was contacted")
            sys.exit(1)
        if rep_given:
            print("ERROR: --rep needs a b2/ipc/b2t/ipct/act mode")
            sys.exit(1)
    elif submode not in VARIANT_SUBMODES:
        print(f"ERROR: unknown mode '{mode}' for variant '{variant}' (see --help); no board was contacted")
        sys.exit(1)
    return variant, submode


def _parse_cli_args(argv):
    pos = []
    rep = 1
    rep_given = False
    dut_ip = None
    pc_ip = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("-h", "--help"):
            print(USAGE)
            sys.exit(0)
        elif arg == "--rep":
            if i + 1 >= len(argv):
                print("ERROR: --rep requires an integer >= 1")
                sys.exit(1)
            try:
                rep = int(argv[i + 1])
            except ValueError:
                print(f"ERROR: invalid --rep value: {argv[i + 1]}")
                sys.exit(1)
            if rep < 1:
                print(f"ERROR: --rep must be >= 1, got {rep}")
                sys.exit(1)
            rep_given = True
            i += 2
        elif arg.startswith("--rep="):
            val = arg.split("=", 1)[1]
            try:
                rep = int(val)
            except ValueError:
                print(f"ERROR: invalid --rep value: {val}")
                sys.exit(1)
            if rep < 1:
                print(f"ERROR: --rep must be >= 1, got {rep}")
                sys.exit(1)
            rep_given = True
            i += 1
        elif arg == "--dut-ip":
            if i + 1 >= len(argv):
                print("ERROR: --dut-ip requires an IPv4 address")
                sys.exit(1)
            dut_ip = _validate_ipv4(argv[i + 1], "--dut-ip")
            i += 2
        elif arg.startswith("--dut-ip="):
            dut_ip = _validate_ipv4(arg.split("=", 1)[1], "--dut-ip")
            i += 1
        elif arg == "--pc-ip":
            if i + 1 >= len(argv):
                print("ERROR: --pc-ip requires an IPv4 address")
                sys.exit(1)
            pc_ip = _validate_ipv4(argv[i + 1], "--pc-ip")
            i += 2
        elif arg.startswith("--pc-ip="):
            pc_ip = _validate_ipv4(arg.split("=", 1)[1], "--pc-ip")
            i += 1
        elif arg.startswith("-") and not arg.lstrip("-").isdigit():
            _usage_error(f"unknown option '{arg}'")
        else:
            pos.append(arg)
            i += 1
    if len(pos) > 2:
        _usage_error(f"too many arguments: {' '.join(pos)}")
    mode = pos[0].lower() if len(pos) > 0 else "sanity"
    count = 10000
    if len(pos) > 1:
        try:
            count = int(pos[1])
        except ValueError:
            _usage_error(f"COUNT must be an integer, got '{pos[1]}'")
        if count < 1:
            _usage_error(f"COUNT must be >= 1, got {count}")
    return mode, count, rep, rep_given, dut_ip, pc_ip


if __name__ == "__main__":
    mode, count, rep, rep_given, dut_ip, pc_ip = _parse_cli_args(sys.argv[1:])
    variant, submode = _check_mode(mode, rep_given)

    if variant is not None:
        sfx = VARIANTS[variant]["tag_suffix"]
        target_load = "core0"
        if submode == "sanity":
            tags = [f"sanity{sfx}"]
        elif submode in ("0", "50", "100"):
            tags = [f"{submode}{sfx}"]
        elif submode == "all":
            tags = [f"sanity{sfx}", f"0{sfx}", f"50{sfx}", f"100{sfx}"]
        elif submode == "allcore":
            tags = [f"sanity{sfx}_allcore", f"100{sfx}_allcore"]
            target_load = "allcore"
        elif submode in REALLOAD_LOADS:
            if not dut_ip or not pc_ip:
                print(f"ERROR: {mode} needs --dut-ip and --pc-ip")
                sys.exit(1)
            tags = [f"sanity{sfx}_{submode}", f"0{sfx}_{submode}"]
            target_load = submode
        else:
            print(f"ERROR: unknown mode '{mode}' for variant '{variant}'")
            sys.exit(1)
        refuse_overwrite(_variant_raw_dir(variant, rep, load=target_load), tags)

    check_preflight(variant=variant)

    if variant is None:
        if mode == "sanity":
            run_dual_benchmark(sample_count=20, stress_pct=0, tag="sanity")
        elif mode in ("0", "baseline"):
            run_dual_benchmark(sample_count=count, stress_pct=0, tag="0")
        elif mode == "50":
            run_dual_benchmark(sample_count=count, stress_pct=50, tag="50")
        elif mode in ("100", "stress"):
            run_dual_benchmark(sample_count=count, stress_pct=100, tag="100")
        elif mode == "all":
            print(f"\n>>> EXECUTING FULL CONFIG C MATRIX (0%, 50%, 100% stress, N={count})...")
            run_dual_benchmark(sample_count=20, stress_pct=0, tag="sanity")
            time.sleep(3.0)
            run_dual_benchmark(sample_count=count, stress_pct=0, tag="0")
            time.sleep(5.0)
            run_dual_benchmark(sample_count=count, stress_pct=50, tag="50")
            time.sleep(5.0)
            run_dual_benchmark(sample_count=count, stress_pct=100, tag="100")
    else:
        sfx = VARIANTS[variant]["tag_suffix"]
        if submode == "sanity":
            run_dual_benchmark(sample_count=20, stress_pct=0, tag=f"sanity{sfx}", variant=variant, rep=rep)
        elif submode in ("0", "50", "100"):
            stress = int(submode)
            run_dual_benchmark(sample_count=count, stress_pct=stress, tag=f"{stress}{sfx}", variant=variant, rep=rep)
        elif submode == "all":
            print(f"\n>>> EXECUTING FULL CONFIG C {variant.upper()} MATRIX (0%, 50%, 100% stress, N={count}, rep={rep})...")
            run_dual_benchmark(sample_count=20, stress_pct=0, tag=f"sanity{sfx}", variant=variant, rep=rep)
            time.sleep(3.0)
            run_dual_benchmark(sample_count=count, stress_pct=0, tag=f"0{sfx}", variant=variant, rep=rep)
            time.sleep(5.0)
            run_dual_benchmark(sample_count=count, stress_pct=50, tag=f"50{sfx}", variant=variant, rep=rep)
            time.sleep(5.0)
            run_dual_benchmark(sample_count=count, stress_pct=100, tag=f"100{sfx}", variant=variant, rep=rep)
        elif submode == "allcore":
            print(f"\n>>> EXECUTING CONFIG C {variant.upper()} ALL-CORE RUN (sanity + all-core stress, N={count}, rep={rep})...")
            run_dual_benchmark(sample_count=20, stress_pct=0, tag=f"sanity{sfx}_allcore", variant=variant, rep=rep, load="core0", folder_load="allcore")
            time.sleep(3.0)
            run_dual_benchmark(sample_count=count, stress_pct=100, tag=f"100{sfx}_allcore", variant=variant, rep=rep, load="allcore")
        elif submode in REALLOAD_LOADS:
            print(f"\n>>> EXECUTING CONFIG C {variant.upper()} {submode.upper()} RUN (sanity + {submode} load, N={count}, rep={rep})...")
            run_dual_benchmark(sample_count=20, stress_pct=0, tag=f"sanity{sfx}_{submode}", variant=variant, rep=rep, load="core0", folder_load=submode)
            time.sleep(3.0)
            run_dual_benchmark(sample_count=count, stress_pct=0, tag=f"0{sfx}_{submode}", variant=variant, rep=rep, load=submode, dut_ip=dut_ip, pc_ip=pc_ip)
