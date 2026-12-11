# Task: 1-Wire bus controller (standard speed)

Work folder: /home/claude/blind/work/onewire/

The bus is GPIO 0 (`uio0`), with a pull-up; devices only ever pull it low.
Implement a 1-Wire controller at standard speed (Maxim/Analog Devices 1-Wire timing):
reset with presence detect, write bits/bytes (LSB first), read bits/bytes (LSB first).
Target timings: reset low 480 µs, then sample presence about 70 µs after release, finishing
the reset after 480 µs more; write-1 low about 6 µs in a 70 µs slot; write-0 low about 60 µs
in a 70 µs slot; read slot low about 6 µs, sample about 9 µs after the slot starts, slot 70 µs.
The controller must never drive the bus high.

`driver.py` must provide:
- `async def setup(b)`: load and start whatever the chip needs.
- `async def reset(b) -> bool`: send a reset; return True if a device answered with presence.
- `async def write_bytes(b, data: bytes)`
- `async def read_bytes(b, n: int) -> bytes`
The tester calls setup once, then e.g. reset, write_bytes(b"\x33") (Read ROM), read_bytes(8).
