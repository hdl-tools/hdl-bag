# ADR-0011: EDA timeouts, sharding and CI sizing

Status: accepted

The timeouts, shard counts and workflow structure of the EDA runs, with the measurements that set them. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0011, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## Yosys loop check timeout

Applies to: `src/hdl_bag/flows/lint.py` (`LOOP_TIMEOUT`)

Context: The bit-level loop check runs Yosys on the flattened design.

Decision: `LOOP_TIMEOUT` is 900 seconds.

Rationale: Seed 202611180040's design takes 10 seconds.

## Deep threshold and full-run task timeout of the formal corpus

Applies to: `tests/formal_gen/test_formal_corpus.py` (`DEEP_S`, `TIMEOUT_S`)

Context: Formal corpus tasks are split into deep tests and the rest by measured time.

Decision: DEEP_S is 300 s, about 5 minutes. Full runs give a task TIMEOUT_S, four times that (1200 s).

Rationale: D76.

## Route and decode job sby budget in full runs

Applies to: `tests/mutation/test_decode_mutations.py` (`ROUTE_TIMEOUT_S`, `SLOW_CONTROLS`)

Context: The sby budget of one route or decode job in a full run (#151) was 1200 s in two places, the mutation path and the control path. Only the control path carried the slow-job mitigation, so the mutation case running the identical job kept the old limit and timed out under shard load. axi_shared_fixed's route_bus measured 1027.94 s alone on a runner and over 1200 s while sharing a shard with 73 tests, which is where it failed; its clean control was 983 s in the nightly. The mutant is the harder problem: it has to find a counterexample, where the control only has to stay clean. SLOW_CONTROLS holds route jobs measured in CI near or past the budget of the full runs.

Decision: One constant, ROUTE_TIMEOUT_S, of 1800 s, used by both paths, so they cannot drift again.

Rationale: #151 and D76. 1800 s is about 1.75x the alone measurement of 1027.94 s.

## Bridge offset mutants and their configs

Applies to: `tests/mutation/test_decode_mutations.py` (`ROUTE_CONFIG`, `ROUTE_RTL`)

Context: The bridge offset mutants each run on a config with a pass-through N bridge of its file. Phase 4 put axi2apb_offset on bridges_pulp, whose br_per crosses clock domains: on the mutant its free-clock job reached step 18 of 24 in 20 minutes.

Decision: axi2apb_offset runs on p3/mixed_narrow_apb, whose br_a8 and br_a16 are the same bridge with an offset, in one domain.

Rationale: The crossing of clock domains on bridges_pulp made the mutant's job too slow (step 18 of 24 in 20 minutes); mixed_narrow_apb has the same bridge with an offset in one domain.

## Time budget of the smoke subset

Applies to: `tests/test_smoke.py` (`BUDGET_S`)

Context: The smoke subset's compute seconds come from tests/eda_durations.json. The cold CI run of #43 took 6:52 on its slowest of four shards for about 1180 s. PR 3's smoke run 42610438783 (cold Verilator builds after D73) took 9:31 on its slowest for 2501 s.

Decision: BUDGET_S is 3200 s.

Rationale: 3200 s keeps a cold run near 12 minutes, under the 15 of D58 (owner, 2026-11-09).

## Golden config is in the smoke subset whole except formal

Applies to: `tests/test_smoke.py` (the golden-config assertion of the smoke selection test)

Context: The smoke subset covers the golden config (demo_ss).

Decision: The golden config's lint and simulation are in it whole: both port styles and every route-simulation part. Its formal corpus tasks are not: the nightly runs them.

Rationale: D76.

## Representative configs for the C++ build tests

Applies to: `tests/gen/test_corpus.py` (`READY_SHIM`)

Context: Each config needs its own C++ build.

Decision: A representative set is used: every AXI fabric topology, the in-house and PULP bridges, adapters, and the largest config.

Rationale: Each needs its own C++ build, so the set is kept representative.

## demo_ss route simulation runs as parts

Applies to: `tests/gen/test_corpus.py` (`ROUTE_PARTS`)

Context: demo_ss alone took most of a CI shard, and a test cannot be split across shards. Nearly all its time is two cocotb tests.

Decision: It runs as parts: (label, cocotb filter, master slice).

Rationale: A test cannot be split across shards, and nearly all of the time is two cocotb tests.

## Full-EDA label workflow separate from pr.yml

Applies to: `.github/workflows/full-eda.yml` (workflow header)

Context: The full EDA list should run on a pull request when the full-eda label is added, and `pr.yml` then runs the full list on every later push to that pull request too.

Decision: The label-added run is a separate workflow, `full-eda.yml`, rather than part of `pr.yml`.

Rationale: Adding any other label would otherwise post a second, skipped `eda` check on the commit. A skipped job in the separate workflow is named `full-eda`, which nothing requires.

## EDA test sizing, shard counts and timeouts

Applies to: `.github/workflows/full-eda.yml` (`full-eda-shards` job `shards` and `timeout-minutes`) and `.github/workflows/pr.yml` (`eda-shard` job)

Context: A pull request runs the smoke subset (`tests/smoke.py`), under 15 minutes even with a cold cache, unless it carries the full-eda label (`full-eda.yml` runs the full list when the label is added). The full list runs on every push to main and on demand, without the deep tests (D74). The deep tests cost a great deal when solvers compete for cores. The nightly (everything, with the deep and alone tests) is `nightly.yml`.

Decision: The full list runs on 12 jobs, with a 40 minute job timeout. `suite=deep` runs only the deep tests, two at a time per job with a 3 h limit each. A select dispatch may name a deep or alone test (up to 5 h). The smoke subset stays under 15 minutes. The nightly can be dispatched on a branch to run its set before a merge.

Rationale: About 373 minutes of tests no longer fit 4 jobs of 30 minutes (PR 6), hence 12 jobs. The full list's slowest job took 24 minutes (PR 6), so it gets 40. The deep suite runs two at a time to measure what the deep tests cost without solvers competing for cores. A select dispatch can reach up to 5 h tests, so its timeout is larger.

## Nightly seed base computed once

Applies to: `.github/workflows/nightly.yml` (`prep` job)

Context: The nightly draws its random seeds from a base computed in the `prep` job.

Decision: The base is computed once, as a job output.

Rationale: A rerun of failed jobs reuses this output, so it draws the same seeds even on another day (PR 6 review).

## arm64 EDA coverage on pull requests

Applies to: `.github/workflows/pr.yml` (`eda-shard-arm64` job)

Context: An Apple Silicon Mac runs the arm64 tools image, so the same tests are run on it.

Decision: Only the smoke subset runs on arm64 by default. The full list on arm64 is a deliberate dispatch (arch=arm64 or both).

Rationale: Running arm64 doubles the per-PR EDA minutes, and that is the ceiling worth paying to catch an arm64-only regression where it is introduced.

## Release image pinning by re-tagging

Applies to: `.github/workflows/release.yml` (`pin-tools-image` job)

Context: `:main` is the image of main's `tools.lock` and `tools/Dockerfile`, and `:main` moves.

Decision: The image this release was validated against is pinned by re-tagging the manifest behind `:main` (both architectures) with the git tag. This is done server side, with no rebuild. The job refuses to pin when `tools.lock` or `tools/Dockerfile` differ between the tagged commit and main. The comparison is by path, so a tag on main's tip, or on a commit that differs elsewhere, passes.

Rationale: Comparing two commits' trees needs only those two commits, so a depth-1 checkout and a depth-1 fetch of main suffice.
