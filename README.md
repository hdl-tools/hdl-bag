# hdl-bag

**BAG — Bus Architecture Generator.** Spec-based RTL bus-fabric generator.

hdl-bag turns an Excel spec workbook into AMBA bus-fabric RTL (AXI4,
AXI4-Lite, AHB-Lite, APB) inside a user-defined wrapper, together with lint,
unit tests, formal checks and collateral (C header, memory-map docs). The
workbook is converted to a YAML IR, which is the canonical, version-controlled
spec; every output is generated deterministically from it.

```mermaid
flowchart LR
    xlsx[/"Spec workbook<br/>(.xlsx)"/] --> check{{"bag check<br/>validation rules"}}
    check --> ir[("YAML IR<br/>canonical spec")]
    ir --> gen["bag generate"]
    gen --> rtl["RTL<br/>fabrics, bridges,<br/>adapters, wrapper"]
    gen --> coll["Collateral<br/>C header, memory map,<br/>port map, reset, SDC/XDC"]
    gen --> vtests["cocotb tests<br/>for this config"]
    gen --> fjobs["SymbiYosys jobs<br/>for this config"]
    rtl --> lint["bag lint<br/>slang, Verilator, Verible"]
    rtl --> sim["bag sim"]
    vtests --> sim
    rtl --> formal["bag formal"]
    fjobs --> formal
    ir -. "bag ir / to_workbook" .-> xlsx
```

## Status

Version 1.0.0, on PyPI. Phases 1 to 4 and 6 are done, and v1.0.0 is released. Phase 5
(formal and the nightly regression) is in its gate: two consecutive weeks of green
scheduled nightlies. The current window started on 2026-12-16 and has been green every
night since. The Phase 5 report follows the window.

```mermaid
flowchart LR
    p0["Phase 0<br/>repo bootstrap"]:::done --> p1["Phase 1<br/>reader, checks,<br/>IR, manifests"]:::done
    p1 --> p2["Phase 2<br/>AHB-Lite, APB,<br/>wrapper, collateral, lint"]:::done
    p2 --> p3["Phase 3<br/>AXI fabrics, adapters,<br/>bridges, PULP"]:::done
    p3 --> p4["Phase 4<br/>generated<br/>unit tests"]:::done
    p4 --> p5["Phase 5<br/>formal, random regress,<br/>shrinker, nightly"]:::now
    p4 --> p6["Phase 6<br/>prefix, CDC SDC, examples,<br/>manual, v1.0.0"]:::done
    p5 --> v2["v2 backlog"]:::next
    p6 --> v2
    classDef done fill:#2e7d32,stroke:#1b5e20,color:#fff
    classDef now fill:#f9a825,stroke:#f57f17,color:#000
    classDef next fill:#9e9e9e,stroke:#616161,color:#fff
```

<sub>Green: done. Amber: in its gate. Grey: later.</sub>

| Works today | Not yet |
|---|---|
| Spec workbook template, reader and 104 validation checks | Two consecutive green nightly weeks, and the Phase 5 report |
| Canonical YAML IR, byte-identical across runs | An RTL manual (after Phase 5) |
| `bag regress`: random configurations through check, generate, lint, compile, the generated tests and formal | |
| Nightly regression workflow, and `bag shrink` to reduce a failing spec (checked against real formal tools) | |
| Seeds the nightly or `bag regress` found failing, shrunk and kept in `tests/configs/regress` | |
| Example workbooks in [examples](examples), each `bag check` clean and run end to end in CI | |
| AXI4 and AXI4-Lite crossbars and shared buses (backed by [PULP axi](docs/third-party.md)), AHB-Lite single-layer bus, APB3/APB4 decoder-mux | |
| Bridges: axi2apb, axi2ahb, ahb2axi, ahb2apb, apb2axi, apb2ahb, axi2axil | |
| Per-port adapters: protocol, width, CDC, ID width, FIFO, register slice | |
| User-supplied fabrics (`bag_external`), with declared extra ports | |
| Wrapper in flat or SV-interface port style, nested sub-wrappers | |
| C header, memory-map doc (Markdown and HTML), port map, tie-off report | |
| CDC timing constraints (`constraints/<project>_cdc.sdc` and `.xdc`) and `ASYNC_REG` on the synchronizers; no tool checks them | |
| Lint (slang, Verilator, Verible) and Verilator compile flows | |
| Generated cocotb tests per config: byte-level routing, errors, arbitration, bursts, back-pressure, handshake orderings, reset during traffic, clock-ratio sweeps | |
| Functional coverage report from `bag sim`, and a reset-sequence document per design | |
| `bag formal`: SymbiYosys jobs per design: decode (a proof), quiet-in-reset (a proof), port protocol on every AXI4, AXI4-Lite, AHB-Lite and APB port, and routing per fabric and bridge (bounded) | |
| A reference model (`hdl_bag.refmodel`) of where each access goes, shared by `bag check`, the generated tests and formal | |
| Module prefix: every unit, macro and header name BAG emits, so two subsystems and an unmodified PULP copy compile together (slang and Verilator) | |
| User manual (LaTeX, [docs/manual](docs/manual)) | |

