# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""Memory_Map, bridge windows, Access_Rules, Address_Decode and secure regions."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from hdl_bag.checks.basics import extra_inputs
from hdl_bag.checks.context import Context
from hdl_bag.protocols import AXI_FAMILY, DATA_WIDTHS, MISS_RESPONSES, OPTIONAL_SIGNALS
from hdl_bag.reader.model import Row
from hdl_bag.reader.values import parse_hex
from hdl_bag.refmodel import unreachable_slaves

if TYPE_CHECKING:
    from hdl_bag.ir.model import Spec


@dataclass(frozen=True)
class Region:
    row: Row
    target: str
    name: str
    fabric: str
    base: int
    size: int
    access: str | None
    secure: bool | None

    @property
    def end(self) -> int:
        return self.base + self.size - 1

    def overlaps(self, base: int, end: int) -> bool:
        return self.base <= end and base <= self.end

    def span(self) -> str:
        return f"{_hex(self.base)}..{_hex(self.end)}"


def _hex(v: int) -> str:
    """0x4000_0000 style, at least 8 digits, grouped by 4."""
    h, parts = f"{v:08X}", list[str]()
    while h:
        parts.insert(0, h[-4:])
        h = h[:-4]
    return "0x" + "_".join(parts)


def _window_offset(ctx: Context, fabric: str, depth: int = 0) -> int:
    """Offset FABRIC decodes from: the window base of the nearest pass-through N bridge on
    its path (a pass-through Y bridge passes its upstream fabric's offset on); 0 for none.
    DEPTH stops a malformed bridge loop (TOPO-BRIDGE-CYCLE reports it)."""
    for row in ctx.raw.bridges:
        name = ctx.text(row["Bridge"])
        if not name or ctx.master_fabric.get(name) != fabric:
            continue
        if ctx.yes_no(row["Pass-through address"]) is False:
            base = ctx.hexval(row["Window base (hex)"])
            return base if isinstance(base, int) else 0
        upstream = ctx.slave_fabric.get(name)
        if upstream is not None and depth < len(ctx.raw.bridges):
            return _window_offset(ctx, upstream, depth + 1)
    return 0


def _addr_width(ctx: Context, fabric: str) -> int | None:
    row = ctx.fabric_row(fabric)
    width = ctx.integer(row["Addr width (bits)"], minimum=1) if row else None
    return width if isinstance(width, int) else None


def _wrap_hit(
    ctx: Context, regions: list[Region], down: str, lo: int, span: int, view: int, room: int
) -> tuple[int, str] | None:
    """D146: the first address of LO..LO+SPAN that the fabric DOWN cannot hold (it holds
    VIEW..VIEW+ROOM) but that, kept to its low bits, lands on one of DOWN's regions or alias
    windows, with what it lands on; None if no such miss can reach anything. Addresses the
    upstream fabric decodes count too: an access its region denies (Access_Rules) goes to
    the default slave as well, at its own address (refmodel fallback, D32)."""
    targets = [
        (r.base - view, r.end - view, f"{r.target} {r.name}") for r in regions if r.fabric == down
    ]
    for row in ctx.raw.address_decode:
        owner = ctx.text(row["Master"], required=False)
        if owner is None or ctx.master_fabric.get(owner) != down:
            continue
        try:
            base, size = (parse_hex(row[k].value) for k in ("Alias base (hex)", "Alias size (hex)"))
        except ValueError:
            continue  # no alias, or a bad one its own rules report
        targets.append(
            (base - view, base + size - 1 - view, f"the alias of {owner} at {_hex(base)}")
        )
    outside = [(lo, min(view, lo + span)), (max(view + room, lo), lo + span)]
    for a, b in outside:
        if a >= b:
            continue
        x = (a - view) % room  # where A lands; the rest follows on, wrapping at ROOM
        for t0, t1, what in targets:
            s = a if t0 <= x <= t1 else a + (t0 - x) % room
            if s < b:
                return s, what
    return None


