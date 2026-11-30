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

About 1.5 minutes. First test: we fill the Linux chip with dummy programs that just keep it busy. From left to right we add more of them, from nothing up to all four cores fully busy. Then we check: does our 10 millisecond loop still run on time? Each dot is the latest tick in a run, so lower is better. The dashed line is our limit, one millisecond; above it means we missed. Blue is normal Linux. As soon as the board gets busy, it shoots over the line, up to 22 milliseconds late, because normal Linux takes turns fairly and our loop has to wait in line. Orange and purple use SCHED_FIFO, which is like a VIP pass: our loop always goes first. Zero misses. Green is the microcontroller, a separate chip. It stays at about 8 microseconds every time, because the busy programs can’t even reach it. So against busy programs the VIP pass is enough. But real devices also handle network traffic. That’s next.

## 8. Under network + CNN, every Linux setup missed 1 ms

About 2 minutes. Now a real workload: Wi-Fi traffic, an AI model called a CNN, and then both at once. The chart reads the same way: each dot is the typical worst tick, lower is better, and above the dashed line means we missed. With network traffic, every Linux setup gets close to the line. Under both loads, normal Linux is around 6 milliseconds late, and even the VIP setups reach the line. Only green, the microcontroller, stays near 10 microseconds: 34 times better than SCHED_FIFO and over 600 times better than normal Linux. The bottom row counts the misses under both loads: normal Linux 3.5 percent of its ticks, SCHED_FIFO about 1 in 4,000, the reserved core even more, and the microcontroller zero out of 20,000. And here’s the key: with the CNN alone, SCHED_FIFO had zero misses. So it’s the network traffic that breaks it. Why? Next slide.

## 9. Reserving a core moved the kernel’s work onto it

About 2 minutes. Here we look inside Linux, on core 3, where the reserved-core version runs our loop. Orange is plain SCHED_FIFO, purple is the reserved core. Left chart: how often other cores interrupt this core with requests. Middle: network follow-up work, called softirqs. Right: how busy the core is. Taller bar means more. Look at purple under both loads. The reserved core is only about a quarter busy, so it’s mostly idle, but it gets 11 times more requests and twice the network work. What happened: we cleared that core so our loop would have it to itself, but Linux saw a quiet core and sent its own background work there. And that kernel work always goes first, even before a VIP thread. So the reserved core missed about ten times more often than plain SCHED_FIFO. The lesson: SCHED_FIFO protects you from other programs, but not from the kernel itself.

## 10. On the MCU, one priority setting decided the result

About 1.5 minutes. So far the microcontroller looks perfect, but it wasn’t at first. Here we run the loop on the microcontroller with and without new speed settings, called setpoints, arriving from Linux, at the default priority and at a tuned one. Each dot is one run’s latest tick; further right means later; the dashed line is the 1 millisecond limit. Lower number means higher priority. By default the thread that receives messages from Linux has priority 5 and our loop has 14, so the messages win. In the second row, default priority with messages arriving, the worst tick is about 0.8 milliseconds, almost at the limit: every time a message came in, our loop had to wait. Then we changed one line: the loop gets priority 4, above the messenger. Now the worst tick is about 8 microseconds, roughly 100 times better. A real-time system only helps if you put the right thing first.

## 11. Every speed command reached the drive

About 1.5 minutes. Now the whole chain, left to right: Linux analyses the vibration and picks a speed; the bridge passes on only the latest value; the microcontroller reads it once per tick; the drive board gets it as a signal and checks it. The test: does every command arrive, and how long does it take, at each load? The big number says it: 1,920 commands, none lost, none wrong, none extra. In the chart, further right means longer. The green bars show how long until the drive sees the command; they stay the same at every load, because that delay comes from the drive signal itself, not from Linux. The blue diamonds show the trip from Linux to the microcontroller, which gets a bit slower under load. So Linux load only makes new commands arrive a little later; the control loop never waits for them.

## 12. Recorded demo: watch the deadline hold while Linux is busy

About 4 minutes. Say first that the demo was recorded on our bench and nothing runs live: each loop ran alone for 100 s on the same board with the same load, switched on after 30 s, and the paper’s numbers come from 30-minute runs with 2 repeats. Tell the room what to watch (the light, then the three lanes after the yellow line), then play the video, about 3 minutes 45 seconds. Captions in the video (bottom right, under the charts) say what is happening; read them out as they appear. If the file will not play, show the replay of the paper’s runs instead.

## 13. What our results do not show

About 1.5 minutes. Before we finish, four things our results don’t show. One: the AI model was never trained; it’s realistic workload, not a fault detector. Two: we never tried a Zephyr kernel timer on the microcontroller; the loop used the Arduino sketch’s own timing. Three: some explanations, like the kernel’s work landing on the reserved core, fit our data but weren’t proven with a dedicated test. Four: we used the normal Linux kernel, not the special real-time version, which would probably do better. Also: one set of boards, a pretend motor drive, and two repeats per test.

## 14. Conclusion

About 1.5 minutes. Four findings. One: the VIP setting on Linux beats busy programs, but not the kernel’s own work; with network plus the AI model, every Linux setup missed the deadline. Two: reserving a core made it worse, because the kernel moved its own work onto it. Three: the microcontroller kept every tick within about 10 microseconds, and all 1,920 commands arrived. Four: on the microcontroller, one priority setting made a hundred-times difference. So, can one board run heavy analytics and still hit a 10 millisecond deadline? Yes, if you split the work: analytics on Linux, and the control loop on the real-time chip, at the top priority there. Then go to the last slide: thank you and questions.

## 15. Thank you

Open the floor. Likely questions: why not the real-time Linux kernel (not tested, it is in our limitations); why the microcontroller runs are shorter (its memory holds only 10,000 ticks, so we compare in blocks of 10,000); how the microcontroller's timing is measured (its hardware cycle counter, same lateness definition as on Linux).
