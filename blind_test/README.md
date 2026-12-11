# Blind protocol test

Can someone who has only the documents program Mimic for a protocol it was not designed for?
On December 11, 2026 five fresh AI agents each got:

- `docs/isa.md`, `docs/host.md` and `docs/architecture.md` as of the first commit (before the fixes
  this test led to),
- [`tasks/BENCH.md`](tasks/BENCH.md), a note on the test bench API, and two black-box tools
  ([`tools/`](tools/)) to assemble a file and trace pins on the golden model,
- one protocol task from [`tasks/`](tasks/).

They saw no example programs, no source code and no graders. The task files are kept exactly as
given, so the paths in them point at the workspace the agents used.

Graders in [`grade/`](grade/) were written separately from each protocol's specification and judge
each program and driver on the golden model. Run them with `make blind`, or one at a time with
`python blind_test/grade/run.py can`. The final runs are in [`results/`](results/).

| Protocol | Checks | Memory words | SMs | Program |
|---|---|---|---|---|
| 1-Wire controller, standard speed (reset, presence, read ROM) | 5/5 | 18 | 1 | [onewire](programs/onewire/) |
| CAN 2.0A transmitter, 500 kbit/s; bit stuffing and CRC-15 on chip | 6/6 | 58 | 2 | [can](programs/can/) |
| I2S transmitter, 16-bit stereo | 3/3 | 14 | 1 | [i2s](programs/i2s/) |
| SWD controller: DP reads, WAIT retry, parity errors reported | 6/6 | 46 | 1 | [swd](programs/swd/) |
| Wiegand receiver, 1-32 bits, end-of-frame timeout | 2/2 | 18 | 1 | [wiegand](programs/wiegand/) |

## What was kept as written

Each program folder holds the agent's `.mim` files, `driver.py` and `NOTES.md`, unchanged and
not linted. Scratch scripts and logs were left out. The SWD driver keeps a fallback path to the
agent's workspace; it is not used, because the driver finds `swd.mim` next to itself first.

## Grader bugs

All four bugs were in the graders, never in the programs:

- Wiegand: the reader model released its lines between pulses, but a released `ui` pin reads 0 on
  the bench, so it now drives them high. Fixed before the first Wiegand run.
- 1-Wire: a write-0 slot was judged by the target's mode after the slot ended; now by the mode at
  the slot's falling edge.
- I2S: the grader stopped capturing before the FIFO drained; it now waits until BCLK is idle.
- CAN: the decoder did not expect a stuff bit after the CRC. It was then checked on every 11-bit
  identifier with one data byte.

## Not covered

- The RTL and the gate-level netlist: these runs used the golden model only, which the RTL matches
  cycle for cycle in the main test suite.
- Real hardware.
- CAN arbitration and CAN receive.

## Gaps the writers found in the documents

Each was checked against the model, assembler and loader and is now written into `docs/isa.md`,
`docs/host.md` or `docs/protocols.md`:

1. Without `opt`, side-set also applies to the loader's forced instructions, so side-set pins go
   low while a program loads (the SWD writer saw SWCLK low for about 2,800 cycles).
2. Pin levels after reset.
3. Which side-set bit goes to `SIDE_BASE`, and the delay range for any side-set width.
4. Assembler defaults: wrap, blocking `push`/`pull`, the `.crc` initial value, autopull syntax.
5. Open-drain pins need no direction bit.
6. After an FJOIN the other direction has no capacity.
7. A multi-bit `OUT` or `IN` feeds only bit 0 to the CRC; autopush happens only on `IN`.
8. "About 9 Mb/s" is the raw SPI rate; feeding a FIFO one word at a time measured about 2.2 Mb/s
   on the bench (the I2S writer still kept up, with about 17% margin).
9. Several words to one FIFO in a frame need `INC` cleared.
10. A `WAIT` watches one pin, so "either pin, with a timeout" needs a polling loop.
11. `protocols.md` said the FIFOs hold 16 bytes each way; they hold 8, or 16 in one direction when
    joined.
