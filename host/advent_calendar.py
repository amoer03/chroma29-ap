#!/usr/bin/env python3
"""Send the current Advent calendar picture to a Chroma29 over USB."""

from __future__ import annotations

import argparse
import io
import logging
import re
import tarfile
import time
from datetime import datetime, time as wall_time
from pathlib import Path
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from PIL import Image
from serial import SerialException

from c29ap import Client, ProtocolError, normalize_mac, open_serial


def calendar_frame(now: datetime, opens_at: wall_time) -> tuple[str, str] | None:
    if now.month != 12 or now.day > 24:
        return None
    phase = "open" if now.time() >= opens_at else "closed"
    return f"{now:%Y-%m-%d}_{phase}", f"{now:%m-%d}_{phase}.png"


def encode_picture(archive: ZipFile | tarfile.TarFile, name: str, dimensions: tuple[int, int]) -> bytes:
    if isinstance(archive, ZipFile):
        picture = archive.read(name)
    else:
        member = archive.getmember(name)
        if not member.isfile():
            raise ValueError(f"{name} must be a regular file in the tarball")
        with archive.extractfile(member) as image_file:
            picture = image_file.read()
    with Image.open(io.BytesIO(picture)) as source:
        if source.size != dimensions:
            raise ValueError(f"{name} is {source.size}, but the display is {dimensions}")
        output = io.BytesIO()
        source.convert("RGB").save(output, "JPEG", quality=82, subsampling=0, optimize=True)
    return output.getvalue()


class CalendarSerial:
    def __init__(self, stream, on_line=None):
        self.stream = stream
        self.on_line = on_line
        self.outcomes: dict[str, str] = {}
        self._tail = b""
        self._rf_event = re.compile(rb"<(XFC|XTO) ([0-9A-F]{16})[\r\n]")

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def write(self, data):
        count = self.stream.write(data)
        # Pace the stream at the UART's 8N1 rate, including across USB packets.
        time.sleep(count * 10 / self.stream.baudrate)
        return count

    def readline(self) -> bytes:
        data = self.stream.readline()
        self._tail += data
        if b"\n" in self._tail:
            lines, self._tail = self._tail.rsplit(b"\n", 1)
            for event, mac in self._rf_event.findall(lines + b"\n"):
                self.outcomes[mac.decode()] = event.decode()
            if self.on_line is not None:
                for line in lines.splitlines():
                    self.on_line(line)
        self._tail = self._tail[-80:]
        return data


def wait_for_delivery(client: Client, stream: CalendarSerial, mac: str, current_slot, slot: str) -> bool:
    queue_grace = time.monotonic() + 180
    while current_slot() == slot:
        status = client.status(mac)
        outcome = stream.outcomes.get(mac)
        if outcome == "XFC" and status["pending"] == 0:
            return True
        if outcome == "XTO" or (status["pending"] == 0 and time.monotonic() >= queue_grace):
            return False
        time.sleep(10)
    return False


def run(args, timezone: ZoneInfo) -> None:
    def current_frame():
        return calendar_frame(datetime.now(timezone), args.open_at)

    def current_slot():
        frame = current_frame()
        return frame[0] if frame else None

    confirmed = args.state.read_text().strip() if args.state.exists() else ""
    connection = None
    last_error = None
    logging.info("Advent calendar started for %s. Doors open at %s in %s", args.mac, args.open_at, timezone.key)

    archive = ZipFile(args.archive) if args.archive.suffix == ".zip" else tarfile.open(args.archive, "r:*")
    with archive:
        expected = {f"12-{day:02d}_{phase}.png" for day in range(1, 25) for phase in ("closed", "open")}
        names = archive.namelist() if isinstance(archive, ZipFile) else archive.getnames()
        missing = expected.difference(names)
        if missing:
            raise ValueError(f"Missing calendar images: {', '.join(sorted(missing))}")

        try:
            while True:
                frame = current_frame()
                if frame is None:
                    if connection is not None:
                        connection.close()
                        connection = None
                    time.sleep(60)
                    continue

                slot, name = frame
                receipt = f"{args.mac} {slot}"
                if receipt == confirmed:
                    time.sleep(10)
                    continue

                try:
                    if connection is None:
                        connection = open_serial(args.port)
                        stream = CalendarSerial(connection)
                        client = Client(stream, timeout=36)
                    ap = client.hello()
                    if not ap["radioOnline"]:
                        raise ProtocolError("AP is waiting for its radio")
                    status = client.status(args.mac)
                    if not status["width"] or not status["height"]:
                        raise ProtocolError("Waiting for the display to report its dimensions")
                    picture = encode_picture(archive, name, (status["width"], status["height"]))
                    if current_slot() != slot:
                        continue
                    stream.outcomes.pop(args.mac, None)
                    client.upload_jpeg(args.mac, picture, dither=0)
                    logging.info("Queued %s over USB for %s", name, args.mac)
                    last_error = None
                    if wait_for_delivery(client, stream, args.mac, current_slot, slot):
                        temporary = args.state.with_suffix(".tmp")
                        temporary.write_text(receipt + "\n")
                        temporary.replace(args.state)
                        confirmed = receipt
                        logging.info("RF delivery confirmed for %s on %s", name, args.mac)
                    elif current_slot() == slot:
                        logging.warning("Still waiting for %s to be delivered. Retrying in 60 seconds", name)
                        time.sleep(60)
                except (SerialException, OSError, ProtocolError) as error:
                    if str(error) != last_error:
                        logging.warning("%s. Retrying in 30 seconds", error)
                        last_error = str(error)
                    if isinstance(error, (SerialException, OSError)) and connection is not None:
                        connection.close()
                        connection = None
                    time.sleep(30)
        finally:
            if connection is not None:
                connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="tarball or ZIP containing the 48 PNGs")
    parser.add_argument("--port", required=True, help="USB serial device of the C5")
    parser.add_argument("--mac", required=True, type=normalize_mac, help="display MAC address")
    parser.add_argument("--timezone", default="Europe/Copenhagen")
    parser.add_argument("--open-at", default=wall_time(8), type=lambda text: datetime.strptime(text, "%H:%M").time(),
                        metavar="HH:MM")
    parser.add_argument("--state", type=Path, help="file for the last confirmed picture")
    parser.add_argument("--preview", action="store_true", help="print the picture due now without opening USB")
    args = parser.parse_args()
    timezone = ZoneInfo(args.timezone)
    if args.preview:
        frame = calendar_frame(datetime.now(timezone), args.open_at)
        print(frame[1] if frame else "No calendar image scheduled today")
        return
    args.state = args.state or args.archive.with_name(f"last-delivery-{args.mac}.txt")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(args, timezone)


if __name__ == "__main__":
    main()
