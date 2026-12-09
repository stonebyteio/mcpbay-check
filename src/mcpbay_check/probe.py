"""The MCP handshake the platform makes after a server starts: initialize, then
tools/list (all pages), over Streamable HTTP at /mcp, with no keys at all."""
from __future__ import annotations

from datetime import timedelta

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def list_tools(url: str, timeout: float = 15.0) -> list[str]:
    """Names of the server's tools; raises on any transport or protocol error."""
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, read=timeout)) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, _):
            async with ClientSession(read, write,
                                     read_timeout_seconds=timedelta(seconds=timeout)) as session:
                await session.initialize()
                names: list[str] = []
                cursor: str | None = None
                while True:
                    result = await session.list_tools(cursor=cursor)
                    names.extend(t.name for t in result.tools)
                    cursor = result.nextCursor
                    if not cursor:
                        return names


def describe(exc: BaseException) -> str:
    """One readable line for an error, unwrapping anyio/ExceptionGroup layers."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code} from {exc.request.url}"
    if isinstance(exc, httpx.ConnectError):
        return "connection refused"
    if isinstance(exc, (httpx.ReadError, httpx.RemoteProtocolError, httpx.WriteError)):
        # Docker accepts the connection on the published port even when nothing
        # listens inside the container, then drops it.
        return "connection closed without an answer"
    if isinstance(exc, (httpx.TimeoutException, TimeoutError, anyio.EndOfStream)):
        return "no answer in time"
    text = str(exc).strip() or type(exc).__name__
    if text == "Session terminated":
        # The MCP client reports an HTTP 404 this way.
        return "HTTP 404: nothing answers MCP at /mcp"
    return text.splitlines()[0][:300]


def run_list_tools(url: str, timeout: float = 15.0) -> list[str]:
    return anyio.run(list_tools, url, timeout)


def reachable(host: str, port: int, timeout: float = 2.0) -> bool:
    """Is anything accepting TCP connections on the port yet?"""
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
