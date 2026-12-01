# ADR-0012: Tool pinning, the tools image and tool workarounds

Status: accepted

How the EDA tools are pinned and built, and the workarounds kept for their limits. Each entry was a comment in the code; the code now carries a pointer of the form `ADR-0012, "<entry title>"` where the comment stood. D-numbers are the project's decision numbers as the code cited them.

## Verilator build without the DFG optimiser

Applies to: `src/hdl_bag/flows/compile.py` (`BUILD_FLAGS`)

Context: Verilator 5.052's DFG optimiser runs out of memory (over 14 GB) on PULP's axi_dw_downsizer, whose variable-granularity combinational loops it cannot break.

Decision: The build passes -fno-dfg.

Rationale: Without the optimiser the same design elaborates in seconds. Simulation behaviour is unchanged.

## SBY version pin follows the OSS CAD Suite build

Applies to: `src/hdl_bag/flows/formal.py` (`SymbiYosys.pinned`, module constants above `_LINE`)

Context: SBY v0.69 is the SymbiYosys of the pinned OSS CAD Suite (tools.lock OSS_CAD_SUITE_DATE). SBY takes its version from that build.

Decision: The SBY pin is a literal in the code, because it cannot be derived from the lock. Bumping the suite updates SymbiYosys.pinned, the version table in docs/manual/chapters/install.tex and that chapter's not-pinned example, together. The list of what to bump together stays in a comment at the pin.

Rationale: test_pinned_versions_match_tools_lock holds the date beside the pin to the lock.

## Verilator split_var on the bag_axi_dw converter structs

Applies to: `src/hdl_bag/rtl/inhouse/bag_axi_dw.sv` (`slv_req_in`, `slv_req`, `slv_resp_out`, `slv_resp`)

Context: A struct is one signal to Verilator, so these, which carry both directions between the ports and the PULP converter, made a combinational loop no bit takes (UNOPTFLAT, #196; Yosys finds none).

Decision: The four struct signals carry the Verilator split_var attribute.

Rationale: split_var has Verilator analyse them field by field.

## Lint waivers are checked against a committed snapshot

Applies to: `tests/gen/test_corpus.py` (the waiver snapshot written by the lint corpus test)

Context: The lint test writes the waived counts it saw, and scripts/waived_counts.py reads the files it writes.

Decision: A change of waived findings fails until the snapshot is refreshed (scripts/waived_counts.py, from the files this writes).

Rationale: A waiver must be a decision.

## Error limits of slang and Verilator are left at their defaults

Applies to: `tests/gen/test_two_projects.py` (`_compile`)

Context: Both tools stop after a score of errors.

Decision: The error limits are not raised.

Rationale: The limit keeps the controls readable: the errors reported are the cause, not the cascade. Raising slang's --error-limit buries one undefined macro under 558 "use of undeclared identifier" errors for the types that macro would have declared.

## One tools image job per architecture, pushed by digest

Applies to: `.github/workflows/tools-image.yml` (`build` job)

Context: The tools image is built for two architectures, and the Verilator and slang stages are source builds.

Decision: There is one job per architecture, each on a runner of that architecture. Each job pushes by digest only, with no tag, and the merge job is what creates the tags from both digests. A pull request builds and does not push, so it still proves the Dockerfile works. The digest is exported through a file rather than a job output.

Rationale: Building both in one job would mean QEMU for the second, and source builds take minutes natively but well over an hour emulated. A matrix job's outputs are taken from one instance wholesale, so the other architecture's digest would always come back empty if it were a job output.

## Tools image targets two architectures without TARGETARCH

Applies to: `tools/Dockerfile` (file header)

Context: The image is built for linux/amd64 and linux/arm64. The arm64 build lets it run natively on an Apple Silicon Mac, which is the only way to get the pinned Verilator there, since it cannot be built on macOS itself (#132).

Decision: There is deliberately no TARGETARCH plumbing.

Rationale: The installer reads the architecture of the container it is running in, so the same commands do the right thing on either architecture.

## Verilator stage cache isolation

Applies to: `tools/Dockerfile` (`verilator` stage)

Context: The Verilator build takes twenty minutes.

Decision: Only the installer and the one `VERILATOR_VERSION` ARG are inputs to the stage, and the version arrives through `--set` rather than by copying `tools.lock` in.

Rationale: Bumping any other pin still reuses the cached Verilator build instead of spending twenty minutes on it.

## uv keeps its own installer in the tools image

Applies to: `tools/Dockerfile` (uv install step)

Context: uv could be installed from the release archive like other tools.

Decision: uv keeps its own installer.

Rationale: The installer drops both uv and uvx, and swapping it for the release archive risks shipping an image without uvx for no gain here.

## Exact pins for the Bender dependencies

Applies to: `Bender.yml` (`dependencies`)

Context: The PULP dependencies are pinned in `Bender.yml`.

Decision: Each dependency is pinned exactly, to the minimum it is asked for.

Rationale: axi v0.39.11 needs common_cells ^1.39.0, and common_cells 1.39.0 needs tech_cells_generic ^0.2.11.

## Tool digests in a sidecar file

Applies to: `scripts/tool_specs.py` (`DIGESTS`)

Context: The SHA-256 of every pinned archive is recorded. `tools.lock` is passed verbatim to `docker build --build-arg` by `tools-image.yml`, and parsed as strict KEY=VALUE by `tests/flows/test_lint.py`.

Decision: The hashes live in a sidecar file, `tools/tools.sha256`, rather than as more keys in `tools.lock`.

Rationale: Hashes in the lock would break both the `docker build --build-arg` use and the strict KEY=VALUE parse.

## Tools lock pinning policy and the OSS CAD Suite date

Applies to: `tools.lock` (header and `OSS_CAD_SUITE_DATE`)

Context: `tools.lock` pins the tool versions for the tools image.

Decision: Versions never float to "latest". They are bumped deliberately, one tool per PR. `OSS_CAD_SUITE_DATE` is 2026-10-02.

Rationale: 2026-10-01 is the one release date that ships no darwin-arm64 build, and macOS needs one.

## Verilator build uses autoconf, not autoreconf

Applies to: `scripts/install_tools.py` (Verilator build step)

Context: The Verilator build needs its configure script generated.

Decision: The installer runs `autoconf`, not `autoreconf`. The tools image does the same.

Rationale: Verilator's own headers refuse autoreconf with "Something failed during ./configure as config_package.h is incomplete. Perhaps you used autoreconf, don't."

## Tar member shallow copy in the installer

Applies to: `scripts/install_tools.py` (archive extraction with stripped path components)

Context: Members are renamed when the leading path components are stripped.

Decision: The member is a shallow copy of the original, not a fresh TarInfo.

Rationale: tarfile locates a member's bytes through offset_data, which a newly built TarInfo does not carry, and extracting with one silently writes garbage rather than failing.

## Homebrew build dependencies for Verilator on macOS

Applies to: `scripts/install_tools.py` (`BREW_BUILD_DEPS`)

Context: Verilator's build on macOS needs Homebrew formulae. Apple's bison is 2.3 and Verilator wants 3 or newer. macOS's own flex emits `yy_create_buffer(FILE *, yy_size_t)`, which does not match Verilator's src/V3PreLex.h and leaves V3PreLex's symbols undefined at link.

Decision: bison and flex are taken from Homebrew, with no CPPFLAGS or LDFLAGS pointing at the keg.

Rationale: Homebrew's own verilator formula depends on flex for exactly that reason, and this mirrors the rest of its recipe. It leaves out automake, which that formula needs only because it runs autoreconf, while this installer runs autoconf (see the entry "Verilator build uses autoconf, not autoreconf").
