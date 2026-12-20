"""Which address counts as "the client" behind a proxy.

In production, nginx stands in front of the API. Uvicorn is told the one address of nginx
(FORWARDED_ALLOW_IPS), and only a request from that address may say who the real client
is. These tests pin that behaviour, because the login limits count per address: if any
client could choose its own address, the limits would stop nobody.
"""

from typing import cast

from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from starlette.types import ASGIApp
from uvicorn._types import ASGI3Application
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api.rate_limits import address_of

PROXY = "172.30.0.2"
STRANGER = "203.0.113.9"


def make_app(trusted: str = PROXY) -> ASGIApp:
    """The API as Uvicorn runs it: with its own check of the proxy around it."""
    api = FastAPI()

    @api.get("/who")
    async def who(request: Request) -> dict[str, str]:
        return {"address": address_of(request), "scheme": request.url.scheme}

    # Starlette and Uvicorn describe the same interface with different types.
    wrapped = ProxyHeadersMiddleware(cast(ASGI3Application, api), trusted_hosts=trusted)
    return cast(ASGIApp, wrapped)


async def ask(peer: str, headers: dict[str, str], trusted: str = PROXY) -> dict[str, str]:
    transport = ASGITransport(app=make_app(trusted), client=(peer, 40000))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        answer: dict[str, str] = (await client.get("/who", headers=headers)).json()
    return answer


async def test_address_that_the_trusted_proxy_names_is_used() -> None:
    answer = await ask(PROXY, {"X-Forwarded-For": "198.51.100.7", "X-Forwarded-Proto": "https"})

    assert answer == {"address": "ip:198.51.100.7", "scheme": "https"}


async def test_client_that_is_not_the_proxy_cannot_choose_its_address() -> None:
    forged = {"X-Forwarded-For": "198.51.100.7", "X-Forwarded-Proto": "https"}

    answer = await ask(STRANGER, forged)

    assert answer == {"address": f"ip:{STRANGER}", "scheme": "http"}


async def test_other_container_on_the_same_network_is_not_trusted() -> None:
    """Only one address is trusted, not the whole network of the proxy."""
    answer = await ask("172.30.0.3", {"X-Forwarded-For": "198.51.100.7"})

    assert answer["address"] == "ip:172.30.0.3"


async def test_addresses_that_the_client_wrote_before_the_proxy_are_ignored() -> None:
    """A proxy that only adds its own entry would pass a forged start of the list on.
    The right-most address that is not trusted counts, never the left-most."""
    answer = await ask(PROXY, {"X-Forwarded-For": f"10.9.9.9, 198.51.100.7, {STRANGER}"})

    assert answer["address"] == f"ip:{STRANGER}"


async def test_without_the_header_the_proxy_itself_is_the_client() -> None:
    assert (await ask(PROXY, {}))["address"] == f"ip:{PROXY}"
