# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""scripts/check_comments.py: the excuse markers, the ADR pointers and the advisory tautologies.

This file holds the forbidden words and sample pointers as test data, so the script exempts it
by its exact repo-relative path (see ``EXEMPT`` there); the repository test below runs
everything else.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).parents[1]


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


@pytest.mark.parametrize(
    "marker",
    ["shortcut (no issue yet):", "shortcut (see #12):", "shortcut (# 12):", "Shortcuts:",
     "shortcut (later):", "shortcut (#12):"],
)  # fmt: skip
def test_any_other_form_of_the_shortcut_marker_fails(marker: str) -> None:
    """Only the exact form shortcut (#N): followed by text passes; a bare (#12): with nothing
    after it is a marker with no content."""
    assert cc.excuse_problems("a.py", f"# {marker}\n") == [_msg("a.py", 1, marker)]


def test_a_shortcut_marker_needs_text_after_it_on_the_same_line() -> None:
    assert cc.excuse_problems("a.py", "# shortcut (#12):\n# ASCII only\n") == [
        _msg("a.py", 1, "shortcut (#12):")
    ]


def test_the_word_shortcut_without_a_colon_is_not_a_marker() -> None:
    assert cc.excuse_problems("a.py", "# the shortcut is used here\n") == []


@pytest.mark.parametrize(
    "word",
    ["TODO", "FIXME", "XXX", "HACK", "for now", "For Now", "good enough", "should really"],
)
def test_each_excuse_word_fails_in_a_comment_and_passes_with_an_issue(word: str) -> None:
    assert cc.excuse_problems("a.py", f"x = 1  # {word} tidy\n") == [_msg("a.py", 1, word)]
    assert cc.excuse_problems("a.py", f"x = 1  # {word} tidy (#7)\n") == []


def test_plurals_and_any_whitespace_inside_a_phrase_are_caught() -> None:
    assert cc.excuse_problems("a.py", "x = 1  # TODOs\n") == [_msg("a.py", 1, "TODOs")]
    assert cc.excuse_problems("a.py", "x = 1  # for  now\n") == [_msg("a.py", 1, "for now")]


def test_a_phrase_wrapped_over_two_comment_lines_is_caught_with_a_one_line_message() -> None:
    assert cc.excuse_problems("a.py", "# fine, but for\n# now it stays\n") == [
        _msg("a.py", 1, "for now")
    ]


def test_an_issue_reference_anywhere_in_the_comment_block_covers_a_word() -> None:
    """A wrapped comment may close its sentence with (#5) on a later line."""
    assert cc.excuse_problems("a.py", "# TODO: wrap this\n#   long text (#5)\n") == []
    assert cc.excuse_problems("a.py", "# TODO: wrap this\n#   long text\n") == [
        _msg("a.py", 1, "TODO")
    ]


def test_a_trailing_comment_is_a_block_of_its_own() -> None:
    text = "x = 1  # TODO: wrap this\n#   long text (#5)\n"
    assert cc.excuse_problems("a.py", text) == [_msg("a.py", 1, "TODO")]


def test_a_blank_line_ends_a_comment_block() -> None:
    assert cc.excuse_problems("a.py", "# TODO: a\n\n# (#5)\n") == [_msg("a.py", 1, "TODO")]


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


@pytest.mark.parametrize(
    "code",
    ["assign a = 4'b0;", "localparam X = 8'hFF;", "assign a = '0;", "x = unsigned'(y);"],
)
def test_an_apostrophe_in_systemverilog_never_opens_a_string(code: str) -> None:
    """Sized literals and casts hold one apostrophe; the comment after them is still read."""
    assert cc.excuse_problems("a.sv", f"{code} // TODO\n") == [_msg("a.sv", 1, "TODO")]
    assert cc.excuse_problems("a.v", f"{code} // TODO\n") == [_msg("a.v", 1, "TODO")]
    assert cc.excuse_problems("a.j2", f"{code} // TODO\n") == [_msg("a.j2", 1, "TODO")]


