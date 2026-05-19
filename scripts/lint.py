#!/usr/bin/env python
"""Run all linting checks and report results."""

import subprocess
import sys
from typing import NamedTuple


class CheckResult(NamedTuple):
    name: str
    passed: bool
    command: list[str]


def run_check(name: str, command: list[str]) -> CheckResult:
    """Run a linting check and return the result."""
    print(f"\n{'='*70}")
    print(f"▶ {' '.join(command)}")
    print(f"{'='*70}")

    result = subprocess.run(command, capture_output=False)
    passed = result.returncode == 0

    return CheckResult(name=name, passed=passed, command=command)


def main() -> None:
    """Run all linting checks."""
    checks = [
        CheckResult("isort", None, ["uv", "run", "isort", "src", "tests"]),
        CheckResult("black", None, ["uv", "run", "black", "src", "tests"]),
        CheckResult("ruff", None, ["uv", "run", "ruff", "check"]),
        CheckResult("ty", None, ["uv", "run", "ty", "check"]),
    ]

    results = []
    for check in checks:
        result = run_check(check.name, check.command)
        results.append(result)

    # Summary
    print(f"\n{'='*70}")
    print("SUMMARY")
    print(f"{'='*70}\n")

    passed_checks = [r for r in results if r.passed]
    failed_checks = [r for r in results if not r.passed]

    for result in results:
        status = "✅ PASS" if result.passed else "❌ FAIL"
        print(f"{status}  {result.name}")

    print()

    if failed_checks:
        print(f"❌ {len(failed_checks)} check(s) failed:\n")
        for result in failed_checks:
            print(f"  • {result.name}")
            print(f"    Command: {' '.join(result.command)}")
        print()
        sys.exit(1)
    else:
        print(f"✅ All {len(passed_checks)} checks passed!")
        sys.exit(0)


if __name__ == "__main__":
    main()
