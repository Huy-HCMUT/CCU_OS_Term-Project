# Speech: slides 1–6 and the demo video

## Slide 1 — Title (about 1 minute)

Good morning, everyone. Our question is on the screen: can one small board run heavy analytics and still hit a 10 millisecond deadline, every single time?

I'm Quang-Huy Nguyen. I built the test bench and ran every experiment on the boards. My partner An-Rui Peng did the analysis, the statistics, the report and these slides.

We tested this on the Arduino UNO Q. It's an unusual board: it has two chips. One runs Linux, the normal operating system you'd find on a server. The other is a small microcontroller running Zephyr, a real-time operating system. We compared three ways to run a time-critical loop: Linux with its default settings, Linux with a real-time priority setting, and the microcontroller, plus one variant of the real-time setting with a reserved CPU core. And we didn't just load the board with dummy programs. We used the kind of load a real factory device would see.

## Slide 2 — Why the deadline matters (about 2 minutes)

It comes from maintenance. Predictive maintenance tells you a machine is about to fail, and then a person decides what to do. If that warning is a few seconds late, nothing bad happens.

Prescriptive maintenance goes one step further: the controller acts by itself.

Here's a real example: CNC milling with a smart tool holder. These exist today. SCHUNK's iTENDO², for example, has a vibration sensor inside the tool holder and sends its data by radio to a receiver in the machine. An AI model on a Linux computer, the "digital twin", watches that vibration for chatter or tool wear. In a prescriptive system, a control loop then lowers the spindle speed or the feed. The AI may be a little late, because tool wear builds up over minutes. But the loop that changes the machine's command must not be late. At a feed of 6 metres per minute, the tool moves one millimetre every 10 milliseconds, so a late tick means the machine keeps cutting with the old command.

The table shows how we copied each layer. Sense: a PC streams real bearing vibration data to the board over Wi-Fi. Think: a CNN in a container creates the AI's computing load, plus heavy network traffic; the speed decision itself comes from a simple FFT rule. Act: our 10 millisecond loop, the only layer with a hard deadline: at most 1 millisecond late. Drive: a third board plays the motor drive and records every command it receives.

The bottom line says it: the analytics may be late, but the loop that acts on the machine must not.

## Slide 3 — The OS problem (about 1 minute)

Here is the problem. Neither kind of operating system does both jobs well.

Linux is great for analytics. It runs AI libraries, containers and networking. But its timing is only best effort. The scheduler, hardware interrupts and the kernel's own background work can all delay our tick.

A real-time OS like Zephyr is the opposite. Its timing is predictable, because the most important thread always runs first. But it has little computing power and few libraries. And it is only predictable if the priorities are set right: any thread ranked above our loop can still delay it.

So we asked two questions. One: how close can Linux get if we turn on its real-time settings? Two: if we move the loop to the separate microcontroller, does the problem go away, and what does talking between the two chips cost us?

## Slide 4 — Test bench (about 1.5 minutes)

This is our bench: three UNO Q boards and a PC.

On the left, the PC starts each run and sends the load: Wi-Fi traffic and the vibration stream.

In the middle is the board under test. It has both chips. The Linux chip has four cores and runs the load. In three of our setups it also runs the loop. Note that it uses the standard Linux kernel, not the special real-time version. The microcontroller runs Zephyr and runs the loop in the fourth setup. The two chips talk through a small internal link called the bridge.

On the right are two helper boards. The referee board receives a pulse from every tick of the microcontroller loop and times it with its own clock, so we don't only trust the microcontroller's own timing. The drive board pretends to be the motor drive: it decodes every speed command it receives, and afterwards we compare those with what the controller sent.

## Slide 5 — Four configurations (about 1.5 minutes)

We ran the same 10 millisecond loop in four places. The colours here stay the same on every chart.

Blue, A, is normal Linux: it shares the processor fairly between all programs, including our loop.

Orange, B, uses a Linux setting called SCHED_FIFO at priority 90. Think of it as a VIP pass: our loop always goes before normal programs. We also lock its memory in RAM, so it never has to wait for a page fault, that is, for memory to be loaded.

