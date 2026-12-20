"""The last job of CI (.github/workflows/ci.yml, job "ci-ok"): did every job succeed?

GitHub counts a required check that was skipped as passed. So one job always runs, and
this script decides for it. It fails for a job that failed, was cancelled, was skipped, or
is not in the results at all. Only "success" counts.

It reads two variables:
    NEEDS          the results of the jobs, as GitHub gives them: {"job": {"result": "..."}}
    EXPECTED_JOBS  the names of the jobs that must be there, separated by spaces
"""

import json
import os
import sys

SUCCESS = "success"


def problems(needs_json: str, expected: list[str]) -> list[str]:
    """Why CI has not passed. An empty list means: every expected job has succeeded."""
    if not expected:
        return ["no job is expected, so nothing was checked"]
    try:
        needs = json.loads(needs_json)
    except ValueError:
        return ["the results of the jobs cannot be read"]
    if not isinstance(needs, dict):
        return ["the results of the jobs cannot be read"]

    found = []
    # Also a job that nobody expects must have succeeded: it is in "needs" for a reason.
    for job in [*expected, *sorted(set(needs) - set(expected))]:
        entry = needs.get(job)
        result = entry.get("result") if isinstance(entry, dict) else None
        if result is None:
            found.append(f"{job}: no result. Is it in the list 'needs' of the job ci-ok?")
        elif result != SUCCESS:
            found.append(f"{job}: {result}")
    return found


def main() -> int:
    expected = os.environ.get("EXPECTED_JOBS", "").split()
    found = problems(os.environ.get("NEEDS", ""), expected)
    if found:
        sys.stdout.write("CI has NOT passed:\n" + "".join(f"  {line}\n" for line in found))
        return 1
    sys.stdout.write(f"CI passed: {', '.join(expected)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
