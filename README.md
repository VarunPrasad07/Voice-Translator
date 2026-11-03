# Wi-Fi Real-Time Multilingual Voice Translator

ESP32 mic -> Wi-Fi -> FastAPI -> Whisper (STT) -> Translation -> TTS -> Website (WebSocket + audio player)

The ESP32 always speaks **English** (`SOURCE_LANG`). The website shows that as a fixed,
read-only value and lets the user pick only the **output** language: Tamil, Hindi,
Malayalam, Telugu or Kannada.

## Structure
```
backend/
  main.py       API, WebSocket, job queue, workflow
  config.py     env settings, fixed source language, translatable languages
  stt.py        speech-to-text (faster-whisper)
  translate.py  translation (deep-translator / Google)
  tts.py        text-to-speech (gTTS)
frontend/       index.html, style.css, app.js
speech_to_text.ino  ESP32 firmware: INMP441 -> WAV -> POST /api/audio
```

## Setup

### On Windows (Command Prompt or PowerShell)
```cmd
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
cd backend
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```
*(If PowerShell blocks script activation, run: `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`)*

### On macOS / Linux
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
cd backend
python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Open **http://localhost:8000** in your browser. (The first startup automatically downloads the Whisper model).

## Test without hardware (do this first)
Click "Test with audio file" on the page and pick a recorded clip. Or:
```bash
curl -X POST http://localhost:8000/api/audio -H "Content-Type: audio/wav" -H "X-Device-Id: esp32-test" --data-binary @sample.wav
```
Note: curl with X-Device-Id other than `browser-test` marks the ESP32 as connected for 30 seconds.

## ESP32 contract (confirm with your hardware team)
`POST /api/audio`
- `Content-Type: audio/wav` (full WAV file), or
- `Content-Type: application/octet-stream` with raw little-endian PCM and query params
  `?sample_rate=16000&channels=1&bit_depth=16`
- Optional headers: `X-Device-Id`, `X-Device-Token` (required if DEVICE_TOKEN is set in .env)
- Each request is processed as one speech segment, so send whole utterances (e.g. 3-10 s), not tiny fragments.
- Responses: 202 queued, 400 invalid, 401 bad token, 413 too large, 415 wrong content type.

The bundled `speech_to_text.ino` implements this: it records 2 s of INMP441 audio, wraps it in
a WAV header and POSTs it over plain HTTP (no TLS, no external STT API). Before flashing, set
these near the top of the sketch:

```cpp
const char* SERVER_IP    = "192.168.1.41";  // PC running the backend (find it with ipconfig)
const int   SERVER_PORT  = 8000;
const char* DEVICE_ID    = "esp32-1";
const char* DEVICE_TOKEN = "";              // only if DEVICE_TOKEN is set in .env
```

The PC and the ESP32 must be on the same network, and the server must stay bound to
`0.0.0.0` (the start command above already does). If the IP changes when the network
reconnects, update `SERVER_IP` and re-flash.

Raw PCM example:
```bash
curl -X POST "http://SERVER_IP:8000/api/audio?sample_rate=16000&channels=1&bit_depth=16" -H "Content-Type: application/octet-stream" -H "X-Device-Id: esp32-1" --data-binary @audio.raw
```

## Notes
- The ESP32 shows as connected only while it has sent audio in the last 30 seconds.
- The source language is fixed server-side in `config.SOURCE_LANG`; `POST /api/settings` only accepts `target`.
- Changing the target language re-translates the latest sentence and drops stale results.
- `deep-translator` and `gTTS` use unofficial Google endpoints: fine for a prototype, but switch `translate.py` / `tts.py` to Google Cloud or another official API for production.
- Measure latency and accuracy with real ESP32 audio and native speakers before calling it real-time.
