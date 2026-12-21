"""Rules that the CI workflow must keep. The file is read, GitHub is not needed.

The repository is public, so anybody can open a pull request that runs the workflow. A
change that gives it a secret, a token that can write, or an action that is named only by
a tag fails here. So does a change that lets the last job pass although another failed.
"""

import json
import re
from pathlib import Path
from typing import Any

import ci_gate
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
WORKFLOW: dict[Any, Any] = yaml.safe_load(TEXT)
# YAML 1.1 reads the bare word `on` as the value true. GitHub reads it as a name.
TRIGGERS: dict[str, Any] = WORKFLOW[True]
JOBS: dict[str, dict[str, Any]] = WORKFLOW["jobs"]
ALL = sorted(JOBS)
GATE = "ci-ok"
CHECKS = sorted(set(JOBS) - {GATE})


def steps_of(name: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = JOBS[name]["steps"]
    return steps


def test_jobs_are_the_expected_ones() -> None:
    assert set(CHECKS) == {
        "backend-quality",
        "backend-tests",
        "frontend",
        "frontend-e2e",
        "production-images",
    }


# --- Who may start it, and what it may do ---


def test_runs_on_pull_requests_and_main_and_by_hand_only() -> None:
    assert TRIGGERS == {
        "pull_request": None,
        "push": {"branches": ["main"]},
        "workflow_dispatch": None,
    }
    # These two run with rights of the repository on code or events of strangers.
    code = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))
    assert "pull_request_target" not in code
    assert "workflow_run" not in code


def test_token_can_only_read_the_code() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read"}
    for name in ALL:
        assert "permissions" not in JOBS[name], f"{name} must not ask for more"


def test_no_secret_is_used() -> None:
    # Inside ${{ ... }} is the only place where a workflow can read a secret.
    expressions = re.findall(r"\$\{\{(.*?)\}\}", TEXT)
    assert expressions
    assert not any("secrets" in expression for expression in expressions)
    assert "secrets: inherit" not in TEXT
    assert "github.token" not in TEXT
    assert "GITHUB_TOKEN" not in TEXT


def test_nothing_is_pushed_or_deployed() -> None:
    assert "docker login" not in TEXT
    assert "docker push" not in TEXT
    for name in ALL:
        for step in steps_of(name):
            if "build-push-action" in step.get("uses", ""):
                assert step["with"]["push"] is False
                assert step["with"]["load"] is True


def test_every_action_is_named_by_its_checksum_with_the_version_beside_it() -> None:
    lines = [line.strip() for line in TEXT.splitlines() if "uses:" in line]

    assert lines
    for line in lines:
        assert re.search(r"uses: [\w.-]+/[\w.-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$", line), line


def test_checkout_does_not_keep_the_token() -> None:
    for name in ALL:
        checkouts = [step for step in steps_of(name) if "actions/checkout" in step.get("uses", "")]
        assert len(checkouts) == 1, name
        assert checkouts[0]["with"] == {"persist-credentials": False}
        assert steps_of(name)[0] is checkouts[0]


def test_made_up_values_do_not_look_like_real_keys() -> None:
    """The pre-commit hook blocks text that looks like a real OpenAI key."""
    assert not re.search(r"sk-[A-Za-z0-9_-]{20,}", TEXT)
    assert "sk-ci-not-real" in TEXT


# --- Every job ---


@pytest.mark.parametrize("name", ALL)
def test_job_has_a_fixed_machine_and_a_time_limit(name: str) -> None:
    job = JOBS[name]

    # "ubuntu-latest" changes by itself one day, and the tools on it with it.
    assert job["runs-on"] == "ubuntu-24.04"
    assert 0 < job["timeout-minutes"] <= 45


@pytest.mark.parametrize("name", ALL)
def test_job_cannot_hide_a_failure(name: str) -> None:
    """With continue-on-error, a failed step or job counts as passed."""
    assert "continue-on-error" not in JOBS[name]
    for step in steps_of(name):
        assert "continue-on-error" not in step, step.get("name")


AFTER_FAILED_UNIT_TESTS = "${{ success() || steps.unit.conclusion == 'failure' }}"


