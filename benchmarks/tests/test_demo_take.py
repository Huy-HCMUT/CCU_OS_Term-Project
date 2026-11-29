from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

BENCHMARKS_DIR = Path(__file__).resolve().parents[1]
DEMO_DIR = BENCHMARKS_DIR / "demo"
for p in (str(BENCHMARKS_DIR), str(DEMO_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import run_config_c_hardware_test as h  # noqa: E402
import run_demo_take as demo  # noqa: E402


@pytest.fixture
def demo_env(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, "PC_REPO", tmp_path)
    monkeypatch.setattr(h, "_HOOKS", {"after_trigger": None})

    state = {
        "cmds": [],
        "popens": [],
        "pulls": [],
        "preflight_calls": 0,
        "dual_calls": [],
        "a_polls": 0,
        "b_polls": 0,
        "a_alive": False,
        "b_alive": False,
        # Configurable behaviors per test
        "pgrep_initial_bench": "",
        "sudo_reply": "OK",
        "realload_status": "not running",
        "bin_reply": "OK",
        "docker_ps": "",
        "clock_reply": "py 123456789000",
        "ps_b_reply": (
            "TS - sudo -n nohup setsid /home/arduino/CCU_OS_Term-Project/mpu_linux/build/dual_thread_bench --config B B_demo.csv\n"
            "FF 90 /home/arduino/CCU_OS_Term-Project/mpu_linux/build/dual_thread_bench --config B B_demo.csv\n"
            "TS - /home/arduino/CCU_OS_Term-Project/mpu_linux/build/dual_thread_bench --config B B_demo.csv"
        ),
        "a_never_ends": False,
        "b_never_ends": False,
        "loadcheck_reply": "LOADCHECK OK tier=rboth rx_Bps=6000000 inferences=58",
        "raise_on_a_start": None,
        "raise_on_dual_10k": None,
        "raise_after_hook_10k": None,
        "preflight_fail": False,
        "fake_clock_s": None,  # list/dict or callback if non-None
        "advance_on_a_start_s": 0.0,
    }

    mono_box = {"t": 1000.0}
    orig_monotonic = time.monotonic

    def fake_monotonic():
        if state["fake_clock_s"] is not None:
            return mono_box["t"]
        return orig_monotonic()

    if state["fake_clock_s"] is None:
        pass

    def fake_run_adb(device, cmd):
        state["cmds"].append((device, cmd))
        assert "red:panic" not in cmd
        assert "green:wlan" not in cmd
        assert "blue:bt" not in cmd

        if cmd == "pgrep -f 'dual_thread_benc[h]'":
            return state["pgrep_initial_bench"]
        if cmd == "sudo -n true && echo OK":
            return state["sudo_reply"]
        if "realload.sh status" in cmd:
            return state["realload_status"]
        if "test -x " in cmd:
            return state["bin_reply"]
        if cmd.startswith("docker ps"):
            return state["docker_ps"]
        if "time.monotonic_ns" in cmd:
            return state["clock_reply"]
        if "scaling_governor" in cmd and cmd.startswith("cat "):
            return "schedutil\nschedutil\nschedutil\nschedutil"
        if "A_demo.csv" in cmd and "nohup setsid" in cmd:
            state["a_alive"] = True
            if state["advance_on_a_start_s"]:
                mono_box["t"] += state["advance_on_a_start_s"]
            if state["raise_on_a_start"] is not None:
                raise state["raise_on_a_start"]
            return ""
        if "B_demo.csv" in cmd and "nohup setsid" in cmd:
            state["b_alive"] = True
            return ""
        if cmd == "pgrep -f 'A_dem[o].csv'":
            if state["a_never_ends"]:
                return "1234"
            if state["a_alive"]:
                state["a_polls"] += 1
                if state["a_polls"] >= 2:
                    state["a_alive"] = False
                    return ""
                return "1234"
            return ""
        if cmd == "pgrep -f 'B_dem[o].csv'":
            if state["b_never_ends"]:
                return "2345"
            if state["b_alive"]:
                state["b_polls"] += 1
                if state["b_polls"] >= 2:
                    state["b_alive"] = False
                    return ""
                return "2345"
            return ""
        if "ps -eLo" in cmd:
            return state["ps_b_reply"]
        if "realload.sh check" in cmd:
            return state["loadcheck_reply"]
        if "pkill -f 'A_dem[o].csv'" in cmd:
            state["a_alive"] = False
            return ""
        if "pkill -f 'B_dem[o].csv'" in cmd:
            state["b_alive"] = False
            return ""
        return ""

    def fake_check_preflight(variant=None):
        state["preflight_calls"] += 1
        if state["preflight_fail"]:
            raise SystemExit(1)

    def fake_run_dual_benchmark(sample_count=10000, stress_pct=0, tag=None, variant=None, **_kwargs):
        state["dual_calls"].append({"sample_count": sample_count, "tag": tag, "variant": variant, "raw_dir": h.RAW_DIR})
        if sample_count == 10000:
            if state["raise_on_dual_10k"] is not None:
                raise state["raise_on_dual_10k"]
            if h._HOOKS["after_trigger"] is not None:
                h._HOOKS["after_trigger"]()
            if state["raise_after_hook_10k"] is not None:
                raise state["raise_after_hook_10k"]

    def fake_popen(cmd, *args, **kwargs):
        state["popens"].append(list(cmd))
        m = MagicMock()
        m.poll.return_value = None
        return m

    def fake_subproc_run(cmd, *args, **kwargs):
        state["pulls"].append(list(cmd))
        # adb -s DUT pull <board_out>/. <local_board_dir>
        if len(cmd) >= 6 and cmd[3] == "pull":
            dst = Path(cmd[5])
            dst.mkdir(parents=True, exist_ok=True)
            if state["a_polls"] > 0 or any("A_demo.csv" in c for _, c in state["cmds"]):
                (dst / "A_demo.csv").write_text("cycle,scheduled_ns\n0,1\n", encoding="utf-8")
            if state["b_polls"] > 0 or any("B_demo.csv" in c for _, c in state["cmds"]):
                (dst / "B_demo.csv").write_text("cycle,scheduled_ns\n0,1\n", encoding="utf-8")
        res = MagicMock()
        res.returncode = 0
        res.stderr = ""
        res.stdout = ""
        return res

    monkeypatch.setattr(h, "run_adb", fake_run_adb)
    monkeypatch.setattr(h, "check_preflight", fake_check_preflight)
    monkeypatch.setattr(h, "run_dual_benchmark", fake_run_dual_benchmark)
    monkeypatch.setattr(demo.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(demo.subprocess, "run", fake_subproc_run)
    monkeypatch.setattr(demo.time, "sleep", lambda _s: None)
    monkeypatch.setattr(demo.time, "monotonic", fake_monotonic)

    return state, tmp_path


def _base_args(cfg: str, take: int = 1, load_at: float = 0.01, check_at: float = 0.02) -> list[str]:
    return [
        "--take", str(take),
        "--config", cfg,
        "--dut-ip", "192.168.1.50",
        "--pc-ip", "192.168.1.10",
        "--load-at", str(load_at),
        "--check-at", str(check_at),
    ]


def test_take_A(demo_env):
    state, tmp_path = demo_env
    rc = demo.main(_base_args("A"))
    assert rc == 0

    log = json.loads((tmp_path / "results/demo/take1_A/raw/take_log.json").read_text(encoding="utf-8"))
    assert log["usable"] is True
    assert log["config"] == "A"
    assert log["mcu_triggered"] is False
    assert log["dut_app"] == "none"

    cmds = [c for _, c in state["cmds"]]
    idx_gov_perf = next(i for i, c in enumerate(cmds) if "echo performance" in c)
    idx_a_start = next(i for i, c in enumerate(cmds) if "--config A --cycles 10000" in c)
    idx_rl_start = next(i for i, c in enumerate(cmds) if "realload.sh start rboth demo_take1_A" in c)
    idx_rl_check = next(i for i, c in enumerate(cmds) if "realload.sh check rboth" in c)
    idx_rl_stop = next(i for i, c in enumerate(cmds) if "realload.sh stop" in c)
    idx_gov_restore = next(i for i in range(idx_rl_stop + 1, len(cmds)) if "echo schedutil" in cmds[i])

    assert idx_gov_perf < idx_a_start < idx_rl_start < idx_rl_check < idx_rl_stop < idx_gov_restore
    assert not any("/sys/class/leds/" in c for c in cmds)
    assert not any("--config B" in c for c in cmds)
    assert state["dual_calls"] == []
    assert state["preflight_calls"] == 0
    assert not any("start_zephyr_pulses" in c for c in cmds)
    assert len(state["popens"]) == 2
    assert state["popens"][0][2] == "bulk" and "--duration" in state["popens"][0] and "300" in state["popens"][0]
    assert state["popens"][1][2] == "ingest" and "--duration" in state["popens"][1] and "300" in state["popens"][1]


def test_take_B(demo_env):
    state, tmp_path = demo_env
    rc = demo.main(_base_args("B"))
    assert rc == 0
    log = json.loads((tmp_path / "results/demo/take1_B/raw/take_log.json").read_text(encoding="utf-8"))
    assert log["usable"] is True
    assert log["config"] == "B"
    cmds = [c for _, c in state["cmds"]]
    assert any("sudo -n nohup setsid" in c and "--config B --policy FIFO --priority 90 --mlock --cycles 10000" in c for c in cmds)
    assert not any("--config A" in c for c in cmds)


def test_take_C(demo_env):
    state, tmp_path = demo_env
    rc = demo.main(_base_args("C"))
    assert rc == 0
    log = json.loads((tmp_path / "results/demo/take1_C/raw/take_log.json").read_text(encoding="utf-8"))
    assert log["usable"] is True
    assert log["mcu_triggered"] is True
    assert log["governor_during"] == log["governor_before"]
    cmds = [c for _, c in state["cmds"]]
    assert not any("scaling_governor" in c and "tee" in c for c in cmds)
    assert not any("dual_thread_bench" in c and "nohup" in c for c in cmds)
    assert len(state["dual_calls"]) == 2
    assert state["dual_calls"][1]["raw_dir"] == tmp_path / "results/demo/take1_C/raw"
    idx_rl_start = next(i for i, c in enumerate(cmds) if "realload.sh start" in c)
    # Hook ran inside the 10000 call (after the sanity run and the governor read) before realload.sh start
    idx_gov_read = next(i for i, c in enumerate(cmds) if "scaling_governor" in c and c.startswith("cat "))
    assert idx_gov_read < idx_rl_start
    assert not any("/sys/class/leds/" in c for c in cmds)


def test_refuses_existing_take(demo_env, capsys):
    state, tmp_path = demo_env
    (tmp_path / "results/demo/take1_A").mkdir(parents=True)
    rc = demo.main(_base_args("A"))
    assert rc == 1
    assert state["cmds"] == []
    assert "Refusing:" in capsys.readouterr().out


def test_preflight_fail_leaves_no_folder(demo_env):
    state, tmp_path = demo_env
    state["preflight_fail"] = True
    rc = demo.main(_base_args("C"))
    assert rc == 1
    assert not (tmp_path / "results/demo/take1_C").exists()
    assert state["cmds"] == []


def test_board_check_fail_leaves_no_folder(demo_env):
    state, tmp_path = demo_env
    state["sudo_reply"] = ""
    rc = demo.main(_base_args("A"))
    assert rc == 1
    assert not (tmp_path / "results/demo/take1_A").exists()


def test_ab_refuses_running_app(demo_env, capsys):
    state, tmp_path = demo_env
    state["docker_ps"] = "config_c_act_tuned-main-1"
    rc = demo.main(_base_args("A"))
    assert rc == 1
    assert not (tmp_path / "results/demo/take1_A").exists()
    cmds = [c for _, c in state["cmds"]]
    assert not any("tee" in c for c in cmds)
    assert not any("nohup" in c for c in cmds)
    assert "config_c_act_tuned-main-1" in capsys.readouterr().out


def test_clock_timer_list_fallback(demo_env):
    state, tmp_path = demo_env
    state["clock_reply"] = "tl 123456789000"
    rc = demo.main(_base_args("A"))
    assert rc == 0
    log = json.loads((tmp_path / "results/demo/take1_A/raw/take_log.json").read_text(encoding="utf-8"))
    assert log["clock_method"] == "tl"
    assert log["t_load_mono_ns_before"] == 123456789000
    assert not any("docker exec" in c for _, c in state["cmds"])


def test_harness_abort_cleans_up(demo_env):
    state, tmp_path = demo_env
    state["raise_on_dual_10k"] = SystemExit(1)
    rc = demo.main(_base_args("C"))
    assert rc == 1
    log = json.loads((tmp_path / "results/demo/take1_C/raw/take_log.json").read_text(encoding="utf-8"))
    assert log["usable"] is False
    cmds = [c for _, c in state["cmds"]]
    assert not any("realload.sh start" in c for c in cmds)


def test_b_not_fifo_aborts(demo_env):
    state, tmp_path = demo_env
    state["ps_b_reply"] = "TS - /home/arduino/CCU_OS_Term-Project/mpu_linux/build/dual_thread_bench --config B B_demo.csv"
    state["b_never_ends"] = True
    rc = demo.main(_base_args("B"))
    assert rc == 1
    log = json.loads((tmp_path / "results/demo/take1_B/raw/take_log.json").read_text(encoding="utf-8"))
    assert log["usable"] is False
    assert any("B" in p for p in log["problems"])
    cmds = [c for _, c in state["cmds"]]
    assert not any("realload.sh start" in c for c in cmds)
    assert any("sudo -n pkill -f 'B_dem[o].csv'" in c for c in cmds)
    assert any("echo schedutil" in c for c in cmds)


def test_abort_before_load_never_starts_load(demo_env, monkeypatch):
    state, _ = demo_env
    monkeypatch.setattr(demo.time, "sleep", time.sleep)
    monkeypatch.setattr(demo.time, "monotonic", time.monotonic)
    state["raise_on_a_start"] = KeyboardInterrupt()
    rc = demo.main(_base_args("A", load_at=0.5, check_at=1.0))
    assert rc == 1
    time.sleep(1.0)
    cmds = [c for _, c in state["cmds"]]
    assert not any("realload.sh start" in c for c in cmds)
    assert state["popens"] == []


def test_start_commands_shape(demo_env):
    state, _ = demo_env
    assert demo.main(_base_args("A")) == 0
    assert demo.main(_base_args("B", take=2)) == 0
    starts = [c for _, c in state["cmds"] if "nohup setsid" in c]
    assert len(starts) == 2
    for cmd in starts:
        assert "&&" not in cmd
        assert " cd " not in f" {cmd}"
        assert "/home/arduino/CCU_OS_Term-Project/mpu_linux/build/dual_thread_bench" in cmd
        assert "/home/arduino/CCU_OS_Term-Project/data/processed/cwru_test_frames.bin" in cmd
        assert cmd.endswith("< /dev/null &")


def test_start_call_blocked(demo_env):
    state, tmp_path = demo_env
    state["fake_clock_s"] = True
    state["advance_on_a_start_s"] = 6.0
    rc = demo.main(_base_args("A"))
    assert rc == 1
    log = json.loads((tmp_path / "results/demo/take1_A/raw/take_log.json").read_text(encoding="utf-8"))
    assert log["usable"] is False
    assert any("start call" in p for p in log["problems"])
    assert not any("realload.sh start" in c for _, c in state["cmds"])


def test_a_does_not_end(demo_env):
    state, tmp_path = demo_env
    state["a_never_ends"] = True
    rc = demo.main(_base_args("A"))
    assert rc == 1
    log = json.loads((tmp_path / "results/demo/take1_A/raw/take_log.json").read_text(encoding="utf-8"))
    assert log["a_killed"] is True
    assert log["usable"] is False
    assert any("pkill -f 'A_dem[o].csv'" in c for _, c in state["cmds"])


def test_abort_after_hook_never_starts_load(demo_env, monkeypatch):
    state, tmp_path = demo_env
    monkeypatch.setattr(demo.time, "sleep", time.sleep)
    monkeypatch.setattr(demo.time, "monotonic", time.monotonic)
    state["raise_after_hook_10k"] = SystemExit(1)

    rc = demo.main(_base_args("C", load_at=0.5, check_at=1.0))
    assert rc == 1
    time.sleep(1.0)

    cmds = [c for _, c in state["cmds"]]
    assert not any("realload.sh start" in c for c in cmds)
    assert state["popens"] == []


def test_abc_mode_removed(demo_env):
    with pytest.raises(SystemExit):
        demo.main(_base_args("ABC"))
