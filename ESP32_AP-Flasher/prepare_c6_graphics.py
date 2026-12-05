from pathlib import Path

Import("env")

library = Path(env.subst("$PROJECT_LIBDEPS_DIR/$PIOENV/TFT_eSPI"))
header = library / "TFT_eSPI.h"
if header.exists():
    c3 = b"#elif defined(CONFIG_IDF_TARGET_ESP32C3)"
    c6 = c3 + b" || defined(CONFIG_IDF_TARGET_ESP32C6)"
    original = header.read_bytes()
    if c6 not in original:
        header.write_bytes(original.replace(c3, c6, 1))

# The AP uses TFT_eSPI sprites in RAM. Use the same backend for both RISC-V APs.
if env.subst("$PIOENV") == "ESP32_C5_CC1110_USB_AP" and header.exists():
    for path in (header, library / "TFT_eSPI.cpp", *sorted((library / "Processors").glob("TFT_eSPI_ESP32_C3.*"))):
        original = path.read_bytes()
        if b"CONFIG_IDF_TARGET_ESP32C5" in original:
            continue
        patched = original.replace(
            b"defined(CONFIG_IDF_TARGET_ESP32C3) || defined(CONFIG_IDF_TARGET_ESP32C6)",
            b"defined(CONFIG_IDF_TARGET_ESP32C3) || defined(CONFIG_IDF_TARGET_ESP32C6) || defined(CONFIG_IDF_TARGET_ESP32C5)",
        ).replace(
            b"!defined(CONFIG_IDF_TARGET_ESP32C6)",
            b"!defined(CONFIG_IDF_TARGET_ESP32C6) && !defined(CONFIG_IDF_TARGET_ESP32C5)",
        ).replace(
            b"#if CONFIG_IDF_TARGET_ESP32C3 || CONFIG_IDF_TARGET_ESP32C6",
            b"#if CONFIG_IDF_TARGET_ESP32C3 || CONFIG_IDF_TARGET_ESP32C6 || CONFIG_IDF_TARGET_ESP32C5",
        )
        if patched != original:
            path.write_bytes(patched)
