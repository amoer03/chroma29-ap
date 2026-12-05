#ifdef CONFIG_CHROMA29_PROGRAMMER
#include <Arduino.h>
#include <cstring>
#include <initializer_list>
#include <mbedtls/sha256.h>

#include "system.h"

extern const uint8_t fox6Start[] asm("_binary_programmer_fox6_full_bin_start");
extern const uint8_t fox6End[] asm("_binary_programmer_fox6_full_bin_end");

namespace {

// Separate from the radio tag on GPIO8/GPIO9 and from the C5 boot straps.
constexpr uint8_t clockPin = 4;
constexpr uint8_t dataPin = 5;
constexpr uint8_t resetPin = 24;
constexpr uint8_t buttonPin = 10;

constexpr uint16_t flashSize = 32768;
constexpr uint8_t chunkSize = 64;
constexpr uint16_t ramData = 0xf000;
constexpr uint16_t ramWriter = 0xf100;
constexpr uint8_t chipErase = 0x14;
constexpr uint8_t readStatus = 0x34;
constexpr uint8_t halt = 0x44;
constexpr uint8_t resume = 0x4c;
constexpr uint8_t getChipId = 0x68;
constexpr uint8_t eraseDone = 0x80;
constexpr uint8_t cpuHalted = 0x20;
constexpr uint8_t breakpoint = 0x08;
constexpr uint8_t debugLocked = 0x04;
constexpr uint8_t fctl = 0xae;

constexpr uint8_t imageDigest[32] = {
    0xfe, 0x17, 0xb2, 0x45, 0x09, 0x19, 0xf0, 0x1b,
    0xea, 0x4b, 0x82, 0x16, 0xba, 0xf2, 0x5e, 0xc5,
    0x14, 0x07, 0xa7, 0xdc, 0x19, 0x39, 0xac, 0xa7,
    0xcf, 0xdc, 0xf8, 0x76, 0xb0, 0x11, 0xaf, 0x0d,
};

// 8051 routine executed from target RAM. Set the word address before resuming.
// The target CPU writes each pair of bytes within the flash controller's timing
// window, independent of interruptions on the ESP32.
constexpr uint8_t writer[] = {
    0x90, 0xf0, 0x00,            // MOV DPTR,#0xf000
    0x7f, chunkSize / 2,        // MOV R7,#words
    0x75, fctl, 0x02,           // MOV FCTL,#WRITE
    0xe0, 0xf5, 0xaf, 0xa3,     // loop: MOVX A,@DPTR; MOV FWDATA,A; INC DPTR
    0xe0, 0xf5, 0xaf, 0xa3,     // Write second byte and increment DPTR
    0xe5, fctl,                 // busy: MOV A,FCTL
    0x20, 0xe6, 0xfb,           // JB ACC.6,busy
    0xdf, 0xf1,                 // DJNZ R7,loop
    0xa5,                       // Software breakpoint
};

void report(const char* message) {
    const String line = String("Chroma29 programmer: ") + message;
    Serial.println(line);
    logLine(line);
}

void clockPulse() {
    digitalWrite(clockPin, HIGH);
    delayMicroseconds(3);
    digitalWrite(clockPin, LOW);
    delayMicroseconds(3);
}

void sendBytes(std::initializer_list<uint8_t> buffer) {
    pinMode(dataPin, OUTPUT);
    for (uint8_t byte : buffer) {
        for (uint8_t mask = 0x80; mask; mask >>= 1) {
            digitalWrite(dataPin, (byte & mask) ? HIGH : LOW);
            delayMicroseconds(1);
            clockPulse();
        }
    }
    pinMode(dataPin, INPUT);
}

uint8_t receiveByte() {
    uint8_t byte = 0;
    for (int bit = 0; bit < 8; ++bit) {
        digitalWrite(clockPin, HIGH);
        delayMicroseconds(3);
        byte = (byte << 1) | digitalRead(dataPin);
        digitalWrite(clockPin, LOW);
        delayMicroseconds(3);
    }
    return byte;
}

uint8_t command(uint8_t value) {
    sendBytes({value});
    return receiveByte();
}

uint8_t instruction(std::initializer_list<uint8_t> bytes) {
    const auto at = bytes.begin();
    switch (bytes.size()) {
        case 1: sendBytes({0x55, at[0]}); break;
        case 2: sendBytes({0x56, at[0], at[1]}); break;
        case 3: sendBytes({0x57, at[0], at[1], at[2]}); break;
        default: return 0xff;
    }
    return receiveByte();
}

void writeSfr(uint8_t address, uint8_t value) {
    instruction({0x75, address, value});  // MOV direct,#value
}

void setPointer(uint16_t address) {
    instruction({0x90, uint8_t(address >> 8), uint8_t(address)});
}

void writeRam(uint16_t address, const uint8_t* data, size_t length) {
    setPointer(address);
    for (size_t i = 0; i < length; ++i) {
        instruction({0x74, data[i]});  // MOV A,#byte
        instruction({0xf0});         // MOVX @DPTR,A
        instruction({0xa3});         // INC DPTR
    }
}

void resetTarget(bool enterDebug) {
    pinMode(dataPin, INPUT);
    digitalWrite(clockPin, LOW);
    digitalWrite(resetPin, LOW);
    delay(2);
    if (enterDebug) {
        clockPulse();
        clockPulse();
    }
    digitalWrite(resetPin, HIGH);  // Open-drain, release to the target pull-up.
    delay(3);
}

uint16_t identify() {
    sendBytes({getChipId});
    const uint8_t part = receiveByte();
    const uint8_t revision = receiveByte();
    return (uint16_t(part) << 8) | revision;
}

bool waitStatus(uint8_t mask, uint32_t timeoutMs) {
    const auto start = millis();
    do {
        const uint8_t status = command(readStatus);
        if (status & debugLocked) return false;
        if ((status & mask) == mask) return true;
        delay(1);
    } while (millis() - start < timeoutMs);
    return false;
}

bool prepareClock() {
    writeSfr(0xa8, 0x00);  // IEN0: keep interrupts disabled while the RAM writer runs.
    writeSfr(0x92, 0x00);  // DPS: select DPTR0 for debug transfers and the writer.
    writeSfr(0xc6, 0x00);  // CLKCON: 26 MHz crystal, undivided.
    const auto start = millis();
    do {
        if (instruction({0xe5, 0xbe}) & 0x40) {  // SLEEP.XOSC_STB
            writeSfr(0xab, 0x23);              // FWT for 26 MHz per TI SWRA124.
            writeSfr(0xc7, 0x03);              // Disable flash cache and prefetch.
            return true;
        }
        delay(1);
    } while (millis() - start < 100);
    return false;
}

bool verifyImage() {
    setPointer(0);
    for (uint16_t address = 0; address < flashSize; ++address) {
        instruction({0xe4});           // CLR A
        if (instruction({0x93}) != fox6Start[address]) return false;  // MOVC A,@A+DPTR
        instruction({0xa3});           // INC DPTR
        if ((address & 0x3f) == 0x3f) delay(1);
    }
    return true;
}

bool writeImage() {
    writeRam(ramWriter, writer, sizeof(writer));
    for (uint16_t address = 0; address < flashSize; address += chunkSize) {
        writeRam(ramData, fox6Start + address, chunkSize);
        writeSfr(0xad, uint8_t(address >> 9));  // FADDRH:FADDRL counts 16-bit words.
        writeSfr(0xac, uint8_t(address >> 1));
        instruction({0x02, uint8_t(ramWriter >> 8), uint8_t(ramWriter)});  // LJMP
        command(resume);
        if (!waitStatus(cpuHalted | breakpoint, 100)) return false;
        delay(1);
    }
    return true;
}

enum class Outcome { confirmed, refused, failedAfterErase };

Outcome flashTarget() {
    resetTarget(true);
    const uint16_t id = identify();
    if ((id >> 8) != 0x01 || identify() != id || (command(readStatus) & debugLocked)) {
        report("no unlocked CC1110 detected");
        return Outcome::refused;
    }
    command(halt);
    if (!waitStatus(cpuHalted, 100) || !prepareClock()) {
        report("target did not halt on a stable clock");
        return Outcome::refused;
    }
    if (verifyImage()) {
        report("FOX6 already present and verified");
        return Outcome::confirmed;
    }
    report("erasing and writing FOX6");
    instruction({0x00});  // NOP before CHIP_ERASE, per TI SWRA124.
    command(chipErase);
    if (!waitStatus(eraseDone, 250)) return Outcome::failedAfterErase;
    resetTarget(true);
    if (identify() != id) return Outcome::failedAfterErase;
    command(halt);
    if (!waitStatus(cpuHalted, 100) || !prepareClock() || !writeImage() || !verifyImage()) {
        return Outcome::failedAfterErase;
    }
    report("FOX6 installed and all 32768 bytes verified");
    return Outcome::confirmed;
}

void programmerTask(void*) {
    pinMode(buttonPin, INPUT_PULLUP);
    bool released = false;
    uint32_t pressStart = 0;
    for (;;) {
        if (digitalRead(buttonPin) == HIGH) {
            released = true;
            pressStart = millis();
        } else if (released && millis() - pressStart >= 1500) {
            released = false;
            pinMode(clockPin, OUTPUT);
            pinMode(resetPin, OUTPUT_OPEN_DRAIN);
            const auto outcome = flashTarget();
            if (outcome == Outcome::failedAfterErase) {
                digitalWrite(resetPin, LOW);
                report("flash failed; target held in reset. Check wiring and retry");
            } else {
                resetTarget(false);
                pinMode(resetPin, INPUT);
            }
            pinMode(clockPin, INPUT);
            pinMode(dataPin, INPUT);
        }
        delay(10);
    }
}

}  // namespace

void startChroma29Programmer() {
    uint8_t digest[32];
    const auto size = reinterpret_cast<uintptr_t>(fox6End) - reinterpret_cast<uintptr_t>(fox6Start);
    if (size != flashSize ||
        mbedtls_sha256(fox6Start, flashSize, digest, 0) != 0 ||
        std::memcmp(digest, imageDigest, sizeof(digest)) != 0) {
        report("embedded image failed integrity check");
        return;
    }
    if (xTaskCreate(programmerTask, "Chroma29 prog", 4096, nullptr, 1, nullptr) != pdPASS) {
        report("could not start button task");
    }
}
#endif