Purple, B-iso, is the same VIP pass, plus a core of its own. We moved our other programs, and 51 of the 81 hardware interrupts, to the other three cores, and stopped core 3 from going into deep sleep, all without special boot settings.

Green, C, runs the loop on the microcontroller, a separate chip, at a priority above the thread that receives messages from Linux.

Every loop does exactly the same work: wake up on a fixed 10 millisecond schedule, read the latest speed command, write down the time, and go back to sleep. On the microcontroller, the loop also sends a short pulse for the referee, after it has written down the time. The analytics always stay on Linux: every 85 milliseconds, it analyses the vibration and picks a new speed.

## Slide 6 — Method (about 1.5 minutes)

How do we measure "late"? For every tick, we know when it should have run. We measure how much later it actually ran, compared with the best tick in that run. We use exactly the same definition on Linux and on the microcontroller. If a tick is more than 1 millisecond late, we count it as a miss.

We used two kinds of load. The first is stress-ng: a tool that keeps the CPU, memory and disk busy with dummy programs, on one core or on all four. The second is realistic load, in three levels. "rnet" is heavy Wi-Fi traffic, about 6 megabytes per second. "rdeploy" is the vibration stream going into the CNN, about 12 predictions per second. "rboth" is both at once, which keeps the whole board about 71 percent busy.

One detail about run length. Under realistic load, a Linux run is 180,000 ticks, half an hour, but a microcontroller run is 10,000 ticks, because our microcontroller program stores about 10,000 timestamps. A longer run has more chances to catch a rare bad tick, so for a fair comparison we compare blocks of 10,000 ticks. In the stress-ng test, every run is 10,000 ticks. And we checked the load in every realistic-load run: all 60 checks passed.

## Slide 12 — Demo (about 4 minutes)

### Before you press play (about 25 seconds)

Now we'll show you what this looks like on the real boards. This video was recorded on our bench; nothing runs live. Each loop ran on its own for 100 seconds, on the same board with the same load, and the load switches on after 30 seconds. The numbers in our paper come from the longer 30-minute runs.

There are two things to watch. First, the light on the drive board. Then, three lanes of dots, one for each setup.

### During the video (follow the captions)

**0:00 – title card (6 s).** Stay quiet, or just say: "Here's our question again."

**0:06 – drive board light (about 1 min 42 s).**
- (At the start) "This is board 3, our pretend motor drive. Its light shows each speed command it receives. On the right is a chart of the same commands."
- (Light turns red) "Green means full speed. When the vibration data shows a bearing fault, Linux lowers the speed to 60 percent, and the light turns red."
- (Light flickers) "When the fault signal sits right at the threshold, the speed flips back and forth. That's the flicker you see. That's the fault detection rule, not a timing problem."
- (Yellow marker appears) "Now the network traffic and the CNN switch on. Watch the light: it keeps exactly the same pattern."
- (Middle) "Linux does the analysis and picks the speed; the microcontroller's loop sends it to the drive. The pattern repeats each time the data goes through normal bearings, then the different fault types."
- (End of the clip) "At the end: 240 commands sent, none lost, none wrong, even under load."

**1:48 – three lanes (about 1 min 43 s).**
- (Start) "Now the timing. One lane per loop: blue is normal Linux, purple is SCHED_FIFO, and green is the microcontroller. In this video SCHED_FIFO is purple, not orange like on our slides."
- "Each dot is one tick. Higher means later. The dashed line is our 1 millisecond deadline."
- (Before 30 s) "No load yet. All three stay under the line."
- (Load on) "Now the load comes on. Blue jumps up into the milliseconds. The red dots are missed deadlines."
- "Purple holds most ticks, but right after the load started, one tick was about 7 milliseconds late."
- "Green, the microcontroller, doesn't move at all: about 10 microseconds at worst, with or without load."
- "Around 82 seconds, purple misses a few more. Blue keeps missing the whole time."
- (Last caption) "In total, under load, normal Linux missed 197 ticks, SCHED_FIFO missed 5, and the microcontroller missed none. Linux's worst tick was about 600 times later than the microcontroller's."

**3:31 – closing card (15 s).** "Our 30-minute runs in the paper show the same picture. Here are our four findings, which we'll come back to at the end."

