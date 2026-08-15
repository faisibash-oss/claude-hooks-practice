#!/usr/bin/env python3
"""
Robust pass/fail verdict parsing for gate scripts that wrap another
tool's output -- built to close gap #4: brittle string-matching that
misreads passing output as failing (and vice versa) depending on
incidental wording.

The naive approach -- searching the whole text blob for a loose keyword
like "fail" -- breaks in BOTH directions:
  - FALSE FAILURE: a passing run's output can still contain the word
    "fail" incidentally (e.g. "0 failures", "failsafe mode enabled").
  - FALSE PASS (the worse direction): a failing run might never use the
    exact keyword you're searching for at all (e.g. "2 broken", "1
    error" instead of "fail") -- so a real failure sails straight
    through the gate undetected.

The fix, in order of preference:
  1. Trust the tool's actual exit code. Most real test/lint tools set
     this correctly and it's completely unambiguous -- no text parsing
     needed at all.
  2. If you need more than a single pass/fail (e.g. per-check detail)
     and the tool supports a machine-readable output format, parse THAT
     instead of prose -- never infer a verdict from loose text search.
  3. If you're stuck with prose only (an older/custom tool with no JSON
     option and an unreliable exit code), require an ANCHORED, exact
     marker on its own line (e.g. "RESULT: PASS" / "RESULT: FAIL"),
     never a bare substring search anywhere in the whole blob.
"""
import json
import re

RESULT_LINE_RE = re.compile(r"^RESULT:\s*(PASS|FAIL)\s*$", re.MULTILINE)


def verdict_from_exit_code(exit_code: int) -> bool:
    """Preferred method: trust the tool's own exit code. 0 = pass."""
    return exit_code == 0


def verdict_from_json(json_text: str, key: str = "passed") -> bool:
    """Second choice: parse a machine-readable summary field, not prose."""
    data = json.loads(json_text)
    return bool(data[key])


def verdict_from_anchored_marker(text: str) -> bool:
    """
    Last resort for prose-only tools: require an EXACT, anchored marker
    line, not a loose substring search anywhere in the text. Still much
    safer than `"fail" in text.lower()`, because it can't be fooled by
    an incidental use of the word elsewhere in the output.
    """
    match = RESULT_LINE_RE.search(text)
    if not match:
        raise ValueError(
            "No anchored RESULT: PASS/FAIL marker found -- refusing to "
            "guess a verdict from unstructured prose."
        )
    return match.group(1) == "PASS"


def naive_verdict_from_text(text: str) -> bool:
    """
    THE BUG -- kept here on purpose so the test suite can demonstrate
    against it. Do not use this. Loose substring search anywhere in the
    whole text blob, which is exactly what makes gate scripts brittle.
    """
    return "fail" not in text.lower()
