# Chroma29 Wi-Fi and USB Access Point

Run the OpenEPaperLink web interface and the C29AP1 USB dashboard protocol on
one ESP32. Both use the same tag database, image conversion and RF queue.
The AP sends updates to Chroma tags when they check in. A USB host can send
images without a Wi-Fi connection.

## ESP32-C5 with a Chroma29 radio

The `ESP32_C5_CC1110_USB_AP` build uses a spare CC1110-based Chroma29 as the
sub-GHz radio. See the [radio bridge build and wiring](CC1110_Radio/README.md).

## NodeMCU ESP32 with CC1101

The `NodeMCU` branch adds `ESP32_NodeMCU_SubGhz_USB_AP` for the original
ESP32 NodeMCU-32S with 4 MB flash. It uses the pin assignments recovered
from the working AP.

| CC1101 | NodeMCU ESP32 |
|---|---|
| VCC | 3V3 |
| GND | GND |
| SCK | GPIO18 |
| MOSI / SI | GPIO13 |
| MISO / SO | GPIO27 |
| CSN | GPIO32 |
| GDO0 | GPIO25 |
| GDO2 | GPIO26 |

Use the board's USB connector for the dashboard protocol at 115200 baud.
On macOS this USB-to-UART adapter typically appears as `/dev/cu.usbserial-…`.
Download `chroma29-nodemcu-usb-ap` from the [NodeMCU GitHub Actions builds](https://github.com/amoer03/chroma29-usb-ap/actions/workflows/nodemcu.yml?query=branch%3ANodeMCU).
The full image includes the AP application and web interface. Flash it to a
fresh board at `0x0` with `esptool --chip esp32 --port PORT write-flash 0x0 chroma29-nodemcu-full.bin`.
The full image reinitializes stored settings and the tag database.

Build from source in `ESP32_AP-Flasher` with
`pio run -e ESP32_NodeMCU_SubGhz_USB_AP` and
`pio run -e ESP32_NodeMCU_SubGhz_USB_AP -t buildfs`.

The local radio uses the saved sub-GHz channel before Wi-Fi connects. After a
normal boot, USB and web uploads can queue a local image before the clock
synchronizes. Time-of-day sleep schedules take effect once the clock is valid.
For USB-only operation, use the commands below. For web uploads without
internet access, use the local Wi-Fi network or the AP's configuration hotspot.

## Hardware

### ESP32-C6

Use an ESP32-C6 board with 8 MB flash and native USB, such as the Espressif
ESP32-C6-DevKitC-1 or Waveshare ESP32-C6-DEV-KIT-N8, a 3.3 V CC1101 module
such as the Ebyte E07-900M10S, and an 868 MHz antenna.

| CC1101 | ESP32-C6 |
|---|---|
| VCC | 3V3 |
| GND | GND |
| SCK | GPIO6 |
| MOSI / SI | GPIO7 |
| MISO / SO | GPIO2 |
| CSN | GPIO10 |
| GDO0 | GPIO18 |
| GDO2 | GPIO19 |

Use the C6's native USB connector for the host. On boards with separate USB
and UART connectors, choose the one labelled **USB**. GPIO12 and GPIO13
are used by native USB. The pin assignments live in
[`build_local_radio.py`](ESP32_AP-Flasher/build_local_radio.py).

## Build and flash

On a fresh board, download `chroma29-c6-full.bin` from
[Releases](https://github.com/amoer03/chroma29-usb-ap/releases) and flash it
at address `0x0` using esptool. The combined image includes LittleFS and
reinitializes the board's stored settings and tag database.

```bash
esptool --chip esp32c6 --port /dev/ttyACM0 write-flash 0x0 chroma29-c6-full.bin
```

On macOS, use the board's `/dev/cu.usbmodem…` port in place of
`/dev/ttyACM0`.

### Build from source

Build the C6 application and load its LittleFS image. The filesystem contains
the upstream web interface and the Chroma29 tag definition.

```bash
cd ESP32_AP-Flasher
pio run -e ESP32_C6_CHROMA_USB_AP
pio run -e ESP32_C6_CHROMA_USB_AP -t upload
pio run -e ESP32_C6_CHROMA_USB_AP -t uploadfs
cd ..
```

## Wi-Fi setup

Join the OpenEPaperLink configuration hotspot and follow the
setup page. The default sub-GHz channel is 104 (868.027 MHz). The usual
OpenEPaperLink web controls remain available on your Wi-Fi network. The
C6 build supports the Chroma sub-GHz RF path.

## Send an image over USB

Install the host dependencies and find tags that have checked in:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r host/requirements.txt
python host/c29ap.py --port /dev/ttyACM0 hello
python host/c29ap.py --port /dev/ttyACM0 list
```

Send an image or render text on the host and transmit it over USB:

```bash
python host/c29ap.py --port /dev/ttyACM0 image 0011223344556677 dashboard.png
python host/c29ap.py --port /dev/ttyACM0 text 0011223344556677 \
  "Temperature 21.4 C" --title "Workshop" --font-size 28
```

For several dashboards, copy `host/dashboard.example.json`, fill in the tag
MACs shown by `list`, and run:

```bash
python host/dashboard_example.py dashboard.json
# or refresh periodically
python host/dashboard_example.py dashboard.json --watch 300
```

The host tool resizes images to the tag's pixel dimensions and sends JPEG
bytes. The firmware accepts up to 48 KiB per USB image. The tag displays the
image after it checks in and finishes downloading it.

- [USB protocol specification](docs/USB_PROTOCOL.md)
- [Host tool](host/c29ap.py)
- [Multi-display example](host/dashboard_example.py)

## Advent calendar and dashboards

Run the host script with a tarball containing the 48 `12-NN_open.png` and
`12-NN_closed.png` pictures for the 24 doors. It keeps assignments and RF
delivery receipts next to the tarball by default. The script runs in the
foreground and uses the same USB connection for the calendar and dashboards.

```bash
python host/advent_doors.py pictures.tar.gz --port /dev/ttyACM0 \
  --extras extra-displays.json --max-in-flight 6
```

Copy [the extra display example](host/extra-displays.example.json) and replace
its placeholder MAC addresses with your own. The extra displays have separate
delivery receipts and are excluded from automatic Advent door assignments.

- `acme-skates` displays the ACME Rocket-Powered Roller Skates offer.
- `ci` renders the project, build status, and test history from `summary`, a
  path relative to the config file. See [the Manhattan sample](host/manhattan-ci.example.json).
- `internet` counts days since the ISO date in `since`, using the calendar's
  timezone. After an outage, edit `since` and restart the script.

The script sends an extra display's image when its rendered content changes.
It also runs with just the 24 Advent doors when `--extras` is omitted.

## Tag firmware

Flash the RF-capable full image from
[`Tag_FW_Chroma`](https://github.com/OpenEPaperLink/Tag_FW_Chroma) for your
tag model. For Chroma29 `JA0...B` / `JC0...B`, use the `chroma29` build.
If you previously flashed the wired-UART-only build, reflash the RF
image so that the tag can check in to the AP.

The [FOX6 RF profile](https://github.com/amoer03/chroma29-wired-uart/tree/fox6-rf-ui)
includes the revised status screens and a tested OTA file for these CC1110 tags.

## Upstream OpenEPaperLink

This repository is based on the official OpenEPaperLink core project. The
upstream documentation follows.

This is an alternative firmware and protocol for the multiple Electronic Shelf Labels. It can be used to set up E-Paper tags and supply them with content.

The software in this project consists of two parts: Accesspoint-firmware and Tag firmware.
Additionally, there are various hardware designs for accesspoints and flasher-interfaces to program the tags, preferably using programming jigs

>[!Note]
>Please refer to the [Wiki](https://github.com/jjwbruijn/OpenEPaperLink/wiki) for the latest information.
>
>Much of this README is now obsolete, but it has been retained for historical reference.
>
>For example the use of tags as RF coprocessors is no longer supported.
 
## Aims
- Low power (currently around 9µA with a minimum of 40 second latency)
- Even lower power when there's no AP around
- Low latency (tags can check for new data every 40 seconds)
- High transfer speeds - It can do about 5kbyte/s in favorable RF conditions. This allows for lower power
- RF-friendly - We don't need to acknowledge EVERY packet, and we don't need to transfer data we already have

## What is required to set up OpenEPaperLink

On the [Wiki](https://github.com/jjwbruijn/OpenEPaperLink/wiki) there is a ton of information regarding all kinds of tags and building the access points.

The entire setup requires a few tags and an ESP32. A tag is used as an 802.15.4 radio for the ESP32. You'll need a ZBS_Flasher in order to flash the tags. Using the 'mac' option on ZBS_Flasher makes sure a tag flashed with a custom firmware has a valid mac address; it uses the stock mac address assigned to the tag if it hasn't been flashed before. If you want to set it yourself, you can edit the mac address in the infopage.

You can hook the AP tag up to the ESP32 with mod wires or a flex PCB. The esp will flash the AP firmware to the Tag automatically. In some cases, a power off/on cycle is required. Please check the serial console output for status information.

After programming the ESP32, make sure to also program the filesystem. This will upload the 'data' folder to the ESP32, with the webinterface.

## OpenEPaperLink Parts and links
* [Mini AP](https://github.com/OpenEPaperLink/Hardware/tree/main/OpenEPaperLink%20Mini%20AP)
* [Combined Flasher and AP](https://github.com/OpenEPaperLink/Hardware/tree/main/OpenEPaperLink%20AP%20and%20Flasher)
* [ATC1441's ZBS flasher page](https://github.com/atc1441/ZBS_Flasher)
* [Tags specs](https://github.com/jjwbruijn/OpenEPaperLink/wiki#tags)
* [Tags troubleshooting](https://github.com/jjwbruijn/OpenEPaperLink/wiki/Troubleshooting-Tags)

## The protocol explained
- The tag checks in with the AP every 40+ seconds. Actual check-in interval is highly dependent on RF conditions, or if the AP tells the tag to delay the next check-in
- The AP holds a list with tag MACs that have pending transfers.
- If a tag checks in, the AP replies with either no data, or information about a pending transfer
- The tag checks if this information is already downloaded to EEPROM, or is already displayed. If this is the case, the transfer is immediately cancelled by issuing a 'transfer complete' packet to the AP.
- The tag then proceeds to request data in 'blocks' of 4096 bytes. The AP responds with an ACK on the request, and specifies how long it will take to gather the data. The tag sleeps until the AP will send the data
- The AP requests its block-buffer to be filled by the ESP32, specifying MD5 and blockID
- Datablock is sent by the AP, which will take about 42 packets for a full block. The tag will keep track of which blocks it has seen
- After a block has been received with missing parts, the tag will request the same block, with a bitmask of blocks that are missing
- The AP responds with the parts as requested by the tag. If there aren't too many blocks requested, the AP will fill the block with duplicate parts, to increase the chance of a successful transmission
- After a full block has been received, the tag will do a simple checksum over all received data. If the checksum matches, the 4K of data is stored in EEPROM storage for later use
- The tag will now either request the next block, or do a full re-request if the checksum failed
- If all blocks are received, the tag will send a 'transfer complete'. 
- The AP will report the completed transfer to the ESP32, and removes the pendingData for this transfer from the queue

## Known issues:
- Some tags work better as APs than others. Your range may suck. The boards on these tags are tiny and fragile. For instance, a dab of hot-glue on a board is enough to warp it pretty severely, and will damage the components that are soldered on there. Reportedly, segmented-display Solum tags work well. 

## Hints and excuses:
- There is no warranty whatsoever. Nothing. Not implied or otherwise suggested. This code isn't fit for anything. Please don't use this code to do nasty things.
- Do a ```make clean``` between buildings for different boards. It really helps!
- This repo builds on SDCC 4.2.0 for Linux. Different SDCC versions can behave VERY differently.  Source sdcc/setup.sh to setup build a local copy and use it for compiling.
- We are happy and honored to see your pull requests! But please, no code/indent style changes :)

## Credits
### Large parts of this repo are based on code written by, and wouldn't be possible without the hard work of:
- dmitry.gr
- atc1441

Hats off to these legends!
 
## Automated Builds
- After a PR gets merged to the main branch, the changed code will be compiled.
- On release, files are added to enable OTA

![Test](https://github.com/jjwbruijn/OpenEPaperLink/actions/workflows/conditional-build-test.yml/badge.svg)

![Release](https://github.com/jjwbruijn/OpenEPaperLink/actions/workflows/release.yml/badge.svg)

## License
[Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)](https://creativecommons.org/licenses/by-nc-sa/4.0/)

<img width="150" src="https://github.com/jjwbruijn/OpenEPaperLink/assets/2544995/0f3c945f-377e-49a4-a431-cd9e111f997f">