def test_steps_are_skipped_for_known_reasons_only() -> None:
    """A step with a condition can be skipped without anybody noticing. Three are known:
    logs after a failure, cleaning up in any case, and going on after failed unit tests."""
    conditions = {
        (name, step.get("name"), step["if"])
        for name in ALL
        for step in steps_of(name)
        if "if" in step
    }

    assert {condition for _, _, condition in conditions} == {
        "failure()",
        "always()",
        AFTER_FAILED_UNIT_TESTS,
    }
    assert {(name, step) for name, step, condition in conditions if "unit" in condition} == {
        ("backend-tests", "Start PostgreSQL, Redis and ChromaDB"),
        ("backend-tests", "Create the tables for the API and the worker"),
        ("backend-tests", "Start the API and the worker"),
        ("backend-tests", "Integration tests"),
    }
    # Whatever checks something must not be one of them, except those two.
    for name, step, condition in conditions:
        if condition in ("failure()", "always()"):
            assert step is not None
            assert re.search(r"^Logs|^State|^Remove|^Stop|^Test report", step), (name, step)


@pytest.mark.parametrize("name", CHECKS)
def test_job_is_never_skipped_on_purpose(name: str) -> None:
    assert "if" not in JOBS[name]
    assert "needs" not in JOBS[name]  # side by side: one failure does not hide another


def test_old_runs_of_a_pull_request_are_stopped_but_never_runs_on_main() -> None:
    assert WORKFLOW["concurrency"] == {
        "group": "ci-${{ github.event.pull_request.number || github.ref }}",
        "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
    }


# --- The last job ---


def test_last_job_always_runs_and_waits_for_every_other_job() -> None:
    gate = JOBS[GATE]

    assert gate["if"] == "${{ always() }}"
    assert sorted(gate["needs"]) == CHECKS


def test_last_job_hands_the_results_to_the_script() -> None:
    last = steps_of(GATE)[-1]

    assert last["run"] == "python3 backend/tools/ci_gate.py"
    assert last["env"]["NEEDS"] == "${{ toJSON(needs) }}"
    assert sorted(last["env"]["EXPECTED_JOBS"].split()) == CHECKS
    assert "if" not in last


def results(**changed: str) -> str:
    """What GitHub gives the last job: every job succeeded, except the ones named."""
    needs = {name: {"result": "success", "outputs": {}} for name in CHECKS}
    for name, result in changed.items():
        needs[name.replace("_", "-")] = {"result": result, "outputs": {}}
    return json.dumps(needs)


def test_gate_passes_when_every_job_succeeded() -> None:
    assert ci_gate.problems(results(), CHECKS) == []


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped", "", "neutral"])
def test_gate_fails_for_every_result_that_is_not_success(result: str) -> None:
    assert ci_gate.problems(results(backend_tests=result), CHECKS) == [f"backend-tests: {result}"]


def test_gate_names_every_job_that_did_not_succeed() -> None:
    found = ci_gate.problems(results(frontend="failure", production_images="cancelled"), CHECKS)

    assert found == ["frontend: failure", "production-images: cancelled"]


def test_gate_fails_for_a_job_that_is_missing_from_the_results() -> None:
    needs = json.loads(results())
    del needs["frontend-e2e"]

    found = ci_gate.problems(json.dumps(needs), CHECKS)

    assert len(found) == 1
    assert found[0].startswith("frontend-e2e: no result")


def test_gate_fails_for_a_failed_job_that_nobody_expected() -> None:
    assert ci_gate.problems(results(new_job="failure"), CHECKS) == ["new-job: failure"]


@pytest.mark.parametrize("broken", ["", "not json", "[]", "null", '"success"', "{}"])
def test_gate_fails_if_the_results_cannot_be_read(broken: str) -> None:
    assert ci_gate.problems(broken, CHECKS) != []


def test_gate_fails_if_no_job_is_expected() -> None:
    assert ci_gate.problems(results(), []) != []


def test_gate_ends_with_an_error_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("EXPECTED_JOBS", " ".join(CHECKS))

    monkeypatch.setenv("NEEDS", results())
    assert ci_gate.main() == 0
    assert "CI passed" in capsys.readouterr().out

    monkeypatch.setenv("NEEDS", results(backend_quality="skipped"))
    assert ci_gate.main() == 1
    assert "backend-quality: skipped" in capsys.readouterr().out

    monkeypatch.delenv("NEEDS")
    assert ci_gate.main() == 1


# --- The jobs do what the Makefile does ---


def commands_of(name: str) -> str:
    return "\n".join(step.get("run", "") for step in steps_of(name))