### After the video (one sentence)

"This was 100 seconds of each; the paper's numbers come from half-hour runs, and they tell the same story."


---

# Q&A preparation: how we did it, and why the method is correct

**How to use this.** The professor cares about *method*, not numbers. So for every answer:
1. Say **what we did** (the procedure).
2. Say **why that is a correct way to measure it** (the reasoning).
3. If there is a weakness, **say it yourself** before he finds it. Admitting a limit calmly sounds stronger than defending it.

Each answer has a **short answer** (about 30 seconds, say this first) and **if he asks more** (details). Part B has the hard method questions he may ask next. Part C lists the weaknesses to admit.

---

## Part A — The four expected questions

### Q1. "How did you run the benchmark?"

**Short answer**
It's a controlled experiment. We wrote one small 10 ms control loop and ran exactly the same loop in four places: normal Linux, Linux with real-time priority, Linux with real-time priority on a reserved core, and the microcontroller. The only thing we change is the OS setting. Then we put the same load on Linux, let it run for 30 minutes, and record when every tick actually woke up compared with when it should have. Scripts do every step, so every run is done the same way.

**If he asks more: the procedure, step by step**
1. **The loop.** Each tick has a fixed planned start time: start + k × 10 ms. The loop sleeps until that exact time, wakes up, records the time immediately, reads the latest speed setting, and sleeps again. *Lateness* = actual wake time − planned time.
   - On Linux: `clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME)`, sleep until an absolute time.
   - On the MCU: a fixed 10 ms schedule using the MCU's microsecond clock. The timestamp comes from the DWT cycle counter, a hardware counter that counts every CPU clock cycle, 160 million per second.
2. **The heavy work is separate.** The vibration analysis (FFT every 85 ms) runs in another thread on Linux, never inside the timed loop. So the loop does the same tiny job everywhere, and any difference in lateness comes from the OS, not from the work.
3. **Each run, done by a script:**
   - start the load
   - wait 30 s for it to settle
   - **check the load is really there**; if not, the script stops and the run is not used
   - run the loop: 180,000 ticks (30 min) on Linux, 10,000 ticks on the MCU
   - check the load again in the middle and at the end
   - stop the load, put every setting back, and wait 60 s before the next run
4. **Recording.** Timestamps go into an array in memory during the run and are written to a file only after the run, so writing to disk can't disturb the timing.
5. **Analysis.** The same Python scripts and the same lateness definition for every configuration.

**Why this method is correct**
- It is a **controlled experiment**:
  - **Changed on purpose:** the OS setting and the load.
  - **Measured:** lateness.
  - **Kept the same:** the loop's work, the load, the CPU speed (fixed at 2.016 GHz on Linux) and the logging.
- **The absolute schedule matters.** With "sleep 10 ms" one late tick would push all later ticks back and the error would add up. With "sleep until time X" every tick is measured against its own fixed time, independently.
- **This is the standard method.** cyclictest, the standard tool for measuring Linux real-time latency, works the same way. It sleeps with `clock_nanosleep()` until the next intended time and measures how late it woke. Its manual recommends absolute timers for reproducible tests. *(Sources at the end of this file.)*

---

### Q2. "How do you know your experiment setup is correct?"

**Short answer**
We listed the ways the experiment could be wrong and checked each one. The measurement could be wrong: so a second board, the referee, times the microcontroller from outside with its own clock, and it agrees with the board's own timing. The load might not really be running: a script checks it three times in every run. Ticks could be silently lost: every tick is numbered and none are missing. The analysis code could be wrong: it is tested on data where we know the right answer. And the simple test gave the result OS theory predicts, so the method measures what we think it measures.

**If he asks more: each risk and how we ruled it out**

