"""Rules for the workflow that builds the images on ARM. It is started by hand only.

The same safety rules as for ci.yml (test_ci_workflow.py): no secret, a token that can
only read, actions named by checksum, nothing pushed.
"""

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / ".github/workflows/arm-images.yml").read_text(encoding="utf-8")
CI = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
WORKFLOW: dict[Any, Any] = yaml.safe_load(TEXT)
# YAML 1.1 reads the bare word `on` as the value true. GitHub reads it as a name.
TRIGGERS: dict[str, Any] = WORKFLOW[True]
JOBS: dict[str, dict[str, Any]] = WORKFLOW["jobs"]
STEPS: list[dict[str, Any]] = JOBS["arm-images"]["steps"]
RUNS = [step["run"] for step in STEPS if "run" in step]
BUILDS = [step for step in STEPS if "build-push-action" in step.get("uses", "")]


def test_it_runs_only_when_somebody_starts_it() -> None:
    """Not for pull requests: then it would be one more check that everybody waits for."""
    assert TRIGGERS == {"workflow_dispatch": None}
    assert set(JOBS) == {"arm-images"}


def test_token_can_only_read_the_code_and_no_secret_is_used() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert "permissions" not in JOBS["arm-images"]
    # Inside ${{ ... }} is the only place where a workflow can read a secret. None is here.
    assert "${{" not in TEXT
    assert "secrets: inherit" not in TEXT
    assert "github.token" not in TEXT
    assert "GITHUB_TOKEN" not in TEXT


def test_nothing_is_pushed_or_deployed() -> None:
    assert "docker login" not in TEXT
    assert "docker push" not in TEXT
    assert "ssh" not in TEXT
    for step in BUILDS:
        assert step["with"]["push"] is False
        assert step["with"]["load"] is True


def test_every_action_is_named_by_checksum_and_is_one_that_ci_uses() -> None:
    lines = [line.strip().removeprefix("- ") for line in TEXT.splitlines() if "uses:" in line]

    assert lines
    for line in lines:
        assert re.search(r"uses: [\w.-]+/[\w.-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$", line), line
        # The same version as in CI, so Dependabot keeps both files in step.
        assert line in CI, line


def test_checkout_comes_first_and_does_not_keep_the_token() -> None:
    assert "actions/checkout" in STEPS[0]["uses"]
    assert STEPS[0]["with"] == {"persist-credentials": False}


def test_machine_is_fixed_is_arm_and_has_a_time_limit() -> None:
    job = JOBS["arm-images"]

    assert job["runs-on"] == "ubuntu-24.04-arm"
    assert 0 < job["timeout-minutes"] <= 45
    # A job on the wrong machine would prove nothing, so it checks that itself.
    assert 'test "$(uname -m)" = aarch64' in RUNS[0]


def test_no_step_can_hide_a_failure() -> None:
    assert "continue-on-error" not in TEXT
    conditions = {step["if"] for step in STEPS if "if" in step}
    assert conditions == {"failure()", "always()"}


def test_all_images_of_both_compose_files_are_built_as_compose_builds_them() -> None:
    wanted = set()
    for file in ("docker-compose.prod.yml", "docker-compose.demo.yml"):
        compose = yaml.safe_load((ROOT / file).read_text(encoding="utf-8"))
        for service in compose["services"].values():
            if "build" in service:
                build = service["build"]
                folder = build["context"].removeprefix("./")
                image = service["image"].replace("${IMAGE_TAG:-prod}", "prod")
                wanted.add((folder, f"{folder}/{build.get('dockerfile', 'Dockerfile')}", image))

    built = {
        (step["with"]["context"], step["with"]["file"], step["with"]["tags"]) for step in BUILDS
    }

    assert built == wanted
    assert len(built) == 4


def test_caches_of_arm_never_mix_with_the_ones_of_ci() -> None:
    for step in BUILDS:
        scope = step["with"]["cache-from"].removeprefix("type=gha,scope=")
        assert scope.startswith("arm-"), scope
        assert step["with"]["cache-to"] == f"type=gha,scope={scope},mode=max"
        assert f"scope={scope}" not in CI


def test_stack_is_started_asked_and_always_stopped() -> None:
    start = RUNS.index("make demo-up")
    smoke = RUNS.index("make demo-smoke")
    https = next(i for i, run in enumerate(RUNS) if "https://localhost/healthz" in run)
    stop = RUNS.index("make demo-down")

    assert start < smoke < https < stop
    assert STEPS[-1] == {"name": "Stop the demo stack", "if": "always()", "run": "make demo-down"}


def test_settings_are_the_ones_of_the_demo_with_made_up_secrets() -> None:
    settings = next(run for run in RUNS if "cp .env.demo.example .env.demo" in run)

    # Caddy signs a certificate for this name itself and asks nobody outside.
    assert "DEMO_DOMAIN=localhost" in settings
    assert "make_secrets.py secrets" in settings
    assert "sk-ci-not-real" in settings
    assert not re.search(r"sk-[A-Za-z0-9_-]{20,}", TEXT)


def test_password_of_the_check_account_is_made_up_in_the_run_and_not_an_argument() -> None:
    account = next(run for run in RUNS if "app.manage create-account" in run)

    assert "$RANDOM" in account
    assert "< password.txt" in account
    assert "--password" not in account
    assert "@example.com" in account  # a name that belongs to nobody
