import asyncio
import logging
import time
import uuid
import wave
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import config
import stt
import translate
import tts

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")

BASE = Path(__file__).parent
GEN = BASE / "generated"
TMP = BASE / "uploads"
FRONTEND = BASE.parent / "frontend"
GEN.mkdir(exist_ok=True)
TMP.mkdir(exist_ok=True)

DEVICE_TIMEOUT = 60  # seconds without audio before the ESP32 is shown as disconnected.
# Must exceed one full ESP32 cycle: RECORD_SECONDS of recording + upload + transcription.
PCM_TYPES = {"application/octet-stream", "audio/pcm", "audio/l16"}
WAV_TYPES = {"audio/wav", "audio/x-wav", "audio/wave"}
ENCODED_TYPES = {
    "audio/mpeg": ".mp3", "audio/ogg": ".ogg", "audio/webm": ".webm",
    "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/flac": ".flac",
}

state = {"target": config.DEFAULT_TARGET, "last_seen": 0.0, "device": None,
         "latest": None, "last_text": "", "last_text_time": 0.0}
clients: set[WebSocket] = set()
queue: asyncio.Queue = asyncio.Queue()  # one worker -> sentence order is preserved


def device_connected() -> bool:
    return time.time() - state["last_seen"] < DEVICE_TIMEOUT


def snapshot() -> dict:
    return {"source": config.SOURCE_LANG, "target": state["target"],
            "device_connected": device_connected(), "device": state["device"],
            "langs": config.LANGS, "target_langs": config.TARGET_LANGS}


async def broadcast(msg: dict) -> None:
    for ws in list(clients):
        try:
            await ws.send_json(msg)
        except Exception:
            clients.discard(ws)


def pcm_to_wav(pcm: bytes, rate: int, channels: int, bits: int, path: Path) -> None:
    width = bits // 8
    pcm = pcm[: len(pcm) - (len(pcm) % (width * channels))]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(pcm)


async def translate_and_speak(item: dict, retranslate: bool = False) -> None:
    target = state["target"]
    try:
        translated = await asyncio.to_thread(translate.translate, item["original"], item["language"], target)
        if target != state["target"]:
            return  # language changed meanwhile: stale result, drop it
        name = f"{item['id']}_{target}.mp3"
        await asyncio.to_thread(tts.synthesize, translated, target, GEN / name)
        if target != state["target"]:
            return
        item.update(translated=translated, target=target, audio_url=f"/generated/{name}")
        state["latest"] = item
        await broadcast({"type": "result", "retranslate": retranslate, **item})
    except Exception as e:
        log.exception("translate/tts failed")
        error_msg = str(e)
        if "Too many requests" in error_msg or "429" in error_msg:
            user_msg = "Translation service busy. Retrying..."
        else:
            user_msg = f"Translation or speech error: {e}"
        await broadcast({"type": "error", "message": user_msg, "id": item.get("id"), "can_retry": True})


async def process(job: dict) -> None:
    await broadcast({"type": "processing", "id": job["id"], "stage": "transcribing"})
    res = await asyncio.to_thread(stt.transcribe, str(job["path"]), config.SOURCE_LANG)
    job["path"].unlink(missing_ok=True)
    text = res["text"]
    if not text:
        await broadcast({"type": "silence", "id": job["id"]})
        return
    now = time.time()
    if text == state["last_text"] and now - state["last_text_time"] < 5:
        log.info("duplicate transcript ignored")
        return
    state["last_text"], state["last_text_time"] = text, now
    item = {"id": job["id"], "original": text, "language": res["language"], "time": time.strftime("%H:%M:%S")}
    state["latest"] = item
    await broadcast({"type": "transcript", **item})
    await broadcast({"type": "processing", "id": job["id"], "stage": "translating"})
    await translate_and_speak(item)


async def worker() -> None:
    while True:
        job = await queue.get()
        try:
            await process(job)
        except Exception as e:
            log.exception("job failed")
            await broadcast({"type": "error", "message": f"Processing failed: {e}"})
        finally:
            queue.task_done()


async def status_loop() -> None:
    while True:
        await asyncio.sleep(5)
        await broadcast({"type": "status", "device_connected": device_connected(), "device": state["device"]})


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("Loading speech model '%s' ...", config.WHISPER_MODEL)
    await asyncio.to_thread(stt.load)
    tasks = [asyncio.create_task(worker()), asyncio.create_task(status_loop())]
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="Voice Translator", lifespan=lifespan)


@app.get("/api/health")
async def health():
    return {"ok": True, **snapshot()}


@app.post("/api/audio", status_code=202)
async def ingest(request: Request, sample_rate: int = 16000, channels: int = 1, bit_depth: int = 16):
    """Receives one audio segment. Raw PCM (little-endian) needs sample_rate/channels/bit_depth query params."""
    if config.DEVICE_TOKEN and request.headers.get("x-device-token") != config.DEVICE_TOKEN:
        raise HTTPException(401, "Invalid device token")
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if ctype not in PCM_TYPES | WAV_TYPES | set(ENCODED_TYPES):
        raise HTTPException(415, f"Unsupported content type: {ctype or 'none'}")
    body = await request.body()
    if not body:
        raise HTTPException(400, "Empty audio body")
    if len(body) > config.MAX_AUDIO_BYTES:
        raise HTTPException(413, "Audio too large")

    job_id = uuid.uuid4().hex[:12]
    if ctype in PCM_TYPES and body[:4] != b"RIFF":
        if bit_depth not in (8, 16, 32) or not 1 <= channels <= 2 or not 8000 <= sample_rate <= 48000:
            raise HTTPException(400, "Invalid sample_rate, channels or bit_depth")
        path = TMP / f"{job_id}.wav"
        pcm_to_wav(body, sample_rate, channels, bit_depth, path)
    else:
        path = TMP / f"{job_id}{ENCODED_TYPES.get(ctype, '.wav')}"
        path.write_bytes(body)

    device = request.headers.get("x-device-id", "esp32")
    if device != "browser-test":  # file tests from the web page must not fake a device connection
        state["last_seen"], state["device"] = time.time(), device
    await queue.put({"id": job_id, "path": path})
    log.info("queued %s (%d bytes) from %s", job_id, len(body), device)
    return {"job_id": job_id, "status": "queued"}


class Settings(BaseModel):
    """Only the target language is settable; the source language is fixed by config.SOURCE_LANG."""

    target: str | None = None


@app.post("/api/settings")
async def update_settings(s: Settings):
    if s.target is not None and s.target not in config.TARGET_LANGS:
        raise HTTPException(400, "Unsupported target language")
    changed = s.target is not None and s.target != state["target"]
    if s.target is not None:
        state["target"] = s.target
    await broadcast({"type": "settings", "source": config.SOURCE_LANG, "target": state["target"]})
    if changed and state["latest"]:
        asyncio.create_task(translate_and_speak(dict(state["latest"]), retranslate=True))
    return {"source": config.SOURCE_LANG, "target": state["target"]}


@app.post("/api/retry")
async def retry_latest():
    if not state.get("latest"):
        raise HTTPException(400, "No item available to retry")
    log.info("Retrying translation for job %s", state["latest"].get("id"))
    asyncio.create_task(translate_and_speak(dict(state["latest"]), retranslate=True))
    return {"status": "retrying", "id": state["latest"].get("id")}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    await ws.send_json({"type": "hello", **snapshot()})
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(ws)


app.mount("/generated", StaticFiles(directory=GEN), name="generated")
app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
