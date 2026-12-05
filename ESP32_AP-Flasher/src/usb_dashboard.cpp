#include "usb_dashboard.h"

#ifdef USB_DASHBOARD

#include <Arduino.h>
#include <ArduinoJson.h>

#include <mutex>
#include <vector>

#include "pendingupload.h"
#include "serialap.h"
#include "tag_db.h"
#include "wifimanager.h"

namespace {

constexpr char kPrefix[] = "C29AP1 ";
constexpr size_t kMaxCommandLength = 768;
constexpr uint32_t kUploadTimeoutMs = 30000;

struct UploadState {
    bool active = false;
    uint32_t requestId = 0;
    uint8_t mac[8] = {0};
    uint8_t *data = nullptr;
    size_t size = 0;
    size_t received = 0;
    uint32_t expectedCrc = 0;
    uint32_t crc = 0xffffffff;
    uint32_t lastByteAt = 0;
    uint8_t dither = 1;
    int16_t rotate = -1;
    int16_t lut = -1;
    int16_t invert = -1;
    uint32_t ttl = 0;
};

String commandLine;
UploadState upload;

uint32_t crc32Update(uint32_t crc, const uint8_t *data, size_t len) {
    while (len--) {
        crc ^= *data++;
        for (uint8_t bit = 0; bit < 8; ++bit) {
            crc = (crc >> 1) ^ (0xedb88320UL & (0UL - (crc & 1UL)));
        }
    }
    return crc;
}

void writeResponse(JsonDocument &doc) {
    String body;
    serializeJson(doc, body);
    String response;
    response.reserve(sizeof(kPrefix) + body.length());
    response += kPrefix;
    response += body;
    response += '\n';
    // One write keeps responses intact even while other tasks print logs.
    Serial.write(reinterpret_cast<const uint8_t *>(response.c_str()), response.length());
}

void sendError(uint32_t id, const char *code, const String &message) {
    JsonDocument doc;
    doc["id"] = id;
    doc["ok"] = false;
    doc["error"] = code;
    doc["message"] = message;
    writeResponse(doc);
}

void sendOk(uint32_t id, const char *event) {
    JsonDocument doc;
    doc["id"] = id;
    doc["ok"] = true;
    doc["event"] = event;
    writeResponse(doc);
}

void resetUpload(bool releaseBuffer) {
    if (releaseBuffer && upload.data != nullptr) {
        freeUploadBuffer(upload.data, upload.size);
    }
    upload = UploadState{};
}

void addTagFields(JsonDocument &doc, const tagRecord *tag) {
    char mac[17];
    mac2hex(tag->mac, mac);
    const HwType hw = getHwType(tag->hwType);
    doc["mac"] = mac;
    doc["alias"] = tag->alias;
    doc["hwType"] = tag->hwType;
    doc["width"] = hw.width;
    doc["height"] = hw.height;
    doc["bpp"] = hw.bpp;
    doc["lastSeen"] = tag->lastseen;
    doc["rssi"] = tag->RSSI;
    doc["lqi"] = tag->LQI;
    doc["batteryMv"] = tag->batteryMv;
    doc["pending"] = tag->pendingCount;
    doc["channel"] = tag->currentChannel;
}

void sendTag(uint32_t id, const tagRecord *tag, const char *event) {
    JsonDocument doc;
    doc["id"] = id;
    doc["ok"] = true;
    doc["event"] = event;
    addTagFields(doc, tag);
    writeResponse(doc);
}

bool parseCrc(JsonVariantConst value, uint32_t &crc) {
    if (value.is<const char *>()) {
        const char *text = value.as<const char *>();
        if (text == nullptr || strlen(text) != 8) return false;
        char *end = nullptr;
        crc = strtoul(text, &end, 16);
        return end != nullptr && *end == '\0';
    }
    if (value.is<uint32_t>()) {
        crc = value.as<uint32_t>();
        return true;
    }
    return false;
}

void beginImage(uint32_t id, JsonObjectConst cmd) {
    if (upload.active) {
        sendError(id, "busy", "another image is being received");
        return;
    }

    const char *macText = cmd["mac"] | "";
    const size_t size = cmd["length"] | 0;
    uint8_t mac[8];
    uint32_t expectedCrc = 0;
    if (!hex2mac(String(macText), mac)) {
        sendError(id, "bad_mac", "mac must contain 16 hexadecimal digits");
        return;
    }
    if (size == 0 || size > IMAGE_UPLOAD_MAX_SIZE) {
        sendError(id, "bad_length", "image length must be between 1 and " + String(IMAGE_UPLOAD_MAX_SIZE) + " bytes");
        return;
    }
    if (!parseCrc(cmd["crc32"], expectedCrc)) {
        sendError(id, "bad_crc", "crc32 must be eight hexadecimal digits");
        return;
    }

    {
        TagDBLock lock;
        if (tagRecord::findByMAC(mac) == nullptr) {
            sendError(id, "unknown_tag", "tag has not checked in to this access point");
            return;
        }
    }

    uint8_t *buffer = allocUploadBuffer(size);
    if (buffer == nullptr) {
        sendError(id, "no_memory", "image buffer unavailable; retry later");
        return;
    }

    upload.active = true;
    upload.requestId = id;
    memcpy(upload.mac, mac, sizeof(mac));
    upload.data = buffer;
    upload.size = size;
    upload.expectedCrc = expectedCrc;
    upload.lastByteAt = millis();
    upload.dither = cmd["dither"] | 1;
    upload.rotate = cmd["rotate"].is<int>() ? cmd["rotate"].as<int16_t>() : -1;
    upload.lut = cmd["lut"].is<int>() ? cmd["lut"].as<int16_t>() : -1;
    upload.invert = cmd["invert"].is<int>() ? cmd["invert"].as<int16_t>() : -1;
    upload.ttl = cmd["ttl"] | 0;

    JsonDocument response;
    response["id"] = id;
    response["ok"] = true;
    response["event"] = "ready";
    response["length"] = size;
    writeResponse(response);
}

void finishImage() {
    const uint32_t actualCrc = upload.crc ^ 0xffffffffUL;
    if (actualCrc != upload.expectedCrc) {
        const uint32_t id = upload.requestId;
        resetUpload(true);
        sendError(id, "crc_mismatch", "received image did not match crc32");
        return;
    }

    char macText[17];
    mac2hex(upload.mac, macText);
    const String filename = "/temp/" + String(macText) + "_usb_" + String(millis()) + ".jpg";

    {
        // Keep the same pending-upload -> tag-database lock order used by the
        // content runner. Reversing this order can deadlock with stale-upload
        // cleanup, which checks the tag database while holding this mutex.
        std::lock_guard<std::recursive_mutex> uploadLock(pendingUploadMutex());
        TagDBLock tagLock;
        tagRecord *tag = tagRecord::findByMAC(upload.mac);
        if (tag == nullptr) {
            const uint32_t id = upload.requestId;
            resetUpload(true);
            sendError(id, "unknown_tag", "tag disappeared while image was received");
            return;
        }

        storePendingUpload(upload.mac, filename, upload.data, upload.size, upload.size);
        upload.data = nullptr;  // ownership moved to the pending upload store
        tag->modeConfigJson = "{\"filename\":\"" + filename + "\",\"timetolive\":\"" + String(upload.ttl) + "\",\"dither\":\"" + String(upload.dither) + "\",\"delete\":\"1\"}";
        tag->contentMode = 24;
        tag->nextupdate = 0;
        if (upload.rotate >= 0) tag->rotate = upload.rotate;
        if (upload.lut >= 0) tag->lut = upload.lut;
        if (upload.invert >= 0) tag->invert = upload.invert;
    }

    const uint32_t id = upload.requestId;
    const size_t size = upload.size;
    resetUpload(false);

    JsonDocument response;
    response["id"] = id;
    response["ok"] = true;
    response["event"] = "queued";
    response["length"] = size;
    response["radioState"] = apInfo.state;
    writeResponse(response);
}

void handleCommand(const String &line) {
    if (!line.startsWith(kPrefix)) return;

    JsonDocument cmd;
    const DeserializationError error = deserializeJson(cmd, line.substring(strlen(kPrefix)));
    const uint32_t id = cmd["id"] | 0;
    if (error) {
        sendError(id, "bad_json", error.c_str());
        return;
    }

    String name = cmd["cmd"] | "";
    name.toLowerCase();

    if (name == "hello" || name == "ping") {
        JsonDocument response;
        response["id"] = id;
        response["ok"] = true;
        response["event"] = name == "hello" ? "hello" : "pong";
        response["protocol"] = 1;
        response["radioState"] = apInfo.state;
        response["radioOnline"] = apInfo.isOnline;
#ifdef HAS_SUBGHZ
        response["subGhz"] = apInfo.hasSubGhz;
        response["subGhzChannel"] = apInfo.SubGhzChannel;
#endif
        response["tagCount"] = tagDBSnapshot().size();
        writeResponse(response);
        return;
    }

    if (name == "list") {
        const std::vector<tagRecord *> tags = tagDBSnapshot();
        size_t activeCount = 0;
        for (const tagRecord *tag : tags) {
            if (tag->version == 0) ++activeCount;
        }
        JsonDocument start;
        start["id"] = id;
        start["ok"] = true;
        start["event"] = "list_start";
        start["count"] = activeCount;
        writeResponse(start);
        for (const tagRecord *tag : tags) {
            if (tag->version == 0) sendTag(id, tag, "tag");
        }
        sendOk(id, "list_end");
        return;
    }

    if (name == "status") {
        uint8_t mac[8];
        if (!hex2mac(String(cmd["mac"] | ""), mac)) {
            sendError(id, "bad_mac", "mac must contain 16 hexadecimal digits");
            return;
        }
        TagDBLock lock;
        const tagRecord *tag = tagRecord::findByMAC(mac);
        if (tag == nullptr) {
            sendError(id, "unknown_tag", "tag has not checked in to this access point");
        } else {
            sendTag(id, tag, "status");
        }
        return;
    }

    if (name == "image") {
        beginImage(id, cmd.as<JsonObjectConst>());
        return;
    }

    sendError(id, "unknown_command", "supported commands: hello, ping, list, status, image");
}

void pollCommands() {
    while (Serial.available()) {
        if (upload.active) {
            const int value = Serial.read();
            if (value < 0) break;
            const uint8_t byte = static_cast<uint8_t>(value);
            upload.data[upload.received++] = byte;
            upload.crc = crc32Update(upload.crc, &byte, 1);
            upload.lastByteAt = millis();
            if (upload.received == upload.size) finishImage();
            continue;
        }

        const int value = Serial.read();
        if (value < 0) break;
        const char ch = static_cast<char>(value);
        // Improv and C29AP1 share one reader. A JPEG payload goes only to C29AP1.
        if (commandLine.isEmpty() && wm.consumeImprovByte(ch)) continue;
        if (ch == '\n') {
            commandLine.trim();
            if (!commandLine.isEmpty()) handleCommand(commandLine);
            commandLine = "";
        } else if (ch != '\r') {
            if (commandLine.length() < kMaxCommandLength) {
                commandLine += ch;
            } else {
                commandLine = "";
                sendError(0, "line_too_long", "command line exceeded 768 bytes");
            }
        }
    }

    if (upload.active && millis() - upload.lastByteAt > kUploadTimeoutMs) {
        const uint32_t id = upload.requestId;
        resetUpload(true);
        sendError(id, "timeout", "image payload timed out");
    }
}

}  // namespace

void usbDashboardTask(void *parameter) {
    (void)parameter;
    commandLine.reserve(kMaxCommandLength);
    sendOk(0, "ready");
    for (;;) {
        pollCommands();
        vTaskDelay(1 / portTICK_PERIOD_MS);
    }
}

#endif
