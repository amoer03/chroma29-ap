#!/usr/bin/env python3
"""USB client and command line tool for the C29AP1 dashboard protocol."""

from __future__ import annotations

import argparse
import io
import json
import os
import time
import zlib
from pathlib import Path
from typing import Any, BinaryIO, Iterable


PREFIX = b"C29AP1 "
DEFAULT_BAUD = 115200


class ProtocolError(RuntimeError):
    """The access point rejected a command or returned malformed data."""


class TimeoutError(ProtocolError):
    """No matching access-point response arrived before the deadline."""


class Client:
    """C29AP1 client over an already-open pyserial-compatible stream."""

    def __init__(self, stream: BinaryIO, timeout: float = 15.0):
        self.stream = stream
        self.timeout = timeout
        self._next_id = 1

    def _id(self) -> int:
        request_id = self._next_id
        self._next_id += 1
        return request_id

    def _write_command(self, command: dict[str, Any]) -> None:
        encoded = json.dumps(command, separators=(",", ":")).encode("utf-8")
        self.stream.write(PREFIX + encoded + b"\n")
        flush = getattr(self.stream, "flush", None)
        if flush:
            flush()

    def _read_message(self, request_id: int, deadline: float) -> dict[str, Any]:
        while time.monotonic() < deadline:
            line = self.stream.readline()
            if not line:
                continue
            offset = line.find(PREFIX)
            if offset < 0:
                continue  # ordinary OpenEPaperLink log output
            try:
                message = json.loads(line[offset + len(PREFIX) :])
            except json.JSONDecodeError:
                continue  # a concurrent log line may have interrupted startup output
            if message.get("id") != request_id:
                continue
            if not message.get("ok", False):
                raise ProtocolError(
                    f"{message.get('error', 'error')}: {message.get('message', 'command failed')}"
                )
            return message
        raise TimeoutError(f"timed out waiting for request {request_id}")

    def request(self, cmd: str, **fields: Any) -> dict[str, Any]:
        request_id = self._id()
        self._write_command({"id": request_id, "cmd": cmd, **fields})
        return self._read_message(request_id, time.monotonic() + self.timeout)

    def hello(self) -> dict[str, Any]:
        # A USB-to-UART adapter can reset the AP as the serial port opens.
        deadline = time.monotonic() + self.timeout
        while True:
            request_id = self._id()
            self._write_command({"id": request_id, "cmd": "hello"})
            try:
                return self._read_message(request_id, min(deadline, time.monotonic() + 1))
            except TimeoutError:
                if time.monotonic() >= deadline:
                    raise

    def status(self, mac: str) -> dict[str, Any]:
        return self.request("status", mac=normalize_mac(mac))

    def list_tags(self) -> list[dict[str, Any]]:
        request_id = self._id()
        self._write_command({"id": request_id, "cmd": "list"})
        deadline = time.monotonic() + self.timeout
        tags: list[dict[str, Any]] = []
        while True:
            message = self._read_message(request_id, deadline)
            event = message.get("event")
            if event == "tag":
                tags.append(message)
            elif event == "list_end":
                return tags

    def upload_jpeg(
        self,
        mac: str,
        jpeg: bytes,
        *,
        dither: int = 1,
        rotate: int | None = None,
        lut: int | None = None,
        invert: int | None = None,
        ttl: int = 0,
    ) -> dict[str, Any]:
        request_id = self._id()
        header: dict[str, Any] = {
            "id": request_id,
            "cmd": "image",
            "mac": normalize_mac(mac),
            "length": len(jpeg),
            "crc32": f"{zlib.crc32(jpeg) & 0xFFFFFFFF:08x}",
            "dither": dither,
            "ttl": ttl,
        }
        if rotate is not None:
            header["rotate"] = rotate
        if lut is not None:
            header["lut"] = lut
        if invert is not None:
            header["invert"] = invert

        self._write_command(header)
        deadline = time.monotonic() + self.timeout
        ready = self._read_message(request_id, deadline)
        if ready.get("event") != "ready":
            raise ProtocolError(f"expected ready, got {ready.get('event')!r}")

        view = memoryview(jpeg)
        for offset in range(0, len(view), 1024):
            self.stream.write(view[offset : offset + 1024])
        flush = getattr(self.stream, "flush", None)
        if flush:
            flush()

        queued = self._read_message(request_id, time.monotonic() + self.timeout)
        if queued.get("event") != "queued":
            raise ProtocolError(f"expected queued, got {queued.get('event')!r}")
        return queued


