# ADR-0006: External and user-supplied fabrics

Status: accepted

What BAG does and does not do for a fabric it did not generate, and how module prefixes are rewritten. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0006, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## Tests and formal are skipped for user-supplied fabrics

Applies to: `src/hdl_bag/gen/__init__.py` (the `opaque` handling for tests and formal in the generator)

Context: The generated tests drive the fabrics through the top, and formal proves the fabrics' behaviour. BAG does not know the behaviour of a user-supplied fabric.

Decision: A user-supplied (opaque) fabric gets neither generated tests nor formal jobs.

Rationale: D8.

## Single-pass prefix rewriting

Applies to: `src/hdl_bag/gen/prefix.py` (`_TOKEN`)

Context: The prefix rewrite renames units, macros and include paths in RTL text.

Decision: The pattern has one alternative per kind of token, so each token is classified once, by where it stands, and looked up in exactly one map: the path of an include in the header map, the operand of a define, ifdef, ifndef, elsif or undef and a macro reference in the macro map, a bare identifier in the unit map. Macros and identifiers are separate namespaces, so a macro and a unit of one spelling are each renamed once. Comments and strings come first so nothing inside them is touched.

Rationale: It is one pass on purpose: a second pass would see the first's output, and a unit named <prefix>_<other unit> would be prefixed twice.

## Known limits of prefix rewriting

Applies to: `src/hdl_bag/gen/prefix.py` (`_TOKEN`)

Context: Two known limits, neither present in the trees BAG vendors.

Decision: First, `\\\S+` skips an escaped identifier, but IEEE 1800-2017 5.6.1 says `\axi_cut<space>` is axi_cut, so a reference written that way is missed. Skipping is the safer of the two wrong answers. Second, token pasting (x``FOO) is skipped whole, so a macro or unit name built by pasting is never renamed.

Rationale: The packaged tree pastes 483 tokens on 210 lines, but only formal-argument names and fragments (__lhs``__lhs_sep``id), none of them a macro or unit name. A test asserts it.
