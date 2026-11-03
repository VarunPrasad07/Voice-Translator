import os
from dotenv import load_dotenv

load_dotenv()

WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
DEVICE_TOKEN = os.getenv("DEVICE_TOKEN", "")
MAX_AUDIO_BYTES = int(os.getenv("MAX_AUDIO_BYTES", 10 * 1024 * 1024))

LANGS = {
    "ta": "Tamil",
    "en": "English",
    "hi": "Hindi",
    "te": "Telugu",
    "ml": "Malayalam",
    "kn": "Kannada",
}

# The ESP32 always speaks this language, so it is fixed and not user-selectable.
SOURCE_LANG = os.getenv("SOURCE_LANG", "en")
DEFAULT_TARGET = os.getenv("DEFAULT_TARGET", "ta")

if SOURCE_LANG not in LANGS:
    raise ValueError(f"SOURCE_LANG must be one of {sorted(LANGS)}, got {SOURCE_LANG!r}")

# Everything the transcript can be translated into, in menu order.
TARGET_ORDER = ("ta", "hi", "ml", "te", "kn")
TARGET_LANGS = {code: LANGS[code] for code in TARGET_ORDER if code in LANGS and code != SOURCE_LANG}

if DEFAULT_TARGET not in TARGET_LANGS:
    raise ValueError(f"DEFAULT_TARGET must be one of {sorted(TARGET_LANGS)}, got {DEFAULT_TARGET!r}")
