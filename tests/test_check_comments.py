# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""scripts/check_comments.py: the excuse markers, the ADR pointers and the advisory tautologies.

This file holds the forbidden words as test data, so the script exempts it by name (see
``EXEMPT`` there); the repository test below runs everything else.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).parents[1]
FILE_SET = [
    "*.py", "*.sv", "*.v", "*.yml", "*.toml", "*.sh", "tools/Dockerfile", "tools.lock",
    ":(exclude)src/hdl_bag/rtl/vendor", ":(exclude)src/hdl_bag/formal/vendor",
]  # fmt: skip


def _script() -> ModuleType:
    """scripts/check_comments.py, loaded by path as tests/test_install_tools.py does."""
    spec = importlib.util.spec_from_file_location(
        "check_comments", REPO / "scripts" / "check_comments.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_comments"] = module
    spec.loader.exec_module(module)
    return module


cc = _script()


def _msg(path: str, line: int, text: str) -> str:
    return (
        f"{path}:{line}: '{text}' admits a shortcut with no issue: fix it, or file an issue "
        "and write 'shortcut (#N): ...'"
    )


def test_a_bare_shortcut_marker_in_a_comment_fails() -> None:
    assert cc.excuse_problems("a.py", "x = 1\n# shortcut: skip it\n") == [
        _msg("a.py", 2, "shortcut:")
    ]


def test_a_bare_shortcut_marker_in_a_docstring_fails() -> None:
    """The whole text is read, so a docstring is no loophole."""
    text = 'def f() -> None:\n    """Does it.\n\n    Shortcut: only ASCII."""\n'
    assert cc.excuse_problems("a.py", text) == [_msg("a.py", 4, "Shortcut:")]


def test_a_shortcut_marker_with_an_issue_passes() -> None:
    assert cc.excuse_problems("a.py", "# shortcut (#12): ASCII only\n") == []


def test_the_word_shortcut_without_a_colon_is_not_a_marker() -> None:
    assert cc.excuse_problems("a.py", "# the shortcut is used here\n") == []


@pytest.mark.parametrize(
    "word",
    ["TODO", "FIXME", "XXX", "HACK", "for now", "For Now", "good enough", "should really"],
)
def test_each_excuse_word_fails_in_a_comment_and_passes_with_an_issue(word: str) -> None:
    assert cc.excuse_problems("a.py", f"x = 1  # {word} tidy\n") == [_msg("a.py", 1, word)]
    assert cc.excuse_problems("a.py", f"x = 1  # {word} tidy (#7)\n") == []


def test_a_lower_case_todo_is_not_a_marker() -> None:
    assert cc.excuse_problems("a.py", "# a todo list\n") == []


def test_excuse_words_in_strings_identifiers_and_urls_do_not_fail() -> None:
    text = (
        's = "TODO for now"\n'
        "todo_q = 1\n"
        "HACKER = 2\n"
        'u = "http://example.com/for now"  # see http://example.com/page\n'
        "t = '# FIXME'\n"
    )
    assert cc.excuse_problems("a.py", text) == []


def test_an_excuse_word_in_a_python_docstring_is_allowed() -> None:
    """Only the shortcut marker reads docstrings; the words are for comments."""
    assert cc.excuse_problems("a.py", 'def f() -> None:\n    """TODO later."""\n') == []


def test_a_systemverilog_line_comment_is_checked() -> None:
    text = "assign y = a; // HACK until the fix\nassign z = b; // fine\n"
    assert cc.excuse_problems("a.sv", text) == [_msg("a.sv", 1, "HACK")]


def test_a_systemverilog_url_and_string_are_not_comments() -> None:
    text = 'initial $display("TODO // x");\n// see https://example.com/page\n'
    assert cc.excuse_problems("a.sv", text) == []


def test_a_systemverilog_delay_is_not_a_comment() -> None:
    assert cc.excuse_problems("a.sv", "#10 a = 1; // XXX\n") == [_msg("a.sv", 1, "XXX")]


def test_a_yaml_hash_comment_is_checked() -> None:
    text = "key: value  # FIXME later\nother: 1\n"
    assert cc.excuse_problems("a.yml", text) == [_msg("a.yml", 1, "FIXME")]


def test_a_hash_inside_a_yaml_string_or_word_is_not_a_comment() -> None:
    text = 'key: "a # TODO"\nurl: http://x/#TODO\n'
    assert cc.excuse_problems("a.yml", text) == []


def test_a_shell_comment_is_checked() -> None:
    assert cc.excuse_problems("a.sh", "echo hi # for now\n") == [_msg("a.sh", 1, "for now")]


