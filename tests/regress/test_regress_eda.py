# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""bag regress end to end on two small seeds (PR 5): the real lint, compile, generated tests
and formal. The nightly runs many more (PR 6); these pin that the path works."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from hdl_bag.cli import main
from hdl_bag.flows import lint
from hdl_bag.gen import generate, include_dirs, sources
from hdl_bag.ir import resolve
from hdl_bag.regress.dsl import AHB_MASTER_NA, AHB_SLAVE_NA, APB3_NA, APB4_NA, AXIL_NA, Cfg
from hdl_bag.regress.generate import check, random_config

# What each seed draws, pinned so a generator change that moves them shows here.
SEEDS = {
    0: {"topologies": ["AXI4-Lite crossbar"], "bridges": [], "port_style": "flat"},
    4: {"topologies": ["AHB-Lite single-layer", "APB4 decoder-mux"],
        "bridges": ["bag_ahb2apb"], "port_style": "sv-interface"},
}  # fmt: skip


@pytest.mark.eda
@pytest.mark.parametrize("seed", sorted(SEEDS))
def test_a_seed_runs_the_whole_flow(tmp_path: Path, seed: int) -> None:
    got = CliRunner().invoke(main, ["regress", "--seed", str(seed), "-o", str(tmp_path),
                                    "--formal-budget", "600"])  # fmt: skip
    result = json.loads((tmp_path / str(seed) / "result.json").read_text(encoding="utf-8"))
    assert {k: result["dimensions"][k] for k in SEEDS[seed]} == SEEDS[seed]
    assert result["findings"] == [], "\n".join(result["findings"])
    assert result["status"] in ("pass", "timeout"), got.output
    assert got.exit_code == 0, got.output
    steps = result["steps"]
    assert [s for s in steps if not s.startswith("formal ")] == [
        "draw", "check", "resolve", "generate", "lint", "compile", "sim"]  # fmt: skip
    assert any(s.endswith("_decode:prove") and v == "pass" for s, v in steps.items())


