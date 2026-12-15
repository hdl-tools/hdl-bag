# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""The reference model: where an access from a master goes, written from the IR's spec
semantics alone, independent of the generator's tables (route), and which master reaches
which slave (reach).

bag check, the formal jobs and the generated tests all rely on it. A fact about the fabric
moves in here once something outside tests_gen needs it; facts only the generated tests use
stay in hdl_bag.tests_gen.route_model (D135).
"""

from hdl_bag.refmodel.reach import reachable, reaching, unreachable_slaves
from hdl_bag.refmodel.routing import (
    ERROR_WORD,
    TRAFFIC_HPROT,
    Outcome,
    aliased,
    attributes,
    cache_after_tie,
    cache_tie_refusals,
    decide,
    denied,
    error_words,
    fallback,
    pin_sets,
    probes,
    prot_tied,
    pslverr_tied,
    region_at,
    route,
    window,
)

__all__ = [
    "ERROR_WORD",
    "TRAFFIC_HPROT",
    "Outcome",
    "aliased",
    "attributes",
    "cache_after_tie",
    "cache_tie_refusals",
    "decide",
    "denied",
    "error_words",
    "fallback",
    "pin_sets",
    "probes",
    "prot_tied",
    "pslverr_tied",
    "reachable",
    "reaching",
    "region_at",
    "route",
    "unreachable_slaves",
    "window",
]
