
#include <WiFi.h>
#include <string.h>
#include "driver/i2s.h"
#include "esp_heap_caps.h"

// =================================================
// WIFI CONFIGURATION
// =================================================

const char* WIFI_SSID = "Robots";
const char* WIFI_PASSWORD = "12345678";

// =================================================
// SERVER CONFIGURATION
// =================================================
// IP of the PC running the FastAPI backend. Find it with "ipconfig"
// on Windows and keep it in the same Wi-Fi network as the ESP32.

const char* SERVER_IP = "10.206.32.85";
const int SERVER_PORT = 8000;

const char* DEVICE_ID = "esp32-1";

// Leave empty to disable the token check. If DEVICE_TOKEN is set in
// the backend .env, copy the same value here.
const char* DEVICE_TOKEN = "";

// =================================================
// INMP441 CONFIGURATION
// =================================================

#define I2S_WS   25
#define I2S_SCK  26
#define I2S_SD   33

#define I2S_PORT I2S_NUM_0

// =================================================
// AUDIO CONFIGURATION
// =================================================

#define SAMPLE_RATE 16000
#define RECORD_SECONDS 12

#define CHUNK_SAMPLES 256
#define WAV_HEADER_SIZE 44

#define AUDIO_BYTES ((SAMPLE_RATE * RECORD_SECONDS) * 2)

// DC blocker: the INMP441 picks up low frequency rumble that Whisper
// misreads as noise. A one pole high pass at ~80 Hz removes it.
// alpha = rc / (rc + 1/fs), rc = 1 / (2*pi*cutoff)
#define HIGHPASS_CUTOFF 80.0f
#define HIGHPASS_ALPHA \
  ((1.0f / (2.0f * 3.14159265f * HIGHPASS_CUTOFF)) / \
   ((1.0f / (2.0f * 3.14159265f * HIGHPASS_CUTOFF)) + (1.0f / SAMPLE_RATE)))

// A recording quieter than this is treated as "nobody spoke" and is
// not uploaded, so the mic keeps listening instead of wasting a cycle.
#define SILENCE_THRESHOLD 700

int32_t rawBuffer[CHUNK_SAMPLES];
int16_t outBuffer[CHUNK_SAMPLES];

// High pass filter state
float hpPrevIn = 0.0f;
float hpPrevOut = 0.0f;

// =================================================
// WIFI CONNECTION
// =================================================

void connectWiFi() {

  if (WiFi.status() == WL_CONNECTED) {
    return;
  }

  Serial.println("\nConnecting to WiFi...");

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  unsigned long startTime = millis();

  while (WiFi.status() != WL_CONNECTED) {

    delay(500);
    Serial.print(".");

    if (millis() - startTime > 20000) {
      Serial.println("\nWiFi connection timeout.");
      return;
    }
  }

  Serial.println("\nWiFi connected!");

  Serial.print("ESP32 IP: ");
  Serial.println(WiFi.localIP());

  Serial.printf(
    "Free heap: %u bytes\n",
    ESP.getFreeHeap()
  );
}

// =================================================
// I2S INITIALIZATION
// =================================================

bool setupI2S() {

  i2s_config_t config = {};

  config.mode = (i2s_mode_t)(
    I2S_MODE_MASTER | I2S_MODE_RX
  );

  config.sample_rate = SAMPLE_RATE;

  config.bits_per_sample =
    I2S_BITS_PER_SAMPLE_32BIT;

  // INMP441 L/R connected to GND
  config.channel_format =
    I2S_CHANNEL_FMT_ONLY_LEFT;

  config.communication_format =
    I2S_COMM_FORMAT_STAND_I2S;

  config.intr_alloc_flags =
    ESP_INTR_FLAG_LEVEL1;

  config.dma_buf_count = 4;
  config.dma_buf_len = 256;

  config.use_apll = false;
  config.tx_desc_auto_clear = false;
  config.fixed_mclk = 0;

  i2s_pin_config_t pins = {};

  pins.bck_io_num = I2S_SCK;
  pins.ws_io_num = I2S_WS;

  pins.data_out_num = I2S_PIN_NO_CHANGE;
  pins.data_in_num = I2S_SD;

  esp_err_t result = i2s_driver_install(
    I2S_PORT,
    &config,
    0,
    NULL
  );

  if (result != ESP_OK) {
    Serial.printf(
      "I2S driver installation failed: %d\n",
      result
    );

    return false;
  }

  result = i2s_set_pin(I2S_PORT, &pins);

  if (result != ESP_OK) {

    Serial.printf(
      "I2S pin configuration failed: %d\n",
      result
    );

    i2s_driver_uninstall(I2S_PORT);

    return false;
  }

  i2s_zero_dma_buffer(I2S_PORT);

  Serial.println("INMP441 initialized.");

  return true;
}