def normalize_mac(mac: str) -> str:
    cleaned = "".join(ch for ch in mac if ch not in ":- ").upper()
    if len(cleaned) != 16 or any(ch not in "0123456789ABCDEF" for ch in cleaned):
        raise ValueError("tag MAC must contain exactly 16 hexadecimal digits")
    return cleaned


def open_serial(port: str | None, baud: int = DEFAULT_BAUD):
    try:
        import serial
        from serial.tools import list_ports
    except ImportError as exc:
        raise SystemExit("pyserial is required: python -m pip install -r host/requirements.txt") from exc

    if port is None:
        candidates = [
            item.device
            for item in list_ports.comports()
            if item.vid in {0x303A, 0x10C4, 0x1A86} or "USB" in (item.description or "").upper()
        ]
        if len(candidates) != 1:
            found = ", ".join(candidates) if candidates else "none"
            raise SystemExit(f"specify --port (automatic candidates: {found})")
        port = candidates[0]

    stream = serial.Serial(baudrate=baud, timeout=0.2, write_timeout=10)
    stream.dtr = False
    stream.rts = False
    stream.port = port
    stream.open()
    if os.name == "posix":
        import termios

        attributes = termios.tcgetattr(stream.fileno())
        attributes[2] &= ~termios.HUPCL
        termios.tcsetattr(stream.fileno(), termios.TCSANOW, attributes)
    return stream


def _pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps
    except ImportError as exc:
        raise SystemExit("Pillow is required: python -m pip install -r host/requirements.txt") from exc
    return Image, ImageDraw, ImageFont, ImageOps


