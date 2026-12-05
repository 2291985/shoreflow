#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <esp_bt.h>
#include <esp_timer.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Adafruit_NeoPixel.h>
#include "frame_v1.h"

// Pin mapping — identical on Stage 1 (ESP32-C3 SuperMini) and Stage 2 (V2.1 ESP32-C3-WROOM-02 PCB)
static constexpr int PIN_BTN_MODE      = 0;
static constexpr int PIN_BTN_LASER     = 1;
static constexpr int PIN_BTN_SHUTTER   = 3;
static constexpr int PIN_LASER_EN      = 4;   // Keep LOW in Standard Safety Edition
static constexpr int PIN_IMU_INT       = 5;
static constexpr int PIN_I2C_SDA       = 6;
static constexpr int PIN_I2C_SCL       = 7;
static constexpr int PIN_RGB_LED       = 10;
static constexpr int PIN_TFLUNA_RX     = 20;  // Connected to TF-Luna TXD
static constexpr int PIN_TFLUNA_TX     = 21;  // Connected to TF-Luna RXD

static constexpr uint8_t MPU6050_ADDR  = 0x68;
static constexpr uint8_t OLED_ADDR     = 0x3C;
static constexpr uint32_t FW_VERSION   = 0x00020100u; // v2.1.0

// Uncomment or pass -DSIMULATE_TFLUNA=1 in Wokwi digital-twin mode
#ifndef SIMULATE_TFLUNA
#define SIMULATE_TFLUNA 0
#endif

Adafruit_SSD1306 display(128, 64, &Wire, -1);
Adafruit_NeoPixel rgb(1, PIN_RGB_LED, NEO_GRB + NEO_KHZ800);
HardwareSerial TfSerial(1);

// Protocol state
static uint32_t g_device_id = 0;
static uint32_t g_boot_id = 0;
static uint32_t g_seq = 0;
static uint8_t  g_tx_buf[frame_v1::MAX_FRAME_SIZE];
static uint8_t  g_rx_buf[frame_v1::MAX_FRAME_SIZE];
static size_t   g_rx_len = 0;

// Sensor & UI state
static bool     g_imu_ok = false;
static bool     g_oled_ok = false;
static bool     g_range_ok = false;
static bool     g_usb_synced = false;
static uint32_t g_last_sync_ms = 0;
static uint8_t  g_oled_page = 0;

// IMU state & 1-second RMS steady check
static float    g_pitch_deg = 0.0f;
static float    g_roll_deg  = 0.0f;
static float    g_gx_bias = 0.0f, g_gy_bias = 0.0f, g_gz_bias = 0.0f;
static float    g_gyro_rms_buf[100] = {0};
static int      g_gyro_rms_idx = 0;
static float    g_gyro_rms = 0.0f;
static bool     g_steady = false;

// TF-Luna latest reading
static uint16_t g_dist_mm = 0xFFFFu;
static uint16_t g_strength = 0;
static int16_t  g_temp_cdeg = 0;
static uint32_t g_last_tfluna_ms = 0;
static uint8_t  g_tf_pkt[9];
static uint8_t  g_tf_idx = 0;

// Button debounce & tare tracking
static bool     g_last_shutter = true;
static bool     g_last_mode = true;
static uint32_t g_mode_press_ms = 0;
static bool     g_mode_long_fired = false;

static void send_frame(uint8_t msg_type, uint64_t tick_us, uint16_t flags, const void* payload, uint16_t plen) {
  size_t n = frame_v1::encode_frame(
      g_tx_buf, sizeof(g_tx_buf), msg_type,
      g_device_id, g_boot_id, g_seq++, tick_us, flags, payload, plen);
  if (n > 0) {
    Serial.write(g_tx_buf, n);
  }
}

static uint16_t current_flags() {
  uint16_t f = 0;
  if (g_imu_ok) f |= frame_v1::FLAG_IMU_VALID;
  if (g_range_ok) f |= frame_v1::FLAG_RANGE_VALID;
  if (g_steady) f |= frame_v1::FLAG_STEADY_READY;
  return f;
}

