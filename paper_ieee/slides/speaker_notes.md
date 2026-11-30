# Heterogeneous OS Benchmarking on the Arduino UNO Q — Final Presentation: speaker notes

## 1. Can one board run heavy analytics and still hit a 10 ms deadline?

About 1 minute. Introduce the question and the team: Huy (阮冠威) built and ran everything on the boards; An-Rui (彭安瑞, Akash) did the analysis, statistics, report and slides.

## 2. Prescriptive maintenance puts a hard deadline in the loop

About 1.5 minutes. Walk the four layers: only the Act layer has a hard deadline. Everything else in the experiment exists to load the board the way a real digital-twin host would.

## 3. Neither kind of OS does both jobs well

About 1 minute. Point at the last table row: it names exactly the two mechanisms the results will come back to, kernel work on Linux and thread priority on the RTOS.

## 4. One board, two chips, two operating systems

About 1.5 minutes. Left to right: the PC drives the load; the DUT has both chips; the referee checks the MCU’s timing from outside; the drive emulator checks every command. Mention early that the kernel is the stock PREEMPT kernel.

## 5. Four places to run the same 10 ms loop

About 1.5 minutes. The only thing that changes between rows is where and how the loop is scheduled. The colours stay the same on every chart that follows.

## 6. One lateness measure, synthetic and realistic loads

About 1.5 minutes. Two points: the same lateness measure for every configuration, and per-block comparison because MCU runs are 18 times shorter. stress-ng only creates busy programs; the realistic loads also make the kernel work, which is what matters later.

## 7. Against busy programs, SCHED_FIFO holds the deadline

About 1 minute. One sentence per colour: A fails as soon as there is load, B and B-iso hold, C stays flat near 8 µs. SCHED_FIFO looks fine here only because stress-ng creates busy programs, which it simply preempts. That is why the next slide uses realistic load.

## 8. Under network + CNN, every Linux setup missed 1 ms

About 2 minutes. Compared fairly, per 10,000 ticks: default Linux sits in the milliseconds whenever the CNN runs; under rboth the reserved core is above the deadline and SCHED_FIFO’s worst blocks cross it; the MCU stays near 10 µs everywhere. The bottom row counts misses under rboth: every Linux setup missed, even SCHED_FIFO, about 1 tick in 4,000, and it is the network that breaks it (0 misses under the CNN alone). The MCU’s 0 misses only bound its rate at 0.015 %; the stronger evidence is its 10 µs worst case. The demo will show the same contrast.

## 9. Reserving a core moved the kernel’s work onto it

About 2 minutes. The surprise: giving the loop its own core made it worse. That core received about eleven times more function-call interrupts and twice the softirqs, while being only 24 % busy. A priority-90 thread can push programs aside but not the kernel’s interrupt work, so what lands on the loop’s core matters more than how busy it looks.

## 10. On the MCU, one priority setting decided the result

About 1.5 minutes. An RTOS is not real-time by itself. With library defaults the communication thread outranks the control loop, so each incoming setpoint delayed the tick by up to 0.8 ms. One call raising the loop above it brought the cost down to about 8 µs, roughly 100 times better.

## 11. Every speed command reached the drive

About 1.5 minutes. Point at the 1,920: the drive board checked every command, none lost, wrong or duplicated. The green bars do not move with load because the PWM sets that delay; only the setpoint’s trip from Linux grows, and the loop never waits for it. Keep it short: the demo’s first clip shows the commands arriving.

## 12. Recorded demo: watch the deadline hold while Linux is busy

About 4 minutes. Say first that the demo was recorded on our bench and nothing runs live: each loop ran alone for 100 s on the same board with the same load, switched on after 30 s, and the paper’s numbers come from 30-minute runs with 2 repeats. Tell the room what to watch (the light, then the three lanes after the yellow line), then play the video, about 3 minutes 45 seconds. Captions in the video (bottom left over the board clip, bottom right over the chart) say what is happening; read them out as they appear. If the file will not play, show the replay of the paper’s runs instead.

## 13. What our results do not show

About 1.5 minutes. Four things our results do not show. First, the CNN in the realistic load has random weights: it is realistic background load, not a fault classifier, so we make no accuracy claim, and the setpoints come from the FFT rule. Second, our plan called for a Zephyr k_timer on the MCU; every MCU result uses the Arduino sketch’s micros() schedule with a sleep and a final spin. Third, three explanations are consistent with the data but untested: idle-state wake-up making idle Linux slower than loaded Linux, an early test where mlockall looked worse, and the kernel work landing on the reserved core. Fourth, the kernel is the stock PREEMPT kernel, not PREEMPT_RT, which would likely narrow the gap for SCHED_FIFO. The scope is also limited: one board set, an emulated drive, two repeats per realistic condition, and 10,000-cycle MCU runs.

## 14. Conclusion

About 1.5 minutes. Our four findings, then the answer to the question in the title. One: SCHED_FIFO protects the loop against busy programs but not against the kernel’s interrupt and softirq work, so under network traffic plus the CNN every Linux configuration missed the 1 ms deadline. Two: reserving a core by affinity alone made it worse, because the kernel placed its own work on that core. Three: the real-time MCU kept every tick within about 10 µs at every load level and delivered all 1,920 speed commands to the emulated drive. Four: on the MCU, giving the loop priority over the communication thread cut the IPC cost about 100-fold. So: analytics on Linux, the loop that acts on the machine on the real-time core, and the loop at the top priority there. Likely questions: why not PREEMPT_RT (not tested); why MCU runs are shorter (MCU memory, so we compare per 10,000-cycle block); how MCU lateness is measured (DWT counter, period fitted, relative to the best cycle, the same definition as Linux).
