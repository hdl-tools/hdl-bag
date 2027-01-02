# ADR-0009: Formal covers and route checks

Status: accepted

Which covers the generated jobs carry, how they are split, and how route delivery is checked formally. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0009, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## Covers split between the write and read tasks

Applies to: `src/hdl_bag/formal_gen/__init__.py` (`_WRITE_EVENTS`, `_READ_EVENTS`)

Context: A port's covers can be split into a write task and a read task.

Decision: The covers only a write or only a read makes go to their own task. The others (a wait state, an error, a burst beat, a full table) can be made by either, and a split task keeps them with the writes.

Rationale: D92.

## Route scoreboard matches a slave-port request to one master

Applies to: `src/hdl_bag/formal_gen/units.py` (the route scoreboard generation)

Context: The scoreboard must match a request at a slave port to the master that made it.

Decision: No two masters' requests to one slave with the same address, write and non-secure bit are open at once, so a slave-port request matches one master.

Rationale: D78.

## Route scoreboard entries per master and request channel

Applies to: `src/hdl_bag/formal_gen/units.py` (`SCOREBOARD`)

Context: Scoreboard entries are kept per master and request channel.

Decision: An AXI4 master keeps at most 4 transactions open (bag_faxi4's tables, D66), and the environment keeps the others within the same bound. An AHB-Lite master has one address phase beyond its data phase. The APB mux passes its one master's setup phase on in the same cycle. The entries are 4 for AXI4 and AXI4-Lite, 2 for AHB-Lite and 1 for APB3 and APB4.

Rationale: D71.

## Cover tasks split into writes and reads

Applies to: `tests/formal_gen/test_formal_corpus.py` (`SPLIT`)

Context: Some cover tasks were still short of their covers at DEEP_TIMEOUT_S in nightly 43533410868.

Decision: Each such task runs as two tasks, cover_<port>_writes and cover_<port>_reads. The property file's BAG_WRITES_<port> and BAG_READS_<port> hold the active masters to one direction and keep that direction's covers, and the port's ZipCPU checker drops the other direction's with its F_OPT_WRITE_ONLY or F_OPT_READ_ONLY. The generated job keeps one task.

Rationale: D92 (owner, 2026-11-14).

## Split cover tasks that did not pass run alone

Applies to: `tests/formal_gen/test_formal_corpus.py` (`ALONE`, `ALONE_TIMEOUT_S`, `ALONE_LONGER`, `alone_timeout`)

Context: Some of the D92 split tasks did not pass in nightly 43566745036: they timed out at DEEP_TIMEOUT_S, an engine died beside another solver, or a runner was lost. In nightly 43587180724, the split tasks took over 6000 s, two of them timing out at 7200 s on the shared runners.

Decision: Those tasks run alone, one per runner (nightly.yml's corpus-alone job, marked alone), with ALONE_TIMEOUT_S. The D94 tasks join them, and ALONE_LONGER gives cpu0_reads 5 h. So does axi_adapters cover_wide (D130), which is not split. ALONE_LONGER also gives axi_adapters cover_ddr_writes 5 h (D148).

Rationale: D93 (owner, 2026-11-14) for the first set; D94 (owner, 2026-11-15) for the tasks over 6000 s in nightly 43587180724, two of which timed out at 7200 s on the shared runners; D130 (owner, 2026-12-04) for cover_wide, the only shared task over 6000 s, which timed out at 7200 s in nightly 46908127626; D148 (owner, 2027-01-02) for cover_ddr_writes, which took 10201 to 12881 s alone on four nights and timed out at 14400 s in nightly 53214849805.

## Covers moved from protocol cover tasks to route jobs

Applies to: `tests/formal_gen/test_formal_corpus.py` (`ROUTED`)

Context: Some covers were not reached by the protocol cover tasks in CI's time.

Decision: Each such cover is reached in a route job instead. ROUTED maps (config, protocol task) to (the dropped cover, the route job, its cover there). cpu0's is one axi_cut downstream of cpu0, on the unit's port.

Rationale: D95 (owner, 2026-11-15).

## The formal corpus runs the axi_shared_one protocol job

Applies to: `tests/flows/test_formal_eda.py` (`IN_CORPUS`)

Context: GENERATED_JOBS lists the jobs run for each config. Some jobs of those configs are run by the formal corpus instead.

Decision: The formal corpus runs them, task by task, placed by measured time. IN_CORPUS holds the axi_shared_one protocol job, which has been on one clock for 16 edges since 76a2fd8 and passed 600 s.

Rationale: D83.

## Bridge covers across domains wait for every domain's reset

Applies to: `tests/formal_gen/test_formal_gen.py` (the route-cover test over `bridges_inhouse_cdc`)

Context: A bridge across domains has an AXI4-Lite down side and an APB up side.

Decision: Its AXI4-Lite down side has the covers, sampled on that bus's clock but only once every domain of the unit is out of reset, as the crossing covers are. Its APB up side has none.

Rationale: Otherwise a side that has not seen reset could raise VALID (review, #107).
