# Mimic: a protocol emulator you can teach new protocols

*An entry for Jane Street's protocol emulator ASIC competition, on Tiny Tapeout's IHP
SG13CMOS5L shuttle.*

## The idea

A protocol emulator earns its keep on the protocols nobody planned for. So rather than
hard-wiring UART, SPI and I2C and adding a programmable escape hatch, Mimic is only the escape
hatch: three small processors built for bit-banging, and nothing else that knows what a protocol
is. UART, SPI, I2C, Ethernet and USB are all programs.

The RP2040's PIO shows how good such processors can be: every instruction takes one cycle, sets
pins as a side effect, and delays for free, so waveforms are exact by construction. Mimic starts
there. Then it adds what PIO programs most often work around, because those workarounds are
where protocols PIO was not designed for fail:

- **Arithmetic** (`ALU`: add, sub, and, or, xor, shifts, rotate; `X<Y`): counters, checksums,
  computed delays, without the host.
- **A CRC unit** per state machine, any polynomial up to 32 bits, fed by bits as `IN` and `OUT`
  shift them: Ethernet's CRC-32, USB's CRC5 and CRC16, parity, scramblers, at no cost in
  instructions.
- **Waits that know about time**: `wait rise`, `wait fall`, `wait change`, and a timeout that
  counts down in X while waiting. One instruction is an edge detector and a timer, which is what
  clock recovery needs.
- **Constants in instructions** (16-bit immediates), **any pin** in `JMP`, **open-drain**
  pins, **internal pins** between state machines, and **FIFO routing** so state machines form
  pipelines.

The [architecture](architecture.md) explains the design and its costs; the
[instruction set](isa.md) is the reference.

## What it runs

Fifteen programs, each tested against an independent model of the device at the other end:

- The required three: UART (any baud, framing errors, a UART-to-UART bridge with no host),
  SPI (all four modes, controller and target), I2C (controller with clock stretching and
  repeated START, and a target, tested against each other on one chip).
- Both stretch goals, at line rate: **10BASE-T Ethernet** transmit and receive at 10 Mb/s
  (Manchester, preamble and SFD, CRC-32 computed and checked on chip, clock recovery tolerating
  0.5% frequency error), and **low-speed USB** receive at 1.5 Mb/s (NRZI, clock recovery within
  USB's ±1.5%, bit unstuffing, SYNC and end-of-packet detection, CRC5 or CRC16 chosen from the
  PID), split across two state machines chained by a FIFO.
- More from the competition's list and beyond: JTAG, PS/2 (parity from a one-bit CRC), WS2812
  LEDs, NEC infrared (decoded from a four-instruction pulse-width capture), PWM measured on an
  internal pin.

[Protocols](protocols.md) shows how each works, and what does not fit.

## How we know it works

The chip has to run programs nobody has written yet, so the verification targets the
instruction set, not the examples ([verification](verification.md)):

1. A cycle-accurate **golden model** of the whole chip in Python, including the SPI port bit by
   bit, runs every test in lockstep with the RTL: every output pin every cycle, every state
   machine register every cycle in the random tests.
2. **Directed tests from the specification**: expected values computed independently (Python
   arithmetic, published CRC check values like CRC-32's `0xCBF43926`, cycle counts from the
   timing rules).
3. **Random programs**: any 32-bit word is an instruction, so random words, random configuration,
   pin noise and host traffic exercise every encoding; coverage counts show every `JMP` condition,
   `IN` source, `OUT` destination and ALU operation run.
4. **Mutation testing** measures the suite: bugs planted in the model one at a time, each of
   which the lockstep tests must catch.
5. **Protocol models** written from each protocol's specification, including off-frequency
   transmitters with random phase.
6. **Gate-level simulation** of the hardened netlist, in lockstep with the same model.

One set of `async` test scenarios runs on all three targets: the model (pytest), the RTL and
the netlist (cocotb).

### Blind test: protocols nobody designed for

Flexibility is easy to claim for protocols the designer already had in mind, so we tested it on
five the chip was never written for. Five fresh agents each got only the ISA, host and
architecture documents, a note on the test bench, and one protocol task: no example programs,
no source code. Each wrote a program and a host driver. Graders written separately from each
protocol's specification (a 1-Wire device, a CAN bit-level decoder with destuffing and CRC-15, an
I2S receiver, an SWD target with WAIT and bad-parity modes, a Wiegand reader) judged them on the
golden model ([blind_test](../blind_test/README.md), `make blind`).