@pytest.mark.eda
def test_a_design_whose_only_width_converter_is_axi4_lite_lints_clean(tmp_path: Path) -> None:
    """Seed 0's finding (CI dispatch 44024807433), cut down: an AXI4-Lite crossbar with one
    Lite port at another width. slang reported a sign conversion in bag_axi_dw.sv:153,
    which no corpus config had shown. The width-converter template lists bag_axi_dw.sv
    beside bag_axil_dw.sv, so here the AXI4 converter is compiled but not instantiated,
    while every corpus config with a converter also instantiates an AXI4 one."""
    c = Cfg("lite_dw", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("x", "AXI4-Lite", 64, 32, "D0", "round-robin")
    c.master("m0", "AXI4-Lite", 32, 32, "D0").link("m0", "x", 0).decode("m0", "DECERR")
    c.slave("s0", "AXI4-Lite", 64, 32, "D0").link("x", "s0", 0)
    c.region("s0", "r0", 0x4000_0000, 0x1000)
    c.option("m0", **AXIL_NA).option("s0", **AXIL_NA)
    _, result = check(c, tmp_path)
    assert [f.message for f in result.errors] == []
    out = generate(resolve(result), tmp_path / "out", tmp_path)
    report = lint(sources(out), out.top, out.root, tools=out.lint_tools, incdirs=include_dirs(out))
    assert [f.format() for f in report.unwaived] == []


@pytest.mark.eda
def test_a_bridge_into_axi_onto_a_narrower_address_fabric_lints_clean(tmp_path: Path) -> None:
    """Seed 202611280008's shrink (46126937886) narrowed the fabric addresses, and Verilator
    then reported UNUSEDSIGNAL for the address bits above the AXI side's width in
    bag_hs_axi_mst.sv (axi_addr[31:20]), through bag_apb2axi and bag_ahb2axi. Cut down: an
    APB3 master through bag_apb2axi onto an AXI4-Lite fabric with 20 address bits."""
    c = Cfg("narrow_lite", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("p", "APB3", 32, 32, "D0").fabric("x", "AXI4-Lite", 32, 20, "D0", "round-robin")
    c.master("m0", "APB3", 32, 32, "D0").slave("s0", "AXI4-Lite", 32, 12, "D0")
    c.bridge("b0", 0x4000_0000, pass_through=False, template="bag_apb2axi")
    c.link("m0", "p", 0).link("p", "b0", 0).link("b0", "x", 0).link("x", "s0", 0)
    c.region("b0", "win", 0x4000_0000, 0x1000).region("s0", "r0", 0x4000_0000, 0x1000)
    c.decode("m0", "PSLVERR").decode("b0", "DECERR")
    c.option("m0", **APB3_NA).option("b0", **AXIL_NA).option("s0", **AXIL_NA)
    _, result = check(c, tmp_path)
    assert [f.message for f in result.errors] == []
    out = generate(resolve(result), tmp_path / "out", tmp_path)
    report = lint(sources(out), out.top, out.root, tools=out.lint_tools, incdirs=include_dirs(out))
    assert [f.format() for f in report.unwaived] == []


@pytest.mark.eda
@pytest.mark.parametrize(
    ("template", "up_addr"), [("bag_ahb2apb", 32), ("bag_ahb2apb", 48), ("bag_apb2ahb", 32)]
)
def test_an_ahb_apb_bridge_onto_a_narrower_address_fabric_lints_clean(
    tmp_path: Path, template: str, up_addr: int
) -> None:
    """Review of #249: bag_apb2ahb (HAddrWidth'(xfer_addr)) drops the address bits above the
    downstream width as bag_hs_axi_mst did, with no sink for them. bag_ahb2apb
    (PAddrWidth'(sub_addr)) passed at 32 bits only because its lane computation reads
    sub_addr[31:0]; with a 48-bit AHB address bits 47:32 were unread (review of #251). A
    4 KB window behind pass-through N onto a fabric with 16 address bits (it fits,
    BRIDGE-WINDOW-RANGE)."""
    c = Cfg("narrow", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    if template == "bag_ahb2apb":
        c.fabric("u", "AHB-Lite", 32, up_addr, "D0").fabric("d", "APB4", 32, 16, "D0")
        c.master("m0", "AHB-Lite", 32, up_addr, "D0").slave("s0", "APB4", 32, 12, "D0")
        c.decode("m0", "HRESP_ERROR").decode("b0", "PSLVERR")
        c.option("m0", **AHB_MASTER_NA).option("b0", **APB4_NA).option("s0", **APB4_NA)
    else:
        c.fabric("u", "APB4", 32, up_addr, "D0").fabric("d", "AHB-Lite", 32, 16, "D0")
        c.master("m0", "APB4", 32, up_addr, "D0").slave("s0", "AHB-Lite", 32, 12, "D0")
        c.decode("m0", "PSLVERR").decode("b0", "HRESP_ERROR")
        c.option("m0", **APB4_NA).option("b0", **AHB_MASTER_NA).option("s0", **AHB_SLAVE_NA)
    c.bridge("b0", 0x4000_0000, pass_through=False, template=template)
    c.link("m0", "u", 0).link("u", "b0", 0).link("b0", "d", 0).link("d", "s0", 0)
    c.region("b0", "win", 0x4000_0000, 0x1000).region("s0", "r0", 0x4000_0000, 0x1000)
    _, result = check(c, tmp_path)
    assert [f.message for f in result.errors] == []
    out = generate(resolve(result), tmp_path / "out", tmp_path)
    report = lint(sources(out), out.top, out.root, tools=out.lint_tools, incdirs=include_dirs(out))
    assert [f.format() for f in report.unwaived] == []


@pytest.mark.eda
def test_a_loop_verilator_sees_only_through_whole_structs_is_not_reported(tmp_path: Path) -> None:
    """Seed 202611220019 (#196): Verilator, which takes each struct as one signal, saw a
    combinational loop through bag_axi_dw's request and response structs and a generated
    READY wire (UNOPTFLAT at bag_axi_dw.sv:237), through a downsizing instance (f0_dw_2_s0).
    Yosys finds none at bit level. The config is this seed's draw (not yet cut down to a
    hand-built config); a generator change that moves it shows as the bridge list here."""
    cfg = random_config(202611220019)
    _, result = check(cfg, tmp_path)
    assert [f.message for f in result.errors] == []
    spec = resolve(result)
    assert sorted(b.template for b in spec.bridges) == ["bag_ahb2axi", "bag_axi2apb"]
    out = generate(spec, tmp_path / "out", tmp_path)
    report = lint(sources(out), out.top, out.root, tools=out.lint_tools, incdirs=include_dirs(out))
    assert [f.format() for f in report.unwaived] == []
