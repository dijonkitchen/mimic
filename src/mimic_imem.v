/*
 * Shared instruction memory: 64 x 32-bit words, one write port (host) and three
 * asynchronous read ports (one per state machine), so every SM fetches every cycle.
 *
 * Words are stored in latches, less than half the area of flip-flops with enables. Define
 * MIMIC_IMEM_FF for plain flip-flops instead (for FPGAs, where latches are a poor fit);
 * writes then land one cycle sooner.
 * See docs/decisions/2026-11-13-mimic-imem.md.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

module mimic_imem (
    input  wire        clk,
    input  wire        we,
    input  wire [5:0]  waddr,
    input  wire [31:0] wdata,
    input  wire [5:0]  raddr0,
    input  wire [5:0]  raddr1,
    input  wire [5:0]  raddr2,
    output wire [31:0] rdata0,
    output wire [31:0] rdata1,
    output wire [31:0] rdata2,
    // The write that lands in the next cycle: a read registered at the end of this cycle takes
    // wb_data in place of the word at wb_addr, so it sees what an asynchronous read would see.
    output wire        wb_en,
    output wire [5:0]  wb_addr,
    output wire [31:0] wb_data
);

`ifndef MIMIC_IMEM_FF
  // Each word is 32 latches enabled by a one-cycle pulse from a flip-flop: a host write at
  // cycle T sets wen[waddr] for cycle T+2, when the word's latches pass wdata_q, which holds
  // still because host writes are at least 32 SCK edges apart. The enables are data signals,
  // not gated clocks, so clock tree synthesis leaves them alone; as 64 gated clocks, each
  // reaching its word's latches in all 32 bit columns, they took 600 clock buffers.
  reg [31:0] wdata_q;
  reg        we_q;
  reg [5:0]  waddr_q;
  reg [63:0] wen;
  always @(posedge clk) begin
    we_q <= we;
    waddr_q <= waddr;
    if (we) wdata_q <= wdata;
    wen <= we_q ? 64'd1 << waddr_q : 64'd0;
  end
  wire [31:0] mem [0:63];
  /* verilator lint_off LATCH */
  genvar g;
  generate
    for (g = 0; g < 64; g = g + 1) begin : word
      reg [31:0] q;
      always @(*) if (wen[g]) q = wdata_q;
      assign mem[g] = q;
    end
  endgenerate
  /* verilator lint_on LATCH */
  assign wb_en   = we_q;
  assign wb_addr = waddr_q;
  assign wb_data = wdata_q;
`else
  reg [31:0] mem [0:63];
  always @(posedge clk) begin
    if (we) mem[waddr] <= wdata;
  end
  assign wb_en   = we;
  assign wb_addr = waddr;
  assign wb_data = wdata;
`endif

  // Each read port selects in two levels: eight one-hot lines from raddr[2:0] pick a word in
  // every group of eight, then eight lines from raddr[5:3] pick the group. The kept nets stop
  // synthesis from flattening this into 64 word lines per port, each running to all 32 bits:
  // those 256 lines were a third of the placed wiring and made the chip unroutable on its one
  // horizontal routing layer (see docs/decisions/2026-11-13-mimic-area.md).
  wire [5:0]  raddr [0:2];
  wire [31:0] rdata [0:2];
  assign raddr[0] = raddr0;
  assign raddr[1] = raddr1;
  assign raddr[2] = raddr2;
  genvar p, k, b;
  generate
    for (p = 0; p < 3; p = p + 1) begin : port
      (* keep *) wire [7:0] lo = 8'd1 << raddr[p][2:0];
      (* keep *) wire [7:0] hi = 8'd1 << raddr[p][5:3];
      for (b = 0; b < 32; b = b + 1) begin : column
        wire [7:0] grp;
        for (k = 0; k < 8; k = k + 1) begin : group
          (* keep *) wire sel = |(lo & {mem[8*k+7][b], mem[8*k+6][b], mem[8*k+5][b], mem[8*k+4][b],
                                      mem[8*k+3][b], mem[8*k+2][b], mem[8*k+1][b], mem[8*k][b]});
          assign grp[k] = sel;
        end
        assign rdata[p][b] = |(hi & grp);
      end
    end
  endgenerate
  assign rdata0 = rdata[0];
  assign rdata1 = rdata[1];
  assign rdata2 = rdata[2];

endmodule
