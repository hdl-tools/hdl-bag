# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""Generated-test planning and assertions over the reference model (hdl_bag.refmodel).

Which addresses, paths and plans each generated test uses, and how it checks what the slaves
saw. Facts about the fabric that only these tests need live here too: one moves into
hdl_bag.refmodel once something outside tests_gen needs it (D135).
"""

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from hdl_bag.bursts import FIXED, INCR, WRAP, refusing_converter
from hdl_bag.ir import Spec
from hdl_bag.protocols import AXI_FAMILY
from hdl_bag.refmodel.reach import reachable
from hdl_bag.refmodel.routing import (
    Outcome,
    _option,
    _splitters,
    attributes,
    probes,
    pslverr_tied,
    route,
)

# ------------------------------------------------------------------- what each test can check
# Each returns what its test would work on, so a test applies exactly when this finds something.


def reach(spec: Spec, region: Any, ports: list[Any]) -> list[Any]:
    """The PORTS that can address REGION (16 bytes per port) and write it directly."""
    widths = {m.name: m.addr_width for m in spec.masters}
    return [p for p in ports if region.base + 16 * len(ports) < 1 << widths[p.port]
            and route(spec, p.port, region.base, True, False, {}).slave == region.slave
            and not route(spec, p.port, region.base, True, False, {}).bridges]  # fmt: skip


def path_domains(spec: Spec, m: Any, exp: Outcome) -> set[str]:
    """The clock domains an access from M to its target passes through: M's, its fabric's, each
    bridge's downstream fabric's and the slave's."""
    fabrics = {f.name: f for f in spec.fabrics}
    bridges = {b.name: b for b in spec.bridges}
    fabric = next(f for f in spec.fabrics if any(p.port == m.name for p in f.master_ports))
    out = {m.domain, fabric.domain, *(fabrics[bridges[b].downstream].domain for b in exp.bridges)}
    if exp.slave is not None:
        out.add(next(s.domain for s in spec.slaves if s.name == exp.slave))
    return out


def crossing_masters(spec: Spec) -> list[str]:
    """Masters whose own traffic words (private_words, as _traffic uses them) cross a clock
    domain boundary."""
    out = []
    plans = private_plans(spec, 8)
    for m in spec.masters:
        words = plans[m.name]
        if words and len(path_domains(spec, m, route(spec, m.name, words[0], True, False, {}))) > 1:
            out.append(m.name)
    return out


def blocking_path(spec: Spec, f: Any) -> tuple[Any, Any, int, tuple[Any, Any, int]] | None:
    """On AXI fabric F: (a, x, word, (b, y, word)), where master A reaches slave X and a different
    master B reaches slave Y, both directly, with no slave-side adapter that could take a stalled
    request off the head of the queue."""
    if f.protocol not in ("AXI4", "AXI4-Lite"):
        return None
    adapted = {a.port for a in spec.adapters}
    on_fabric = {p.port for p in f.slave_ports}
    slaves = [s for s in spec.slaves if s.name in on_fabric and s.name not in adapted
              and s.protocol in ("AXI4", "AXI4-Lite")]  # fmt: skip
    ports = [p.port for p in _master_ports(spec, f)]
    masters = [m for m in spec.masters if m.name in ports]

    def word(m: Any, s: Any) -> int | None:
        found = plain_word(spec, m, s)
        return found[0] if found and not found[1].bridges else None

    for x in slaves:
        for y in slaves:
            if x is y:
                continue
            for a in masters:
                for b in masters:
                    if (
                        a is not b
                        and (wa := word(a, x)) is not None
                        and (wb := word(b, y)) is not None
                    ):
                        return a, x, wa, (b, y, wb)
    return None


def forced_resp_paths(spec: Spec) -> list[tuple[Any, Any, int]]:
    """(master, AXI slave, word): each master path to an AXI slave that a forced response can
    travel back along."""
    out = []
    for m in spec.masters:
        for s in spec.slaves:
            if s.protocol in ("AXI4", "AXI4-Lite") and (found := plain_word(spec, m, s)):
                out.append((m, s, found[0]))
    return out


def exokay_paths(spec: Spec) -> list[tuple[Any, Any, int]]:
    """Those an exclusive access reaches unchanged: AXI4 master and slave on one fabric, with no
    width or protocol converter, and AxLOCK driven at both ports."""
    converters = {a.port for a in spec.adapters if a.type in ("dw", "pc")}
    tied = {o.port for o in spec.port_options if o.lock in ("tie-0", "tie-default")}
    return [
        (m, s, word)
        for m, s, word in forced_resp_paths(spec)
        if m.protocol == "AXI4" and s.protocol == "AXI4"
        and not {m.name, s.name} & (converters | tied)
        and not route(spec, m.name, word, True, False, {}).bridges
    ]  # fmt: skip


def _master_ports(spec: Spec, fabric: Any) -> list[Any]:
    names = {m.name for m in spec.masters}
    return [p for p in sorted(fabric.master_ports, key=lambda p: p.index) if p.port in names]


