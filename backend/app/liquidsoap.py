"""Talks to Liquidsoap over its telnet server.

The Liquidsoap script (liquidsoap/radio.liq) exposes a request queue called ``show``;
we push every item of a show into it, with annotations Liquidsoap sends back to us in
its track-change callback.
"""

from __future__ import annotations

import asyncio
import logging

from . import config

log = logging.getLogger("radio.liquidsoap")


class LiquidsoapError(Exception):
    pass


class Liquidsoap:
    def __init__(self, host: str = config.LIQUIDSOAP_HOST, port: int = config.LIQUIDSOAP_PORT) -> None:
        self.host, self.port = host, port
        self._lock = asyncio.Lock()

    async def commands(self, *cmds: str, timeout: float = 10.0) -> list[list[str]]:
        """Run telnet commands on one connection; returns each command's output lines."""
        async with self._lock:
            try:
                reader, writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), timeout)
            except (OSError, asyncio.TimeoutError) as exc:
                raise LiquidsoapError(f"Cannot reach Liquidsoap at {self.host}:{self.port} ({exc})") from exc
            try:
                results = []
                for cmd in cmds:
                    writer.write(cmd.replace("\n", " ").encode() + b"\n")
                    await writer.drain()
                    lines = []
                    while True:
                        line = await asyncio.wait_for(reader.readline(), timeout)
                        if not line:
                            raise LiquidsoapError("Liquidsoap closed the connection")
                        text = line.decode("utf-8", "replace").rstrip("\r\n")
                        if text == "END":
                            break
                        lines.append(text)
                    results.append(lines)
                writer.write(b"quit\n")
                await writer.drain()
                return results
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass

    async def command(self, cmd: str) -> list[str]:
        return (await self.commands(cmd))[0]

    async def alive(self) -> bool:
        try:
            await self.command("version")
            return True
        except LiquidsoapError:
            return False

    @staticmethod
    def request_uri(path: str, annotations: dict[str, object]) -> str:
        def esc(v: object) -> str:
            return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")

        ann = ",".join(f'{k}="{esc(v)}"' for k, v in annotations.items() if v is not None and v != "")
        return f"annotate:{ann}:{path}" if ann else path

    async def push_many(self, uris: list[str]) -> list[str]:
        out = await self.commands(*(f"show.push {u}" for u in uris), timeout=20.0)
        return [lines[0] if lines else "" for lines in out]

    async def queue(self) -> list[str]:
        lines = await self.command("show.queue")
        return " ".join(lines).split()

    async def skip(self) -> None:
        await self.command("show.skip")

    async def flush_and_skip(self) -> None:
        await self.command("show.flush_and_skip")


liquidsoap = Liquidsoap()