def _mixed(ctx: Context, fabric: str) -> bool:
    """FABRIC's masters see different translations (DEC-MIXED-TRANSLATION reports it), so
    no one window offset applies."""
    views = {_bridge_view(ctx, m) if ctx.kinds.get(m) == "bridge" else 0
             for m in ctx.fabric_masters.get(fabric, [])}  # fmt: skip
    return len(views) > 1


def _bridge_view(ctx: Context, bridge: str, depth: int = 0) -> int:
    """The offset the addresses BRIDGE sends downstream are relative to: its window base for
    pass-through N, else whatever its upstream fabric decodes (0: system addresses)."""
    for row in ctx.raw.bridges:
        if ctx.text(row["Bridge"]) != bridge:
            continue
        if ctx.yes_no(row["Pass-through address"], required=False) is False:
            base = ctx.hexval(row["Window base (hex)"], required=False)
            return base if isinstance(base, int) else 0
        upstream = ctx.slave_fabric.get(bridge)
        if upstream is not None and depth < len(ctx.raw.bridges):
            return _window_offset(ctx, upstream, depth + 1)
    return 0


def check_mixed_translation(ctx: Context) -> None:
    """Every master of a fabric must send addresses relative to the same base, because one
    decoder serves them all: a pass-through N bridge beside a direct master (or beside a
    bridge with another window) cannot share a fabric. bag generate refuses the same
    (gen/decode.py fabric_offset); this says so at bag check, as every refusal should."""
    for row in ctx.raw.fabrics:
        fabric = ctx.text(row["Fabric"])
        masters = ctx.fabric_masters.get(fabric or "", [])
        views = {m: _bridge_view(ctx, m) if ctx.kinds.get(m) == "bridge" else 0 for m in masters}
        if len(set(views.values())) < 2:
            continue
        seen = "; ".join(f"{m}: {f'offsets from {_hex(v)}' if v else 'system addresses'}"
                         for m, v in views.items())  # fmt: skip
        ctx.report("DEC-MIXED-TRANSLATION", row["Fabric"],
                   f"the masters of {fabric} see different addresses ({seen}), but one decoder serves them all: give them separate fabrics, or set Pass-through address to Y on the bridges")  # fmt: skip


def _pow2(v: int) -> bool:
    return v > 0 and v & (v - 1) == 0