// =================================================
// SAMPLE CONVERSION
// =================================================

// INMP441 24-bit data in a 32-bit slot, shifted down to 16-bit PCM
// with the low frequency rumble filtered out.
int16_t convertSample(int32_t raw) {

  int32_t shifted = raw >> 14;

  float input = (float)shifted;

  float output =
    HIGHPASS_ALPHA * (hpPrevOut + input - hpPrevIn);

  hpPrevIn = input;
  hpPrevOut = output;

  int32_t sample = (int32_t)output;

  if (sample > 32767) {
    sample = 32767;
  }

  if (sample < -32768) {
    sample = -32768;
  }

  int16_t result = (int16_t)sample;

  int16_t magnitude =
    result < 0 ? -result : result;

  return result;
}

// =================================================
// WAV HEADER
// =================================================

void writeWavHeader(
  uint8_t* header,
  uint32_t dataSize
) {

  uint32_t fileSize = dataSize + 36;
  uint32_t sampleRate = SAMPLE_RATE;
  uint32_t byteRate = SAMPLE_RATE * 2;

  uint16_t audioFormat = 1;
  uint16_t channels = 1;
  uint16_t blockAlign = 2;
  uint16_t bitsPerSample = 16;
  uint32_t subchunk1Size = 16;

  memcpy(header, "RIFF", 4);
  memcpy(header + 4, &fileSize, 4);

  memcpy(header + 8, "WAVE", 4);
  memcpy(header + 12, "fmt ", 4);

  memcpy(header + 16, &subchunk1Size, 4);
  memcpy(header + 20, &audioFormat, 2);
  memcpy(header + 22, &channels, 2);

  memcpy(header + 24, &sampleRate, 4);
  memcpy(header + 28, &byteRate, 4);

  memcpy(header + 32, &blockAlign, 2);
  memcpy(header + 34, &bitsPerSample, 2);

  memcpy(header + 36, "data", 4);
  memcpy(header + 40, &dataSize, 4);
}

// =================================================
// HTTP STREAMING HELPER
// =================================================

bool writeAll(
  WiFiClient& client,
  const uint8_t* data,
  size_t length
) {

  size_t sent = 0;

  while (sent < length) {

    size_t written = client.write(
      data + sent,
      length - sent
    );

    if (written == 0) {
      return false;
    }

    sent += written;
  }

  return true;
}

// =================================================
// RECORD AND SEND IN ONE PASS
// =================================================
// Audio is streamed straight from the microphone into the HTTP
// request, so a long recording costs no extra RAM. Each upload is
// one complete utterance, which is what Whisper needs to produce
// accurate text.

