from pathlib import Path

Import("env")

# At the pinned revision TFT_eSPI.cpp selects the C3/C6 backend on a C6,
# but its header still selects the original ESP32 backend. Align the header.
header = Path(env.subst("$PROJECT_LIBDEPS_DIR/$PIOENV/TFT_eSPI/TFT_eSPI.h"))
if header.exists():
    original = header.read_bytes()
    patched = original.replace(
        b"#elif defined(CONFIG_IDF_TARGET_ESP32C3)",
        b"#elif defined(CONFIG_IDF_TARGET_ESP32C3) || defined(CONFIG_IDF_TARGET_ESP32C6)",
        1,
    )
    if b"defined(CONFIG_IDF_TARGET_ESP32C6)" not in original:
        header.write_bytes(patched)