What changed since 1.0.0 (new check rules among it) is in [CHANGELOG.md](CHANGELOG.md).
The user manual is LaTeX in [docs/manual](docs/manual) (`latexmk -pdf hdl-bag.tex` there);
the `manual` workflow builds the PDF as the artifact `hdl-bag-manual`. Design decisions
are in [docs/adr](docs/adr).

Phase reports: [Phase 1](docs/phase-1-report.md), [Phase 2](docs/phase-2-report.md), [Phase 3](docs/phase-3-report.md), [Phase 4](docs/phase-4-report.md), [Phase 6](docs/phase-6-report.md).

## What BAG builds

A wrapper holds the fabrics the workbook names, the adapters on their ports and the
bridges between them. An example of the shape (a simplified view of the `demo_ss` sample):

```mermaid
flowchart LR
    subgraph wrapper["Wrapper (flat or SV-interface ports)"]
        direction LR
        subgraph main["AXI4 crossbar"]
            xbar(("decode<br/>+ arbitrate"))
        end
        a1["width / CDC /<br/>ID / FIFO / cut"] --> xbar
        a2["AXI4-Lite<br/>to AXI4"] --> xbar
        xbar --> b1["axi2apb"]
        xbar --> b2["axi2axil"]
        ahb["AHB-Lite bus"] --> b3["ahb2axi"] --> xbar
        b1 --> apb["APB4 decoder-mux"]
        b2 --> lite["AXI4-Lite<br/>shared bus"]
    end
    m0(["AXI4 master"]) --> a1
    m1(["AXI4-Lite master"]) --> a2
    m2(["AHB-Lite master"]) --> ahb
    xbar --> s0(["memory"])
    apb --> s1(["peripherals"])
    lite --> s2(["config regs"])
```

## Quick start

```sh
pip install hdl-bag
# or the unreleased main branch:
pip install git+https://github.com/hdl-tools/hdl-bag.git
# or, from a checkout (needs uv), and put `uv run` in front of every `bag` below:
uv sync

bag template --sample -o spec.xlsx      # the demo_ss sample and its header.txt (omit --sample for a blank one)
bag check spec.xlsx                     # every check; exit 1 on any error
bag ir spec.xlsx -o spec.ir.yaml        # write the canonical IR
bag generate spec.xlsx -o out/          # RTL, wrapper and collateral (.xlsx or .ir.yaml, checked either way)
bag lint out/                           # Project > Lint tools (slang, Verilator, Verible): zero unwaived findings
bag sim out/                            # generated cocotb tests (pip install "hdl-bag[sim]")
bag formal out/                         # generated SymbiYosys jobs: every assertion holds, every cover is reached
bag flow spec.xlsx -o out/              # check -> generate -> lint -> elaborate -> sim (add --formal for formal)
bag regress --seeds 10 -o out/regress   # random configs through the whole flow; --seed S reruns one
```

`--style flat|sv-interface` on `generate` and `flow` overrides the workbook's
port style. `hdl-bag` is an alias for the `bag` command. The sample's four
warnings are real: two of its AXI4 masters reach width converters that answer
WRAP bursts with SLVERR (`AXI-WRAP-REFUSED`), and two APB4 slaves wider than a
byte have PSTRB tied (`PORTOPT-PSTRB-WORD`).

