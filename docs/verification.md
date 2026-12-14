# Verification

The question for a reprogrammable chip is not whether one protocol works but whether every
instruction does what the ISA says in every combination, so that programs nobody has written yet
will work. The verification is built around that.

```
            docs/isa.md (the specification)
              │                        │
              ▼                        ▼
   golden model (Python)  ◀── directed ISA tests: expected values computed from the spec
              │                         (Python arithmetic, published CRC check values,
              │                          cycle counts from the timing rules)
              │ lockstep: every output pin, every cycle; SM registers every 1-16 cycles
              ▼
         RTL (Verilog)  ◀── random programs (any 32-bit word is an instruction), random
              │              configuration, pin noise and host traffic
              │         ◀── protocol scenarios against device models written from each
              │              protocol's specification
              ▼
   gate-level netlist (same scenarios)    LibreLane / Tiny Tapeout precheck
```

## 1. A golden model that runs the same tests

[`sw/mimic/model.py`](../sw/mimic/model.py) is a cycle-accurate model of the whole chip at the
pin level: input synchronizers, the SPI host port bit by bit, the three state machines, FIFOs,
routing, IRQs, the latch memory's write latency. It is written the way the RTL is (compute all
next-state values from the current registers, then commit), so a difference between them is a
bug in one of them, never a modelling convention.

Every test is a *scenario* (`async def scenario(bench)`) that talks to the chip only through its
pins: it loads programs through the SPI port, drives peripherals, reads FIFOs. The same scenario
runs on three targets through one `Device` interface:

| Target | Runner | Time |
|---|---|---|
| Golden model | `pytest` (`make test`) | ~1.5 min for all |
| RTL, Icarus Verilog, model in lockstep | cocotb (`make rtl`) | ~12 min for all |
| Gate-level netlist (IHP cell models), model in lockstep | cocotb (`make gl`) | ~25 min for all |

In lockstep ([`test/test.py`](../test/test.py)) the RTL and the model take the same inputs every
cycle; any difference in `uo_out`, `uio_out` or `uio_oe` fails the test at that cycle with both
values, and the SMs' internal registers (PC, X, Y, ISR, OSR, CRC, POLY, shift counts, delay)
are compared through cocotb's hierarchy access every 16 cycles, every cycle in the random tests.

## 2. Directed tests from the specification

Lockstep only proves the RTL and the model agree. The directed tests ([`scenarios.py`](../sw/tests/scenarios.py),
`isa_*`) check the model (and so the RTL) against the specification, with expected values
computed independently:

- **ALU**: every operation on edge values (0, all ones, sign bit, shift counts above 31) against
  Python arithmetic, through both `ALU` and `ALUI`.
- **Shifts**: `IN` and `OUT` in both directions with counts 1, 3, 8, 17, 31, 32, checking the
  shifted value and what remains, and the `MOV` operations (invert, bit reverse, byte swap).
- **Conditions**: every `JMP` condition taken and not taken, including unsigned `X<Y` and the
  decrement of `X--`.
- **CRC unit**: three published check values from the string `123456789`: CRC-32 `0xCBF43926`
  (equal to `zlib.crc32`), CRC-16/CCITT-FALSE `0x29B1` (MSB-first, left-aligned) and the USB
  CRC16 `0xB4C8` (reflected).
- **Timing**: side-set with delay, a `WAIT` that times out (X + 1 ticks), and the fractional
  clock divider, measured in cycles on the pins against the timing rules in the ISA.
- **EXEC and IRQs**: `OUT EXEC` running a word from the FIFO; an IRQ handshake between two SMs.
- **Waits and pin priority**: an edge wait re-arms on every `WAIT`; side-set beats `SET` on the
  same pin; the higher-numbered SM wins a shared pin (added after the mutation test, below).

They drive a stopped SM through the debug path (`INSTR` writes and `X` reads over SPI), so the
same tests exercise the host port and the debugger.

## 3. Random differential tests

Any 32-bit word is a valid instruction (reserved opcodes are `NOP`s, unused bits are ignored), so
random words exercise every encoding, including the ones no assembler emits. Each random test:

- fills all 64 words with random instructions, shaped so programs keep moving (waits mostly time
  out, few IRQ waits, delays mostly short) and with random unused bits;
