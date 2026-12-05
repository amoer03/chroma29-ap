import io
import json
import unittest
import zlib
from unittest.mock import patch

from host.c29ap import Client, PREFIX, TimeoutError, normalize_mac


class FakeSerial:
    def __init__(self):
        self.responses = []
        self.writes = bytearray()
        self.expected_payload = 0
        self.request_id = 0
        self.payload = bytearray()

    def write(self, data):
        data = bytes(data)
        self.writes.extend(data)
        if self.expected_payload:
            self.payload.extend(data)
            if len(self.payload) >= self.expected_payload:
                self.responses.append(
                    PREFIX + json.dumps({"id": self.request_id, "ok": True, "event": "queued"}).encode() + b"\n"
                )
                self.expected_payload = 0
            return len(data)

        if data.startswith(PREFIX):
            command = json.loads(data[len(PREFIX) :])
            self.request_id = command["id"]
            if command["cmd"] == "hello":
                self.responses.extend(
                    [b"ordinary boot log\n", PREFIX + json.dumps({"id": self.request_id, "ok": True, "event": "hello"}).encode() + b"\n"]
                )
            elif command["cmd"] == "image":
                self.expected_payload = command["length"]
                self.responses.append(
                    PREFIX + json.dumps({"id": self.request_id, "ok": True, "event": "ready"}).encode() + b"\n"
                )
        return len(data)

    def readline(self):
        return self.responses.pop(0) if self.responses else b""

    def flush(self):
        pass


class ClientTests(unittest.TestCase):
    def test_normalize_mac(self):
        self.assertEqual(normalize_mac("00:11:22:33:44:55:66:77"), "0011223344556677")
        with self.assertRaises(ValueError):
            normalize_mac("1234")

    def test_filters_log_lines(self):
        fake = FakeSerial()
        result = Client(fake, timeout=0.1).hello()
        self.assertEqual(result["event"], "hello")

    def test_hello_retries_after_startup_timeout(self):
        fake = FakeSerial()
        client = Client(fake, timeout=0.1)
        read_message = client._read_message

        def delayed_reply(request_id, deadline):
            if request_id == 1:
                raise TimeoutError("AP booting")
            return read_message(request_id, deadline)

        with patch.object(client, "_read_message", side_effect=delayed_reply):
            self.assertEqual(client.hello()["id"], 2)

    def test_upload_crc_and_payload(self):
        fake = FakeSerial()
        payload = b"jpeg bytes\x00\xff" * 20
        result = Client(fake, timeout=0.1).upload_jpeg("0011223344556677", payload)
        self.assertEqual(result["event"], "queued")
        command_line = bytes(fake.writes).split(b"\n", 1)[0]
        command = json.loads(command_line[len(PREFIX) :])
        self.assertEqual(command["crc32"], f"{zlib.crc32(payload) & 0xFFFFFFFF:08x}")
        self.assertEqual(bytes(fake.payload), payload)


if __name__ == "__main__":
    unittest.main()
