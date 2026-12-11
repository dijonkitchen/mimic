# 1-Wire controller (standard speed) on Mimic

Files: `onewire.mim` (the SM program), `driver.py` (`setup`, `reset`, `write_bytes`,
`read_bytes`, plus `demo(b)` with a cycle-level slave stub).

## Does it work?

I believe so. In the simulator, against my own slave stub (DS18B20-like: presence, Read ROM
0x33, Skip ROM + Read Scratchpad 0xCC 0xBE), the demo reads the 8-byte ROM and the 9-byte
scratchpad correctly (both CRC-8s check), the slave receives exactly `33 cc be`, presence is
detected for an early (15-75 us), a typical (30-150 us) and a late (60-120 us) presence pulse,
and no presence is reported with the device absent. The stub holds a read-0 low for only 15 us
(the spec minimum) and the samples still land inside it.

Measured on the GPIO 0 trace (60 MHz cycles / 60):

| Item | Measured |
|---|---|
| Reset low | 480.0 us |
| Presence sample | 70 us after release |
| Release to next slot | 485-486 us (>= 480) |
| Write-1 / read-slot low | 6.0 us |
| Write-0 low | 61.0 us (60 is the spec minimum; 1 us margin) |
| Bus sampled | 9 us after the slot's falling edge |
| Slot period within a byte | 70.0 us (recovery 9 us after a write-0) |
| Gap between bytes | 76-108 us (extra recovery while the next command is fetched; harmless) |

The pin is open-drain (`.opendrain uio0`): the program only ever writes 0 (pull low) or 1
(release). `PINOE` bit 0 reads 0 with `PINOUT` 1 at idle, so the bus is released, not driven high.

## Memory

18 of the 64 words (one SM, SM 0, origin 0).

## Design

Clock divider 60, so one tick is 1 us and every delay in the program is in microseconds.
The host sends one command word per operation; the chip does all timing and bit framing:

- `0x100`: reset + presence. The chip pushes a word whose bit 31 is the bus level 70 us after
  release (0 = presence); `reset()` returns `bit31 == 0`. The SM then keeps the bus released
  for the rest of the 480 us before it takes the next command.
- `0x0dd`: eight slots for byte `dd`, LSB first (`out pins, 1` with right shift). Each slot:
  pull low, at 6 us write the data bit to the pin (1 releases = write-1 / read slot, 0 keeps it
  low = write-0), sample at 9 us with `in pins, 1`, release at 61 us, next slot at 70 us.
- `0x200 | dd`: the same, and push the eight sampled bits (byte in bits 31:24 because `IN`
  shifts right). A read is `0x2FF` (all read slots), the standard 1-Wire "touch".

`write_bytes` sends the last byte with the push flag and waits for that word, so it returns
only after the last slot is finished on the bus. `read_bytes` keeps at most two pushing
commands in flight so the 2-word RX FIFO can never block the SM while the host is still
blocked writing the TX FIFO (putting everything first would deadlock for 6+ bytes).

Not done: CRC-8 checking of read data. The task's API returns raw bytes and names no CRC
result, so the CRC is the caller's (my demo checks it on the host only to validate the test).
The chip could do it (`.crc 0x8C reflect in` would feed every sampled bit), but `in pins`
samples during write slots too, so the host would have to reset the CRC per read sequence;
I left it out rather than invent an API.

## What was hard / doc notes

Nothing was hard; the program assembled and worked on the first simulator run. Points the
docs left unclear, which I settled by testing:

1. Open-drain and pin direction. isa.md: "In open-drain mode a `uio` pin's output value
   controls its enable: writing 0 drives the pad low, writing 1 releases it". It does not say
   whether `PINDIRS` (or `.pindirs`) must also be set, or what a pindir of output does in
   open-drain mode. I did not set `.pindirs`; `PINOE` bit 0 then follows the inverted output
   value, which is what 1-Wire needs.
2. `.wrap` placement. The assembler section only shows `.wrap_target / .wrap  ; the free loop`.
   It does not say that `.wrap` goes after the last instruction of the loop (pioasm's
   convention), and `asm.py`'s printed configuration does not show the wrap points, so this was
   confirmed only by the program working (otherwise every read would fall into the reset code).
3. isa.md and architecture.md link to files that are not in the kit (`sw/mimic/isa.py`,
   `sw/mimic/model.py`, `protocols.md`, `verification.md`, `decisions/...`), e.g.
   "See [protocols](protocols.md)." Not needed here.
4. Input latency with a clock divider: "Inputs pass through a two-flip-flop synchronizer, so an
   SM sees a pad two cycles after it changes" is in cycles, not ticks; with a divider of 60 the
   sample is effectively at the tick (2 cycles = 33 ns later), which matched the trace.
5. Minor: BENCH.md says `asm.py` "prints the words and the configuration", but the printed
   `Config(...)` has no wrap or side-set fields.
