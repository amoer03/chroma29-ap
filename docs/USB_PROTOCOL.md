# C29AP1 USB dashboard protocol

## Overview

`C29AP1` lets a host control the OpenEPaperLink access point over the same USB
serial connection used for logs. The ESP32-C6 handles tag discovery, image
conversion and queuing. The CC1101 delivers the image over RF. The Wi-Fi web
interface uses the same queue.

Serial settings are **115200 baud, 8 data bits, no parity, 1 stop bit**.

Every command and structured response is one UTF-8 JSON line prefixed with:

```text
C29AP1 
```

Ordinary OpenEPaperLink log lines do not have this prefix and clients must
ignore them. Each command contains a numeric `id`; every response for that
command repeats it.

## Commands

### Hello

```text
C29AP1 {"id":1,"cmd":"hello"}
```

The response reports protocol version, radio state and tag count:

```text
C29AP1 {"id":1,"ok":true,"event":"hello","protocol":1,"radioState":1,"radioOnline":true,"subGhz":true,"subGhzChannel":104,"tagCount":2}
```

`ping` has the same fields with event `pong`.

### List tags

```text
C29AP1 {"id":2,"cmd":"list"}
```

The AP returns `list_start`, zero or more `tag` records, then `list_end`.
Each tag record includes its 16-digit MAC, alias, hardware type, pixel size,
last-seen time, RSSI, LQI, battery voltage and pending count.

### Tag status

```text
C29AP1 {"id":3,"cmd":"status","mac":"0011223344556677"}
```

The response is one `status` record with the same fields as a list entry.

### Upload an image

First send a JSON header:

```text
C29AP1 {"id":4,"cmd":"image","mac":"0011223344556677","length":12345,"crc32":"89abcdef","dither":1,"ttl":0}
```

Required fields:

- `mac`: 16 hexadecimal digits, in OpenEPaperLink display order.
- `length`: JPEG payload length, 1 through 49,152 bytes.
- `crc32`: lowercase or uppercase eight-digit IEEE CRC-32.

Optional fields:

- `dither`: OpenEPaperLink conversion mode; default `1`.
- `rotate`: tag rotation value.
- `lut`: waveform/LUT selection.
- `invert`: `0` or `1`.
- `ttl`: image time-to-live; default `0`.

The AP validates the header and allocates memory before answering:

```text
C29AP1 {"id":4,"ok":true,"event":"ready","length":12345}
```

Only after `ready`, send exactly `length` raw JPEG bytes with no delimiter.
The AP calculates CRC-32 while receiving. A successful upload ends with:

```text
C29AP1 {"id":4,"ok":true,"event":"queued","length":12345,"radioState":1}
```

`queued` means the image has entered OpenEPaperLink's normal conversion and RF
queue. The tag displays it on its next check-in; it does not mean the panel has
already refreshed.

If the payload stops for 30 seconds, the AP releases its buffer and reports a
`timeout` error. A CRC mismatch is never queued.

## Errors

Errors use the same request ID:

```text
C29AP1 {"id":4,"ok":false,"error":"unknown_tag","message":"tag has not checked in to this access point"}
```

Defined error names include `bad_json`, `bad_mac`, `bad_length`, `bad_crc`,
`unknown_tag`, `busy`, `no_memory`, `crc_mismatch`, `timeout` and
`unknown_command`.

## Text and dashboards

Text is rendered by the host rather than the ESP32. `host/c29ap.py text`
queries the tag's pixel dimensions, renders the requested text into a JPEG
with Pillow, and uses the image command. This keeps fonts and layout logic on
the Raspberry Pi, where dashboard applications can change them freely without
reflashing the AP.

The multi-panel example uses the same API and can update any number of tags in
one process. A newer queued image replaces an older waiting image for the same
tag, matching the normal OpenEPaperLink web-upload behavior.
