# ADR-0004: Fabric internals: guards, IDs and arbitration

Status: accepted

Choices inside the hand-written fabric RTL and in what each fabric is declared able to do. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0004, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## Guard tables grow with master-side ID width

Applies to: `src/hdl_bag/checks/ports.py` (rule FAB-GUARD-ID-WIDTH in the fabric checks)

Context: Each master port's bag_axi_guard counts in flight per full ID.

Decision: The check reports the cost to the user. It is not a limit.

Rationale: D65. The guard's tables double with every master-side ID bit.

## APB mux response towards the master

Applies to: `src/hdl_bag/rtl/inhouse/bag_apb_mux.sv` (`s_pready_o`, `s_pslverr_o`)

Context: The mux drives PREADY and PSLVERR to the master (D61).

Decision: PREADY is steady high while PSEL is low (including in reset, where masters hold PSEL low). PSLVERR is driven only in the access phase of a completing transfer.

Rationale: PREADY so never follows the address decode or a slave while idle. PSLVERR in the access phase of a completing transfer only is as AMBA recommends, so a master never sees a stray error.

## AXI guard demux per-ID counters

Applies to: `src/hdl_bag/rtl/inhouse/bag_axi_guard.sv` (`LookBits` and the `MaxTrans` setting of the PULP demux)

Context: axi_demux_simple sizes its per-ID counters as idx_width(MaxTrans) bits and stops accepting once any counter is all ones, so MaxTrans = N admits only 2^clog2(N) - 1 (N = 2 admits 1).

Decision: The demux counts transactions in flight per full ID (D65), one counter per ID value and channel (`LookBits = IdWidth`). MaxTrans + 1 is given to it.

Rationale: With fewer bits, IDs sharing their low bits would share one limit and be serialised against each other (PULP's default of 3 bits did that). MaxTrans + 1 lets every ID have at least MaxTrans in flight.

Consequences (D136, seed 202612150026): "any counter" means any ID, so while one ID of a master holds 2^idx_width(MaxTrans + 1) - 1, the master's other IDs wait too. With Max mst trans 1 a master has one read and one write in flight in all; with 3 or 7, two IDs cannot both hold that many. The RTL is kept and the manual states it (limits chapter), as D80 does for axi_to_axi_lite; MaxTrans + 2 would give every ID its Max mst trans at once, and an in-house demux can count per ID properly (v2 backlog). The generated test `axi4_crossbars_admit_max_mst_trans_per_id` asserts the exact count (`crossbar_reads_taken`), as `axi_shared_bus_midpoint_buffers_reads` does (`midpoint_reads`); both use `reads_until_full`. The AXI4 shared bus's slave-side axi_demux (Max slv trans + 1, slave-side IDs) stops every master the same way.

## Fixed priority arbiter keeps its lock

Applies to: `src/hdl_bag/rtl/inhouse/bag_prio_arb.sv` (`bag_prio_arb`, `FixedPrio`)

Context: With FixedPrio = 1 the lowest requesting index wins (rr_arb_tree with ExtPrio and rr_i = '0 selects the left input whenever it requests). rr_arb_tree forbids LockIn with ExtPrio.

Decision: The lock is kept in bag_prio_arb: once a request is presented downstream but not granted (req_o & present_i & !gnt_i), only that input may request until it is granted. present_i is the mux's own downstream valid for the channel, into its AW/AR spill register where that is enabled (scripts/derive_mux.py wires it).

Rationale: The payload stays stable as AXI requires and as the muxes' W-routing FIFOs assume. Only a presented payload needs that. When the mux holds an AW back (its W FIFO full), nothing is offered, and a lock then would bind whichever master was waiting: with Max mst trans 1, a high master's next AW appears a cycle later (its guard frees on the same W) and was served after the low one (seed 202612130018, D134).
