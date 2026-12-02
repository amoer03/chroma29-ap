#ifdef LOCAL_CHROMA_RADIO

#include "localradio.h"
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"
#include "freertos/task.h"

// Keep the existing v2 framing and its retries. Each stream has one reader and
// one writer (the AP transport serializes its writes with writeMutex).
static StreamBufferHandle_t toRadio;
static StreamBufferHandle_t toAP;
static TaskHandle_t radioTaskHandle;
static StaticStreamBuffer_t toRadioControl;
static StaticStreamBuffer_t toAPControl;
static uint8_t toRadioBytes[2048];
static uint8_t toAPBytes[1024];
volatile uint32_t uartOverflows;

bool startLocalRadio(void) {
    if (radioTaskHandle) return true;
    toRadio = xStreamBufferCreateStatic(sizeof(toRadioBytes), 1, toRadioBytes, &toRadioControl);
    toAP = xStreamBufferCreateStatic(sizeof(toAPBytes), 1, toAPBytes, &toAPControl);
    return xTaskCreate(localRadioTask, "chroma-radio", 4096, NULL, 12, &radioTaskHandle) == pdPASS;
}

size_t localRadioAvailable(void) {
    return xStreamBufferBytesAvailable(toAP);
}

int localRadioReadByte(void) {
    uint8_t byte;
    return xStreamBufferReceive(toAP, &byte, 1, 0) ? byte : -1;
}

size_t localRadioSend(const uint8_t *data, size_t size) {
    if (xStreamBufferSpacesAvailable(toRadio) < size) return 0;
    size_t written = xStreamBufferSend(toRadio, data, size, 0);
    xTaskNotifyGive(radioTaskHandle);
    return written;
}

int localRadioReceive(uint8_t *buffer, int size) {
    return (int)xStreamBufferReceive(toRadio, buffer, (size_t)size, 0);
}

void localRadioReply(const uint8_t *data, size_t size) {
    if (xStreamBufferSpacesAvailable(toAP) >= size) {
        xStreamBufferSend(toAP, data, size, 0);
    } else {
        uartOverflows++;
    }
}

#endif
