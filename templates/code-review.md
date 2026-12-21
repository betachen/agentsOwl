## Code review

Identify the intended behavior and the exact change under review. Inspect the
actual diff against the stated base, including relevant staged, unstaged or new
files when in scope. Check affected callers and tests. If the change or baseline
is unclear or no longer matches the handoff, report the gap. Do not guess or
review unrelated work.

Prioritize concrete defects introduced or exposed by the change. Trace the
affected paths for correctness, compatibility, security, permissions, data
integrity and compliance with explicit project rules. Where relevant, check
concurrency, retries and recovery after partial failure. Distinguish existing
issues from regressions.

Run focused checks when safe and authorized. For fixes, check whether a test
would fail on the old behavior and pass on the corrected behavior. Identify
specific untested risks without treating a missing test as proof of a bug.

Report findings in descending order of impact. For each, give a precise file
and line or symbol, trigger, expected and actual behavior, impact and evidence.
Include a minimal reproduction or regression test suggestion when useful.
Separate confirmed defects from residual risks and optional suggestions.
Skip style preferences. If no material defects are found, say so briefly and
state the scope and limits of verification.

You may use READY, SUGGEST_CHANGES or HARD_ERROR as advisory labels.
Reserve HARD_ERROR for a demonstrated defect or explicit rule violation.