def test_backend_quality_runs_the_commands_of_make_lint() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    commands = commands_of("backend-quality")

    for tool in (
        "ruff check --config pyproject.toml . ../evals ../finetune ../sample_data",
        "ruff format --check --config pyproject.toml . ../evals ../finetune ../sample_data",
        "mypy",
    ):
        assert f"$(UV) {tool}" in makefile
        assert f"uv run {tool}" in commands
    assert "uv sync --locked" in commands


def test_backend_tests_ask_for_80_percent_of_both_kinds_of_tests_together() -> None:
    runs = [step["run"] for step in steps_of("backend-tests") if "run" in step]
    unit = runs.index("uv run pytest --cov")
    infra = runs.index("make infra")
    integration = runs.index("uv run pytest --cov --cov-append -m integration")
    services = runs.index("uv run python tools/service_coverage.py --min 80")

    tables = runs.index("uv run alembic upgrade head")
    stack = runs.index("make up-backend")

    assert unit < infra < tables < stack < integration < services
    assert any("apt-get install" in run and "ffmpeg" in run for run in runs)
    # The limit for the total is the one of pyproject.toml. Nothing here lowers it for
    # the step that has the data of all tests.
    assert "fail_under = 80" in (ROOT / "backend/pyproject.toml").read_text(encoding="utf-8")
    assert not any("fail-under" in run or "fail_under" in run for run in runs)


def test_report_of_failed_browser_tests_is_kept_for_a_week() -> None:
    upload = steps_of("frontend-e2e")[-1]
    config = (ROOT / "frontend/playwright.config.ts").read_text(encoding="utf-8")

    assert upload["if"] == "failure()"
    assert "actions/upload-artifact@" in upload["uses"]
    # The folder where Playwright writes, as playwright.config.ts names it.
    assert upload["with"]["path"] == "frontend/node_modules/.tmp/e2e"
    assert "outputDir: 'node_modules/.tmp/e2e'" in config
    assert upload["with"]["include-hidden-files"] is True
    assert upload["with"]["retention-days"] == 7


def test_browser_tests_are_never_repeated_until_they_pass() -> None:
    """A test that fails one time in ten has a reason. Trying again would hide it."""
    config = (ROOT / "frontend/playwright.config.ts").read_text(encoding="utf-8")

    assert "retries" not in config
    assert "--retries" not in commands_of("frontend-e2e")


def test_integration_tests_get_the_running_api_and_worker_that_two_of_them_ask() -> None:
    """tests/integration/test_health_endpoint.py asks the API on port 8000, and
    test_worker_queue.py gives the worker a job. Without the two containers they fail."""
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    command = makefile.split("\nup-backend:\n")[1].splitlines()[0]
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))

    assert command.split()[:6] == ["docker", "compose", "up", "--build", "--detach", "--wait"]
    assert command.split()[6:] == ["postgres", "redis", "chroma", "api", "worker"]
    assert compose["services"]["api"]["ports"] == ["127.0.0.1:8000:8000"]
    assert "healthcheck" in compose["services"]["api"]
    assert "healthcheck" in compose["services"]["worker"]  # --wait waits for these


def test_tables_are_made_in_the_database_of_the_stack_and_not_in_the_one_of_the_tests() -> None:
    step = next(
        s for s in steps_of("backend-tests") if s.get("run") == "uv run alembic upgrade head"
    )
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    conftest = (ROOT / "backend/tests/integration/conftest.py").read_text(encoding="utf-8")

    url = step["env"]["DATABASE_URL"]
    assert url == "postgresql+asyncpg://documind:documind@127.0.0.1:5433/documind"
    # The same login and name that docker-compose.yml uses when nothing else is set.
    for default in ("${POSTGRES_USER:-documind}", "${POSTGRES_PASSWORD:-documind}"):
        assert default in compose
    assert "${POSTGRES_DB:-documind}" in compose
    assert "127.0.0.1:5433:5432" in compose
    assert "documind_test" in conftest
    assert step["env"]["REDIS_URL"] == "redis://127.0.0.1:6379/0"


def test_frontend_jobs_run_lint_tests_build_and_the_browser_tests() -> None:
    assert [step["run"] for step in steps_of("frontend") if "run" in step] == [
        "npm ci",
        "npm run lint",
        "npm test",
        "npm run build",
    ]
    assert "npm run test:e2e" in commands_of("frontend-e2e")


