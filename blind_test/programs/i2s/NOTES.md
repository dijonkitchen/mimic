# I2S transmitter on Mimic: notes

## Status
I believe it works. In the simulator, decoded on the pins by the receiver stub in `demo(b)`
(sampling WS and SD on BCLK rising edges), all frames match bit for bit:
- `driver.py` demo: 18 frames (including full-scale +32767/-32768, -1, -2), every BCLK period
  exactly 32 cycles (16 high / 16 low), and WS/SD never change while BCLK is high.
- `scratch/t_long.py`: 40 frames from two back-to-back `play()` calls with no BCLK gap, then a
  deliberate drain, then two more calls (11 frames). All 51 frames decode correctly; the only
  irregular BCLK period is the one where the host deliberately sent nothing.

## Design
- One SM (SM 0), clock divider 1, `side_set 2` (bit 0 = BCLK on uo0/GPIO 8, bit 1 = WS on
  uo1/GPIO 9), `out pins` 1 bit to SD on uo2/GPIO 10. OSR shifts left, autopull at 32, TX FIFO
  joined (4 words).
- Host passes one 32-bit word per stereo frame: `(left << 16) | (right & 0xFFFF)`. The chip
  does all the framing: every bit period is two instructions (`out ... side BCLK=0 [15]`, then a
  loop/`set` instruction with `side BCLK=1 [15]`), so loop control costs nothing and the timing
  is cycle-exact. WS goes high on the falling edge that puts out the left LSB and low on the one
  that puts out the right LSB, i.e. one BCLK before each MSB (Philips format).
- Prologue (runs once): wait (BCLK low, WS high) for the first word, then one BCLK period with WS
  high and one with WS low, so even the first left word is preceded by a proper WS falling edge.
- Underrun: if the FIFO runs dry, the `out` at the start of the next frame stalls with BCLK low
  and WS low (the WS edge for that frame has already happened), and continues without losing
  data when words arrive. That is a gap in BCLK, so it only should happen after the last sample.
  After the last sample the bus therefore rests with BCLK low.

## Memory
14 of the 64 words (4 prologue words + a 10-word frame loop).

## Can the host keep up?
A frame lasts 32 x 32 = 1024 cycles and needs one word. Measured on the bench:
`put` of 1 word = 856 cycles (an `FLEVEL` read of ~460 plus a write frame of ~396),
`put` of 2 words = 1112 (so ~256 cycles per extra word in the same frame).
So even one word per `put` fits (856 < 1024, about 17% margin), and `play()` passes the whole
list to a single `put` so the bench can batch. With 4 FIFO words plus the OSR the chip has
about 5 frames (~85 us) of buffer. A real host with more jitter than that
(e.g. MicroPython GC pauses) would underrun; then BCLK pauses rather than playing garbage.
The margin is thin in the worst case (single-word puts): this is close to the host port's limit
for this sample rate (60 MHz / 1024 = 58.6 kHz frames).

## Doc gaps / errors hit
- isa.md: "Side-set writes `SIDE_COUNT - SIDE_EN` pins starting at `SIDE_BASE`" does not say
  which bit of the side-set value goes to `SIDE_BASE`. I assumed bit 0 -> `SIDE_BASE` (as on
  PIO); the simulator agrees.
- isa.md: "the rest are delay (0-255 with no side-set, 0-31 with three side-set bits)": the
  two-bit case (6 delay bits, 0-63) has to be inferred; it worked.
- isa.md gives no reset value for the OSR count ("0-32; 32 is empty") or says whether `load`
  leaves OSR empty. I avoided depending on it with an explicit `pull block` in the prologue.
- BENCH.md: `b.put(sm, *words)` "waiting for room" does not say whether words are batched into one
  SPI frame; measured above that they are (856 cycles for 1 word, 1112 for 2).
- BENCH.md: `b.write(addr, *words)` with several words increments the address (the second word
  to an SM's TXF went to the next register, not to the FIFO). Not stated; I did not use it.
- host.md `FDEBUG` "[15:12] stalled on an empty TX FIFO": the flag is set by the deliberate
  blocking `pull` while idling before the first sample, so it is not an error indicator for this
  program.
- isa.md / host.md link to files not in the kit (`sw/mimic/isa.py`, `model.py`,
  `verification.md`, `protocols.md`); I used only the three docs.
- host.md "about 9 Mb/s of payload" is the raw SPI burst rate; through the bench's `put` a
  single-word transfer is ~856 cycles (~2.2 Mb/s), which is what matters for streaming.
