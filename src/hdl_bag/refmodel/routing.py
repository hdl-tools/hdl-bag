# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""Reference model: where does an access from a master go? Written from the IR only.

The spec semantics (workbook guide + owner decisions), not the generator's tables:
per fabric, apply the master's enabled alias, find the Memory_Map region (from
spec.memory_map, not the resolver's addr_rules), then deny on RO/WO, secure-only with a
non-secure access, or Access_Rules; a miss or denial goes to the master's default slave
or returns an error, and a denial by the default slave itself returns an error (D32). A bridge forwards to its downstream fabric (as master). Memory_Map
addresses are system addresses throughout; a pass-through N bridge only changes what
the slaves behind it see (the offset from its window base). A slave sees the low bits
of its address (D29).

Error injection: the word at ERROR_WORD bytes below each region's end makes its slave
answer with an error, which reaches the master unless the slave's PSLVERR is tied.

Two semantics are modelled but cannot occur in a check-clean spec, so the corpus does
not reach them: a PROT-tied port reaching a secure-only region (SEC-PROT-TIED forbids
it; D28 makes it non-secure) and a master-side tied PSLVERR (PORTOPT-ERROR-MASKED warns,
and the corpus is warning-free).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from hdl_bag.protocols import tie_value

if TYPE_CHECKING:  # importing hdl_bag.ir imports the checks, which import this (D135)
    from hdl_bag.ir.model import Spec

ERROR_WORD = 8  # region end - 8 answers with a slave error
# ADR-0003, "Plain traffic HPROT that no converter refuses".
TRAFFIC_HPROT = 0b1011


@dataclass(frozen=True)
class Outcome:
    slave: str | None  # None: the fabric answers (error, or a masked one)
    address: int = 0  # the address as the slave sees it
    masked: bool = False  # an error that never reaches the master: it sees OKAY
    slave_error: bool = False  # the slave answers with an error that reaches the master
    nonsec: bool = False  # the non-secure bit as the slave sees it
    bridges: tuple[str, ...] = ()  # bridges crossed on the way
    miss: str | None = None  # fabric error: the failing fabric's miss response (DECERR, ...)
    hits_error_word: bool = False  # the slave answers with an error, masked or not
    word_bytes: int = 4  # the slave's data width
    words: frozenset[int] = frozenset()  # slave words (index) the access may reach
    may_refuse: bool = False  # D104: a converter on the way can answer SLVERR
    span: int = 0  # bytes of the access the narrowest bus on the way carries
    # A split access some of whose transfers miss: that fabric's miss response (#216).
    partial: str | None = None
    # With PARTIAL: the bytes, as the slave sees them, of the transfers before the first miss,
    # which surely reached it (after an error the later ones may not run; review of #226).
    sure: frozenset[int] = frozenset()
    # Reads of one beat's bytes per read sent: each AXI4-Lite bus that widens split transfers
    # back to a full beat multiplies them (seed 202611280008; reads_per_word).
    reads: int = 1


def _option(spec: Spec, port: str, column: str) -> str | None:
    opt = next((o for o in spec.port_options if o.port == port), None)
    return None if opt is None else str(getattr(opt, column))


def pin_sets(spec: Spec) -> list[dict[str, bool]]:
    """The alias-enable pin settings the routing test runs with: all off, each on alone, and
    all on when there are several."""
    pins = list(spec.wrapper.extra_inputs)
    sets = [dict.fromkeys(pins, False)]
    sets += [{p: p == on for p in pins} for on in pins]  # one at a time
    if len(pins) > 1:
        sets.append(dict.fromkeys(pins, True))
    return sets


def prot_tied(spec: Spec, port: str) -> bool:
    return _option(spec, port, "prot") in ("tie-0", "tie-default")


def cache_after_tie(spec: Spec, port: str, cache: int) -> int:
    """The AxCACHE[1:0] PORT sends for CACHE: what Port_Options ties it to, if it does."""
    tie = _option(spec, port, "cache")
    return tie_value("awcache", tie) & 0b11 if tie in ("tie-0", "tie-default") else cache


