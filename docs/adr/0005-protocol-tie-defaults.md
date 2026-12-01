# ADR-0005: Protocol tie defaults

Status: accepted

The values given to signals a port does not have, and the gating of APB responses. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0005, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## APB PREADY held high while PSEL is low

Applies to: `src/hdl_bag/formal_gen/__init__.py` (the fapb_slave connections in the checker instance)

Context: BAG's fabric holds PREADY high while PSEL is low, in reset too. The spec leaves PREADY undefined while PSEL is low. fapb_slave wants PREADY low in and just after reset, when PSEL is low.

Decision: The checker is connected to PREADY gated with PSEL, so it sees PREADY only with PSEL.

Rationale: D61 (owner decision).

## APB slave signals seen by fapb_master only where defined

Applies to: `src/hdl_bag/formal_gen/__init__.py` (the fapb_master connections in the checker instance)

Context: fapb_master assumes what the slave drives. The spec defines PREADY only while PSEL is high, and PSLVERR only in a completing access.

Decision: The checker sees just that part: PREADY gated with PSEL, and PSLVERR gated with a completing access. Outside it the slave stays free.

Rationale: This is what makes the fabric's own gating (D61) visible to the checkers on its master ports (formal review of #46).

## Tied security attributes fail closed

Applies to: `src/hdl_bag/protocols.py` (`TIE_NONSECURE`)

Context: A security attribute can be tied by tie-0 or tie-default.

Decision: A tied security attribute fails closed (non-secure), for tie-0 and tie-default. The value is ORed into the tie value of the signal.

Rationale: D28.

## HMASTLOCK is not forwarded to AHB-Lite slaves

Applies to: `src/hdl_bag/protocols.py` (`_AHB_SLAVE`)

Context: The AHB-Lite master signal list includes hmastlock.

Decision: The slave signal list leaves hmastlock out, so HMASTLOCK is not forwarded to slaves in v1.

Rationale: D26.

## HNONSEC carries the AHB security attribute

Applies to: `src/hdl_bag/protocols.py` (`_AHB_MASTER`)

Context: AHB-Lite HPROT has no secure bit.

Decision: hnonsec, the AMBA 5 AHB security signal, is part of the AHB-Lite signal list.

Rationale: D27.

## APB3 traffic is non-secure from the bus on

Applies to: `src/hdl_bag/tests_gen/route_model.py` (the bridge hop in the route model)

Context: An APB3 bus has no PPROT.

Decision: What crosses an APB3 bus is modelled as non-secure from there on.

Rationale: D28.