def contention(spec: Spec, fabric: Any, secure_too: bool = False) -> tuple[Any, list[Any]] | None:
    """A slave region on FABRIC that several masters write directly, and those masters (by
    Port index)."""
    ports = _master_ports(spec, fabric)
    regions = [
        r for r in spec.memory_map if r.fabric == fabric.name and (secure_too or not r.secure)
    ]
    if len(ports) < 2 or not regions:
        return None
    region = max(regions, key=lambda r: len(reach(spec, r, ports)))
    ports = reach(spec, region, ports)
    return (region, ports) if len(ports) >= 2 else None


def private_words(spec: Spec, m: Any, index: int, count: int, direct: bool = False,
                  unadapted: bool = False,
                  taken: frozenset[tuple[str | None, int]] = frozenset()) -> list[int]:  # fmt: skip
    """COUNT words only master M uses (offset by INDEX) in the lowest region it can write and
    read back without errors; with DIRECT, of an AXI slave on M's own fabric (no bridge); with
    UNADAPTED, of a slave with no adapter in front of it. None of TAKEN, (slave, address)
    words other masters use (private_plans)."""
    axi_slaves = {s.name for s in spec.slaves if s.protocol in ("AXI4", "AXI4-Lite")}
    adapted = {a.port for a in spec.adapters}
    for r in sorted(spec.memory_map, key=lambda r: r.base):
        words = [r.base + 0x100 * index + 4 * k for k in range(count)]
        if words[-1] >= min(1 << m.addr_width, r.base + r.size - 16):
            continue
        ok = True
        for a in words:
            wr = route(spec, m.name, a, True, False, {})
            rd = route(spec, m.name, a, False, False, {})
            # Both reach one slave word without error (a denied write that a default slave
            # takes would not read back).
            ok &= wr.slave is not None and not wr.slave_error and not wr.masked
            ok &= (wr.slave, wr.address, wr.slave_error) == (rd.slave, rd.address, rd.slave_error)
            ok &= not wr.may_refuse and not rd.may_refuse
            ok &= (wr.slave, wr.address) not in taken
            if direct:
                ok &= not wr.bridges and wr.slave in axi_slaves
            if unadapted:
                ok &= wr.slave not in adapted
        if ok:
            return words
    return []


def private_plans(spec: Spec, count: int, first: int = 0) -> dict[str, list[int]]:
    """Every master's private_words (offset by FIRST plus its place), planned in turn: a master
    may plan from another region than the ones before it (a bridge window, say) whose offset
    lands on a slave word they took, so those are left out (seed 202611270046)."""
    taken: set[tuple[str | None, int]] = set()
    out: dict[str, list[int]] = {}
    for i, m in enumerate(spec.masters):
        out[m.name] = words = private_words(spec, m, first + i, count, taken=frozenset(taken))
        for a in words:
            e = route(spec, m.name, a, True, False, {})
            taken.add((e.slave, e.address))
    return out


def midpoint_buffers(f: Any) -> bool:
    """Whether shared bus F's mid-point absorbs requests while its slave is stalled: they then
    leave in the order they arrived, not in the order the arbiter would have served them."""
    mid = f.midpoint
    return mid is not None and (mid.fifo_depth > 0 or mid.slice != "none")


def serves_by_priority(f: Any, direct: bool, same_clock: bool) -> bool:
    """Whether a fixed-priority round on F leaves in priority order: every request waits at the
    arbiter, as with no adapters (DIRECT) or no mid-point to absorb the early arrivals. Behind
    adapters the test starts each master late by how much faster its path is, so the requests
    arrive in the same cycle (#199); that needs the masters and the slave on F's clock
    (SAME_CLOCK), since through a clock crossing the arrival cycle depends on the phase."""
    return direct or (same_clock and not midpoint_buffers(f))


def serialises_writes(spec: Spec, f: Any, port: str) -> bool:
    """Whether master PORT's adapter chain to fabric F converts data width on AXI4: PULP's
    axi_dw_upsizer and axi_dw_downsizer take a new AW only once the last write's W has left
    (W_IDLE), so between two of its writes the arbiter sees no request of PORT's (seed
    202611900021). On AXI4-Lite, axi_lite_dw_converter passes AW on through a FIFO. An AXI4
    fabric with Max mst trans 1 gaps them too: its guard's axi_demux_simple takes the next AW
    only once the last B is back (1-bit ID counters, D80), so for that round trip the arbiter
    sees only the low master (review of #262). An AXI4-Lite guard takes the next AW once the
    last W has left, as the mux does, so both reach the arbiter in the same cycle."""
    if f.protocol == "AXI4" and f.max_mst_trans == 1:
        return True
    chain = sorted((a for a in spec.adapters if a.port == port and a.fabric == f.name),
                   key=lambda a: a.chain_index)  # fmt: skip
    protocol = next(m.protocol for m in spec.masters if m.name == port)
    for a in chain:
        if a.type == "pc":
            protocol = str(a.params["to"])
        elif a.type == "dw" and protocol == "AXI4":
            return True
    return False


def queued_master(spec: Spec, f: Any, by_prio: list[str]) -> str | None:
    """The highest of BY_PRIO (fixed-priority order on F) but the last whose writes stay queued
    at the arbiter (not serialises_writes): the starvation check starves the last with it."""
    return next((p for p in by_prio[:-1] if not serialises_writes(spec, f, p)), None)


def on_fabric_clock(spec: Spec, f: Any, ports: list[Any], slave: str) -> bool:
    """Whether every master of PORTS and SLAVE run on fabric F's clock."""
    domains = {m.domain for m in spec.masters if m.name in {p.port for p in ports}}
    domains |= {s.domain for s in spec.slaves if s.name == slave}
    return domains <= {f.domain}


