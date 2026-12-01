# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""Keep comments honest: no unfiled excuses, no stale ADR pointers, no echoing comments.

Three checks over the files given as arguments, in the shape of check_spdx.py (one line per
problem, exit 1 if any):

- Excuse markers. A known shortcut is written ``shortcut (#N): ...`` with a filed issue, and
  the word used as a marker any other way fails, in comments and docstrings alike. The words
  TODO, FIXME, XXX and HACK and the phrases "for now", "good enough" and "should really" fail
  in a comment unless that comment line carries an issue reference ``(#N)``.
- ADR pointers. Each ``ADR-NNNN, "<title>"`` must name an entry (a ``## <title>`` heading) of
  docs/adr. With ``--all-cited`` every entry must also be cited by some given file, and the
  entry counts in docs/adr/README.md must match the files.
- With ``--advisory``, trailing Python comments that only repeat the words of their own line
  are printed. These never change the exit status.

This script and its test hold the forbidden words as patterns and test data, so both are
exempt by name (EXEMPT).
"""

import argparse
import io
import re
import sys
import tokenize
from collections.abc import Iterator
from pathlib import Path

EXEMPT = ("scripts/check_comments.py", "tests/test_check_comments.py")

MARKER = re.compile(r"\bshortcut\s*(\(#\d+\))?\s*:", re.IGNORECASE)
WORDS = re.compile(r"\b(?:TODO|FIXME|XXX|HACK)\b")
PHRASES = re.compile(r"\b(?:for now|good enough|should really)\b", re.IGNORECASE)
ISSUE = re.compile(r"\(#\d+\)")
POINTER = re.compile(r'ADR-(\d{4}), "([^"]+)"')
README_ROW = re.compile(r"^\|\s*\[(\d{4})\]\(([^)]+)\)\s*\|.*\|\s*(\d+)\s*\|\s*$")
STOP_WORDS = frozenset({"a", "an", "the", "of", "to", "is", "are", "for", "in", "on", "and"})
DIRECTIVES = ("noqa", "type:", "fmt:", "pragma", "ADR-")


def _exempt(path: str) -> bool:
    return path.replace("\\", "/").endswith(EXEMPT)


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _excuse(path: str, line: int, matched: str) -> str:
    return (
        f"{path}:{line}: '{matched}' admits a shortcut with no issue: fix it, or file an issue "
        "and write 'shortcut (#N): ...'"
    )


def _line_comments(path: str, text: str) -> Iterator[tuple[int, str, bool]]:
    """Each comment as (line, text without its marker, shares its line with code)."""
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
    slashes = path.endswith((".sv", ".v"))
    for number, line in enumerate(text.splitlines(), 1):
        quote = ""
        i = 0
        while i < len(line):
            c = line[i]
            if quote:
                if c == "\\":
                    i += 1
                elif c == quote:
                    quote = ""
            elif c in "\"'":
                quote = c
            elif slashes and line.startswith("//", i) and (i == 0 or line[i - 1] != ":"):
                yield number, line[i + 2 :], bool(line[:i].strip())
                break
            elif not slashes and c == "#" and (i == 0 or line[i - 1].isspace()):
                yield number, line[i + 1 :], bool(line[:i].strip())
                break
            i += 1


def excuse_problems(path: str, text: str) -> list[str]:
    """Bare shortcut markers anywhere in TEXT, and excuse words in comments without an issue."""
    if _exempt(path):
        return []
    found: list[tuple[int, str]] = []
    for m in MARKER.finditer(text):
        if m.group(1) is None:
            found.append((_line_of(text, m.start()), m.group(0)))
    for line, comment, _ in _line_comments(path, text):
        if ISSUE.search(comment):
            continue
        for pattern in (WORDS, PHRASES):
            found.extend((line, m.group(0)) for m in pattern.finditer(comment))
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
    """Each ADR pointer in TEXT that names no entry."""
    if _exempt(path):
        return []
    adrs = _adr_titles(root)
    problems = []
    for line, number, title in cited_pointers(text):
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


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--all-cited", action="store_true", help="every ADR entry is cited")
    parser.add_argument("--advisory", action="store_true", help="also print repeated code")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    problems: list[str] = []
    cited: set[tuple[str, str]] = set()
    notes: list[str] = []
    for p in args.paths:
        text = Path(p).read_text(encoding="utf-8")
        if _exempt(p):
            continue
        problems.extend(excuse_problems(p, text))
        problems.extend(pointer_problems(text, p, args.root))
        cited.update((n, t) for _, n, t in cited_pointers(text))
        if args.advisory:
            notes.extend(tautology_notes(p, text))
    if args.all_cited:
        problems.extend(uncited_problems(cited, args.root))
        problems.extend(readme_problems(args.root))
    for line in [*problems, *notes]:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
