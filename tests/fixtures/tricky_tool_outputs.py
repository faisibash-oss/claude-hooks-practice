"""
Realistic-but-tricky fake tool outputs for testing verdict parsing.
Each case is genuinely ambiguous for a NAIVE keyword-search parser --
either because a passing run happens to contain the word "fail"
incidentally, or because a failing run never uses that exact word at all.
"""

CASES = [
    {
        "name": "plain_pass",
        "actually_passing": True,
        "exit_code": 0,
        "text": "Running test suite...\n42 examples, 0 failures\nAll green!",
        "text_with_marker": "Running test suite...\n42 examples, 0 failures\nAll green!\nRESULT: PASS",
        "json": '{"passed": true, "examples": 42, "failures": 0}',
    },
    {
        "name": "pass_mentions_fail_incidentally",
        "actually_passing": True,
        "exit_code": 0,
        "text": (
            "Running test suite...\n42 examples, 0 failures\n"
            "Failsafe mode: enabled\nNo regressions detected."
        ),
        "text_with_marker": (
            "Running test suite...\n42 examples, 0 failures\n"
            "Failsafe mode: enabled\nNo regressions detected.\nRESULT: PASS"
        ),
        "json": '{"passed": true, "examples": 42, "failures": 0, "failsafe_mode": true}',
    },
    {
        "name": "plain_fail",
        "actually_passing": False,
        "exit_code": 1,
        "text": "Running test suite...\n10 examples, 3 failures\nSee details above.",
        "text_with_marker": "Running test suite...\n10 examples, 3 failures\nSee details above.\nRESULT: FAIL",
        "json": '{"passed": false, "examples": 10, "failures": 3}',
    },
    {
        "name": "fail_without_the_word_fail",
        "actually_passing": False,
        "exit_code": 1,
        "text": (
            "Running test suite...\n10 examples, 3 broken, 1 error\n"
            "Suite did not complete successfully."
        ),
        "text_with_marker": (
            "Running test suite...\n10 examples, 3 broken, 1 error\n"
            "Suite did not complete successfully.\nRESULT: FAIL"
        ),
        "json": '{"passed": false, "examples": 10, "broken": 3, "errors": 1}',
    },
    {
        "name": "pass_mentions_error_word_benignly",
        "actually_passing": True,
        "exit_code": 0,
        "text": (
            "Running test suite...\n42 examples, 0 failures\n"
            "Verbose error-logging mode was left disabled for this run."
        ),
        "text_with_marker": (
            "Running test suite...\n42 examples, 0 failures\n"
            "Verbose error-logging mode was left disabled for this run.\nRESULT: PASS"
        ),
        "json": '{"passed": true, "examples": 42, "failures": 0}',
    },
]
