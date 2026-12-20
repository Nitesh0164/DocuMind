"""Check the production nginx without the real API: no database, no OpenAI, no cost.

    make prod-proxy-check

Two commands in one file:

    serve   a tiny stand-in for the API. It runs in a container behind nginx, sends a few
            events slowly, and reports which headers nginx has passed on to it.
    check   asks nginx from outside and fails if an answer is not as it must be.

deploy/proxy-check/docker-compose.yml starts the stand-in and nginx twice: once with no
trusted proxy in front (port 8090), once with one (port 8091).
"""

import argparse
import json
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

EVENTS = 5
SECONDS_BETWEEN_EVENTS = 0.4
# What a visitor writes to pretend to be somebody else.
FORGED = {
    "X-Forwarded-For": "198.51.100.7",
    "X-Real-IP": "198.51.100.7",
    "Forwarded": "for=198.51.100.7;proto=https",
    "X-Forwarded-Proto": "https",
}
PAGE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
}
GOOGLE_SCRIPT = "https://accounts.google.com/gsi/client"


# --- serve: the stand-in for the API ---


class StandIn(BaseHTTPRequestHandler):
    """Answers like the API would, as far as nginx is concerned."""

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - name of the base class
        """Stay silent: the check prints what matters."""

    def send_json(self, body: dict[str, object]) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        # nginx must take this away: only nginx knows whether the visitor used HTTPS.
        self.send_header("Strict-Transport-Security", "max-age=1")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/api/v1/health":
            self.send_json({"status": "ok"})
        elif self.path == "/api/v1/echo":
            headers = {name.lower(): value for name, value in self.headers.items()}
            self.send_json({"peer": self.client_address[0], "headers": headers})
        elif self.path == "/api/v1/stream":
            self.send_events()
        else:
            self.send_error(404)

    def send_events(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        # On purpose no "X-Accel-Buffering: no", which the real API sends. The check must
        # prove that the configuration of nginx alone lets the events through.
        self.end_headers()
        for number in range(EVENTS):
            self.wfile.write(f"event: token\ndata: {number}\n\n".encode())
            self.wfile.flush()
            time.sleep(SECONDS_BETWEEN_EVENTS)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        received = 0
        while received < length:
            piece = self.rfile.read(min(65536, length - received))
            if not piece:
                break
            received += len(piece)
        self.send_json({"received": received})


def serve(port: int) -> None:
    # All addresses of the container: nginx is another container. No port is published.
    ThreadingHTTPServer(("0.0.0.0", port), StandIn).serve_forever()  # noqa: S104


# --- check: ask nginx from outside ---


@dataclass
class Answer:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict[str, Any]:
        parsed: dict[str, Any] = json.loads(self.body)
        return parsed


@dataclass
class Checker:
    """Runs the checks and remembers what failed."""

    failures: list[str] = field(default_factory=list)
    passed: int = 0

    def expect(self, what: str, ok: bool, seen: object = "") -> None:
        if ok:
            self.passed += 1
            sys.stdout.write(f"  ok    {what}\n")
        else:
            self.failures.append(what)
            sys.stdout.write(f"  FAIL  {what}  (saw: {seen!r})\n")


def connect(base: str) -> HTTPConnection:
    address = urlsplit(base)
    return HTTPConnection(address.hostname or "127.0.0.1", address.port or 80, timeout=30)


def ask(
    base: str,
    path: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> Answer:
    connection = connect(base)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return Answer(
            response.status,
            {name.lower(): value for name, value in response.getheaders()},
            response.read(),
        )
    finally:
        connection.close()


def announce_upload(base: str, megabytes: int) -> int:
    """Say that a body of this size follows, and return the status. nginx must refuse a
    body that is too large when it reads the size, so the body itself is never sent."""
    connection = connect(base)
    try:
        connection.putrequest("POST", "/api/v1/upload")
        connection.putheader("Content-Length", str(megabytes * 1024 * 1024))
        connection.endheaders()
        return connection.getresponse().status
    finally:
        connection.close()


def arrival_times(base: str) -> list[float]:
    """When each event of /api/v1/stream arrived, in seconds since the request."""
    connection = connect(base)
    try:
        start = time.monotonic()
        connection.request("GET", "/api/v1/stream", headers={"Accept": "text/event-stream"})
        response = connection.getresponse()
        times = []
        while line := response.readline():
            if line.startswith(b"data:"):
                times.append(time.monotonic() - start)
        return times
    finally:
        connection.close()


def check_page(check: Checker, base: str) -> None:
    page = ask(base, "/")
    check.expect("the page is served", page.status == 200 and b'<div id="root">' in page.body)
    for name, value in PAGE_HEADERS.items():
        check.expect(f"page header {name}", page.headers.get(name.lower()) == value, page.headers)
    policy = page.headers.get("content-security-policy", "")
    check.expect("the page has a Content-Security-Policy", "default-src 'none'" in policy, policy)
    check.expect("the policy allows the sign-in script of Google", GOOGLE_SCRIPT in policy)
    scripts = re.search(r"script-src ([^;]*)", policy)
    check.expect(
        "the policy allows no inline script",
        scripts is not None and "unsafe" not in scripts.group(1),
        policy,
    )
    check.expect("the page is not kept", page.headers.get("cache-control") == "no-cache")
    check.expect(
        "nginx does not tell its version",
        page.headers.get("server") == "nginx",
        page.headers.get("server"),
    )

    route = ask(base, "/documents/some-id")
    check.expect(
        "an address of the app gets the page (reload works)",
        route.status == 200 and route.body == page.body,
        route.status,
    )

    asset = re.search(rb'"(/assets/[^"]+\.js)"', page.body)
    check.expect("the page names a script", asset is not None)
    if asset:
        script = ask(base, asset.group(1).decode())
        check.expect(
            "a file with a checksum in its name is kept for a year",
            script.headers.get("cache-control") == "public, max-age=31536000, immutable",
            script.headers.get("cache-control"),
        )
        check.expect(
            "a script also has the security headers",
            script.headers.get("x-content-type-options") == "nosniff",
        )
    missing = ask(base, "/assets/missing.js")
    check.expect("a missing script is a 404, never the page", missing.status == 404, missing.status)

    health = ask(base, "/healthz")
    check.expect("the health address answers", health.status == 200 and health.body == b"ok\n")


def check_stream(check: Checker, base: str) -> None:
    times = arrival_times(base)
    check.expect(f"all {EVENTS} events arrive", len(times) == EVENTS, len(times))
    if len(times) == EVENTS:
        spread = times[-1] - times[0]
        # Collected by nginx, all events would arrive in the same moment.
        least = SECONDS_BETWEEN_EVENTS * (EVENTS - 1) * 0.7
        check.expect(
            f"events arrive one by one, not all at the end (spread {spread:.2f}s)",
            spread >= least,
            [round(moment, 2) for moment in times],
        )
        check.expect(
            "the first event arrives before the stream ends",
            times[0] < SECONDS_BETWEEN_EVENTS * 2,
            round(times[0], 2),
        )


def check_uploads(check: Checker, base: str) -> None:
    megabyte = 1024 * 1024
    # MAX_UPLOAD_MB is 20 here, and nginx allows 5 more than the API.
    status = announce_upload(base, 26)
    check.expect("a body of 26 MB is refused by nginx (limit 25 MB)", status == 413, status)
    large = ask(base, "/api/v1/upload", method="POST", body=b"x" * (24 * megabyte))
    check.expect(
        "a body of 24 MB passes nginx and reaches the API whole",
        large.status == 200 and large.json() == {"received": 24 * megabyte},
        large.status,
    )


def check_without_trusted_proxy(check: Checker, base: str) -> None:
    """Nobody in front of nginx is trusted: a visitor cannot choose who he is."""
    echo = ask(base, "/api/v1/echo", headers=FORGED)
    seen = echo.json()["headers"]
    address = seen.get("x-forwarded-for", "")
    check.expect(
        "X-Forwarded-For is one address, and not the forged one",
        "," not in address and address not in ("", FORGED["X-Forwarded-For"]),
        address,
    )
    check.expect("X-Real-IP is the same address", seen.get("x-real-ip") == address, seen)
    check.expect("the forged Forwarded header is removed", "forwarded" not in seen, seen)
    check.expect("a forged 'https' is not believed", seen.get("x-forwarded-proto") == "http", seen)
    check.expect(
        "no HSTS on plain HTTP, although HSTS_ENABLED is true and the API sent one",
        "strict-transport-security" not in echo.headers,
        echo.headers,
    )
    page = ask(base, "/", headers=FORGED)
    check.expect(
        "no HSTS for the page on plain HTTP", "strict-transport-security" not in page.headers
    )
    check.expect(
        "the other headers of the API pass through",
        echo.headers.get("content-type") == "application/json",
    )


def check_with_trusted_proxy(check: Checker, base: str) -> None:
    """Our own connection counts as the trusted proxy here: it may say who the visitor is."""
    chain = {**FORGED, "X-Forwarded-For": f"203.0.113.50, {FORGED['X-Forwarded-For']}"}
    echo = ask(base, "/api/v1/echo", headers=chain)
    seen = echo.json()["headers"]
    check.expect(
        "the address that the trusted proxy names is passed on, alone",
        seen.get("x-forwarded-for") == FORGED["X-Forwarded-For"],
        seen.get("x-forwarded-for"),
    )
    check.expect(
        "'https' from the trusted proxy is believed",
        seen.get("x-forwarded-proto") == "https",
        seen,
    )
    hsts = "max-age=31536000; includeSubDomains"
    check.expect(
        "HSTS is sent to a visitor who came by HTTPS (API)",
        echo.headers.get("strict-transport-security") == hsts,
        echo.headers.get("strict-transport-security"),
    )
    page = ask(base, "/", headers=chain)
    check.expect(
        "HSTS is sent to a visitor who came by HTTPS (page)",
        page.headers.get("strict-transport-security") == hsts,
    )
    plain = ask(base, "/", headers={"X-Forwarded-Proto": "http"})
    check.expect(
        "no HSTS if the trusted proxy says plain HTTP",
        "strict-transport-security" not in plain.headers,
    )


def run_checks(direct: str, behind_proxy: str) -> int:
    check = Checker()
    parts: list[tuple[str, Callable[[Checker, str], None], str]] = [
        ("The page", check_page, direct),
        ("Streaming", check_stream, direct),
        ("Uploads", check_uploads, direct),
        ("No trusted proxy in front", check_without_trusted_proxy, direct),
        ("A trusted proxy in front", check_with_trusted_proxy, behind_proxy),
    ]
    for title, part, base in parts:
        sys.stdout.write(f"{title} ({base})\n")
        part(check, base)
    sys.stdout.write(f"\n{check.passed} passed, {len(check.failures)} failed\n")
    return 1 if check.failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    serving = commands.add_parser("serve", help="be the stand-in for the API")
    serving.add_argument("--port", type=int, default=8000)
    checking = commands.add_parser("check", help="ask nginx and judge its answers")
    checking.add_argument("--direct", default="http://127.0.0.1:8090")
    checking.add_argument("--behind-proxy", default="http://127.0.0.1:8091")
    arguments = parser.parse_args()

    if arguments.command == "serve":
        serve(arguments.port)
        return 0
    return run_checks(arguments.direct, arguments.behind_proxy)


if __name__ == "__main__":
    raise SystemExit(main())
