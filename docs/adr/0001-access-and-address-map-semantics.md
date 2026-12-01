# ADR-0001: Access and address-map semantics

Status: accepted

How the checks, the reader and the fabric treat denied accesses, the address map, small regions and workbook paths. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0001, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## File header confined to the workbook folder

Applies to: `src/hdl_bag/checks/basics.py` (the WRAP-FILE-HEADER check in the wrapper checks)

Context: The text of the File header file goes into every output.

Decision: The header file must come from the workbook's folder or below it, as the manual says. The check uses `resolve()`, which also catches an absolute path on every platform.

Rationale: D123.

## Bridge window limited to the downstream address space

Applies to: `src/hdl_bag/checks/memory.py` (`check_bridge_windows`, rule BRIDGE-WINDOW-RANGE)

Context: A bridge drives the low address bits of its downstream fabric.

Decision: A bridge window must not be wider than the address space of its downstream fabric.

Rationale: D129. A window wider than that space aliases its upper part onto the lower one.

## Region smaller than the slave data word

Applies to: `src/hdl_bag/checks/memory.py` (the memory-map region check, rule MM-REGION-WORD)

Context: A region can be smaller than the data word of its slave.

Decision: A region smaller than its slave's data word is reported. Only slaves are checked, because a bridge has no data width of its own. An illegal data width is left to WIDTH-DATA alone.

Rationale: D115. A word access to such a region always spills past the region. Seed 202611240034's shrink left a 1-byte region. The WIDTH-DATA ownership of illegal widths is D23.

## AHB regions of at least 1 KB

Applies to: `src/hdl_bag/checks/memory.py` (the memory-map region check, rule MM-SMALL-AHB)

Context: AHB bursts stop only at 1 KB boundaries.

Decision: A region on an AHB-Lite fabric smaller than 1 KB is reported. A region is aligned to its size, so a region of 1 KB or more is also 1 KB aligned.

Rationale: A smaller region lets a burst run on into the next target, which then sees SEQ with no NONSEQ (seed 202611260046).

## Narrow slave regions in one aligned block

Applies to: `src/hdl_bag/checks/memory.py` (the memory-map region check, rule MM-SLAVE-ALIGN)

Context: A slave whose address width is narrower than its fabric's sees only the low address bits.

Decision: All regions of such a slave must lie in one block of size 2^width, aligned to it.

Rationale: D29. Otherwise two of its regions would look the same to the slave.

## Guard error response for misses and default-slave denials

Applies to: `src/hdl_bag/formal_gen/decode.py` (`_RESP`)

Context: The formal decode harness needs the error a master's guard answers, as the generated tests expect it.

Decision: A miss with no default slave answers DECERR unless SLVERR is chosen. A default-slave master's own denials answer DECERR.

Rationale: D32.

## Reader catches every error from opening a workbook

Applies to: `src/hdl_bag/reader/workbook.py` (`read_workbook`)

Context: A spec is an .xlsx file, and anything else reaches openpyxl, which raises whatever its layers raise: BadZipFile, InvalidFileException, KeyError, IndexError, zlib.error, its own catch-all ValueError, and lxml's XMLSyntaxError when the user's environment has lxml, which this project's lock never does.

Decision: The reader catches every exception from opening the workbook and raises a ReaderError. Only `read_bytes` and `load_workbook` are inside the try, so no hdl-bag code can be masked, and `from exc` keeps the cause for a debugger.

Rationale: Listing the exceptions was tried and four more were found at once. "The CLI never shows a raw traceback" is absolute, so the catch is too.

## A denied access never reaches the slave that denied it

Applies to: `src/hdl_bag/rtl/inhouse/bag_addr_decode.sv` (default-slave selection in the combinational decode)

Context: A master routed to its default slave can hit a slave that denies the access (`deny && hit[s]`).

Decision: Such an access is not passed to that slave; the decoder answers with an error (`err_o`) instead (D32).

Rationale: A denial never reaches the slave that denied it (D32).

## Workbook file paths are confined to the workbook's folder

Applies to: `tests/checks/test_checks.py` (the `WRAP-FILE-HEADER-outside` case of the broken-workbook table)

Context: The manual says a File header path starts at the workbook's folder. A path that left that folder read any file into every output (#190, D123).

Decision: A File header that is outside the workbook's folder, whether by `..` or by an absolute path, is refused by WRAP-FILE-HEADER.

Rationale: One that left the folder read any file into every output (#190, D123).

## A setting that does not apply is warned about and not validated

Applies to: `tests/checks/test_checks.py` (the `FAB-NA-SETTING-junk-value` case of the broken-workbook table)

Context: A fabric setting that does not apply to the fabric's protocol, such as Max mst trans on a non-AXI fabric, can hold a junk value.

Decision: Such a setting is warned about and ignored, never validated. The check gives one message (FAB-NA-SETTING), and not a VALUE-ILLEGAL raised from inside resolve.

Rationale: One message is what the user needs; the VALUE-ILLEGAL from inside resolve is what #156 removed.

## MM-SMALL-AHB flags AHB-Lite regions under 1 KB

Applies to: `tests/template/test_builder.py` (the Memory_Map Check column delta in the workbook comparison)

Context: The Memory_Map Check column warns about small regions. The 4 KB warning is MM-SMALL-AXI.

Decision: The Check column flags an AHB-Lite region under 1 KB as MM-SMALL-AHB, before the 4 KB warning, and its help names it. The 4 KB warning is for AXI fabrics only, as MM-SMALL-AXI.

Rationale: MM-SMALL-AHB was added in #223 (PR 231); the restriction of the 4 KB warning to AXI fabrics is D114.
