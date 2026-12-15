# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""The reference model (hdl_bag.refmodel) on small workbook configs: where an access goes, the
attributes it carries, and the words a split or converted access touches (D135)."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from dsl import APB3_NA, APB4_NA, AXI4_NA, AXIL_NA, Cfg, resolve_cfg

from hdl_bag.ir import Spec, resolve
from hdl_bag.refmodel import attributes, cache_after_tie, error_words, route
from hdl_bag.refmodel.routing import _axi4_downsizer_in_front, _splitters
from hdl_bag.regress.dsl import AHB_MASTER_NA, AHB_SLAVE_NA


@pytest.mark.parametrize(
    ("option", "cache"), [("drive", 0b11), ("tie-0", 0), ("tie-default", 0b11)]
)
def test_a_cache_tie_sets_the_axcache_a_port_sends(option: str, cache: int) -> None:
    """Seed 022: a port with CACHE tied to 0 sends AxCACHE 0, whatever its master drives."""
    spec = SimpleNamespace(port_options=[SimpleNamespace(port="m0", cache=option)])
    assert cache_after_tie(spec, "m0", 0b11) == cache  # type: ignore[arg-type]


def _behind_lite64(kind: str) -> Cfg:
    """A 32-bit APB4 master reaching slave s0 (region 0x4000_0000, 4 KiB) over a 64-bit AXI4-Lite
    fabric, so each read is a full 64-bit beat. KIND says what s0 is and how it is reached."""
    c = Cfg(f"lite64{kind}", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("p", "APB4", 32, 32, "D0")
    c.master("m0", "APB4", 32, 32, "D0").link("m0", "p", 0).decode("m0", "PSLVERR")
    c.option("m0", **APB4_NA)
    c.fabric("l", "AXI4-Lite", 64, 32, "D0", "round-robin")
    c.bridge("br", 0x4000_0000, template="bag_apb2axi")
    c.link("p", "br", 0).link("br", "l", 0).decode("br", "DECERR").option("br", **AXIL_NA)
    c.region("br", "win", 0x4000_0000, 0x1_0000)
    if kind == "axi4":
        c.slave("s0", "AXI4", 32, 32, "D0").link("l", "s0", 0).option("s0", **AXI4_NA)
    elif kind == "lite":
        c.slave("s0", "AXI4-Lite", 32, 32, "D0").link("l", "s0", 0).option("s0", **AXIL_NA)
    else:
        dw = int(kind[3:])
        proto, template = (
            ("AHB-Lite", "bag_axi2ahb") if kind[:3] == "ahb" else ("APB4", "bag_axi2apb")
        )
        c.fabric("d", proto, dw, 32, "D0")
        c.bridge("b2", 0x4000_0000, template=template)
        c.link("l", "b2", 0).link("b2", "d", 0).decode(
            "b2", "HRESP_ERROR" if proto != "APB4" else "PSLVERR"
        )
        c.option("b2", **(AHB_MASTER_NA if proto != "APB4" else APB4_NA))
        c.region("b2", "win2", 0x4000_0000, 0x1_0000)
        na = AHB_SLAVE_NA if proto != "APB4" else APB4_NA
        c.slave("s0", proto, dw, 32, "D0").link("d", "s0", 0).option("s0", **na)
    return c.region("s0", "regs", 0x4000_0000, 0x1000)


@pytest.mark.parametrize(
    ("kind", "whole_beat"),
    [("axi4", False), ("ahb32", False), ("apb8", False), ("apb16", True), ("apb32", True),
     ("lite", True), ("ahb64", True)],
)  # fmt: skip
def test_a_read_of_the_last_word_meets_the_error_word_only_if_its_beat_is_read_whole(
    tmp_path: Path, kind: str, whole_beat: bool
) -> None:
    """Seeds 005 and 009: an AXI4 downsizer starts at the address, so a 64-bit beat read at the
    last word never reads the error word below it. The AXI4-Lite downsizer reads the whole beat,
    and a 64-bit slave answers the whole beat in one word. Seeds 024, 030 and 038: from AXI4-Lite
    a bag_axi2apb instance is bag_axil2apb, on that AXI4-Lite downsizer, except onto 8 bits."""
    spec, findings = resolve_cfg(_behind_lite64(kind), tmp_path)
    assert findings == [] and spec is not None
    assert route(spec, "m0", 0x4000_0FFC, False, False, {}).slave_error is whole_beat


def test_an_axi4_master_on_an_axi4_lite_fabric_reads_whole_beats(tmp_path: Path) -> None:
    """Seed 037: the protocol converter turns any read into a full beat of the fabric."""
    c = Cfg("pcbeat", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("l", "AXI4-Lite", 64, 32, "D0", "round-robin")
    c.master("m0", "AXI4", 64, 32, "D0").link("m0", "l", 0).decode("m0", "DECERR")
    c.option("m0", **AXI4_NA)
    c.slave("s0", "AXI4-Lite", 32, 32, "D0").link("l", "s0", 0).option("s0", **AXIL_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    first = route(spec, "m0", 0x4000_0000, False, False, {})
    assert first.words == {0x4000_0000 // 4, 0x4000_0004 // 4}
    assert route(spec, "m0", 0x4000_0FFF, False, False, {}).slave_error


def _far_side_adapter(adapter: SimpleNamespace) -> SimpleNamespace:
    """A bridge br0 from a 64-bit AHB-Lite fabric f0 to fabric f1, with ADAPTER on its f1 end."""
    port = SimpleNamespace(port="m0")
    return SimpleNamespace(
        masters=[SimpleNamespace(name="m0", protocol="AHB-Lite", data_width=64)],
        fabrics=[SimpleNamespace(name="f0", protocol="AHB-Lite", data_width=64,
                                 master_ports=[port]),
                 SimpleNamespace(name="f1", protocol="AXI4-Lite", data_width=64, master_ports=[])],
        bridges=[SimpleNamespace(name="br0", template="bag_ahb2axi", downstream="f1")],
        adapters=[adapter],
    )  # fmt: skip


def test_a_converter_on_a_bridges_far_end_is_on_the_path() -> None:
    """Review: a bridge is a port of both its fabrics, and has adapters on both."""
    pc = SimpleNamespace(port="br0", fabric="f1", chain_index=0, type="pc",
                         params={"from": "AXI4", "to": "AXI4-Lite"})  # fmt: skip
    spec = _far_side_adapter(pc)
    assert _splitters(spec, "m0", ("br0",), "s0") == [(1, 8, 8)]  # type: ignore[arg-type]


def test_a_downsizer_on_a_bridges_far_end_starts_at_the_address() -> None:
    dw = SimpleNamespace(port="br0", fabric="f1", chain_index=0, type="dw",
                         params={"from": 64, "to": 32})  # fmt: skip
    fabric = SimpleNamespace(name="f1", protocol="AXI4")
    spec = SimpleNamespace(adapters=[dw])
    assert _axi4_downsizer_in_front(spec, "br0", fabric, from_port=True)  # type: ignore[arg-type]


def test_a_read_split_by_a_narrow_bus_keeps_the_words_below_the_address(tmp_path: Path) -> None:
    """Seed 202611220028: a 64-bit AXI4-Lite beat read at a region's last word is split by
    bag_axil2apb into 16-bit APB reads from the start of the beat; behind the next bridge each
    is its own transfer, so an AXI4 downsizer in front of the slave cannot trim the word below
    the address (it starts each transfer at that transfer's own address)."""
    c = Cfg("splitapb", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("p", "APB4", 32, 32, "D0")
    c.master("m0", "APB4", 32, 32, "D0").link("m0", "p", 0).decode("m0", "PSLVERR")
    c.option("m0", **APB4_NA)
    c.fabric("l", "AXI4-Lite", 64, 32, "D0", "round-robin")
    c.bridge("b1", 0x4000_0000, template="bag_apb2axi")
    c.link("p", "b1", 0).link("b1", "l", 0).decode("b1", "DECERR").option("b1", **AXIL_NA)
    c.region("b1", "w1", 0x4000_0000, 0x1_0000)
    c.fabric("q", "APB4", 16, 32, "D0")
    c.bridge("b2", 0x4000_0000, template="bag_axi2apb")
    c.link("l", "b2", 0).link("b2", "q", 0).decode("b2", "PSLVERR").option("b2", **APB4_NA)
    c.region("b2", "w2", 0x4000_0000, 0x1_0000)
    c.fabric("a", "AXI4", 64, 32, "D0", "round-robin")
    c.bridge("b3", 0x4000_0000, template="bag_apb2axi")
    c.link("q", "b3", 0).link("b3", "a", 0).decode("b3", "DECERR").option("b3", **AXI4_NA)
    c.region("b3", "w3", 0x4000_0000, 0x1_0000)
    c.slave("s0", "AXI4-Lite", 32, 32, "D0").link("a", "s0", 0).option("s0", **AXIL_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    exp = route(spec, "m0", 0x4000_0FFC, False, False, {})
    assert exp.words == {(exp.address - 4) // 4, exp.address // 4} and exp.slave_error


def _through_apb3(tmp_path: Path) -> Spec:
    """AXI4 master m0, bag_axi2apb onto a 32-bit APB3 bus, bag_apb2axi onto an AXI4 bus with
    slave s0."""
    c = Cfg("apb3hop", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("a", "AXI4", 32, 32, "D0", "round-robin")
    c.master("m0", "AXI4", 32, 32, "D0").link("m0", "a", 0).decode("m0", "DECERR")
    c.option("m0", **AXI4_NA)
    c.fabric("p", "APB3", 32, 32, "D0")
    c.bridge("b1", 0x4000_0000, template="bag_axi2apb")
    c.link("a", "b1", 0).link("b1", "p", 0).decode("b1", "PSLVERR").option("b1", **APB3_NA)
    c.region("b1", "win1", 0x4000_0000, 0x1_0000)
    c.fabric("x", "AXI4", 32, 32, "D0", "round-robin")
    c.bridge("b2", 0x4000_0000, template="bag_apb2axi")
    c.link("p", "b2", 0).link("b2", "x", 0).decode("b2", "DECERR").option("b2", **AXI4_NA)
    c.region("b2", "win2", 0x4000_0000, 0x1_0000)
    c.slave("s0", "AXI4", 32, 32, "D0").link("x", "s0", 0).option("s0", **AXI4_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    return spec


def test_an_apb3_bus_on_the_way_drops_the_protection_bits(tmp_path: Path) -> None:
    """Seeds 202611220002, 016, 017, 037: APB3 has no PPROT, so the bridge after an APB3 bus
    drives its default, a non-secure data access (D28), whatever the master sent."""
    spec = _through_apb3(tmp_path)
    m = spec.masters[0]
    assert attributes(spec, m, 0b101, False, ("b1", "b2"))[:3] == (0, 1, 0)
    assert route(spec, "m0", 0x4000_0040, True, False, {}).nonsec


def test_a_downsizer_on_a_bridges_far_end_trims_before_the_bus_counts_as_split(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #200: a 64-bit AXI4-Lite beat read at a region's last word, then a bridge whose
    far end narrows on AXI4 (forced here, as no workbook builds one today). That downsizer starts
    at the address, so the word below it, the region's error word, is not read; the bus behind
    is narrower than the untrimmed beat, but it must not count as having split it yet."""
    import hdl_bag.refmodel.routing as model

    spec, findings = resolve_cfg(_behind_lite64("ahb32"), tmp_path)
    assert findings == [] and spec is not None
    real = model._axi4_downsizer_in_front
    monkeypatch.setattr(model, "_downsizes_on_axi4", lambda b, up, down: False)
    monkeypatch.setattr(model, "_axi4_downsizer_in_front",
                        lambda s, port, fabric, from_port=False: (port == "b2" and from_port)
                        or real(s, port, fabric, from_port))  # fmt: skip
    assert not route(spec, "m0", 0x4000_0FFC, False, False, {}).slave_error


def test_a_slave_behind_a_translating_bridge_errors_at_the_word_its_region_ends_with(
    tmp_path: Path,
) -> None:
    """Seed 202611240025: behind a pass-through N bridge a slave sees addresses less the window
    base, but its error word was the region's system address, so no master ever reached it and
    the route test saw no slave error. The error word is now where the slave sees it."""
    c = Cfg("offseterr", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("a", "AXI4-Lite", 32, 32, "D0", "round-robin")
    c.master("m0", "AXI4-Lite", 32, 32, "D0").link("m0", "a", 0).decode("m0", "DECERR")
    c.option("m0", **AXIL_NA)
    c.fabric("p", "APB4", 32, 32, "D0")
    c.bridge("br", 0x4000_0000, pass_through=False, template="bag_axi2apb")
    c.link("a", "br", 0).link("br", "p", 0).decode("br", "PSLVERR").option("br", **APB4_NA)
    c.region("br", "win", 0x4000_0000, 0x1_0000)
    c.slave("s0", "APB4", 32, 32, "D0").link("p", "s0", 0).option("s0", **APB4_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    assert error_words(spec, "s0") == {0xFF8}
    exp = route(spec, "m0", 0x4000_0FF8, True, False, {})
    assert (exp.slave, exp.address, exp.slave_error) == ("s0", 0xFF8, True)


def test_a_downsizer_after_a_split_and_a_lite_widening_starts_each_transfer_at_its_address(
    tmp_path: Path,
) -> None:
    """Seed 202611250040: an 8-bit APB bus splits a 32-bit AHB read of 0x...ffc into byte
    transfers; an AXI4-Lite crossbar further on widens each to its full 64-bit beat, but the
    axi_dw_downsizer after it starts each at the byte's own address, so the 8-bit APB slave
    never sees 0x...ff8 to 0x...ffb."""
    c = Cfg("splitwiden", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("h", "AHB-Lite", 32, 32, "D0")
    c.master("m0", "AHB-Lite", 32, 32, "D0").link("m0", "h", 0).decode("m0", "HRESP_ERROR")
    c.option("m0", **AHB_MASTER_NA)
    c.fabric("p1", "APB4", 8, 32, "D0")
    c.bridge("b1", 0x4000_0000, template="bag_ahb2apb")
    c.link("h", "b1", 0).link("b1", "p1", 0).decode("b1", "PSLVERR").option("b1", **APB4_NA)
    c.region("b1", "w1", 0x4000_0000, 0x1_0000)
    c.fabric("l", "AXI4-Lite", 64, 32, "D0", "round-robin")
    c.bridge("b2", 0x4000_0000, template="bag_apb2axi")
    c.link("p1", "b2", 0).link("b2", "l", 0).decode("b2", "DECERR").option("b2", **AXIL_NA)
    c.region("b2", "w2", 0x4000_0000, 0x1_0000)
    c.fabric("p2", "APB4", 8, 32, "D0")
    c.bridge("b3", 0x4000_0000, template="bag_axi2apb")
    c.link("l", "b3", 0).link("b3", "p2", 0).decode("b3", "PSLVERR").option("b3", **APB4_NA)
    c.region("b3", "w3", 0x4000_0000, 0x1_0000)
    c.slave("s0", "APB4", 8, 32, "D0").link("p2", "s0", 0).option("s0", **APB4_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    exp = route(spec, "m0", 0x4000_0FFC, False, False, {})
    assert exp.slave == "s0" and sorted(exp.words) == [0x4000_0FFC + k for k in range(4)]
    assert not exp.hits_error_word  # the slave's error word is 0x...ff8


def test_a_wide_lite_read_split_by_the_masters_converter_reads_both_halves(
    tmp_path: Path,
) -> None:
    """Seed 202611250042: a 64-bit AXI4-Lite master's read of 0x...ffc is the whole beat at
    0x...ff8; its converter onto the 32-bit crossbar splits it into two reads, and the
    downsizer in front of the 8-bit APB bus starts each at its own address, so the slave sees
    0x...ff8 too."""
    c = Cfg("litesplit", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("a", "AXI4-Lite", 32, 32, "D0", "round-robin")
    c.master("m0", "AXI4-Lite", 64, 32, "D0").link("m0", "a", 0).decode("m0", "DECERR")
    c.option("m0", **AXIL_NA)
    c.fabric("p", "APB4", 8, 32, "D0")
    c.bridge("b1", 0x4000_0000, template="bag_axi2apb")
    c.link("a", "b1", 0).link("b1", "p", 0).decode("b1", "PSLVERR").option("b1", **APB4_NA)
    c.region("b1", "w1", 0x4000_0000, 0x1_0000)
    c.slave("s0", "APB4", 8, 32, "D0").link("p", "s0", 0).option("s0", **APB4_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    exp = route(spec, "m0", 0x4000_0FFC, False, False, {})
    assert exp.slave == "s0" and sorted(exp.words) == [0x4000_0FF8 + k for k in range(8)]
    assert exp.hits_error_word and exp.slave_error


def test_a_lite_converter_after_a_split_realigns_the_read_to_its_beat(tmp_path: Path) -> None:
    """Review of #209 (seed 341 of the generator): after an 8-bit APB split and an AXI4-Lite
    crossbar's 64-bit widening, bag_axi2apb onto a 16-bit APB bus is bag_axil2apb, whose
    axi_lite_dw_converter reads the whole beat from its start; the AXI4 downsizer in front of
    the 32-bit slave further on then starts at 0x...ff8, so the slave sees that word too."""
    c = Cfg("splitrealign", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("h", "AHB-Lite", 32, 32, "D0")
    c.master("m0", "AHB-Lite", 32, 32, "D0").link("m0", "h", 0).decode("m0", "HRESP_ERROR")
    c.option("m0", **AHB_MASTER_NA)
    c.fabric("p1", "APB4", 8, 32, "D0")
    c.bridge("b1", 0x4000_0000, template="bag_ahb2apb")
    c.link("h", "b1", 0).link("b1", "p1", 0).decode("b1", "PSLVERR").option("b1", **APB4_NA)
    c.region("b1", "w1", 0x4000_0000, 0x1_0000)
    c.fabric("l", "AXI4-Lite", 64, 32, "D0", "round-robin")
    c.bridge("b2", 0x4000_0000, template="bag_apb2axi")
    c.link("p1", "b2", 0).link("b2", "l", 0).decode("b2", "DECERR").option("b2", **AXIL_NA)
    c.region("b2", "w2", 0x4000_0000, 0x1_0000)
    c.fabric("p2", "APB4", 16, 32, "D0")
    c.bridge("b3", 0x4000_0000, template="bag_axi2apb")
    c.link("l", "b3", 0).link("b3", "p2", 0).decode("b3", "PSLVERR").option("b3", **APB4_NA)
    c.region("b3", "w3", 0x4000_0000, 0x1_0000)
    c.fabric("x", "AXI4", 64, 32, "D0", "round-robin")
    c.bridge("b4", 0x4000_0000, template="bag_apb2axi")
    c.link("p2", "b4", 0).link("b4", "x", 0).decode("b4", "DECERR").option("b4", **AXI4_NA)
    c.region("b4", "w4", 0x4000_0000, 0x1_0000)
    c.slave("s0", "AXI4", 32, 32, "D0").link("x", "s0", 0).option("s0", **AXI4_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    exp = route(spec, "m0", 0x4000_0FFC, False, False, {})
    assert exp.slave == "s0" and sorted(exp.words) == [0x4000_0FF8 // 4, 0x4000_0FFC // 4]
    assert exp.hits_error_word and exp.slave_error


def test_ahb_aligns_a_lite_masters_beat_it_carries_as_one_axi4_transfer(tmp_path: Path) -> None:
    """Seed 202611200006: a 64-bit AXI4-Lite master's read of 0x...ffc, behind its pc onto a
    128-bit AXI4 bus, is one 8-byte AXI4 transfer at 0x...ffc; bag_axi2ahb aligns HADDR to that
    transfer, so the AHB read starts at 0x...ff8 and the 16-bit APB slave behind it sees the
    error word there."""
    c = Cfg("ahbsize", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("a", "AXI4", 128, 32, "D0", "round-robin")
    c.master("m0", "AXI4-Lite", 64, 32, "D0").link("m0", "a", 0).decode("m0", "DECERR")
    c.option("m0", **AXIL_NA)
    c.fabric("h", "AHB-Lite", 64, 32, "D0")
    c.bridge("b1", 0x4000_0000, template="bag_axi2ahb")
    c.link("a", "b1", 0).link("b1", "h", 0).decode("b1", "HRESP_ERROR")
    c.option("b1", **AHB_MASTER_NA)
    c.region("b1", "w1", 0x4000_0000, 0x1_0000)
    c.fabric("p", "APB3", 16, 32, "D0")
    c.bridge("b2", 0x4000_0000, template="bag_ahb2apb")
    c.link("h", "b2", 0).link("b2", "p", 0).decode("b2", "PSLVERR").option("b2", **APB3_NA)
    c.region("b2", "w2", 0x4000_0000, 0x1_0000)
    c.slave("s0", "APB3", 16, 32, "D0").link("p", "s0", 0).option("s0", **APB3_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    exp = route(spec, "m0", 0x4000_0FFC, False, False, {})
    assert exp.slave == "s0" and min(exp.words) * 2 == 0x4000_0FF8
    assert exp.hits_error_word and exp.slave_error


def test_a_downsizer_onto_a_narrower_bus_narrows_the_transfer_ahb_aligns_to(
    tmp_path: Path,
) -> None:
    """Generator seed 2 (review of the seed 006 fix): behind its pc and a downsizer onto a
    32-bit AXI4 bus, a 64-bit AXI4-Lite master's beat becomes 4-byte transfers from the
    address, so bag_axi2ahb aligns HADDR to 4 bytes and 0x...ff8 is not read."""
    c = Cfg("ahbsize32", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("a", "AXI4", 32, 32, "D0", "round-robin")
    c.master("m0", "AXI4-Lite", 64, 32, "D0").link("m0", "a", 0).decode("m0", "DECERR")
    c.option("m0", **AXIL_NA)
    c.fabric("h", "AHB-Lite", 64, 32, "D0")
    c.bridge("b1", 0x4000_0000, template="bag_axi2ahb")
    c.link("a", "b1", 0).link("b1", "h", 0).decode("b1", "HRESP_ERROR")
    c.option("b1", **AHB_MASTER_NA)
    c.region("b1", "w1", 0x4000_0000, 0x1_0000)
    c.fabric("p", "APB3", 16, 32, "D0")
    c.bridge("b2", 0x4000_0000, template="bag_ahb2apb")
    c.link("h", "b2", 0).link("b2", "p", 0).decode("b2", "PSLVERR").option("b2", **APB3_NA)
    c.region("b2", "w2", 0x4000_0000, 0x1_0000)
    c.slave("s0", "APB3", 16, 32, "D0").link("p", "s0", 0).option("s0", **APB3_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    exp = route(spec, "m0", 0x4000_0FFC, False, False, {})
    assert exp.slave == "s0" and min(exp.words) * 2 == 0x4000_0FFC and not exp.hits_error_word


def test_a_split_onto_an_apb_bus_makes_transfers_of_its_width_before_ahb(tmp_path: Path) -> None:
    """Review of #214: after a 16-bit APB bus, bag_apb2axi issues 2-byte transfers, so
    bag_axi2ahb aligns HADDR to 2 bytes and the 64-bit Lite master's read of 0x...ffc does not
    reach 0x...ff8 (with the split's size not set, the model read it)."""
    c = Cfg("apbsize", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("a", "AXI4", 64, 32, "D0", "round-robin")
    c.master("m0", "AXI4-Lite", 64, 32, "D0").link("m0", "a", 0).decode("m0", "DECERR")
    c.option("m0", **AXIL_NA)
    c.fabric("p", "APB4", 16, 32, "D0")
    c.bridge("b1", 0x4000_0000, template="bag_axi2apb")
    c.link("a", "b1", 0).link("b1", "p", 0).decode("b1", "PSLVERR").option("b1", **APB4_NA)
    c.region("b1", "w1", 0x4000_0000, 0x1_0000)
    c.fabric("x", "AXI4", 64, 32, "D0", "round-robin")
    c.bridge("b2", 0x4000_0000, template="bag_apb2axi")
    c.link("p", "b2", 0).link("b2", "x", 0).decode("b2", "DECERR").option("b2", **AXI4_NA)
    c.region("b2", "w2", 0x4000_0000, 0x1_0000)
    c.fabric("h", "AHB-Lite", 64, 32, "D0")
    c.bridge("b3", 0x4000_0000, template="bag_axi2ahb")
    c.link("x", "b3", 0).link("b3", "h", 0).decode("b3", "HRESP_ERROR")
    c.option("b3", **AHB_MASTER_NA)
    c.region("b3", "w3", 0x4000_0000, 0x1_0000)
    c.fabric("q", "APB3", 16, 32, "D0")
    c.bridge("b4", 0x4000_0000, template="bag_ahb2apb")
    c.link("h", "b4", 0).link("b4", "q", 0).decode("b4", "PSLVERR").option("b4", **APB3_NA)
    c.region("b4", "w4", 0x4000_0000, 0x1_0000)
    c.slave("s0", "APB3", 16, 32, "D0").link("q", "s0", 0).option("s0", **APB3_NA)
    c.region("s0", "regs", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert findings == [] and spec is not None
    exp = route(spec, "m0", 0x4000_0FFC, False, False, {})
    assert exp.slave == "s0" and min(exp.words) * 2 == 0x4000_0FFC and not exp.hits_error_word


def test_an_axi4_master_on_an_axi4_lite_fabric_loses_its_tied_cache(tmp_path: Path) -> None:
    """Seed 202611260015: an AXI4 master with CACHE tied to 0 enters an AXI4-Lite crossbar
    through its pc; AXI4-Lite has no AxCACHE, so the pc in front of an AXI4 slave drives the tie
    default, 0b0011, whatever the master tied."""
    from hdl_bag.refmodel import attributes

    c = Cfg("litecache", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("a", "AXI4-Lite", 32, 32, "D0", "round-robin")
    c.master("m0", "AXI4", 32, 32, "D0").link("m0", "a", 0).decode("m0", "DECERR")
    c.option("m0", **{**AXI4_NA, "cache": "tie-0"})
    c.slave("s0", "AXI4", 32, 32, "D0").link("a", "s0", 0).option("s0", **AXI4_NA)
    c.region("s0", "r0", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert spec is not None, findings
    m = spec.masters[0]
    assert attributes(spec, m, 0, False, (), at_slave=True)[3] == 0b11
    # The master's own axi_to_axi_lite still sees the tie, and refuses its bursts (D104).
    assert attributes(spec, m, 0, False, ())[3] == 0


def test_a_bridge_off_an_axi4_lite_fabric_takes_the_default_cache(tmp_path: Path) -> None:
    """Review of #222: bag_axi2ahb on an AXI4-Lite fabric has no AxCACHE to read, so it
    takes 0b0011 and HPROT[3:2] is 0b11 at the AHB-Lite slave, whatever the master tied."""
    from hdl_bag.refmodel import attributes

    c = Cfg("litecache2", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("a", "AXI4-Lite", 32, 32, "D0", "round-robin")
    c.master("m0", "AXI4", 32, 32, "D0").link("m0", "a", 0).decode("m0", "DECERR")
    c.option("m0", **{**AXI4_NA, "cache": "tie-0"})
    c.fabric("h", "AHB-Lite", 32, 32, "D0")
    c.bridge("b1", 0x4000_0000, template="bag_axi2ahb")
    c.link("a", "b1", 0).link("b1", "h", 0).decode("b1", "HRESP_ERROR")
    c.option("b1", **AHB_MASTER_NA)
    c.region("b1", "w1", 0x4000_0000, 0x1_0000)
    c.slave("s0", "AHB-Lite", 32, 32, "D0").link("h", "s0", 0).option("s0", **AHB_SLAVE_NA)
    c.region("s0", "r0", 0x4000_0000, 0x1000)
    spec, findings = resolve_cfg(c, tmp_path)
    assert spec is not None, findings
    assert attributes(spec, spec.masters[0], 0, False, ("b1",), at_slave=True)[3] == 0b11


def test_a_split_read_whose_second_transfer_misses_is_an_error(tmp_path: Path) -> None:
    """#216 (shrunk 202611200006, 202611250042): a 64-bit AXI4-Lite master's read is one
    full-width beat, split onto a 32-bit fabric into two transfers, each decoded on its own
    address. The second falls past a 4-byte region and misses, so the master gets an error;
    the model expected OKAY. (Here onto APB4 behind bag_axi2apb, as in the seed.)"""
    from hdl_bag.refmodel import route

    c = Cfg("splitmiss", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("f0", "AXI4", 32, 32, "D0", "round-robin")
    c.master("m0", "AXI4-Lite", 64, 32, "D0").link("m0", "f0", 0).decode("m0", "DECERR")
    c.option("m0", **AXIL_NA)
    c.fabric("p", "APB4", 32, 32, "D0")
    c.bridge("b0", 0x4000_0000, template="bag_axi2apb")
    c.link("f0", "b0", 0).link("b0", "p", 0).decode("b0", "PSLVERR").option("b0", **APB4_NA)
    c.region("b0", "w0", 0x4000_0000, 0x1000)
    c.slave("s0", "APB4", 32, 32, "D0").link("p", "s0", 0).option("s0", **APB4_NA)
    c.region("s0", "r0", 0x4000_0000, 0x4)
    spec, findings = resolve_cfg(c, tmp_path)
    assert spec is not None, findings
    read = route(spec, "m0", 0x4000_0000, False, False, {})
    assert (read.slave, read.slave_error, read.partial) == ("s0", True, "PSLVERR")
    assert read.words == {0x4000_0000 // 4}  # the second word misses: it never reaches s0
    write = route(spec, "m0", 0x4000_0000, True, False, {})  # its 4 bytes: one transfer
    assert (write.slave, write.slave_error, write.partial) == ("s0", False, None)
    # Bytes 2 to 5 cross the 32-bit beat: bytes 4 and 5 are a second transfer, and miss.
    late = route(spec, "m0", 0x4000_0002, True, False, {})
    assert (late.slave, late.slave_error, late.partial) == ("s0", True, "PSLVERR")
    # Only the transfers before the first miss surely reached s0, byte by byte (review of #226).
    assert read.sure == set(range(0x4000_0000, 0x4000_0004))
    assert late.sure == {0x4000_0002, 0x4000_0003}


def _split_shapes(tmp_path: Path, shape: str) -> Spec:
    """Review of #226: variants of the split-miss config. "axi4": s0 straight on the AXI4
    fabric, which decodes a burst once (bag_axi_guard), so its beats all reach s0. "next":
    s1's region right after s0's, so the second transfer reaches s1, not a miss. "masked":
    PSLVERR tied on b0's APB end, which hides the miss behind it."""
    from hdl_bag.regress.generate import check

    c = Cfg(f"split{shape}", phase=5)
    c.domain("D0", "clk_0", "rst_0_n")
    c.fabric("f0", "AXI4", 32, 32, "D0", "round-robin")
    c.master("m0", "AXI4-Lite", 64, 32, "D0").link("m0", "f0", 0).decode("m0", "DECERR")
    c.option("m0", **AXIL_NA)
    if shape == "axi4":
        c.slave("s0", "AXI4", 32, 32, "D0").link("f0", "s0", 0).option("s0", **AXI4_NA)
        c.region("s0", "r0", 0x4000_0000, 0x4)
    else:
        c.fabric("p", "APB4", 32, 32, "D0")
        c.bridge("b0", 0x4000_0000, template="bag_axi2apb")
        tie = {"pslverr": "tie-0"} if shape == "masked" else {}
        c.link("f0", "b0", 0).link("b0", "p", 0).decode("b0", "PSLVERR")
        c.option("b0", **{**APB4_NA, **tie}).region("b0", "w0", 0x4000_0000, 0x1000)
        c.slave("s0", "APB4", 32, 32, "D0").link("p", "s0", 0).option("s0", **APB4_NA)
        c.region("s0", "r0", 0x4000_0000, 0x4)
        if shape == "next":
            c.slave("s1", "APB4", 32, 32, "D0").link("p", "s1", 1).option("s1", **APB4_NA)
            c.region("s1", "r0", 0x4000_0004, 0x4)
    _, result = check(c, tmp_path)
    assert not result.errors, [f.message for f in result.errors]
    return resolve(result)


@pytest.mark.parametrize("shape", ["axi4", "next", "masked"])
def test_a_split_access_is_an_error_only_where_a_transfer_really_misses(
    tmp_path: Path, shape: str
) -> None:
    """Review of #226: only a fabric that decodes each transfer (AHB-Lite, APB, AXI4-Lite)
    can miss one; a transfer another slave takes is not a miss; a tied PSLVERR on the way
    hides it."""
    from hdl_bag.refmodel import route

    read = route(_split_shapes(tmp_path, shape), "m0", 0x4000_0000, False, False, {})
    want = {"axi4": (None, False), "next": (None, False), "masked": ("PSLVERR", False)}[shape]
    assert (read.slave, read.partial, read.slave_error) == ("s0", *want)