def check_memory_map(ctx: Context) -> list[Region]:
    regions: list[Region] = []
    names: dict[tuple[str, str], int] = {}
    blocks: dict[str, Region] = {}  # D29: a slave's first region
    for row in ctx.raw.memory_map:
        target = ctx.text(row["Slave / bridge"], required=True)
        rname = ctx.name(row["Region"])
        base = ctx.hexval(row["Base (hex)"])
        size = ctx.hexval(row["Size (hex)"])
        access = ctx.enum(row["Access"], ["RW", "RO", "WO"])
        secure = ctx.yes_no(row["Secure only"])
        ctx.text(row["Notes"])
        if target is None:
            continue
        if ctx.kinds.get(target) not in ("slave", "bridge"):
            ctx.report(
                "MM-UNKNOWN-SLAVE",
                row["Slave / bridge"],
                f"{target} is not defined on Slaves or Bridges",
            )
            continue
        fabric = ctx.slave_fabric.get(target)
        if fabric is None:
            ctx.report(
                "MM-NOT-CONNECTED",
                row["Slave / bridge"],
                f"{target} has no Topology link as a Destination",
            )
            continue
        if rname is not None:
            if (target, rname) in names:
                ctx.report(
                    "NAME-UNIQUE",
                    row["Region"],
                    f"region {rname} of {target} repeats row {names[target, rname]}",
                )
            else:
                names[target, rname] = row.row
        if base is None or size is None or rname is None:
            continue
        if not _pow2(size):
            ctx.report(
                "MM-SIZE-NOT-POW2", row["Size (hex)"], f"size {_hex(size)} is not a power of 2"
            )
            continue
        if base % size:
            ctx.report(
                "MM-MISALIGNED",
                row["Base (hex)"],
                f"base {_hex(base)} is not aligned to size {_hex(size)}",
            )
            continue
        r = Region(row, target, rname, fabric, base, size, access, secure)
        frow = ctx.fabric_row(fabric)
        f_addr = ctx.integer(frow["Addr width (bits)"], minimum=1) if frow else None
        # A fabric behind a pass-through N bridge decodes offsets from the window base.
        offset = _window_offset(ctx, fabric)
        if isinstance(f_addr, int) and (r.base < offset or r.end - offset >= 1 << f_addr):
            seen = f" (offsets from {_hex(offset)})" if offset else ""
            ctx.report("MM-ADDR-RANGE", row["Base (hex)"],
                       f"{target} {r.span()} exceeds the {f_addr}-bit address space of {fabric}{seen}")  # fmt: skip
            continue
        # D141: the fabric matches offsets by base and mask, so each must be size-aligned too.
        # An alias needs no rule of its own: its target lies in a region at least its size.
        # Moving the region cannot help: its base is size-aligned, so only the window's
        # alignment (OFF's lowest set bit) counts. Reported, not dropped, so the bridge
        # window that holds it still reaches it (review of #269).
        off = base - offset
        if off % size and not _mixed(ctx, fabric):
            ctx.report("MM-WINDOW-ALIGN", row["Base (hex)"],
                       f"{target} {r.span()} is at offset {_hex(off)} from the window base {_hex(offset)} that {fabric} decodes from, which is not aligned to its size {_hex(size)}: the fabric decodes by base and mask, so it would miss addresses in the region. Align the window base of the Pass-through N bridge to {_hex(size)}, or make the region at most {_hex(off & -off)}")  # fmt: skip
        if ctx.kinds[target] == "slave":
            s_addr = ctx.integer(ctx.defs[target]["Addr width (bits)"], minimum=1)
            if isinstance(s_addr, int) and size > 1 << s_addr:
                ctx.report("MM-ADDR-RANGE", row["Size (hex)"],
                           f"size {_hex(size)} exceeds the {s_addr}-bit address space of {target}")  # fmt: skip
                continue
            # ADR-0001, "Narrow slave regions in one aligned block".
            first = blocks.get(target)
            if (
                isinstance(s_addr, int)
                and isinstance(f_addr, int)
                and s_addr < f_addr
                and first is not None
                and first.base >> s_addr != base >> s_addr
            ):
                lo = first.base >> s_addr << s_addr
                ctx.report("MM-SLAVE-ALIGN", row["Base (hex)"],
                           f"{target} {r.span()} is outside the {s_addr}-bit block "
                           f"{_hex(lo)}..{_hex(lo + (1 << s_addr) - 1)} of its region "
                           f"{first.name} ({first.row.where})")  # fmt: skip
                continue
            blocks.setdefault(target, r)
        clash = next((o for o in regions if o.fabric == fabric and o.overlaps(r.base, r.end)), None)
        if clash:
            ctx.report("MM-OVERLAP", row["Base (hex)"],
                       f"{target} {r.span()} overlaps {clash.target} ({clash.row.where}) on {fabric}")  # fmt: skip
            continue
        if size < 4096 and ctx.fabric_protocol(fabric) in AXI_FAMILY:
            ctx.report("MM-SMALL-AXI", row["Size (hex)"],
                       f"{target} region {rname} is smaller than 4 KB on AXI fabric {fabric}")  # fmt: skip
        # ADR-0001, "AHB regions of at least 1 KB".
        if size < 1024 and ctx.fabric_protocol(fabric) == "AHB-Lite":
            ctx.report("MM-SMALL-AHB", row["Size (hex)"],
                       f"{target} region {rname} is smaller than 1 KB on AHB-Lite fabric {fabric}: an AHB burst may run on into the next region")  # fmt: skip
        # ADR-0001, "Region smaller than the slave data word".
        if ctx.kinds[target] == "slave":
            sdef = ctx.defs[target]
            word = ctx.integer(sdef["Data width (bits)"], minimum=1)
            proto = ctx.protocol(sdef["Protocol"])
            legal = isinstance(word, int) and proto is not None and word in DATA_WIDTHS[proto]
            if legal and isinstance(word, int) and size < word // 8:
                ctx.report("MM-REGION-WORD", row["Size (hex)"],
                           f"{target} region {rname} ({_hex(size)}) is smaller than its {word}-bit data word: every word access to it spills past the region. Make it at least {_hex(word // 8)}")  # fmt: skip
        regions.append(r)

    listed = {r["Slave / bridge"].value for r in ctx.raw.memory_map}
    for row in ctx.raw.slaves:
        name = ctx.text(row["Slave"])
        if name and ctx.defs.get(name) is row and name in ctx.slave_fabric and name not in listed:
            ctx.report(
                "MM-PATH-NO-REGION", row["Slave"], f"slave {name} has no region in Memory_Map"
            )
    return regions