| What could be wrong | How we checked |
| :--- | :--- |
| **The MCU's own clock is wrong** | A second UNO Q (the referee) receives a pulse from every tick and times it with its **own** hardware counter. In all 8 realistic-load MCU runs it saw every pulse (9,999 of 9,999 intervals), 0 missed, and the same small timing variation (about 8 µs) that the MCU measured itself. **This check caught a real bug once:** the first referee used a Zephyr clock function that loses time while the chip sleeps. We replaced it and re-ran. |
| **Linux's own clock is wrong** | Lateness is the difference between two readings of the same hardware clock 10 ms apart. Even a clock that is off by tens of ppm changes a 10 ms interval by less than a microsecond. Same method as cyclictest. |
| **The measurement disturbs the result** | The timestamp is taken right after waking, before any work. Nothing is printed or written to disk during the run. The per-thread counters (context switches, page faults) are read only every 500 ticks. |
| **The load isn't really running** | The script measures the network rate and counts CNN predictions at the start (it stops the run if they're too low), in the middle and at the end. All 60 checks passed. It also logs per-core CPU use every 10 s. |
| **One run affects the next** | The scripts save and restore every setting they change (CPU governor, interrupt placement), even if a run crashes, and wait 60 s between runs. |
| **The board slows down (overheats)** | CPU frequency and temperature are logged during every run. The frequency stayed at 2.016 GHz with no throttling. |
| **Ticks are silently lost** | Every tick has a number. All 18 realistic-load Linux files have all 180,000 ticks in order, with no gaps. With an absolute schedule a very late tick is still recorded, never skipped. The referee counts the MCU's pulses independently. |
| **The analysis code is wrong** | 13 test files run the scripts on made-up data where the right answer is known. |
| **The wiring and readout are wrong** | Before every MCU run, a 20-tick sanity run checks the wiring and data readout. |
| **The whole method is off** | Sanity check against theory: in the simple stress-ng test, SCHED_FIFO beats busy programs and normal Linux doesn't. That's what OS theory predicts. If our method gave the opposite, we'd know something was wrong. |

---

### Q3. "Which things are related to the OS?"

**Short answer**
Everything we changed is an OS mechanism, and everything we use to explain the results is an OS mechanism. What we **change**: the scheduling policy and priority, memory locking, which CPU core the loop and the interrupts use, CPU sleep states, and finally a whole different OS on a different processor. What **explains** the results: interrupts and the kernel's deferred work (softirqs), preemption, and thread priorities in the RTOS. The communication between the two operating systems is itself an OS design question.

**If he asks more**

**1. OS mechanisms we change on purpose (the independent variables)**

| Mechanism | How we use it |
| :--- | :--- |
| Scheduling policy | A: `SCHED_OTHER` (fair sharing, EEVDF). B: `SCHED_FIFO` priority 90 (fixed real-time priority, preempts all normal programs). |
| Memory management | `mlockall`: keeps all the loop's memory in RAM, so it never waits for a page fault. |
| CPU affinity | B-iso: the loop is pinned to core 3; our other programs are pinned to cores 0–2. |
| Interrupt affinity | B-iso: 51 of 81 hardware interrupts moved to cores 0–2. The rest can't be moved, e.g. each core's own timer. |
| Power management | B-iso: deep CPU sleep states turned off (`/dev/cpu_dma_latency`), because waking from deep sleep takes time. CPU speed fixed (`performance` governor) for every Linux run. |
| A different OS | C: the loop runs on Zephyr, a real-time OS on its own processor. |
| RTOS priorities | C: loop priority 14 (below the communication thread, the library default) vs priority 4 (above it). |

**2. OS mechanisms that explain the results**
- **Interrupts and softirqs.** Hardware interrupts and softirqs (work the kernel does later, after an interrupt, e.g. for network packets) run before any normal thread, even a SCHED_FIFO one. This is why network traffic broke B.
- **Inter-processor interrupts (IPIs):** one core asking another core to do something. The reserved core received many more of these.
- **The kernel preemption model.** The stock kernel is `PREEMPT`, not `PREEMPT_RT`. Some kernel code can't be interrupted, and interrupt work isn't scheduled like a thread.
- **Priority in an RTOS.** A thread above the loop delays it, even on a real-time OS.

**3. OS mechanisms in the design**
- **Timers:** sleeping until an absolute time.
- **IPC (inter-process communication) between two operating systems:** Linux sends the speed over an RPC link (a remote function call over an internal serial line). The MCU stores it in one 32-bit word, and the loop reads that word once per tick: "latest value wins". There is no lock and no queue, so the loop **never waits** for Linux. A late message only delays the new speed, never the tick.
- **Containers:** the CNN runs in Docker (Linux namespaces and cgroups) as realistic load.

