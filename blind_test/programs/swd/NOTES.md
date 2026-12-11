# SWD controller on Mimic: notes

## Status

I believe it works. Tested in the simulator against my own stub SW-DP in `demo(b)`. The stub
samples SWDIO on SWCLK rising edges and changes its output after them. It needs a line reset
of at least 50 ones and 2 zeros, checks the request's start, stop, park and parity bits, and
checks for bus contention on every bit it drives. These tests pass:

- line reset (60 clocks high, 4 idle clocks low), then DP reads of 0x0, 0x4, 0x8 and 0xC.
  The requests on the wire are 0xA5, 0x8D, 0x95 and 0xBD, all correct.
- a wrong data parity bit, reported as `parity_ok = False`
- a WAIT ack (2), followed by a normal read
- a slow target whose output changes 10 cycles after each rising edge
- SWCLK is 16 cycles rise-to-rise throughout a transfer. The only longer cycle is 17, between
  the line reset's high phase and its idle cycles.

## Program

`swd.mim` runs on SM 0 and uses **46 of the 64 words**.

- SWCLK (GPIO 0) is driven by an optional side-set. SWDIO (GPIO 1) is push-pull, driven
  through OUT and SET pins. The chip releases it with `set pindirs, 0`, and the board's
  pull-up holds it high while released.
- Command protocol through the TX FIFO:
  - `1` asks for a line reset. One word is pushed when it is done.
  - `0`, `4`, `8` or `0xC` asks for a DP read of that register.
- The chip builds the request byte from the address with the ALU:
  `0x85 | A2<<3 | A3<<4 | (1^A2^A3)<<5`, then sends it LSB first.
- Turnaround and sampling:
  - The chip releases SWDIO on the falling edge after Park, and gives one turnaround clock.
  - It samples ACK, data and parity on the tick that raises SWCLK. Because of the
    synchronizer, that is the pad value about 2 cycles before the rising edge, so the target
    has had about 13 cycles since its own rising edge.
- Reading the reply:
  - ACK is read into ISR, bit-reversed into X to compare with OK, and shifted down with
    `in null, 29`, which autopushes it (threshold 32).
  - The 32 data bits autopush themselves.
  - The CRC unit, configured as a parity accumulator (`.crc 1 reflect in`, cleared after the
    ACK), takes the 32 data bits and the parity bit. Bit 0 of the final status word pushed
    from CRC is 0 when parity is OK.
- After the parity bit (or after the ACK on a non-OK reply) there is one turnaround clock.
  The chip then drives SWDIO low for 4 idle clocks and goes idle with SWCLK high.
- Words pushed per read: ACK, then data only when ACK = OK, then the status word.
  `read_dp` reads 3 words or 2 words to match.

## What was hard / judgement calls

- **Turnaround timing.** ADIv5's "one turnaround cycle" is ambiguous about which rising edge
  starts the target driving. I followed the task wording, which matches CMSIS-DAP:
  - the host drives Park before rising edge 8
  - rising edge 9 is the turnaround
  - the target drives ACK0 after rising edge 9, and the host samples it before rising edge 10
  - after the data parity bit, sampled before rising edge 45, rising edge 46 is the
    turnaround, and the host drives again from the falling edge after it

  A target model that starts driving one edge earlier would give a shifted ACK.
- Keeping every bit at exactly 16 cycles. The post-ACK bookkeeping (compare, push, CRC
  clear) is placed inside the low phase of the first data bit, or of the turnaround on the
  fail path, so no clock gets stretched.

## Doc gaps and errors found

- **Mandatory side-set and the loader.** isa.md says side-set applies "on every tick the
  instruction issues". With `.side_set 1` (not `opt`), the loader's forced instructions
  (host.md, "Set initial pin levels ... with forced `set` instructions", and the forced
  `pull`/`mov` for `.crc`) carry side-set bits of 0. They therefore drove SWCLK low for about
  2,800 cycles during `b.load`, which produced a spurious SWCLK rising edge once the program
  started. Neither doc warns about this. I fixed it with `.side_set 1 opt`.
- isa.md GPIO table: "`0-7` | `uio[7:0]`" does not say whether GPIO 0 is `uio0` or `uio7`.
  The task text, "GPIO 0 (`uio0`)", settled it.
- isa.md: "`FJOIN_TX` or `FJOIN_RX` gives one direction all four (and empties both)" does not
  say whether the other direction is then unusable, as on the RP2040. I avoided joins.
- isa.md's assembler section does not say:
  - whether `push`/`pull` default to `block`
  - whether `.shift_out right` may omit the threshold
  - what `.crc` uses as `init` when none is given

  I wrote `block` and `init 0` explicitly. The assembler accepted the rest.
- isa.md links to files that are not in the kit: `sw/mimic/isa.py`, `sw/mimic/model.py`,
  `programs/pulse_capture.mim`, `verification.md` and `protocols.md`.
- The meaning of the Parity row, "`1 reflect` | bit 0 is the parity of the fed bits", is
  clear, and it worked as described.
