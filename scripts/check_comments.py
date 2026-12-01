# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""Keep comments honest: no unfiled excuses, no stale ADR pointers, no echoing comments.

Three checks, in the shape of check_spdx.py (one line per problem, exit 1 if any). The files
are given as arguments, or with ``--repo`` the script lists them itself (FILE_SET), so the CI
step, the host test and AGENTS.md all run the one command.

- Excuse markers. A known shortcut is written with its issue number in parentheses and a colon
  and then text on the same line (the form is FORM). The word used as a marker any other way
  fails, in comments and docstrings alike. The words TODO, FIXME, XXX and HACK (plural too) and
  the phrases "for now", "good enough" and "should really" fail in a comment unless that
  comment carries an issue reference (#N). A comment is a block of consecutive comment-only
  lines; a trailing comment is a block of its own.
- ADR pointers. Each ``ADR-NNNN, "<title>"`` must be written exactly so, on one line, and name
  an entry (a ``## <title>`` heading) of docs/adr. With ``--all-cited`` (implied by ``--repo``)
  every entry must also be cited by some given file, and the entry counts in docs/adr/README.md
  must match the files.
- With ``--advisory``, trailing Python comments that only repeat the words of their own line
  are printed. These never change the exit status.

Only the test of this script is exempt (EXEMPT): it holds forbidden words and sample pointers as
test data, and building each from pieces would hide what the tests check.
"""

import argparse
import io
import re
import subprocess
import sys
import tokenize
from collections.abc import Iterator
from pathlib import Path

# The files `--repo` checks. Generated or vendored content keeps the text it was made with.
FILE_SET = [
    "*.py", "*.sv", "*.v", "*.yml", "*.yaml", "*.toml", "*.sh", "*.j2", "tools/Dockerfile",
    "tools.lock",
    ":(exclude)src/hdl_bag/rtl/vendor", ":(exclude)src/hdl_bag/formal/vendor",
    ":(exclude)tests/golden", ":(exclude,glob)tests/configs/**/*.ir.yaml",
    ":(exclude)docs/manual/examples", ":(exclude)examples", ":(exclude)uv.lock",
]  # fmt: skip

EXEMPT = "tests/test_check_comments.py"
SLASH_SUFFIXES = (".sv", ".v", ".j2")

FORM = "short" + "cut (#N): ..."
MARKER = re.compile(r"\bshortcuts?\b[ \t]*(\([^)\n]*\))?[ \t]*:", re.IGNORECASE)
VALID_MARKER = re.compile(r"shortcut \(#\d+\):", re.IGNORECASE)
WORDS = re.compile(r"\b(?:TODO|FIXME|XXX|HACK)s?\b")
PHRASES = re.compile(r"\b(?:for\s+now|good\s+enough|should\s+really)\b", re.IGNORECASE)
ISSUE = re.compile(r"\(#\d+\)")
ADR_ANY = re.compile(r"\bADR-\d+")
POINTER = re.compile(r'ADR-(\d{4}), "([^"\n]+)"')
README_ROW = re.compile(r"^\|\s*\[(\d{4})\]\(([^)]+)\)\s*\|.*\|\s*(\d+)\s*\|\s*$")
STOP_WORDS = frozenset({"a", "an", "the", "of", "to", "is", "are", "for", "in", "on", "and"})
DIRECTIVES = ("noqa", "type:", "fmt:", "pragma", "ADR-")


def is_exempt(path: str, root: Path) -> bool:
    """Whether PATH is the one exempt file, compared by its path relative to ROOT."""
    p = Path(path)
    try:
        rel = (p if p.is_absolute() else root / p).resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return rel.as_posix() == EXEMPT


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _excuse(path: str, line: int, matched: str) -> str:
    return (
        f"{path}:{line}: '{matched}' admits a shortcut with no issue: fix it, or file an issue "
        f"and write '{FORM}'"
    )


def _opens_string(slashes: bool, line: str, i: int) -> bool:
    """A double quote always opens a string. An apostrophe never does in SystemVerilog (it is
    in 4'b0 and unsigned'(x)), and elsewhere only when it is not inside a word (don't)."""
    c = line[i]
    if c == '"':
        return True
    return c == "'" and not slashes and (i == 0 or not line[i - 1].isalnum())


def _line_comments(path: str, text: str) -> Iterator[tuple[int, str, bool]]:
    """Each comment as (line, text without its marker, shares its line with code).

    A block comment gives one entry per line it covers.
    """
    if path.endswith(".py"):
        lines = text.splitlines()
        try:
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                if tok.type == tokenize.COMMENT:
                    row, col = tok.start
                    yield row, tok.string[1:], bool(lines[row - 1][:col].strip())
        except (tokenize.TokenError, IndentationError):
            return
        return
    slashes = path.endswith(SLASH_SUFFIXES)
    in_block = False
    for number, line in enumerate(text.splitlines(), 1):
        i = 0
        if in_block:
            end = line.find("*/")
            body = line if end < 0 else line[:end]
            yield number, body.lstrip().removeprefix("*"), False
            if end < 0:
                continue
            in_block = False
            i = end + 2
        quote = ""
        while i < len(line):
            c = line[i]
            if quote:
                if c == "\\":
                    i += 1
                elif c == quote:
                    quote = ""
            elif _opens_string(slashes, line, i):
                quote = c
            elif slashes and line.startswith("/*", i):
                end = line.find("*/", i + 2)
                yield number, line[i + 2 : None if end < 0 else end], bool(line[:i].strip())
                if end < 0:
                    in_block = True
                    break
                i = end + 1
            elif slashes and line.startswith("//", i) and (i == 0 or line[i - 1] != ":"):
                yield number, line[i + 2 :], bool(line[:i].strip())
                break
            elif not slashes and c == "#" and (i == 0 or line[i - 1].isspace()):
                yield number, line[i + 1 :], bool(line[:i].strip())
                break
            i += 1


def _blocks(path: str, text: str) -> list[list[tuple[int, str]]]:
    """Comments grouped as one reads them: consecutive comment-only lines form one block, and
    a trailing comment is a block of its own."""
    blocks: list[list[tuple[int, str]]] = []
    last_own = -2
    for line, comment, trailing in _line_comments(path, text):
        if trailing:
            blocks.append([(line, comment)])
            last_own = -2
        elif last_own >= line - 1:
            blocks[-1].append((line, comment))
            last_own = line
        else:
            blocks.append([(line, comment)])
            last_own = line
    return blocks


def excuse_problems(path: str, text: str) -> list[str]:
    """Bad shortcut markers anywhere in TEXT, and excuse words in comments without an issue."""
    found: list[tuple[int, str]] = []
    for m in MARKER.finditer(text):
        rest = text[m.end() :].split("\n", 1)[0]
        if not (VALID_MARKER.fullmatch(m.group(0)) and rest.strip()):
            found.append((_line_of(text, m.start()), m.group(0)))
    for block in _blocks(path, text):
        joined = "\n".join(comment for _, comment in block)
        if ISSUE.search(joined):
            continue
        for pattern in (WORDS, PHRASES):
            for m in pattern.finditer(joined):
                line = block[joined.count("\n", 0, m.start())][0]
                found.append((line, " ".join(m.group(0).split())))
    return [_excuse(path, line, matched) for line, matched in sorted(found)]


def _adr_titles(root: Path) -> dict[str, tuple[str, list[str]]]:
    """ADR number to (file name, entry titles) for docs/adr/NNNN-*.md."""
    out: dict[str, tuple[str, list[str]]] = {}
    for f in sorted((root / "docs" / "adr").glob("[0-9][0-9][0-9][0-9]-*.md")):
        titles = [
            ln[3:].strip()
            for ln in f.read_text(encoding="utf-8").splitlines()
            if ln.startswith("## ")
        ]
        out[f.name[:4]] = (f.name, titles)
    return out


def cited_pointers(text: str) -> list[tuple[int, str, str]]:
    return [(_line_of(text, m.start()), m.group(1), m.group(2)) for m in POINTER.finditer(text)]


def pointer_problems(text: str, path: str, root: Path) -> list[str]:
    """Each ADR pointer in TEXT that is malformed or names no entry."""
    adrs = _adr_titles(root)
    problems = []
    for m in ADR_ANY.finditer(text):
        line = _line_of(text, m.start())
        pointer = POINTER.match(text, m.start())
        if pointer is None:
            written = text[m.start() :].split("\n", 1)[0].strip()
            problems.append(
                f"{path}:{line}: malformed ADR pointer '{written}': "
                'write ADR-NNNN, "<entry title>" on one line'
            )
            continue
        number, title = pointer.group(1), pointer.group(2)
        name, titles = adrs.get(number, ("no such ADR", []))
        if title not in titles:
            problems.append(
                f'{path}:{line}: ADR-{number} has no entry titled "{title}" (docs/adr/{name})'
            )
    return problems


def uncited_problems(cited: set[tuple[str, str]], root: Path) -> list[str]:
    """Each ADR entry that no given file cites."""
    return [
        f'docs/adr/{name}: entry "{title}" is cited nowhere: point the code at it or remove it'
        for number, (name, titles) in _adr_titles(root).items()
        for title in titles
        if (number, title) not in cited
    ]


def readme_problems(root: Path) -> list[str]:
    """Rows of docs/adr/README.md whose entry count differs from the file's headings."""
    readme = root / "docs" / "adr" / "README.md"
    problems = []
    seen = set()
    for line in readme.read_text(encoding="utf-8").splitlines():
        m = README_ROW.match(line)
        if not m:
            continue
        number, name, count = m.group(1), m.group(2), int(m.group(3))
        seen.add(number)
        actual = len(_adr_titles(root).get(number, ("", []))[1])
        if count != actual:
            problems.append(
                f"docs/adr/README.md: the table lists {count} entries for {name} but the file "
                f"has {actual}: correct the row"
            )
    problems.extend(
        f"docs/adr/README.md: the table has no row for {name}: add one"
        for number, (name, _) in _adr_titles(root).items()
        if number not in seen
    )
    return problems


def _word_parts(name: str) -> set[str]:
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name))
    return {p.lower() for p in spaced.split("_") if p}


def tautology_notes(path: str, text: str) -> list[str]:
    """Trailing Python comments whose words are all word parts of the code on their line."""
    if not path.endswith(".py"):
        return []
    names: dict[int, set[str]] = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.NAME:
                names.setdefault(tok.start[0], set()).update(_word_parts(tok.string))
    except (tokenize.TokenError, IndentationError):
        return []
    notes = []
    for line, comment, trailing in _line_comments(path, text):
        if not trailing or any(d in comment for d in DIRECTIVES):
            continue
        words = {w for w in re.split(r"[^a-z0-9]+", comment.lower()) if w} - STOP_WORDS
        if words and words <= names.get(line, set()):
            notes.append(
                f"{path}:{line}: comment repeats the code: #{comment}".replace("#  ", "# ")
            )
    return notes


def _repo_files(root: Path) -> list[str] | None:
    """The tracked files of FILE_SET, or None if git cannot list them."""
    try:
        done = subprocess.run(
            ["git", "ls-files", "-z", *FILE_SET],
            cwd=root, check=True, capture_output=True, text=True,
        )  # fmt: skip
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"{root}: git ls-files failed ({exc}): run --repo inside a git checkout")
        return None
    return [p for p in done.stdout.split("\0") if p and (root / p).is_file()]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--repo", action="store_true", help="check FILE_SET; implies --all-cited")
    parser.add_argument("--all-cited", action="store_true", help="every ADR entry is cited")
    parser.add_argument("--advisory", action="store_true", help="also print repeated code")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    if args.repo and args.paths:
        parser.error("--repo lists the files itself: give no file arguments")
    paths: list[str] = args.paths
    if args.repo:
        listed = _repo_files(args.root)
        if listed is None:
            return 1
        paths = listed
    problems: list[str] = []
    cited: set[tuple[str, str]] = set()
    notes: list[str] = []
    for p in paths:
        if is_exempt(p, args.root):
            continue
        try:
            text = (args.root / p if args.repo else Path(p)).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"{p}: not UTF-8: comments cannot be checked")
            continue
        problems.extend(excuse_problems(p, text))
        problems.extend(pointer_problems(text, p, args.root))
        cited.update((n, t) for _, n, t in cited_pointers(text))
        if args.advisory:
            notes.extend(tautology_notes(p, text))
    if args.all_cited or args.repo:
        problems.extend(uncited_problems(cited, args.root))
        problems.extend(readme_problems(args.root))
    for line in [*problems, *notes]:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
