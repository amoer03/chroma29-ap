#include <stdbool.h>
#include <stdint.h>

#include "board.h"
#include "comms.h"
#include "cpu.h"
#include "printf.h"
#include "radio.h"
#include "uart_link.h"

#define DEFAULT_CHANNEL 104

uint8_t __xdata inBuffer[128];
uint16_t __xdata gTxBattV;
uint8_t __xdata mLastLqi;
int8_t __xdata mLastRSSI;
__bit gUartSelected;

static volatile uint8_t __xdata rxRing[256];
static volatile uint8_t __data rxHead;
static volatile uint8_t __data rxTail;
static volatile __bit uartOverflow;
static struct chroma_link_decoder __xdata decoder;
static uint8_t __xdata outBuffer[CHROMA_LINK_MAX_BODY];
static uint8_t __xdata txPacket[CHROMA_LINK_MAX_RF + 1];
static uint8_t channel;

// The tag logger switches USART1 back to EEPROM mode. The RF driver may
// call it on an unexpected DMA interrupt, so keep the UART mux untouched.
void pr(const char __code *format, ...) __reentrant
{
    (void)format;
}

static void initClock(void)
{
    IEN0 = 0;
    IEN1 = 0;
    IEN2 = 0;
    MEMCTR = 0;

    // Chroma CC1110 startup and crystal settling delay from the TI errata.
    SLEEP = 0;
    while (!(SLEEP & SLEEP_HFRC_S)) {}
    CLKCON = CLKCON_OSC | CLKCON_TICKSPD(7) | CLKCON_CLKSPD(1);
    while (!(SLEEP & SLEEP_XOSC_S)) {}
    for (uint8_t row = 0; row < 128; ++row) {
        for (uint8_t col = 0; col < 128; ++col) {
            __asm__("nop");
        }
    }
    CLKCON = CLKCON_TICKSPD(7) | CLKCON_CLKSPD(1);
    while (CLKCON & CLKCON_OSC) {}
    CLKCON = CLKCON_TICKSPD(7) | CLKCON_CLKSPD(0);
    SLEEP = SLEEP_OSC_PD;
}

void uartReceive(void) __interrupt (URX1_VECTOR) __using (1)
{
    const uint8_t status = U1CSR;
    const uint8_t byte = U1DBUF;
    const uint8_t next = rxHead + 1;
    if ((status & (U1CSR_FE | U1CSR_ERR)) || next == rxTail) {
        uartOverflow = true;
        U1CSR &= (uint8_t)~(U1CSR_FE | U1CSR_ERR);
        return;
    }
    rxRing[rxHead] = byte;
    rxHead = next;
}

static void uartByte(uint8_t value)
{
    U1DBUF = value;
    while (!(U1CSR & U1CSR_TX_BYTE)) {}
    U1CSR &= (uint8_t)~U1CSR_TX_BYTE;
}

static void escapedByte(uint8_t byte)
{
    if (byte == CHROMA_LINK_FLAG || byte == CHROMA_LINK_ESC) {
        uartByte(CHROMA_LINK_ESC);
        byte = byte == CHROMA_LINK_FLAG ? CHROMA_LINK_ESC_FLAG : CHROMA_LINK_ESC_ESC;
    }
    uartByte(byte);
}

static void sendFrame(uint8_t length)
{
    uint16_t crc = 0xffff;
    uartByte(CHROMA_LINK_FLAG);
    for (uint8_t i = 0; i < length; ++i) {
        const uint8_t byte = outBuffer[i];
        crc = chroma_link_crc_byte(crc, byte);
        escapedByte(byte);
    }
    escapedByte((uint8_t)crc);
    escapedByte((uint8_t)(crc >> 8));
    uartByte(CHROMA_LINK_FLAG);
}

static bool validChannel(uint8_t value)
{
    return value == 0 || (value >= 100 && value <= 105) || (value >= 200 && value <= 205);
}

static void changeChannel(uint8_t value)
{
    radioRxEnable(false);
    while (radioRx() > 0) {}  // Discard packets received on the previous channel.
    channel = value;
    if (channel) {
        radioSetChannel(channel);
        radioRxEnable(true);
    }
}

static void handleCommand(uint8_t length)
{
    const uint8_t type = decoder.bytes[0];
    const uint8_t seq = decoder.bytes[1];
    uint8_t status = CHROMA_LINK_INVALID;

    switch (type) {
    case CHROMA_LINK_HELLO:
        if (length == 2) status = CHROMA_LINK_OK;
        break;
    case CHROMA_LINK_CHANNEL:
        if (length == 3 && validChannel(decoder.bytes[2])) {
            changeChannel(decoder.bytes[2]);
            status = CHROMA_LINK_OK;
        }
        break;
    case CHROMA_LINK_POWER:
        if (length == 3) {
            radioSetTxPower((int8_t)decoder.bytes[2]);
            status = CHROMA_LINK_OK;
        }
        break;
    case CHROMA_LINK_TX:
        if (channel && length >= 5 && length <= CHROMA_LINK_MAX_RF + 2) {
            txPacket[0] = length - 2;
            for (uint8_t i = 0; i < txPacket[0]; ++i) txPacket[i + 1] = decoder.bytes[i + 2];
            radioTx(txPacket);
            status = CHROMA_LINK_OK;
        }
        break;
    }

    outBuffer[0] = CHROMA_LINK_REPLY;
    outBuffer[1] = seq;
    outBuffer[2] = status;
    outBuffer[3] = CHROMA_LINK_VERSION;
    sendFrame(4);
}

void main(void)
{
    initClock();
    P0 = P0_EPD_nENABLE;
    P0DIR = P0_EPD_nENABLE;
    P0SEL = 0;
    P1 = P1_SERIAL_OUT | P1_EPD_nCS0;
    P1DIR = P1_SERIAL_OUT | P1_EPD_nCS0;
    P1SEL = 0;
    P2 = P2_EEPROM_nCS;
    P2DIR = P2_EEPROM_nCS;
    P2SEL = 0;

    u1init();
    u1setUartMode();
    // 999756 baud from the 26 MHz crystal.
    U1BAUD = 59;
    U1GCR = U1GCR_BAUD_E(15);
    URX1IE = 1;
    irqsOn();
    radioInit();
    radioSetTxPower(0);
    changeChannel(DEFAULT_CHANNEL);

    for (;;) {
        if (uartOverflow) {
            __critical {
                rxTail = rxHead;
                uartOverflow = false;
            }
            decoder.discard = true;
        }
        if (rxHead != rxTail) {
            const uint8_t byte = rxRing[rxTail++];
            const uint8_t length = chroma_link_decode(&decoder, byte);
            if (length) handleCommand(length);
            continue;
        }

        const int8_t length = radioRx();
        if (length >= 5 && inBuffer[3] == 0x37 && inBuffer[4] == 0x13) {
            outBuffer[0] = CHROMA_LINK_RX;
            outBuffer[1] = 0;
            outBuffer[2] = (uint8_t)mLastRSSI;
            outBuffer[3] = mLastLqi;
            for (uint8_t i = 0; i < (uint8_t)length; ++i) outBuffer[i + 4] = inBuffer[i];
            sendFrame((uint8_t)length + 4);
        }
    }
}