def midpoint_reads(f: Any, m: Any, buffered: int) -> int:
    """How many of midpoint_path's reads (BUFFERED + 4, on master M's IDs by turns, as
    cocotbext-axi gives them) shared bus F accepts with its slave stalled: what the mid-point
    holds (BUFFERED), as the guard allows. An AXI4-Lite guard caps a master at Max mst trans.
    An AXI4 guard stops every ID once one is full (reads_until_full, D136; with Max mst trans
    1 that is one read in all, D80)."""
    if f.protocol == "AXI4-Lite":
        return int(min(buffered, f.max_mst_trans or buffered))
    if not f.max_mst_trans:
        return buffered
    ids = 1 << (m.id_width or 0)
    return min(buffered, reads_until_full(f.max_mst_trans, [k % ids for k in range(buffered + 4)]))


def midpoint_path(spec: Spec, f: Any) -> tuple[Any, list[int], int] | None:
    """On AXI shared bus F: the master with the widest ID (so per-ID limits do not bind), words
    of an AXI slave right behind the mid-point, and how many reads the mid-point holds. Master
    and slave have no adapter: a register slice or FIFO there would hold reads of its own."""
    if f.protocol not in ("AXI4", "AXI4-Lite") or f.topology != "shared-bus" or f.midpoint is None:
        return None
    stages = {"none": 0, "cut": 1, "multicut-2": 2, "multicut-3": 3}[f.midpoint.slice]
    buffered = f.midpoint.fifo_depth + 2 * stages
    names = {p.port for p in f.master_ports}
    adapted = {a.port for a in spec.adapters}
    ms = [x for x in spec.masters if x.name in names and x.name not in adapted]
    if not ms:
        return None
    m = max(ms, key=lambda x: x.id_width or 0)
    words = private_words(spec, m, 0, buffered + 4, direct=True, unadapted=True)
    return (m, words, buffered) if words else None


def crossbar_path(spec: Spec, f: Any, m: Any) -> tuple[list[int], Outcome] | None:
    """Words of an AXI4 slave on crossbar F that master M reaches with no adapter between."""
    adapted = {a.port for a in spec.adapters}
    if f.template != "bag_axi_xbar" or not f.max_mst_trans:
        return None
    ports = {p.port for p in f.master_ports} | {p.port for p in f.slave_ports}
    if m.name not in ports or m.name in adapted or not m.id_width:
        return None
    words = private_words(spec, m, 0, f.max_mst_trans + 2, direct=True)
    exp = route(spec, m.name, words[0], False, False, {}) if words else None
    if exp is None or exp.slave not in ports or exp.slave in adapted:
        return None
    return words, exp


def reads_until_full(max_trans: int, order: list[int]) -> int:
    """How many reads, on the IDs of ORDER in that order, an AXI4 guard passes to a slave that
    holds R. Its axi_demux_simple gets MaxTrans + 1, so its ID counters are idx_width(MaxTrans
    + 1) bits, full at all ones, and a full counter stops every ID (D136, as D80); the read it
    stops waits on AR and holds back the rest.
    ADR-0004, "AXI guard demux per-ID counters"."""
    full = (1 << max_trans.bit_length()) - 1  # idx_width(N + 1) = clog2(N + 1) for N >= 1
    held: Counter[int] = Counter()
    for i in order:
        if full in held.values():
            break
        held[i] += 1
    return held.total()


def crossbar_reads_taken(max_trans: int, ids: list[int]) -> int:
    """How many of crossbar_path's reads (Max mst trans + 2 per ID, the IDs taking turns) reach
    a slave that holds R (reads_until_full)."""
    return reads_until_full(max_trans, [i for _ in range(max_trans + 2) for i in ids])


def narrow_apb_path(spec: Spec, m: Any, s: Any) -> tuple[int, Outcome] | None:
    """Word 0x40 of S, if AXI master M reaches this APB slave narrower than 32 bits, cleanly,
    through a bag_axi2apb."""
    if (
        m.protocol not in ("AXI4", "AXI4-Lite")
        or s.protocol not in ("APB3", "APB4")
        or s.data_width >= 32
    ):
        return None
    found = plain_word(spec, m, s)
    axi2apb = {b.name for b in spec.bridges if b.template == "bag_axi2apb"}
    if not found or not axi2apb & set(found[1].bridges) or splits_word_writes(spec, found[1]):
        return None
    # PSTRB tied to 0 on the way or on the slave: no write stores any byte, so the word checks
    # cannot hold (review of #235; bag check warns, PORTOPT-PSTRB-WORD).
    if any(_option(spec, p, "pstrb") == "tie-0" for p in (*found[1].bridges, s.name)):
        return None
    return found


