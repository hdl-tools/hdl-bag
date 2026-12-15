# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""Reachability: which master reaches which slave, by any access the reference model routes
(its probe addresses, both directions, both security states and every alias pin setting)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hdl_bag.refmodel.routing import pin_sets, probes, route

if TYPE_CHECKING:  # importing hdl_bag.ir imports the checks, which import this (D135)
    from hdl_bag.ir.model import Spec


def reaching(spec: Spec) -> dict[tuple[str, str], set[str]]:
    """The (master, slave) pairs where some access of the master reaches the slave, each with
    the kinds of access ("read", "write") that do."""
    out: dict[tuple[str, str], set[str]] = {}
    addrs = probes(spec)
    for m in spec.masters:
        for addr in (a for a in addrs if a < 1 << m.addr_width):
            for write in (False, True):
                for nonsec in (False, True):
                    for pins in pin_sets(spec):
                        slave = route(spec, m.name, addr, write, nonsec, pins).slave
                        if slave is not None:
                            out.setdefault((m.name, slave), set()).add("write" if write else "read")
    return out


def unreachable_slaves(spec: Spec) -> list[str]:
    """The slaves no access of any master reaches (D105): Access_Rules, region access and the
    bridges on the way together let nothing in. bag check warns about each (ACC-UNREACHABLE-SLAVE)
    and the generated tests leave them out."""
    reached = {s for _, s in reachable(spec)}
    return sorted(s.name for s in spec.slaves if s.name not in reached)


def reachable(spec: Spec) -> set[tuple[str, str]]:
    """The (master, slave) pairs where some access of the master reaches the slave."""
    return set(reaching(spec))