## How a design is verified

Each step runs on the design the workbook describes, and the random regression runs the
same steps on configurations nobody wrote by hand:

```mermaid
flowchart TB
    subgraph per["Per design: bag flow --formal"]
        direction LR
        c["bag check<br/>rules on the spec"] --> l["bag lint<br/>zero unwaived findings"]
        l --> e["elaborate<br/>Verilator"]
        e --> s["bag sim<br/>generated cocotb tests<br/>+ coverage report"]
        s --> f["bag formal<br/>decode, reset, protocol,<br/>route per unit"]
    end
    subgraph night["Every night (CI)"]
        direction LR
        corpus["gate corpora<br/>+ deep tests"]
        seeds["50 random seeds<br/>bag regress"]
    end
    night --> per
    per -->|"a seed fails"| shrink["bag shrink<br/>smallest config that<br/>still fails the same way"]
    shrink --> fix["failing test first,<br/>then the fix"]
    fix -->|"shrunk seed joins"| corpus
```

`bag regress` draws a random configuration per seed (seed j of a run is
`--seed-base` × 10000 + j; `--shard i/k` runs every k-th), writes its workbook
and IR, and runs it through check, generate, lint, compile, the generated tests
and formal. Formal per seed is the decode job, then the other jobs within
`--formal-budget` seconds (600 by default); a job cut off is reported as a
timeout, not a failure. Each seed's `result.json` holds the failing step, the
findings and the commands that reproduce it; `summary.md` lists the run.

`bag formal` runs each job in turn (`--timeout` applies per job). The decode job
is a complete proof, because the decoder is combinational, and the quiet-in-reset
job is proved by induction. The protocol and route jobs are bounded checks: they
say no assertion fails within their depth, and their covers show the check
reached real transfers; the report notes which tasks are bounded. All hold under
the environment the job states: AMBA reset and handshake rules, the reset
sequence of `doc/reset.md`, and alias pins that change only in reset.

| Formal job | What it checks | Kind |
|---|---|---|
| decode | each generated fabric's address decoder against a reference BAG writes from the IR | complete proof |
| reset | while a domain's reset is held, the design asks nothing of that domain's masters and slaves | induction proof, plus covers |
| protocol | each port of the top follows the rules of its protocol | bounded (16 steps), plus covers |
| route, one per fabric and bridge | each unit on its own: the slave port, address, direction and secure bit of each request, arbitration, bridge windows | bounded, plus covers |

What formal does not cover (liveness, response payloads, PULP internals) is in the
manual's limits chapter.

## Generated output

Under the output directory:

```
bag_outputs.json         what was written, with hashes; bag lint, sim and formal read it
<project>.f              file list in compile order
rtl/pkg/<package>.sv     parameter package (widths, decode tables)
rtl/<top>.sv             top wrapper, plus one file per sub-wrapper
rtl/inhouse/*.sv         the in-house IP the design uses (names carry Module prefix, if set)
rtl/vendor/**            the vendored PULP files the design uses, with their LICENSE files and
                         the texts of any other licence they are under
                         (unit, macro and file names, headers included, carry Module prefix, if set)
rtl/ext/<module>.sv      stub of a user-supplied fabric: replace it with your RTL
constraints/<project>_cdc.sdc, .xdc  timing constraints for the clock-domain crossings
sw/<project>_memmap.h    C header
doc/memmap.md, .html     memory-map document
doc/port_map.md          per-fabric port map
doc/tieoffs.md           component ports tied, defaulted, fitted or unused, and why
doc/reset.md             reset sequence: domains, crossings, which resets must assert together
tests/<project>_tests.py cocotb tests that apply to this config
tests/<project>.ir.yaml  the IR those tests read
tests/<top>_ready_shim.sv  drives each AXI READY from its VALID, for bag sim --ready-shim
formal/<project>_decode.sv, .sby  address-decode properties and their SymbiYosys job (prove)
formal/<project>_reset.sv, .sby   quiet-in-reset properties and their job (prove and cover)
formal/<project>_protocol.sv, .sby  port-protocol checkers on every top-level port and their job
formal/<project>_route_<unit>.sv, .sby  routing properties, one job per fabric and bridge
formal/bag_faxi4.sv, bag_fahb.sv  in-house AXI4 and AHB-Lite protocol properties, where such a port exists
formal/bag_step.v       the formal environment's step registers
                         (bag_faxi4, bag_fahb and bag_step carry Module prefix, if set)
formal/vendor/zipcpu/   the ZipCPU AXI4-Lite and APB checkers, with LICENSE
sim/coverage.md          written by bag sim: what the tests exercised (paths, responses, secure, bursts); report only
```