def pslverr_tied(spec: Spec, port: str) -> bool:
    return _option(spec, port, "pslverr") in ("tie-0", "tie-default")


# One fabric's decision, in system addresses. route() follows them fabric by fabric; the
# formal decode properties (formal_gen.decode) evaluate them per region as their reference.


def aliased(fabric: Any, master: str, addr: int, pins: dict[str, bool]) -> int:
    """ADDR after MASTER's first enabled alias on FABRIC whose window holds it."""
    decode = next(d for d in fabric.decode if d.master == master)
    for a in decode.aliases:
        on = a.enable == "always" or pins.get(a.enable, False)
        if on and a.base <= addr < a.base + a.size:
            return int(a.to + (addr - a.base))
    return addr


def region_at(spec: Spec, fabric: Any, addr: int) -> Any | None:
    """The Memory_Map region of FABRIC holding ADDR (regions do not overlap), or None."""
    return next((r for r in spec.memory_map
                 if r.fabric == fabric.name and r.base <= addr < r.base + r.size), None)  # fmt: skip


def denied(fabric: Any, master: str, region: Any, write: bool, nonsec: bool) -> bool:
    """Whether REGION refuses MASTER's access: RO or WO, secure-only against a non-secure
    access, or the master's Access_Rules towards the region's slave."""
    deny = (write and region.access == "RO") or (not write and region.access == "WO")
    deny |= region.secure and nonsec
    ar = next((a for a in fabric.access_rules
               if a.master == master and a.slave == region.slave), None)  # fmt: skip
    if ar is not None:
        deny |= ar.access == "none"
        deny |= (write and ar.access == "RO") or (not write and ar.access == "WO")
    return deny


def fallback(fabric: Any, master: str, region: Any | None) -> str | None:
    """Where MASTER's miss (REGION None) or denial by REGION goes: its default slave, or
    None for an error. D32: a denial never reaches the slave that denied it."""
    decode = next(d for d in fabric.decode if d.master == master)
    if decode.miss != "default-slave" or decode.default_slave is None:
        return None
    if region is not None and region.slave == decode.default_slave:
        return None
    return str(decode.default_slave)


def window(spec: Spec, fabric: Any) -> int:
    """The system address FABRIC's address 0 stands for: the window base of the nearest
    pass-through N bridge on the way to it (a pass-through Y bridge keeps its upstream's),
    as route() tracks per access. Every master of a fabric sees the same translation
    (generation refuses a fabric whose masters differ), so the first master port decides."""
    bridges = {b.name: b for b in spec.bridges}
    for p in fabric.master_ports:
        b = bridges.get(p.port)
        if b is None:
            return 0
        if not b.pass_through:
            return int(b.window_base)
        return window(spec, next(f for f in spec.fabrics if f.name == b.upstream))
    return 0


def decide(spec: Spec, fabric: Any, master: str, addr: int, write: bool,
           nonsec: bool) -> str | None:  # fmt: skip
    """The slave port (slave or bridge name) FABRIC sends MASTER's access at ADDR (already
    aliased) to, or None for an error."""
    region = region_at(spec, fabric, addr)
    if region is not None and not denied(fabric, master, region, write, nonsec):
        return str(region.slave)
    return fallback(fabric, master, region)


def _axi4_downsizer_in_front(spec: Spec, port: str, fabric: Any, from_port: bool = False) -> bool:
    """Whether a dw adapter narrows the AXI4 path between FABRIC and PORT, walked in the direction
    of travel (adapters are in order from the port side; with FROM_PORT, a bridge's far end
    leads to FABRIC): a pc changes the protocol the next one sees."""
    chain = sorted((a for a in spec.adapters if a.port == port and a.fabric == fabric.name),
                   key=lambda a: a.chain_index, reverse=not from_port)  # fmt: skip
    pcs = [a for a in chain if a.type == "pc"]
    protocol = pcs[0].params["from"] if from_port and pcs else fabric.protocol
    for a in chain:
        if a.type == "pc":
            protocol = a.params["to"]
        elif a.type == "dw" and protocol == "AXI4" and int(a.params["to"]) < int(a.params["from"]):
            return True
    return False


