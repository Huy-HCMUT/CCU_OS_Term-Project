# drive_emu_led (M3 demo only)

Copy of `benchmarks/drive_emu` (board 3, the emulated motor drive) with one addition: **LED3 on board 3 shows the speed command it receives** on D8 (active-low RGB LED):

- **green**: high time >= 1.28 ms per 2 ms period (the 100 % command, 1.60 ms)
- **red**: shorter (the 60 % command, 0.96 ms)
- **off**: no new rising edge on D8 for 50 ms

The LED is updated in `loop()` and written only when its state changes. The capture (`on_tick`, `on_pwm_edge`, priority-0 interrupts), the Bridge functions and `python/main.py` are unchanged, so the drive check (sent / lost / wrong) works as with `drive_emu`.

Used only for the M3 demo take C2 (`results/demo/take2_C`). **Never used for the paper's results**; those come from `drive_emu`.

On board 3, stop `drive_emu` first (the harness picks the first container whose name matches `drive_emu`):

```
arduino-app-cli app stop /tmp/drive_emu
arduino-app-cli app start /tmp/drive_emu_led
```

Back to the paper's app: `arduino-app-cli app stop /tmp/drive_emu_led`, then `arduino-app-cli app start /tmp/drive_emu`. Full procedure: `docs/Demo_Video_Plan.md`.