def _adr_root(tmp_path: Path, readme_count: int = 2) -> Path:
    adr = tmp_path / "docs" / "adr"
    adr.mkdir(parents=True)
    (adr / "0001-first.md").write_text(
        "# ADR-0001: First\n\n## Alpha entry\n\nText.\n\n## Beta entry\n\nText.\n",
        encoding="utf-8",
    )
    (adr / "README.md").write_text(
        "# ADRs\n\n| ADR | Topic | Entries |\n| --- | --- | --- |\n"
        f"| [0001](0001-first.md) | First | {readme_count} |\n",
        encoding="utf-8",
    )
    return tmp_path


def test_a_pointer_to_an_existing_entry_passes(tmp_path: Path) -> None:
    root = _adr_root(tmp_path)
    assert cc.pointer_problems('# ADR-0001, "Alpha entry".\n', "a.py", root) == []


def test_a_pointer_to_a_missing_adr_fails(tmp_path: Path) -> None:
    root = _adr_root(tmp_path)
    assert cc.pointer_problems('x = 1\n# ADR-0002, "Alpha entry"\n', "a.py", root) == [
        'a.py:2: ADR-0002 has no entry titled "Alpha entry" (docs/adr/no such ADR)'
    ]


def test_a_pointer_with_the_wrong_title_fails(tmp_path: Path) -> None:
    root = _adr_root(tmp_path)
    assert cc.pointer_problems('# ADR-0001, "Gamma entry"\n', "a.py", root) == [
        'a.py:1: ADR-0001 has no entry titled "Gamma entry" (docs/adr/0001-first.md)'
    ]


def test_an_uncited_entry_fails_under_all_cited(tmp_path: Path) -> None:
    root = _adr_root(tmp_path)
    cited = {("0001", "Alpha entry")}
    assert cc.uncited_problems(cited, root) == [
        'docs/adr/0001-first.md: entry "Beta entry" is cited nowhere: point the code at it or '
        "remove it"
    ]


def test_a_readme_count_that_differs_from_the_headings_fails(tmp_path: Path) -> None:
    root = _adr_root(tmp_path, readme_count=3)
    assert cc.readme_problems(root) == [
        "docs/adr/README.md: the table lists 3 entries for 0001-first.md but the file has 2: "
        "correct the row"
    ]


def test_a_readme_with_the_right_counts_passes(tmp_path: Path) -> None:
    assert cc.readme_problems(_adr_root(tmp_path)) == []


def test_main_reports_pointer_and_uncited_problems_and_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _adr_root(tmp_path)
    src = tmp_path / "a.py"
    src.write_text('# ADR-0001, "Alpha entry"\n', encoding="utf-8")
    assert cc.main([str(src), "--root", str(root)]) == 0
    assert cc.main([str(src), "--root", str(root), "--all-cited"]) == 1
    assert 'entry "Beta entry" is cited nowhere' in capsys.readouterr().out


def test_the_advisory_prints_a_trailing_comment_that_repeats_the_code() -> None:
    assert cc.tautology_notes("a.py", "name: str  # the name\n") == [
        "a.py:1: comment repeats the code: # the name"
    ]


def test_the_advisory_ignores_a_comment_that_adds_something() -> None:
    assert cc.tautology_notes("a.py", "length: int = 0  # AxLEN\n") == []


def test_the_advisory_splits_camel_case_and_skips_directives_and_own_line_comments() -> None:
    text = (
        "fooBar = 1  # foo bar\n"
        "x: int  # noqa\n"
        "name: str  # fmt: skip\n"
        '# the name\nname = 1  # ADR-0001, "name"\n'
    )
    assert cc.tautology_notes("a.py", text) == ["a.py:1: comment repeats the code: # foo bar"]


def test_the_advisory_prints_but_exits_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _adr_root(tmp_path)
    src = tmp_path / "a.py"
    src.write_text("name: str  # the name\n", encoding="utf-8")
    assert cc.main([str(src), "--root", str(root), "--advisory"]) == 0
    assert f"{src}:1: comment repeats the code: # the name" in capsys.readouterr().out
    assert cc.main([str(src), "--root", str(root)]) == 0
    assert "repeats the code" not in capsys.readouterr().out


def test_the_script_and_its_test_are_exempt_from_the_checks() -> None:
    assert cc.excuse_problems("scripts/check_comments.py", "# TODO\n") == []
    assert cc.excuse_problems("/x/tests/test_check_comments.py", "# shortcut: a\n") == []


def test_the_repository_passes_its_own_comment_checks(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The same file set and flags as the SPDX step's neighbour in pr.yml."""
    listing = subprocess.run(
        ["git", "ls-files", *FILE_SET], cwd=REPO, check=True, capture_output=True, text=True
    ).stdout.split()
    assert listing
    assert cc.main([str(REPO / p) for p in listing] + ["--all-cited"]) == 0, capsys.readouterr().out