- gives each SM a random configuration (dividers with fractions, side-set, shift directions and
  thresholds, autopush/autopull, FIFO joins, routing, pin bases and counts, CRC modes) and
  open-drain pads;
- runs all three SMs together while random pins toggle and the host does random things: FIFO
  writes (biased toward 0, 1 and all ones so equal operands happen), FIFO reads, IRQ set and
  clear, debug reads, forced instructions, configuration and instruction-memory writes while the
  SMs run, single steps, restarts, FIFO clears.

Eight seeds run in the suite, about 35,000 cycles each, with registers compared every cycle.
A coverage count on the model showed the first generator spent most ticks stalled on edge waits,
IRQ waits and FIFOs, and that two `JMP` conditions never ran: each seed had only 64 static
instructions. The generator now rewrites eight-word blocks of the memory while the SMs run,
rarely uses long delays or blocking `PUSH`/`PULL`, and enables autopush and autopull a third of
the time. Over the eight seeds (279,000 cycles):

| Opcode | Executed | Stalled ticks |
|---|---|---|
| `JMP` | 7,560 | |
| `WAIT` | 603 | 22,809 |
| `IN` | 2,120 | 12,846 |
| `OUT` | 1,901 | 19,545 |
| `PUSH`/`PULL` | 1,526 | 45,591 |
| `MOV` | 2,984 | |
| `IRQ` | 901 | 4,183 |
| `SET` | 1,391 | |
| `ALU`/`ALUI` | 2,230 | |
| reserved | 1,452 | |

Every `JMP` condition (and undefined ones), every defined `IN` source, every `OUT` and `SET`
destination, all eight ALU operations, and all four `WAIT` sources ran; 49 of the 256 `MOV`
destination and source pairs did. Waits that end without a timeout, rare here, are the
protocols' bread and butter (section 4).

### Do the tests catch bugs?

[`sw/tools/mutate.py`](../sw/tools/mutate.py) plants one bug at a time in the golden model and
runs the lockstep suite (random and directed tests) against the RTL; a bug the suite misses is a
gap in the tests.

| Mutant (one line of the model changed) | First run | After the fix |
|---|---|---|
| `xor` computes `or` | caught | |
| `x==y` false when both are 0 | caught (missed by an earlier generator, until FIFO data favoured 0, 1 and all ones) | |
| `x<y` reads the wrong carry bit | caught | |
| ISR count saturates at 31 | caught | |
| autopull waits for one bit too many | caught | |
| `wait rise` forgets to re-arm on a new WAIT | **survived** | caught |
| `OUT`/`SET` beats side-set on the same pin | **survived** | caught |
| reflected CRC feeds back the wrong bit | caught | |
| `irq rel` subtracts the SM number | caught | |
| a FIFO holds one word too many | caught | |
| `OUT EXEC`'s delay not ignored | caught | |
| byte swap computes bit reverse | caught | |

The two survivors were real gaps: random programs almost never put two edge waits in a row with
the line held at the new level, or side-set and a `SET` on the same pin in one instruction.
The directed test `isa_wait_and_pins` now covers both (and SM priority), and catches both mutants.

The model mutants above test the model side. [`test/mutate.py`](../test/mutate.py) does the same to
the RTL: it lists 353 places in the Verilog where a one-token change (`==` for `!=`, a flipped
constant, `+1` for `+2`, a dropped `~`) still compiles, and the `mutation` workflow runs the whole
lockstep suite on a seeded sample. The first sample of 40 caught 36. Three survivors change
nothing anyone can observe: two reset values that only matter after the register holding them is
written, and a default that every branch overwrites. The fourth was a gap: the reset shift
direction, which the loader always overwrites. Scenario `reset_defaults` now runs a program on
reset settings and catches it.

### FIFOs, proved

[`formal/fifo.sby`](../formal/fifo.sby) checks the shared-storage TX/RX FIFO against a plain
queue model with SymbiYosys, for every input sequence of 24 cycles at the chip's depth and 18 at
twice it (enough to fill all eight words and drain them): writes, reads, clears and join changes
on any cycle. Level, empty, full and the head word
must match. The first run found that in the one cycle a join bit changes, the RX head reads from
the new region; nothing can pop RX in that cycle (only a host read pops it), and the FIFO empties
on the next edge, so the check leaves that cycle's head out. It also showed that setting both join
bits makes both FIFOs use all the storage; [the ISA](isa.md) now says that is not supported.

