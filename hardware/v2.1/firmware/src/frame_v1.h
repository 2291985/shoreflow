#pragma once

#include <stdint.h>
#include <stddef.h>
#include <string.h>

namespace frame_v1 {

static constexpr uint16_t SYNC_WORD = 0x55AAu; // Little-endian wire bytes: 0xAA, 0x55
static constexpr uint8_t  PROTOCOL_VER = 0x01u;
static constexpr size_t   HEADER_SIZE = 28u;
static constexpr size_t   CRC_START_OFFSET = 2u; // Covers ver..payload_end
static constexpr size_t   MAX_PAYLOAD_SIZE = 256u;
static constexpr size_t   MAX_FRAME_SIZE = HEADER_SIZE + MAX_PAYLOAD_SIZE + 2u;

enum MsgType : uint8_t {
  MSG_HELLO         = 0x01u,
  MSG_SYNC_REQ      = 0x02u,
  MSG_SYNC_RESP     = 0x03u,
  MSG_IMU_SAMPLE    = 0x04u,
  MSG_RANGE_SAMPLE  = 0x05u,
  MSG_CONTROL_EVENT = 0x06u,
};

enum StatusFlags : uint16_t {
  FLAG_IMU_VALID    = (1u << 0),
  FLAG_RANGE_VALID  = (1u << 1),
  FLAG_GYRO_SAT     = (1u << 2),
  FLAG_LASER_ACTIVE = (1u << 3),
  FLAG_STEADY_READY = (1u << 4),
};

enum CapsFlags : uint32_t {
  CAP_IMU     = (1u << 0),
  CAP_RANGE   = (1u << 1),
  CAP_SHUTTER = (1u << 2),
  CAP_LASER   = (1u << 3),
};

enum ControlEventCode : uint8_t {
  EVT_SHUTTER_TRIGGER = 1u,
  EVT_MODE_TARE       = 2u,
  EVT_LASER_ON        = 3u,
  EVT_LASER_OFF       = 4u,
};

enum ControlSource : uint8_t {
  SRC_PANEL_BTN  = 0u,
  SRC_REMOTE_3V5 = 1u,
};

#pragma pack(push, 1)
struct FrameHeader {
  uint16_t sync;
  uint8_t  ver;
  uint8_t  type;
  uint16_t len;
  uint32_t device_id;
  uint32_t boot_id;
  uint32_t seq;
  uint64_t tick_us;
  uint16_t flags;
};

struct HelloPayload {
  uint32_t fw_ver;
  uint32_t caps;
  uint8_t  axis_map[3];
  uint8_t  reserved;
  uint16_t laser_baseline_01mm;
  uint16_t reserved2;
};

struct SyncReqPayload {
  uint32_t tx_id;
};

struct SyncRespPayload {
  uint32_t tx_id;
  uint64_t m2_rx_us;
  uint64_t m3_tx_us;
};

struct ImuSamplePayload {
  int32_t gx_urad_s;
  int32_t gy_urad_s;
  int32_t gz_urad_s;
  int32_t ax_1e4_ms2;
  int32_t ay_1e4_ms2;
  int32_t az_1e4_ms2;
  int16_t pitch_cdeg;
  int16_t roll_cdeg;
};

struct RangeSamplePayload {
  uint16_t dist_mm;    // 0xFFFF = invalid
  uint16_t strength;
  int16_t  temp_cdeg;
};

struct ControlEventPayload {
  uint8_t event_code;
  uint8_t source;
  uint8_t steady;
  uint8_t reserved;
  int16_t pitch_cdeg;
};
#pragma pack(pop)

static_assert(sizeof(FrameHeader) == 28, "FrameHeader must be 28 bytes");
static_assert(sizeof(HelloPayload) == 16, "HelloPayload must be 16 bytes");
static_assert(sizeof(SyncReqPayload) == 4, "SyncReqPayload must be 4 bytes");
static_assert(sizeof(SyncRespPayload) == 20, "SyncRespPayload must be 20 bytes");
static_assert(sizeof(ImuSamplePayload) == 28, "ImuSamplePayload must be 28 bytes");
static_assert(sizeof(RangeSamplePayload) == 6, "RangeSamplePayload must be 6 bytes");
static_assert(sizeof(ControlEventPayload) == 6, "ControlEventPayload must be 6 bytes");

// CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, xorout 0x0000
// Standard vector "123456789" -> 0x29B1
inline uint16_t crc16_ccitt_false(const uint8_t* data, size_t len) {
  uint16_t crc = 0xFFFFu;
  for (size_t i = 0; i < len; ++i) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (int bit = 0; bit < 8; ++bit) {
      if (crc & 0x8000u) {
        crc = static_cast<uint16_t>((crc << 1) ^ 0x1021u);
      } else {
        crc = static_cast<uint16_t>(crc << 1);
      }
    }
  }
  return crc;
}

inline size_t encode_frame(
    uint8_t* out_buf,
    size_t out_cap,
    uint8_t msg_type,
    uint32_t device_id,
    uint32_t boot_id,
    uint32_t seq,
    uint64_t tick_us,
    uint16_t flags,
    const void* payload,
    uint16_t payload_len) {
  if (payload_len > MAX_PAYLOAD_SIZE) return 0;
  const size_t total = HEADER_SIZE + payload_len + 2u;
  if (out_cap < total) return 0;

  FrameHeader hdr{};
  hdr.sync = SYNC_WORD;
  hdr.ver = PROTOCOL_VER;
  hdr.type = msg_type;
  hdr.len = payload_len;
  hdr.device_id = device_id;
  hdr.boot_id = boot_id;
  hdr.seq = seq;
  hdr.tick_us = tick_us;
  hdr.flags = flags;

  memcpy(out_buf, &hdr, HEADER_SIZE);
  if (payload_len > 0 && payload != nullptr) {
    memcpy(out_buf + HEADER_SIZE, payload, payload_len);
  }
  const uint16_t crc = crc16_ccitt_false(out_buf + CRC_START_OFFSET, HEADER_SIZE - CRC_START_OFFSET + payload_len);
  out_buf[HEADER_SIZE + payload_len] = static_cast<uint8_t>(crc & 0xFFu);
  out_buf[HEADER_SIZE + payload_len + 1] = static_cast<uint8_t>((crc >> 8) & 0xFFu);
  return total;
}

} // namespace frame_v1
