# Wiegand receiver on Mimic: notes

## Status
I believe it works. In the simulator, with my own reader stub (20 us low pulses, 200 us
period, MSB first), demo() received frames of 1, 1, 3, 4, 26 and 32 bits, all correct
(bit count and value), including a 26-bit frame followed 2 ms later by a 32-bit frame.
Output of that run: `demo_output.txt` (run with `WIEGAND_LONG=1`; without it the demo
uses only short frames and takes about a minute).

Memory: **18 of the 64 words** (SM 0, origin chosen by the loader).

## How it works (`wiegand.mim`, SM 0, clkdiv 1)
- `IN_BASE` = ui0 (D0, GPIO 16); D1 is pin 1 relative (GPIO 17).
- At start it waits for both lines to be high, so lines that read low before the
  reader drives them are not taken for a bit.
- Idle loop polls `jmp !pin 0` / `jmp !pin 1` (3 cycles per round).
- On a pulse, `in pins, 1` shifts in D0's level: 0 during a D0 pulse, 1 during a D1 pulse
  (D0 is idle high then). ISR shifts left, so the last bit lands in bit 0, and the ISR
  count is the bit count (no autopush; 32 bits fit).
- It waits for both lines high, then polls for the next pulse with a countdown in X:
  8000 rounds x 3 cycles = 400 us after the pulse ends (about 420 us after the pulse
  starts). The next bit normally starts 180 us after the previous one ends; the task's
  end-of-frame is 500 us without a pulse, so the threshold sits between the two.
- On timeout the chip pushes the value, then the bit count (`mov x, count`, `and x, 0x3F`,
  `mov isr, x`, `push`), and goes back to idle. The RX FIFO is joined (4 words), so two
  frames can wait for the host.
- The host (`read_card`) only does `b.get(0, 2)` and returns `(count, value)`.

## What was hard / doc gaps
- BENCH.md: "`b.drive(gpio, level)` ... `level=None` releases it. `uio` pins are wired-AND
  with the chip and have pull-ups." It does not say what a released `ui` pin reads. It reads
  0, so a stub that only drives pulses low and "releases" them leaves D0/D1 permanently low;
  my first run hung for 10 minutes on that. The stub now drives the idle level 1 explicitly.
  (This is also why the program waits for both lines high at start.)
- BENCH.md: "`await b.get(sm, count=1, limit=200_000)`" — the unit of `limit` is not stated
  (I assumed chip cycles). A 26-bit frame is ~340,000 cycles, so `read_card` uses a much
  larger limit (20,000,000).
- isa.md links files that are not in the kit: "[pulse capture](../programs/pulse_capture.mim)
  is four instructions for this reason", `sw/mimic/model.py`, `protocols.md`,
  `verification.md`, the decisions pages. Not needed here, but the pulse-capture example
  would have been useful.
- A `WAIT` can watch only one pin, so "wait for a pulse on D0 or D1 with a timeout" has to be
  a polling loop with `jmp x--` rather than `wait ... timeout`. Not a doc error, just a
  limitation worth knowing.
- isa.md does not say what the assembler does with the wrap points when a program has no
  `.wrap_target`/`.wrap`; I avoided relying on it (the program ends with `jmp idle`).

## Limits
- Pulses must be longer than a few cycles (polling is every 3 cycles; 20 us is 1200 cycles).
- A gap between pulses longer than ~420 us (start to start) ends the frame; frames longer
  than 32 bits keep only the last 32 bits and report a count of 32.
- If the host does not read and more than two frames arrive, the blocking push stalls the
  SM and later bits are lost until the host reads.
