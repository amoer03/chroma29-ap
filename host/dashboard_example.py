#!/usr/bin/env python3
"""Update one or more dashboard tags from a small JSON configuration."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from c29ap import Client, dimensions, open_serial, text_to_jpeg


def update(config: dict) -> None:
    stream = open_serial(config.get("port"), int(config.get("baud", 115200)))
    client = Client(stream, timeout=float(config.get("timeout", 20)))
    try:
        client.hello()
        for panel in config["panels"]:
            mac = panel["mac"]
            width, height = dimensions(client, mac, panel.get("size"))
            lines = panel.get("lines", [])
            body = "\n".join(str(line) for line in lines)
            jpeg = text_to_jpeg(
                body,
                width,
                height,
                title=panel.get("title"),
                font_path=panel.get("font"),
                font_size=int(panel.get("fontSize", 30)),
                color=panel.get("color", "black"),
                align=panel.get("align", "center"),
            )
            result = client.upload_jpeg(mac, jpeg, dither=int(panel.get("dither", 1)))
            print(f"{mac}: {result['event']}")
    finally:
        stream.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument("--watch", type=float, metavar="SECONDS", help="repeat at this interval")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    while True:
        update(config)
        if not args.watch:
            return 0
        time.sleep(args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
