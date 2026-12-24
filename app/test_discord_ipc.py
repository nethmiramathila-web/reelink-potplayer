"""Offline tests of RPC framing, acknowledgements and overlapped pipe I/O."""
import json
import os
import struct
import unittest
from unittest.mock import patch

import discord_ipc as ipc


class Operation:
    def __init__(self, data):
        self.data = data
        self.cancelled = False
        self.event = self

    def cancel(self):
        self.cancelled = True

    def GetOverlappedResult(self, wait):
        return len(self.data), 995 if self.cancelled else 0

    def getbuffer(self):
        return self.data


class FakeWindows:
    GENERIC_READ, GENERIC_WRITE, NULL, OPEN_EXISTING = 1, 2, 0, 3
    FILE_FLAG_OVERLAPPED, ERROR_IO_PENDING, WAIT_OBJECT_0 = 0x40000000, 997, 0

    def __init__(self):
        self.paths = []
        self.closed = []
        self.replies = bytearray()
        self.sent = []
        self.mode = "ok"

    def CreateFile(self, path, *flags):
        self.paths.append(path)
        if self.mode == "offline" or not path.endswith("-2"):
            raise FileNotFoundError()
        self.replies.clear()
        return 72

    def CloseHandle(self, handle):
        self.closed.append(handle)

    def PeekNamedPipe(self, handle):
        return len(self.replies), 0

    def WaitForSingleObject(self, operation, timeout):
        if not operation.data:
            self.timed_out = operation
            return 258
        return 0

    def emit(self, opcode, value):
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.replies.extend(struct.pack("<II", opcode, len(raw)) + raw)

    def WriteFile(self, handle, packet, overlapped):
        opcode, length = struct.unpack("<II", packet[:8])
        raw = packet[8:]
        assert length == len(raw) and overlapped
        body = raw if opcode == 4 else json.loads(raw)
        self.sent.append((opcode, body))
        if opcode == 0:
            if self.mode == "bad ID":
                self.emit(2, {"code": 4000})
            else:
                self.emit(3, b"\x00\x11")
                self.emit(1, {"cmd": "DISPATCH", "evt": "READY"})
        elif opcode == 1:
            self.emit(1, {"cmd": "SET_ACTIVITY", "nonce": "stale"})
            if self.mode == "error":
                self.emit(1, {"evt": "ERROR", "nonce": body["nonce"],
                              "data": {"code": 4000, "message": "Invalid payload"}})
            elif self.mode == "ok":
                self.emit(1, {"cmd": "SET_ACTIVITY", "nonce": body["nonce"], "evt": None})
        return Operation(packet), 0

    def ReadFile(self, handle, length, overlapped):
        assert overlapped
        # Deliberately split frames in the middle of headers and strings.
        data = bytes(self.replies[:min(length, 3)])
        del self.replies[:len(data)]
        return Operation(data), self.ERROR_IO_PENDING


class DiscordIPCTest(unittest.TestCase):
    def setUp(self):
        self.win = FakeWindows()
        mock = patch.object(ipc, "win", self.win)
        mock.start()
        self.addCleanup(mock.stop)
        self.client = ipc.DiscordIPC("123456789012345678")
        self.addCleanup(self.client.close)

    def test_handshake_activity_and_clear(self):
        activity = {"type": 3, "details": "映画 🎥", "state": "Movie"}
        self.client.set_activity(activity)
        self.client.clear()
        self.assertEqual(self.win.paths[-1], r"\\.\pipe\discord-ipc-2")
        self.assertEqual(len(self.win.paths), 3)
        handshake, pong, set_cmd, clear_cmd = self.win.sent
        self.assertEqual(handshake, (0, {"v": 1, "client_id": "123456789012345678"}))
        self.assertEqual(pong, (4, b"\x00\x11"))
        self.assertEqual(set_cmd[1]["cmd"], "SET_ACTIVITY")
        self.assertEqual(set_cmd[1]["args"], {"activity": activity, "pid": os.getpid()})
        self.assertIsNone(clear_cmd[1]["args"]["activity"])
        self.assertNotEqual(set_cmd[1]["nonce"], clear_cmd[1]["nonce"])
        self.client.close()
        self.client.clear()
        self.assertEqual(self.win.closed, [72])

    def test_poll_and_reconnect(self):
        self.client.set_activity({})
        self.win.emit(3, b"abcd")
        self.assertTrue(self.client.poll())
        self.assertEqual(self.win.sent[-1], (4, b"abcd"))
        self.win.emit(2, {"message": "Disconnected"})
        with self.assertRaisesRegex(ipc.DiscordError, "Disconnected"):
            self.client.poll()
        self.assertFalse(self.client.poll())
        self.client.set_activity({})
        self.assertEqual(sum(op == 0 for op, _ in self.win.sent), 2)

    def test_timeout_waiting_for_matching_nonce(self):
        self.win.mode = "timeout"
        with self.assertRaises(TimeoutError):
            self.client.set_activity({})
        self.assertTrue(self.win.timed_out.cancelled)
        self.assertEqual(self.win.closed, [72])

    def test_invalid_id_and_errors(self):
        with self.assertRaises(ValueError):
            ipc.DiscordIPC("client-secret")
        for mode, message in [("offline", "desktop"), ("bad ID", "Application ID"),
                              ("error", "Invalid payload")]:
            with self.subTest(mode=mode):
                self.win.mode = mode
                with self.assertRaisesRegex(ipc.DiscordError, message):
                    self.client.set_activity({})
        self.assertEqual(len(self.win.paths), 16)
        self.assertEqual(self.win.closed, [72, 72])

    def test_oversized_response(self):
        self.client.set_activity({})
        self.win.replies.extend(struct.pack("<II", 1, 0xFFFFFFFF))
        with self.assertRaisesRegex(ipc.DiscordError, "oversized"):
            self.client.poll()


if __name__ == "__main__":
    unittest.main()