static bool init_mpu6050() {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x6B); // PWR_MGMT_1
  Wire.write(0x00); // Wake up
  if (Wire.endTransmission() != 0) return false;

  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x1B); // GYRO_CONFIG (+/- 250 deg/s)
  Wire.write(0x00);
  Wire.endTransmission();

  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x1C); // ACCEL_CONFIG (+/- 2g)
  Wire.write(0x00);
  Wire.endTransmission();

  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x19); // SMPLRT_DIV = 9 -> 100 Hz (1 kHz / (1 + 9))
  Wire.write(9);
  Wire.endTransmission();

  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x1A); // DLPF_CFG = 3 (~44 Hz)
  Wire.write(0x03);
  Wire.endTransmission();

  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x38); // INT_ENABLE: DATA_RDY_EN
  Wire.write(0x01);
  Wire.endTransmission();
  return true;
}

static bool read_mpu6050_raw(int16_t& ax, int16_t& ay, int16_t& az, int16_t& gx, int16_t& gy, int16_t& gz) {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(static_cast<int>(MPU6050_ADDR), 14) != 14) return false;
  ax = (Wire.read() << 8) | Wire.read();
  ay = (Wire.read() << 8) | Wire.read();
  az = (Wire.read() << 8) | Wire.read();
  Wire.read(); Wire.read(); // temp
  gx = (Wire.read() << 8) | Wire.read();
  gy = (Wire.read() << 8) | Wire.read();
  gz = (Wire.read() << 8) | Wire.read();
  return true;
}

static void tare_gyro_bias() {
  if (!g_imu_ok) return;
  double sx = 0, sy = 0, sz = 0;
  int count = 0;
  for (int i = 0; i < 50; ++i) {
    int16_t ax, ay, az, gx, gy, gz;
    if (read_mpu6050_raw(ax, ay, az, gx, gy, gz)) {
      sx += (gx / 131.0) * (PI / 180.0);
      sy += (gy / 131.0) * (PI / 180.0);
      sz += (gz / 131.0) * (PI / 180.0);
      ++count;
    }
    delay(5);
  }
  if (count > 0) {
    g_gx_bias = static_cast<float>(sx / count);
    g_gy_bias = static_cast<float>(sy / count);
    g_gz_bias = static_cast<float>(sz / count);
  }
}

static void poll_tfluna() {
#if SIMULATE_TFLUNA
  static uint32_t last_sim = 0;
  if (millis() - last_sim >= 50) {
    last_sim = millis();
    float slant = 2.40f / max(0.25f, sinf(fabsf(g_pitch_deg) * PI / 180.0f));
    g_dist_mm = static_cast<uint16_t>(constrain(slant * 1000.0f, 300.0f, 7500.0f));
    g_strength = 1850u;
    g_temp_cdeg = 2450;
    g_range_ok = true;
    g_last_tfluna_ms = millis();
  }
#else
  while (TfSerial.available()) {
    uint8_t b = static_cast<uint8_t>(TfSerial.read());
    if (g_tf_idx == 0 && b != 0x59) continue;
    if (g_tf_idx == 1 && b != 0x59) { g_tf_idx = 0; continue; }
    g_tf_pkt[g_tf_idx++] = b;
    if (g_tf_idx == 9) {
      g_tf_idx = 0;
      uint8_t sum = 0;
      for (int i = 0; i < 8; ++i) sum += g_tf_pkt[i];
      if (sum == g_tf_pkt[8]) {
        uint16_t d_cm = static_cast<uint16_t>(g_tf_pkt[2]) | (static_cast<uint16_t>(g_tf_pkt[3]) << 8);
        uint16_t str  = static_cast<uint16_t>(g_tf_pkt[4]) | (static_cast<uint16_t>(g_tf_pkt[5]) << 8);
        int16_t  raw_t = static_cast<int16_t>(static_cast<uint16_t>(g_tf_pkt[6]) | (static_cast<uint16_t>(g_tf_pkt[7]) << 8));
        g_dist_mm = (d_cm == 0 || d_cm > 800) ? 0xFFFFu : static_cast<uint16_t>(d_cm * 10u);
        g_strength = str;
        g_temp_cdeg = static_cast<int16_t>((raw_t / 8.0f - 256.0f) * 100.0f);
        g_range_ok = (g_dist_mm != 0xFFFFu);
        g_last_tfluna_ms = millis();
      }
    }
  }
  if (millis() - g_last_tfluna_ms > 500) {
    g_range_ok = false;
    g_dist_mm = 0xFFFFu;
  }
#endif
}

