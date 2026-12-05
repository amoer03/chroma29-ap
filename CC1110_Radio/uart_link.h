#ifndef CHROMA_UART_LINK_H
#define CHROMA_UART_LINK_H

#include <stdbool.h>
#include <stdint.h>

#define CHROMA_LINK_BAUD 1000000
#define CHROMA_LINK_VERSION 1
#define CHROMA_LINK_MAX_RF 125
#define CHROMA_LINK_MAX_BODY (2 + 2 + CHROMA_LINK_MAX_RF)
#define CHROMA_LINK_MAX_FRAME (CHROMA_LINK_MAX_BODY + 2)
#define CHROMA_LINK_FLAG 0xc0
#define CHROMA_LINK_ESC 0xdb
#define CHROMA_LINK_ESC_FLAG 0xdc
#define CHROMA_LINK_ESC_ESC 0xdd

enum chroma_link_type {
    CHROMA_LINK_HELLO = 1,
    CHROMA_LINK_CHANNEL = 2,
    CHROMA_LINK_TX = 3,
    CHROMA_LINK_POWER = 4,
    CHROMA_LINK_REPLY = 0x80,
    CHROMA_LINK_RX = 0x81,
};

enum chroma_link_status {
    CHROMA_LINK_OK = 0,
    CHROMA_LINK_INVALID = 1,
};

#if defined(__SDCC_mcs51)
#define CHROMA_LINK_RAM __xdata
#else
#define CHROMA_LINK_RAM
#endif

struct chroma_link_decoder {
    uint8_t bytes[CHROMA_LINK_MAX_FRAME];
    uint8_t used;
    bool escaped;
    bool discard;
};

static inline uint16_t chroma_link_crc_byte(uint16_t crc, uint8_t byte)
{
    crc ^= (uint16_t)byte << 8;
    for (uint8_t bit = 0; bit < 8; ++bit) {
        crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
    }
    return crc;
}

// Returns the body length at the closing delimiter. Its bytes remain valid
// until the next call. The CRC protects the command as well as the RF data.
static inline uint8_t chroma_link_decode(struct chroma_link_decoder CHROMA_LINK_RAM *decoder, uint8_t byte)
{
    if (byte == CHROMA_LINK_FLAG) {
        uint8_t length = 0;
        if (!decoder->discard && !decoder->escaped && decoder->used >= 4) {
            const uint8_t body = decoder->used - 2;
            uint16_t crc = 0xffff;
            for (uint8_t i = 0; i < body; ++i) crc = chroma_link_crc_byte(crc, decoder->bytes[i]);
            if (decoder->bytes[body] == (uint8_t)crc && decoder->bytes[body + 1] == (uint8_t)(crc >> 8)) {
                length = body;
            }
        }
        decoder->used = 0;
        decoder->escaped = false;
        decoder->discard = false;
        return length;
    }
    if (decoder->discard) return 0;
    if (decoder->escaped) {
        decoder->escaped = false;
        if (byte == CHROMA_LINK_ESC_FLAG) byte = CHROMA_LINK_FLAG;
        else if (byte == CHROMA_LINK_ESC_ESC) byte = CHROMA_LINK_ESC;
        else {
            decoder->discard = true;
            return 0;
        }
    } else if (byte == CHROMA_LINK_ESC) {
        decoder->escaped = true;
        return 0;
    }
    if (decoder->used == sizeof(decoder->bytes)) decoder->discard = true;
    else decoder->bytes[decoder->used++] = byte;
    return 0;
}

#endif
