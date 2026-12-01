# ADR-0003: AXI burst and converter refusals

Status: accepted

Which AXI4 bursts and exclusive accesses the converters refuse or merge, and how the tests drive them. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0003, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## Plain traffic HPROT that no converter refuses

Applies to: `src/hdl_bag/tests_gen/route_model.py` (`TRAFFIC_HPROT`) and `src/hdl_bag/tests_gen/route_tests.py` (the arbitration test's plain AHB-Lite traffic)

Context: The AHB-Lite masters' plain traffic needs an HPROT that a converter on the way does not refuse.

Decision: Plain traffic uses a cacheable HPROT (0b1011), so AxCACHE[1] is high behind bag_ahb2axi and no converter refuses it. HPROT 3 (not cacheable) is what a converter refuses. The route test draws every other value.

Rationale: D104. The route_tests.py use follows the review of #228, as for seed 202611270039.

## Exclusive accesses through the AXI data width converter

Applies to: `src/hdl_bag/rtl/inhouse/bag_axi_dw.sv` (`bag_axi_dw`, `too_long`, `Downsize`)

Context: The PULP converter ignores AxLOCK. Upsizing: axi_dw_upsizer widens every modifiable INCR burst, so an exclusive access could leave it misaligned to its new total (AXI A7.2.4: 2 beats of 4 bytes at 0x...08 became 1 beat of 64). Downsizing: axi_dw_downsizer splits each wide beat, so an exclusive access could leave it with more than the 16 beats A7.2.4 allows (16 beats of 8 bytes became 32 of 4).

Decision: Exclusive accesses enter the upsizer non-modifiable, so it passes them on beat for beat. An over-long exclusive access on the downsizing side goes on as a normal one, so it fails as an exclusive access may: a read's OKAY says so, and a write's beats go with no byte strobe set, so no byte changes and its OKAY says so too (owner, 2026-11-12). A write still reaches the slave. An in-house replacement for the PULP converter must keep exclusive accesses legal itself, and should then carry an over-long one through as exclusive rather than make it fail.

Rationale: A write still reaches the slave because one acting on any write, whatever its strobes, sees it.

## Downsized write responses merged per write

Applies to: `src/hdl_bag/rtl/inhouse/bag_axi_dw.sv` (`bag_axi_dw`, the per-write response entry table)

Context: axi_dw_downsizer answers a write with a response it merges for the write its W side is on (pulp-platform/axi issue 289). While a finished write's B waits for BREADY, the W side moving on changes it (SLVERR became OKAY), and with the W side idle the merge restarts each cycle, so on a write split into several narrow bursts (over 256 narrow beats) an error on an earlier one could be lost.

Decision: D88 (owner, 2026-11-14). Each write the converter takes gets an entry, in AW order, that merges the narrow responses the converter absorbs (by ID: the oldest open entry, since one ID's narrow responses come in order). The B it forwards answers with its entry merged with its own narrow response, which waits with it, so the answer holds. A burst the downsizer cannot split (WRAP, or a multi-beat FIXED one: bursts.py, D34) it answers itself from an internal error slave on the same B path, unseen here; its entry says so and answers SLVERR, as the error slave does.

Rationale: The merge per write holds the answer where the downsizer's own merge does not. An in-house downsizer should merge per write itself.
