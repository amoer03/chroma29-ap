#pragma once
#include <stdint.h>
#include "sdkconfig.h"

#if defined(LOCAL_CHROMA_RADIO) && (defined(CONFIG_IDF_TARGET_ESP32) || defined(CONFIG_OEPL_CC1110_UART))
static inline void init_led(void) {}
static inline void led_flash(int nr) { (void)nr; }
static inline void led_set_brightness(uint8_t brightness) { (void)brightness; }
#else
void init_led();
void led_flash(int nr);
void led_set_brightness(uint8_t brightness);  // 0 = off, 255 = full
#endif
