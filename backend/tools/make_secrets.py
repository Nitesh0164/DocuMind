"""Create the secret files of the production stack: one file per secret.

    make prod-secrets            (or: python tools/make_secrets.py ../secrets)

Run it once on the machine that runs docker-compose.prod.yml. It writes random values for
everything that we can choose ourselves, and never changes a file that exists: a new
database password in a file would not change the password inside a database that already
has data, and the app could no longer log in.

It never shows a value. It only says which files it wrote.
"""

import argparse
import secrets
import sys
from pathlib import Path

# The same value as in .env.example. The app refuses to start with it, so a production
# stack cannot run by accident without a real key.
OPENAI_PLACEHOLDER = "sk-..."

# Chosen by us: long random text. Hex has no characters that mean something in a URL.
RANDOM = ("jwt_secret", "postgres_password", "redis_password")
# Given by somebody else. Empty means "not used".
OPTIONAL = ("tavily_api_key", "langfuse_public_key", "langfuse_secret_key")


def write_new(folder: Path, name: str, value: str, *, filled_in_by_hand: bool = False) -> bool:
    """Write `value` to a new file. False, and nothing changes, if the file is there."""
    path = folder / name
    try:
        # "x": fail if the file exists, in one step, so that nothing is ever overwritten.
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(value + "\n" if value else "")
    except FileExistsError:
        return False
    # Every user in a container may read it: the API is user 10001, PostgreSQL is 70 and
    # Redis is 999, and a file that is shown to a container keeps its rights. On the
    # machine itself the folder protects it: nobody but its owner can enter (0700).
    # A file with 0600 could not be read by these users, and the app would not start.
    # Windows knows only "read-only" of these numbers; there the rights of the user
    # folder apply. A file that a person must edit stays writable for its owner.
    path.chmod(0o644 if filled_in_by_hand else 0o444)
    return True


def read(folder: Path, name: str) -> str:
    return (folder / name).read_text(encoding="utf-8").strip()


def make_secrets(folder: Path) -> list[str]:
    """Create what is missing in `folder`. Returns the names of the files it wrote."""
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)

    written = [name for name in RANDOM if write_new(folder, name, secrets.token_hex(32))]

    # The two addresses repeat a password. They are built from the files, also from ones
    # that were already there, so a password and its address can never differ.
    addresses = {
        "database_url": (
            f"postgresql+asyncpg://documind:{read(folder, 'postgres_password')}"
            "@postgres:5432/documind"
        ),
        "redis_url": f"redis://:{read(folder, 'redis_password')}@redis:6379/0",
    }
    written += [name for name, value in addresses.items() if write_new(folder, name, value)]

    if write_new(folder, "openai_api_key", OPENAI_PLACEHOLDER, filled_in_by_hand=True):
        written.append("openai_api_key")
    written += [name for name in OPTIONAL if write_new(folder, name, "", filled_in_by_hand=True)]
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="where the files go, for example ../secrets")
    folder: Path = parser.parse_args().folder

    written = make_secrets(folder)

    lines = [f"wrote {folder / name}" for name in written] or ["nothing to do: all files exist"]
    if read(folder, "openai_api_key") == OPENAI_PLACEHOLDER:
        lines.append(f"TO DO: put your real OpenAI key into {folder / 'openai_api_key'}")
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
