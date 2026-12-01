// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 The hdl-bag Authors
//
// Registers on the solver's own step, for the formal environment (hdl_bag.formal_gen).
// ADR-0007, "Solver-step registers in plain Verilog for Yosys's frontend".

`default_nettype none

module bag_step_ff0 (input wire d, output reg q);
  initial q = 1'b0;
  always @($global_clock) q <= d;
endmodule

module bag_step_ff1 (input wire d, output reg q);
  initial q = 1'b1;
  always @($global_clock) q <= d;
endmodule

`default_nettype wire