def check_bridge_windows(ctx: Context, regions: list[Region]) -> None:
    for row in ctx.raw.bridges:
        name = ctx.text(row["Bridge"])
        base = ctx.hexval(row["Window base (hex)"])
        if not name or ctx.defs.get(name) is not row or name not in ctx.slave_fabric:
            continue
        own = [r for r in regions if r.target == name]
        listed = [r for r in ctx.raw.memory_map if r["Slave / bridge"].value == name]
        if not listed:
            ctx.report(
                "BRIDGE-WINDOW-BASE",
                row["Window base (hex)"],
                f"bridge {name} has no region (window) in Memory_Map",
            )
            continue
        if base is not None and own and base != min(r.base for r in own):
            ctx.report("BRIDGE-WINDOW-BASE", row["Window base (hex)"],
                       f"Window base {_hex(base)} differs from {name}'s lowest region "
                       f"{_hex(min(r.base for r in own))}")  # fmt: skip
        down = ctx.master_fabric.get(name)
        if down is None:
            continue
        # ADR-0001, "Bridge window limited to the downstream address space".
        drow = ctx.fabric_row(down)
        d_addr = ctx.integer(drow["Addr width (bits)"], minimum=1) if drow else None
        view = _bridge_view(ctx, name)
        for r in own:
            if isinstance(d_addr, int) and r.end - view >= 1 << d_addr:
                seen = f" (offsets from {_hex(view)})" if view else ""
                ctx.report("BRIDGE-WINDOW-RANGE", r.row["Size (hex)"],
                           f"{name} window {r.span()} exceeds the {d_addr}-bit address space of {down}{seen}: accesses above it would reach its low addresses again. Make the window smaller or {down}'s address wider")  # fmt: skip
        for r in own:
            if not any(o.fabric == down and o.overlaps(r.base, r.end) for o in regions):
                ctx.report("BRIDGE-WINDOW-EMPTY", r.row["Base (hex)"],
                           f"{name} window {r.span()} reaches no region on {down}")  # fmt: skip


def access_rules(ctx: Context) -> dict[tuple[str, str], str]:
    """(master end, slave end) -> RO | WO | - for valid rules (after check_access_rules)."""
    out: dict[tuple[str, str], str] = {}
    for row in ctx.raw.access_rules:
        m, s = ctx.text(row["Master"]), ctx.text(row["Slave / bridge"])
        a = ctx.enum(row["Access"], ["RO", "WO", "-"])
        if m and s and a and (m, s) not in out and ctx.master_fabric.get(m) is not None \
                and ctx.master_fabric.get(m) == ctx.slave_fabric.get(s):  # fmt: skip
            out[m, s] = a
    return out


