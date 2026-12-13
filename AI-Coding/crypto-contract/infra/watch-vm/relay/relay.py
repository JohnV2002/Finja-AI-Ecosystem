"""
============================================================================
Project: J. Apps - AI-Coding Tooling
Module: AI-Coding/crypto-contract / infra/watch-vm/relay/relay.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 0.2.0
Description: Transitional TCP relay between the old Docker host and the watch VM.
  Keeps old in-network service addresses working after a service moved, so senders
  need no change until they move themselves.
New in v0.2.0: plain byte forwarding (no parsing, no payload logging); optional TLS 1.3
  on either side (RELAY_TLS_MODE=client|server) with certificates from the J. Apps PKI.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
============================================================================
"""

from __future__ import annotations

import asyncio
import os
import ssl

LISTEN_PORT = int(os.environ.get("RELAY_LISTEN_PORT", "8080"))
TARGET_HOST = os.environ["RELAY_TARGET_HOST"]
TARGET_PORT = int(os.environ["RELAY_TARGET_PORT"])
TLS_MODE = os.environ.get("RELAY_TLS_MODE", "none")  # none | client | server
CONNECT_TIMEOUT = 5.0
HANDSHAKE_TIMEOUT = 10.0
CHUNK = 64 * 1024


def _client_context() -> ssl.SSLContext:
    """Verify the watch VM against the J. Apps root CA only (not the public store)."""
    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=os.environ["RELAY_TLS_CA"])
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    return ctx


class _ServerContext:
    """Server certificate, reloaded when the renew timer replaces the files."""

    def __init__(self) -> None:
        self.cert = os.environ["RELAY_TLS_CERT"]
        self.key = os.environ["RELAY_TLS_KEY"]
        self._mtime = -1.0
        self._ctx: ssl.SSLContext | None = None

    def get(self) -> ssl.SSLContext:
        mtime = max(os.stat(self.cert).st_mtime, os.stat(self.key).st_mtime)
        if self._ctx is None or mtime != self._mtime:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_3
            ctx.load_cert_chain(self.cert, self.key)
            self._ctx, self._mtime = ctx, mtime
        return self._ctx


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(CHUNK):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError, ssl.SSLError):
        pass  # peer went away; the other direction closes below
    finally:
        writer.close()


async def _open_upstream() -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    if TLS_MODE == "client":
        return await asyncio.open_connection(
            TARGET_HOST,
            TARGET_PORT,
            ssl=_CLIENT_CTX,
            server_hostname=os.environ["RELAY_TLS_SERVER_NAME"],
            ssl_handshake_timeout=HANDSHAKE_TIMEOUT,
        )
    return await asyncio.open_connection(TARGET_HOST, TARGET_PORT)


async def _handle(client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
    try:
        upstream_reader, upstream_writer = await asyncio.wait_for(_open_upstream(), CONNECT_TIMEOUT + HANDSHAKE_TIMEOUT)
    except (OSError, ssl.SSLError, TimeoutError):
        client_writer.close()  # target down or untrusted: the sender sees a closed connection
        return
    await asyncio.gather(_pipe(client_reader, upstream_writer), _pipe(upstream_reader, client_writer))


async def main() -> None:
    if TLS_MODE == "server":
        server_ctx = _ServerContext()

        async def serve_tls(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                await writer.start_tls(server_ctx.get(), ssl_handshake_timeout=HANDSHAKE_TIMEOUT)
            except (OSError, ssl.SSLError, TimeoutError):
                writer.close()  # failed handshake: drop the connection
                return
            await _handle(reader, writer)

        server = await asyncio.start_server(serve_tls, "0.0.0.0", LISTEN_PORT)  # noqa: S104 - container port
    elif TLS_MODE in ("none", "client"):
        server = await asyncio.start_server(_handle, "0.0.0.0", LISTEN_PORT)  # noqa: S104 - container port
    else:
        raise SystemExit(f"RELAY_TLS_MODE must be none, client or server, not {TLS_MODE!r}")
    async with server:
        await server.serve_forever()


_CLIENT_CTX = _client_context() if TLS_MODE == "client" else None

if __name__ == "__main__":
    asyncio.run(main())