## 4. Protocols against independent device models

Each program in [`programs/`](../programs) is tested against a model of the other end written
from that protocol's specification, not from the program ([`periph.py`](../sw/mimic/periph.py)):

| Scenario | Checks |
|---|---|
| `uart_tx`, `uart_rx`, `uart_bridge` | Bytes and framing; a framing error raises the IRQ and the receiver recovers; RX routed into TX at another baud with a fractional divider |
| `spi_ctrl_mode0`-`3` | All four modes against a target that shifts on the opposite edge; chip select framing |
| `spi_target` | Against a controller; replies from the FIFO and the `0xFF` default |
| `i2c`, `i2c_stretch` | Against an EEPROM-like target: writes, repeated START and reads, ACK/NACK, an absent address, and a target that stretches every clock (checked to have stretched) |
| `i2c_loopback` | The I2C controller on one SM writing to the I2C target on another, over board wires: ACKs, data, STOP, an address nobody answers |
| `jtag` | Against an IEEE 1149.1 TAP model (all 16 states, IR, IDCODE, BYPASS): IDCODE read, an IR scan, BYPASS's one-bit delay |
| `ws2812` | Pulse widths decoded by a WS2812 model |
| `eth_tx`, `eth_tx_line_rate` | A Manchester decoder recovers the frame; FCS compared with `zlib.crc32`; at 10 Mb/s (6 cycles a bit) and slower |
| `eth_rx`, `eth_rx_line_rate` | Frames from a Manchester encoder with its clock 0.3-0.5% off and its phase unrelated to the chip's; data and CRC residue checked |
| `usb_ls_rx`, `_fast_host`, `_slow_host` | Tokens and data packets from a USB host model (NRZI, bit stuffing, CRC5/CRC16 computed per the USB spec) at 1.5 Mb/s with the clock 0 and ±1.5% off |
| `ps2_rx` | Scan codes from a keyboard model, including a bad parity bit |
| `nec_ir` | An NEC remote frame captured as pulse widths and decoded on the host |
| `pwm_capture_loopback` | PWM on an internal pin measured by pulse capture on another SM, exact to the cycle |