def check_access_rules(ctx: Context) -> None:
    seen: dict[tuple[str, str], int] = {}
    for row in ctx.raw.access_rules:
        m = ctx.text(row["Master"], required=True)
        s = ctx.text(row["Slave / bridge"], required=True)
        ctx.enum(row["Access"], ["RO", "WO", "-"])
        ctx.text(row["Notes"])
        if m is None or s is None:
            continue
        mf, sf = ctx.master_fabric.get(m), ctx.slave_fabric.get(s)
        bad = [n for n, f in ((m, mf), (s, sf)) if f is None]
        if bad:
            for n in bad:
                ctx.report(
                    "ACC-UNKNOWN-NAME",
                    row,
                    f"{n} is not a connected {'master' if n == m else 'slave'} or bridge",
                )
            continue
        if mf != sf:
            ctx.report("ACC-NOT-SAME-FABRIC", row, f"{m} is on {mf} but {s} is on {sf}")
            continue
        if (m, s) in seen:
            ctx.report("ACC-DUPLICATE", row, f"rule {m} -> {s} repeats row {seen[m, s]}")
            continue
        seen[m, s] = row.row

    rules = access_rules(ctx)
    # D138: misses reach a default slave whatever Access_Rules say (D32), so whether one does is
    # check_unreachable_slaves' call, on the routes.
    defaults = {str(r["Default slave"].value) for r in ctx.raw.address_decode
                if str(r["Miss response"].value) == "default-slave"}  # fmt: skip
    for link in ctx.links:
        if link.side != "slave" or link.end in defaults:
            continue
        masters = ctx.fabric_masters.get(link.fabric, [])
        if masters and all(rules.get((m, link.end)) == "-" for m in masters):
            ctx.report(
                "ACC-UNREACHABLE-SLAVE",
                link.row,
                f"no master on {link.fabric} can reach {link.end}",
            )


def check_unreachable_slaves(ctx: Context, spec: "Spec") -> None:
    """A slave no master can reach once Access_Rules, region access (RO, WO) and the bridges on
    the way are combined (D105), beyond the fabric-level case check_access_rules reports."""

    # Already told: the fabric-level case, and a slave with no region (MM-PATH-NO-REGION).
    told = {f.message.rsplit(" can reach ", 1)[-1].split(" (")[0] for f in ctx.findings
            if f.rule == "ACC-UNREACHABLE-SLAVE"}  # fmt: skip
    rows = {link.end: link.row for link in ctx.links if link.side == "slave"}
    mapped = {r.slave for r in spec.memory_map}
    for slave in unreachable_slaves(spec):
        if slave not in told and slave in mapped:
            ctx.report("ACC-UNREACHABLE-SLAVE", rows[slave],
                       f"no master can reach {slave}: no read or write gets in. Check the "
                       "Access_Rules and region access (RO, WO, secure only) on the way to it, "
                       "the bridges, and the masters' address widths")  # fmt: skip


