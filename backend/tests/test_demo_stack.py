"""Rules that the files of the demo server must keep. No Docker is needed: the files are read.

The demo server is the production stack (test_production_stack.py) with one more file on
top: docker-compose.demo.yml puts Caddy in front for HTTPS. The rules of production hold
for that file too, and the settings of the demo must keep it closed and cheap.
"""

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


BASE: dict[str, Any] = yaml.safe_load(read("docker-compose.prod.yml"))
DEMO_TEXT = read("docker-compose.demo.yml")
DEMO: dict[str, Any] = yaml.safe_load(DEMO_TEXT)
CADDY: dict[str, Any] = DEMO["services"]["caddy"]
CADDYFILE = read("deploy/caddy/Caddyfile")
# The Caddyfile without its comments: what Caddy really reads.
CADDY_RULES = "\n".join(line.split("#")[0].rstrip() for line in CADDYFILE.splitlines())
EXAMPLE = read(".env.demo.example")
SETTINGS = dict(re.findall(r"^([A-Z_]+)=(.*)$", EXAMPLE, flags=re.MULTILINE))
CADDY_ADDRESS = "${CADDY_FRONT_IP:-10.91.0.2}"


# --- The second Compose file ---


def test_demo_file_adds_caddy_and_changes_only_what_nginx_must_know() -> None:
    assert set(DEMO["services"]) == {"caddy", "frontend"}
    assert DEMO["services"]["frontend"] == {
        "environment": {"TRUSTED_PROXIES": CADDY_ADDRESS},
        "networks": {"front": {}},
    }
    assert "name" not in DEMO  # the project stays the one of the first file
    assert set(DEMO["volumes"]) == {"caddy_data"}
    assert set(DEMO["networks"]) == {"front"}


def test_caddy_is_locked_down_like_every_other_container() -> None:
    assert re.fullmatch(r"[1-9]\d*:[1-9]\d*", CADDY["user"])
    assert CADDY["read_only"] is True
    assert CADDY["cap_drop"] == ["ALL"]
    assert "cap_add" not in CADDY
    assert CADDY["security_opt"] == ["no-new-privileges:true"]
    assert "privileged" not in CADDY
    assert "mem_limit" in CADDY
    assert "pids_limit" in CADDY
    assert CADDY["logging"]["options"] == {"max-size": "10m", "max-file": "5"}
    assert CADDY["restart"] == "unless-stopped"
    assert CADDY["healthcheck"]["test"][0] == "CMD"
    # The same words as in the first file, so that a change there is noticed here.
    hardening = BASE["x-hardening"]
    for key in ("restart", "read_only", "cap_drop", "security_opt", "logging"):
        assert CADDY[key] == hardening[key], key


def test_caddy_has_the_two_web_ports_and_they_are_the_only_new_ones() -> None:
    assert CADDY["ports"] == ["${EDGE_HTTP_PORT:-80}:80", "${EDGE_HTTPS_PORT:-443}:443"]
    assert "ports" not in DEMO["services"]["frontend"]
    assert "network_mode" not in CADDY


def test_caddy_reaches_nginx_and_nothing_behind_it() -> None:
    """Not the API, not the database: a fault in Caddy must not open a way around nginx."""
    assert CADDY["networks"] == {"front": {"ipv4_address": CADDY_ADDRESS}}
    assert set(BASE["networks"]) & set(CADDY["networks"]) == set()
    assert re.search(r"^\s*reverse_proxy frontend:8080$", CADDY_RULES, flags=re.MULTILINE)
    assert CADDY_RULES.count("reverse_proxy") == 1
    # Caddy must reach Let's Encrypt, so this network has a way out.
    assert "internal" not in DEMO["networks"]["front"]


def test_nginx_believes_exactly_the_address_of_caddy() -> None:
    trusted = DEMO["services"]["frontend"]["environment"]["TRUSTED_PROXIES"]

    assert trusted == CADDY["networks"]["front"]["ipv4_address"]
    assert "/" not in trusted  # one address, never a network
    # The fixed address is outside the range from which Docker gives addresses.
    network = DEMO["networks"]["front"]["ipam"]["config"][0]
    assert network == {
        "subnet": "${FRONT_SUBNET:-10.91.0.0/28}",
        "ip_range": "${FRONT_IP_RANGE:-10.91.0.8/29}",
    }
    # And not the network between nginx and the API.
    assert "10.90." not in DEMO_TEXT


def test_caddy_gets_no_secret_and_only_its_own_named_volume() -> None:
    assert "secrets" not in CADDY
    assert "secrets" not in DEMO
    assert "env_file" not in CADDY
    assert set(CADDY["environment"]) == {"DEMO_DOMAIN"}
    assert CADDY["volumes"] == ["caddy_data:/data"]
    assert "docker.sock" not in DEMO_TEXT


def test_demo_cannot_start_without_a_name() -> None:
    assert CADDY["environment"]["DEMO_DOMAIN"].startswith("${DEMO_DOMAIN:?")
    assert SETTINGS["DEMO_DOMAIN"] == ""  # the example must not answer for the owner


def test_caddy_image_is_ours_and_built_from_a_checksum() -> None:
    dockerfile = read("deploy/caddy/Dockerfile")
    (base,) = re.findall(r"^FROM (\S+)", dockerfile, flags=re.MULTILINE)

    assert re.fullmatch(r"caddy:\d+\.\d+\.\d+-alpine@sha256:[0-9a-f]{64}", base)
    assert CADDY["image"] == "documind-caddy:${IMAGE_TAG:-prod}"
    assert CADDY["build"] == {"context": "./deploy/caddy"}
    # The user of the image is the user of the container.
    assert f"USER {CADDY['user']}" in dockerfile
    # Without this the program does not start in a container without capabilities.
    assert "setcap -r /usr/bin/caddy" in dockerfile


