# M3 Demo Take Summary

- **Mode:** three separate runs
- **Takes used:** A=take1_A, B=take1_B, C=take2_C

## Summary Table

| config | take | phase | ticks | worst_us | missed | missed_pct | worst_vs_C |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| A | take1_A | no load | 3043 | 717.6 | 0 | 0.00 | 80.6 |
| A | take1_A | under load | 6957 | 6079.0 | 197 | 2.83 | 588.5 |
| B | take1_B | no load | 3038 | 522.9 | 0 | 0.00 | 58.7 |
| B | take1_B | under load | 6962 | 6945.6 | 5 | 0.07 | 672.4 |
| C | take2_C | no load | 3048 | 8.9 | 0 | 0.00 | 1.0 |
| C | take2_C | under load | 6952 | 10.3 | 0 | 0.00 | 1.0 |

- **Drive check:** speed commands: 240 sent, 0 lost, 0 wrong
- **Under load, worst tick:** A = 588.5× C, B = 672.4× C
- **C clock fit:** n=1173, b_ns=10008920.39, max_resid_ns=11795270

## Take Timing Details

- **A (take1_A):** t_load_s=30.43 s, t_cnn_s=33.16 s, loadcheck=`LOADCHECK OK tier=rboth rx_Bps=6075958 inferences=60`
- **B (take1_B):** t_load_s=30.37 s, t_cnn_s=32.45 s, loadcheck=`LOADCHECK OK tier=rboth rx_Bps=6465616 inferences=60`
- **C (take2_C):** t_load_s=30.50 s, t_cnn_s=33.14 s, loadcheck=`LOADCHECK OK tier=rboth rx_Bps=5722328 inferences=60`

## Notes

- Lateness definitions match the paper (`L_rel`): A and B are `lateness_ms * 1000` minus each lane's window minimum; C is `analyze_latency.load_run(..., clock_hz=160e6, period_mode='fit')`.
- Missed threshold: lateness > 1 ms (`1,000 µs`).
- Config B ran with `SCHED_FIFO` priority 90 + `mlockall`, not pinned.
- These are M3 demo takes, not paper results.