Several of these found real problems in programs and in the tests themselves, which the
scenarios now guard: a receiver model that took the reset-low line for a start bit, test hosts
too slow for their FIFOs (now flagged by `FDEBUG`'s stall bits), and an Ethernet receiver whose
sample point drifted when slowed with the clock divider (now slowed with ticks per bit instead).

## 5. Lint, synthesis and gate level

- Verilator `--lint-only -Wall` is clean (latches in the instruction memory are intended and
  marked).
- Yosys synthesis for IHP SG13CMOS5L is checked for area at every architectural change; see
  [architecture](architecture.md#area-and-timing) for the numbers and the choices they drove.
- **Gate level.** The scenarios run on the netlist with IHP's cell models, in lockstep with the
  golden model (pins every cycle), at about 15,000 cycles a second: all of them pass on the synthesized
  netlist and on the routed one (with its fill, decap and antenna cells).
  The cell models feed their flip-flops from nets that `$setuphold` timing checks drive;
  Icarus Verilog does not run timing checks, so those nets stayed undriven and every flip-flop
  read X. `test/Makefile` builds a copy of the models that uses the inputs directly (the
  checks' delays are zero, so the copy is functionally exact).

## Hardening

Tiny Tapeout's flow (LibreLane 3.1.0rc1 with the IHP PDK at `e73adb40`, as Tiny Tapeout's GitHub
Action pins them since 2026-12-08; IHP SG13CMOS5L, 8x4 tiles: 1724 x 711 µm) on this
design, with the settings in `src/config.json` and the [area and timing decision](decisions/2026-11-13-mimic-area.md).
With four state machines the chip did not route; with three ([decision](decisions/2026-11-14-mimic-three-sms.md)) it does.

| Stage | Result |
|---|---|
| Synthesis (Yosys, `AREA 0`) | 29,572 cells, 410,952 µm²: 1,880 flip-flops, 2,048 memory latches |
| Placement (target density 55%) | 34% utilization; 38% after fanout buffers (the library allows a fanout of 8) and repeaters on wires over 400 µm |
| Clock tree | 221 clock buffers, one tree |
| Timing repair after the clock tree, all three corners at 16.6 ns (60 MHz) | 38,367 cells, 504,438 µm², 42% utilization |
| Global routing (Metal2-Metal4) | 53 seconds; Metal3 57% used, about 100 overflow (four SMs: 5,210) |
| Repair after global routing: slew, capacitance, long wires, setup with routing parasitics | 720 repeaters on 613 long wires; setup met at every corner on the estimate; 39,164 cells, 514,898 µm², 43% |
| Detailed routing | **0 violations** after 19 passes (37,215 after the first), 1 h 9 min; 0 antenna violations after one repair round; 2.69 m of wire |
| Sign-off timing at 60 MHz, extracted parasitics | Typical (1.20 V, 25 °C): about 96 MHz (setup +6.2 ns). Fast (1.32 V, −40 °C): about 141 MHz (setup +9.5 ns). Slow (1.08 V, 125 °C): about 61.4 MHz (setup +0.3 ns at 60 MHz; rated 50). Hold slack at least 0.16 ns (fast corner), after 0.25 ns clock uncertainty and a 5% derate |
| Electrical | No max-slew or max-capacitance violations at any corner (the first build had 24 slew and 3 capacitance; the 57.5 MHz build before the early instruction read had 10 slew at the slow corner) |
| LVS (netgen) and overlaps | The layout matches the netlist; 0 errors, 0 illegal overlaps |
| Power (typical, OpenSTA estimate) | 10.1 mW |
| Gate level, routed netlist (fill, decap and antenna cells included) | Every scenario passes in lockstep with the model |
| Tiny Tapeout precheck (IHP's KLayout DRC deck, pins, boundary, layers, cell names, Verilog) | **Passes**: every check, 0 DRC violations (2 h 15 min, most of it the DRC deck's connectivity) |

The timing, slew and capacitance rows come from the build with the slow-corner settings below;
the other rows are from the first routed build, before those settings.

The chip is rated for 60 MHz at room temperature (the typical corner, where the demo board runs
it) and for 50 MHz hot and at low voltage (the slow corner). LibreLane's setup check covers the
typical and fast corners (`SETUP_VIOLATION_CORNERS`), since the flow has one clock period. At the
slow corner everything but 10BASE-T works at 50 MHz.

The slow corner went from 43 to 57.5 MHz on settings alone, then to 60.4 with one design change and 61.4 with larger hold margins, measured one build at a time:

| Build | Slow / typical / fast (MHz) |
|---|---|
| Before these settings | 42.6 / 67.8 / 102.6 |
| Setup repair keeps its repeaters (`*_SETUP_BUFFER_REMOVAL` false) | 44.9 / 71.4 / 108.9, one hold violation at the fast corner |
| Plus timing-driven placement and repeaters on wires over 250 µm | 46.9 / 74.3 / 113.2 |
| Repair aims for 2 ns (placement) and 3 ns (global routing) of extra setup slack | 50.8 / 80.5 / 121.6 |
| All of these, with hold margins 0.2 and 0.15 ns | 52.1 / 82.6 / 126.1, no hold violations |
| The same with 3.5 and 5 ns of extra setup slack | 50.9 / 80.4 / 122.1: aiming further past setup made it slower |
| 52.1 build plus measured wire capacitance (`LAYERS_RC`) | 54.0 / 85.3 / 128.3, slew violations at the slow and typical corners |
| The same with 1.5 ns of extra setup slack | 55.4 / 87.2 / 131.2 |
| Measured wire capacitance, timing-driven placement, repeaters over 400 µm, 1.5 ns extra slack at placement only, default repeater removal, hold margins 0.1 and 0.05 ns | 57.5 / 91.6 / 139.3, no hold or capacitance violations, 10 slew violations at the slow corner |
| The same settings, each instruction read a cycle early into a register | 60.4 / 94.9 / 141.1, no setup violations at 60 MHz, no hold, slew or capacitance violations; 0.04 ns hold slack at the fast corner |
| The same, with hold margins 0.2 and 0.15 ns (the shipped settings) | 61.4 / 95.9 / 141.2, no setup violations at 60 MHz, no hold, slew or capacitance violations; 0.16 ns hold slack at the fast corner |

Without `LAYERS_RC`, OpenROAD takes wire capacitance from the tech LEF, which leaves out coupling;
OpenRCX's extraction of Mimic's routed layout gives about twice that (1.86x on Metal2 and Metal4,
2.32x on Metal3). Repair before routing therefore aimed at wires half as heavy as they route, and
the extra setup margins and kept repeaters above were compensating for that. With the estimate
corrected they overshot, and removing them was faster. Sign-off still uses extracted parasitics,
so these numbers don't depend on the fit being exact. Up to 57.5 MHz every instruction was read
from the shared memory, crossed most of the die, and went through decode and the adder in the same
tick, and repair only changed how that wire was buffered. Reading each instruction a cycle early,
from the next PC into a register, splits that path in two: the memory read ends at the register,
and the next cycle starts from it. That took the slow corner to 60.4 MHz with the same settings.

A hold failure can't be fixed by slowing the clock, so the fast corner's hold slack matters. The
57.5 and 60.4 MHz builds both kept only 0.04 ns there. That figure is already net of LibreLane's
default sign-off pessimism: 0.25 ns of clock uncertainty, which applies to hold, and a 5% early
and late delay derate. Sign-off extracts nominal wire RC only, with no low-RC corner, so faster
wires on silicon are not covered. Raising the repair targets from 0.1 and 0.05 ns to 0.2 and
0.15 ns raised the fast corner's hold slack to 0.16 ns (0.11 ns at 0.15 and 0.1) and cost no
speed: the buffers go on short paths, not the one that sets the clock limit. The shipped build
uses 0.2 and 0.15. (On the 57.5 MHz design the same change kept 0.15 ns and reached
55.5 / 87.9 / 133.2 MHz.)

What the flow showed, each now a setting with a comment in `src/config.json` or a change to the
RTL (the [area and timing decision](decisions/2026-11-13-mimic-area.md) has the measurements):

- The default delay-oriented synthesis buffered every multiplexer select (38,000 buffers) and even
  used I/O pad cells as buffers: 1.25 mm², more than the die. Area-oriented mapping halves it.
- A project may route only on Metal2 to Metal4, so Metal3 is its one horizontal layer, and on a
  die 2.4 times as wide as tall it is the limit. The first layout needed 128% of it; spreading
  cells did not help. The memory's read ports had become 256 word lines each running to all 32
  bits, a third of the wiring; a two-level decode cut the wiring by a fifth.
- The memory's 64 per-word gated clocks each spanned all 32 bit columns: clock tree synthesis
  gave them 600 buffers, packed the memory to 100% local density, and made timing analysis cost
  5 GB per corner (twice taking the 16 GB container down). Latches enabled by a pulse from a
  flip-flop removed all three problems, which in turn let repair run at every corner at 60 MHz.
- With clock wires on double spacing, the global router dropped the spacing ten nets at a time
  and reran, for hours; the clock tree no longer uses it.
- With four state machines, global routing converged but detailed routing did not (about 100,000
  conflicts after two passes, falling 12% a pass). Three state machines route.
- Placement and global routing both underestimate long wires: the first routed chip lost 9 ns
  at the slow corner, with 292 slew violations, against its pre-route estimate. Repair after
  global routing and repeaters on wires over 400 µm cleared most of the slew violations.
- LibreLane's magic DRC ran for over 90 minutes without finishing on this design, so it is off;
  Tiny Tapeout's precheck runs IHP's own KLayout deck, about two hours here.

## Running it

```sh
make test     # model: assembler, driver, every scenario (pytest)
make rtl      # RTL in lockstep with the model (cocotb, Icarus Verilog)
make gl       # gate-level netlist (copy it to test/gate_level_netlist.v; see test/Makefile)
make lint     # ruff, mypy --strict, verilator -Wall
uv run python sw/tools/mutate.py
```

## Tools and AI

The RTL, model, assembler, programs, tests and documents were written with Claude (Anthropic's
AI model) working as a coding agent in this repository: it designed the architecture, wrote the
code, ran the simulators and the LibreLane flow, and iterated on what they reported. The
verification was designed so its conclusions do not rest on trusting the author, human or AI:
the expected values come from the specification and from published standards, the device models
are written from protocol specifications, and the mutation test measures what the suite catches.
Tools: Icarus Verilog 12, cocotb 2.0, Verilator 5, Yosys, LibreLane 3.1 (OpenROAD, Magic,
KLayout, Netgen) with the IHP Open PDK, Python 3.12.
