#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

bool startLocalRadio(void);
size_t localRadioAvailable(void);
int localRadioReadByte(void);
size_t localRadioSend(const uint8_t *data, size_t size);
void localRadioTask(void *arg);

#ifdef __cplusplus
}
#endif
