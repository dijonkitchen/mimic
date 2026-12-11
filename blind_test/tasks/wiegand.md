# Task: Wiegand card reader receiver

Work folder: /home/claude/blind/work/wiegand/

A card reader drives two lines into the chip: D0 on GPIO 16 (`ui0`) and D1 on GPIO 17 (`ui1`),
both idle high. Each bit is a low pulse on D0 (a 0) or D1 (a 1), 20 µs long, with 200 µs from
one pulse start to the next, MSB first. A frame (card read) ends when no pulse arrives for
500 µs. Frames may have any length from 1 to 32 bits (26 is the common one).
The chip must count the bits and detect the end of the frame; the host reads results only.

`driver.py` must provide:
- `async def setup(b)`
- `async def read_card(b) -> tuple[int, int]`: wait for the next frame and return
  (bit_count, value), value holding the bits as received with the last bit in bit 0.
The tester sends a 26-bit frame, waits, then sends another.
