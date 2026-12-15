# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The hdl-bag Authors
"""The checks import the reference model at the top, and hdl_bag.ir imports the checks (resolve
takes a CheckResult). Whichever a program imports first must work (D135)."""

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "module", ["hdl_bag.checks", "hdl_bag.refmodel", "hdl_bag.ir", "hdl_bag.bursts", "hdl_bag.cli"]
)
def test_each_package_imports_first_in_a_fresh_interpreter(module: str) -> None:
    """A runtime import of hdl_bag.ir in the reference model or bursts would make importing
    hdl_bag.checks first fail: resolve would ask for CheckResult before the checks define it."""
    run = subprocess.run([sys.executable, "-c", f"import {module}"], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
