# Task: SWD (Arm Serial Wire Debug) controller, DP reads

Work folder: /home/claude/blind/work/swd/

SWCLK on GPIO 0 (`uio0`), driven by the chip. SWDIO on GPIO 1 (`uio1`), bidirectional with a
pull-up: the chip drives it for the request and releases it for turnaround and the target's
reply. SWCLK period 16 chip cycles. The target samples SWDIO on SWCLK rising edges and changes
its own output after SWCLK rising edges (ADIv5).
Implement:
- line reset: at least 50 SWCLK cycles with SWDIO high, then at least 2 idle cycles with SWDIO low.
- a DP read: 8-bit request (Start=1, APnDP=0, RnW=1, A[2:3], Parity, Stop=0, Park=1, LSB first),
  one turnaround cycle, 3-bit ACK from the target (LSB first; OK = 0b001 read as bits 1,0,0),
  then on OK 32 data bits and a parity bit from the target, then one turnaround cycle back
  to the controller and a few idle cycles with SWDIO low.
The chip computes the request parity and checks the data parity; the host passes only the
register address (0, 4, 8 or 0xC).

`driver.py` must provide:
- `async def setup(b)`
- `async def line_reset(b)`
- `async def read_dp(b, addr: int) -> tuple[int, int, bool]`: (ack, data, parity_ok);
  ack is the 3-bit value as received, LSB first (OK = 1). If ack is not OK, data may be 0.
The tester does a line reset, then reads DP 0x0 (IDCODE).