def test_an_apostrophe_inside_a_word_does_not_open_a_yaml_string() -> None:
    assert cc.excuse_problems("a.yml", "text: don't # TODO\n") == [_msg("a.yml", 1, "TODO")]


def test_an_apostrophe_that_starts_a_token_still_opens_a_yaml_string() -> None:
    assert cc.excuse_problems("a.yml", "key: 'a # TODO'\n") == []
    assert cc.excuse_problems("a.sh", "echo 'a # TODO'  # FIXME\n") == [_msg("a.sh", 1, "FIXME")]


@pytest.mark.parametrize("text", ["/* TODO */\n", "/*\n * FIXME\n */\n"])
def test_a_systemverilog_block_comment_is_checked(text: str) -> None:
    line = 2 if "FIXME" in text else 1
    word = "FIXME" if "FIXME" in text else "TODO"
    assert cc.excuse_problems("a.sv", text) == [_msg("a.sv", line, word)]


def test_a_systemverilog_block_comment_ends_at_its_closer() -> None:
    text = "/* a\n b */ assign x = 1; // fine\nassign y = 2; // TODO (#3)\n"
    assert cc.excuse_problems("a.sv", text) == []
    assert cc.excuse_problems("a.sv", "/* a */ assign x = 1;\nTODO_q = 1;\n") == []


def test_a_block_comment_opener_inside_a_string_is_not_a_comment() -> None:
    assert cc.excuse_problems("a.sv", 'initial $display("/* TODO");\n') == []


def test_a_template_slash_comment_and_a_yaml_file_are_checked() -> None:
    assert cc.excuse_problems("i.sv.j2", "  {{ x }} // HACK (#1)\n") == []
    assert cc.excuse_problems("i.sv.j2", "  {{ x }} // HACK\n") == [_msg("i.sv.j2", 1, "HACK")]
    assert cc.excuse_problems("m.yaml", "k: v  # for now\n") == [_msg("m.yaml", 1, "for now")]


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


@pytest.mark.parametrize(
    "written",
    [
        'ADR-12, "Alpha entry"',
        'ADR-0001: "Alpha entry"',
        'ADR-0001 "Alpha entry"',
        'ADR-0001,"Alpha entry"',
        "ADR-0001, \u201cAlpha entry\u201d",
        "ADR-00012, 'Alpha entry'",
        'ADR-0001, "Alpha entry',
    ],
)
def test_a_malformed_pointer_fails_with_a_one_line_message(tmp_path: Path, written: str) -> None:
    root = _adr_root(tmp_path)
    assert cc.pointer_problems(f"# {written}\n", "a.py", root) == [
        f"a.py:1: malformed ADR pointer '{written}': write ADR-NNNN, \"<entry title>\" on one line"
    ]