---

### Q4. "What is the difference between your configs, in OS terms?"

**Short answer**
Each step changes one OS layer, so each comparison answers one question. A to B changes the **scheduling class**: from fair sharing to a fixed real-time priority. B to B-iso changes **where the loop runs**: its own core, interrupts moved away, deep CPU sleep off. B to C changes **the operating system itself**: the loop moves to a separate processor running a real-time OS, which Linux's scheduler and interrupts can't reach. Inside C, stock vs tuned changes only **one thread priority**.

**If he asks more**

| | A · Linux default | B · SCHED_FIFO | B-iso · reserved core | C · Zephyr MCU |
| :--- | :--- | :--- | :--- | :--- |
| **OS / processor** | Linux 6.16 on 4× Cortex-A53 | same | same | Zephyr on a separate Cortex-M33 |
| **Scheduling** | `SCHED_OTHER` (EEVDF): fair share, competes with all programs | `SCHED_FIFO` 90: preempts every normal program, runs until it sleeps | same as B | fixed-priority preemptive; loop priority 4, above the communication thread (5) |
| **Memory** | normal (page faults possible) | `mlockall` | same as B | no virtual memory, all in on-chip RAM |
| **Which core** | any core (realistic load); pinned to core 0 *with* stress-ng at 50/100 % | same as A | pinned to core 3; our load on cores 0–2 | its own chip |
| **Interrupts** | shared | shared | most moved to cores 0–2 | Linux interrupts can't reach it |
| **CPU sleep states** | default | default | deep states off | board default |
| **Boot-time isolation** | — | — | **none** (no `isolcpus` / `nohz_full`): affinity only | not needed |
| **What can still delay the loop** | every program and the kernel | the kernel's interrupt and softirq work | the same; and the kernel put *more* of its work on that core | only higher-priority MCU threads |

**What each comparison isolates**
- **A vs B:** does real-time scheduling priority help? → against programs, yes.
- **B vs B-iso:** does giving the loop its own core help? → not without boot-time isolation; it made it worse.
- **B vs C:** does a separate real-time OS on separate hardware help? → yes.
- **C stock vs C tuned:** does the priority order inside the RTOS matter? → yes, it decided the result.

**One sentence:** "SCHED_FIFO protects the loop from other programs; only a separate OS on a separate chip protects it from the kernel."

---

## Part B — Hard method questions he may ask next

**B1. "Linux measures itself. How can you trust its own clock?"**
This is the standard way to measure Linux latency; cyclictest does the same. Lateness is the difference between the planned time and the wake time, both read from the same hardware clock, so clock error cancels out. It includes everything that delays the loop: the timer interrupt, the scheduler and any other task. *Admit:* we have no external referee for Linux, because Linux doesn't drive an output pin in our setup. An external check would also add its own GPIO delay.

**B2. "You measure lateness relative to the best tick. Doesn't that hide delay?"**
It removes only a **constant** delay that every tick has. We needed it because the MCU's schedule clock and its cycle counter run at slightly different rates, so the MCU has no exact "zero". To be fair, we use the same rule for every configuration. On Linux the constant we remove is tiny: the best tick was 6–27 µs late, compared with a 1 ms deadline. The original absolute Linux values are kept and lead to the same conclusions.

**B3. "For the MCU you fit the period. Doesn't fitting hide late ticks?"**
The fit is one straight line through 10,000 ticks. It removes only a constant rate difference: Zephyr's time counter loses some cycles while the chip sleeps, so its "10 ms" is really about 10.003 ms. One late tick barely moves a line fitted to 10,000 points, so it still shows up as late. And the referee board, which uses its own clock with no fit, sees the same small timing variation.

**B4. "The MCU loop busy-waits at the end. Isn't that unfair to Linux, which sleeps?"**
Be honest: yes, the MCU loop sleeps for about 6 ms and then busy-waits (spins) the last part until the exact time. Our plan was to use a Zephyr kernel timer, and we list that as a limitation. But spinning doesn't protect the loop from the OS. With the default priorities, the communication thread still interrupted the spinning loop and made it up to 0.8 ms late. So the result still depends on the RTOS scheduler, which is what we want to measure.