def _downsizes_on_axi4(bridge: Any, up: Any, down: Any) -> bool:
    """Whether BRIDGE narrows from fabric UP to fabric DOWN with axi_dw_converter. From AXI4-Lite
    a bag_axi2apb instance is bag_axil2apb, on axi_lite_dw_converter, except onto 8 bits, which
    that converter cannot reach (the bag_axi2apb instance template)."""
    if up.data_width <= down.data_width:
        return False
    if bridge.template == "bag_axi2apb":
        return bool(up.protocol == "AXI4" or down.data_width == 8)
    return bridge.template in ("bag_axi2ahb", "bag_axi2axil")


def route(spec: Spec, master: str, addr: int, write: bool, nonsec: bool,
          pins: dict[str, bool], length: int = 4) -> Outcome:  # fmt: skip
    """Where an access of LENGTH bytes (a 32-bit word unless a test sends less, or a burst's
    wider beat) from MASTER at ADDR goes, and what it gets."""
    fabrics = {f.name: f for f in spec.fabrics}
    bridges = {b.name: b for b in spec.bridges}
    slaves = {s.name: s for s in spec.slaves}
    origin = master
    fabric = next(f for f in spec.fabrics if any(p.port == master for p in f.master_ports))
    # Bytes the access covers, relative to addr: [lo, hi). A write covers its LENGTH bytes
    # (added zero-strobe beats write nothing); a read can cover more (_read_cover).
    lo, hi = _read_cover(spec, master, fabric, addr) if not write else (0, length)
    if not write and length > 4:  # a burst beat wider than a word: whole beats follow its first
        hi = max(hi, length)
    # What it sends: a narrow read where _read_cover takes the bytes addressed sends LENGTH,
    # so only those can miss (CI on #226: a single byte at a region's last byte).
    sent = length if not write and (lo, hi) == (0, 4) else None
    nonsec = nonsec or prot_tied(spec, master)
    masked = pslverr_tied(spec, master)  # a master-side tied PSLVERR hides errors
    offset = 0  # subtracted by pass-through N bridges on the way
    crossed: list[str] = []
    # Once a bus narrower than the bytes covered splits the access into transfers, each later
    # starts at its own address: an AXI4-Lite bus widens each to its beat, and a downsizer after
    # it starts back at the transfer's address (seed 202611250040).
    split = False
    partial = None  # the miss response of a fabric where some of its transfers miss
    partial_masked = False  # whether an error from there is hidden on its way back
    reached: list[tuple[int, int]] = []  # [start, end) of the transfers that did not miss
    kept: list[tuple[int, int]] = []  # those before the first miss
    # The narrowest bus so far, and the bytes of the access it carries (reads_per_word).
    narrowest, carried = fabric.data_width, hi - lo
    # Where the access now starts, relative to addr: a read that crossed AHB-Lite starts at its
    # aligned transfer (bag_axi2ahb_core aligns HADDR), so a downsizer later starts there; after
    # a split, at the first transfer.
    start = 0
    # Bytes per AXI transfer of the access (AxSIZE): an AXI4-Lite master's beat is one transfer
    # of its width, also behind its pc onto AXI4 (seed 202611200006); each bus caps it at its
    # width (so a split makes transfers of the narrow bus's width); an AXI4-Lite bus sets its own.
    # (hi - lo is the transfer for what _read_cover gives: 4 for an AXI4 master, a Lite beat.)
    # A split's transfers are taken to stay narrow; an upsizer would merge a split
    # burst whose start is not aligned to it (not reachable while AXI4 buses are 32 bits or
    # more and apb2axi issues single beats), so revisit this if narrower AXI4 buses are allowed.
    m = next(x for x in spec.masters if x.name == master)
    # The bytes the read really carries (an APB or AHB master narrower than the word sends
    # only its width), its bytes per transfer now, and how often each beat's bytes are read.
    got = hi - lo if m.protocol in ("AXI4", "AXI4-Lite") else min(hi - lo, m.data_width // 8)
    piece, reads = min(got, fabric.data_width // 8), 1
    size = max(hi - lo, m.data_width // 8 if m.protocol == "AXI4-Lite" else 0)
    # No bus carries a transfer wider than itself: a downsizer onto it splits the beat (seed 2).
    size = min(size, fabric.data_width // 8)
    if fabric.data_width // 8 < hi - lo:  # the master's own converter splits it (202611250042)
        split, start = True, lo
    for _ in range(len(spec.fabrics)):
        addr = aliased(fabric, master, addr, pins)
        target = decide(spec, fabric, master, addr, write, nonsec)
        if target is None:
            decode = next(d for d in fabric.decode if d.master == master)
            return Outcome(None, masked=masked, bridges=tuple(crossed), miss=decode.miss)
        # A fabric that decodes each transfer (AHB-Lite, APB, AXI4-Lite: separate transactions)
        # carries an access its beats cannot hold in one (wider, or unaligned across a beat)
        # as transfers of its width, each decoded on its own address: one past every region
        # misses, and the merged response is an error (#216, shrunk 202611200006). An AXI4
        # fabric decodes a burst once (bag_axi_guard), so its beats follow the first (review
        # of #226).
        beat = fabric.data_width // 8
        first = (addr + lo) // beat * beat
        end = addr + (hi if sent is None else min(hi, lo + sent))
        beats = [addr + lo, *range(first + beat, end, beat)]
        if partial is None and len(beats) > 1 and fabric.protocol != "AXI4":
            ends = [*beats[1:], end]
            hit = [decide(spec, fabric, master, a, write, nonsec) is not None for a in beats]
            if not all(hit):
                partial = next(d for d in fabric.decode if d.master == master).miss
                partial_masked = masked
                reached = [(a, e) for a, e, h in zip(beats, ends, hit, strict=True) if h]
                kept = [(a, e) for a, e in zip(beats, ends, strict=True)][: hit.index(False)]
        if target in bridges:
            b = bridges[target]
            # The nearest pass-through N window sets what the slaves behind it see; a
            # pass-through Y bridge keeps the offset its upstream fabric has.
            offset = offset if b.pass_through else b.window_base
            up, down = fabrics[b.upstream], fabrics[b.downstream]
            if _axi4_downsizer_in_front(spec, target, fabric) or _downsizes_on_axi4(b, up, down):
                lo = max(lo, start)  # axi_dw_downsizer starts at the address
            elif (b.template == "bag_axi2apb" and up.protocol == "AXI4-Lite"
                  and up.data_width > down.data_width):  # fmt: skip
                # bag_axil2apb's axi_lite_dw_converter (_downsizes_on_axi4) reads the whole
                # beat from its start: the transfers after it start there (review of #209,
                # generator seed 341).
                start = lo
            fabric, master = down, b.name
            size = min(size, fabric.data_width // 8)
            if _axi4_downsizer_in_front(spec, b.name, fabric, from_port=True):
                lo = max(lo, start)  # axi_dw_downsizer starts at the address
            # After this hop's own trim: a bus narrower than what is still covered splits it.
            if not split and fabric.data_width // 8 < hi - lo:
                split, start = True, lo
            piece, got = min(piece, fabric.data_width // 8), min(got, hi - lo)
            if not write and fabric.protocol == "AXI4-Lite":
                # An AXI4-Lite beat is full width: the read now covers whole aligned beats,
                # and each transfer within one beat reads all of it again.
                lite = size = fabric.data_width // 8
                reads *= max(1, -(-min(lite, got) // piece))
                piece = lite
                lo = (addr + lo) // lite * lite - addr
                hi = -(-(addr + hi) // lite) * lite - addr
                got = hi - lo
            if fabric.data_width < narrowest:
                narrowest, carried = fabric.data_width, hi - lo
            if not write and fabric.protocol == "AHB-Lite":
                # bag_axi2ahb_core aligns HADDR to the transfer (at most the AHB width).
                t = min(size, fabric.data_width // 8)
                lo = min(lo, (addr + lo) // t * t - addr)
                start = min(lo, 0)  # seed 202611240029
            # ADR-0005, "APB3 traffic is non-secure from the bus on".
            nonsec = nonsec or prot_tied(spec, b.name) or fabric.protocol == "APB3"
            masked = masked or pslverr_tied(spec, b.name)
            crossed.append(b.name)
            continue
        word = slaves[target].data_width // 8  # a slave answers per data word
        width = slaves[target].addr_width
        visible = (addr - offset) & ((1 << width) - 1)
        if _axi4_downsizer_in_front(spec, target, fabric):
            lo = max(lo, start)  # axi_dw_downsizer starts at the address
        # The slave decides on the address it sees (a redirected miss can alias its error word).
        # A read reaches every slave word of the master's beat (SPAN bytes): width
        # converters read all of it.
        # The access reaches every slave word its byte interval touches.
        first = (visible + lo) // word * word
        words = {a // word for a in range(first, visible + hi, word)}
        if partial is not None:  # only the words of the transfers that did not miss (#216)
            words = {w for w in words if any(a <= addr + w * word - visible + word - 1 and
                                             addr + w * word - visible < e for a, e in reached)}  # fmt: skip
        sure = frozenset(visible + b - addr for a, e in kept for b in range(max(a, addr + lo), e))
        error = bool(words & {e // word for e in error_words(spec, target)})
        return Outcome(
            target, visible, masked=masked,
            slave_error=(error and not masked) or (partial is not None and not partial_masked),
            nonsec=nonsec, bridges=tuple(crossed), hits_error_word=error, word_bytes=word,
            words=frozenset(words), may_refuse=_may_refuse(spec, origin, tuple(crossed), target),
            span=carried, partial=partial, sure=sure, reads=reads,
        )  # fmt: skip
    raise AssertionError("bridge chain longer than the number of fabrics")


def _read_cover(spec: Spec, master: str, fabric: Any, addr: int) -> tuple[int, int]:
    """Bytes [lo, hi), relative to ADDR, a 32-bit read by MASTER covers on FABRIC.

    AXI4 masters issue narrow (size 2) transfers: the 4 addressed bytes. An AXI4-Lite beat is
    always full width: on an AXI4-Lite fabric (whose upsizers keep the full width) it covers
    the whole aligned beat, also for an AXI4 master, whose pc makes each read such a beat.
    Behind a pc onto an AXI4 fabric an AXI4-Lite beat becomes an AXI4 transfer of the Lite
    width, which covers from the address to the end of its aligned beat (AXI unaligned-transfer
    rule). route() narrows this where an AXI4 downsizer starts at the address.
    """
    m = next(x for x in spec.masters if x.name == master)
    if fabric.protocol == "AXI4-Lite" and m.protocol in ("AXI4", "AXI4-Lite"):
        lite_master = m.data_width // 8 if m.protocol == "AXI4-Lite" else 0
        beat = max(lite_master, fabric.data_width // 8)
        start = addr // beat * beat
        return start - addr, start + beat - addr
    if m.protocol != "AXI4-Lite":
        return 0, 4
    beat = m.data_width // 8
    return 0, addr // beat * beat + beat - addr


def error_words(spec: Spec, slave: str) -> set[int]:
    """Slave-visible addresses at which SLAVE answers with an error (D29 low bits).

    None for a slave whose PSLVERR is tied: such a slave never errors, by definition.
    """
    if pslverr_tied(spec, slave):
        return set()
    from hdl_bag.gen.decode import fabric_offset  # here: gen imports this module's package

    width = next(s.addr_width for s in spec.slaves if s.name == slave)
    fabric = next(f for f in spec.fabrics if any(p.port == slave for p in f.slave_ports))
    # Where the slave sees it: behind a pass-through N bridge, less the window base (seed 025).
    offset = fabric_offset(spec, fabric)
    return {(r.base + r.size - ERROR_WORD - offset) & ((1 << width) - 1)
            for r in spec.memory_map if r.slave == slave}  # fmt: skip


def _tie(spec: Spec, port: str, sig: str) -> int:
    """Value a Port_Options-tied PROT signal carries (D28: security bits non-secure)."""
    opt = next(o for o in spec.port_options if o.port == port)
    default = {"hprot": 0b0011, "pprot": 0}.get(sig, 0) if opt.prot == "tie-default" else 0
    return default | {"hnonsec": 1, "pprot": 0b010, "awprot": 0b010, "arprot": 0b010}.get(sig, 0)


def attributes(spec: Spec, m: Any, prot: int, nonsec: bool, bridges: tuple[str, ...],
               at_slave: bool = False) -> tuple[int, int, int, int]:  # fmt: skip
    """(privileged, non-secure, instruction, AxCACHE[1:0]) of an access as it leaves the last
    bridge: each bridge maps them to its downstream protocol. AT_SLAVE: once it has crossed the
    fabric it is then on, which on AXI4-Lite drops AxCACHE, so a pc onto an AXI4 slave drives
    the tie default, 0b0011 (seed 202611260015). Without it, what a converter at the start of
    that fabric sees (D104 refusals)."""
    templates = {b.name: b.template for b in spec.bridges}
    downstream = {b.name: next(f.protocol for f in spec.fabrics if f.name == b.downstream)
                  for b in spec.bridges}  # fmt: skip

    def from_ahb(h: int, ns: int) -> tuple[int, int, int, int]:
        return h >> 1 & 1, ns, 1 - (h & 1), h >> 2 & 3

    def from_prot(p: int, cache: int) -> tuple[int, int, int, int]:
        return p & 1, p >> 1 & 1, p >> 2 & 1, cache

    tied = prot_tied(spec, m.name)
    if m.protocol == "AHB-Lite":
        attrs = from_ahb(_tie(spec, m.name, "hprot") if tied else prot, 1 if tied else int(nonsec))
    elif m.protocol == "APB3":  # no PPROT: a bridge takes 3'b010 (non-secure, D28)
        attrs = from_prot(0b010, 0b11)
    else:  # AXI masters leave AxCACHE at 0b0011 (cocotbext-axi; the tie default)
        sig = "awprot" if m.protocol in ("AXI4", "AXI4-Lite") else "pprot"
        attrs = from_prot(_tie(spec, m.name, sig) if tied else prot,
                          cache_after_tie(spec, m.name, 0b11))  # fmt: skip
    for b in bridges:
        priv, ns, instr, cache = attrs
        if next(x.upstream_protocol for x in spec.bridges if x.name == b) == "AXI4-Lite":
            cache = 0b11  # a bridge off AXI4-Lite has no AxCACHE to read (review of #222)
        cache = {"bag_apb2axi": 0b11, "bag_apb2ahb": 0}.get(templates[b], cache)
        if downstream[b] == "AXI4-Lite":
            cache = 0b11  # AXI4-Lite has no AxCACHE: the next bridge assumes 0b0011
        attrs = (priv, ns, instr, cache_after_tie(spec, b, cache))
        if downstream[b] == "APB3":  # no PPROT: the next bridge takes 3'b010 (D28)
            attrs = from_prot(0b010, attrs[3])
        elif prot_tied(spec, b):  # the bridge's downstream end has its PROT tied
            if downstream[b] == "AHB-Lite":
                attrs = from_ahb(_tie(spec, b, "hprot"), 1)
            else:  # a PROT tie leaves the cache attributes alone
                tie = _tie(spec, b, "awprot" if downstream[b] in ("AXI4", "AXI4-Lite") else "pprot")
                attrs = from_prot(tie, attrs[3])
    last = next(
        f
        for f in spec.fabrics
        if f.name
        == (
            next(b.downstream for b in spec.bridges if b.name == bridges[-1])
            if bridges
            else m.fabric
        )
    )
    if at_slave and last.protocol == "AXI4-Lite":
        attrs = (*attrs[:3], 0b11)
    return attrs


def _pc_width(spec: Spec, port: str, fabric: Any, start: int, from_port: bool) -> int | None:
    """The data width (bits) at the AXI4 to AXI4-Lite pc adapter between PORT and FABRIC, in the
    direction of travel from a width of START, or None if there is none."""
    chain = sorted((a for a in spec.adapters if a.port == port and a.fabric == fabric.name),
                   key=lambda a: a.chain_index, reverse=not from_port)  # fmt: skip
    width = start
    for a in chain:
        if a.type == "dw":
            width = int(a.params["to"])
        elif a.type == "pc" and a.params["from"] == "AXI4":
            return width
    return None


def _splitters(spec: Spec, master: str, bridges: tuple[str, ...],
               slave: str | None) -> list[tuple[int, int, int]]:  # fmt: skip
    """Each axi_to_axi_lite on the way from MASTER to SLAVE (or, for a miss, as far as BRIDGES
    go): (the bridges crossed before it, the bytes per beat at most as it enters the adapters in
    front of it, its data width in bytes)."""
    by_name = {f.name: f for f in spec.fabrics}
    m = next(x for x in spec.masters if x.name == master)
    fabric = next(f for f in spec.fabrics if any(p.port == master for p in f.master_ports))
    out: list[tuple[int, int, int]] = []
    narrowest = m.data_width
    if (w := _pc_width(spec, master, fabric, m.data_width, True)) is not None:
        out.append((0, narrowest // 8, w // 8))
    for k, name in enumerate(bridges):
        narrowest = min(narrowest, fabric.data_width)
        b = next(x for x in spec.bridges if x.name == name)
        down = by_name[b.downstream]
        if (w := _pc_width(spec, name, fabric, fabric.data_width, False)) is not None:
            out.append((k, narrowest // 8, w // 8))
        elif fabric.protocol == "AXI4" and b.template in ("bag_axi2apb", "bag_axi2axil"):
            out.append((k, narrowest // 8, min(fabric.data_width, down.data_width) // 8))
        if (w := _pc_width(spec, name, down, down.data_width, True)) is not None:
            out.append((k + 1, narrowest // 8, w // 8))  # on the bridge's far end
        fabric = down
    narrowest = min(narrowest, fabric.data_width)
    if slave is None:
        return out
    if (w := _pc_width(spec, slave, fabric, fabric.data_width, False)) is not None:
        out.append((len(bridges), narrowest // 8, w // 8))
    return out


def _may_refuse(spec: Spec, master: str, bridges: tuple[str, ...], slave: str) -> bool:
    """Whether a converter on this path sees the master's plain traffic as non-modifiable (D104)."""
    m = next(x for x in spec.masters if x.name == master)
    prot = TRAFFIC_HPROT if m.protocol == "AHB-Lite" else 0
    return any(not attributes(spec, m, prot, False, bridges[:k])[3] & 0b10
               for k, _, _ in _splitters(spec, master, bridges, slave))  # fmt: skip


def cache_tie_refusals(spec: Spec) -> dict[tuple[str, tuple[str, ...]], list[str]]:
    """{(master, the ports with CACHE tied to 0 on its way): the slaves it reaches where a
    converter can refuse its accesses (D104)}, over the probe addresses (every region's base,
    and the misses a default slave answers, D137), both ways."""
    out: dict[tuple[str, tuple[str, ...]], set[str]] = {}
    addresses = probes(spec)
    for m in spec.masters:
        for a in addresses:
            if a >= 1 << m.addr_width:
                continue
            for write in (True, False):
                e = route(spec, m.name, a, write, False, {})
                tied = tuple(
                    p for p in (m.name, *e.bridges) if _option(spec, p, "cache") == "tie-0"
                )
                if e.slave is not None and e.may_refuse and tied:
                    out.setdefault((m.name, tied), set()).add(e.slave)
    return {k: sorted(v) for k, v in sorted(out.items())}


def probes(spec: Spec) -> list[int]:
    """Interesting addresses: per region its first, middle and last word, the error word,
    the words just before and after it, so the first and last word of every hole; the first
    and last word of the address space; both edges of every alias window."""
    out: set[int] = {0}
    out |= {(1 << m.addr_width) - 4 for m in spec.masters}
    for r in spec.memory_map:
        out |= {r.base, r.base + r.size // 2, r.base + r.size - 4, r.base + r.size - ERROR_WORD,
                r.base + r.size, r.base - 4}  # fmt: skip
    for f in spec.fabrics:
        for d in f.decode:
            for a in d.aliases:
                out |= {a.base - 4, a.base, a.base + a.size - 4, a.base + a.size}
    top = max((1 << m.addr_width for m in spec.masters), default=1 << 32)
    return sorted(a for a in out if 0 <= a < top)
