"""Discord desktop Rich Presence via the local Windows pipe. Single-threaded.
Protocol: https://docs.discord.com/developers/topics/rpc
"""
from __future__ import annotations

import json
import os
import struct
import time
import uuid
from contextlib import suppress

if os.name == "nt":
    import _winapi as win  # CPython's built-in Windows pipe API
else:
    win = None

_HANDSHAKE, _FRAME, _CLOSE, _PING, _PONG = range(5)
_HEADER = struct.Struct("<II")
_MAX_PAYLOAD = 1024 * 1024
_SECURITY_SQOS_PRESENT = 0x00100000  # SECURITY_ANONYMOUS
_TIMEOUT = 4.0


class DiscordError(ConnectionError):
    """An RPC connection or protocol failure."""


def _remaining_ms(deadline: float) -> int:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Discord did not respond in time.")
    return max(1, int(remaining * 1000))


class _Pipe:
    def __init__(self):
        if win is None:
            raise DiscordError("Discord IPC requires Windows.")
        denied = False
        for index in range(10):
            try:
                self.handle = win.CreateFile(
                    rf"\\.\pipe\discord-ipc-{index}",
                    win.GENERIC_READ | win.GENERIC_WRITE, 0, win.NULL,
                    win.OPEN_EXISTING, win.FILE_FLAG_OVERLAPPED | _SECURITY_SQOS_PRESENT,
                    win.NULL,
                )
                return
            except OSError as exc:
                denied |= isinstance(exc, PermissionError)
        if denied:
            raise DiscordError("Access denied. Run both apps as the same Windows user.")
        raise DiscordError("Open Discord desktop and sign in.")

    def close(self):
        win.CloseHandle(self.handle)

    def available(self):
        return win.PeekNamedPipe(self.handle)[0]

    @staticmethod
    def _finish(operation, status, deadline):
        if status == win.ERROR_IO_PENDING:
            try:
                result = win.WaitForSingleObject(operation.event, _remaining_ms(deadline))
                if result != win.WAIT_OBJECT_0:
                    raise TimeoutError("Discord did not respond in time.")
            except BaseException:
                # Release the overlapped buffer only after cancellation completes.
                with suppress(OSError):
                    operation.cancel()
                with suppress(OSError):
                    operation.GetOverlappedResult(True)
                raise
        count, status = operation.GetOverlappedResult(True)
        if status or not count:
            raise DiscordError("Discord disconnected.")
        return count

    def read(self, size, deadline):
        data = bytearray()
        while len(data) < size:
            _remaining_ms(deadline)
            op, status = win.ReadFile(self.handle, size - len(data), overlapped=True)
            count = self._finish(op, status, deadline)
            data.extend(op.getbuffer()[:count])
        return bytes(data)

    def write(self, data, deadline):
        _remaining_ms(deadline)
        op, status = win.WriteFile(self.handle, data, overlapped=True)
        if self._finish(op, status, deadline) != len(data):
            raise DiscordError("Incomplete write to Discord.")


def _error(data, closing=False):
    if isinstance(data, dict):
        code = data.get("code")
        if code == (4000 if closing else 4007):
            return DiscordError("Check your Discord Application ID.")
        if closing and code == 4002:
            return DiscordError("Discord rate limited updates. Try again shortly.")
        if data.get("message"):
            return DiscordError("Discord: " + str(data["message"])[:180])
    return DiscordError("Discord closed the connection.")


class DiscordIPC:
    """Calls wait for Discord's acknowledgement. A failed call closes the pipe.
    The next set_activity call will automatically try a new connection.
    """

    def __init__(self, client_id: str):
        self.client_id = str(client_id).strip()
        if not (len(self.client_id) <= 20 and self.client_id.isascii() and self.client_id.isdigit()
                and 0 < int(self.client_id) < 2**64):
            raise ValueError("Enter a numeric Discord Application ID.")
        self._pipe = None

    def close(self) -> None:
        pipe, self._pipe = self._pipe, None
        if pipe is not None:
            with suppress(OSError):
                pipe.close()

    def _send(self, opcode, payload, deadline):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                                 separators=(",", ":")).encode("utf-8")
        packet = _HEADER.pack(opcode, len(payload)) + payload
        self._pipe.write(packet, deadline)

    def _receive(self, deadline):
        _remaining_ms(deadline)
        opcode, size = _HEADER.unpack(self._pipe.read(_HEADER.size, deadline))
        if size > _MAX_PAYLOAD:
            raise DiscordError("Discord sent an oversized response.")
        raw = self._pipe.read(size, deadline)
        if opcode == _PING:
            self._send(_PONG, raw, deadline)
            return None
        if opcode == _PONG:
            return None
        if opcode not in (_FRAME, _CLOSE):
            raise DiscordError("Unexpected Discord opcode.")
        try:
            packet = json.loads(raw or b"{}")
        except (ValueError, RecursionError) as exc:
            raise DiscordError("Invalid response from Discord.") from exc
        if not isinstance(packet, dict):
            raise DiscordError("Invalid response from Discord.")
        if opcode == _CLOSE:
            raise _error(packet, closing=True)
        if packet.get("evt") == "ERROR":
            raise _error(packet.get("data"))
        return packet

    def _wait_for(self, deadline, nonce=None):
        while True:
            packet = self._receive(deadline)
            if not packet:
                continue
            if nonce is None:
                if packet.get("evt") == "READY":
                    return
            elif packet.get("cmd") == "SET_ACTIVITY" and packet.get("nonce") == nonce:
                return

    def _update(self, activity):
        deadline = time.monotonic() + _TIMEOUT
        try:
            if self._pipe is None:
                self._pipe = _Pipe()
                self._send(_HANDSHAKE, {"v": 1, "client_id": self.client_id}, deadline)
                self._wait_for(deadline)
            nonce = str(uuid.uuid4())
            self._send(_FRAME, {
                "cmd": "SET_ACTIVITY", "nonce": nonce,
                "args": {"pid": os.getpid(), "activity": activity},
            }, deadline)
            self._wait_for(deadline, nonce)
        except BaseException:
            self.close()
            raise

    def set_activity(self, activity: dict) -> None:
        self._update(activity)

    def clear(self) -> None:
        if self._pipe is not None:
            self._update(None)

    def poll(self) -> bool:
        """Answer pings and detect disconnection without re-sending a presence."""
        if self._pipe is None:
            return False
        try:
            deadline = time.monotonic() + 0.75
            while self._pipe.available():
                self._receive(deadline)
            return True
        except BaseException:
            self.close()
            raise