bool recordAndSend() {

  if (WiFi.status() != WL_CONNECTED) {

    Serial.println("WiFi disconnected.");

    return false;
  }

  WiFiClient client;

  client.setTimeout(20000);

  if (!client.connect(
        SERVER_IP,
        SERVER_PORT
      )) {

    Serial.println("Backend connection failed.");

    Serial.println("Check the server is running and");

    Serial.println("SERVER_IP matches this board's network.");

    return false;
  }

  // Request headers, with the total length known up front
  client.print("POST /api/audio HTTP/1.1\r\n");

  client.print("Host: ");
  client.print(SERVER_IP);
  client.print("\r\n");

  client.print("Content-Type: audio/wav\r\n");
  client.print("Content-Length: ");
  client.print(WAV_HEADER_SIZE + AUDIO_BYTES);
  client.print("\r\n");

  client.print("X-Device-Id: ");
  client.print(DEVICE_ID);
  client.print("\r\n");

  if (strlen(DEVICE_TOKEN) > 0) {
    client.print("X-Device-Token: ");
    client.print(DEVICE_TOKEN);
    client.print("\r\n");
  }

  client.print("Connection: close\r\n\r\n");

  uint8_t wavHeader[WAV_HEADER_SIZE];

  writeWavHeader(
    wavHeader,
    AUDIO_BYTES
  );

  if (!writeAll(client, wavHeader, WAV_HEADER_SIZE)) {
    Serial.println("Failed to send WAV header.");
    client.stop();
    return false;
  }

  Serial.println();
  Serial.printf(
    "Recording %d seconds. Speak now...\n",
    RECORD_SECONDS
  );

  // Discard the stale samples still sitting in the DMA buffer
  size_t discardBytes = 0;
  i2s_read(
    I2S_PORT,
    rawBuffer,
    sizeof(rawBuffer),
    &discardBytes,
    portMAX_DELAY
  );

  hpPrevIn = 0.0f;
  hpPrevOut = 0.0f;

  int16_t peak = 0;
  size_t sent = 0;
  bool complete = true;
  unsigned long startTime = millis();

  while (sent < AUDIO_BYTES) {

    size_t bytesRead = 0;

    esp_err_t result = i2s_read(
      I2S_PORT,
      rawBuffer,
      sizeof(rawBuffer),
      &bytesRead,
      portMAX_DELAY
    );

    if (result != ESP_OK || bytesRead == 0) {
      Serial.println("I2S audio read failed.");
      client.stop();
      return false;
    }

    size_t samplesRead = bytesRead / sizeof(int32_t);
    size_t samplesToWrite = 0;

    for (size_t i = 0; i < samplesRead; i++) {

      int16_t sample = convertSample(rawBuffer[i]);

      int16_t magnitude = sample < 0 ? -sample : sample;

      if (magnitude > peak) {
        peak = magnitude;
      }

      outBuffer[samplesToWrite++] = sample;
    }

    size_t toSend = samplesToWrite * 2;

    if (sent + toSend > AUDIO_BYTES) {
      toSend = AUDIO_BYTES - sent;
    }

    if (!writeAll(
          client,
          (const uint8_t*)outBuffer,
          toSend)) {

      Serial.println("Audio upload failed.");
      client.stop();
      return false;
    }

    sent += toSend;

    if (millis() - startTime > (RECORD_SECONDS * 1000UL) + 5000) {
      Serial.println("Recording overran, stopping early.");
      complete = false;
      break;
    }
  }

  if (!complete) {

    // Content-Length was promised but never satisfied, so the backend
    // is still waiting for the rest of the body. Drop the connection.
    Serial.println("Incomplete recording, aborting upload.");
    client.stop();

    return false;
  }

  int seconds = (int)(sent / (SAMPLE_RATE * 2));
  float elapsed = (millis() - startTime) / 1000.0f;

  Serial.printf(
    "Recorded %d s in %.1f s, peak %d.\n",
    seconds,
    elapsed,
    (int)peak
  );

  if (peak < SILENCE_THRESHOLD) {

    Serial.println("Only background noise, not uploading.");

    // The backend saw a truncated body, so drop the connection.
    client.stop();

    return false;
  }

  Serial.println("Uploading...");

  // Read the response
  String statusLine = client.readStringUntil('\n');
  statusLine.trim();

  Serial.print("HTTP status: ");
  Serial.println(statusLine);

  int statusCode = 0;

  if (statusLine.startsWith("HTTP/1.")) {
    statusCode = statusLine.substring(9, 12).toInt();
  }

  while (client.connected()) {
    String line = client.readStringUntil('\n');
    if (line == "\r" || line.length() == 0) {
      break;
    }
  }

  String response;
  unsigned long responseStart = millis();

  while (client.connected() || client.available()) {

    while (client.available()) {
      response += (char)client.read();
    }

    if (millis() - responseStart > 60000) {
      break;
    }

    delay(1);
  }

  client.stop();

  if (statusCode != 202) {
    Serial.println("Backend rejected the audio.");
    Serial.println(response);
    return false;
  }

  Serial.println(response);
  Serial.println("Sent to the website for translation.");

  return true;
}

// =================================================
// SETUP
// =================================================

void setup() {

  Serial.begin(115200);

  delay(1000);

  Serial.println();
  Serial.println("ESP32 SPEECH TO TEXT");
  Serial.println("INMP441 + WiFi + Backend API");

  Serial.printf(
    "Initial free heap: %u bytes\n",
    ESP.getFreeHeap()
  );

  connectWiFi();

  if (WiFi.status() != WL_CONNECTED) {

    Serial.println("Check WiFi credentials.");

    while (true) {
      delay(1000);
    }
  }

  if (!setupI2S()) {

    Serial.println("Microphone setup failed.");

    while (true) {
      delay(1000);
    }
  }

  Serial.printf(
    "Recording %d s per upload (%u bytes), streamed.\n",
    RECORD_SECONDS,
    (unsigned int)AUDIO_BYTES
  );

  Serial.println();
  Serial.println("System ready!");
}

// =================================================
// LOOP
// =================================================

void loop() {

  if (WiFi.status() != WL_CONNECTED) {
    connectWiFi();
  }

  if (WiFi.status() == WL_CONNECTED) {
    recordAndSend();
  }

  // Short gap so the next recording starts close to when the
  // previous upload finished.
  delay(300);
}
