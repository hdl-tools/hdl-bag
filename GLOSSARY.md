# Glossary

Domain terms the code, the reviews and the decision records use. Architecture reviews name
modules after these; a new term goes here when it first names something in the code.

**Reference model**: what an access from a master does, worked out from the IR's spec
semantics alone and independent of the generator's tables: which slave it reaches, at which
address, with which attributes, and which response comes back. It lives in `hdl_bag.refmodel`
and is the oracle that `bag check`, the formal jobs and the generated tests share. A fact about
the fabric moves into it once something outside `tests_gen` needs it (D135); facts only the
generated tests use stay in `hdl_bag.tests_gen.route_model`.

**Spec check**: a `bag check` rule that runs on the resolved spec, after every row-level check
has passed: boundary names, CDC resets, WRAP and split refusals, PSTRB ties and unreachable
slaves. `run_checks` resolves the spec once and hands it to each (D135).
