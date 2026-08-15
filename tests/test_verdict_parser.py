#!/usr/bin/env python3
"""
Proves two things about gap #4 (brittle verdict-parsing):
  1. The naive substring-search approach genuinely misreads real cases,
     in BOTH directions -- false failure AND false pass (the worse one,
     since it lets a real failure through the gate undetected).
  2. Each of the three more robust methods (exit code, JSON, anchored
     marker) gets every case right.

Pure Python, no OS-specific behavior -- should run identically on
Windows and Linux.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".claude", "hooks"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "fixtures"))

from verdict_parser import (
    naive_verdict_from_text,
    verdict_from_exit_code,
    verdict_from_json,
    verdict_from_anchored_marker,
)
from tricky_tool_outputs import CASES

PASS = 0
FAIL = 0


def check(label, got, expected):
    global PASS, FAIL
    if got == expected:
        print(f"PASS: {label}")
        PASS += 1
    else:
        print(f"FAIL: {label} (expected {expected}, got {got})")
        FAIL += 1


print("--- naive_verdict_from_text (THE BUG -- expected to get some of these WRONG) ---")
naive_wrong_count = 0
for case in CASES:
    got = naive_verdict_from_text(case["text"])
    expected = case["actually_passing"]
    if got != expected:
        print(
            f"CONFIRMED BUG: {case['name']} -- naive parser says "
            f"{'PASS' if got else 'FAIL'}, actually "
            f"{'PASS' if expected else 'FAIL'}"
        )
        naive_wrong_count += 1
    else:
        print(f"(naive happened to get this one right: {case['name']})")

if naive_wrong_count > 0:
    print(f"PASS: naive parser demonstrably wrong on {naive_wrong_count}/{len(CASES)} cases")
    PASS += 1
else:
    print("FAIL: expected the naive parser to get at least one case wrong")
    FAIL += 1

print("")
print("--- verdict_from_exit_code (fix #1 -- should get every case right) ---")
for case in CASES:
    check(f"{case['name']} (exit code)", verdict_from_exit_code(case["exit_code"]), case["actually_passing"])

print("")
print("--- verdict_from_json (fix #2 -- should get every case right) ---")
for case in CASES:
    check(f"{case['name']} (json)", verdict_from_json(case["json"]), case["actually_passing"])

print("")
print("--- verdict_from_anchored_marker (fix #3 -- should get every case right) ---")
for case in CASES:
    check(
        f"{case['name']} (anchored marker)",
        verdict_from_anchored_marker(case["text_with_marker"]),
        case["actually_passing"],
    )

print("")
print(f"{PASS} passed, {FAIL} failed")
sys.exit(0 if FAIL == 0 else 1)