def image_to_jpeg(path: Path, width: int, height: int, fit: str = "contain") -> bytes:
    Image, _ImageDraw, _ImageFont, ImageOps = _pillow()
    with Image.open(path) as source:
        source = source.convert("RGB")
        if fit == "cover":
            output = ImageOps.fit(source, (width, height), method=Image.Resampling.LANCZOS)
        elif fit == "stretch":
            output = source.resize((width, height), Image.Resampling.LANCZOS)
        else:
            output = Image.new("RGB", (width, height), "white")
            contained = ImageOps.contain(source, (width, height), Image.Resampling.LANCZOS)
            output.paste(contained, ((width - contained.width) // 2, (height - contained.height) // 2))
    buffer = io.BytesIO()
    output.save(buffer, "JPEG", quality=95, subsampling=0)
    return buffer.getvalue()


def _load_font(ImageFont, path: str | None, size: int):
    if path:
        return ImageFont.truetype(path, size)
    for candidate in ("DejaVuSans.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def _wrap_pixels(draw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = current + " " + word
            if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def text_to_jpeg(
    text: str,
    width: int,
    height: int,
    *,
    title: str | None = None,
    font_path: str | None = None,
    font_size: int = 30,
    color: str = "black",
    align: str = "center",
) -> bytes:
    Image, ImageDraw, ImageFont, _ImageOps = _pillow()
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    body_font = _load_font(ImageFont, font_path, font_size)
    title_font = _load_font(ImageFont, font_path, max(font_size, int(font_size * 1.15)))
    ink = (220, 0, 0) if color == "red" else (0, 0, 0)
    margin = max(4, width // 40)
    y = margin

    if title:
        box = draw.textbbox((0, 0), title, font=title_font)
        title_width = box[2] - box[0]
        draw.text(((width - title_width) // 2, y), title, font=title_font, fill=ink)
        y += box[3] - box[1] + margin
        draw.line((margin, y, width - margin, y), fill=ink, width=max(1, height // 64))
        y += margin

    lines = _wrap_pixels(draw, text, body_font, width - 2 * margin)
    line_box = draw.textbbox((0, 0), "Ag", font=body_font)
    line_height = max(1, line_box[3] - line_box[1] + max(2, font_size // 5))
    block_height = line_height * len(lines)
    y = max(y, y + max(0, (height - y - margin - block_height) // 2))
    for line in lines:
        line_width = draw.textbbox((0, 0), line, font=body_font)[2]
        if align == "left":
            x = margin
        elif align == "right":
            x = width - margin - line_width
        else:
            x = (width - line_width) // 2
        draw.text((x, y), line, font=body_font, fill=ink)
        y += line_height

    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95, subsampling=0)
    return buffer.getvalue()


def dimensions(client: Client, mac: str, override: str | None) -> tuple[int, int]:
    if override:
        try:
            width, height = (int(value) for value in override.lower().split("x", 1))
            return width, height
        except (ValueError, TypeError) as exc:
            raise SystemExit("--size must look like 296x128") from exc
    status = client.status(mac)
    width, height = int(status.get("width", 0)), int(status.get("height", 0))
    if width <= 0 or height <= 0:
        raise SystemExit("the AP has no display dimensions for this tag; use --size WIDTHxHEIGHT")
    return width, height


def print_json(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Control OpenEPaperLink/Chroma displays over USB")
    parser.add_argument("--port", default=os.environ.get("C29AP_PORT"), help="serial port; auto-detected if unique")
    parser.add_argument("--baud", type=int, default=DEFAULT_BAUD)
    parser.add_argument("--timeout", type=float, default=20)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("hello")
    sub.add_parser("list")
    status = sub.add_parser("status")
    status.add_argument("mac")

    image = sub.add_parser("image")
    image.add_argument("mac")
    image.add_argument("file", type=Path)
    image.add_argument("--size")
    image.add_argument("--fit", choices=("contain", "cover", "stretch"), default="contain")
    image.add_argument("--dither", type=int, default=1)
    image.add_argument("--rotate", type=int)
    image.add_argument("--lut", type=int)
    image.add_argument("--invert", type=int, choices=(0, 1))
    image.add_argument("--ttl", type=int, default=0)

    text = sub.add_parser("text")
    text.add_argument("mac")
    text.add_argument("text")
    text.add_argument("--title")
    text.add_argument("--size")
    text.add_argument("--font")
    text.add_argument("--font-size", type=int, default=30)
    text.add_argument("--color", choices=("black", "red"), default="black")
    text.add_argument("--align", choices=("left", "center", "right"), default="center")
    text.add_argument("--dither", type=int, default=1)
    text.add_argument("--rotate", type=int)
    text.add_argument("--lut", type=int)
    text.add_argument("--ttl", type=int, default=0)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    stream = open_serial(args.port, args.baud)
    client = Client(stream, timeout=args.timeout)
    try:
        hello = client.hello()
        if args.command == "hello":
            print_json(hello)
        elif args.command == "list":
            print_json(client.list_tags())
        elif args.command == "status":
            print_json(client.status(args.mac))
        elif args.command == "image":
            width, height = dimensions(client, args.mac, args.size)
            jpeg = image_to_jpeg(args.file, width, height, args.fit)
            print_json(
                client.upload_jpeg(
                    args.mac,
                    jpeg,
                    dither=args.dither,
                    rotate=args.rotate,
                    lut=args.lut,
                    invert=args.invert,
                    ttl=args.ttl,
                )
            )
        elif args.command == "text":
            width, height = dimensions(client, args.mac, args.size)
            jpeg = text_to_jpeg(
                args.text,
                width,
                height,
                title=args.title,
                font_path=args.font,
                font_size=args.font_size,
                color=args.color,
                align=args.align,
            )
            print_json(
                client.upload_jpeg(
                    args.mac,
                    jpeg,
                    dither=args.dither,
                    rotate=args.rotate,
                    lut=args.lut,
                    ttl=args.ttl,
                )
            )
    finally:
        stream.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