def check_address_decode(ctx: Context, regions: list[Region]) -> None:
    inputs = set(extra_inputs(ctx))
    seen: dict[str, int] = {}
    for row in ctx.raw.address_decode:
        m = ctx.text(row["Master"], required=True)
        miss = ctx.enum(
            row["Miss response"], ["DECERR", "SLVERR", "HRESP_ERROR", "PSLVERR", "default-slave"]
        )
        default = ctx.text(row["Default slave"])
        alias = {
            k: row[k]
            for k in ("Alias base (hex)", "Alias size (hex)", "Alias maps to (hex)", "Alias enable")
        }
        has_alias = any(c.value is not None for c in alias.values())
        a_base = ctx.hexval(alias["Alias base (hex)"], required=has_alias)
        a_size = ctx.hexval(alias["Alias size (hex)"], required=has_alias)
        a_to = ctx.hexval(alias["Alias maps to (hex)"], required=has_alias)
        a_en = ctx.text(alias["Alias enable"], required=has_alias)
        ctx.text(row["Notes"])
        if m is None:
            continue
        fabric = ctx.master_fabric.get(m)
        if fabric is None:
            ctx.report(
                "DEC-UNKNOWN-MASTER", row["Master"], f"{m} is not a connected master or bridge"
            )
            continue
        if m in seen:
            ctx.report("DEC-DUPLICATE", row["Master"], f"{m} already has a row ({seen[m]})")
            continue
        seen[m] = row.row
        proto = ctx.fabric_protocol(fabric)
        if miss and proto and miss not in MISS_RESPONSES[proto]:
            ctx.report("DEC-MISS-RESP", row["Miss response"],
                       f"{miss} does not suit {proto} fabric {fabric} "
                       f"({', '.join(sorted(MISS_RESPONSES[proto]))})")  # fmt: skip
        if miss == "default-slave":
            if default is None:
                ctx.report(
                    "DEC-DEFAULT-SLAVE",
                    row["Default slave"],
                    "Miss response default-slave needs a Default slave",
                )
            elif ctx.slave_fabric.get(default) != fabric:
                ctx.report(
                    "DEC-DEFAULT-SLAVE",
                    row["Default slave"],
                    f"default slave {default} is not a slave on {fabric}",
                )
            elif ctx.kinds.get(default) == "bridge" and (down := ctx.master_fabric.get(default)):
                # D145/D146: every miss goes through the bridge, which keeps only the low
                # address bits of the fabric below (after its window base, for N).
                up_w, down_w = (_addr_width(ctx, f) for f in (fabric, down))
                lo, view = _window_offset(ctx, fabric), _bridge_view(ctx, default)
                if (
                    up_w
                    and down_w
                    and (wrap := _wrap_hit(ctx, regions, down, lo, 1 << up_w, view, 1 << down_w))
                ):
                    ctx.report("DEC-DEFAULT-BRIDGE", row["Default slave"],
                               f"default slave {default} carries misses on {fabric} ({_hex(lo)}..{_hex(lo + (1 << up_w) - 1)}) to {down}, which holds {_hex(view)}..{_hex(view + (1 << down_w) - 1)}: the bridge keeps only the low address bits, so a miss at {_hex(wrap[0])} would reach {wrap[1]} instead of an error. Make a slave the default slave of {m}, or widen {down}'s address")  # fmt: skip
        elif default is not None and miss is not None:
            ctx.report(
                "DEC-DEFAULT-SLAVE",
                row["Default slave"],
                f"Default slave is only used with default-slave, not {miss}",
            )

        if not has_alias or a_base is None or a_size is None or a_to is None or a_en is None:
            continue
        if not _pow2(a_size) or a_base % a_size or a_to % a_size:
            ctx.report("DEC-ALIAS-SIZE", alias["Alias size (hex)"],
                       f"alias size {_hex(a_size)} must be a power of 2 with base and target aligned to it")  # fmt: skip
            continue
        end = a_base + a_size - 1
        # D144 (D143): the fabric decodes offsets from the window base, so an alias below it
        # has no encoding; a default-slave bridge still carries misses there.
        offset = _window_offset(ctx, fabric)
        frow = ctx.fabric_row(fabric)
        f_addr = ctx.integer(frow["Addr width (bits)"], minimum=1) if frow else None
        if a_base < offset and not _mixed(ctx, fabric):
            ctx.report("DEC-ALIAS-WINDOW", alias["Alias base (hex)"],
                       f"alias {_hex(a_base)}..{_hex(end)} is below the window base {_hex(offset)} that {fabric} decodes from: the fabric sees addresses as offsets from it, so the alias cannot be decoded and an access to it (a miss sent through a bridge that is a default slave) would get an error, or the default slave of {fabric}, instead. Move the alias to or above {_hex(offset)}")  # fmt: skip
        # As a region's (MM-ADDR-RANGE): past the address width, bag generate refused it (D98).
        elif isinstance(f_addr, int) and end - offset >= 1 << f_addr and not _mixed(ctx, fabric):
            where = f" (offsets from {_hex(offset)})" if offset else ""
            ctx.report("DEC-ALIAS-WINDOW", alias["Alias base (hex)"],
                       f"alias {_hex(a_base)}..{_hex(end)} exceeds the {f_addr}-bit address space of {fabric}{where}, so bag generate could not encode it. Move the alias below {_hex(offset + (1 << f_addr))}")  # fmt: skip
        # D139 (nightly seed 202612290023): the fabric translates a burst's start only, so a
        # burst that runs on past an alias that moves its 4 KB page offset can cross 4 KB.
        if proto in AXI_FAMILY and (a_base - a_to) % 4096:
            ctx.report("DEC-ALIAS-PAGE", alias["Alias maps to (hex)"],
                       f"alias {_hex(a_base)}..{_hex(end)} maps to {_hex(a_to)}, another offset in its 4 KB page, on AXI fabric {fabric}: a burst that runs on past the alias would cross 4 KB once translated. Make the alias at least 4 KB, or give its base and target the same offset in a 4 KB page")  # fmt: skip
        if a_size < 1024 and proto == "AHB-Lite":  # as for a region (review of #223)
            ctx.report("MM-SMALL-AHB", alias["Alias size (hex)"],
                       f"alias {_hex(a_base)}..{_hex(end)} is smaller than 1 KB on AHB-Lite fabric {fabric}: an AHB burst may run on into the next region")  # fmt: skip
        if hit := next(
            (r for r in regions if r.fabric == fabric and r.overlaps(a_base, end)), None
        ):
            ctx.report("DEC-ALIAS-OVERLAP", alias["Alias base (hex)"],
                       f"alias {_hex(a_base)}..{_hex(end)} overlaps {hit.target} {hit.name} on {fabric}")  # fmt: skip
        t_end = a_to + a_size - 1
        if not any(r.fabric == fabric and r.base <= a_to and t_end <= r.end for r in regions):
            ctx.report("DEC-ALIAS-TARGET", alias["Alias maps to (hex)"],
                       f"alias target {_hex(a_to)}..{_hex(t_end)} is not inside one region on {fabric}")  # fmt: skip
        if a_en != "always" and a_en not in inputs:
            ctx.report("DEC-ALIAS-ENABLE", alias["Alias enable"],
                       f"Alias enable {a_en!r} is neither 'always' nor a Wrapper > Extra top-level input")  # fmt: skip

    listed = {r["Master"].value for r in ctx.raw.address_decode}
    for link in ctx.links:
        if link.side == "master" and link.end not in listed:
            ctx.report(
                "DEC-MISSING-ROW",
                "Address_Decode",
                f"master port {link.end} on {link.fabric} has no row",
            )


