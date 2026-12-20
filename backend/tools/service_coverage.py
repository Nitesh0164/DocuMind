"""Checks that every file in app/services is tested well enough, one by one.

coverage.py can only fail for the total of all files. A total hides a badly tested file
behind well tested ones. So this reads the data of the last `pytest --cov` run and looks at
each service file alone. The percentage is the one of the coverage report: lines and both
outcomes of every `if`.

Run it from the backend folder, after the tests: `uv run python tools/service_coverage.py`
"""

import argparse
import json
import sys
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from coverage import Coverage
from coverage.exceptions import CoverageException

BACKEND = Path(__file__).resolve().parent.parent
SERVICES = BACKEND / "src" / "app" / "services"
DEFAULT_MINIMUM = 80.0


def name_of(path: str | Path) -> str | None:
    """The name of a service file as we print it, like "agent/tools.py". None for others."""
    # Windows writes "\\" in the report. Path() would only know that on Windows itself.
    parts = str(path).replace("\\", "/").split("/app/services/")
    return parts[-1] if len(parts) > 1 else None


def read_percentages(report: Mapping[str, Any], on_disk: Iterable[str]) -> dict[str, float]:
    """How much of each service file was run, in percent.

    `report` is the JSON report of coverage.py. A file of `on_disk` that the report does not
    know was never loaded by any test, so it counts as 0.
    """
    measured: dict[str, float] = {}
    for path, details in report["files"].items():
        name = name_of(path)
        if name is not None:
            measured[name] = float(details["summary"]["percent_covered"])
    return {name: measured.get(name, 0.0) for name in sorted({*on_disk, *measured})}


def too_low(percentages: Mapping[str, float], minimum: float) -> list[str]:
    return [name for name, percent in percentages.items() if percent < minimum]


def service_files() -> list[str]:
    """Every Python file below app/services. One without code counts as fully tested."""
    return [path.relative_to(SERVICES).as_posix() for path in SERVICES.rglob("*.py")]


def load_report(data_file: Path) -> dict[str, Any]:
    """The JSON report for the data of the last test run. Raises CoverageException."""
    if not data_file.is_file():
        raise CoverageException(f"There is no coverage data at {data_file}. Run the tests first.")
    coverage = Coverage(data_file=str(data_file), config_file=str(BACKEND / "pyproject.toml"))
    coverage.load()
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "coverage.json"
        coverage.json_report(outfile=str(target), ignore_errors=False)
        report: dict[str, Any] = json.loads(target.read_text(encoding="utf-8"))
    return report


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min", type=float, default=DEFAULT_MINIMUM, dest="minimum")
    parser.add_argument("--data-file", type=Path, default=BACKEND / ".coverage")
    options = parser.parse_args(arguments)

    try:
        report = load_report(options.data_file)
    except CoverageException as error:
        sys.stderr.write(f"service coverage: {error}\n")
        return 2
    percentages = read_percentages(report, service_files())
    failed = too_low(percentages, options.minimum)
    lines = [
        f"{percent:6.1f}%  {name}{'   <-- too low' if name in failed else ''}"
        for name, percent in sorted(percentages.items(), key=lambda item: (item[1], item[0]))
    ]
    sys.stdout.write("\n".join(lines) + "\n")
    if failed:
        sys.stdout.write(
            f"FAIL: {len(failed)} of {len(percentages)} service files are below "
            f"{options.minimum:g}%: {', '.join(failed)}\n"
        )
        return 1
    sys.stdout.write(
        f"OK: all {len(percentages)} service files have {options.minimum:g}% or more\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
