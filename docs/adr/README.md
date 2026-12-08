# Architecture decision records

Decisions that used to be recorded as comments in the code. A comment of the form
`ADR-NNNN, "<entry title>"` in a source file points at the entry of that title in the file below.
It is written exactly so, on one line, with four digits, a comma and straight double quotes.

| ADR | Topic | Entries |
| --- | --- | --- |
| [0001](0001-access-and-address-map-semantics.md) | Access and address-map semantics | 11 |
| [0002](0002-adapter-chains-and-bridge-width-conversion.md) | Adapter chains and bridge width conversion | 6 |
| [0003](0003-axi-burst-and-converter-refusals.md) | AXI burst and converter refusals | 3 |
| [0004](0004-fabric-internals-guards-ids-and-arbitration.md) | Fabric internals: guards, IDs and arbitration | 4 |
| [0005](0005-protocol-tie-defaults.md) | Protocol tie defaults | 6 |
| [0006](0006-external-and-user-supplied-fabrics.md) | External and user-supplied fabrics | 3 |
| [0007](0007-formal-property-strategy.md) | Formal property strategy | 8 |
| [0008](0008-formal-bounds-and-depths.md) | Formal bounds and depths | 12 |
| [0009](0009-formal-covers-and-route-checks.md) | Formal covers and route checks | 8 |
| [0010](0010-generated-test-strategy.md) | Generated test strategy | 7 |
| [0011](0011-eda-timeouts-sharding-and-ci-sizing.md) | EDA timeouts, sharding and CI sizing | 13 |
| [0012](0012-tool-pinning-image-and-workarounds.md) | Tool pinning, the tools image and tool workarounds | 15 |

A new decision goes into the ADR of its topic as a new entry (or a new ADR for a new topic), with
the same fields: what it applies to, the context, the decision and the rationale.
`uv run python scripts/check_comments.py --repo` keeps the pointers in the code and the entries
and counts here in step: a malformed or stale pointer fails, an entry that no file cites fails,
and a row whose count differs from its file fails.
