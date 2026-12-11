# Task: I2S audio transmitter

Work folder: /home/claude/blind/work/i2s/

Send 16-bit stereo audio in the standard (Philips) I2S format:
BCLK on GPIO 8 (`uo0`), WS (LRCLK) on GPIO 9 (`uo1`), SD on GPIO 10 (`uo2`).
BCLK period 32 chip cycles (16 low, 16 high), continuous and evenly spaced while audio plays.
32 BCLK periods per frame: WS low for the left word, high for the right. Data changes on BCLK
falling edges and is sampled by the receiver on rising edges; WS changes one BCLK before the
MSB of each word (the MSB comes in the first BCLK period after the WS edge). Samples are
two's complement, MSB first.

`driver.py` must provide:
- `async def setup(b)`
- `async def play(b, samples: list[tuple[int, int]])`: (left, right) signed 16-bit pairs,
  played back to back with no gaps in BCLK. Return when all are queued.
The tester plays about 16 frames and decodes them on the pins.