static void handle_rx_commands() {
  while (Serial.available()) {
    uint8_t b = static_cast<uint8_t>(Serial.read());
    if (g_rx_len < sizeof(g_rx_buf)) {
      g_rx_buf[g_rx_len++] = b;
    } else {
      memmove(g_rx_buf, g_rx_buf + 1, sizeof(g_rx_buf) - 1);
      g_rx_buf[sizeof(g_rx_buf) - 1] = b;
    }

    // Resync on 0xAA 0x55
    while (g_rx_len >= 2 && !(g_rx_buf[0] == 0xAAu && g_rx_buf[1] == 0x55u)) {
      memmove(g_rx_buf, g_rx_buf + 1, g_rx_len - 1);
      g_rx_len--;
    }
    if (g_rx_len < frame_v1::HEADER_SIZE + 2u) continue;

    frame_v1::FrameHeader hdr{};
    memcpy(&hdr, g_rx_buf, frame_v1::HEADER_SIZE);
    if (hdr.ver != frame_v1::PROTOCOL_VER || hdr.len > frame_v1::MAX_PAYLOAD_SIZE) {
      memmove(g_rx_buf, g_rx_buf + 1, g_rx_len - 1);
      g_rx_len--;
      continue;
    }
    const size_t total = frame_v1::HEADER_SIZE + hdr.len + 2u;
    if (g_rx_len < total) continue;

    const uint16_t rx_crc = static_cast<uint16_t>(g_rx_buf[total - 2]) |
                            (static_cast<uint16_t>(g_rx_buf[total - 1]) << 8);
    const uint16_t calc_crc = frame_v1::crc16_ccitt_false(
        g_rx_buf + frame_v1::CRC_START_OFFSET,
        frame_v1::HEADER_SIZE - frame_v1::CRC_START_OFFSET + hdr.len);
    if (rx_crc == calc_crc) {
      if (hdr.type == frame_v1::MSG_SYNC_REQ && hdr.len == sizeof(frame_v1::SyncReqPayload)) {
        const uint64_t m2 = static_cast<uint64_t>(esp_timer_get_time());
        frame_v1::SyncReqPayload req{};
        memcpy(&req, g_rx_buf + frame_v1::HEADER_SIZE, sizeof(req));
        frame_v1::SyncRespPayload resp{};
        resp.tx_id = req.tx_id;
        resp.m2_rx_us = m2;
        resp.m3_tx_us = static_cast<uint64_t>(esp_timer_get_time());
        send_frame(frame_v1::MSG_SYNC_RESP, resp.m3_tx_us, current_flags(), &resp, sizeof(resp));
        g_usb_synced = true;
        g_last_sync_ms = millis();
      }
      memmove(g_rx_buf, g_rx_buf + total, g_rx_len - total);
      g_rx_len -= total;
    } else {
      memmove(g_rx_buf, g_rx_buf + 1, g_rx_len - 1);
      g_rx_len--;
    }
  }
  if (g_usb_synced && (millis() - g_last_sync_ms > 10000u)) {
    g_usb_synced = false;
  }
}

static void update_oled() {
  if (!g_oled_ok) return;
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);
  display.setTextSize(1);
  display.setCursor(0, 0);

  if (g_oled_page == 0) {
    bool ok37 = fabsf(g_pitch_deg - 36.9f) <= 3.0f;
    display.printf("PITCH:%5.1f%c %s\n", g_pitch_deg, 247, ok37 ? "[OK]" : "[ADJ]");
    display.printf("ROLL :%5.1f%c\n", g_roll_deg, 247);
    if (g_range_ok) {
      display.printf("RANGE: %.2f m\n", g_dist_mm / 1000.0f);
    } else {
      display.println("RANGE: --.- m");
    }
    display.printf("USB:%s %s\n", g_usb_synced ? "SYNC" : "WAIT", g_steady ? "STEADY" : "SHAKE");
    display.println("P1/3  [MODE:Page]");
  } else if (g_oled_page == 1) {
    display.println("DIAGNOSTICS (P2/3)");
    display.printf("RMS: %.4f rad/s\n", g_gyro_rms);
    display.printf("STATE: %s\n", g_steady ? "STEADY" : "SHAKE!");
    display.printf("SEQ: %lu\n", static_cast<unsigned long>(g_seq));
    display.printf("IMU:%s TOF:%s\n", g_imu_ok ? "OK" : "NO", g_range_ok ? "OK" : "NO");
  } else {
    display.println("SAFETY & HW (P3/3)");
    display.println("LASER: LOCKED (DNP)");
    display.printf("STRENGTH: %u\n", g_strength);
    display.printf("TEMP: %.1f C\n", g_temp_cdeg / 100.0f);
    display.printf("UP: %lus\n", static_cast<unsigned long>(millis() / 1000u));
  }
  display.display();
}

