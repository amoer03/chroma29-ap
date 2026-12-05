#!/usr/bin/env python3
"""Render a CI summary for a 296 × 128 Chroma29 display."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


WIDTH, HEIGHT = 296, 128
BLACK, WHITE, RED = "#000000", "#ffffff", "#ff0000"
BUILD_LABELS = {"passed": "BUILD PASS", "failed": "BUILD FAIL", "running": "BUILD RUNNING"}


def epaper_colors(image):
    palette = Image.new("P", (1, 1))
    palette.putpalette([255, 255, 255, 0, 0, 0, 255, 0, 0])
    return image.quantize(palette=palette, dither=Image.Dither.NONE).convert("RGB")


def bold_font(size):
    for name in ("/System/Library/Fonts/Supplemental/Arial Black.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def fit_font(draw, text, size, width, stroke_width=0):
    font = bold_font(size)
    while size > 8:
        left, _, right, _ = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
        if right - left <= width:
            break
        size -= 1
        font = bold_font(size)
    return font


def draw_history(draw, runs, label):
    draw.text((163, 59), label, font=fit_font(draw, label, 13, 122), fill=BLACK, anchor="lt")
    bottom = 113
    height = 35
    maximum = max(1, max(total for total, _ in runs))
    pitch = 16
    start = 286 - pitch * len(runs) + 2
    for index, (total, failed) in enumerate(runs):
        if total == 0:
            continue
        bar_height = max(1, round(total * height / maximum))
        failure_height = min(bar_height, max(3, round(failed * height / maximum))) if failed else 0
        x = start + pitch * index
        draw.rectangle((x, bottom - bar_height, x + 10, bottom - 1), fill=BLACK)
        if failure_height:
            draw.rectangle((x, bottom - bar_height, x + 10, bottom - bar_height + failure_height - 1), fill=RED)
    draw.line((160, bottom, 285, bottom), fill=BLACK, width=2)


def render(summary):
    runs = [(run["tests"], run["failed"]) for run in summary["runs"]][-8:]
    if not runs or any(type(total) is not int or type(failed) is not int or not 0 <= failed <= total for total, failed in runs):
        raise ValueError("runs must contain non-negative integer tests and failed counts, with failed <= tests")

    project = summary.get("project", "MANHATTAN").strip().upper()
    if not project:
        raise ValueError("project must be a non-empty name")
    build = summary["build"]
    if build not in BUILD_LABELS:
        raise ValueError("build must be passed, failed or running")
    badge = BUILD_LABELS[build]
    image = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"

    draw.text((10, 8), project, font=fit_font(draw, project, 30, 176, stroke_width=1),
              fill=BLACK, stroke_width=1, anchor="lt")
    draw.text((10, 36), "UNIT TESTS", font=bold_font(13), fill=BLACK, anchor="lt")
    badge_font = fit_font(draw, badge, 15, 88)
    accent = RED if build == "failed" else BLACK
    draw.rectangle((192, 10, 285, 33), fill=accent)
    draw.text((239, 22), badge, font=badge_font, fill=WHITE, anchor="mm")
    draw.line((10, 52, 285, 52), fill=BLACK, width=2)

    latest_tests, latest_failures = runs[-1]
    for x, label, value, color, width in (
        (10, "TESTS RUN", str(latest_tests), BLACK, 73),
        (91, "FAILED", str(latest_failures), RED if latest_failures else BLACK, 52),
    ):
        draw.text((x, 59), label, font=fit_font(draw, label, 13, width), fill=color, anchor="lt")
        draw.text((x + 1, 120), value, font=fit_font(draw, value, 44, width, stroke_width=1),
                  fill=color, stroke_width=1, anchor="ls")
    draw.line((151, 59, 151, 114), fill=BLACK, width=2)
    draw_history(draw, runs, f"LAST {len(runs)} RUNS" if len(runs) > 1 else "LATEST RUN")
    return epaper_colors(image)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path, help="JSON with a project, build status and test runs in chronological order")
    parser.add_argument("output", type=Path, help="output PNG")
    args = parser.parse_args()
    try:
        image = render(json.loads(args.summary.read_text()))
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(2, f"Could not render dashboard: {error}\n")
    image.save(args.output)


if __name__ == "__main__":
    main()
