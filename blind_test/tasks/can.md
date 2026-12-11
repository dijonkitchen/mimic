# Task: CAN 2.0A frame transmitter

Work folder: /home/claude/blind/work/can/

Transmit classic CAN data frames (standard 11-bit identifier) on GPIO 8 (`uo0`), push-pull,
1 = recessive (idle), 0 = dominant, at 500 kbit/s (120 chip cycles per bit).
Each frame: SOF, 11-bit identifier, RTR=0, IDE=0, r0=0, 4-bit DLC, 0-8 data bytes, 15-bit CRC
(CAN polynomial 0x4599 over SOF through data), CRC delimiter, ACK slot (send recessive), ACK
delimiter, 7-bit EOF, then at least 3 recessive intermission bits. Bit stuffing (a complement
bit after five equal bits) applies from SOF through the CRC sequence. The chip must do the
stuffing and the CRC; the host passes only the identifier and the data bytes.

`driver.py` must provide:
- `async def setup(b)`
- `async def send(b, ident: int, data: bytes)`: queue one frame (len(data) 0-8).
The tester sends several frames, including ones whose identifier and data force stuffing.
