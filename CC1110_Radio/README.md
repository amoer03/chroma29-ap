# Chroma29 radio bridge

The ESP32-C5 runs the OpenEPaperLink AP and C29AP1 USB interface. This build
targets the kit with 16 MB flash and 8 MB quad PSRAM. A spare
CC1110-based Chroma29 relays sub-GHz frames in both directions. The display tags
use the regular Chroma RF firmware. This profile uses the Chroma 250 kbit/s RF
configuration and defaults to channel 104 (868.027 MHz).

The optional [button programmer](PROGRAMMER.md) uses a second connector to
install the Chroma29 display firmware on a fresh tag.

## Wiring

| Radio tag pad | ESP32-C5 | Function |
|---|---|---|
| TP4 | 3V3 | Power |
| TP8 | GND | Ground |
| TP9 | GPIO8 | C5 TX to radio RX |
| TP7 | GPIO9 | Radio TX to C5 RX |
| TP2 | TP4 through 10 kΩ | Reset pull-up |

Remove the radio tag's batteries when powering it through TP4. Disconnect the
C5 while using a CC debug programmer to write the radio firmware. The radio
firmware uses the board's antenna and leaves its e-paper panel idle.

Use the C5 kit's **UART** USB connector for the host at 115200 baud. The radio
link uses UART1 at 1000000 baud, 8N1 with no flow control.

## Build and flash

Clone [`chroma29-tag-firmware`](https://github.com/amoer03/chroma29-tag-firmware)
next to this repository as `chroma29-uart-firmware`, then build with SDCC and
GNU objcopy. Use `TAG_FW=/path/to/chroma29-wired-uart` for a different location.

```bash
make -C CC1110_Radio
```

Flash `CC1110_Radio/build/chroma29-cc1110-radio.bin` to the spare Chroma29 with
the CC debug programmer. This replaces its display firmware.

```bash
cd ESP32_AP-Flasher
pio run -e ESP32_C5_CC1110_USB_AP -t upload
pio run -e ESP32_C5_CC1110_USB_AP -t uploadfs
```

Connect the radio tag before booting the C5. USB `hello` reports `radioOnline`
and the active RF channel after the handshake. Turn off other test APs and power-cycle a
display tag to prompt a scan. Check for the tag in the USB list and then send an
image.

```bash
python host/c29ap.py --port PORT hello
python host/c29ap.py --port PORT list
python host/c29ap.py --port PORT image TAG_MAC dashboard.png
```

Run the host commands from the repository root with the dependencies in
`host/requirements.txt` installed. The host converts the image to JPEG and the
AP queues it for the tag's next RF check-in.