static void update_rgb() {
  if (!g_steady) {
    // Fast red blink on camera shake
    bool on = ((millis() / 150u) % 2u) == 0;
    rgb.setPixelColor(0, on ? rgb.Color(80, 0, 0) : rgb.Color(0, 0, 0));
  } else if (g_usb_synced) {
    // Solid green when synced and steady
    rgb.setPixelColor(0, rgb.Color(0, 50, 0));
  } else {
    // Blue breathing while waiting for USB SYNC
    uint32_t phase = (millis() % 2000u);
    uint8_t br = static_cast<uint8_t>(phase < 1000u ? (phase * 45u / 1000u) : ((2000u - phase) * 45u / 1000u));
    rgb.setPixelColor(0, rgb.Color(0, 0, max<uint8_t>(4u, br)));
  }
  rgb.show();
}

void setup() {
  // Disable Wi-Fi & BT immediately to stay well inside 500 mA phone OTG budget
  WiFi.mode(WIFI_OFF);
  btStop();

  pinMode(PIN_LASER_EN, OUTPUT);
  digitalWrite(PIN_LASER_EN, LOW); // Safety lock

  pinMode(PIN_BTN_MODE, INPUT_PULLUP);
  pinMode(PIN_BTN_LASER, INPUT_PULLUP);
  pinMode(PIN_BTN_SHUTTER, INPUT_PULLUP);
  pinMode(PIN_IMU_INT, INPUT);

  Serial.begin(115200);
  TfSerial.begin(115200, SERIAL_8N1, PIN_TFLUNA_RX, PIN_TFLUNA_TX);

  uint64_t mac = ESP.getEfuseMac();
  g_device_id = static_cast<uint32_t>(mac ^ (mac >> 32));
  g_boot_id = static_cast<uint32_t>(esp_timer_get_time() & 0xFFFFFFFFu) ^ g_device_id;

  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  Wire.setClock(400000);

  g_oled_ok = display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR);
  g_imu_ok = init_mpu6050();
  if (g_imu_ok) tare_gyro_bias();

  rgb.begin();
  rgb.setBrightness(64);
  rgb.show();
}

