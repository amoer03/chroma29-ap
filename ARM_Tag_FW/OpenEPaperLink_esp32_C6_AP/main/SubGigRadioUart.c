#ifdef CONFIG_OEPL_CC1110_UART
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "driver/uart.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"

#include "SubGigRadio.h"
#include "radio.h"
#include "uart_link.h"

#define BRIDGE_UART UART_NUM_1
#define BRIDGE_TX_GPIO 8
#define BRIDGE_RX_GPIO 9

static const char *TAG = "CC1110";
SubGigData gSubGigData;

struct radioFrame {
    int64_t receivedAt;
    int8_t rssi;
    uint8_t lqi;
    uint8_t length;
    uint8_t bytes[CHROMA_LINK_MAX_RF];
};

struct commandReply {
    uint8_t seq;
    uint8_t status;
    uint8_t version;
};

static QueueHandle_t uartEvents;
static QueueHandle_t packets;
static QueueHandle_t replies;
static uint8_t nextSeq;

static void handleFrame(const uint8_t *body, uint8_t length)
{
    if (body[0] == CHROMA_LINK_REPLY && length == 4) {
        const struct commandReply reply = {body[1], body[2], body[3]};
        xQueueOverwrite(replies, &reply);
    } else if (body[0] == CHROMA_LINK_RX && length >= 9 && length <= CHROMA_LINK_MAX_BODY) {
        struct radioFrame frame = {
            .receivedAt = esp_timer_get_time(),
            .rssi = (int8_t)body[2],
            .lqi = body[3],
            .length = length - 4,
        };
        memcpy(frame.bytes, body + 4, frame.length);
        if (xQueueSend(packets, &frame, 0) == pdTRUE) xTaskNotifyGive(radioWakeTask);
    }
}

static void uartReceiver(void *arg)
{
    (void)arg;
    struct chroma_link_decoder decoder = {0};
    uart_event_t event;
    uint8_t chunk[64];

    for (;;) {
        const bool gotEvent = xQueueReceive(uartEvents, &event, pdMS_TO_TICKS(5)) == pdTRUE;
        if (gotEvent && (event.type == UART_FIFO_OVF || event.type == UART_BUFFER_FULL)) {
            uart_flush_input(BRIDGE_UART);
            xQueueReset(uartEvents);
            decoder.discard = true;
            printf("<RUL rx overflow\r\n");
            continue;
        }
        // DATA events can be coalesced or dropped when their queue fills. Drain
        // the driver buffer regardless, including short replies behind RF frames.
        int got;
        while ((got = uart_read_bytes(BRIDGE_UART, chunk, sizeof(chunk), 0)) > 0) {
            for (int i = 0; i < got; ++i) {
                const uint8_t length = chroma_link_decode(&decoder, chunk[i]);
                if (length) handleFrame(decoder.bytes, length);
            }
        }
    }
}

static void putEscaped(uint8_t *wire, size_t *length, uint8_t byte)
{
    if (byte == CHROMA_LINK_FLAG || byte == CHROMA_LINK_ESC) {
        wire[(*length)++] = CHROMA_LINK_ESC;
        byte = byte == CHROMA_LINK_FLAG ? CHROMA_LINK_ESC_FLAG : CHROMA_LINK_ESC_ESC;
    }
    wire[(*length)++] = byte;
}

static bool sendCommand(uint8_t type, const uint8_t *data, uint8_t length)
{
    const uint8_t seq = ++nextSeq;
    uint8_t wire[2 + 2 * CHROMA_LINK_MAX_FRAME];
    size_t wireLen = 0;
    uint16_t crc = chroma_link_crc_byte(chroma_link_crc_byte(0xffff, type), seq);
    wire[wireLen++] = CHROMA_LINK_FLAG;
    putEscaped(wire, &wireLen, type);
    putEscaped(wire, &wireLen, seq);
    for (uint8_t i = 0; i < length; ++i) {
        crc = chroma_link_crc_byte(crc, data[i]);
        putEscaped(wire, &wireLen, data[i]);
    }
    putEscaped(wire, &wireLen, (uint8_t)crc);
    putEscaped(wire, &wireLen, (uint8_t)(crc >> 8));
    wire[wireLen++] = CHROMA_LINK_FLAG;

    xQueueReset(replies);
    // A repeat uses the same UART sequence and RF frame. Duplicate RF parts
    // carry the original MAC sequence and block-part number.
    for (unsigned attempt = 0; attempt < 2; ++attempt) {
        if (uart_write_bytes(BRIDGE_UART, wire, wireLen) != (int)wireLen) return false;
        struct commandReply reply;
        TickType_t remaining = pdMS_TO_TICKS(20);
        TimeOut_t timeout;
        vTaskSetTimeOutState(&timeout);
        do {
            if (xQueueReceive(replies, &reply, remaining) != pdTRUE) break;
            if (reply.seq == seq) {
                const bool accepted = reply.status == CHROMA_LINK_OK && reply.version == CHROMA_LINK_VERSION;
                if (!accepted) printf("<RUL rejected command=%u seq=%u status=%u version=%u\r\n", type, seq, reply.status, reply.version);
                return accepted;
            }
        } while (xTaskCheckForTimeOut(&timeout, &remaining) == pdFALSE);
    }
    printf("<RUL timeout command=%u seq=%u\r\n", type, seq);
    return false;
}