| Protocol | Checks | Memory words | SMs |
|---|---|---|---|
| 1-Wire controller, standard speed | 5/5 | 18 | 1 |
| CAN 2.0A transmitter, 500 kbit/s, bit stuffing and CRC-15 on chip | 6/6 | 58 | 2 |
| I2S transmitter, 16-bit stereo | 3/3 | 14 | 1 |
| SWD controller, DP reads, WAIT and parity errors | 6/6 | 46 | 1 |
| Wiegand receiver, 1-32 bits, end-of-frame timeout | 2/2 | 18 | 1 |

All five passed, and none of the writers' programs was changed after grading. Four bugs turned up
on the grading side, all in the graders, and are listed in the blind test's README. The writers'
questions showed where the documents were thin (side-set during loading, reset pin levels,
assembler defaults and more); those gaps are now filled in [isa.md](isa.md) and
[host.md](host.md). The blind programs ran on the model only, not yet on the RTL or the netlist.

## The silicon

Mimic fills 8x4 Tiny Tapeout tiles on IHP SG13CMOS5L: 411,000 µm² of cells after synthesis,
515,000 µm² (43% of the core) after clock tree synthesis, repair and routing. Tiny Tapeout's flow
runs end to end: detailed routing with zero violations, zero antenna violations, LVS clean, and a
GDS. Every scenario passes at gate level on the routed netlist. Mimic is rated for 60 MHz at room
temperature, where sign-off reports 96 MHz, and for 50 MHz hot and at low voltage (1.08 V, 125 °C),
where it reports 61.4 MHz. Tiny Tapeout's precheck passes, with zero violations from IHP's DRC deck. [Verification](verification.md#hardening)
has every number.

Routing was the hard part. A project on this process may use only Metal2 to Metal4, so it has a
single horizontal routing layer, on a die 2.4 times as wide as tall. Four changes, each measured
and recorded in the decisions, got it there: a two-level read decode that cut the wiring by a
fifth, memory latches enabled by flip-flops instead of 64 gated clocks (600 fewer clock buffers,
and timing analysis in megabytes instead of gigabytes), global-routing settings for a single
horizontal layer ([area and timing](decisions/2026-11-13-mimic-area.md)), and three state
machines instead of four ([decision](decisions/2026-11-14-mimic-three-sms.md)): with four, the
detailed router never converged.

## Reprogramming it

The demo board's RP2350 drives an SPI port (four pins) that loads programs, configures the
state machines, moves data, and debugs: force any instruction into a stopped state machine,
single-step, read its registers. On a PC, `mimic-load` turns a program into register writes;
a 100-line MicroPython driver plays them on the board ([host port](host.md)).

Adding a protocol is writing a `.mim` file, which carries its own pin, shift, FIFO and CRC
settings, testing it on the model against a model of the device, and loading it.

## How it was built

The design, RTL, toolchain, programs, tests and documents were written by Claude, Anthropic's AI
model, as a coding agent: it chose the architecture, ran the simulators and the LibreLane flow,
and changed the design on what they said. Several decisions came straight from measurements:
the first synthesis was 0.71 mm² and became 0.52 mm² with every feature kept (0.41 mm²
with three state machines)
([area decision](decisions/2026-11-13-mimic-area.md)); the default synthesis strategy doubled
the area with buffers; the slow corner's critical path ran through the adder into the pins until
pin writes got their own multiplexer; and the layout's congestion maps traced the routing
problem to the memory's read decode and clock gates, which were redesigned, and then to the
fourth state machine, which went.
The verification is built so its conclusions rest on the specification and on independent
models, not on trusting whoever wrote the RTL.

## Limits and next steps

- Three state machines, not four: three protocols at once, or a two-SM pipeline (USB receive, a
  UART baud converter) and one more. The register map keeps room for a fourth.
- Hot and at low voltage the chip is rated for 50 MHz, and 10BASE-T needs 60. Sign-off there now
  reports 61.4 MHz, 0.3 ns to spare, too little to promise. Build settings took the slow corner
  from 43 to 52 MHz, correcting the wire capacitance the build estimates from took it to 57.5, and
  reading each instruction a cycle early took it to 60.4: the memory read no longer sits in front
  of the adder in the same cycle. Larger hold margins then left the fast corner 0.16 ns of hold
  slack instead of 0.04, at no cost in speed.
- 64 words of program memory is the binding limit: a complete USB device does not fit. An IHP
  SRAM macro behind per-SM fetch buffers could hold several times more.
- FIFOs of two words each way make the host keep up early; streaming at 10 Mb/s needs the host's
  SPI port near its 10 MHz limit.
- Nothing here has met silicon yet.
