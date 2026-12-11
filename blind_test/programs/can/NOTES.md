# CAN 2.0A transmitter on Mimic: notes

## Status
I believe it works. In the simulator, the `demo(b)` in `driver.py` sends 7 frames. They include
all-dominant and all-recessive identifiers and data (heavy stuffing), DLC 0, and identifier
0x009 with no data, whose CRC ends in five dominant bits so a stuff bit follows the CRC.
`stress.py` sends random frames at random moments (seeds 1-5, 8 frames each). `margin.py`
puts the header and the data words with long gaps between them. Every frame matched,
bit for bit, an independent Python reference (stuffing, CRC-15, tail). Every level change fell
on a 120-cycle boundary measured from SOF. The decoder destuffed the frames, the CRCs checked,
and back-to-back frames had 13 recessive bits between them (CRC delimiter, ACK, ACK
delimiter, 7 EOF bits, 3 intermission bits).

## Memory: 58 of 64 words
- `can_framer.mim`, SM0, 42 words at origin 0.
- `can_line.mim`, SM1, 16 words at origin 42.

## Design
- Host (`send`): word 0 is `ident<<21 | len<<17`. The data bytes follow, packed MSB first
  (byte 0 in [31:24]). The host passes nothing else: no SOF, RTR, IDE or r0 bits, no CRC
  and no stuffing.
- SM0 (framer): pulls the header, then waits until the frame's data words are in its 4-word
  TX FIFO (TXE, plus STATUS with `.status tx 2`). After that a slow host can't starve the line
  mid-frame. It then emits SOF, the identifier, three dominant bits (RTR, IDE, r0), the DLC,
  the data and the CRC. Each bit goes out as one word pushed with `.route` into SM1's TX FIFO.
  Bits come out with `out isr,1 ; push`, and the dominant bits with `in null,1 ; push`.
  CRC_FEED_OUT and CRC_FEED_IN feed every bit to the CRC unit: poly `0x4599<<17`, MSB first,
  init 0, reset with `set crc,0` at each frame. The CRC sequence is `mov osr, crc` followed
  by 15 `out` bits. Then come 13 tail words of value 3, which mean "recessive, don't stuff".
- SM1 (line, stuffer): `out x,32` (autopull) gets a bit word and `mov pins,x` drives uo0.
  ISR (shifted left) keeps the history of transmitted bits. After a stuffable bit, the test
  `((ISR+1) & 0x1E) == 0` is true exactly when the last five bits on the wire were equal. If
  so, `~ISR` goes out as the stuff bit and is also shifted into the history. That way a stuff
  bit counts towards the next run, and a stuff bit after the last CRC bit comes out right.
  Every path lasts exactly 120 cycles, set with delays. Between frames SM1 stalls on an
  empty FIFO with the line recessive.
- `setup` loads both programs and starts them. Before loading, it writes SM1's PINCTRL and
  forces `set pins,1`, so uo0 goes recessive about 1,200 cycles after setup starts instead
  of about 7,800.

## What was hard / caveats
- uo0 comes out of chip reset at 0, which is dominant for CAN. It stays dominant until
  `setup` runs, about 1,200 cycles into it. Nothing in a program can change that.
- Margin: before I added the wait in SM0, a header arriving more than about 1,200-1,500 cycles
  ahead of its data words corrupted the frame. Now SM0 waits, so the frame doesn't start
  until its data is there.

## Doc gaps / unclear points
- isa.md: "Outputs are registered" and the GPIO table say nothing about the level that
  `uo` pins come out of reset with. "After reset: `CLKDIV` 1, ... everything else 0" covers
  only the configuration registers. In the model uo0 starts low.
- `.initial CS=1 SCK=0 ; their first levels` sits next to `.pindirs`, so it's unclear whether
  it works for output-only `uo` pins, which have no direction. It does (the loader uses
  `set`, so `.set_pins` must cover the pin).
- "With `CRC_FEED_OUT`, the CRC unit takes bit 0 of the shifted-out bits (the bit that goes
  to the first pin)" together with "fed one bit per `IN` or `OUT`": the CRC gets only one bit
  even from a multi-bit OUT. The doc doesn't say whether that includes `out null, n` and
  `out isr, n`. I fed only single bits. `out isr,1` does feed the CRC (checked).
- Assembler syntax is shown only as `.status rx 2`, `.shift_out left 8` ("threshold without
  autopull") and `.shift_in right autopush 8`. I guessed `.status tx 2` and
  `.shift_out right autopull 32` by analogy, and both were accepted.
- `OUT` with destination `ISR`: "the count becomes the bit count for `OUT`". The doc doesn't
  say whether that can trigger an autopush. I used an explicit `push`.
- isa.md links to `sw/mimic/isa.py`, `model.py`, `verification.md` and `protocols.md`, and
  architecture.md links to `architecture.svg` and the decision records. None of them are in
  the kit.
