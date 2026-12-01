# ADR-0010: Generated test strategy

Status: accepted

How the generated cocotb tests, the mutation harness, the shrinker and the random regression are designed. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0010, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## Generated test timeouts

Applies to: `src/hdl_bag/tests_gen/__init__.py` (`TESTS`) and `src/hdl_bag/tests_gen/route_tests.py` (the route test coroutines)

Context: Each generated test has a timeout.

Decision: Timeouts are a few times the longest run seen, so a deadlocked design fails within minutes instead of hanging CI. The timeout of an_error_on_any_beat_of_a_split_access_reaches_the_master (1000) rests on seed 202611240029.

Rationale: The route test on demo_ss, the largest config, stays under 1 ms of simulated time. Seed 202611240029: 12 pairs behind bag_axi2ahb byte writes took 342 us.

## Arbiter test staggers the master starts

Applies to: `src/hdl_bag/tests_gen/route_tests.py` (the axi_arbitration_rounds_starvation_and_lock test)

Context: Adapter paths of unequal latency bring the requests to the arbiter in different cycles, and once the bus blocks, the first to arrive holds its grant to the handshake.

Decision: Each master starts late by how much faster its path is (measured, with the bus idle), so all arrive in the same cycle. Through a clock crossing the arrival cycle depends on the phase, so the order is then not judged, but the starvation and lock checks still need the starts staggered.

Rationale: Seed 202611220033, #199.

## Regress seed spacing

Applies to: `src/hdl_bag/regress/run.py` (`SPAN`)

Context: A regress run derives its seeds from a base.

Decision: Seed j of a run is BASE * SPAN + j.

Rationale: Runs with consecutive bases (dates) never overlap.

## Expected failing checks of the misroute mutants

Applies to: `tests/mutation/test_decode_mutations.py` (`ROUTED`, `EITHER`, `MISROUTE_LABELS`)

Context: Each misroute mutant must fail a named check of the unit.

Decision: A misroute must fail the slave-port check (_routed), except on the crossbars, where it may fail either that or the delivery check (_delivered).

Rationale: CI (run 42710792909) showed the crossbar guard answering a request the reference sends to a slave, which only the delivery check sees (D71).

## Expected failing checks of the scoreboard RTL mutants

Applies to: `tests/mutation/test_decode_mutations.py` (`SCOREBOARD_RTL`)

Context: SCOREBOARD_RTL holds mutants of the wiring between a fabric's masters and its decoder, which only the master-side scoreboard sees: a region-level check takes any master and the address as it arrives.

Decision: Each is caught by the scoreboard (_routed) or the delivery check (_delivered) of the unit, and each names what it must fail. A secure bit forced at the slave is a request no master made (_routed); the others may also show as a request answered instead of passed on (_delivered). The shared buses get no master-index mutant.

Rationale: D71. The masters of a shared bus decode alike, so a guard with another master's index behaves the same.

## Shrink oracle expectations are measured, not predicted

Applies to: `tests/shrink/test_shrink_eda.py` (the kept masters, slaves and fabrics asserted after shrinking `ahb_fixed`)

Context: The test asserts exactly which masters, slaves and fabrics the shrink keeps.

Decision: The expected set is the one measured in run 44774094594, which kept exactly these. It is what an offline model of the tool had predicted. Read why before changing any of them.

Rationale: The expectation was measured in run 44774094594, and agrees with the offline model's prediction.

## Report-only mutation testing of the checks

Applies to: `.github/workflows/nightly.yml` (`mutmut` job) and `pyproject.toml` (`[tool.mutmut]`)

Context: The nightly runs mutation testing (D112) over the checks, against their broken-workbook tests. mutmut copies only what it mutates, so the rest of what the tests import has to be copied too. The surviving mutants are test gaps to triage, not failures.

Decision: The `mutmut` job is report only. It passes whatever the survivors are, and the night's result does not wait for it. Its limit is inside the step (timeout), so a run cut short still reports what it had. The `[tool.mutmut]` configuration mutates `src/hdl_bag/checks/` and selects `tests/checks/`.

Rationale: D112. The survivors are test gaps to triage rather than failures, so they must not fail the night. Putting the limit inside the step means a run that is cut short still reports what it had. The nightly's mutation testing covers the checks against their broken-workbook tests, and the files the tests import beyond the mutated ones are copied as well because mutmut copies only what it mutates.