def splits_word_writes(spec: Spec, exp: Outcome) -> bool:
    """Whether a word write that EXP routes becomes byte writes: a bag_axi2ahb fed by AXI4-Lite
    takes full-width beats, and one wider than the word is written with some strobes clear,
    which bag_axi2ahb_core turns into one AHB write per set strobe (seed 202611240029). Or a
    bus on the way, before the slave's own, is narrower than the slave's word: it splits the
    word into writes of its width, each reaching the slave on its own (seed 202611210018).
    (An AXI master's own fabric is 32 bits or wider, so only the buses behind bridges count.)"""
    fabrics = {f.name: f for f in spec.fabrics}
    downstream = {b.name: fabrics[b.downstream] for b in spec.bridges}
    if any(downstream[b].data_width < 8 * exp.word_bytes for b in exp.bridges[:-1]):
        return True
    return any(b.template == "bag_axi2ahb" and fabrics[b.upstream].protocol == "AXI4-Lite"
               and min(fabrics[b.upstream].data_width, fabrics[b.downstream].data_width) > 32
               for b in spec.bridges if b.name in exp.bridges)  # fmt: skip


def byte_write_lands(spec: Spec, s: Any, exp: Outcome) -> bool:
    """Whether a byte write that EXP routes onto APB slave S stores only that byte: S takes
    partial writes (an 8-bit slave's word is that byte; a wider one needs PSTRB), and the path
    keeps the strobes (no PSTRB tie, no APB3 bus wider than a byte on the way, even before an
    8-bit slave: seed 202611270035). That is stores_single_bytes."""
    return stores_single_bytes(spec, exp)


def pstrb_path(spec: Spec, m: Any, s: Any) -> tuple[int, Outcome] | None:
    """Word 0x40 of S, if AXI master M reaches this 32-bit APB4 slave cleanly, on a path that
    keeps the strobes (no PSTRB tie, no APB3 bus on the way: stores_single_bytes)."""
    if m.protocol not in ("AXI4", "AXI4-Lite") or s.protocol != "APB4" or s.data_width != 32:
        return None
    found = plain_word(spec, m, s)
    return found if found and stores_single_bytes(spec, found[1]) else None


# --------------------------------------------------------------------------------------- bursts


def burst_path(spec: Spec, m: Any, index: int) -> tuple[list[int], int | None]:
    """What the plain burst test sends for AXI4 master M, INDEX in spec.masters: 4 words it can
    write and read back (or none), and a probe address that misses on M's own fabric (or None)."""
    if m.protocol != "AXI4":
        return [], None
    miss = next((a for a in probes(spec) if a + 16 < 1 << m.addr_width and all(
        route(spec, m.name, a + 4 * k, w, False, {}).slave is None
        and not route(spec, m.name, a + 4 * k, w, False, {}).bridges
        for k in range(4) for w in (True, False))), None)  # fmt: skip
    return private_words(spec, m, index, 4), miss


def burst_addresses(addr: int, size: int, beats: int, burst: int) -> list[int]:
    """The address of each beat of an AXI burst (AMBA AXI A3.4.1), first beat as given."""
    step = 1 << size
    aligned = addr // step * step
    if burst == FIXED:
        return [addr] * beats
    if burst == INCR:
        return [addr, *(aligned + n * step for n in range(1, beats))]
    assert burst == WRAP and addr == aligned and beats in (2, 4, 8, 16), (addr, size, beats)
    span = step * beats
    block = addr // span * span
    return [block + (addr - block + n * step) % span for n in range(beats)]


def burst_bytes(addr: int, size: int, beats: int, burst: int, data: bytes) -> list[tuple[int, int]]:
    """(address, value) of every byte a burst of aligned beats writes, in order."""
    step = 1 << size
    assert len(data) == step * beats and addr % step == 0, (addr, size, beats, len(data))
    out = []
    for n, a in enumerate(burst_addresses(addr, size, beats, burst)):
        out += [(a + k, data[n * step + k]) for k in range(step)]
    return out


def check_burst_write(
    where: str, want: list[tuple[int, int]], written: list[tuple[int, int]]
) -> None:
    """Exactly these bytes stored, as many times as written: a FIXED burst repeats addresses."""
    assert sorted(written) == sorted(want), (
        f"{where}: stored {_bytes(written)}, wrote {_bytes(want)}"
    )


def burst_refused(spec: Spec, m: Any, exp: Outcome, burst: int, beats: int) -> bool:
    """Whether a converter on the way answers this AXI4 burst with SLVERR (hdl_bag.bursts, which
    bag check's WRAP warning uses too)."""
    return refusing_converter(spec, m.name, exp.bridges, exp.slave, burst, beats) is not None


def split_refused(cache: int, size: int, addr: int, beats: int, width: int) -> bool:
    """Whether PULP axi_to_axi_lite answers SLVERR (D104): its burst splitter refuses a
    non-modifiable transaction (AxCACHE[1] low) of AxLEN 1 to 16. SIZE bytes per beat at ADDR
    reach it through axi_dw_downsizer, which makes more beats of a transfer wider than WIDTH."""
    if cache & 0b10:
        return False
    ratio = (size + width - 1) // width
    align = (addr & (size - 1) & ~(width - 1)) // width
    return 2 <= beats * ratio - align <= 17


def refused_access(spec: Spec, m: Any, exp: Outcome, prot: int, nonsec: bool, addr: int,
                   size: int, beats: int = 1) -> bool:  # fmt: skip
    """Whether this access of BEATS beats of SIZE bytes is answered SLVERR on its way (D104), a
    miss too: a converter in front of the decode refuses it first (seed 202611240024)."""
    return any(split_refused(attributes(spec, m, prot, nonsec, exp.bridges[:k])[3],
                             min(size, most), addr, beats, width)
               for k, most, width in _splitters(spec, m.name, exp.bridges, exp.slave))  # fmt: skip


