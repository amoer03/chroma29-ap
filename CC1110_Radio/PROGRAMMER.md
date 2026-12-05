# Chroma29 button programmer

The ESP32-C5 AP can install the FOX6 OpenEPaperLink RF firmware on a tag
connected to its CC Debug pins. The AP continues to use the existing radio tag
on GPIO8/GPIO9. Use a separate tag for programming.

Use an unlocked CC1110-based Chroma29 labelled `JA0xxxxxxxB` or
`JC0xxxxxxxB`. The button replaces the connected tag's internal firmware.
Check the label because the CC1110 chip ID is shared by other tags.
[FOX6 compatibility](https://github.com/amoer03/chroma29-tag-firmware/blob/fox6-rf-ui/docs/FOX6_RF.md)

## Wiring

With the C5 off, remove the new tag's batteries and connect these pads. The
reset wire is open-drain and needs a 10 kΩ pull-up from TP2 to TP4. Use 3.3 V.

| ESP32-C5-WIFI6-KIT | New Chroma29 | Signal |
|---|---|---|
| 3V3 | TP4 | Power |
| GND | TP8 | Ground |
| GPIO4 | TP5 | CC Debug clock |
| GPIO5 | TP3 | Bidirectional CC Debug data |
| GPIO24 | TP2 | Active-low reset |
| GPIO10 and GND | Momentary switch | Active-low program button |

Use a normally open switch. GPIO10 has a software-enabled pull-up.
[Waveshare kit pinout](https://docs.waveshare.com/ESP32-C5-WIFI6-KIT)

## Build and use

```sh
cd ESP32_AP-Flasher
pio run -e ESP32_C5_CC1110_USB_AP_PROGRAMMER
```

The AP application image is
`.pio/build/ESP32_C5_CC1110_USB_AP_PROGRAMMER/firmware.bin`. On an AP already
running the C5 radio-bridge build, update the application partition at
`0x10000` and retain LittleFS, which stores the tag database.

After the AP boots, hold the button for 1.5 seconds and release it. Wait for
`FOX6 installed and all 32768 bytes verified` or `FOX6 already present and
verified` in the AP log. The tag then reboots and looks for the AP. If a
write fails after erase, the programmer holds the display in reset. Check the
connections, then hold the button again to retry.
[TI CC Debug specification](https://www.ti.com/lit/ug/swra124/swra124.pdf)

The embedded image comes from `firmware/fox6/chroma29_ota_0015.bin` at commit
`e622e14` of `chroma29-tag-firmware`. Its 25-byte OTA header is stripped and the
payload is padded to 32 KiB with `0xff`. The AP validates the embedded image's
SHA-256 before enabling the button.
