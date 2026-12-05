#!/usr/bin/env python3
"""Render ACME sale tags and the internet outage counter as Chroma29 PNGs."""

import argparse
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

if __package__:
    from .ci_dashboard import BLACK, HEIGHT, RED, WHITE, WIDTH, bold_font, epaper_colors, fit_font
else:
    from ci_dashboard import BLACK, HEIGHT, RED, WHITE, WIDTH, bold_font, epaper_colors, fit_font


LAST_BREAKDOWN = date(2026, 12, 4)
COPENHAGEN = ZoneInfo("Europe/Copenhagen")


def price_tag():
    image = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"

    draw.rectangle((0, 0, 295, 27), fill=RED)
    draw.text((10, 14), "ACME", font=bold_font(22), fill=WHITE, anchor="lm")
    draw.text((284, 14), "SPECIAL OFFER", font=bold_font(15), fill=WHITE, anchor="rm")

    draw.text((10, 33), "INSTANT TUNNEL", font=fit_font(draw, "INSTANT TUNNEL", 23, 236),
              fill=BLACK, anchor="lt")
    draw.text((11, 57), "Peel. Stick. Beep beep.", font=bold_font(13), fill=BLACK, anchor="lt")
    draw.ellipse((252, 42, 282, 64), fill=BLACK)
    draw.arc((256, 45, 277, 59), 189, 312, fill=WHITE, width=2)
    draw.line((10, 75, 285, 75), fill=BLACK, width=2)

    draw.text((11, 101), "$19.99", font=fit_font(draw, "$19.99", 43, 175), fill=RED, anchor="lm")
    draw.text((284, 88), "WAS $49.99", font=bold_font(13), fill=BLACK, anchor="rt")
    draw.line((233, 93, 284, 93), fill=RED, width=2)
    draw.text((284, 118), "SKU RR-0042", font=bold_font(12), fill=BLACK, anchor="rb")
    return epaper_colors(image)


def pocket_anvil_tag():
    image = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"

    draw.rectangle((0, 0, 295, 127), outline=BLACK, width=2)
    draw.rectangle((178, 2, 293, 125), fill=RED)
    draw.rectangle((12, 12, 72, 32), fill=BLACK)
    draw.text((42, 22), "ACME", font=bold_font(16), fill=WHITE, anchor="mm")
    draw.text((12, 43), "POCKET", font=bold_font(26), fill=BLACK, anchor="lt")
    draw.text((12, 68), "ANVIL", font=bold_font(26), fill=BLACK, anchor="lt")
    draw.polygon([(113, 64), (139, 64), (139, 60), (164, 60), (164, 68),
                  (155, 73), (150, 73), (150, 79), (159, 83), (159, 88),
                  (130, 88), (130, 83), (138, 79), (138, 73), (123, 71)], fill=BLACK)
    draw.line((143, 63, 160, 63), fill=WHITE)
    draw.line((12, 99, 164, 99), fill=BLACK)
    tagline = "Pocket sold separately."
    draw.text((12, 107), tagline, font=fit_font(draw, tagline, 13, 152), fill=BLACK, anchor="lt")

    draw.text((236, 24), "ON SALE", font=bold_font(17), fill=WHITE, anchor="mm")
    draw.line((189, 39, 282, 39), fill=WHITE, width=2)
    price = "$12.95"
    draw.text((236, 64), price, font=fit_font(draw, price, 35, 104), fill=WHITE, anchor="mm")
    draw.text((236, 91), "EACH", font=bold_font(12), fill=WHITE, anchor="mm")
    draw.text((236, 111), "WAS $39.95", font=bold_font(13), fill=WHITE, anchor="mm")
    return epaper_colors(image)


def rocket_skates_tag():
    image = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"

    draw.rectangle((0, 0, WIDTH - 1, 23), fill=RED)
    draw.text((10, 12), "SAVE $30", font=bold_font(18), fill=WHITE, anchor="lm")

    draw.text((10, 28), "NOW", font=bold_font(12), fill=BLACK, anchor="lt")
    draw.text((10, 72), "$", font=bold_font(24), fill=BLACK, anchor="ls")
    dollar_font = bold_font(44)
    draw.text((29, 72), "19", font=dollar_font, fill=BLACK, anchor="ls")
    cents_x = 29 + round(draw.textlength("19", font=dollar_font)) + 4
    draw.text((cents_x, 41), "99", font=bold_font(24), fill=BLACK, anchor="lt")

    draw.text((285, 34), "WAS", font=bold_font(13), fill=BLACK, anchor="rt")
    regular_price = "$49.99"
    regular_font = bold_font(19)
    regular_position = (285, 53)
    draw.text(regular_position, regular_price, font=regular_font, fill=BLACK, anchor="rt")
    left, top, right, bottom = draw.textbbox(regular_position, regular_price, font=regular_font, anchor="rt")
    strike_y = (top + bottom) // 2
    draw.line((left - 2, strike_y, right + 1, strike_y), fill=BLACK)

    draw.line((10, 77, 285, 77), fill=BLACK)
    draw.text((10, 82), "ACME ROCKET-POWERED", font=bold_font(16), fill=BLACK, anchor="lt")
    draw.text((10, 97), "ROLLER SKATES", font=bold_font(16), fill=BLACK, anchor="lt")
    draw.text((10, 113), "Brakes sold separately.", font=bold_font(13), fill=BLACK, anchor="lt")
    return epaper_colors(image)


def breakdown_counter(as_of, last_breakdown=LAST_BREAKDOWN):
    days = max(0, (as_of - last_breakdown).days)
    image = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"
    number = str(days)
    unit = "DAY" if days == 1 else "DAYS"
    draw.text((148, 31), number, font=fit_font(draw, number, 64, 272, stroke_width=1),
              fill=RED, stroke_width=1, anchor="mm")
    draw.text((148, 66), f"{unit} SINCE LAST", font=bold_font(18), fill=BLACK, anchor="mt")
    draw.text((148, 88), "INTERNET BREAKDOWN", font=fit_font(draw, "INTERNET BREAKDOWN", 21, 278),
              fill=BLACK, anchor="mt")
    draw.line((10, 110, 285, 110), fill=BLACK, width=2)
    caption = last_breakdown.strftime("LAST OUTAGE  •  %d %b %Y").upper()
    draw.text((148, 115), caption, font=bold_font(11), fill=BLACK, anchor="mt")
    return epaper_colors(image)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sign", choices=("acme", "acme-anvil", "acme-skates", "internet"))
    parser.add_argument("output", type=Path, help="output PNG")
    parser.add_argument("--as-of", type=date.fromisoformat, help="date to render; defaults to today in Copenhagen")
    args = parser.parse_args()
    if args.sign == "acme":
        image = price_tag()
    elif args.sign == "acme-anvil":
        image = pocket_anvil_tag()
    elif args.sign == "acme-skates":
        image = rocket_skates_tag()
    else:
        image = breakdown_counter(args.as_of or datetime.now(COPENHAGEN).date())
    image.save(args.output)


if __name__ == "__main__":
    main()