def reads_per_word(spec: Spec, m: Any, exp: Outcome, covered: int = 0) -> int:
    """How many times a read from M can reach one slave word: a bus on the way narrower than the
    slave splits it into transfers, and a wider bus behind makes each a full beat again, so a
    word is read once per transfer of that beat at or below it. The transfers are what the
    narrowest bus carries of the access (EXP.span: a Lite master's whole beat, say; not what
    an AXI4-Lite bus widens it to after) or a burst beat of COVERED bytes, where more than
    access_bytes(M) (generator seed 327; review of #210)."""
    fabrics = {f.name: f for f in spec.fabrics}
    bridges = {b.name: b for b in spec.bridges}
    fabric = next(f for f in spec.fabrics if any(p.port == m.name for p in f.master_ports))
    widths = [fabric.data_width, *(fabrics[bridges[b].downstream].data_width for b in exp.bridges)]
    # The slave word crosses the narrowest bus as this many transfers. So does the access, but
    # it comes back whole only as far as a wider bus behind the narrowest one widens it.
    narrow = min(widths)
    after = max(widths[widths.index(narrow) :])
    # And each AXI4-Lite re-widening on the way multiplies the reads of a beat (EXP.reads), even
    # one before the narrowest bus (seed 202611280008). It is not multiplied by a slave word
    # wider than the beat (a generator seed 206 upsizer reads it once per beat); revisit if a
    # seed reads such a word more often.
    return max(1, exp.word_bytes // (narrow // 8),
               min(max(access_bytes(m), exp.span, covered), after // 8) // (narrow // 8),
               exp.reads)  # fmt: skip


def burst_read_repeats(spec: Spec, m: Any, addr: int, size: int) -> int:
    """How many times a burst read from M at ADDR in beats of 2**SIZE bytes may read one slave
    word (axi4_burst_shapes_match_the_model): what a read's route counts (Outcome.reads is
    counted for reads only; review of #248), for a read of the burst's beat: a beat wider than
    the 32-bit word splits on narrower buses (seed 202611290004)."""
    exp = route(spec, m.name, addr, False, False, {}, length=1 << size)
    return reads_per_word(spec, m, exp, covered=1 << size)


def widest_on_path(spec: Spec, m: Any, exp: Outcome) -> int:
    """Bytes in the widest bus between M and its target: M's fabric, each bridge's downstream
    fabric, and the slave."""
    fabrics = {f.name: f for f in spec.fabrics}
    bridges = {b.name: b for b in spec.bridges}
    fabric = next(f for f in spec.fabrics if any(p.port == m.name for p in f.master_ports))
    widths = [fabric.data_width, *(fabrics[bridges[b].downstream].data_width for b in exp.bridges)]
    return max(max(widths) // 8, exp.word_bytes)


def burst_shapes(spec: Spec, m: Any, s: Any) -> list[tuple[str, int, int, int, int]]:
    """(name, address, burst, size, beats) of the bursts AXI4 master M can send to slave S,
    each beat reaching S cleanly: full-width INCR, FIXED and WRAP; narrow INCR (where the path
    stores a partial write as one); and an INCR that ends exactly on a 4 KB boundary. WRAP and FIXED stay full
    width because cocotbext-axi places lanes as if a burst only increments."""
    found = plain_word(spec, m, s) if m.protocol == "AXI4" else None
    if found is None:
        return []
    word = found[0]
    bus = m.data_width // 8
    full = bus.bit_length() - 1
    block = word // (4 * bus) * (4 * bus)
    shapes = [
        ("incr", word // bus * bus, INCR, full, 4),
        ("incr-long", word // bus * bus, INCR, full, 8),
        ("fixed", word // bus * bus, FIXED, full, 2),
        ("wrap", block + bus, WRAP, full, 4),
        ("4k-edge", (word | 0xFFF) + 1 - 4 * bus, INCR, full, 4),
    ]
    if stores_single_bytes(spec, found[1]):
        shapes += [(f"narrow-{1 << z}", word, INCR, z, 4) for z in range(full) if z <= 2]

    def clean(addr: int, size: int, beats: int, burst: int) -> bool:
        last = addr + (beats << size)
        if addr >> 12 != (last - 1) >> 12 or last > 1 << m.addr_width:
            return False
        for a in burst_addresses(addr, size, beats, burst):
            for write in (True, False):
                for b in range(a, a + (1 << size), 4):
                    o = route(spec, m.name, b, write, False, {})
                    if (
                        o.slave != s.name
                        or o.slave_error
                        or o.masked
                        or o.bridges != found[1].bridges
                    ):
                        return False
        return True

    return [x for x in shapes if clean(x[1], x[3], x[4], x[2])]


def region_edges(spec: Spec, m: Any) -> list[tuple[int, Outcome, Outcome]]:
    """(address, write outcome, read outcome) of the bytes at the edges of every Memory_Map
    region, for master M as a single-byte transfer, with no alias pin on: its first and last
    byte, and the bytes just before and just after it (a miss, or another region). Only AXI4
    and AHB-Lite masters, which can send a single byte at any address (AXI4-Lite and APB
    address whole words)."""
    if m.protocol not in ("AXI4", "AHB-Lite"):
        return []
    out = {}
    for r in spec.memory_map:
        for a in (r.base - 1, r.base, r.base + r.size - 1, r.base + r.size):
            if not 0 <= a < 1 << m.addr_width or a in out:
                continue
            w, rd = (
                route(spec, m.name, a, True, False, {}, length=1),
                route(spec, m.name, a, False, False, {}, length=1),
            )
            out[a] = (a, w, rd)
    return [out[a] for a in sorted(out)]


def stores_single_bytes(spec: Spec, exp: Outcome) -> bool:
    """Whether a single-byte write that EXP routes stores just that byte: the slave takes
    partial writes, no bridge on the way drives its APB fabric with PSTRB tied (a tie makes
    every write a whole word, as configured), and no APB3 bus wider than a byte is on the way
    (APB3 has no PSTRB)."""
    slave = next(s for s in spec.slaves if s.name == exp.slave)
    tied = any(_option(spec, b, "pstrb") in ("tie-0", "tie-default") for b in exp.bridges)
    fabrics = {f.name: f for f in spec.fabrics}
    downstream = {b.name: fabrics[b.downstream] for b in spec.bridges}
    apb3 = any(downstream[b].protocol == "APB3" and downstream[b].data_width > 8
               for b in exp.bridges)  # fmt: skip
    return takes_partial_writes(spec, slave) and not tied and not apb3


def writes_whole_words(spec: Spec, exp: Outcome) -> bool:
    """Whether a partial write that EXP routes stores the whole slave word, as configured: the
    slave has no strobes, or a bridge on the way has PSTRB tied."""
    return not stores_single_bytes(spec, exp)


def rewrites_words(spec: Spec, exp: Outcome) -> bool:
    """Whether EXP's write can store one slave word several times: bag_axi2ahb makes one AHB
    write per set strobe, and each of them stores the whole word on a slave with no strobes."""
    templates = {b.name: b.template for b in spec.bridges}
    through = any(templates[b] == "bag_axi2ahb" for b in exp.bridges)
    return through and writes_whole_words(spec, exp)


def takes_partial_writes(spec: Spec, slave: Any) -> bool:
    """False when a partial write onto SLAVE's word cannot be expressed: an APB slave wider
    than a byte with no PSTRB (APB3, or PSTRB tied)."""
    if slave.data_width == 8 or slave.protocol not in ("APB3", "APB4"):
        return True
    return slave.protocol == "APB4" and _option(spec, slave.name, "pstrb") not in (
        "tie-0",
        "tie-default",
    )


def plain_word(spec: Spec, master: Any, slave: Any) -> tuple[int, Outcome] | None:
    """Word 0x40 of SLAVE, and its route, if a secure write and read from MASTER reach it with
    no error, on a path where no converter can refuse them (D104)."""
    region = next((r for r in spec.memory_map if r.slave == slave.name), None)
    if region is None:
        return None
    word = region.base + 0x40
    if word >= 1 << master.addr_width:
        return None
    outs = [route(spec, master.name, word, w, False, {}) for w in (True, False)]
    ok = all(o.slave == slave.name and not (o.slave_error or o.masked or o.may_refuse)
             for o in outs)  # fmt: skip
    return (word, outs[0]) if ok else None


def split_error_word(spec: Spec, master: Any, slave: Any) -> tuple[int, Outcome] | None:
    """plain_word, if SLAVE is narrower than a word (so a word is split into beats) and can
    answer an error: a slave with PSLVERR tied never does."""
    if slave.data_width >= 32 or pslverr_tied(spec, slave.name):
        return None
    return plain_word(spec, master, slave)


def saw_access(spec: Spec, exp: Any, addr: int, write: bool) -> bool:
    """Whether a slave logging ADDR saw the access EXP expects. An access keeps its address,
    except a read that crossed AHB-Lite, which arrives at the start of the slave's word: a
    full-size AHB transfer must be aligned."""
    slave = next(s for s in spec.slaves if s.name == exp.slave)
    downstream = {b.name: b.downstream for b in spec.bridges} if exp.bridges else {}
    protocols = {f.name: f.protocol for f in spec.fabrics} if exp.bridges else {}
    crossed = {protocols[downstream[b]] for b in exp.bridges}
    if write or "AHB-Lite" not in {slave.protocol, *crossed}:
        return bool(addr == exp.address)
    return bool(addr // exp.word_bytes == exp.address // exp.word_bytes)


def access_bytes(master: Any) -> int:
    """The bytes one test access of MASTER carries: a 32-bit word, or all an 8-bit or 16-bit
    APB master can move in one transfer."""
    return min(4, int(master.data_width) // 8)


def check_write(where: str, exp: Outcome, data: bytes, written: list[tuple[int, int]],
                whole_word: bool = False, rewrites: bool = False) -> None:  # fmt: skip
    """The bytes the slave stored for a write of DATA at EXP.address: exactly those, each once.
    After an error a split access can have stored only part of it, but nothing else. A beat
    with no strobes stores nothing, so one a width converter adds is not visible here.

    With WHOLE_WORD the rest of each word written may be stored too (writes_whole_words), and
    with REWRITES a byte may be stored again, with the same value (rewrites_words).
    """
    want = {exp.address + k: b for k, b in enumerate(data)}
    got = dict(written)
    stores = set(written) if rewrites else written
    assert len(got) == len(stores), f"{where}: a byte written twice: {_bytes(written)}"
    if whole_word:
        words = {a // exp.word_bytes for a in want}
        outside = [(a, v) for a, v in got.items() if a // exp.word_bytes not in words]
        assert not outside, f"{where}: stored {_bytes(outside)}, outside the words written"
        got = {a: v for a, v in got.items() if a in want}
    if exp.partial and not exp.hits_error_word:
        # The transfers that missed stored nothing; the ones that reached it stored their
        # bytes (#216, review of #226).
        inside = {a: v for a, v in want.items() if a in exp.sure}
        assert inside.items() <= got.items() <= want.items(), (
            f"{where}: stored {_bytes(written)}, wrote {_bytes(want.items())}"
        )
    elif exp.hits_error_word:
        assert got.items() <= want.items(), (
            f"{where}: stored {_bytes(written)}, wrote {_bytes(want.items())}"
        )
    else:
        assert got == want, f"{where}: stored {_bytes(written)}, wrote {_bytes(want.items())}"


def check_split_write_error(where: str, address: int, data: bytes, step: int, failed: int,
                            written: list[tuple[int, int]]) -> None:  # fmt: skip
    """A write of DATA at ADDRESS, split into beats of STEP bytes, whose beat at FAILED answered
    with an error: every beat before it stored, it did not, and nothing else did. Beats after
    it may or may not have run."""
    want = {address + k: b for k, b in enumerate(data)}
    got = dict(written)
    assert len(got) == len(written), f"{where}: a byte written twice: {_bytes(written)}"
    assert got.items() <= want.items(), (
        f"{where}: stored {_bytes(written)}, wrote {_bytes(want.items())}"
    )
    before = {a: b for a, b in want.items() if a < failed}
    assert before.items() <= got.items(), f"{where}: beats before the error lost: {_bytes(written)}"
    assert not any(failed <= a < failed + step for a in got), (
        f"{where}: stored the failed beat: {_bytes(written)}"
    )


def check_read(where: str, exp: Outcome, length: int, touched: list[int],
               repeats: int = 1) -> None:  # fmt: skip
    """The beat addresses a read of LENGTH bytes at EXP.address made the slave take: all the
    words it asked for, no address twice (a read can have side effects), and nothing beyond
    what its beats can cover on the way (EXP.words). A wide slave behind a narrow fabric can
    take two addresses in one word, and one address up to REPEATS times (reads_per_word)."""
    word = exp.word_bytes
    seen = {a // word for a in touched}
    assert max(Counter(touched).values(), default=0) <= repeats, (
        f"{where}: read an address twice: {[hex(a) for a in touched]}"
    )
    need = {a // word for a in range(exp.address, exp.address + length)}
    if exp.partial:  # only the transfers before the first miss surely reach it (#216)
        need &= {a // word for a in exp.sure}
    assert need <= seen, f"{where}: read words {_words(seen, word)}, needs {_words(need, word)}"
    extra = seen - exp.words - need
    assert not extra, f"{where}: read words {_words(extra, word)}, beyond {_words(exp.words, word)}"


def _bytes(rows: Iterable[tuple[int, int]]) -> list[tuple[str, str]]:
    return [(hex(a), f"{v:02x}") for a, v in sorted(rows)]


def _words(words: Iterable[int], size: int) -> list[str]:
    return [hex(w * size) for w in sorted(words)]


# ------------------------------------------------------------ handshake-ordering targets


def _axi_names(rows: Any) -> set[str]:
    return {x.name for x in rows if x.protocol in AXI_FAMILY}


@dataclass(frozen=True)
class OrderingTarget:
    slave: str
    master: str
    base: int
    writes: bool
    reads: bool
    words: int  # the words from base the traffic uses, at most 12


def ordering_targets(spec: Spec) -> tuple[list[OrderingTarget], dict[str, tuple[str, ...]]]:
    """Traffic that reaches every AXI port, and the channels each must then have seen in every
    order. A slave whose regions are all read-only cannot see AW or W, nor one all write-only
    AR; a master that reaches nothing it can read back still has B or R. A port with no
    traffic possible at all is an error: the test must not silently check less. The test
    body and its applies predicate both plan from this (D138)."""
    slave_names = {s.name for s in spec.slaves}
    width = {m.name: m.addr_width for m in spec.masters}
    # Secure regions need a master that can say secure: not APB3, not PROT-tied (route knows).
    able = {m.name for m in spec.masters if m.protocol != "APB3"}

    def reach_at(master: str, base: int, slave: str, write: bool) -> int:
        """How many of the 12 words from BASE reach SLAVE cleanly, in a row: a region may be
        shorter than 12 words (seed 202612240003, 32 bytes)."""
        for k in range(12):
            if base + 4 * k >= 1 << width[master]:
                return k
            e = route(spec, master, base + 4 * k, write, False, {})
            # A tied-off error (masked) still loses the word: the model stores nothing there.
            if e.slave != slave or e.slave_error or e.hits_error_word or e.may_refuse:
                return k
        return 12

    def target_at(base: int, slave: str, master: str, need: int) -> OrderingTarget | None:
        w, r = reach_at(master, base, slave, True), reach_at(master, base, slave, False)
        writes, reads = w >= need, r >= need
        # Both directions use the same words, so a read checks the data written.
        words = min(n for n, ok in ((w, writes), (r, reads)) if ok) if writes or reads else 0
        return OrderingTarget(slave, master, base, writes, reads, words) if words else None

    def target(r: Any, master: str, need: int) -> OrderingTarget | None:
        if r.secure and master not in able:
            return None
        return target_at(r.base, r.slave, master, need)

    def slave_ways(s: str, need: int) -> list[OrderingTarget]:
        return [t for r in regions if r.slave == s for m in spec.masters
                if (t := target(r, m.name, need)) is not None]  # fmt: skip

    def probe_ways(s: str, need: int) -> list[OrderingTarget]:
        return [t for a in probes(spec) for m in spec.masters
                if (t := target_at(a, s, m.name, need)) is not None]  # fmt: skip

    def master_ways(name: str, need: int) -> list[OrderingTarget]:
        return [t for r in regions if (t := target(r, name, need)) is not None]

    def master_probe_ways(name: str, need: int) -> list[OrderingTarget]:
        return [t for a in probes(spec) for s in sorted(slave_names)
                if (t := target_at(a, s, name, need)) is not None]  # fmt: skip

    def fullest(
        port: str, *ways: Callable[[str, int], list[OrderingTarget]]
    ) -> list[OrderingTarget]:
        """Ways in with all 12 words if any of WAYS has them, else the ways with as many clean
        words in a row as there are (a short region, seed 202612240003)."""
        return next((t for need in (12, 1) for w in ways if (t := w(port, need))), [])

    def best(options: list[OrderingTarget]) -> OrderingTarget:
        """Both directions first, then the longest run (the first of equals, as before)."""
        return max(options, key=lambda t: (t.writes and t.reads, t.writes, t.reads, t.words))

    def partner(options: list[OrderingTarget], first: OrderingTarget) -> list[OrderingTarget]:
        other = [t for t in options if t.writes != first.writes]
        return [max(other, key=lambda t: t.words)] if other else []

    regions = sorted((r for r in spec.memory_map if r.slave in slave_names),
                     key=lambda r: (r.access != "RW", r.secure, r.base))  # fmt: skip

    def refused_at(master: str, a: int, slave: str | None = None) -> bool:
        """D104: a converter on the way refuses this master's words (to SLAVE, if given), so
        no traffic is possible. probes() includes every region base."""
        if a >= 1 << width[master]:
            return False
        outs = [route(spec, master, a, write, False, {}) for write in (True, False)]
        return any(e.may_refuse and slave in (None, e.slave) for e in outs)

    found: list[OrderingTarget] = []
    pairs = reachable(spec)
    # Slaves nothing reaches: bag check warns about these (D105).
    shut = set(_axi_names(spec.slaves)) - {s for _, s in pairs}
    for s in sorted(_axi_names(spec.slaves) - shut):
        # A default slave can be reached only by misses (seed 202611220042: its own region is
        # denied, D32): the route model's probe addresses come after its regions.
        # No secure guard there: route() already makes an APB3 or PROT-tied master's access
        # non-secure, so a probe into a secure-only region does not reach it.
        options = fullest(s, slave_ways, probe_ways)
        # Its region base refused, or a miss that reaches it (seed 202612260029, review of #267).
        bases = [r.base for r in regions if r.slave == s]
        if not options and any(refused_at(m.name, b) for b in bases for m in spec.masters):
            continue
        if not options and any(refused_at(m.name, a, s) for a in probes(spec)
                               for m in spec.masters):  # fmt: skip
            continue
        assert options, f"AXI slave {s}: no master reaches it, so no ordering can be checked"
        found.append(best(options))
        # A read-only and a write-only way in together cover all three of its channels.
        if not (found[-1].writes and found[-1].reads):
            found += partner(options, found[-1])
    # A master that reaches no slave has no B or R a model answers, as a slave nothing reaches
    # has no AW, W or AR (D105; shrunk seed 202611250042).
    # As for slaves, a master whose slave is its default slave may reach it only by misses,
    # and a converter may refuse those (seed 202612260029: Access_Rules deny its region, and
    # with AxCACHE tied to 0 a downsizer refuses every miss, D104).
    for name in sorted(_axi_names(spec.masters) & {m for m, _ in pairs}):
        options = fullest(name, master_ways, master_probe_ways)
        if not options and any(refused_at(name, a) for a in probes(spec)):
            continue
        assert options, f"AXI master {name}: it reaches no slave, so no ordering can be checked"
        if not any(t.master == name and t.writes and t.reads for t in found):
            found.append(best(options))
            if not (found[-1].writes and found[-1].reads):
                found += partner(options, found[-1])
    required: dict[str, tuple[str, ...]] = {}
    for s in _axi_names(spec.slaves):
        mine = [t for t in found if t.slave == s]
        required[s] = (*(("aw", "w") if any(t.writes for t in mine) else ()),
                       *(("ar",) if any(t.reads for t in mine) else ()))  # fmt: skip
    for m in _axi_names(spec.masters):
        mine = [t for t in found if t.master == m]
        required[m] = (*(("b",) if any(t.writes for t in mine) else ()),
                       *(("r",) if any(t.reads for t in mine) else ()))  # fmt: skip
    return found, required
