from pathlib import Path

Import("env")

project = Path(env.subst("$PROJECT_DIR"))
radio_dir = project.parent / "ARM_Tag_FW" / "OpenEPaperLink_esp32_C6_AP" / "main"
radio = env.Clone()
radio.Append(
    CPPPATH=[str(project / "include")],
    CPPDEFINES=[
        "CONFIG_OEPL_SUBGIG_SUPPORT",
        ("CONFIG_SPI2_HOST", 1),
        ("CONFIG_SCK_GPIO", 6),
        ("CONFIG_MOSI_GPIO", 7),
        ("CONFIG_MISO_GPIO", 2),
        ("CONFIG_CSN_GPIO", 10),
        ("CONFIG_GDO0_GPIO", 18),
        ("CONFIG_GDO2_GPIO", 19),
        ("radioTxFrames", "localRadioTxFrames"),
        ("radioRxFrames", "localRadioRxFrames"),
        ("channelList", "localRadioChannels"),
        ("curChannel", "localRadioChannel"),
        ("delay", "localRadioDelay"),
        ("uartRead", "localRadioReceive"),
        ("uartWrite", "localRadioReply"),
    ],
)
sources = ["main", "radio", "SubGigRadio", "cc1101_radio", "blockcache", "v2link", "utils", "led"]
library = radio.BuildLibrary("$BUILD_DIR/local_radio", str(radio_dir), [f"+<{name}.c>" for name in sources])
env.Prepend(LIBS=[library])
