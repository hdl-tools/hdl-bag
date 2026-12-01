# ADR-0007: Formal property strategy

Status: accepted

Where the property files come from, how assertions and assumptions are sampled, and how the formal jobs are run. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0007, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## Formal runner enforces its own time limit

Applies to: `src/hdl_bag/flows/formal.py` (the SBY invocation in the formal flow)

Context: SBY's own timeout option crashes in v0.69. SBY starts Yosys and the solvers as children.

Decision: The time limit is enforced by the runner. It stops the whole process group, on a timeout and on anything else that ends the wait (Ctrl-C included).

Rationale: SBY's own timeout option crashes in v0.69. SBY starts Yosys and the solvers as children, so the whole process group is stopped.

## Free clocks only across clock domains

Applies to: `src/hdl_bag/formal_gen/__init__.py` (the `multi` flag in the protocol job and the route job)

Context: A design or unit in one clock domain has no clock ratio to explore. Free clocks cost about two solver steps an edge, and the logic that models them.

Decision: A design or unit in one clock domain uses one clock, so each solver step is an edge.

Rationale: Free clocks cost about two steps an edge (formal corpus, D77).

## Protocol job engine choice

Applies to: `src/hdl_bag/formal_gen/__init__.py` (`PROTOCOL_ENGINE`)

Context: With BAG's AXI4 checker, yices needed over 30 minutes per step past step 13 on axi_xbar_rules (stopped at 40 minutes in step 14). Bitwuzla checks all 16 steps in about 4 minutes, abc bmc3 in about 2, boolector in 15.

Decision: The protocol job's bmc task uses smtbmc with bitwuzla. The cover task stays on yices.

Rationale: D67. Bitwuzla runs under smtbmc like yices, so counterexamples name their assertion as before. On the cover task bitwuzla was slower (over 15 minutes against yices's 4:40).

## Assertions at each edge, assumptions at every solver step

Applies to: `src/hdl_bag/formal/bag_faxi4.sv` (section "assert or assume" of the `bag_faxi4` property module), `src/hdl_bag/formal/bag_fahb.sv` (section "assert or assume" of the `bag_fahb` property module)

Context: Each property module watches one port. DesignIsSlave says which side the design is on: the rules on what the design drives are asserted, and those on what the environment drives are assumed. In bag_faxi4 the checker's other end can be a port whose checker asserts at every step (ZipCPU's AXI4-Lite files), and the design may pass values on to it combinationally.

Decision: The design's rules are asserted at each edge. The environment's rules are assumed at every solver step, not only at edges. bag_fahb does the same, as in bag_faxi4.

Rationale: With the environment's rules assumed at every solver step, the values an edge samples are legal too, and so is what the design passes on combinationally to a port whose checker asserts at every step. Assumed only at edges, the last step of a trace was left free. For bag_fahb, what the design passes on combinationally is likewise legal in a trace's last step.

## AHB-Lite and AXI4 property files are written in-house

Applies to: `src/hdl_bag/formal/bag_fahb.sv` (file header), `src/hdl_bag/formal/bag_faxi4.sv` (file header)

Context: The port-protocol properties for AHB-Lite and AXI4 needed a source. The public ZipCPU full-AXI4 files are deliberately non-functional.

Decision: The AHB-Lite properties (bag_fahb) were written in-house (Phase 5 PR 2b, D54). The AXI4 properties (bag_faxi4) are BAG's own (Phase 5 PR 2b, D60).

Rationale: For AXI4, the public ZipCPU full-AXI4 files are deliberately non-functional (D60). The comment gives no further reason for the AHB-Lite decision (D54) beyond that it was written in-house.

## AXI4 transaction tracker covers every ID with bounded tables

Applies to: `src/hdl_bag/formal/bag_faxi4.sv` (file header, `MaxOutstanding` and the `tracker_has_room_*` signals)

Context: The checker must tie each response to the request it answers, on every ID, while keeping the formal model small. W may come before its AW (A3.3.1). A crossbar may legally keep more open on one port than the tables hold (axi_xbar_pow2: 5 reads to one slave).

Decision: Transaction tracking covers every ID (D64) and stays small. Write data is matched to write addresses in order through a bounded FIFO. Completed writes owed a response, and outstanding reads with their lengths and beats so far, are kept in two tables of the port's own IDs. A response must match the oldest open entry of its ID, so the environment slave can answer only what it was asked, and the design only what it was asked, on every ID in every trace. Each table holds MaxOutstanding entries over all IDs, and the environment keeps within that: an environment master opens no more (tracker_has_room_* assumed), and an environment slave holds AWREADY, WREADY or ARREADY low while the table they would fill is full, as a slave of that acceptance capability may. On the design's side tracker_has_room_* is still asserted, so a gap in that cap fails rather than passing silently. MaxOutstanding is 4 by default (D66).

Rationale: Those states of a crossbar that keeps more open on one port than the tables hold (axi_xbar_pow2: 5 reads to one slave) go unexplored. A bound of 8 nearly tripled the protocol bmc's run time on axi_xbar_rules (profiled at depth 12), while 4 costs almost nothing. Per-class formal (Phase 5 PR 4) revisits the bound.

## Solver-step registers in plain Verilog for Yosys's frontend

Applies to: `src/hdl_bag/formal/bag_step.v` (module and file header)

Context: The formal environment needs registers that update on every solver step whatever the design's clocks do. Yosys's own frontend (read_verilog -formal) supports always @($global_clock) for this. yosys-slang has no such construct: a register on a net marked (* gclk *) is clocked by an ordinary free net there.

Decision: The solver-step registers live in this Verilog file, read by Yosys's own frontend. The slang-read property modules instantiate them (read_slang --extern-modules), one per initial value.

Rationale: yosys-slang has no $global_clock construct, so the registers cannot be written in the slang-read modules themselves.

## ZipCPU files are vendored whole, not as redacted subsets

Applies to: `tests/vendor/test_zipcpu.py` (the licence-header assertion over the vendored files)

Context: The test checks the head of each vendored ZipCPU file for the Apache License, Version 2.0 and for the absence of the phrase "not intended to be functional".

Decision: No redacted subsets of ZipCPU files are vendored: a file carrying the "not intended to be functional" notice fails the test (D60).

Rationale: D60.