# --- What Caddy does ---


def test_caddy_takes_its_name_from_the_environment_only() -> None:
    sites = re.findall(r"^(\S[^{\n]*) \{$", CADDY_RULES, flags=re.MULTILINE)

    # One public site, named by the variable, and the health check on the container itself.
    assert sites == ["{$DEMO_DOMAIN}", "http://127.0.0.1:8081"]
    assert "duckdns" not in CADDYFILE  # no real name in the repository
    assert "@" not in CADDY_RULES  # and no email address


def test_caddy_cannot_be_changed_while_it_runs_and_believes_nobody_in_front() -> None:
    assert re.search(r"^\s*admin off$", CADDY_RULES, flags=re.MULTILINE)
    # With this, a visitor could again say who he is.
    assert "trusted_proxies" not in CADDY_RULES
    # Real certificates only: no switch that turns checking off or signs them itself.
    assert "tls internal" not in CADDY_RULES
    assert "insecure" not in CADDY_RULES
    assert "auto_https off" not in CADDY_RULES


# --- The settings of the demo ---


def test_every_variable_of_both_compose_files_is_in_the_example() -> None:
    used = set(re.findall(r"(?<!\$)\$\{([A-Z_]+)", read("docker-compose.prod.yml") + DEMO_TEXT))
    explained = set(re.findall(r"^#? ?([A-Z_]+)=", EXAMPLE, flags=re.MULTILINE))

    assert used - explained == set()


def test_demo_is_closed_and_cheap() -> None:
    assert SETTINGS["REGISTRATION_ENABLED"] == "false"
    assert SETTINGS["DAILY_COST_LIMIT_TOTAL_USD"] == "0.05"
    assert SETTINGS["DAILY_COST_LIMIT_USD"] == "0.025"
    # Each of these could spend money, or needs the public name in a setting at Google.
    for switch in ("AGENT_ENABLED", "WEB_SEARCH_ENABLED", "GOOGLE_AUTH_ENABLED"):
        assert SETTINGS[switch] == "false", switch
    assert SETTINGS["OPENAI_MODEL"] == "gpt-6-luna"
    assert SETTINGS["LANGFUSE_CAPTURE_CONTENT"] == "false"


def test_demo_uses_https_and_keeps_nginx_private() -> None:
    assert SETTINGS["HSTS_ENABLED"] == "true"
    assert SETTINGS["PUBLISH_ADDRESS"] == "127.0.0.1"
    # Set by the Compose file. A value here could only be wider.
    assert SETTINGS["TRUSTED_PROXIES"] == ""


def test_example_holds_no_login_and_no_secret() -> None:
    values = [value for value in SETTINGS.values() if value]

    assert not any("@" in value for value in values)  # no email of an account
    assert not re.search(r"sk-[A-Za-z0-9_-]{8,}", EXAMPLE)
    for name in SETTINGS:
        assert "PASSWORD" not in name
        assert not name.endswith(("_KEY", "_SECRET", "_TOKEN")), name


def test_settings_of_the_demo_are_ignored_by_git_and_blocked_by_the_hook() -> None:
    assert ".env.demo" in read(".gitignore").splitlines()

    hooks = yaml.safe_load(read(".pre-commit-config.yaml"))
    (hook,) = [
        hook for repo in hooks["repos"] for hook in repo["hooks"] if hook["id"] == "no-env-file"
    ]

    def is_blocked(path: str) -> bool:
        return bool(re.search(hook["files"], path)) and not re.search(hook["exclude"], path)

    for path in (".env", ".env.prod", ".env.demo", "backend/.env.local", ".env.demo.example.bak"):
        assert is_blocked(path), path
    for path in (".env.example", ".env.prod.example", ".env.demo.example"):
        assert not is_blocked(path), path


# --- The commands ---

MAKEFILE = read("Makefile")


def test_demo_targets_use_the_settings_and_both_files() -> None:
    assert (
        "DEMO := $(MAKE) PROD_ENV_FILE=.env.demo PROD_EXTRA_FILE=docker-compose.demo.yml"
        in MAKEFILE
    )
    # Without the second file, the production targets are what they were.
    assert re.search(r"^PROD_EXTRA_FILE \?=$", MAKEFILE, flags=re.MULTILINE)
    for target in ("build", "up", "down", "ps", "logs", "backup", "smoke"):
        assert f"demo-{target}:\n\t$(DEMO) prod-{target}" in MAKEFILE, target


def test_scripts_keep_caddy_and_the_trust_of_nginx_when_they_start_the_app_again() -> None:
    """With the first file alone, "up" would make nginx anew and trust nobody."""
    for script in ("deploy/backup.sh", "deploy/restore.sh", "deploy/smoke.sh"):
        assert '${PROD_EXTRA_FILE:+-f "$PROD_EXTRA_FILE"}' in read(script), script


def test_password_of_an_account_is_never_part_of_a_command() -> None:
    """Arguments stay in the history of the shell and can be seen in the list of processes."""
    commands = "\n".join(line for line in MAKEFILE.splitlines() if line.startswith("\t"))

    assert "app.manage create-account" in commands
    assert "app.manage set-password" in commands
    assert "password=" not in commands
    assert "--password" not in commands


def test_samples_are_given_read_only_and_only_the_samples() -> None:
    seed = MAKEFILE.split("prod-seed:")[1].split("\n\n")[0]

    assert "--volume ./sample_data:/samples:ro" in seed
    assert "--folder /samples" in seed
    assert "--no-deps" in seed


def test_smoke_check_of_the_demo_asks_without_making_an_account() -> None:
    smoke = read("deploy/smoke.sh")

    assert "/api/v1/auth/providers" in smoke
    assert "/auth/register" not in smoke
