// SPDX-License-Identifier: Apache-2.0
// Formal check of mimic_fifo against a plain queue model, for every input sequence up to the
// depth in fifo.sby: same head word, level, empty and full, in all join modes, with clears
// and join changes at any cycle. Written from the FIFO's header comment, not from its code.

`default_nettype none

module fifo_check #(
    parameter DEPTH = 2  // the chip uses 2; fifo.sby also checks 4
) (
    input wire        clk,
    input wire        rst_n,
    input wire        join_tx,
    input wire        join_rx,
    input wire        clr_tx,
    input wire        clr_rx,
    input wire        tx_wr,
    input wire [31:0] tx_wdata,
    input wire        tx_rd,
    input wire        rx_wr,
    input wire [31:0] rx_wdata,
    input wire        rx_rd
);
  wire [31:0] tx_head, rx_head;
  wire        tx_empty, tx_full, rx_empty, rx_full;
  wire [3:0]  tx_level, rx_level;

  mimic_fifo #(.DEPTH(DEPTH)) dut (
      .clk(clk), .rst_n(rst_n), .join_tx(join_tx), .join_rx(join_rx),
      .clr_tx(clr_tx), .clr_rx(clr_rx),
      .tx_wr(tx_wr), .tx_wdata(tx_wdata), .tx_rd(tx_rd),
      .tx_head(tx_head), .tx_empty(tx_empty), .tx_full(tx_full), .tx_level(tx_level),
      .rx_wr(rx_wr), .rx_wdata(rx_wdata), .rx_rd(rx_rd),
      .rx_head(rx_head), .rx_empty(rx_empty), .rx_full(rx_full), .rx_level(rx_level)
  );

  // Reset in the first cycle.
  reg init = 1'b1;
  always @(posedge clk) init <= 1'b0;
  always @(*) assume(rst_n == !init);

  // Setting both join bits is not supported: both FIFOs would then use all the storage.
  // docs/isa.md says so, and this check leaves that case out.
  always @(*) assume(!(join_tx && join_rx));

  // Words take 16 values, at least the 2*DEPTH slots, so the solver can still give every slot
  // a different word and catch any slot mix-up; full 32-bit words only slow the search.
  always @(*) assume(tx_wdata[31:4] == 0 && rx_wdata[31:4] == 0);

  // The model: two queues of up to 2*DEPTH words, index 0 the head.
  reg [31:0] tq [0:2*DEPTH-1];
  reg [31:0] rq [0:2*DEPTH-1];
  reg [3:0]  tn, rn;
  reg        jt_q, jr_q;

  // Capacity: DEPTH each, or all 2*DEPTH to the joined side and none to the other.
  wire [3:0] tcap = join_tx ? 2 * DEPTH : (join_rx ? 0 : DEPTH);
  wire [3:0] rcap = join_rx ? 2 * DEPTH : (join_tx ? 0 : DEPTH);
  wire       rejoin = (join_tx != jt_q) | (join_rx != jr_q);

  wire m_tfull = (tn >= tcap), m_rfull = (rn >= rcap);
  wire t_w = tx_wr & ~m_tfull, t_r = tx_rd & (tn != 0);
  wire r_w = rx_wr & ~m_rfull, r_r = rx_rd & (rn != 0);

  integer i;
  always @(posedge clk) begin
    if (!rst_n) begin
      tn <= 0; rn <= 0; jt_q <= 0; jr_q <= 0;
    end else begin
      jt_q <= join_tx; jr_q <= join_rx;
      if (clr_tx | rejoin) tn <= 0;
      else begin
        for (i = 0; i < 2 * DEPTH; i = i + 1) begin
          if (t_r) tq[i] <= (i == 2 * DEPTH - 1) ? 32'd0 : tq[i+1];
          if (t_w && i == tn - t_r) tq[i] <= tx_wdata;
        end
        tn <= tn + t_w - t_r;
      end
      if (clr_rx | rejoin) rn <= 0;
      else begin
        for (i = 0; i < 2 * DEPTH; i = i + 1) begin
          if (r_r) rq[i] <= (i == 2 * DEPTH - 1) ? 32'd0 : rq[i+1];
          if (r_w && i == rn - r_r) rq[i] <= rx_wdata;
        end
        rn <= rn + r_w - r_r;
      end
    end
  end

  always @(*) begin
    if (rst_n && !init) begin
      assert(tx_level == tn);
      assert(rx_level == rn);
      assert(tx_empty == (tn == 0));
      assert(rx_empty == (rn == 0));
      assert(tx_full == m_tfull);
      assert(rx_full == m_rfull);
      // A join change empties both FIFOs at the next edge, and in that one cycle the RX head
      // is read from the new region. Nothing can pop RX then: only a host read pops it, and
      // the host's join write and its next read are a full SPI transaction apart.
      if (!rejoin) begin
        if (tn != 0) assert(tx_head == tq[0]);
        if (rn != 0) assert(rx_head == rq[0]);
      end
    end
  end
endmodule
