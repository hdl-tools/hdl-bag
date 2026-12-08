# ADR-0002: Adapter chains and bridge width conversion

Status: accepted

The order of port adapters, where width conversion happens in a bridge, and the registers placed around them. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0002, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## Width conversion on the AXI4 side of the protocol adapter

Applies to: `src/hdl_bag/checks/context.py` (the adapter-type ordering in the adapter chain derivation)

Context: A port can need both a protocol conversion and a width conversion.

Decision: Width conversion stays on the AXI4 side of the protocol adapter. An AXI4 port on an AXI4-Lite fabric converts width before it becomes Lite.

Rationale: D33. A narrow AXI4 access never turns into a full-width Lite access.

## Narrow bus without byte strobes splits each write

Applies to: `src/hdl_bag/checks/ports.py` (the `narrow` table in the write-split check)

Context: A bus narrower than a word, without byte strobes further on (an APB3 bus, or a PSTRB tie), splits each write into writes of its width, and each stores the whole word.

Decision: The check extends D109 to such buses and ports. The `narrow` table is kept per such bus or port: the masters, and the first narrow bus.

Rationale: D109 extended, found by seed 202611260035.

## APB3 bus behind bag_axi2ahb byte writes

Applies to: `src/hdl_bag/checks/ports.py` (the `apb3_split` table in the write-split check) and `src/hdl_bag/regress/generate.py` (`_no_apb3_behind_axi2ahb`)

Context: bag_axi2ahb fed by AXI4-Lite turns a beat with some strobes clear into byte writes, so a full-word write from a beat wider than the word becomes byte writes. An APB3 bus wider than a byte has no PSTRB, so each stores the whole word.

Decision: FAB-APB3-SPLIT also refuses an APB3 bus wider than a byte behind such a bag_axi2ahb whose beat (the narrower of its two buses) is wider than the bus. The `apb3_split` table is kept per bus: the masters, and the first such bridge. The random generator draws such a bus 8 bits wide.

Rationale: D133 (owner, 2026-12-08), found by seeds 202612080000 and 202612080049; D109's check covered only an APB4 port with PSTRB tied.

## LatencyMode values with a spill register on AW only

Applies to: `src/hdl_bag/formal_gen/__init__.py` (`AW_SPILL_ONLY`)

Context: Some LatencyMode values put a spill register on AW in front of the crossbar's demux and none on W.

Decision: `AW_SPILL_ONLY` lists those values (CUT_SLV_AX and CUT_ALL_AX), which axi_pkg names as DemuxAw without DemuxW.

Rationale: D81.

## Adapter placement for the with-port default

Applies to: `src/hdl_bag/ir/resolve.py` (the adapter placement in the resolver)

Context: The 'with port' default places an adapter beside its port.

Decision: A bridge end's adapter goes with its bridge. A master or slave is exposed at the top, so its adapter stays there.

Rationale: D102.

## Spill register on the AXI-Lite to APB bridge responses

Applies to: `src/hdl_bag/rtl/inhouse/bag_axi2apb.sv` (`PipelineResponse` of the PULP AXI-Lite to APB instance), `src/hdl_bag/rtl/inhouse/bag_axil2apb.sv` (`PipelineResponse` of the PULP AXI-Lite to APB instance)

Context: PULP answers a write with no strobe set (and a decode error) at once, without an APB transfer.

Decision: A spill register is placed on the responses (PipelineResponse = 1), D73.

Rationale: With a fall-through response, B would rise in its own AW/W handshake cycle, which AXI forbids (A3.3.1).
