from pathlib import Path

Import("env")

project = Path(env.subst("$PROJECT_DIR"))
radio_dir = project.parent / "ARM_Tag_FW" / "OpenEPaperLink_esp32_C6_AP" / "main"
radio = env.Clone()
chip = env.BoardConfig().get("build.mcu")
pins = {
    "esp32": {"SCK": 18, "MOSI": 13, "MISO": 27, "CSN": 32, "GDO0": 25, "GDO2": 26},
    "esp32c6": {"SCK": 6, "MOSI": 7, "MISO": 2, "CSN": 10, "GDO0": 18, "GDO2": 19},
}[chip]
radio.Append(
    CPPPATH=[str(project / "include")],
    CPPDEFINES=[
        "CONFIG_OEPL_SUBGIG_SUPPORT",
        ("CONFIG_SPI2_HOST", 1),
        *((f"CONFIG_{signal}_GPIO", gpio) for signal, gpio in pins.items()),
        ("radioTxFrames", "localRadioTxFrames"),
        ("radioRxFrames", "localRadioRxFrames"),
        ("channelList", "localRadioChannels"),
        ("curChannel", "localRadioChannel"),
        ("delay", "localRadioDelay"),
        ("uartRead", "localRadioReceive"),
        ("uartWrite", "localRadioReply"),
    ],
)
sources = ["main", "radio", "SubGigRadio", "cc1101_radio", "blockcache", "v2link", "utils"]
if chip == "esp32c6":
    sources.append("led")
library = radio.BuildLibrary("$BUILD_DIR/local_radio", str(radio_dir), [f"+<{name}.c>" for name in sources])
env.Prepend(LIBS=[library])