def test_a_pointer_title_wrapped_onto_the_next_line_fails_on_the_first_line(
    tmp_path: Path,
) -> None:
    root = _adr_root(tmp_path)
    assert cc.pointer_problems('# ADR-0001, "Alpha\n# entry"\n', "a.py", root) == [
        "a.py:1: malformed ADR pointer 'ADR-0001, \"Alpha': "
        'write ADR-NNNN, "<entry title>" on one line'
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


def test_a_readme_without_a_row_for_an_adr_file_fails(tmp_path: Path) -> None:
    root = _adr_root(tmp_path)
    (root / "docs" / "adr" / "0002-second.md").write_text("# ADR-0002\n\n## Gamma\n", "utf-8")
    assert cc.readme_problems(root) == [
        "docs/adr/README.md: the table has no row for 0002-second.md: add one"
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
    assert capsys.readouterr().out == ""
    assert cc.main([str(src), "--root", str(root), "--all-cited"]) == 1
    assert capsys.readouterr().out == (
        'docs/adr/0001-first.md: entry "Beta entry" is cited nowhere: point the code at it or '
        "remove it\n"
    )


def test_a_file_that_is_not_utf8_is_one_problem_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _adr_root(tmp_path)
    src = tmp_path / "latin1.py"
    src.write_bytes(b"x = 1  # caf\xe9\n")
    assert cc.main([str(src), "--root", str(root)]) == 1
    assert capsys.readouterr().out == f"{src}: not UTF-8: comments cannot be checked\n"


def test_a_file_with_crlf_line_endings_is_read_correctly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _adr_root(tmp_path)
    src = tmp_path / "a.sv"
    src.write_bytes(b"assign a = 1; // fine\r\nassign b = 2; // TODO\r\n")
    assert cc.main([str(src), "--root", str(root)]) == 1
    assert capsys.readouterr().out == _msg(str(src), 2, "TODO") + "\n"


def _git_repo(tmp_path: Path) -> Path:
    """A throwaway repository with one file per FILE_SET kind and some excluded ones."""
    root = _adr_root(tmp_path)
    files = {
        "a.py": '# ADR-0001, "Alpha entry"\n# TODO\n',
        "b.sv": 'assign a = 4\'b0; // ADR-0001, "Beta entry"\n// HACK\n',
        "c.yaml": "k: v  # FIXME\n",
        "d.sv.j2": "// XXX\n",
        "src/hdl_bag/rtl/vendor/v.sv": "// TODO\n",
        "src/hdl_bag/formal/vendor/v.sv": "// TODO\n",
        "tests/golden/g.yaml": "# TODO\n",
        "tests/configs/p1/x.ir.yaml": "# TODO\n",
        "docs/manual/examples/e.yaml": "# TODO\n",
        "examples/e.yaml": "# TODO\n",
        "notes.md": "TODO\n",
    }
    for name, body in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(body, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    return root


def test_repo_mode_lists_the_files_itself_and_implies_all_cited(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The script owns the file set: yaml and j2 are read, generated and vendored files are not."""
    root = _git_repo(tmp_path)
    assert cc.main(["--repo", "--root", str(root)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        _msg("a.py", 2, "TODO"),
        _msg("b.sv", 2, "HACK"),
        _msg("c.yaml", 1, "FIXME"),
        _msg("d.sv.j2", 1, "XXX"),
    ]


def test_explicit_files_cannot_be_combined_with_repo_mode() -> None:
    with pytest.raises(SystemExit):
        cc.main(["--repo", "a.py"])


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


def test_only_the_test_file_is_exempt_and_only_by_its_exact_repo_relative_path() -> None:
    root = REPO
    assert cc.is_exempt("tests/test_check_comments.py", root)
    assert cc.is_exempt(str(REPO / "tests" / "test_check_comments.py"), root)
    assert not cc.is_exempt("scripts/check_comments.py", root)
    assert not cc.is_exempt("other_tests/test_check_comments.py", root)
    assert not cc.is_exempt("x/tests/test_check_comments.py", root)


def test_the_script_passes_its_own_checks(capsys: pytest.CaptureFixture[str]) -> None:
    assert cc.main(["scripts/check_comments.py", "--root", str(REPO)]) == 0
    assert capsys.readouterr().out == ""


def test_the_file_set_reads_yaml_and_templates_and_skips_generated_and_vendored_files() -> None:
    for pattern in ("*.yaml", "*.j2", "*.sv", "*.py"):
        assert pattern in cc.FILE_SET
    for excluded in (
        "src/hdl_bag/rtl/vendor",
        "src/hdl_bag/formal/vendor",
        "tests/golden",
        "docs/manual/examples",
        "examples",
        "uv.lock",
    ):
        assert f":(exclude){excluded}" in cc.FILE_SET
    assert ":(exclude,glob)tests/configs/**/*.ir.yaml" in cc.FILE_SET


def test_the_repository_passes_its_own_comment_checks(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The same call as the Comment checks step of pr.yml and the command in AGENTS.md."""
    assert cc.main(["--repo"]) == 0, capsys.readouterr().out