SubGigErr SubGig_radio_init(uint8_t channel)
{
    const uart_config_t config = {
        .baud_rate = CHROMA_LINK_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    packets = xQueueCreate(12, sizeof(struct radioFrame));
    replies = xQueueCreate(1, sizeof(struct commandReply));
    if (!packets || !replies ||
        uart_param_config(BRIDGE_UART, &config) != ESP_OK ||
        uart_set_pin(BRIDGE_UART, BRIDGE_TX_GPIO, BRIDGE_RX_GPIO, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE) != ESP_OK ||
        uart_driver_install(BRIDGE_UART, 2048, 1024, 32, &uartEvents, 0) != ESP_OK ||
        uart_set_rx_full_threshold(BRIDGE_UART, 24) != ESP_OK ||
        uart_set_rx_timeout(BRIDGE_UART, 2) != ESP_OK ||
        xTaskCreate(uartReceiver, "cc1110-uart", 3072, NULL, 14, NULL) != pdPASS) {
        return SUBGIG_NOT_INITIALIZED;
    }
    uart_set_always_rx_timeout(BRIDGE_UART, true);

    for (uint8_t attempt = 0; attempt < 12; ++attempt) {
        if (sendCommand(CHROMA_LINK_HELLO, NULL, 0)) {
            gSubGigData.Present = true;
            gSubGigData.Initialized = true;
            return SubGig_radioSetChannel(channel);
        }
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    ESP_LOGW(TAG, "No reply from CC1110 on GPIO%d/GPIO%d", BRIDGE_TX_GPIO, BRIDGE_RX_GPIO);
    return SUBGIG_CC1101_NOT_FOUND;
}

SubGigErr SubGig_radioSetChannel(uint8_t channel)
{
    if (!gSubGigData.Initialized) return SUBGIG_NOT_INITIALIZED;
    if (!sendCommand(CHROMA_LINK_CHANNEL, &channel, 1)) return SUBGIG_INVALID_CHANNEL;
    xQueueReset(packets);
    gSubGigData.Enabled = channel != 0;
    return SUBGIG_ERR_NONE;
}

SubGigErr SubGig_radioSetSpeed(uint8_t speed)
{
    return speed == SUBGIG_SPEED_250K ? SUBGIG_ERR_NONE : SUBGIG_NOT_ENABLED;
}

uint8_t SubGig_radioGetSpeed(void)
{
    return SUBGIG_SPEED_250K;
}

void SubGig_uartSetTxPower(uint8_t power)
{
    if (gSubGigData.Initialized) sendCommand(CHROMA_LINK_POWER, &power, 1);
}

SubGigErr SubGig_radioTx(uint8_t *packet)
{
    if (!gSubGigData.Enabled) return SUBGIG_NOT_ENABLED;
    if (packet[0] < RAW_PKT_PADDING + 3 || packet[0] > CHROMA_LINK_MAX_RF + RAW_PKT_PADDING) {
        return SUBGIG_TX_BAD_LEN;
    }
    return sendCommand(CHROMA_LINK_TX, packet + 1, packet[0] - RAW_PKT_PADDING) ? SUBGIG_ERR_NONE : SUBGIG_TX_FAILED;
}

int8_t SubGig_commsRxUnencrypted(uint8_t *data)
{
    struct radioFrame frame;
    if (!gSubGigData.Enabled || xQueueReceive(packets, &frame, 0) != pdTRUE) return 0;
    memcpy(data, frame.bytes, frame.length);
    lastRxSfdUs = frame.receivedAt;
    lastRxAgeUs = esp_timer_get_time() - frame.receivedAt;
    lastRxRssi = frame.rssi;
    lastRxLqi = frame.lqi;
    return frame.length - RAW_PKT_PADDING;
}

SubGigErr SubGig_FreqTest(bool use866, bool start)
{
    (void)use866;
    (void)start;
    return SUBGIG_NOT_ENABLED;
}
#endif