**B5. "Linux runs are 180,000 ticks but MCU runs only 10,000. Is that a fair comparison?"**
A longer run has more chances to catch a rare bad event, so comparing the worst tick of each run would be unfair to Linux. That's why we cut every Linux run into blocks of 10,000 ticks, the same length as an MCU run, and compare block against block. Miss rates are given as percentages, and the MCU's zero misses are reported as an upper bound, not as "never". The MCU runs are shorter because its memory holds only 10,000 timestamps.

**B6. "Only 2 repeats. Is that enough?"**
Each repeat is 180,000 ticks, and the differences we report are large: 30 to 600 times between configurations, much bigger than the spread between repeats. Headline numbers have 95 % intervals. *Admit:* the two repeats of the heaviest load ran in the same session, so they show only within-session spread. More repeats on more boards would make it stronger.

**B7. "Why a 1 ms deadline?"**
It's our design choice, not an industry standard: 10 % of the 10 ms period. A tick is always a little late because of timer noise, so a tolerance is needed. 1 ms separates real scheduling delays from timer noise. We also report a stricter 0.2 ms level. *Don't claim this comes from a standard.*

**B8. "Why isn't stress-ng enough? Why build realistic load?"**
stress-ng creates busy programs, and the scheduler can push those aside. A real edge device also receives network traffic, which creates interrupts and kernel work that the scheduler can't push aside. That's exactly what broke SCHED_FIFO. So stress-ng alone would have made Linux look better than it really is. *If asked about the CNN:* its weights are random on purpose. A random CNN does exactly the same number of calculations as a trained one, so the CPU load is the same. We only need it as load.

**B9. "Isn't C obviously better? It's a separate chip."**
It isn't automatic. The MCU shares the board and a communication link with Linux, and it has its own scheduler. With the default priorities, every message from Linux delayed the loop by up to 0.8 ms. So we had to measure whether the isolation really holds, and what the link costs.

**B10. "Did you randomise the run order?"**
No. In each session A, B and B-iso ran in a fixed order. To catch drift we logged temperature and CPU frequency (no throttling), restored settings between runs and waited 60 s. *Admit* it as a limitation.

**B11. "Were the MCU runs under the same conditions as Linux?"**
Same load scripts and the same load checks. *One difference:* Linux runs fix the Linux CPU speed, while MCU runs leave the board's default setting. That affects only the Linux side, which runs the load and sends setpoints. The MCU loop runs on its own clock.

---

## Part C — Weaknesses to admit yourself

Say these plainly if he asks "what are the limits of your method?". They are also on the "What our results do not show" slide.
1. **One set of boards**, and a pretend motor drive, not a real motor.
2. **2 repeats** per realistic condition; the heaviest-load repeats ran in one session.
3. **A stock kernel**, not `PREEMPT_RT`; **B-iso used affinity only**, not boot-time isolation (`isolcpus`, `nohz_full`). Both would likely help Linux.
4. **The MCU loop** uses the Arduino `micros()` schedule with a sleep and a final spin, not the planned Zephyr `k_timer`.
5. **No external referee for Linux**; Linux is measured with its own clock, the same way cyclictest does it.
6. **Explanations not proven by a dedicated test**, e.g. that kernel work moved onto the reserved core. The data fit it, but we didn't test it directly.
7. **Run order not randomised.**
8. **In the stress-ng test, the core placement and the load changed together:** A and B were pinned to core 0 with the load at 50/100 %, on purpose, to force competition.

**If you don't know an answer:** "We didn't test that. Our expectation is … because … ." Never guess a number.

---

**Sources (cyclictest method)**
- Linux Foundation, cyclictest `clock_nanosleep` option: https://wiki.linuxfoundation.org/realtime/documentation/howto/tools/cyclictest/options/nanosleep
- cyclictest manual page (Debian): https://manpages.debian.org/unstable/rt-tests/cyclictest.8.en.html
