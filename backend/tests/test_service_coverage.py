"""Tests for the check that every service file is tested well enough (tools/service_coverage.py)."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from service_coverage import (
    SERVICES,
    load_report,
    main,
    name_of,
    read_percentages,
    service_files,
    too_low,
)


def report_of(**percentages: float) -> dict[str, Any]:
    """A coverage report in the JSON format of coverage.py. A key like `chat` is chat.py."""
    files = {}
    for name, percent in percentages.items():
        path = "src\\app\\services\\" + name.replace("__", "\\") + ".py"  # as on Windows
        files[path] = {"summary": {"percent_covered": percent}}
    return {"files": files}


def test_only_files_below_app_services_are_service_files() -> None:
    assert name_of("src/app/services/chat.py") == "chat.py"
    assert name_of("src\\app\\services\\agent\\tools.py") == "agent/tools.py"  # Windows
    assert name_of("/work/backend/src/app/services/agent/tools.py") == "agent/tools.py"
    assert name_of("src/app/repositories/chat.py") is None
    assert name_of("src/app/services.py") is None


def test_each_file_counts_alone_and_a_good_total_does_not_hide_a_bad_file() -> None:
    report = report_of(chat=100, llm=100, auth=100, documents=79.99, agent__tools=80)
    report["files"]["src\\app\\main.py"] = {"summary": {"percent_covered": 3}}  # no service

    percentages = read_percentages(report, [])

    assert percentages == {
        "agent/tools.py": 80,
        "auth.py": 100,
        "chat.py": 100,
        "documents.py": 79.99,
        "llm.py": 100,
    }
    assert too_low(percentages, 80) == ["documents.py"]  # 80 itself is enough
    assert too_low(percentages, 100) == ["agent/tools.py", "documents.py"]
    assert too_low(percentages, 0) == []


def test_file_that_no_test_has_loaded_counts_as_zero() -> None:
    percentages = read_percentages(report_of(chat=95), ["chat.py", "forgotten.py"])

    assert percentages == {"chat.py": 95, "forgotten.py": 0}
    assert too_low(percentages, 80) == ["forgotten.py"]


def test_every_real_service_file_is_looked_at() -> None:
    found = service_files()

    assert {"chat.py", "documents.py", "ingestion.py", "agent/service.py"} <= set(found)
    assert all((SERVICES / name).is_file() for name in found)
    assert all(name_of(SERVICES / name) == name for name in found)


SAMPLE = """
import runpy, sys
folder = sys.argv[1]
well = runpy.run_path(folder + "/well.py")
badly = runpy.run_path(folder + "/badly.py")
well["double"](2)
badly["sign"](-1)
"""


def measure(tmp_path: Path) -> Path:
    """Run two tiny "services" under coverage, as pytest --cov does. Returns the data file.

    In a process of its own: a second measurement inside this one would switch off the
    measurement of the test run itself.
    """
    package = tmp_path / "app" / "services"
    package.mkdir(parents=True)
    (package / "well.py").write_text("def double(x):\n    return x * 2\n")
    (package / "badly.py").write_text(
        "def sign(x):\n"
        "    if x < 0:\n"
        "        return -1\n"
        "    if x == 0:\n"
        "        return 0\n"
        "    if x > 100:\n"
        "        return 2\n"
        "    return 1\n"
    )
    script = tmp_path / "use_them.py"
    script.write_text(SAMPLE)
    data_file = tmp_path / ".coverage"
    command = [sys.executable, "-m", "coverage", "run", "--branch", "--rcfile", os.devnull]
    command += ["--data-file", str(data_file), "--source", str(package), str(script), str(package)]
    # Without the variables with which pytest-cov would join this run to the outer one.
    plain = {name: value for name, value in os.environ.items() if not name.startswith("COV")}
    subprocess.run(command, check=True, cwd=tmp_path, env=plain, timeout=60)  # noqa: S603
    return data_file


def test_real_coverage_data_is_read_and_a_badly_tested_file_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_file = measure(tmp_path)
    monkeypatch.setattr("service_coverage.service_files", lambda: ["well.py", "badly.py"])

    percentages = read_percentages(load_report(data_file), ["well.py", "badly.py"])
    assert percentages["well.py"] == 100
    assert 25 < percentages["badly.py"] < 35  # 3 of 8 lines and 1 of 6 branches

    assert main(["--data-file", str(data_file)]) == 1
    output = capsys.readouterr().out
    assert "badly.py   <-- too low" in output
    assert "FAIL: 1 of 2 service files are below 80%: badly.py" in output
    # With a lower limit the same data passes.
    assert main(["--data-file", str(data_file), "--min", "25"]) == 0
    assert "OK: all 2 service files have 25% or more" in capsys.readouterr().out


def test_missing_coverage_data_is_an_error_and_not_a_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--data-file", str(tmp_path / "nothing")]) == 2

    captured = capsys.readouterr()
    assert "Run the tests first" in captured.err
    assert "OK" not in captured.out
