"""Rules that the production files must keep. No Docker is needed: the files are read.

A change that opens a port of the database, lets a container run as root or puts a secret
into a variable fails here, before anybody starts it.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE: dict[str, Any] = yaml.safe_load(
    (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
)
SERVICES: dict[str, dict[str, Any]] = COMPOSE["services"]
ALL = sorted(SERVICES)
# Runs once and ends.
ONE_SHOT = {"migrate"}
DATA_SERVICES = {"postgres", "redis", "chroma"}
# Images that we build ourselves. All others come from a registry.
OWN_IMAGES = {"documind-backend", "documind-frontend", "documind-chroma"}
# A variable with one of these words in its name may hold a secret.
SECRET_WORDS = ("SECRET", "PASSWORD", "KEY", "TOKEN", "DATABASE_URL", "REDIS_URL")
# Names that contain such a word but hold no secret. These two say where a secret is:
PATHS_TO_SECRETS = {"SECRETS_DIR", "POSTGRES_PASSWORD_FILE"}
# And these two say how long a login lasts.
LIFETIMES = {"ACCESS_TOKEN_MINUTES", "REFRESH_TOKEN_DAYS"}


def test_services_are_the_expected_ones() -> None:
    assert set(ALL) == {"postgres", "redis", "chroma", "migrate", "api", "worker", "frontend"}


def test_project_is_not_the_development_project() -> None:
    dev = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))

    assert COMPOSE["name"] == "documind-prod"
    assert COMPOSE["name"] != dev["name"]


def test_only_the_frontend_has_a_port_and_it_is_private_by_default() -> None:
    with_ports = {name for name, service in SERVICES.items() if "ports" in service}

    assert with_ports == {"frontend"}
    assert SERVICES["frontend"]["ports"] == [
        "${PUBLISH_ADDRESS:-127.0.0.1}:${PUBLISH_PORT:-8080}:8080"
    ]


@pytest.mark.parametrize("name", ALL)
def test_container_does_not_run_as_root(name: str) -> None:
    user = str(SERVICES[name].get("user", ""))

    assert re.fullmatch(r"[1-9]\d*:[1-9]\d*", user), f"{name} needs user: with numbers, not 0"


@pytest.mark.parametrize("name", ALL)
def test_container_is_locked_down(name: str) -> None:
    service = SERVICES[name]

    assert service.get("read_only") is True
    assert service.get("cap_drop") == ["ALL"]
    assert "cap_add" not in service
    assert service.get("security_opt") == ["no-new-privileges:true"]
    assert "privileged" not in service
    assert "mem_limit" in service
    assert "pids_limit" in service
    assert service["logging"]["options"] == {"max-size": "10m", "max-file": "5"}


@pytest.mark.parametrize("name", ALL)
def test_container_has_a_health_check_and_comes_back(name: str) -> None:
    service = SERVICES[name]

    if name in ONE_SHOT:
        assert service["restart"] == "no"
    else:
        assert service["restart"] == "unless-stopped"
        assert service["healthcheck"]["test"]


@pytest.mark.parametrize("name", ALL)
def test_image_is_named_exactly(name: str) -> None:
    image: str = SERVICES[name]["image"]
    repository = image.split(":")[0].split("@")[0]

    assert ":latest" not in image
    if repository in OWN_IMAGES:
        assert image == f"{repository}:${{IMAGE_TAG:-prod}}"
        assert "build" in SERVICES[name]
    else:
        assert re.fullmatch(r"[a-z0-9/.-]+:[a-z0-9.-]+@sha256:[0-9a-f]{64}", image), image


@pytest.mark.parametrize("name", ALL)
def test_no_secret_is_a_variable(name: str) -> None:
    environment: dict[str, Any] = SERVICES[name].get("environment", {})
    suspicious = {key for key in environment if any(word in key for word in SECRET_WORDS)}

    assert suspicious - PATHS_TO_SECRETS - LIFETIMES == set()
    for key in PATHS_TO_SECRETS & set(environment):
        assert str(environment[key]).startswith("/run/secrets")


@pytest.mark.parametrize("name", ALL)
def test_container_gets_only_named_volumes(name: str) -> None:
    """A folder of the machine in a container (a bind mount) would tie the stack to one
    machine, and could show the container more than it needs."""
    for volume in SERVICES[name].get("volumes", []):
        source = str(volume).split(":")[0]
        assert source in COMPOSE["volumes"], f"{name}: {volume}"


def test_secrets_are_files_and_each_is_used() -> None:
    declared: dict[str, dict[str, str]] = COMPOSE["secrets"]
    used = {secret for service in SERVICES.values() for secret in service.get("secrets", [])}

    assert used == set(declared)
    for name, secret in declared.items():
        assert secret == {"file": f"${{SECRETS_PATH:-./secrets}}/{name}"}


def test_each_container_gets_only_the_secrets_it_needs() -> None:
    app = {
        "database_url",
        "redis_url",
        "jwt_secret",
        "openai_api_key",
        "tavily_api_key",
        "langfuse_public_key",
        "langfuse_secret_key",
    }

    assert set(SERVICES["postgres"]["secrets"]) == {"postgres_password"}
    assert set(SERVICES["redis"]["secrets"]) == {"redis_password"}
    for name in ("api", "worker", "migrate"):
        assert set(SERVICES[name]["secrets"]) == app
        assert SERVICES[name]["environment"]["SECRETS_DIR"] == "/run/secrets"
    assert "secrets" not in SERVICES["frontend"]
    assert "secrets" not in SERVICES["chroma"]


def test_data_services_have_no_way_out() -> None:
    networks = COMPOSE["networks"]

    assert networks["data"] == {"internal": True}
    assert networks["edge"]["internal"] is True
    for name in DATA_SERVICES:
        assert SERVICES[name]["networks"] == ["data"]
    assert SERVICES["migrate"]["networks"] == ["data"]


def test_nginx_reaches_only_the_api() -> None:
    on_edge = {name for name, service in SERVICES.items() if "edge" in service["networks"]}

    assert on_edge == {"frontend", "api"}
    assert set(SERVICES["frontend"]["networks"]) == {"public", "edge"}


def test_api_trusts_exactly_the_address_of_nginx() -> None:
    address = "${FRONTEND_EDGE_IP:-10.90.0.2}"
    edge = COMPOSE["networks"]["edge"]["ipam"]["config"][0]

    assert SERVICES["frontend"]["networks"]["edge"] == {"ipv4_address": address}
    assert SERVICES["api"]["environment"]["FORWARDED_ALLOW_IPS"] == address
    # Only the API listens for requests. Nobody else may be told whom to trust.
    for name in set(ALL) - {"api"}:
        assert "FORWARDED_ALLOW_IPS" not in SERVICES[name].get("environment", {})
    # Other containers get their address from another part of the network.
    assert edge == {
        "subnet": "${EDGE_SUBNET:-10.90.0.0/28}",
        "ip_range": "${EDGE_IP_RANGE:-10.90.0.8/29}",
    }


def test_production_switches_are_fixed() -> None:
    for name in ("api", "worker", "migrate"):
        environment = SERVICES[name]["environment"]
        assert environment["API_DOCS_ENABLED"] == "false"
        assert environment["RATE_LIMIT_ENABLED"] == "true"
        assert environment["LOCAL_MODEL_ENABLED"] == "false"
        assert environment["HSTS_ENABLED"].startswith("${HSTS_ENABLED:?")
    assert SERVICES["frontend"]["environment"]["HSTS_ENABLED"].startswith("${HSTS_ENABLED:?")


def test_app_starts_only_after_the_migrations() -> None:
    for name in ("api", "worker"):
        needs = SERVICES[name]["depends_on"]
        assert needs["migrate"] == {"condition": "service_completed_successfully"}
        for store in DATA_SERVICES:
            assert needs[store] == {"condition": "service_healthy"}
    assert SERVICES["migrate"]["command"] == ["alembic", "upgrade", "head"]


def test_volumes_are_the_four_stores() -> None:
    assert set(COMPOSE["volumes"]) == {"postgres_data", "redis_data", "chroma_data", "uploads_data"}
    # No fixed name: Compose puts the name of the project in front, so a test project
    # can never get the volumes of the real one.
    assert all(volume is None for volume in COMPOSE["volumes"].values())


def test_every_variable_of_the_compose_file_is_in_the_example() -> None:
    text = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    example = (ROOT / ".env.prod.example").read_text(encoding="utf-8")
    used = set(re.findall(r"(?<!\$)\$\{([A-Z_]+)", text))
    explained = set(re.findall(r"^#? ?([A-Z_]+)=", example, flags=re.MULTILINE))

    assert used - explained == set()
    # Decided by the person who deploys: the example must not answer for them.
    assert re.search(r"^HSTS_ENABLED=$", example, flags=re.MULTILINE)


def test_secrets_and_settings_are_ignored_by_git() -> None:
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert {".env.prod", "secrets/", "backups/"} <= set(ignored)


# --- The images ---


def dockerfile(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_backend_image_runs_as_its_own_user_without_reload() -> None:
    text = dockerfile("backend/Dockerfile.prod")
    last_stage = text[text.rindex("\nFROM ") :]

    commands = [line for line in last_stage.splitlines() if not line.startswith("#")]

    assert "USER 10001:10001" in commands
    assert not any("--reload" in line for line in commands)
    # The tools that install packages stay in the first stage.
    assert not any("/uv" in line for line in commands)


@pytest.mark.parametrize(
    "path", ["backend/Dockerfile.prod", "frontend/Dockerfile.prod", "deploy/chroma/Dockerfile"]
)
def test_base_images_are_named_by_checksum(path: str) -> None:
    sources = re.findall(r"^(?:FROM|COPY --from=)\s*(\S+)", dockerfile(path), flags=re.MULTILINE)
    images = [source for source in sources if source != "build"]

    assert images
    for image in images:
        assert re.search(r":[^@]+@sha256:[0-9a-f]{64}$", image), image


def test_chroma_image_matches_the_client_library() -> None:
    lock = (ROOT / "backend/uv.lock").read_text(encoding="utf-8")
    client = re.search(r'name = "chromadb-client"\nversion = "([^"]+)"', lock)

    assert client is not None
    assert f"FROM chromadb/chroma:{client.group(1)}@" in dockerfile("deploy/chroma/Dockerfile")


# --- nginx ---

NGINX = (ROOT / "frontend/nginx/default.conf.template").read_text(encoding="utf-8")
PAGE_HEADERS = (ROOT / "frontend/nginx/page-headers.conf").read_text(encoding="utf-8")


def test_nginx_overwrites_what_the_visitor_says_about_himself() -> None:
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in NGINX
    assert "proxy_set_header X-Real-IP $remote_addr;" in NGINX
    assert 'proxy_set_header Forwarded "";' in NGINX
    # This variable appends our address to the list of the visitor: his forged start of
    # the list would stay in it.
    assert "$proxy_add_x_forwarded_for" not in NGINX


def test_nginx_does_not_collect_answers_or_uploads() -> None:
    assert "proxy_buffering off;" in NGINX
    assert "proxy_request_buffering off;" in NGINX


def test_page_policy_allows_google_sign_in_and_no_inline_script() -> None:
    """The addresses are the ones that docs/google-sign-in.md lists."""
    policy = re.search(r'add_header Content-Security-Policy "([^"]+)"', PAGE_HEADERS)
    assert policy is not None
    rules = dict(rule.strip().split(" ", 1) for rule in policy.group(1).split(";"))

    assert rules["default-src"] == "'none'"
    assert rules["script-src"] == "'self' https://accounts.google.com/gsi/client"
    assert "https://accounts.google.com/gsi/style" in rules["style-src"]
    assert rules["frame-src"] == "https://accounts.google.com/gsi/"
    assert rules["connect-src"] == "'self' https://accounts.google.com/gsi/"
    assert rules["frame-ancestors"] == "'none'"
    assert 'Cross-Origin-Opener-Policy "same-origin-allow-popups"' in PAGE_HEADERS
