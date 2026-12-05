#!/usr/bin/env python3
"""Run Advent doors and optional dashboard displays in a single USB session."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import re
import tarfile
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from serial import SerialException

from advent_calendar import CalendarSerial, encode_picture
from c29ap import Client, ProtocolError, normalize_mac, open_serial
from ci_dashboard import render as render_ci
from shelf_signs import breakdown_counter, rocket_skates_tag


DOORS = tuple(str(day) for day in range(1, 25))


def door_frame(now, door, opens_at):
    opened = now.day > door or (now.day == door and now.time() >= opens_at)
    phase = "open" if opened else "closed"
    return f"{now.year}-12-{door:02d}_{phase}", f"12-{door:02d}_{phase}.png"


def load_json(path):
    return json.loads(path.read_text()) if path.exists() else {}


def save_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def load_extra_displays(path):
    displays = {}
    for address, config in json.loads(path.read_text()).items():
        mac = normalize_mac(address)
        if mac in displays:
            raise ValueError(f"{path} lists {mac} more than once")
        kind = config["kind"]
        if kind == "ci":
            displays[mac] = (kind, path.parent / config["summary"])
        elif kind == "internet":
            displays[mac] = (kind, date.fromisoformat(config["since"]))
        elif kind == "acme-skates":
            displays[mac] = (kind, None)
        else:
            raise ValueError(f"{path}: unknown display kind {kind!r} for {mac}")
    return displays


def extra_frame(now, config):
    kind, source = config
    if kind == "ci":
        image = render_ci(json.loads(source.read_text()))
    elif kind == "internet":
        image = breakdown_counter(now.date(), source)
    else:
        image = rocket_skates_tag()
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95, subsampling=0)
    jpeg = buffer.getvalue()
    return hashlib.sha256(jpeg).hexdigest(), jpeg


def wait_for_rf_queue(client, stream, mac):
    # Image conversion and writes to the AP's flash can interrupt UART input.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        time.sleep(0.75)
        if client.status(mac)["pending"] or stream.outcomes.get(mac) == "XFC":
            return True
    return False


def write_rf_log(path, line):
    with path.open("a") as log:
        log.write(f"{datetime.now().astimezone().isoformat(timespec='milliseconds')} {line}\n")


def run(args):
    zone = ZoneInfo(args.timezone)
    doors = load_json(args.map)
    if doors:
        doors = {day: normalize_mac(mac) for day, mac in doors.items()}
        if not set(doors).issubset(DOORS) or len(set(doors.values())) != len(doors):
            raise ValueError(f"{args.map} must assign distinct MAC addresses to doors 1–24")
    extras = load_extra_displays(args.extras) if args.extras else {}
    if set(doors.values()) & extras.keys():
        raise ValueError("An extra display is already assigned an Advent door")
    confirmed = load_json(args.state)
    extra_confirmed = load_json(args.extra_state) if extras else {}
    in_flight = {}
    connection = None
    last_inventory = None
    last_error = None
    last_radio_state = {}
    last_frame_error = {}

    def rf_line(line):
        if args.rf_log and re.search(rb"<(ADR|RQB|RFA|RFS|RTX|RUL|XTO|XFC)|>SDA|blockrequest|v2: block at|No data for|CC1110|rst:|radio unavailable", line, re.I):
            write_rf_log(args.rf_log, line.decode("utf-8", "replace"))

    with tarfile.open(args.archive, "r:gz") as archive:
        expected = {f"12-{int(day):02d}_{phase}.png" for day in DOORS for phase in ("closed", "open")}
        if not expected.issubset(archive.getnames()):
            raise ValueError("The image tarball must contain both pictures for each of the 24 doors")
        try:
            while True:
                now = datetime.now(zone)
                advent = now.month == 12 and now.day <= 24
                if not advent and not extras:
                    if connection is not None:
                        connection.close()
                        connection = None
                        in_flight.clear()
                    time.sleep(60)
                    continue

                try:
                    if connection is None:
                        connection = open_serial(args.port)
                        stream = CalendarSerial(connection, rf_line)
                        client = Client(stream, timeout=36)
                    radio = client.hello()
                    if not radio.get("radioOnline") or not radio.get("subGhzChannel"):
                        raise ProtocolError("Waiting for the sub-GHz AP")

                    channel = radio["subGhzChannel"]
                    tags = {
                        tag["mac"]: tag for tag in client.list_tags()
                        if tag["channel"] == channel and (tag["width"], tag["height"]) == (296, 128)
                    }
                    inventory = tuple(sorted(tags))
                    if args.rf_log:
                        for mac, tag in tags.items():
                            status = (tag["lastSeen"], tag["pending"], tag["rssi"])
                            if last_radio_state.get(mac) != status:
                                last_radio_state[mac] = status
                                write_rf_log(args.rf_log, f"STATUS {mac} lastSeen={status[0]} pending={status[1]} rssi={status[2]}")
                    if inventory != last_inventory:
                        logging.info("Channel %d has %d eligible displays: %s", channel, len(tags), ", ".join(inventory))
                        last_inventory = inventory
                    available_doors = [day for day in DOORS if day not in doors] if advent else []
                    unassigned = [mac for mac in inventory if mac not in doors.values() and mac not in extras]
                    added = dict(zip(available_doors, unassigned))
                    if added:
                        doors.update(added)
                        save_json(args.map, doors)
                        logging.info("Assigned %d of 24 doors in %s", len(doors), args.map)

                    targets = [(doors.get(day), day) for day in DOORS] if advent else []
                    targets.extend((mac, None) for mac in extras)
                    for mac, day in targets:
                        if mac not in tags:
                            continue
                        receipts, state_file = (confirmed, args.state) if day else (extra_confirmed, args.extra_state)
                        label = f"Door {day}" if day else f"{extras[mac][0]} ({mac})"
                        previous, queued_at = in_flight.get(mac, (None, 0))
                        outcome = stream.outcomes.get(mac)
                        pending = tags[mac]["pending"]
                        if previous and outcome == "XFC" and pending == 0:
                            receipts[mac] = previous
                            save_json(state_file, receipts)
                            in_flight.pop(mac)
                            stream.outcomes.pop(mac, None)
                            logging.info("%s: RF delivery confirmed for %s", label, mac)
                            previous = None
                        if pending and not previous:
                            continue
                        if day:
                            slot, name = door_frame(now, int(day), args.open_at)
                        else:
                            try:
                                slot, jpeg = extra_frame(now, extras[mac])
                            except (OSError, KeyError, TypeError, ValueError) as error:
                                if last_frame_error.get(mac) != str(error):
                                    logging.warning("%s: %s. Will retry", label, error)
                                    last_frame_error[mac] = str(error)
                                continue
                            last_frame_error.pop(mac, None)
                            name = extras[mac][0]
                        if receipts.get(mac) == slot:
                            continue
                        if previous == slot and outcome != "XTO" and (pending or time.monotonic() - queued_at < 180):
                            continue
                        active = sum(other in tags and tags[other]["pending"] > 0 for other in in_flight)
                        if previous is None and active >= args.max_in_flight:
                            continue

                        if day:
                            jpeg = encode_picture(archive, name, (296, 128))
                        stream.outcomes.pop(mac, None)
                        try:
                            client.upload_jpeg(mac, jpeg, dither=0)
                        except ProtocolError as error:
                            logging.warning("%s: %s. Will retry", label, error)
                            in_flight[mac] = (slot, time.monotonic() - 150)
                            continue
                        in_flight[mac] = (slot, time.monotonic())
                        logging.info("%s: queued %s for %s", label, name, mac)
                        if wait_for_rf_queue(client, stream, mac):
                            tags[mac]["pending"] = 1
                            logging.info("%s: image ready on AP for %s", label, mac)
                    last_error = None
                    time.sleep(10)
                except (SerialException, OSError, ProtocolError) as error:
                    if str(error) != last_error:
                        logging.warning("%s. Retrying in 30 seconds", error)
                        last_error = str(error)
                    if isinstance(error, (SerialException, OSError)) and connection is not None:
                        connection.close()
                        connection = None
                        in_flight.clear()
                    time.sleep(30)
        finally:
            if connection is not None:
                connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="tarball containing both pictures for all 24 doors")
    parser.add_argument("--port", required=True)
    parser.add_argument("--map", type=Path, help="day-to-MAC map, created at the first successful discovery")
    parser.add_argument("--state", type=Path, help="last confirmed picture for each display")
    parser.add_argument("--extras", type=Path, help="JSON mapping additional tag MACs to dashboard types")
    parser.add_argument("--extra-state", type=Path, help="last confirmed image for each additional display")
    parser.add_argument("--rf-log", type=Path, help="write AP RF events and changes in tag status")
    parser.add_argument("--max-in-flight", type=int, default=24, choices=range(1, 25), metavar="1–24")
    parser.add_argument("--timezone", default="Europe/Copenhagen")
    parser.add_argument("--open-at", default="08:00", type=lambda text: datetime.strptime(text, "%H:%M").time())
    args = parser.parse_args()
    args.map = args.map or args.archive.with_name("door-map.json")
    args.state = args.state or args.archive.with_name("door-deliveries.json")
    args.extra_state = args.extra_state or args.archive.with_name("extra-deliveries.json")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(args)


if __name__ == "__main__":
    main()
