# ADR-0008: Formal bounds and depths

Status: accepted

The chosen proof, cover and bounded-check depths and the measurements behind them. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0008, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## k-induction depth for the assertions

Applies to: `src/hdl_bag/formal_gen/__init__.py` (`PROVE_DEPTH`)

Context: The k-induction depth for the assertions is in solver steps. The quiet property depends on the reset state and the synchronizer's stage count.

Decision: The depth is 6.

Rationale: A few steps make the quiet property inductive (demo_ss proves at 6).

## Cover search depth

Applies to: `src/hdl_bag/formal_gen/__init__.py` (`COVER_DEPTH`)

Context: The cover search depth is in solver steps. With free clocks each clock edge takes steps of its own: a signal behind a bridge and a clock crossing needs edges of every clock on the way, then a reset.

Decision: The depth is 80. The formal corpus tunes this per config class (Phase 5 PR 4).

Rationale: Seed 202611170026 reached its last reset cover at step 40 (#194). The assertions are proved by k-induction, so a deeper search costs no checking, and it ends at the last cover reached.

## Bounded depth for the protocol checkers

Applies to: `src/hdl_bag/formal_gen/__init__.py` (`PROTOCOL_DEPTH`) and `src/hdl_bag/formal_gen/depth.py` (`COVER_MARGIN`)

Context: The protocol checkers' transaction counters have no invariant tying them to the fabric's state, so they are checked to a depth in solver steps, not proved.

Decision: The depth is 16 (owner, 2026-11-08). D79 (owner, 2026-11-12): the bmc stays at 16 on every design. Each port's covers run in a task of their own at 1.5 times that port's path depth (formal_gen.depth, D77, D116), which is `COVER_MARGIN` (3, 2) in `depth.py`.

Rationale: 16 takes about 40 s on axil_shared_fixed and axil_xbar_rules, while 20 took them past 10 minutes. A cover reached past step 16 shows the check can fire there, but the bmc did not check that far.

## Decode harness depth of one step

Applies to: `src/hdl_bag/formal_gen/__init__.py` (`DECODE_DEPTH`)

Context: The decode harness is combinational.

Decision: The depth is 1.

Rationale: One step checks every input (D69).

## Route job depth and cover margin across clock domains

Applies to: `src/hdl_bag/formal_gen/units.py` (`ROUTE_COVER_MARGIN`, `ROUTE_DEPTH`, `ROUTE_DEPTH_PER_HALVING`)

Context: A route job whose unit spans clock domains has a bounded depth in solver steps (free clocks: about two per edge), plus `ROUTE_DEPTH_PER_HALVING` for each halving of a bridge's data width after the first, because each narrow transfer is another APB access.

Decision: The depth is `ROUTE_DEPTH` (24) plus 6 per halving. A route job's cover task searches `ROUTE_COVER_MARGIN` (2) times as deep as its bmc (D108). The bmc keeps its depth, as the protocol job's does (D79).

Rationale: Measured: mixed_cdc_chain's br_per (a round trip through axi_cdc, no conversion) reached its last cover at step 21. bridges_pulp's br_per (64 to 32 bits) passed with every cover at 24 and timed out at 28. mixed_narrow_apb's br_c8 (64 to 8 bits) reached its last cover at step 33. A cover search ends at the last cover reached, so the margin costs nothing where every cover is reachable. Regress seeds reached covers just past the bmc's depth (step 8 of 8 edges, step 33 of 24 steps). A cover reached past the bmc's depth shows the check can fire there, but the bmc did not check that far.

## Route job edges within one clock domain

Applies to: `src/hdl_bag/formal_gen/units.py` (`ROUTE_CYCLES`, `ROUTE_CYCLES_PER_HALVING`)

Context: A unit in one clock domain runs on one clock.

Decision: It runs for `ROUTE_CYCLES` edges plus `ROUTE_CYCLES_PER_HALVING` per halving of a bridge's data width. A crossbar gets no more.

Rationale: An AXI4-Lite to 8- or 16-bit APB bridge's read response came at edge 8. At 12 edges mixed_cdc_chain's reached only edge 10 in 20 minutes.

## Route job steps for a bridge with a FIFO

Applies to: `src/hdl_bag/formal_gen/units.py` (`ROUTE_CYCLES_PER_FIFO`)

Context: A bridge with a FIFO holds the request and the response.

Decision: Each such FIFO adds `ROUTE_CYCLES_PER_FIFO` (3) edges.

Rationale: D38. mixed_lite_shared's br_ahb (AXI4-Lite to AHB-Lite, same width, FIFO depth 2) reached its upstream B handshake at step 9 (nightly 43207958073 left it unreached at 8). bridges_inhouse's br_ahb (AXI4 64 bits to AHB-Lite 32, FIFO depth 2) raised R with RREADY held low at step 12 (nightly 43857522665 left it unreached at 12).

## Route job edges for a mid-point FIFO and cuts

Applies to: `src/hdl_bag/formal_gen/units.py` (`ROUTE_MIDPOINT_FREE_STAGES`, `ROUTE_CYCLES_PER_MIDPOINT_STAGE`)

Context: A fabric's mid-point FIFO and cuts each delay W behind AW by an edge.

Decision: The first `ROUTE_MIDPOINT_FREE_STAGES` (2) stages add nothing. Each stage past the first two adds an edge (`ROUTE_CYCLES_PER_MIDPOINT_STAGE`, 1).

Rationale: D38. axi_shared_fixed's bus (FIFO depth 2, then multicut-3) raised W at a slave with WREADY held low at step 8 (nightly 43857522665 left it unreached at 8), while two stages (mixed_shared_chain: a FIFO and a cut) reached every cover in 8.

## Route job depth for an AXI4-Lite bridge with a FIFO across domains

Applies to: `src/hdl_bag/formal_gen/units.py` (`ROUTE_DEPTH_LITE_FIFO`)

Context: An AXI4-Lite bridge with a FIFO across domains (axi_lite_dw_converter, axi_fifo, axi_cdc, axi_lite_to_apb) answers later.

Decision: Such a unit gets at least `ROUTE_DEPTH_LITE_FIFO` (34) steps.

Rationale: bridges_pulp_cdc's br_per (64 to 32 bits) and mixed_narrow_apb's br_c8 (64 to 8) reached their upstream B and R handshakes at step 33. bridges_pulp_cdc's was left unreached at 24 in nightlies 43047322627 and 43328525704.

## Route job depth for a widening bridge across domains

Applies to: `src/hdl_bag/formal_gen/units.py` (`ROUTE_DEPTH_UPSIZE`)

Context: A bridge across domains whose data path widens (axi_dw upsizer on the far side of the crossing) answers later still.

Decision: Such a unit gets at least `ROUTE_DEPTH_UPSIZE` (32) steps.

Rationale: D38. bridges_inhouse_cdc's br_ahb (AXI4 32 bits to AHB-Lite 64) raised B and R with READY held low at step 31 (nightly 43857522665 left them unreached). bridges_pulp_cdc's br_aon (AXI4 32 to AXI4-Lite 64) was unreached at 24.

## Protocol bmc depths below PROTOCOL_DEPTH for slow configs

Applies to: `tests/formal_gen/test_formal_corpus.py` (`BMC_DEPTHS`)

Context: Some configs do not finish the protocol bmc at PROTOCOL_DEPTH (16) within DEEP_TIMEOUT_S.

Decision: Each such config gets its own bmc depth in BMC_DEPTHS: the step bitwuzla had reached at 7200 s in nightly 43328525704 (15 for mixed_adapters_bridges, before the D88 fix). Each depth is recorded as that config's proof bound in the Phase 5 report. axi_xbar_rules was 12, which timed out at step 11 in nightly 43533410868 on a slower runner, so it is 11.

Rationale: D89 (owner, 2026-11-14). D84's engine trial found no other engine faster.

## CI may run the bmc tasks on another engine

Applies to: `tests/formal_gen/test_formal_corpus.py` (`BMC_ENGINE`, `GENERATED_BMC_ENGINE`)

Context: The generated job uses the engine line `bmc: smtbmc bitwuzla`.

Decision: CI may run the bmc tasks on another engine, through pr.yml's bmc_engine input (the BAG_BMC_ENGINE variable), to measure it against the generated one. Unset, the job runs as generated.

Rationale: D84 (owner, 2026-11-13): the purpose is to measure another engine against the generated one.