void loop() {
  static uint32_t last_hello_ms = 0;
  static uint32_t last_imu_ms   = 0;
  static uint32_t last_range_ms = 0;
  static uint32_t last_oled_ms  = 0;
  static uint32_t last_rgb_ms   = 0;

  const uint32_t now_ms = millis();
  handle_rx_commands();
  poll_tfluna();

  // 1. Periodic HELLO (2s)
  if (now_ms - last_hello_ms >= 2000u) {
    last_hello_ms = now_ms;
    frame_v1::HelloPayload hello{};
    hello.fw_ver = FW_VERSION;
    hello.caps = (g_imu_ok ? frame_v1::CAP_IMU : 0u) |
                 (g_range_ok ? frame_v1::CAP_RANGE : 0u) |
                 frame_v1::CAP_SHUTTER;
    hello.axis_map[0] = 0; hello.axis_map[1] = 1; hello.axis_map[2] = 2;
    hello.laser_baseline_01mm = 500u;
    send_frame(frame_v1::MSG_HELLO, static_cast<uint64_t>(esp_timer_get_time()), current_flags(), &hello, sizeof(hello));
  }

  // 2. 100 Hz IMU sampling
  if (now_ms - last_imu_ms >= 10u) {
    last_imu_ms = now_ms;
    int16_t ax = 0, ay = 0, az = 0, gx = 0, gy = 0, gz = 0;
    const uint64_t t_us = static_cast<uint64_t>(esp_timer_get_time());
    if (g_imu_ok && read_mpu6050_raw(ax, ay, az, gx, gy, gz)) {
      const float ax_ms2 = (ax / 16384.0f) * 9.80665f;
      const float ay_ms2 = (ay / 16384.0f) * 9.80665f;
      const float az_ms2 = (az / 16384.0f) * 9.80665f;
      const float gx_r = (gx / 131.0f) * (PI / 180.0f) - g_gx_bias;
      const float gy_r = (gy / 131.0f) * (PI / 180.0f) - g_gy_bias;
      const float gz_r = (gz / 131.0f) * (PI / 180.0f) - g_gz_bias;

      g_pitch_deg = atan2f(-ax_ms2, sqrtf(ay_ms2 * ay_ms2 + az_ms2 * az_ms2)) * (180.0f / PI);
      g_roll_deg  = atan2f(ay_ms2, az_ms2) * (180.0f / PI);

      float g_mag2 = gx_r * gx_r + gy_r * gy_r + gz_r * gz_r;
      g_gyro_rms_buf[g_gyro_rms_idx] = g_mag2;
      g_gyro_rms_idx = (g_gyro_rms_idx + 1) % 100;
      float sum = 0.0f;
      for (float v : g_gyro_rms_buf) sum += v;
      g_gyro_rms = sqrtf(sum / 100.0f);
      g_steady = (g_gyro_rms < 0.015f);

      frame_v1::ImuSamplePayload imu{};
      imu.gx_urad_s  = static_cast<int32_t>(gx_r * 1e6f);
      imu.gy_urad_s  = static_cast<int32_t>(gy_r * 1e6f);
      imu.gz_urad_s  = static_cast<int32_t>(gz_r * 1e6f);
      imu.ax_1e4_ms2 = static_cast<int32_t>(ax_ms2 * 1e4f);
      imu.ay_1e4_ms2 = static_cast<int32_t>(ay_ms2 * 1e4f);
      imu.az_1e4_ms2 = static_cast<int32_t>(az_ms2 * 1e4f);
      imu.pitch_cdeg = static_cast<int16_t>(g_pitch_deg * 100.0f);
      imu.roll_cdeg  = static_cast<int16_t>(g_roll_deg * 100.0f);
      send_frame(frame_v1::MSG_IMU_SAMPLE, t_us, current_flags(), &imu, sizeof(imu));
    }
  }

  // 3. 20 Hz Range sampling
  if (now_ms - last_range_ms >= 50u) {
    last_range_ms = now_ms;
    frame_v1::RangeSamplePayload rng{};
    rng.dist_mm = g_dist_mm;
    rng.strength = g_strength;
    rng.temp_cdeg = g_temp_cdeg;
    send_frame(frame_v1::MSG_RANGE_SAMPLE, static_cast<uint64_t>(esp_timer_get_time()), current_flags(), &rng, sizeof(rng));
  }

  // 4. Panel buttons & 3.5mm TRS Shutter
  bool sh = (digitalRead(PIN_BTN_SHUTTER) == HIGH);
  if (g_last_shutter && !sh) {
    frame_v1::ControlEventPayload evt{};
    evt.event_code = frame_v1::EVT_SHUTTER_TRIGGER;
    evt.source = frame_v1::SRC_PANEL_BTN;
    evt.steady = g_steady ? 1u : 0u;
    evt.pitch_cdeg = static_cast<int16_t>(g_pitch_deg * 100.0f);
    send_frame(frame_v1::MSG_CONTROL_EVENT, static_cast<uint64_t>(esp_timer_get_time()), current_flags(), &evt, sizeof(evt));
  }
  g_last_shutter = sh;

  bool md = (digitalRead(PIN_BTN_MODE) == HIGH);
  if (g_last_mode && !md) {
    g_mode_press_ms = now_ms;
    g_mode_long_fired = false;
  } else if (!md && !g_mode_long_fired && (now_ms - g_mode_press_ms >= 2000u)) {
    g_mode_long_fired = true;
    tare_gyro_bias();
    frame_v1::ControlEventPayload evt{};
    evt.event_code = frame_v1::EVT_MODE_TARE;
    evt.source = frame_v1::SRC_PANEL_BTN;
    evt.steady = g_steady ? 1u : 0u;
    evt.pitch_cdeg = static_cast<int16_t>(g_pitch_deg * 100.0f);
    send_frame(frame_v1::MSG_CONTROL_EVENT, static_cast<uint64_t>(esp_timer_get_time()), current_flags(), &evt, sizeof(evt));
  } else if (!g_last_mode && md && !g_mode_long_fired) {
    g_oled_page = (g_oled_page + 1u) % 3u;
  }
  g_last_mode = md;

  // 5. OLED (10 Hz) & RGB (20 Hz)
  if (now_ms - last_oled_ms >= 100u) {
    last_oled_ms = now_ms;
    update_oled();
  }
  if (now_ms - last_rgb_ms >= 50u) {
    last_rgb_ms = now_ms;
    update_rgb();
  }
}