## Examples

`examples/` in the repository holds three workbooks, each `bag check` clean: `apb_min.xlsx` (one
APB4 master, three slaves), `mcu_ahb.xlsx` (an AHB-Lite microcontroller bus with an APB bus behind
a bridge) and `soc_4x8.xlsx` (an AXI4 crossbar with 4 masters and 8 slaves). Try
`bag flow examples/soc_4x8.xlsx -o out/`. See `examples/README.md`.

## Requirements

- Python 3.11 or newer. Reading, checking, generating and the collateral need nothing
  else, on Linux, macOS and Windows.
- For `bag lint`, `bag flow`, `bag sim` and `bag formal`: Verilator, slang and Verible,
  plus SymbiYosys and Yosys with the yosys-slang plugin (OSS CAD Suite). The pinned
  versions are in [tools.lock](tools.lock), and the container image
  `ghcr.io/hdl-tools/hdl-bag-tools` ([tools/Dockerfile](tools/Dockerfile)) has all of
  them for `linux/amd64` and `linux/arm64`.
- **To lint (or sim, or formal) in that image**, run it from your checkout, after
  `bag generate` has written `out/`. A spec or output directory outside the checkout needs
  its own `-v` mount:

  ```sh
  docker run --rm \
    -v "$PWD:/work" \
    -v hdl-bag-venv:/venv \
    -e UV_PROJECT_ENVIRONMENT=/venv \
    -e UV_LINK_MODE=copy \
    -w /work \
    ghcr.io/hdl-tools/hdl-bag-tools:main \
    sh -c 'uv run bag lint out/'
  ```

- **On macOS the EDA flows run in that image**, which is native on Apple Silicon. The
  pinned Verilator cannot be built on macOS itself, so there is no supported native EDA
  path there; `scripts/install_tools.py` installs the pinned tools on a Linux or macOS
  host and says so if it cannot.

## Development

```mermaid
flowchart LR
    reader["reader/<br/>workbook → RawSpec"] --> checks["checks/<br/>rule IDs"]
    checks --> irm["ir/<br/>resolve, YAML IR"]
    irm --> gen["gen/<br/>netlist, package,<br/>wrappers, collateral"]
    gen --> flows["flows/<br/>lint, compile,<br/>sim, formal"]
    irm --> tg["tests_gen/<br/>cocotb tests,<br/>bus models, coverage"]
    irm --> fg["formal_gen/<br/>SymbiYosys jobs"]
    ref["refmodel/<br/>where an access goes,<br/>who reaches what"] --> checks
    ref --> tg
    ref --> fg
    tpl["templates/<br/>manifests + Jinja"] --> gen
    rtlsrc["rtl/inhouse, rtl/vendor/pulp,<br/>formal/vendor"] --> gen
    reg["regress/<br/>random configs, runner"] --> reader
    shr["shrink/<br/>smallest failing config"] --> reader
```

```sh
uv sync
uv run ruff check && uv run ruff format --check && uv run mypy src tests scripts
uv run pytest                 # everything except EDA tests
uv run pytest -m eda          # lint, compile, cocotb and formal tests (in the tools image)
uv run pytest -m "eda and smoke"  # the per-PR subset of those (tests/smoke.py)
```

Terms used across the code and docs are in [GLOSSARY.md](GLOSSARY.md).

## Licence

hdl-bag is licensed under the [Apache License 2.0](LICENSE).
Files generated by hdl-bag belong to you and are not covered by that
licence; see [docs/licensing.md](docs/licensing.md).