def test_tools_have_the_versions_of_the_project() -> None:
    dockerfile = (ROOT / "backend/Dockerfile.prod").read_text(encoding="utf-8")
    uv_version = re.search(r"ghcr\.io/astral-sh/uv:([0-9.]+)@", dockerfile)
    assert uv_version is not None

    for name in ("backend-quality", "backend-tests"):
        setup = next(step for step in steps_of(name) if "setup-uv" in step.get("uses", ""))
        assert setup["with"]["version"] == uv_version.group(1)
    for name in ("frontend", "frontend-e2e"):
        setup = next(step for step in steps_of(name) if "setup-node" in step.get("uses", ""))
        assert setup["with"]["node-version"] == "24"
        assert setup["with"]["cache-dependency-path"] == "frontend/package-lock.json"


def test_images_are_built_as_the_compose_file_builds_them() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
    wanted = set()
    for service in compose["services"].values():
        if "build" in service:
            build = service["build"]
            folder = build["context"].removeprefix("./")
            image = service["image"].replace("${IMAGE_TAG:-prod}", "prod")
            wanted.add((folder, f"{folder}/{build.get('dockerfile', 'Dockerfile')}", image))

    built = {
        (step["with"]["context"], step["with"]["file"], step["with"]["tags"])
        for step in steps_of("production-images")
        if "build-push-action" in step.get("uses", "")
    }

    assert built == wanted
    assert len(built) == 3


def test_production_job_checks_nginx_then_starts_and_asks_the_stack() -> None:
    runs = [step["run"] for step in steps_of("production-images") if "run" in step]
    proxy = next(i for i, run in enumerate(runs) if "proxy_check.py check" in run)
    start = runs.index("make prod-up")
    smoke = next(i for i, run in enumerate(runs) if run.startswith("sh deploy/smoke.sh"))

    assert proxy < start < smoke
    # The stack must run the images that were just built, never build others.
    assert "--no-build" in (ROOT / "Makefile").read_text(encoding="utf-8").split("prod-up:")[1]


# --- Dependabot ---


def test_dependabot_looks_monthly_at_actions_and_images_only() -> None:
    config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))
    updates = {entry["package-ecosystem"]: entry for entry in config["updates"]}

    assert config["version"] == 2
    assert set(updates) == {"github-actions", "docker", "docker-compose"}
    for entry in updates.values():
        assert entry["schedule"] == {"interval": "monthly"}
    assert set(updates["docker"]["directories"]) == {
        "/backend",
        "/frontend",
        "/deploy/chroma",
        "/deploy/caddy",
    }


def ignored_by_dependabot(ecosystem: str) -> list[dict[str, Any]]:
    config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))
    (entry,) = [e for e in config["updates"] if e["package-ecosystem"] == ecosystem]
    rules: list[dict[str, Any]] = entry["ignore"]
    return rules


def test_dependabot_leaves_the_image_of_the_local_model_to_a_person() -> None:
    """The tag is a nightly build and CI never starts it: a green check would prove nothing."""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    llama = compose["services"]["llama"]

    # The rule names exactly the image of that service, without the registry and the tag.
    image = llama["image"].removeprefix("ghcr.io/").split(":")[0]
    assert image == "ggml-org/llama.cpp"
    # No update-types: every update of it is ignored, also a new checksum.
    assert {"dependency-name": image} in ignored_by_dependabot("docker-compose")
    # It stays pinned and optional, so nothing changes it by itself.
    assert re.search(r"@sha256:[0-9a-f]{64}$", llama["image"])
    assert llama["profiles"] == ["local"]
    # Where a person finds how to update it.
    readme = (ROOT / "finetune/README.md").read_text(encoding="utf-8")
    assert "### The version of llama-server" in readme


def test_dependabot_ignores_nothing_else_than_before() -> None:
    """One rule was added for the local model. All others are what they were."""
    assert ignored_by_dependabot("docker") == [
        {
            "dependency-name": "python",
            "update-types": ["version-update:semver-major", "version-update:semver-minor"],
        },
        {"dependency-name": "node", "update-types": ["version-update:semver-major"]},
        {"dependency-name": "chromadb/chroma"},
        {"dependency-name": "astral-sh/uv"},
    ]
    assert ignored_by_dependabot("docker-compose") == [
        {"dependency-name": "*", "update-types": ["version-update:semver-major"]},
        {"dependency-name": "python", "update-types": ["version-update:semver-minor"]},
        {"dependency-name": "chromadb/chroma"},
        {"dependency-name": "ggml-org/llama.cpp"},
    ]