def _prot_tied(ctx: Context, port: str) -> bool:
    protocol = ctx.port_protocol(port, "master")
    if protocol is not None and protocol not in OPTIONAL_SIGNALS["PROT"]:
        return True  # the port cannot express secure / non-secure (D21)
    for row in ctx.raw.port_options:
        if row["Port"].value == port:
            v = ctx.enum(row["PROT"], ("drive", "tie-0", "tie-default", "n/a"), required=False)
            return v in ("tie-0", "tie-default", "n/a")
    return False


def check_secure_prot(ctx: Context, regions: list[Region]) -> None:
    """A Secure-only region must not be reachable from a port whose PROT is tied (D6, D21)."""
    rules = access_rules(ctx)
    windows = {
        b: [r for r in regions if r.target == b] for b in ctx.kinds if ctx.kinds[b] == "bridge"
    }
    for region in regions:
        if not region.secure:
            continue
        tied: set[str] = set()
        # (fabric, target on that fabric, addresses that must be reachable)
        todo = [(region.fabric, region.target)]
        visited: set[tuple[str, str]] = set()
        while todo:
            fabric, target = todo.pop()
            if (fabric, target) in visited:
                continue
            visited.add((fabric, target))
            for m in ctx.fabric_masters.get(fabric, []):
                if rules.get((m, target)) == "-":
                    continue
                if _prot_tied(ctx, m):
                    tied.add(m)
                    continue
                if ctx.kinds.get(m) == "bridge":
                    up = ctx.slave_fabric.get(m)
                    if up and any(w.overlaps(region.base, region.end) for w in windows.get(m, [])):
                        todo.append((up, m))
        for port in sorted(tied):
            ctx.report("SEC-PROT-TIED", region.row["Secure only"],
                       f"secure-only {region.target} {region.name} is reachable from {port}, whose PROT is tied")  # fmt: skip
